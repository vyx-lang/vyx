import assert from "node:assert/strict";
import {once} from "node:events";
import {readFile} from "node:fs/promises";
import {isMainThread, parentPort, Worker, workerData} from "node:worker_threads";

const arrived = 0;
const attempts = 1;
const release = 2;
const completed = 3;
const owner = 4;
const words = 6;
const timeout = 10_000;
const workerCount = 6;
const stackSize = 64 * 1024;

function runWorker() {
    const {module, memory, sync, index} = workerData;
    const control = new Int32Array(sync);
    const api = new WebAssembly.Instance(module, {env: {
        memory,
        before_guard() {
            Atomics.add(control, arrived, 1);
            Atomics.notify(control, arrived);
        },
        initializer_entered() {
            const attempt = Atomics.add(control, attempts, 1);
            if (attempt < 2) Atomics.store(control, owner + attempt, index);
            Atomics.notify(control, attempts);
            assert.notEqual(Atomics.wait(control, release, 0, timeout), "timed-out", "initializer was never released");
        },
    }}).exports;
    const stackTop = Number(api.__heap_base.value) + (index + 1) * stackSize;
    assert.ok(stackTop <= memory.buffer.byteLength, "each Worker needs its own linear-memory stack");
    api.__stack_pointer.value = typeof api.__heap_base.value === "bigint" ? BigInt(stackTop) : stackTop;

    parentPort.on("message", ({entry, seed}) => {
        try {
            const value = api[entry](seed);
            Atomics.add(control, completed, 1);
            parentPort.postMessage({value});
        } catch (error) {
            if (entry !== "recurse" || !(error instanceof WebAssembly.RuntimeError)) throw error;
            parentPort.postMessage({trap: error.message});
        }
    });
    parentPort.postMessage("ready");
}

async function reached(control, slot, minimum) {
    const deadline = Date.now() + timeout;
    for (;;) {
        const count = Atomics.load(control, slot);
        if (count >= minimum) return;
        const remaining = deadline - Date.now();
        assert.ok(remaining > 0, `only ${count} of ${minimum} Workers reached counter ${slot}`);
        const wait = Atomics.waitAsync(control, slot, count, remaining);
        const outcome = await wait.value;
        assert.notEqual(outcome, "timed-out", `Workers stalled at counter ${slot}`);
    }
}

function reply(worker) {
    return once(worker, "message", {signal: AbortSignal.timeout(timeout)}).then(([message]) => message);
}

function call(worker, entry, seed) {
    const result = reply(worker);
    worker.postMessage({entry, seed});
    return result;
}

async function verify(path, address) {
    const module = await WebAssembly.compile(await readFile(path));
    const imports = WebAssembly.Module.imports(module).map(({module, name}) => `${module}.${name}`).sort();
    assert.deepEqual(imports, ["env.before_guard", "env.initializer_entered", "env.memory"]);
    const pages = address === "i64" ? 32n : 32;
    const memory = new WebAssembly.Memory({initial: pages, maximum: pages, shared: true, address});
    const sync = new SharedArrayBuffer(words * Int32Array.BYTES_PER_ELEMENT);
    const control = new Int32Array(sync);
    const workers = [];
    try {
        const ready = [];
        for (let index = 0; index < workerCount; ++index) {
            const worker = new Worker(new URL(import.meta.url), {workerData: {module, memory, sync, index}});
            workers.push(worker);
            ready.push(reply(worker));
        }
        assert.deepEqual(await Promise.all(ready), Array(workerCount).fill("ready"));

        async function contend(entry, firstSeed) {
            control.fill(0);
            const first = call(workers[0], entry, firstSeed);
            await reached(control, attempts, 1);
            const pending = Promise.all(workers.slice(1).map((worker, index) => call(worker, entry, 101 + index)));
            await reached(control, arrived, workerCount);
            assert.equal(Atomics.load(control, completed), 0, "a Worker returned before publication");
            Atomics.store(control, release, 1);
            Atomics.notify(control, release);
            return [await first, ...await pending];
        }

        assert.deepEqual(await contend("read_once", 42), Array(workerCount).fill({value: 42}));
        assert.equal(Atomics.load(control, attempts), 1);
        assert.deepEqual(await Promise.all(workers.map(worker => call(worker, "read_once", 99))),
            Array(workerCount).fill({value: 42}));
        assert.equal(Atomics.load(control, attempts), 1);

        const [failed, ...retried] = await contend("try_read", -7);
        assert.deepEqual(failed, {value: -7});
        assert.equal(Atomics.load(control, attempts), 2);
        assert.equal(Atomics.load(control, owner), 0);
        const retryOwner = Atomics.load(control, owner + 1);
        assert.ok(retryOwner > 0 && retryOwner < workerCount, "a different Worker should retry initialization");
        const retained = {value: 100 + retryOwner};
        assert.deepEqual(retried, Array(workerCount - 1).fill(retained));
        assert.deepEqual(await Promise.all(workers.map(worker => call(worker, "try_read", -11))),
            Array(workerCount).fill(retained));
        assert.equal(Atomics.load(control, attempts), 2);

        assert.match((await call(workers[0], "recurse", 0)).trap, /unreachable/);
    } finally {
        await Promise.all(workers.map(worker => worker.terminate()));
    }
}

if (isMainThread) {
    await verify(process.argv[2], process.argv[3] ?? "i32");
} else {
    runWorker();
}
