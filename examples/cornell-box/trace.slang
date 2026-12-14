// Progressive Monte Carlo renderer. Units are half the room width.
struct Frame {
    uint size, first, count, depth, seed, side;
};
struct Pixel {
    uint3 whole;
    uint samples;
    uint3 fraction;
    uint rgba;
};
[[vk::push_constant]] ConstantBuffer<Frame> frame;
[[vk::binding(0,0)]] RWStructuredBuffer<Pixel> film;

static const float PI = 3.141592653589793;
static const float EPS = 0.000025;
static const float2 LAMP = float2(0.47, 0.38);
static const float3 EMISSION = float3(16.0, 14.7, 12.7);
static const float3 WHITE = float3(0.735, 0.73, 0.72);
static const float3 RED = float3(0.63, 0.055, 0.042);
static const float3 GREEN = float3(0.095, 0.465, 0.105);

uint mixBits(uint v) {
    v ^= v >> 16;
    v *= 0x7feb352du;
    v ^= v >> 15;
    v *= 0x846ca68bu;
    return v ^ (v >> 16);
}

float unitFloat(uint bits) {
    return (float(bits >> 9) + 0.5) * (1.0 / 8388608.0);
}

float random1(inout uint state) {
    state = state * 747796405u + 2891336453u;
    uint word = ((state >> ((state >> 28u) + 4u)) ^ state) * 277803737u;
    return unitFloat((word >> 22u) ^ word);
}

float2 random2(inout uint state) {
    float x = random1(state);
    float y = random1(state);
    return float2(x, y);
}

// Owen-style scrambling in reversed bit order preserves stratification.
uint scramble(uint v, uint seed) {
    v = reversebits(v);
    v ^= v * 0x3d20adeau;
    v += seed;
    v *= (seed >> 16u) | 1u;
    v ^= v * 0x05526c56u;
    v ^= v * 0x53a22864u;
    return reversebits(v);
}

// Four Sobol dimensions for the pixel and first area-light sample.
// Direction numbers follow x+1, x^2+x+1 and x^3+x+1 respectively.
float4 sobol(uint index, uint seed) {
    uint i = index;
    uint3 value = 0;
    uint b = 0x80000000u;
    uint2 c = uint2(b, 0xc0000000u);
    uint3 d = uint3(c, 0x20000000u);
    while (i != 0) {
        if ((i & 1u) != 0) value ^= uint3(b, c.x, d.x);
        i >>= 1;
        b ^= b >> 1;
        c = uint2(c.y, c.x ^ (c.x >> 2) ^ c.y);
        d = uint3(d.y, d.z, d.x ^ (d.x >> 3) ^ d.y);
    }
    return float4(unitFloat(scramble(reversebits(index), seed)),
                  unitFloat(scramble(value.x, mixBits(seed + 1u))),
                  unitFloat(scramble(value.y, mixBits(seed + 2u))),
                  unitFloat(scramble(value.z, mixBits(seed + 3u))));
}

struct Ray { float3 o, d; };
struct Hit {
    float t;
    float3 n, albedo;
    bool lamp;
};

float3 reciprocal(float3 d) {
    // Avoid 0 * infinity on a slab boundary.
    return select(d < 0.0, -1.0, 1.0) / max(abs(d), 1e-12);
}

// Transform a ray into the box's local frame. Return the entry face in
// room coordinates. Both camera and shadow rays start outside the solids.
float boxDistance(Ray r, float3 center, float3 halfSize, float2 u, out float3 normal) {
    float2 v = float2(-u.y, u.x);
    float3 delta = r.o - center;
    float3 p = float3(dot(delta.xz, u), delta.y, dot(delta.xz, v));
    float3 d = float3(dot(r.d.xz, u), r.d.y, dot(r.d.xz, v));
    float3 inv = reciprocal(d);
    float3 ta = (-halfSize - p) * inv;
    float3 tb = ( halfSize - p) * inv;
    float3 a = min(ta,tb);
    float3 b = max(ta,tb);
    float enter = max(a.x, max(a.y, a.z));
    float leave = min(b.x, min(b.y, b.z));
    if (enter == a.x) normal = -sign(d.x) * float3(u.x, 0, u.y);
    else if (enter == a.y) normal = float3(0, -sign(d.y), 0);
    else normal = -sign(d.z) * float3(v.x, 0, v.y);
    return (enter > 0.0 && enter <= leave) ? enter : 1e20;
}

float boxes(Ray ray, out float3 normal) {
    float3 a, b;
    float t0 = boxDistance(ray, float3(-0.33, 0.30, 0.61), float3(0.30, 0.30, 0.30),
                           float2(0.95630476, 0.29237170), a);
    float t1 = boxDistance(ray, float3(0.34, 0.60, 1.27), float3(0.30, 0.60, 0.30),
                           float2(0.95630476,-0.29237170), b);
    normal = t0 < t1 ? a : b;
    return min(t0,t1);
}

// The front (z = 0) is open. A patch in the ceiling emits downwards.
bool intersectRoom(Ray ray, out Hit hit) {
    float3 plane = select(ray.d < 0.0, float3(-1,0,0), float3(1,2,2));
    float3 t = (plane - ray.o) * reciprocal(ray.d);
    float3 n;
    float block = boxes(ray,n);
    hit.t = min(block, min(t.z, min(t.x,t.y)));
    hit.albedo = WHITE;
    hit.lamp = false;
    hit.n = n;
    if (hit.t == block) return true;
    if (hit.t == t.z) {
        hit.n = float3(0,0,-1);
        return ray.d.z > 0;
    }
    if (hit.t == t.x) {
        hit.n = float3(-sign(ray.d.x),0,0);
        hit.albedo = ray.d.x < 0 ? RED : GREEN;
    } else {
        hit.n = float3(0,-sign(ray.d.y),0);
        float2 p = ray.o.xz + ray.d.xz * hit.t;
        hit.lamp = ray.d.y > 0 && all(abs(p - float2(0,1)) < LAMP * 0.5);
    }
    return true;
}

float3 cosineDirection(float3 n, float2 xi) {
    float3 h = abs(n.y) < 0.9 ? float3(0,1,0) : float3(0,0,1);
    float3 tangent = normalize(cross(h,n));
    float3 bitangent = cross(n,tangent);
    float phi = 2 * PI * xi.x;
    return (tangent * cos(phi) + bitangent * sin(phi)) * sqrt(xi.y) + n * sqrt(1.0 - xi.y);
}

float powerWeight(float pdf, float other) {
    float a = pdf * pdf;
    return a / (a + other * other);
}

// Both densities are per steradian at the shading point.
float lightPdf(float distanceSquared, float cosLight) {
    return distanceSquared / (LAMP.x * LAMP.y * cosLight);
}

float3 directLight(float3 origin, float3 normal, float2 xi, bool last) {
    float2 p = (xi - 0.5) * LAMP + float2(0,1);
    float3 toLamp = float3(p.x, 2, p.y) - origin;
    float dist2 = dot(toLamp,toLamp);
    Ray shadow = { origin, toLamp * rsqrt(dist2) };
    float cosine = dot(shadow.d, normal);
    if (cosine <= 0.0 || shadow.d.y <= 0.0) return 0.0;
    float3 ignored;
    if (boxes(shadow,ignored) < sqrt(dist2)) return 0.0;
    float pLight = lightPdf(dist2,shadow.d.y);
    float pDiffuse = cosine / PI;
    float weight = last ? 1.0 : powerWeight(pLight,pDiffuse);
    return EMISSION * (weight * pDiffuse / pLight);
}

float3 trace(uint2 pixel, uint sampleID, uint key) {
    float4 xi = sobol(sampleID,key);
    float2 screen = ((float2(pixel) + xi.xy) / float(frame.size) * 2.0 - 1.0);
    Ray ray = { float3(0,1,-2.92), normalize(float3(screen * float2(0.338,-0.338),1)) };
    uint rng = mixBits(sampleID ^ mixBits(key + 0x924d38abu));
    float3 beta = 1.0;
    float3 radiance = 0.0;
    float previousPdf = 0.0;

    [loop]
    for (uint bounce = 0; bounce < frame.depth; ++bounce) {
        Hit hit;
        if (!intersectRoom(ray,hit)) break;
        if (hit.lamp) {
            // A diffuse ray and explicit area sampling can reach the same lamp.
            float weight = bounce == 0 ? 1.0 : powerWeight(previousPdf, lightPdf(hit.t * hit.t,ray.d.y));
            radiance += beta * EMISSION * weight;
            break;
        }
        ray.o += ray.d * hit.t + hit.n * EPS;
        beta *= hit.albedo;
        bool last = (bounce + 1 == frame.depth);
        float2 lightUV;
        if (bounce == 0) lightUV = xi.zw;
        else lightUV = random2(rng);
        radiance += beta * directLight(ray.o,hit.n,lightUV,last);
        if (last) break;

        if (bounce >= 3) {
            float survival = clamp(max(beta.x,max(beta.y,beta.z)),0.05,0.95);
            if (random1(rng) >= survival) break;
            beta /= survival;
        }
        ray.d = cosineDirection(hit.n, random2(rng));
        previousPdf = max(0.0, dot(ray.d,hit.n)) / PI;
    }
    return radiance;
}

// Apply the display transform only after averaging scene-linear radiance.
uint packDisplay(float3 linearRGB) {
    float3 x = linearRGB * 2.65;
    float3 mapped = saturate(x * (1.0 + x / 16.0) / (1.0 + x));
    float3 srgb = select(mapped <= 0.0031308, 12.92 * mapped, 1.055 * pow(mapped,1.0 / 2.4) - 0.055);
    uint3 c = uint3(saturate(srgb) * 255.0 + 0.5);
    return c.r | (c.g << 8) | (c.b << 16) | 0xff000000u;
}

[shader("compute")]
[numthreads(8,8,1)]
void traceCS(uint3 tid : SV_DispatchThreadID) {
    if (any(tid.xy >= frame.size)) return;
    uint index = tid.y * frame.size + tid.x;
    uint key = mixBits(index ^ mixBits(frame.seed));
    Pixel p;
    if (frame.first == 0) {
        p.whole = 0;
        p.fraction = 0;
        p.samples = 0;
    } else {
        p = film[index];
    }
    // Unsigned Q32.32 per channel. Explicit carry avoids reassociation of
    // floating point compensation and works without Vulkan shaderInt64.
    [loop]
    for (uint j = 0; j < frame.count; ++j) {
        float3 value = trace(tid.xy, frame.first + j, key);
        // The CLI caps samples at 2^20. Bound each contribution so no
        // channel can overflow. Flag invalid paths for the readback check.
        if (!all(value >= 0.0) || !all(value < 4096.0)) {
            p.samples |= 0x80000000u;
            value = 0.0;
        }
        uint3 lo = uint3(round(frac(value) * 4294967296.0));
        uint3 next = p.fraction + lo;
        p.whole += uint3(value) + select(next < p.fraction, 1u, 0u);
        p.fraction = next;
        p.samples++;
    }
    float3 sum = float3(p.whole) + float3(p.fraction) * (1.0 / 4294967296.0);
    p.rgba = packDisplay(sum / float(p.samples));
    film[index] = p;
}
