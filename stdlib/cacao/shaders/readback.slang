// RGBA8_UNORM offscreen color attachment to tightly packed RGBA bytes.
[[vk::binding(0, 0)]] Texture2D<float4> source;
[[vk::binding(1, 0)]] RWStructuredBuffer<uint> pixels;

[shader("compute")]
[numthreads(8, 8, 1)]
void readRGBA8(uint3 id : SV_DispatchThreadID) {
    uint width, height;
    source.GetDimensions(width, height);
    if (id.x >= width || id.y >= height) return;
    uint4 rgba = uint4(round(saturate(source.Load(int3(id.xy, 0))) * 255.0));
    pixels[id.y * width + id.x] = rgba.r | (rgba.g << 8) | (rgba.b << 16) | (rgba.a << 24);
}
