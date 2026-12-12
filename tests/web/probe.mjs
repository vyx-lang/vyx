import assert from "node:assert/strict";
import {readFile} from "node:fs/promises";

const [mode, path] = process.argv.slice(2);
const bytes = await readFile(path);
if (mode === "webgpu") {
    const {instance} = await WebAssembly.instantiate(bytes, {});
    assert.equal(instance.exports.main(0, 0), 0);
} else if (mode === "text_views") {
    const {module, instance} = await WebAssembly.instantiate(bytes, {});
    assert.deepEqual(WebAssembly.Module.imports(module), []);
    const {scalar, checked_count} = instance.exports;
    const input = "A界🌱Z";
    const boundaries = [0, 1, 4, 8, 9];
    const chars = Array.from(input);
    for (let start = 0; start <= 10; ++start) {
        for (let end = 0; end <= 10; ++end) {
            const i = boundaries.indexOf(start);
            const j = boundaries.indexOf(end);
            const valid = i >= 0 && j >= i;
            assert.equal(checked_count(start, end), valid ? j - i : -1);
            if (valid) {
                for (let n = 0; n < j - i; ++n) {
                    assert.equal(scalar(start, end, n), chars[i + n].codePointAt(0));
                }
            }
            // An invalid range traps before indexing. On a valid range,
            // the first character beyond the end must trap too.
            assert.throws(() => scalar(start, end, valid ? j - i : 0), WebAssembly.RuntimeError);
        }
    }
    assert.throws(() => scalar(0, -1, 0), WebAssembly.RuntimeError);
    assert.throws(() => scalar(0, 9, -1), WebAssembly.RuntimeError);
} else if (mode === "local_statics") {
    const {module, instance} = await WebAssembly.instantiate(bytes, {});
    assert.deepEqual(WebAssembly.Module.imports(module), []);
    const api = instance.exports;
    api.__wasm_call_ctors();

    assert.equal(api.init_count(), 0);
    assert.equal(api.bump(40), 41);
    assert.equal(api.init_count(), 1);
    assert.equal(api.bump(900), 42);
    assert.equal(api.bump(-100), 43);
    assert.equal(api.init_count(), 1);

    assert.equal(api.retry_count(), 0);
    assert.equal(api.try_init(-5), -5);
    assert.equal(api.retry_count(), 1);
    assert.equal(api.try_init(-7), -7);
    assert.equal(api.retry_count(), 2);
    assert.equal(api.try_init(73), 73);
    assert.equal(api.retry_count(), 3);
    assert.equal(api.try_init(-11), 73);
    assert.equal(api.retry_count(), 3);

    assert.throws(() => api.recurse(), {name: "RuntimeError", message: /unreachable/});

    const fresh = new WebAssembly.Instance(module).exports;
    fresh.__wasm_call_ctors();
    assert.equal(fresh.init_count(), 0);
    assert.equal(fresh.bump(-1), 0);
    assert.equal(fresh.bump(900), 1);
    assert.equal(fresh.init_count(), 1);
} else {
    const {WASI} = await import("node:wasi");
    const wasi = new WASI({version: "preview1", args: ["command", "argument"], returnOnExit: true});
    const {instance} = await WebAssembly.instantiate(bytes, {wasi_snapshot_preview1: wasi.wasiImport});
    assert.equal(wasi.start(instance), 42);
}
