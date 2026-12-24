import assert from "node:assert/strict";
import {readFile} from "node:fs/promises";

const module = new WebAssembly.Module(await readFile(process.argv[2]));
assert.deepEqual(WebAssembly.Module.imports(module), []);
const {exports: api} = new WebAssembly.Instance(module, {});
assert.equal(api.exercise(), 42);
const warmed = api.memory.buffer.byteLength;
for (let i = 0; i < 100; ++i) assert.equal(api.exercise(), 42);
assert.equal(api.memory.buffer.byteLength, warmed, "completed coroutine storage must be reused");

const now = api.host_time();
assert.equal(api.host_begin(), 1);
assert.equal(api.host_poll(now), 1);
assert.equal(api.host_count(), 0);
assert.equal(api.host_next(), now + 3n);
assert.equal(api.host_poll(now + 2n), 0);
assert.equal(api.host_count(), 0);
assert.equal(api.host_poll(now + 3n), 1);
assert.equal(api.host_count(), 1);
assert.equal(api.host_next(), 0n);
console.log("Bare Wasm: 100 heap-frame async, promise, cancellation and detach cycles; no host imports");
