"""Format every compiler and standard-library source twice through the real CLI."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--compiler', type=Path, required=True)
    ap.add_argument('--root', type=Path, required=True)
    ap.add_argument('--tests', action='store_true', help='also cover current positive test fixtures')
    args = ap.parse_args()
    compiler = args.compiler.resolve()
    folders = ['compiler', 'stdlib'] + (['tests'] if args.tests else [])
    sources = sorted(p for folder in folders for p in (args.root / folder).rglob('*.vyx') if '.vyx' not in p.parts)
    assert sources, 'empty formatter corpus'

    def check(path):
        raw = path.read_bytes()
        a = subprocess.run([compiler, 'fmt', '-'], input=raw, capture_output=True, timeout=60)
        assert a.returncode == 0, (path, a.stderr)
        b = subprocess.run([compiler, 'fmt', '-'], input=a.stdout, capture_output=True, timeout=60)
        assert b.returncode == 0 and b.stdout == a.stdout, (path, b.stderr)
        assert path.read_bytes() == raw, f'formatter modified {path}'
        return 1

    with ThreadPoolExecutor(max_workers=2) as pool:
        passed = sum(pool.map(check, sources))
    print(f'{passed}/{len(sources)} source files passed concrete-token validation and two-pass idempotence')


if __name__ == '__main__':
    main()
