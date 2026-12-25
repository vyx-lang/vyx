"""Interleaved, same-source compiler self-compilation benchmark (MLIR or LLVM)."""
import argparse
import hashlib
import json
import os
import re
import statistics
import subprocess
import time
from pathlib import Path
from compiler_parallel_frontend import compiler_env, normalized_llvm

ROOT = Path(__file__).resolve().parents[1]


def compiler_inputs(build):
    manifest = (ROOT / 'compiler/sources.cmake').read_text()
    def source_list(name):
        items = re.search(r'set\(' + name + r'\s+(.*?)\)', manifest, re.S).group(1).split()
        return [(ROOT / 'compiler' / item).resolve() for item in items]
    inputs = [*source_list('vyx_compiler_sources'), build / 'compiler-version.vyx']
    for item in source_list('vyx_import_sources'):
        inputs += ['--module-source', item]
    inputs += ['--interface', build / 'host-collections.vyi', '--interface', build / 'host-buffers.vyi']
    assert all(x.is_file() for x in inputs if isinstance(x, Path)), inputs
    return list(map(str, inputs))


def peak_working_set(process):
    """Windows process peak resident memory, queried after wait (no sampler)."""
    if os.name != 'nt':
        return None
    import ctypes
    from ctypes import wintypes
    class Counters(ctypes.Structure):
        _fields_=[('cb',wintypes.DWORD),('PageFaultCount',wintypes.DWORD),
                  *[(name,ctypes.c_size_t) for name in ('PeakWorkingSetSize','WorkingSetSize',
                    'QuotaPeakPagedPoolUsage','QuotaPagedPoolUsage','QuotaPeakNonPagedPoolUsage',
                    'QuotaNonPagedPoolUsage','PagefileUsage','PeakPagefileUsage')]]
    value=Counters(); value.cb=ctypes.sizeof(value)
    query=ctypes.WinDLL('psapi').GetProcessMemoryInfo
    query.argtypes=(wintypes.HANDLE,ctypes.POINTER(Counters),wintypes.DWORD)
    query.restype=wintypes.BOOL
    if not query(int(process._handle),ctypes.byref(value),value.cb):
        return None
    return value.PeakWorkingSetSize/(1024*1024)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for key in ('compiler', 'baseline', 'build-dir', 'artifact-dir'):
        p.add_argument('--' + key, type=Path, required=True)
    p.add_argument('--prehash', type=Path)
    p.add_argument('--repeats', type=int, default=3)
    p.add_argument('--workers', type=int, nargs='+', default=[1, 2, 4], choices=range(1,65))
    p.add_argument('--emit', choices=('mlir', 'llvm'), default='mlir')
    args = p.parse_args()
    assert args.repeats > 0
    work = args.artifact_dir.resolve(); work.mkdir(parents=True, exist_ok=False)
    inputs = compiler_inputs(args.build_dir.resolve())
    variants = [('baseline', args.baseline.resolve(), None)]
    if args.prehash:
        variants += [('parallel-prehash-j2', args.prehash.resolve(), 2)]
    variants += [(f'new-j{n}', args.compiler.resolve(), n) for n in dict.fromkeys(args.workers)]
    samples = {name: [] for name, _, _ in variants}
    hashes = set()
    for trial in range(args.repeats):
        # Rotate order on each pass to reduce cache/thermal and timing bias.
        split = trial % len(variants)
        for name, exe, jobs in variants[split:] + variants[:split]:
            target = work / f'{name}-{trial}.{args.emit}'
            env = compiler_env(exe, True)
            command = [str(exe), *inputs, '--emit='+args.emit, '-o', str(target)]
            if jobs is not None:
                command += ['--jobs', str(jobs)]
            begin = time.perf_counter()
            proc = subprocess.Popen(command,cwd=ROOT,env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
            try:
                _, stderr=proc.communicate(timeout=300)
            except subprocess.TimeoutExpired:
                proc.kill(); proc.communicate(); raise
            elapsed = time.perf_counter() - begin
            peak=peak_working_set(proc)
            trace = stderr.decode(errors='replace')
            (work / f'{name}-{trial}.log').write_text(trace, encoding='utf-8')
            if proc.returncode:
                raise RuntimeError(f'{name} exited {proc.returncode}:\n{trace[-6000:]}')
            data = target.read_bytes()
            if args.emit == 'llvm':
                data = normalized_llvm(data)
            digest = hashlib.sha256(data).hexdigest()
            hashes.add(digest)
            sample = {'seconds': elapsed, 'peak_working_set_mib': peak, 'sha256': digest,
                      'phase_us': dict((k, int(v)) for k, v in re.findall(r'phase=(\w+) elapsed_us=(\d+)', trace))}
            samples[name].append(sample)
            print(name, trial, json.dumps(sample), flush=True)
    report = {name: {'median_seconds': statistics.median(s['seconds'] for s in group), 'samples': group}
              for name, group in samples.items()}
    (work / 'results.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(json.dumps({name: item['median_seconds'] for name, item in report.items()}), flush=True)
    assert len(hashes) == 1, f'Compiler output changed; inspect evidence in {work}'
    print(f'All {len(variants)*args.repeats} compiler artifacts match: {hashes.pop()}')

if __name__ == '__main__':
    main()
