// Preview a WGSL vertex/fragment pair alongside the compiled WebAssembly entry point.
export async function render(canvas, wasmURL, shaderURL) {
    if (!navigator.gpu) throw new Error("WebGPU requires a supported browser and a secure context");
    const adapter = await navigator.gpu.requestAdapter();
    if (!adapter) throw new Error("No WebGPU adapter available");
    const device = await adapter.requestDevice();
    const context = canvas.getContext("webgpu");
    if (!context) { device.destroy(); throw new Error("WebGPU canvas unavailable"); }
    try {
        const [wasmResponse, shaderResponse] = await Promise.all([fetch(wasmURL), fetch(shaderURL)]);
        for (const response of [wasmResponse, shaderResponse]) {
            if (!response.ok) throw new Error(response.url + ": HTTP " + response.status);
        }
        const format = navigator.gpu.getPreferredCanvasFormat();
        context.configure({device, format, alphaMode: "opaque"});
        const module = device.createShaderModule({code: await shaderResponse.text()});
        const info = await module.getCompilationInfo();
        const errors = info.messages.filter(message => message.type === "error");
        if (errors.length) throw new Error(errors.map(m => m.lineNum + ":" + m.linePos + " " + m.message).join("\n"));
        const pipeline = await device.createRenderPipelineAsync({
            layout: "auto",
            vertex: {module, entryPoint: "vertex_main"},
            fragment: {module, entryPoint: "fragment_main", targets: [{format}]},
            primitive: {topology: "triangle-list"}
        });
        const {instance} = await WebAssembly.instantiate(await wasmResponse.arrayBuffer(), {});
        device.pushErrorScope("validation");
        const encoder = device.createCommandEncoder();
        const pass = encoder.beginRenderPass({colorAttachments: [{
            view: context.getCurrentTexture().createView(), loadOp: "clear", storeOp: "store", clearValue: [0, 0, 0, 1]
        }]});
        pass.setPipeline(pipeline);
        const status = instance.exports.main(0, 0);
        pass.draw(3);
        pass.end();
        if (status !== 0) throw new Error("Vyx main exited with " + status);
        device.queue.submit([encoder.finish()]);
        const error = await device.popErrorScope();
        if (error) throw new Error(error.message);
        await device.queue.onSubmittedWorkDone();
        return {device, context, instance};
    } catch (error) {
        context.unconfigure();
        device.destroy();
        throw error;
    }
}
