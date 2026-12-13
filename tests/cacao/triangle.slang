struct Vertex {
    float4 position : SV_Position;
    float3 tint : COLOR0;
};

Vertex vertexColor(uint id) {
    const float2 corners[3] = {
        float2(-0.75, -0.625), float2(0.75, -0.625), float2(0.0, 0.75)
    };
    Vertex v;
    v.position = float4(corners[id % 3], 0.5, 1.0);
    v.tint = float3(id == 0 ? 1.0 : 0.0, id == 1 ? 1.0 : 0.0, id == 2 ? 1.0 : 0.0);
    return v;
}

[shader("vertex")]
Vertex mainVS(uint id : SV_VertexID) {
    return vertexColor(id);
}

// Slang lowers SV_VertexID to VertexIndex - BaseVertex on Vulkan. A
// non-indexed draw starting at zero only needs the core VertexIndex input.
[shader("vertex")]
Vertex mainVulkanVS(uint id : SV_VulkanVertexID) {
    return vertexColor(id);
}

[shader("fragment")]
float4 mainPS(Vertex v) : SV_Target0 {
    return float4(v.tint, 1.0);
}
