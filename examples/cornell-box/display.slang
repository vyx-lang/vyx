struct Frame {
    uint size, first, count, depth, seed, side;
};
[[vk::push_constant]] ConstantBuffer<Frame> frame;
// Read just the packed display color at the end of each 32-byte pixel.
[[vk::binding(0,0)]] StructuredBuffer<uint4> film;

[shader("vertex")]
float4 displayVS(uint index : SV_VulkanVertexID) : SV_Position {
    float2 p = float2((index << 1) & 2u, index & 2u);
    return float4(p * 2.0 - 1.0, 0.0, 1.0);
}

float3 loadColor(int2 xy) {
    uint2 uv = uint2(clamp(xy, 0, int(frame.size)-1));
    uint packed = film[2 * (uv.y * frame.size + uv.x) + 1].w;
    return float3(packed & 255, (packed >> 8) & 255, (packed >> 16) & 255) / 255.0;
}

[shader("fragment")]
float4 displayPS(float4 position : SV_Position) : SV_Target0 {
    float2 uv = position.xy * (float(frame.size) / float(frame.side)) - 0.5;
    int2 p = int2(floor(uv));
    float2 t = frac(uv);
    float3 a = lerp(loadColor(p), loadColor(p + int2(1,0)), t.x);
    float3 b = lerp(loadColor(p + int2(0,1)), loadColor(p + int2(1,1)), t.x);
    return float4(lerp(a,b,t.y),1.0);
}
