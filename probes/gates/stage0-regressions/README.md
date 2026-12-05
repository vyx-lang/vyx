# SDK bootstrap defect regressions

Run with a freshly built Windows compiler and its matching static runtime.

```powershell
python -B probes/gates/stage0-regressions/run.py --compiler bootstrap_compiler/out/vyxc.exe --runtime bootstrap_compiler/out/vyx_runtime.lib --cc clang/bin/clang.exe --output target/stage0-regressions
```

The gate emits shallow and full interfaces for a struct with inherent and trait
implementations. It requires a field-only declaration and links a separate
consumer through the generated full interface. Separate consumers check a
short imported parameter type and a local initialized by its same-named imported
factory. Keeping the probes separate prevents an unrelated call from loading
the module before the signature lookup.

The O0/O2 programs alternate shared and exclusive borrows 250,000 times and
check the values and process commit. The ABI probe crosses the previous small
cache capacity, changes unrelated allocation registrations, initializes a
separate shaped descriptor, checks stale handles after address reuse, and
checks balanced deletion of a shared owner descriptor. A fresh process also
creates and deletes 32,768 distinct keys to check compaction. Each memory test keeps
the original 4 MiB bound. Outputs include tool hashes, commands and logs.
The dense-key process inserts and revisits 131,072 consecutive byte addresses,
then invalidates and reuses the buffer. This catches probe-chain growth that an
aligned-word corpus misses while retaining stale-handle checks.

The native stack cases compile at O0 and O2 with 64 KiB and 256 KiB byte
arrays. They check default zero initialization and accesses at both ends.
