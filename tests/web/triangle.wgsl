@vertex
fn vertex_main(@builtin(vertex_index) index: u32) -> @builtin(position) vec4f {
    let vertices = array<vec2f, 3>(vec2f(0, 0.8), vec2f(-0.8, -0.8), vec2f(0.8, -0.8));
    return vec4f(vertices[index], 0, 1);
}
@fragment
fn fragment_main() -> @location(0) vec4f {
    return vec4f(1, 0, 0, 1);
}
