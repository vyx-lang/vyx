// One ordinary Slang graphics pipeline for every Cacao raster backend.
struct VertexInput {
    float2 position : POSITION0;
    float2 offset : TEXCOORD0;
    float4 color : COLOR0;
};
struct VertexOutput {
    float4 position : SV_Position;
    float4 color : COLOR0;
};
[shader("vertex")]
VertexOutput portableVS(VertexInput v) {
    VertexOutput o;
    o.position = float4(v.position + v.offset, 0.5, 1.0);
    o.color = v.color;
    return o;
}
[shader("fragment")]
float4 portablePS(VertexOutput v) : SV_Target0 { return v.color; }
