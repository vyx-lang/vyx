struct Vertex {
    float4 position : SV_Position;
    float3 color : COLOR0;
};

// 顶点编号和颜色一一对应，光栅化阶段自动插值。
Vertex triangleVertex(uint id) {
    const float2 positions[3] = {
        float2(0.0, 0.77), float2(-0.61, -0.64), float2(0.61, -0.64)
    };
    const float3 colors[3] = {
        float3(1.0, 0.86, 0.24), float3(1.0, 0.15, 0.45), float3(0.1, 0.76, 1.0)
    };
    Vertex v;
    v.position = float4(positions[id], 0.5, 1.0);
    v.color = colors[id];
    return v;
}

[shader("vertex")]
Vertex mainVS(uint id : SV_VertexID) {
    return triangleVertex(id);
}

[shader("vertex")]
Vertex mainVulkanVS(uint id : SV_VulkanVertexID) {
    return triangleVertex(id);
}

[shader("fragment")]
float4 mainPS(Vertex v) : SV_Target0 {
    return float4(v.color, 1.0);
}
