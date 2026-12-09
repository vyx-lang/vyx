import assert from "node:assert/strict";
import {readFile} from "node:fs/promises";
import {WASI} from "node:wasi";

const [mode, path] = process.argv.slice(2);
const bytes = await readFile(path);
if (mode === "webgpu") {
    const {instance} = await WebAssembly.instantiate(bytes, {});
    assert.equal(instance.exports.main(0, 0), 0);
} else {
    const wasi = new WASI({version: "preview1", args: ["command", "argument"], returnOnExit: true});
    const {instance} = await WebAssembly.instantiate(bytes, {wasi_snapshot_preview1: wasi.wasiImport});
    assert.equal(wasi.start(instance), 42);
}
