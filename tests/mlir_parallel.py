"""Verify bounded MLIR jobs, deterministic IR, and optionally compare baseline speed.

Default is a lightweight smoke test. For performance measurements use
--count 800 --repeats 3 --warmup --format opt-mlir and rotate workers per round.
"""
import argparse
import hashlib
import os
import re
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path


def test(compiler, folder, count, repeats, baseline, formats, warmup, sample_threads, budgets):
    source = folder / 'functions.vyx'
    source.write_text(''.join(
        f'pub fn work_{i}(a:i32,b:i32)->i32 {{ var x=a; var y=b; var n=0; '
        'while(n<20) { if(x>y) {x=x-y;} else {y=y-x;} n=n+1; } return x+y; }\n'
        for i in range(count)), encoding='utf-8')

    def compile(path, workers, mode, sdk=None):
        env = dict(os.environ, VYX_MLIR_JOBS=str(workers),
                   VYX_MLIR_TRACE='1', VYX_FRONTEND_JOBS='1')
        if sdk:
            env['VYX_MLIR_LIBRARY'] = str(sdk)
        output = folder / f'out-{workers}-{mode}.txt'
        start = time.perf_counter()
        proc = subprocess.run([str(path), str(source), '--emit='+mode, '-O2',
                               '-o', str(output)], env=env, capture_output=True, text=True)
        elapsed = time.perf_counter()-start
        assert proc.returncode == 0, proc.stderr
        data = output.read_bytes()
        if mode == 'llvm':
            # A pre-existing LLVM behavior prints its randomly named temporary
            # input in ModuleID. Compare every other byte, without normalization.
            data = b'\n'.join(line for line in data.split(b'\n')
                              if not line.startswith(b'; ModuleID = '))
        passes = sum(float(x) for x in re.findall(r'pass_ms=([0-9.]+)', proc.stderr))
        return elapsed, passes, hashlib.sha256(data).hexdigest(), proc.stderr

    for mode in formats:
        samples = {workers: [] for workers in budgets}
        if baseline:
            samples[0] = []
        job_order = list(samples)
        def run(jobs):
            if jobs:
                sample = compile(compiler, jobs, mode)
                assert f'requested={jobs}' in sample[3] and 'pass_ms=' in sample[3], sample[3]
                return sample
            sdk_name = 'vyx_mlir.dll' if os.name == 'nt' else ('libvyx_mlir.dylib' if sys.platform == 'darwin' else 'libvyx_mlir.so')
            return compile(baseline, 1, mode, baseline.parent / sdk_name)
        if warmup:
            for jobs in job_order:
                run(jobs)
        for round_ in range(repeats):
            for offset in range(len(job_order)):
                jobs = job_order[(round_ + offset) % len(job_order)]
                samples[jobs].append(run(jobs))
        hashes = {sample[2] for jobs in budgets for sample in samples[jobs]}
        assert len(hashes) == 1, f'{mode} differs by worker count: {hashes}'
        for jobs, measured in samples.items():
            wall = statistics.median(sample[0] for sample in measured)
            passes = statistics.median(sample[1] for sample in measured)
            label = f'jobs={jobs}' if jobs else 'old-compiler'
            print(f'{mode} {label} median_seconds={wall:.6f} pass_median_ms={passes:.3f} sha256={measured[-1][2]}', flush=True)
            if jobs:
                print('trace:', measured[-1][3].strip().replace('\n', '; '), flush=True)

    if sample_threads:
        # Optional measurement on developer machines. This is independent of
        # reported timings, since OS sampling itself introduces overhead.
        import psutil
        for workers in budgets:
            env = dict(os.environ, VYX_MLIR_JOBS=str(workers),
                       VYX_MLIR_TRACE='1', VYX_FRONTEND_JOBS='1')
            trace_file = folder / f'threads-{workers}.log'
            peak = 0
            cpu = {}
            sampling_error = None
            with trace_file.open('wb') as stderr:
                child = subprocess.Popen([str(compiler), str(source), '--emit=opt-mlir', '-O2',
                                          '-o', str(folder/f'threads-{workers}.mlir')],
                                         env=env, stdout=subprocess.DEVNULL, stderr=stderr)
                process = psutil.Process(child.pid)
                while child.poll() is None:
                    try:
                        threads = process.threads()
                        peak = max(peak, len(threads))
                        for thread in threads:
                            elapsed = thread.user_time + thread.system_time
                            cpu[thread.id] = max(cpu.get(thread.id, 0.0), elapsed)
                    except (psutil.NoSuchProcess, psutil.AccessDenied) as error:
                        sampling_error = type(error).__name__
                        break
                    time.sleep(0.005)
                assert child.wait() == 0, trace_file.read_text()
            if peak == 0:
                print(f'OS thread sample jobs={workers} unavailable: {sampling_error}', flush=True)
                continue
            print(f'OS thread sample jobs={workers} peak_threads={peak} cpu_active_threads={sum(t>0 for t in cpu.values())} cpu_ms={sorted(round(t*1000,3) for t in cpu.values() if t>0)}', flush=True)

    # The explicit CLI value overrides an environment budget. The request
    # extension is per invocation, rather than a mutable process-global setting.
    explicit = dict(os.environ, VYX_MLIR_JOBS='4', VYX_MLIR_TRACE='workers', VYX_FRONTEND_JOBS='1')
    proc = subprocess.run([str(compiler), str(source), '--jobs', '2', '--emit=opt-mlir', '-O2',
                           '-o', str(folder/'explicit.mlir')], env=explicit, capture_output=True, text=True)
    assert proc.returncode == 0 and 'requested=2' in proc.stderr, proc.stderr
    actual = re.search(r'vyx\.mlir workers=(\d+) requested=2', proc.stderr)
    activity = re.search(r'function_threads=(\d+) peak_function_threads=(\d+) function_passes=(\d+)', proc.stderr)
    assert actual and activity, proc.stderr
    if count >= 32 and int(actual[1]) > 1:
        assert int(activity[1]) > 1 and int(activity[2]) > 1, proc.stderr
    print('explicit CLI actual function workers:', proc.stderr.strip().replace('\n', '; '), flush=True)
    raw = folder/'raw.mlir'
    proc = subprocess.run([str(compiler), str(source), '--emit=mlir', '-o', str(raw)], env=explicit, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    proc = subprocess.run([str(compiler), 'opt', str(raw), '--jobs', '2', '--input', 'mlir',
                           '--passes', 'builtin.module(func.func(cse))', '--emit=mlir',
                           '-o', str(folder/'opt-explicit.mlir')], env=explicit, capture_output=True, text=True)
    assert proc.returncode == 0 and 'requested=2' in proc.stderr and 'function_threads=' in proc.stderr, proc.stderr
    print('opt v2 explicit CLI:', proc.stderr.strip().replace('\n', '; '), flush=True)
    env = dict(os.environ, VYX_MLIR_JOBS='65', VYX_FRONTEND_JOBS='1')
    proc = subprocess.run([str(compiler), str(source), '--emit=opt-mlir', '-O2',
                           '-o', str(folder/'invalid.mlir')], env=env, capture_output=True, text=True)
    assert proc.returncode and 'VYX_MLIR_JOBS must be an integer from 1 to 64' in proc.stderr, proc.stderr


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('compiler', type=Path)
    parser.add_argument('--count', type=int, default=160)
    parser.add_argument('--repeats', type=int, default=1)
    parser.add_argument('--baseline', type=Path)
    parser.add_argument('--format', action='append', choices=('opt-mlir', 'llvm', 'obj'))
    parser.add_argument('--warmup', action='store_true')
    parser.add_argument('--sample-threads', action='store_true', help='Optional psutil evidence; not timed')
    parser.add_argument('--workers', nargs='+', type=int, default=[1,2,4], choices=range(1,65))
    args = parser.parse_args()
    if args.count < 1 or args.repeats < 1:
        parser.error("--count and --repeats must be positive")
    with tempfile.TemporaryDirectory(prefix='vyx-mlir-workers-') as directory:
        test(args.compiler.resolve(), Path(directory), args.count, args.repeats,
             args.baseline.resolve() if args.baseline else None,
             args.format or ['opt-mlir', 'llvm'], args.warmup, args.sample_threads, list(dict.fromkeys(args.workers)))
