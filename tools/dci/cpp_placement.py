"""Observe successful placement expressions without changing a native API.

Clang supplies the exact byte ranges. The overlay is used only when compiling
the independent producer object. A method-specific TLS symbol makes linking an
unobserved object fail instead of silently losing partial construction state.
"""
from dataclasses import dataclass
import json
from pathlib import Path


def declarations(data):
    decoder = json.JSONDecoder()
    text = data.decode()
    cursor = 0
    while cursor < len(text):
        if text[cursor].isspace():
            cursor += 1
            continue
        node, cursor = decoder.raw_decode(text, cursor)
        yield node


def walk(node):
    yield node
    for child in node.get("inner", []):
        yield from walk(child)


def placement_arg(node):
    # Casts between T* and void* do not change the output address.
    while node.get("kind") in {"ImplicitCastExpr", "ParenExpr", "CXXStaticCastExpr",
                               "CXXReinterpretCastExpr", "CStyleCastExpr"} and len(node["inner"]) == 1:
        node = node["inner"][0]
    return node.get("referencedDecl", {}).get("id")


@dataclass
class Placement:
    namespace: str
    owner: str
    method: str
    slots: dict

    def declaration(self):
        return f"""namespace {self.namespace} {{
struct slot {{
    void* address;
    bool* live;
    slot* previous = nullptr;
    void (*destroy)(void*) noexcept = nullptr;
}};
struct frame {{ slot* items; slot* last = nullptr; }};
extern thread_local frame* current;
struct scope {{
    frame active;
    frame* saved;
    explicit scope(slot* items) noexcept : active{{items}}, saved(current) {{ current = &active; }}
    void publish() noexcept {{ active.last = nullptr; }}
    ~scope() {{
        current = saved;
        // Roll back in reverse completion order. The owning allocations
        // remain guarded and will subsequently free the now-empty slots.
        while (slot* s = active.last) {{
            active.last = s->previous;
            *s->live = false;
            s->destroy(s->address);
        }}
    }}
}};
}}"""

    def observe(self):
        entries = ", ".join(f"{{{name}, &dci_out_{name}->live}}" for name, _ in self.slots.values())
        return [f"{self.namespace}::slot dci_items[] = {{{entries}}};",
                f"{self.namespace}::scope dci_observer(dci_items);"]

    def instrumentation(self):
        # Ordinary callers have no frame. The address test also protects a
        # nested native call with unrelated output arguments.
        return self.declaration() + f"""
namespace {self.namespace} {{
thread_local frame* current = nullptr;
template<unsigned I, class Expected, class Actual>
Actual* constructed(Actual* p) noexcept {{
    static_assert(__is_same(Expected, Actual), "out_place constructed the wrong type");
    if (current && current->items[I].address == p) {{
        slot& s = current->items[I];
        if (!*s.live) {{
            *s.live = true;
            s.destroy = [](void* obj) noexcept {{ static_cast<Actual*>(obj)->~Actual(); }};
            s.previous = current->last;
            current->last = &s;
        }}
    }}
    return p;
}}
}}
"""

    def edits(self, decl):
        params = [c for c in decl["inner"] if c["kind"] == "ParmVarDecl"]
        slots = {params[i]["id"]: (index, ty) for index, (i, (_, ty)) in enumerate(self.slots.items())
                 if i < len(params)}
        found = set()
        for node in walk(decl):
            if node.get("kind") != "CXXNewExpr" or not node.get("isPlacement"):
                continue
            arg = placement_arg(node["inner"][-1])
            if arg not in slots:
                # Ignoring an alias in just one branch could leave a live
                # object unreported when the native method throws.
                raise ValueError(f"{self.method}: placement new must target a tracked parameter directly")
            index, ty = slots[arg]
            begin, end = node["range"]["begin"], node["range"]["end"]
            if (node.get("isArray") or "offset" not in begin or "offset" not in end
                    or node.get("operatorNewDecl", {}).get("kind") != "FunctionDecl"):
                raise ValueError(f"{self.method}: out_place requires ordinary non-macro placement new")
            found.add(index)
            prefix = f"::{self.namespace}::constructed<{index}, {ty}>(".encode()
            yield begin["offset"], end["offset"] + end["tokLen"], prefix
        if len(found) != len(self.slots):
            missing = [name for i, (name, _) in enumerate(self.slots.values()) if i not in found]
            raise ValueError(f"{self.method}: missing direct placement new for {', '.join(missing)}")


def overlay(jobs, sources, clang, base, run):
    """Build a Clang overlay. Never edit the original translation units."""
    paths = [Path(f).resolve(strict=True) for f in sources]
    manifest = Path(f"{base}.json").resolve()
    if manifest in paths:
        raise ValueError("placement overlay would overwrite a source")
    edits = {path: [] for path in paths}
    headers = {path: [] for path in paths}
    for job in jobs:
        name = job.owner.lstrip(":") + "::" + job.method
        matches = []
        for path in paths:
            ast = run([*clang, "-fsyntax-only", "-Xclang", "-ast-dump=json", "-Xclang",
                       "-ast-dump-filter=" + name, str(path)], b"")
            for decl in declarations(ast):
                if (decl.get("kind") == "CXXMethodDecl" and decl.get("name") == job.method
                        and any(c["kind"] == "CompoundStmt" for c in decl.get("inner", []))
                        and Path(decl["loc"].get("file", "")).resolve() == path):
                    matches.append((path, decl))
        if len(matches) != 1:
            raise ValueError(f"out_place requires one out-of-line definition of {name} in --placement-source")
        path, decl = matches[0]
        edits[path].extend(job.edits(decl))
        headers[path].append(job.instrumentation())

    roots = []
    for path, spans in edits.items():
        if not spans:
            raise ValueError(f"no tracked placement definitions in {path}")
        data = path.read_bytes()
        parts = ["".join(headers[path]).encode(), b"\n#line 1\n"]
        cursor = 3 if data.startswith(b"\xef\xbb\xbf") else 0
        for start, end, prefix in sorted(spans):
            if start < cursor or end > len(data) or not data[start:end].startswith((b"new", b"::")):
                raise ValueError(f"unsupported placement expression range in {path}")
            parts.extend((data[cursor:start], prefix, data[start:end], b")"))
            cursor = end
        parts.append(data[cursor:])
        target = Path(f"{base}.{len(roots)}.cpp").resolve()
        if target in paths:
            raise ValueError("placement overlay would overwrite a source")
        target.write_bytes(b"".join(parts))
        roots.append({"type": "file", "name": path.as_posix(), "external-contents": target.as_posix()})
    document = {"version": 0, "use-external-names": False, "roots": roots}
    manifest.write_text(json.dumps(document, indent=2), encoding="utf8")
