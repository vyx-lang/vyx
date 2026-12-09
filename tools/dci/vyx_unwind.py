"""Lower Vyx's AOT cleanup edges to target-native LLVM EH instructions.

The input is the unoptimized LLVM IR from mlir-translate. Numeric slots are
given names before edges are rewritten so inserted blocks do not renumber SSA.
"""
from pathlib import Path
import re

CHECK = "@__vyx_eh_checkpoint"
RESUME = "@__vyx_eh_resume"


def check_target(target, abi):
    triple = target["triple"]
    supported = None
    if target["architecture"] == "x86_64":
        if "windows-msvc" in triple:
            supported = "dci.eh.msvc-cxx.v1"
        elif "linux" in triple:
            supported = "dci.eh.itanium-cxx.v1"
    if abi != supported:
        raise ValueError(f"unwind ABI {abi} is incompatible with {triple}")


def named_slots(line):
    # Keep quoted LLVM symbols, strings and comments intact.
    return re.sub(r'"(?:\\.|[^"\\])*"|;.*|%(\d+)\b', lambda m:
                  "%vyx.slot." + m[1] if m[1] else m[0], line)


def lower_function(lines, windows, personality):
    header = lines[0].removesuffix("{").rstrip()
    comdat = re.search(r"\scomdat(?:\([^)]*\))?", header)
    if comdat:
        header = header[:comdat.start()] + " uwtable" + header[comdat.start():]
    else:
        header += " uwtable"
    if not any(CHECK in line for line in lines):
        # Windows frames without handlers can still need unwind tables.
        lines[0] = header + " {"
        return lines
    head = named_slots(header) + f" personality ptr @{personality} {{"
    blocks = {}
    args = [int(n) for n in re.findall(r'%(\d+)\b', lines[0])]
    label = "vyx.slot." + str(max(args, default=-1) + 1)
    for raw in lines[1:-1]:
        raw = raw.strip()
        if not raw or raw.startswith(";"):
            continue
        match = re.match(r'^([\w.$-]+):(?:\s|$)', raw)
        if match:
            label = match[1]
            if label.isdigit():
                label = "vyx.slot." + label
            continue
        blocks.setdefault(label, []).append(named_slots(raw))
    pads = []
    for name, block in blocks.items():
        marks = [i for i, line in enumerate(block) if CHECK in line]
        if not marks:
            continue
        if marks != [len(block)-2] or len(block) < 3:
            raise ValueError("unexpected Vyx cleanup checkpoint position")
        call, mark, branch = block[-3:]
        token = mark.split(" = ")[0]
        targets = re.match(r"br i1 " + re.escape(token) + r", label %([\w.$-]+), label %([\w.$-]+)", branch)
        if not targets or "call " not in call:
            raise ValueError("invalid Vyx unwind edge")
        cleanup, success = targets.groups()
        # Drop debug locations here; CFG rewriting preserves execution rather
        # than the placeholder's synthetic source location.
        call = call.split(", !dbg")[0]
        block[-3:] = [call.replace("call ", "invoke ", 1) + f" to label %{success} unwind label %{cleanup}"]
        pads.append(cleanup)
    for i, cleanup in enumerate(pads):
        token = f"%vyx.exception.{i}"
        region = [cleanup]
        seen = set()
        for name in region:
            if name in seen:
                continue
            seen.add(name)
            block = blocks[name]
            if block[-1].startswith("br "):
                region.extend(re.findall(r'label %([\w.$-]+)', block[-1]))
            elif len(block) >= 2 and RESUME in block[-2] and block[-1].startswith("unreachable"):
                block[-2:] = [f"cleanupret from {token} unwind to caller" if windows else
                              f"resume {{ ptr, i32 }} {token}"]
            else:
                raise ValueError("unterminated Vyx exception cleanup")
            if windows:
                for k,line in enumerate(block):
                    if re.search(r'(?:^|= )call ', line):
                        code, sep, debug = line.partition(", !dbg")
                        block[k] = code + f' [ "funclet"(token {token}) ]' + sep + debug
        # A cleanup throwing a second exception terminates. Explicit invokes
        # enforce that rule even for a user-defined Vyx drop implementation.
        terminate = f"vyx.terminate.{i}"
        serial = 0
        for name in sorted(seen):
            original = blocks[name]
            current = []
            blocks[name] = current
            for line in original:
                if re.search(r'(?:^|= )call ', line) and "@llvm." not in line:
                    successor = f"vyx.clean.{i}.{serial}"
                    serial += 1
                    code = line.split(", !dbg")[0].replace("call ", "invoke ", 1)
                    current.append(code + f" to label %{successor} unwind label %{terminate}")
                    current = []
                    blocks[successor] = current
                else:
                    current.append(line)
        if serial:
            nested = f"%vyx.terminate.pad.{i}"
            blocks[terminate] = ([f"{nested} = cleanuppad within {token} []",
                                  f'call void @llvm.trap() [ "funclet"(token {nested}) ]', "unreachable"]
                                 if windows else [f"{nested} = landingpad {{ ptr, i32 }} catch ptr null",
                                                   "call void @llvm.trap()", "unreachable"])
        blocks[cleanup].insert(0, f"{token} = cleanuppad within none []" if windows else
                               f"{token} = landingpad {{ ptr, i32 }} cleanup")
    result = [head]
    for name, block in blocks.items():
        result.append(name + ":")
        result.extend("  " + inst for inst in block)
    return result + ["}"]


def lower(target, abi, source, destination):
    check_target(target, abi)
    windows = abi == "dci.eh.msvc-cxx.v1"
    personality = "__CxxFrameHandler3" if windows else "__gxx_personality_v0"
    out, function = [], []
    for line in Path(source).read_text(encoding="utf8").splitlines():
        if line.startswith("define ") or function:
            function.append(line)
            if line == "}":
                out.extend(lower_function(function, windows, personality))
                function = []
        elif line.startswith("declare ") and (CHECK in line or RESUME in line):
            continue
        else:
            out.append(line)
    if function:
        raise ValueError("incomplete LLVM function")
    if not any(line.startswith("declare ") and f"@{personality}(" in line for line in out):
        out.append(f"declare i32 @{personality}(...)")
    if not any(line.startswith("declare ") and "@llvm.trap(" in line for line in out):
        out.append("declare void @llvm.trap()")
    Path(destination).write_text("\n".join(out) + "\n", encoding="utf8")

