#version 300 es
precision highp float;

// Fragment shader for SDF raymarching (WebGL2)
// Mirrors the redesigned Python SDF character silhouettes, expressions,
// blinking, head tilt, and ambient occlusion.

in vec2 v_uv;
out vec4 fragColor;

// Camera (u_camera_fov is in DEGREES)
uniform vec3 u_camera_pos;
uniform vec3 u_camera_target;
uniform float u_camera_fov;

// Resolution & Time
uniform vec2 u_resolution;
uniform float u_time;

// Character parameters
uniform int u_style_id;
uniform vec3 u_head_radii;
uniform float u_eye_socket_radius;
uniform float u_eyeball_radius;
uniform float u_pupil_radius;
uniform float u_eye_separation;
uniform float u_eye_height;
uniform float u_eye_depth;
uniform float u_mouth_y;
uniform float u_mouth_openness;
uniform float u_mouth_width;
uniform float u_nose_length;

// Animation & Expression parameters
uniform float u_blink;
uniform vec3 u_head_tilt;
uniform float u_smile;
uniform float u_eyebrow_raise;

// Lighting
uniform vec3 u_light_dir;
uniform float u_ambient;
uniform float u_diffuse;
uniform float u_specular;
uniform float u_specular_power;

// Cel-shading
uniform bool u_cel_shading;
uniform int u_cel_bands;

// Smoothness parameters
uniform float u_eye_socket_smooth;
uniform float u_eyeball_smooth;
uniform float u_mouth_smooth;
uniform float u_nose_smooth;

const int MAX_STEPS = 72;
const float MAX_DISTANCE = 40.0;
const float EPSILON = 0.001;

// Style IDs matching characters.js
const int STYLE_HUMAN = 0;
const int STYLE_ROBOT = 1;
const int STYLE_SQUARE = 2;
const int STYLE_ALIEN = 3;
const int STYLE_CAT = 4;
const int STYLE_DOG = 5;
const int STYLE_SKULL = 6;
const int STYLE_MONSTER = 7;
const int STYLE_FISH = 8;
const int STYLE_BABY = 9;
const int STYLE_ELDER = 10;
const int STYLE_CUTE = 11;
const int STYLE_CYCLOPS = 12;

// ===== SDF Primitives =====

float sdf_sphere(vec3 p, vec3 center, float radius) {
    return length(p - center) - radius;
}

float sdf_ellipsoid(vec3 p, vec3 center, vec3 radii) {
    vec3 r = max(radii, vec3(1e-6));
    vec3 q = (p - center) / r;
    float k0 = length(q);
    if (k0 < 1e-6) return -min(min(r.x, r.y), r.z);
    float k1 = length(q / r);
    if (k1 < 1e-6) return -min(min(r.x, r.y), r.z);
    return k0 * (k0 - 1.0) / k1;
}

float sdf_rounded_box(vec3 p, vec3 center, vec3 half_size, float r) {
    vec3 s = max(half_size - vec3(r), vec3(1e-5));
    vec3 q = abs(p - center) - s;
    return length(max(q, 0.0)) + min(max(q.x, max(q.y, q.z)), 0.0) - r;
}

float sdf_capsule(vec3 p, vec3 a, vec3 b, float r) {
    vec3 pa = p - a;
    vec3 ba = b - a;
    float h = clamp(dot(pa, ba) / max(dot(ba, ba), 1e-8), 0.0, 1.0);
    return length(pa - ba * h) - r;
}

float sdf_round_cone(vec3 p, vec3 a, vec3 b, float r1, float r2) {
    vec3 ba = b - a;
    float l2 = dot(ba, ba);
    float rr = r1 - r2;
    float a2 = l2 - rr * rr;
    float il2 = 1.0 / max(l2, 1e-8);

    vec3 pa = p - a;
    float y = dot(pa, ba);
    float z = y - l2;
    vec3 cr = pa * l2 - ba * y;
    float x2 = dot(cr, cr);
    float y2 = y * y * l2;
    float z2 = z * z * l2;

    float k = sign(rr) * rr * rr * x2;
    if (sign(z) * a2 * z2 > k) return sqrt(x2 + z2) * il2 - r2;
    if (sign(y) * a2 * y2 < k) return sqrt(x2 + y2) * il2 - r1;
    return (sqrt(max(x2 * a2 * il2, 0.0)) + y * rr) * il2 - r1;
}

float sdf_torus_z(vec3 p, vec3 center, float R, float r) {
    vec3 q = p - center;
    vec2 t = vec2(length(q.xy) - R, q.z);
    return length(t) - r;
}

float sdf_smooth_union(float d1, float d2, float k) {
    if (k < 1e-6) return min(d1, d2);
    float h = clamp(0.5 + 0.5 * (d2 - d1) / k, 0.0, 1.0);
    return mix(d2, d1, h) - k * h * (1.0 - h);
}

float sdf_smooth_subtraction(float d1, float d2, float k) {
    if (k < 1e-6) return max(-d1, d2);
    float h = clamp(0.5 - 0.5 * (d2 + d1) / k, 0.0, 1.0);
    return mix(d2, -d1, h) + k * h * (1.0 - h);
}

float ellipsoid_surface_z(float x, float y, vec3 radii) {
    float u = (x / max(radii.x, 1e-4)) * (x / max(radii.x, 1e-4))
            + (y / max(radii.y, 1e-4)) * (y / max(radii.y, 1e-4));
    float inside = max(0.08, 1.0 - min(u, 0.92));
    return radii.z * sqrt(inside);
}

vec3 apply_head_tilt(vec3 p, vec3 tilt) {
    // X (nod)
    float cx = cos(tilt.x), sx = sin(tilt.x);
    p = vec3(p.x, cx * p.y - sx * p.z, sx * p.y + cx * p.z);
    // Y (turn)
    float cy = cos(tilt.y), sy = sin(tilt.y);
    p = vec3(cy * p.x + sy * p.z, p.y, -sy * p.x + cy * p.z);
    // Z (lean)
    float cz = cos(tilt.z), sz = sin(tilt.z);
    p = vec3(cz * p.x - sz * p.y, sz * p.x + cz * p.y, p.z);
    return p;
}

// ===== Scene SDF =====

float scene_sdf(vec3 world_p) {
    float max_dim = max(u_head_radii.x, max(u_head_radii.y, u_head_radii.z));
    float scale = (max_dim > 1.35) ? (1.32 / max_dim) : 1.0;

    vec3 p = apply_head_tilt(world_p, u_head_tilt) / scale;
    vec3 r = u_head_radii;

    float head;
    float eye_z;
    float mouth_z;
    float nose_z;

    // 1. Base cranium silhouette by style
    if (u_style_id == STYLE_ROBOT) {
        head = sdf_rounded_box(p, vec3(0.0), vec3(r.x * 0.92, r.y * 0.92, r.z * 0.88), 0.16);
        float ear_l = sdf_capsule(p, vec3(-r.x * 1.06, 0.05, 0.0), vec3(-r.x * 0.86, 0.05, 0.0), 0.16);
        float ear_r = sdf_capsule(p, vec3(r.x * 0.86, 0.05, 0.0), vec3(r.x * 1.06, 0.05, 0.0), 0.16);
        head = sdf_smooth_union(head, min(ear_l, ear_r), 0.04);
        float stalk = sdf_capsule(p, vec3(0.0, r.y * 0.90, 0.0), vec3(0.0, r.y * 1.32, 0.0), 0.045);
        float bulb = sdf_sphere(p, vec3(0.0, r.y * 1.38, 0.0), 0.11);
        head = sdf_smooth_union(head, sdf_smooth_union(stalk, bulb, 0.03), 0.04);
        eye_z = r.z * 0.88 - 0.03;
        mouth_z = r.z * 0.88 - 0.02;
        nose_z = r.z * 0.88 + 0.02;
    } else if (u_style_id == STYLE_SQUARE) {
        head = sdf_rounded_box(p, vec3(0.0), vec3(r.x * 0.92, r.y * 0.92, r.z * 0.88), 0.06);
        float ear_l = sdf_rounded_box(p, vec3(-r.x * 0.96, 0.0, 0.0), vec3(0.10, 0.22, 0.14), 0.02);
        float ear_r = sdf_rounded_box(p, vec3(r.x * 0.96, 0.0, 0.0), vec3(0.10, 0.22, 0.14), 0.02);
        head = sdf_smooth_union(head, min(ear_l, ear_r), 0.02);
        eye_z = r.z * 0.88 - 0.03;
        mouth_z = r.z * 0.88 - 0.02;
        nose_z = r.z * 0.88 + 0.02;
    } else if (u_style_id == STYLE_ALIEN) {
        float cranium = sdf_ellipsoid(p, vec3(0.0, 0.35, 0.0), vec3(r.x * 1.20, r.y * 0.62, r.z * 1.05));
        float jaw = sdf_round_cone(p, vec3(0.0, -r.y * 0.62, 0.05), vec3(0.0, 0.25, 0.0), 0.24, r.x * 0.92);
        head = sdf_smooth_union(cranium, jaw, 0.32);
        eye_z = ellipsoid_surface_z(u_eye_separation * 0.78, u_eye_height - 0.18, vec3(r.x * 1.15, r.y * 0.72, r.z * 1.05)) - 0.04;
        mouth_z = r.z * 0.72;
        nose_z = r.z * 0.85;
    } else if (u_style_id == STYLE_CAT) {
        head = sdf_ellipsoid(p, vec3(0.0, -0.05, 0.0), vec3(r.x * 1.04, r.y * 0.92, r.z * 0.96));
        float ear_l = sdf_round_cone(p, vec3(-0.56, 0.68, -0.02), vec3(-0.84, 1.48, 0.02), 0.34, 0.05);
        float ear_r = sdf_round_cone(p, vec3(0.56, 0.68, -0.02), vec3(0.84, 1.48, 0.02), 0.34, 0.05);
        float ein_l = sdf_round_cone(p, vec3(-0.56, 0.78, 0.20), vec3(-0.78, 1.32, 0.16), 0.16, 0.03);
        float ein_r = sdf_round_cone(p, vec3(0.56, 0.78, 0.20), vec3(0.78, 1.32, 0.16), 0.16, 0.03);
        float ears = sdf_smooth_subtraction(min(ein_l, ein_r), min(ear_l, ear_r), 0.04);
        head = sdf_smooth_union(head, ears, 0.14);
        // Whiskers
        float w1 = min(sdf_capsule(p, vec3(-0.52, 0.0, 0.68), vec3(-1.26, 0.08, 0.58), 0.028),
                       sdf_capsule(p, vec3(0.52, 0.0, 0.68), vec3(1.26, 0.08, 0.58), 0.028));
        float w2 = min(sdf_capsule(p, vec3(-0.52, -0.12, 0.72), vec3(-1.26, -0.12, 0.62), 0.028),
                       sdf_capsule(p, vec3(0.52, -0.12, 0.72), vec3(1.26, -0.12, 0.62), 0.028));
        float w3 = min(sdf_capsule(p, vec3(-0.52, -0.24, 0.68), vec3(-1.26, -0.32, 0.58), 0.028),
                       sdf_capsule(p, vec3(0.52, -0.24, 0.68), vec3(1.26, -0.32, 0.58), 0.028));
        head = sdf_smooth_union(head, min(w1, min(w2, w3)), 0.02);
        eye_z = ellipsoid_surface_z(u_eye_separation, u_eye_height, r) - 0.03;
        mouth_z = ellipsoid_surface_z(0.0, u_mouth_y, r) - 0.02;
        nose_z = ellipsoid_surface_z(0.0, -0.02, r);
    } else if (u_style_id == STYLE_DOG) {
        float cranium = sdf_ellipsoid(p, vec3(0.0, 0.05, -0.05), vec3(r.x * 0.94, r.y * 0.92, r.z * 0.94));
        float muzzle = sdf_ellipsoid(p, vec3(0.0, -0.22, r.z * 0.78), vec3(0.44, 0.30, 0.46));
        head = sdf_smooth_union(cranium, muzzle, 0.18);
        float ear_l = sdf_round_cone(p, vec3(-0.78, 0.42, 0.05), vec3(-1.08, -0.62, 0.12), 0.28, 0.18);
        float ear_r = sdf_round_cone(p, vec3(0.78, 0.42, 0.05), vec3(1.08, -0.62, 0.12), 0.28, 0.18);
        head = sdf_smooth_union(head, min(ear_l, ear_r), 0.12);
        eye_z = ellipsoid_surface_z(u_eye_separation, u_eye_height, r) - 0.02;
        mouth_z = r.z * 1.18;
        nose_z = r.z * 1.24;
    } else if (u_style_id == STYLE_SKULL) {
        float cranium = sdf_ellipsoid(p, vec3(0.0, 0.22, -0.04), vec3(r.x * 0.98, r.y * 0.72, r.z * 1.02));
        float jaw = sdf_rounded_box(p, vec3(0.0, -0.58, 0.12), vec3(0.52, 0.46, 0.62), 0.18);
        head = sdf_smooth_union(cranium, jaw, 0.16);
        float cheek_l = sdf_sphere(p, vec3(-0.78, -0.34, 0.42), 0.34);
        float cheek_r = sdf_sphere(p, vec3(0.78, -0.34, 0.42), 0.34);
        head = sdf_smooth_subtraction(min(cheek_l, cheek_r), head, 0.10);
        eye_z = ellipsoid_surface_z(u_eye_separation, u_eye_height, r) - 0.03;
        mouth_z = ellipsoid_surface_z(0.0, u_mouth_y, r) - 0.02;
        nose_z = ellipsoid_surface_z(0.0, -0.02, r);
    } else if (u_style_id == STYLE_MONSTER) {
        head = sdf_ellipsoid(p, vec3(0.0, -0.05, 0.0), r);
        float hl1 = sdf_round_cone(p, vec3(-0.62, 0.70, 0.05), vec3(-1.04, 1.25, 0.12), 0.24, 0.12);
        float hl2 = sdf_round_cone(p, vec3(-1.04, 1.25, 0.12), vec3(-0.88, 1.62, 0.22), 0.12, 0.03);
        float hr1 = sdf_round_cone(p, vec3(0.62, 0.70, 0.05), vec3(1.04, 1.25, 0.12), 0.24, 0.12);
        float hr2 = sdf_round_cone(p, vec3(1.04, 1.25, 0.12), vec3(0.88, 1.62, 0.22), 0.12, 0.03);
        float horns = min(sdf_smooth_union(hl1, hl2, 0.06), sdf_smooth_union(hr1, hr2, 0.06));
        head = sdf_smooth_union(head, horns, 0.10);
        eye_z = ellipsoid_surface_z(min(u_eye_separation, r.x * 0.52), u_eye_height, r) - 0.03;
        mouth_z = ellipsoid_surface_z(0.0, u_mouth_y, r) - 0.02;
        nose_z = ellipsoid_surface_z(0.0, -0.02, r);
    } else if (u_style_id == STYLE_FISH) {
        head = sdf_ellipsoid(p, vec3(0.0), r);
        float ft1 = sdf_round_cone(p, vec3(0.0, r.y * 0.85, 0.15), vec3(0.0, r.y * 1.48, -0.32), 0.16, 0.05);
        float ft2 = sdf_round_cone(p, vec3(0.0, r.y * 0.75, -0.15), vec3(0.0, r.y * 1.30, -0.58), 0.14, 0.04);
        float fl = sdf_round_cone(p, vec3(-r.x * 0.86, -0.15, -0.05), vec3(-r.x * 1.58, -0.45, -0.25), 0.20, 0.05);
        float fr = sdf_round_cone(p, vec3(r.x * 0.86, -0.15, -0.05), vec3(r.x * 1.58, -0.45, -0.25), 0.20, 0.05);
        head = sdf_smooth_union(head, min(sdf_smooth_union(ft1, ft2, 0.08), min(fl, fr)), 0.10);
        eye_z = ellipsoid_surface_z(u_eye_separation * 0.75, u_eye_height, r) * 0.75;
        mouth_z = r.z * 0.96;
        nose_z = r.z * 0.95;
    } else if (u_style_id == STYLE_BABY) {
        head = sdf_ellipsoid(p, vec3(0.0), r);
        float cl = sdf_sphere(p, vec3(-0.56, -0.22, r.z * 0.65), 0.42);
        float cr = sdf_sphere(p, vec3(0.56, -0.22, r.z * 0.65), 0.42);
        head = sdf_smooth_union(head, min(cl, cr), 0.25);
        float c1 = sdf_round_cone(p, vec3(0.0, r.y * 0.94, 0.12), vec3(0.24, r.y * 1.24, 0.16), 0.13, 0.06);
        float c2 = sdf_round_cone(p, vec3(0.24, r.y * 1.24, 0.16), vec3(0.04, r.y * 1.34, 0.20), 0.06, 0.04);
        head = sdf_smooth_union(head, sdf_smooth_union(c1, c2, 0.04), 0.06);
        eye_z = ellipsoid_surface_z(u_eye_separation, u_eye_height, r) - 0.03;
        mouth_z = ellipsoid_surface_z(0.0, u_mouth_y, r) - 0.02;
        nose_z = ellipsoid_surface_z(0.0, -0.02, r);
    } else if (u_style_id == STYLE_ELDER) {
        head = sdf_ellipsoid(p, vec3(0.0, 0.05, 0.0), vec3(r.x, r.y * 0.92, r.z));
        float beard = sdf_round_cone(p, vec3(0.0, -r.y * 0.88, 0.22), vec3(0.0, -0.35, 0.26), 0.28, 0.62);
        head = sdf_smooth_union(head, beard, 0.18);
        mouth_z = ellipsoid_surface_z(0.0, u_mouth_y, r) - 0.02;
        float ml = sdf_capsule(p, vec3(-0.05, -0.22, mouth_z + 0.08), vec3(-0.34, -0.28, mouth_z - 0.02), 0.07);
        float mr = sdf_capsule(p, vec3(0.05, -0.22, mouth_z + 0.08), vec3(0.34, -0.28, mouth_z - 0.02), 0.07);
        head = sdf_smooth_union(head, min(ml, mr), 0.05);
        eye_z = ellipsoid_surface_z(u_eye_separation, u_eye_height, r) - 0.03;
        nose_z = ellipsoid_surface_z(0.0, -0.02, r);
    } else {
        head = sdf_ellipsoid(p, vec3(0.0), r);
        float ear_l = sdf_ellipsoid(p, vec3(-r.x * 0.96, 0.02, -0.06), vec3(0.12, 0.24, 0.16));
        float ear_r = sdf_ellipsoid(p, vec3(r.x * 0.96, 0.02, -0.06), vec3(0.12, 0.24, 0.16));
        head = sdf_smooth_union(head, min(ear_l, ear_r), 0.07);
        eye_z = ellipsoid_surface_z(u_eye_separation, u_eye_height, r) - 0.03;
        mouth_z = ellipsoid_surface_z(0.0, u_mouth_y, r) - 0.02;
        nose_z = ellipsoid_surface_z(0.0, -0.02, r);
    }

    float open_scale = 1.0 - clamp(u_blink, 0.0, 1.0) * 0.85;

    // 2. Eyes (with pupil dimple and blink)
    if (u_style_id == STYLE_CYCLOPS || u_eye_separation < 0.001) {
        vec3 ep = vec3(0.0, u_eye_height, eye_z);
        head = sdf_smooth_subtraction(sdf_sphere(p, ep, u_eye_socket_radius), head, u_eye_socket_smooth);
        if (open_scale > 0.12) {
            float ebr = u_eyeball_radius * open_scale;
            vec3 ebp = ep + vec3(0.0, 0.0, 0.04);
            float eb = sdf_sphere(p, ebp, ebr);
            eb = sdf_smooth_subtraction(sdf_sphere(p, ebp + vec3(0.0, 0.0, ebr * 0.92), u_pupil_radius * 0.85), eb, 0.02);
            head = sdf_smooth_union(eb, head, u_eyeball_smooth);
        }
    } else if (u_style_id == STYLE_ROBOT) {
        float visor = sdf_rounded_box(p, vec3(0.0, u_eye_height, eye_z + 0.02), vec3(r.x * 0.72, 0.20, 0.16), 0.04);
        head = sdf_smooth_subtraction(visor, head, 0.02);
        if (open_scale > 0.12) {
            float ex = min(u_eye_separation * 0.72, r.x * 0.45);
            vec3 q = vec3(abs(p.x), p.y, p.z);
            float lens = sdf_rounded_box(q, vec3(ex, u_eye_height, eye_z - 0.02), vec3(0.14, 0.11 * open_scale, 0.10), 0.03);
            lens = sdf_smooth_subtraction(sdf_sphere(q, vec3(ex, u_eye_height, eye_z + 0.08), u_pupil_radius * 0.7), lens, 0.01);
            head = sdf_smooth_union(lens, head, 0.015);
        }
    } else if (u_style_id == STYLE_SQUARE) {
        vec3 q = vec3(abs(p.x), p.y, p.z);
        float sock = sdf_rounded_box(q, vec3(u_eye_separation, u_eye_height, eye_z + 0.02), vec3(u_eye_socket_radius, u_eye_socket_radius, 0.16), 0.02);
        head = sdf_smooth_subtraction(sock, head, u_eye_socket_smooth);
        if (open_scale > 0.12) {
            float eb = sdf_rounded_box(q, vec3(u_eye_separation, u_eye_height, eye_z - 0.02), vec3(u_eyeball_radius, u_eyeball_radius * open_scale, 0.10), 0.02);
            eb = sdf_smooth_subtraction(sdf_sphere(q, vec3(u_eye_separation, u_eye_height, eye_z + 0.09), u_pupil_radius * 0.85), eb, 0.01);
            head = sdf_smooth_union(eb, head, u_eyeball_smooth);
        }
    } else if (u_style_id == STYLE_ALIEN) {
        vec3 q = vec3(abs(p.x) - 0.42, p.y - (u_eye_height - 0.10), p.z - eye_z);
        float ct = cos(0.36), st = sin(0.36);
        vec3 qr = vec3(ct * q.x - st * q.y, st * q.x + ct * q.y, q.z);
        head = sdf_smooth_subtraction(sdf_ellipsoid(qr, vec3(0.0), vec3(0.34, 0.20, 0.22)), head, 0.08);
        if (open_scale > 0.12) {
            float eb = sdf_ellipsoid(qr, vec3(0.0, 0.0, 0.01), vec3(0.28, 0.16 * open_scale, 0.16));
            eb = sdf_smooth_subtraction(sdf_sphere(q, vec3(0.0, 0.0, 0.16), u_pupil_radius * 0.7), eb, 0.02);
            head = sdf_smooth_union(eb, head, 0.03);
        }
    } else if (u_style_id == STYLE_SKULL) {
        vec3 q = vec3(abs(p.x), p.y, p.z);
        float sock = sdf_ellipsoid(q, vec3(u_eye_separation, u_eye_height, eye_z), vec3(u_eye_socket_radius * 1.05, u_eye_socket_radius * 0.95, 0.34));
        head = sdf_smooth_subtraction(sock, head, u_eye_socket_smooth);
    } else if (u_style_id == STYLE_FISH) {
        vec3 q = vec3(abs(p.x), p.y, p.z);
        float ex = r.x * 0.82;
        head = sdf_smooth_union(sdf_sphere(q, vec3(ex, u_eye_height, eye_z), u_eye_socket_radius * 1.15), head, 0.08);
        if (open_scale > 0.12) {
            vec3 ebp = vec3(ex + 0.08, u_eye_height, eye_z + 0.08);
            float eb = sdf_sphere(q, ebp, u_eyeball_radius * 1.1 * open_scale);
            eb = sdf_smooth_subtraction(sdf_sphere(q, ebp + vec3(0.06, 0.0, u_eyeball_radius * 0.85), u_pupil_radius * 0.8), eb, 0.015);
            head = sdf_smooth_union(eb, head, 0.03);
        }
    } else {
        float eff_sep = min(u_eye_separation, r.x * 0.52);
        float ez = ellipsoid_surface_z(eff_sep, u_eye_height, r) - 0.03;
        vec3 q = vec3(abs(p.x), p.y, p.z);
        float sock = sdf_ellipsoid(q, vec3(eff_sep, u_eye_height, ez + 0.03), vec3(u_eye_socket_radius, u_eye_socket_radius, u_eye_socket_radius * 1.1));
        head = sdf_smooth_subtraction(sock, head, u_eye_socket_smooth);
        if (open_scale > 0.12) {
            float ebr = u_eyeball_radius * open_scale;
            vec3 ebp = vec3(eff_sep, u_eye_height, ez + 0.02);
            float eb = sdf_sphere(q, ebp, ebr);
            vec3 p_rad = (u_style_id == STYLE_CAT)
                ? vec3(u_pupil_radius * 0.38, u_pupil_radius * 1.30, 0.055)
                : vec3(u_pupil_radius * 0.82, u_pupil_radius * 0.82, 0.055);
            eb = sdf_smooth_subtraction(sdf_ellipsoid(q, ebp + vec3(0.0, 0.0, ebr * 0.88), p_rad), eb, 0.015);
            head = sdf_smooth_union(eb, head, u_eyeball_smooth);
        }
    }

    // 3. Eyebrows
    if (u_style_id != STYLE_ALIEN && u_style_id != STYLE_FISH && u_style_id != STYLE_SKULL && u_style_id != STYLE_ROBOT) {
        float brow_y = u_eye_height + u_eye_socket_radius + 0.08 + u_eyebrow_raise * 0.09;
        float brow_t = (u_style_id == STYLE_MONSTER || u_style_id == STYLE_ELDER) ? 0.065 : 0.042;
        if (u_style_id == STYLE_CYCLOPS || u_eye_separation < 0.001) {
            float bz = ellipsoid_surface_z(0.0, brow_y, r) + 0.02;
            head = sdf_smooth_union(sdf_capsule(p, vec3(-0.36, brow_y - 0.04, bz - 0.04), vec3(0.36, brow_y - 0.04, bz - 0.04), brow_t), head, 0.04);
        } else {
            float eff_sep = min(u_eye_separation, r.x * 0.52);
            float inner_drop = max(0.0, -u_eyebrow_raise) * 0.08 + ((u_style_id == STYLE_MONSTER) ? 0.07 : 0.0);
            float ix = max(0.08, eff_sep - 0.16);
            float ox = eff_sep + 0.18;
            vec3 q = vec3(abs(p.x), p.y, p.z);
            float iz = ellipsoid_surface_z(ix, brow_y - inner_drop, r) + 0.02;
            float oz = ellipsoid_surface_z(ox, brow_y, r) - 0.02;
            head = sdf_smooth_union(sdf_capsule(q, vec3(ix, brow_y - inner_drop, iz), vec3(ox, brow_y, oz), brow_t), head, 0.04);
        }
    }

    // 4. Nose
    if (u_style_id == STYLE_SKULL) {
        vec3 q = vec3(abs(p.x), p.y, p.z);
        float nc = sdf_round_cone(q, vec3(0.06, -0.10, nose_z + 0.04), vec3(0.0, 0.12, nose_z + 0.04), 0.085, 0.03);
        head = sdf_smooth_subtraction(nc, head, 0.03);
    } else if (u_style_id == STYLE_DOG) {
        float dn = sdf_ellipsoid(p, vec3(0.0, -0.10, nose_z), vec3(0.17, 0.12, 0.12));
        head = sdf_smooth_union(dn, head, 0.04);
    } else if (u_style_id == STYLE_CAT) {
        float cn = sdf_round_cone(p, vec3(0.0, -0.09, nose_z + 0.04), vec3(0.0, 0.01, nose_z + 0.02), 0.04, 0.09);
        head = sdf_smooth_union(cn, head, 0.03);
    } else if (u_style_id == STYLE_SQUARE) {
        float sn = sdf_rounded_box(p, vec3(0.0, -0.02, nose_z + 0.04), vec3(0.08, 0.14, 0.10), 0.02);
        head = sdf_smooth_union(sn, head, u_nose_smooth);
    } else if (u_style_id != STYLE_ROBOT && u_style_id != STYLE_FISH && u_style_id != STYLE_ALIEN && u_nose_length > 0.03) {
        float ty = -0.02 + u_nose_length * 0.85;
        float by = -0.02 - u_nose_length * 0.35;
        float tz = ellipsoid_surface_z(0.0, ty, r) - 0.02;
        float bz = ellipsoid_surface_z(0.0, by, r) + u_nose_length * 0.65;
        float nose = sdf_round_cone(p, vec3(0.0, ty, tz), vec3(0.0, by, bz), 0.055, 0.10);
        head = sdf_smooth_union(nose, head, u_nose_smooth);
    }

    // 5. Mouth (with smile/frown curvature!)
    float mw = max(0.08, u_mouth_width);
    float mh = 0.065 + u_mouth_openness * 0.22;
    float smile_curve = u_smile * 0.16 * clamp((p.x / mw) * (p.x / mw), 0.0, 1.4);
    vec3 pm = vec3(p.x, p.y - smile_curve, p.z);

    if (u_style_id == STYLE_ROBOT) {
        float mb = sdf_rounded_box(pm, vec3(0.0, u_mouth_y, mouth_z + 0.02), vec3(mw * 1.15, max(0.06, mh), 0.16), 0.02);
        head = sdf_smooth_subtraction(mb, head, 0.015);
    } else if (u_style_id == STYLE_FISH) {
        float lr = 0.14 + u_mouth_openness * 0.10;
        float lips = sdf_torus_z(pm, vec3(0.0, u_mouth_y, mouth_z + 0.04), lr, 0.075);
        float hole = sdf_ellipsoid(pm, vec3(0.0, u_mouth_y, mouth_z + 0.02), vec3(lr * 0.85, lr * 0.75, 0.24));
        head = sdf_smooth_union(lips, head, 0.06);
        head = sdf_smooth_subtraction(hole, head, 0.04);
    } else if (u_style_id == STYLE_SKULL) {
        float mc = sdf_rounded_box(pm, vec3(0.0, u_mouth_y - 0.10, mouth_z + 0.04), vec3(mw * 1.25, max(0.11, mh), 0.22), 0.04);
        head = sdf_smooth_subtraction(mc, head, 0.04);
        // Sculpted teeth
        float tx = clamp(round(pm.x / 0.12) * 0.12, -0.24, 0.24);
        float tooth = sdf_rounded_box(pm, vec3(tx, u_mouth_y - 0.10, mouth_z - 0.02), vec3(0.042, 0.13, 0.06), 0.01);
        head = sdf_smooth_union(tooth, head, 0.01);
    } else if (u_style_id == STYLE_MONSTER) {
        float mc = sdf_ellipsoid(pm, vec3(0.0, u_mouth_y, mouth_z + 0.02), vec3(mw * 1.15, max(0.14, mh), 0.26));
        head = sdf_smooth_subtraction(mc, head, u_mouth_smooth);
        vec3 q = vec3(abs(p.x), p.y, p.z);
        float fang = sdf_round_cone(q, vec3(0.22, u_mouth_y + mh * 0.85, mouth_z - 0.02), vec3(0.19, u_mouth_y + 0.01, mouth_z + 0.02), 0.055, 0.012);
        head = sdf_smooth_union(fang, head, 0.015);
    } else {
        float my = u_mouth_y - ((u_style_id == STYLE_DOG) ? 0.06 : 0.0);
        float mouth = sdf_ellipsoid(pm, vec3(0.0, my, mouth_z + 0.04), vec3(mw, mh, 0.24));
        head = sdf_smooth_subtraction(mouth, head, u_mouth_smooth);
    }

    return head * scale;
}

// ===== Normal & Ambient Occlusion =====

vec3 compute_normal(vec3 p) {
    const vec2 k = vec2(1.0, -1.0);
    return normalize(
        k.xyy * scene_sdf(p + k.xyy * EPSILON) +
        k.yyx * scene_sdf(p + k.yyx * EPSILON) +
        k.yxy * scene_sdf(p + k.yxy * EPSILON) +
        k.xxx * scene_sdf(p + k.xxx * EPSILON)
    );
}

float compute_ao(vec3 p, vec3 n) {
    float occ = 0.0;
    float w = 1.0;
    for (int i = 1; i <= 3; i++) {
        float d = 0.04 * float(i) * float(i);
        occ += w * max(d - scene_sdf(p + n * d), 0.0);
        w *= 0.55;
    }
    return clamp(1.0 - 2.2 * occ, 0.15, 1.0);
}

// ===== Lighting =====

float posterize_intensity(float intensity, int bands) {
    int band = int(intensity * float(bands));
    band = clamp(band, 0, bands - 1);
    return (float(band) + 0.5) / float(bands);
}

float compute_lighting(vec3 normal, vec3 view_dir, float ao) {
    vec3 ldir = normalize(u_light_dir);
    float intensity = u_ambient;

    float n_dot_l = dot(normal, ldir);
    if (n_dot_l > 0.0) {
        intensity += u_diffuse * n_dot_l;
        vec3 half_vec = normalize(ldir + view_dir);
        float n_dot_h = max(0.0, dot(normal, half_vec));
        intensity += u_specular * pow(n_dot_h, u_specular_power);
    }

    intensity = clamp(intensity * ao, 0.0, 1.0);
    if (u_cel_shading) {
        intensity = posterize_intensity(intensity, u_cel_bands);
    }
    return intensity;
}

// ===== Raymarching =====

struct RayHit {
    bool hit;
    vec3 position;
    float distance;
};

RayHit raymarch(vec3 origin, vec3 direction) {
    float t = 0.0;
    for (int i = 0; i < MAX_STEPS; i++) {
        vec3 p = origin + t * direction;
        float dist = scene_sdf(p);
        if (dist < EPSILON) {
            return RayHit(true, p, t);
        }
        t += dist;
        if (t > MAX_DISTANCE) break;
    }
    return RayHit(false, vec3(0.0), t);
}

// ===== Camera =====

struct Ray {
    vec3 origin;
    vec3 direction;
};

Ray get_ray(vec2 uv) {
    vec3 forward = normalize(u_camera_target - u_camera_pos);
    vec3 right = normalize(cross(forward, vec3(0.0, 1.0, 0.0)));
    vec3 up = cross(right, forward);

    // u_camera_fov is passed in DEGREES (converted once here!)
    float fov_radians = radians(u_camera_fov);
    float half_height = tan(fov_radians * 0.5);
    float half_width = half_height * (u_resolution.x / max(u_resolution.y, 1.0));

    vec2 ndc = uv * 2.0 - 1.0;
    vec3 direction = normalize(forward + right * ndc.x * half_width + up * ndc.y * half_height);
    return Ray(u_camera_pos, direction);
}

// ===== Main =====

void main() {
    Ray ray = get_ray(v_uv);
    RayHit hit = raymarch(ray.origin, ray.direction);

    if (hit.hit) {
        vec3 normal = compute_normal(hit.position);
        float ao = compute_ao(hit.position, normal);
        vec3 view_dir = -ray.direction;
        float intensity = compute_lighting(normal, view_dir, ao);

        // Subtle phosphor green-tinted grayscale shading matching Liquid ASCII vibe
        vec3 color = mix(vec3(0.05, 0.16, 0.08), vec3(0.88, 1.0, 0.90), intensity);
        fragColor = vec4(color, 1.0);
    } else {
        fragColor = vec4(0.03, 0.04, 0.05, 1.0);
    }
}
