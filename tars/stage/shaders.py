"""GLSL 3.30 shaders for the TARS stage.

Lighting is a small physically based model: GGX specular from a shadowed
key light and an unshadowed rim light, plus an analytic "studio"
environment (two tall softboxes and an overhead strip) for the long
vertical reflections that make brushed aluminium read as metal. Edges are
rounded per fragment (rounded-box normals) so the slabs catch highlights
on their bevels without extra geometry. All surface detail (brush grain,
panel grooves, bolts, vent slots, grime, edge wear) is procedural.
"""

COMMON = """
const float PI = 3.14159265;
uniform vec3 uEye;
uniform vec3 uKeyDir;      // towards the light
uniform vec3 uKeyColor;
uniform vec3 uRimDir;
uniform vec3 uRimColor;
uniform vec3 uAccent;      // state colour (subtle)
uniform float uExposure;

float hash12(vec2 p) {
    vec3 p3 = fract(vec3(p.xyx) * 0.1031);
    p3 += dot(p3, p3.yzx + 33.33);
    return fract((p3.x + p3.y) * p3.z);
}
float vnoise(vec2 p) {
    vec2 i = floor(p), f = fract(p);
    vec2 u = f * f * (3.0 - 2.0 * f);
    return mix(mix(hash12(i), hash12(i + vec2(1, 0)), u.x),
               mix(hash12(i + vec2(0, 1)), hash12(i + vec2(1, 1)), u.x), u.y);
}
float fbm(vec2 p) {
    float s = 0.0, a = 0.5;
    for (int i = 0; i < 4; i++) { s += a * vnoise(p); p *= 2.03; a *= 0.5; }
    return s;
}

// Studio environment: dark room, two tall softboxes, an overhead strip.
vec3 studio(vec3 d, float rough) {
    float soft = 0.06 + rough * 0.55;
    float el = d.y;
    float az = atan(d.x, d.z);
    vec3 col = mix(vec3(0.010, 0.011, 0.013), vec3(0.045, 0.050, 0.058), smoothstep(-0.2, 0.9, el));
    float boxV = smoothstep(-0.25 - soft, -0.25 + soft * 0.3, el) * (1.0 - smoothstep(0.75, 0.75 + soft, el));
    float left = 1.0 - smoothstep(0.10, 0.10 + soft, abs(az + 1.05));
    float right = 1.0 - smoothstep(0.07, 0.07 + soft, abs(az - 1.25));
    float back = 1.0 - smoothstep(0.16, 0.16 + soft, abs(abs(az) - 2.75));
    col += vec3(1.55, 1.50, 1.42) * left * boxV;
    col += vec3(0.75, 0.82, 0.95) * right * boxV;
    col += vec3(0.35, 0.40, 0.48) * back * boxV;
    // Broad, dim frontal fill (camera side) so faces toward the viewer read.
    float front = (1.0 - smoothstep(0.55, 0.55 + soft + 0.5, abs(az - 0.35))) * smoothstep(-0.35, 0.1, el) * (1.0 - smoothstep(0.6, 0.95, el));
    col += vec3(0.30, 0.31, 0.33) * front;
    float top = smoothstep(0.86 - soft, 0.93, el) * (1.0 - smoothstep(0.25, 0.25 + soft, abs(d.x)));
    col += vec3(1.2) * top;
    float floorBounce = smoothstep(0.0, -0.4, el);
    col = mix(col, vec3(0.018, 0.019, 0.021), floorBounce);
    return col;
}

float D_GGX(float NoH, float a) {
    float a2 = a * a;
    float d = NoH * NoH * (a2 - 1.0) + 1.0;
    return a2 / (PI * d * d);
}
float V_Smith(float NoV, float NoL, float a) {
    float k = a * 0.5;
    return 0.25 / ((NoV * (1.0 - k) + k) * (NoL * (1.0 - k) + k));
}
vec3 F_Schlick(vec3 f0, float VoH) {
    return f0 + (1.0 - f0) * pow(1.0 - VoH, 5.0);
}
vec3 envBRDF(vec3 f0, float rough, float NoV) {
    const vec4 c0 = vec4(-1, -0.0275, -0.572, 0.022);
    const vec4 c1 = vec4(1, 0.0425, 1.04, -0.04);
    vec4 r = rough * c0 + c1;
    float a004 = min(r.x * r.x, exp2(-9.28 * NoV)) * r.x + r.y;
    vec2 ab = vec2(-1.04, 1.04) * a004 + r.zw;
    return f0 * ab.x + ab.y;
}

vec3 directLight(vec3 N, vec3 V, vec3 L, vec3 radiance, vec3 base, float metal, float rough) {
    vec3 H = normalize(V + L);
    float NoL = max(dot(N, L), 0.0);
    if (NoL <= 0.0) return vec3(0.0);
    float NoV = max(dot(N, V), 1e-3);
    float a = max(rough * rough, 0.002);
    vec3 f0 = mix(vec3(0.04), base, metal);
    vec3 F = F_Schlick(f0, max(dot(V, H), 0.0));
    vec3 spec = D_GGX(max(dot(N, H), 0.0), a) * V_Smith(NoV, NoL, a) * F;
    vec3 diff = (1.0 - F) * (1.0 - metal) * base / PI;
    return (diff + spec) * radiance * NoL;
}

vec3 ambientLight(vec3 N, vec3 V, vec3 base, float metal, float rough, float ao) {
    float NoV = max(dot(N, V), 1e-3);
    vec3 f0 = mix(vec3(0.04), base, metal);
    vec3 R = reflect(-V, N);
    vec3 spec = studio(R, rough) * envBRDF(f0, rough, NoV);
    vec3 irr = mix(vec3(0.020, 0.021, 0.024), vec3(0.11, 0.115, 0.125), N.y * 0.5 + 0.5);
    vec3 diff = irr * base * (1.0 - metal);
    return (diff + spec) * ao;
}

vec3 tonemap(vec3 c) {
    c *= uExposure;
    c = (c * (2.51 * c + 0.03)) / (c * (2.43 * c + 0.59) + 0.14);   // ACES fit
    return pow(clamp(c, 0.0, 1.0), vec3(1.0 / 2.2));
}
"""

ROBOT_VS = """
#version 330 core
layout(location = 0) in vec3 aPos;
layout(location = 1) in vec3 aNormal;
uniform mat4 uModel;
uniform mat4 uViewProj;
uniform mat4 uLightVP;
uniform vec3 uHalf;
out vec3 vWorld;
out vec3 vLocal;
out vec3 vLocalN;
out vec4 vLightPos;
void main() {
    vec3 p = aPos * uHalf;
    vLocal = p;
    vLocalN = aNormal;
    vec4 w = uModel * vec4(p, 1.0);
    vWorld = w.xyz;
    vLightPos = uLightVP * w;
    gl_Position = uViewProj * w;
}
"""

ROBOT_FS = """
#version 330 core
in vec3 vWorld;
in vec3 vLocal;
in vec3 vLocalN;
in vec4 vLightPos;
out vec4 fragColor;

uniform mat4 uModel;
uniform vec3 uHalf;
uniform int uMaterial;     // 0 body 1 trim 2 grille 3 screen 4 rubber 5 chrome
uniform int uShape;        // 0 box 1 cylinder
uniform int uBlock;
uniform float uReflect;    // 1 when drawing the floor reflection
uniform float uGlow;
uniform float uAlert;
uniform sampler2DShadow uShadow;
uniform sampler2D uScreen;
""" + COMMON + """
float shadowAt(vec4 lp, float NoL) {
    vec3 p = lp.xyz / lp.w * 0.5 + 0.5;
    if (p.x < 0.0 || p.x > 1.0 || p.y < 0.0 || p.y > 1.0) return 1.0;
    float bias = 0.0006 + 0.0018 * (1.0 - NoL);
    float s = 0.0;
    vec2 texel = vec2(1.0 / 2048.0);
    for (int x = -2; x <= 2; x++)
        for (int y = -2; y <= 2; y++)
            s += texture(uShadow, vec3(p.xy + vec2(x, y) * texel * 1.25, p.z - bias));
    return s / 25.0;
}

void main() {
    if (uReflect > 0.5 && vWorld.y > 0.001) discard;
    vec3 n = vLocalN;
    if (uShape == 0) {
        // Rounded-box normal: flat faces, bevelled edges.
        float r = (uMaterial == 0) ? 0.0055 : 0.0012;
        vec3 inner = max(uHalf - vec3(r), vec3(0.0));
        vec3 d = vLocal - clamp(vLocal, -inner, inner);
        if (dot(d, d) > 1e-12) n = normalize(d);
    }
    // Face coordinates for procedural detail (u across, v along the slab).
    vec3 an = abs(vLocalN);
    vec2 uv = an.z > 0.5 ? vLocal.xy : (an.x > 0.5 ? vLocal.zy : vLocal.xz);
    vec2 halfUV = an.z > 0.5 ? uHalf.xy : (an.x > 0.5 ? uHalf.zy : uHalf.xz);
    float seed = float(uBlock) * 17.13;

    vec3 base = vec3(0.60, 0.61, 0.62);
    float metal = 1.0, rough = 0.34, ao = 1.0;
    vec3 emissive = vec3(0.0);

    if (uMaterial == 0) {
        // Brushed aluminium: fine grain along the slab, sparse scratches, grime low down.
        float grain = vnoise(vec2(uv.x * 1400.0 + seed, uv.y * 9.0)) * 0.6 + vnoise(vec2(uv.x * 380.0, uv.y * 3.0 + seed)) * 0.4;
        float blotch = fbm(uv * 9.0 + seed);
        base = vec3(0.50, 0.512, 0.525);
        base *= 0.86 + 0.16 * grain;
        base *= 0.90 + 0.14 * blotch;
        metal = 0.72;
        rough = 0.36 + 0.14 * grain + 0.12 * blotch;
        float scratch = smoothstep(0.985, 1.0, vnoise(vec2(uv.x * 60.0 + uv.y * 25.0, uv.y * 300.0 + seed)));
        rough = mix(rough, 0.15, scratch);
        float grime = 1.0 - smoothstep(0.0, 0.22, vWorld.y + (uReflect > 0.5 ? 2.0 * -vWorld.y : 0.0));
        base *= 1.0 - 0.35 * grime * fbm(uv * 14.0 + seed);
        // Edge wear: bevels are polished.
        float edge = 1.0 - smoothstep(0.0, 0.006, min(halfUV.x - abs(uv.x), halfUV.y - abs(uv.y)));
        base = mix(base, vec3(0.80, 0.80, 0.79), edge * 0.5);
        // Panel grooves across the slab and corner bolts on the broad faces.
        float g = 0.0;
        for (int k = 0; k < 2; k++) {
            float gy = halfUV.y * (k == 0 ? 0.55 : -0.80);
            g = max(g, 1.0 - smoothstep(0.0006, 0.0016, abs(uv.y - gy)));
        }
        if (an.y < 0.5) {
            base *= 1.0 - 0.75 * g;
            ao *= 1.0 - 0.6 * g;
            vec2 bolt = vec2(halfUV.x - 0.011, halfUV.y - 0.012);
            vec2 q = abs(uv) - bolt;
            float bd = length(q);
            if (bd < 0.0042) {
                base = vec3(0.42, 0.43, 0.44);
                rough = 0.42;
                ao *= smoothstep(0.0028, 0.0042, bd) * 0.5 + 0.5;
            }
        }
    } else if (uMaterial == 1) {
        base = vec3(0.34, 0.345, 0.35) * (0.9 + 0.2 * fbm(uv * 20.0));
        metal = 0.8;
        rough = 0.52 + 0.1 * vnoise(uv * 300.0);
    } else if (uMaterial == 2) {
        // Vent grille: horizontal slots.
        float slot = smoothstep(0.42, 0.50, abs(fract(uv.y * 70.0) - 0.5) * 2.0);
        base = mix(vec3(0.012), vec3(0.20, 0.205, 0.21), slot);
        metal = mix(0.0, 0.9, slot);
        rough = 0.55;
        ao = mix(0.25, 1.0, slot);
    } else if (uMaterial == 3) {
        base = vec3(0.01);
        metal = 0.0;
        rough = 0.06;
        if (an.z > 0.5) {
            vec2 suv = vLocal.xy / uHalf.xy * 0.5 + 0.5;
            if (vLocalN.z < 0.0) suv.x = 1.0 - suv.x;
            vec2 atlas = vec2((float(uBlock) + suv.x) / 4.0, 1.0 - suv.y);
            vec3 tex = texture(uScreen, atlas).rgb;
            float scan = 0.88 + 0.12 * sin(suv.y * 420.0);
            emissive = tex * scan * (1.6 * uGlow) + vec3(0.006, 0.008, 0.010) * uGlow;
            emissive += vec3(uAlert) * 0.35;
            float bezel = smoothstep(0.0, 0.04, min(min(suv.x, 1.0 - suv.x), min(suv.y, 1.0 - suv.y)));
            emissive *= bezel;
        }
    } else if (uMaterial == 4) {
        base = vec3(0.035);
        metal = 0.0;
        rough = 0.85;
    } else {
        base = vec3(0.78, 0.78, 0.80);
        metal = 1.0;
        rough = 0.16;
    }

    vec3 N = normalize(mat3(uModel) * n);
    vec3 V = normalize(uEye - vWorld);
    if (dot(N, V) < 0.0 && uShape == 1) N = -N;
    float NoL = max(dot(N, uKeyDir), 0.0);
    float sh = uReflect > 0.5 ? 1.0 : shadowAt(vLightPos, NoL);
    vec3 col = directLight(N, V, uKeyDir, uKeyColor * sh, base, metal, rough);
    col += directLight(N, V, uRimDir, uRimColor, base, metal, rough);
    col += ambientLight(N, V, base, metal, rough, ao);
    col += emissive;
    // Accent: a faint state-coloured bounce from below.
    col += uAccent * 0.025 * max(0.0, -N.y + 0.2) * (1.0 - metal * 0.5);

    if (uReflect > 0.5) col *= 0.55 * exp(vWorld.y * 2.6);
    fragColor = vec4(tonemap(col), 1.0);
}
"""

SHADOW_VS = """
#version 330 core
layout(location = 0) in vec3 aPos;
uniform mat4 uModel;
uniform mat4 uLightVP;
uniform vec3 uHalf;
void main() { gl_Position = uLightVP * uModel * vec4(aPos * uHalf, 1.0); }
"""

SHADOW_FS = """
#version 330 core
void main() {}
"""

FLOOR_VS = """
#version 330 core
layout(location = 0) in vec3 aPos;
uniform mat4 uViewProj;
uniform mat4 uLightVP;
out vec3 vWorld;
out vec4 vLightPos;
void main() {
    vec3 p = vec3(aPos.x * 14.0, 0.0, aPos.z * 14.0);
    vWorld = p;
    vLightPos = uLightVP * vec4(p, 1.0);
    gl_Position = uViewProj * vec4(p, 1.0);
}
"""

FLOOR_FS = """
#version 330 core
in vec3 vWorld;
in vec4 vLightPos;
out vec4 fragColor;
uniform sampler2DShadow uShadow;
uniform vec3 uRobot;       // robot position on the floor
uniform vec3 uBgColor;
uniform float uGrid;
""" + COMMON + """
void main() {
    vec3 p = vLightPos.xyz / vLightPos.w * 0.5 + 0.5;
    float sh = 1.0;
    if (p.x > 0.0 && p.x < 1.0 && p.y > 0.0 && p.y < 1.0) {
        sh = 0.0;
        for (int x = -2; x <= 2; x++)
            for (int y = -2; y <= 2; y++)
                sh += texture(uShadow, vec3(p.xy + vec2(x, y) / 1100.0, p.z - 0.0015));
        sh /= 25.0;
    }
    vec3 N = vec3(0.0, 1.0, 0.0);
    vec3 V = normalize(uEye - vWorld);
    float tile = fbm(vWorld.xz * 3.0);
    vec3 base = vec3(0.035, 0.037, 0.040) * (0.85 + 0.3 * tile);
    float rough = 0.42 + 0.2 * tile;
    vec3 col = directLight(N, V, uKeyDir, uKeyColor * sh, base, 0.0, rough);
    col += ambientLight(N, V, base, 0.0, rough, 1.0) * 0.6;
    // Contact occlusion under the slabs.
    vec2 rel = vWorld.xz - uRobot.xz;
    float contact = exp(-dot(rel * vec2(4.5, 6.5), rel * vec2(4.5, 6.5)));
    col *= 1.0 - 0.55 * contact;
    // Deck plating seams.
    vec2 g = abs(fract(vWorld.xz * 1.25) - 0.5);
    float seam = 1.0 - smoothstep(0.0, 0.006, min(g.x, g.y));
    col = mix(col, col * 0.35 + uAccent * 0.004, seam * uGrid);
    float dist = length(vWorld.xz - uRobot.xz);
    float fog = smoothstep(1.2, 7.0, dist);
    float NoV = max(dot(N, V), 0.0);
    float fres = 0.04 + 0.96 * pow(1.0 - NoV, 5.0);
    float alpha = clamp(0.80 - 0.25 * fres + fog, 0.0, 1.0);
    vec3 outc = mix(tonemap(col), uBgColor, fog);
    fragColor = vec4(outc, alpha);
}
"""

BG_VS = """
#version 330 core
out vec2 vUV;
void main() {
    vec2 p = vec2((gl_VertexID << 1) & 2, gl_VertexID & 2);
    vUV = p;
    gl_Position = vec4(p * 2.0 - 1.0, 0.999, 1.0);
}
"""

BG_FS = """
#version 330 core
in vec2 vUV;
out vec4 fragColor;
uniform vec3 uBgColor;
uniform vec3 uAccent;
uniform float uAspect;
float hash(vec2 p) { return fract(sin(dot(p, vec2(12.9898, 78.233))) * 43758.5453); }
void main() {
    vec2 c = (vUV - vec2(0.5, 0.58)) * vec2(uAspect, 1.0);
    float glow = exp(-dot(c, c) * 2.2);
    vec3 col = uBgColor * (0.55 + 0.75 * glow) + uAccent * 0.012 * glow;
    col *= mix(0.65, 1.0, smoothstep(0.0, 0.6, vUV.y));
    col += (hash(gl_FragCoord.xy) - 0.5) / 255.0;    // dither against banding
    fragColor = vec4(col, 1.0);
}
"""
