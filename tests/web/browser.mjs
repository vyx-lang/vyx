// Optional end-to-end smoke test on Chromium's available WebGPU adapter.
import {createServer} from "node:http";
import {spawn} from "node:child_process";
import {mkdtemp, readFile, rm} from "node:fs/promises";
import {tmpdir} from "node:os";
import {join} from "node:path";

const [browser, directory] = process.argv.slice(2);
const assets = new Map([["app.wasm", "application/wasm"], ["shader.wgsl", "text/plain"],
                        ["webgpu.mjs", "text/javascript"], ["index.html", "text/html"]]);
const profile = await mkdtemp(join(tmpdir(), "vyx-web-test-"));
let resolve, reject;
const result = new Promise((ok, fail) => { resolve = ok; reject = fail; });
const server = createServer(async (req, res) => {
    const url = new URL(req.url, "http://localhost");
    if (url.pathname === "/report") {
        res.end();
        if (url.searchParams.get("state") === "ready") resolve();
        else reject(new Error(url.searchParams.get("detail") || "browser render failed"));
        return;
    }
    const name = url.pathname.slice(1) || "index.html";
    if (!assets.has(name)) { res.writeHead(404).end(); return; }
    try {
        const data = await readFile(join(directory, name));
        res.writeHead(200, {"Content-Type": assets.get(name)});
        res.write(data);
        if (name === "index.html") res.write(`<script>
            const report = () => {
                if (document.body.dataset.state) fetch("/report?" + new URLSearchParams({
                    state: document.body.dataset.state, detail: document.querySelector("#diagnostic").textContent
                }));
            };
            new MutationObserver(report).observe(document.body, {attributes:true});
            report();
        </script>`);
        res.end();
    } catch (error) { res.end(); reject(error); }
});
await new Promise(resolve => server.listen(0, "127.0.0.1", resolve));
const child = spawn(browser, ["--headless", "--no-first-run", "--no-default-browser-check",
    "--enable-unsafe-webgpu", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist", "--enable-gpu",
    "--user-data-dir=" + profile, "http://127.0.0.1:" + server.address().port], {windowsHide:true, stdio:"ignore"});
const closed = new Promise(resolve => child.once("close", resolve));
child.on("error", reject);
child.on("exit", code => reject(new Error("browser exited early: " + code)));
const timer = setTimeout(() => reject(new Error("browser render timed out")), 45000);
try {
    await result;
} finally {
    clearTimeout(timer);
    child.kill();
    await closed;
    server.closeAllConnections();
    server.close();
    await rm(profile, {recursive:true, force:true, maxRetries:6, retryDelay:250});
}
