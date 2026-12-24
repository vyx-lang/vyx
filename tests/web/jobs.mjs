import assert from "node:assert/strict";
import {readFile} from "node:fs/promises";

const module = new WebAssembly.Module(await readFile(process.argv[2]));
assert.deepEqual(WebAssembly.Module.imports(module), []);
const {exports: api} = new WebAssembly.Instance(module, {});
assert.equal(api.allocator_probe(), 42);
assert.equal(api.exercise(), 42);
const warmed = api.memory.buffer.byteLength;
for (let i = 0; i < 100; ++i) {
    assert.equal(api.exercise(), 42);
    assert.equal(api.allocator_probe(), 42);
}
assert.equal(api.memory.buffer.byteLength, warmed, "freed Wasm blocks must be reused");
console.log("Bare Wasm: 100 graph, serial ThreadPool and allocator cycles; no host imports");
