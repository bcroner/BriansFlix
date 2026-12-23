// BriansFlix renderer: draws one scene as shadow-theatre and scores it.
//
//   render SCENE.txt  > frames.rgb      raw rgb24 frames on stdout
//   render SCENE.txt --layers DIR       the set as rgba files, for games
//   render SCENE.txt --score            only the music, to the scene's wav
//
// The scene file is "key value..." lines, written by render.py.
// Coordinates: u, v are in frame heights; v runs 0 (top) to 1 (bottom).
#include <algorithm>
#include <atomic>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <condition_variable>
#include <fstream>
#include <functional>
#include <iostream>
#include <mutex>
#include <sstream>
#include <string>
#include <thread>
#include <vector>

using std::max; using std::min; using std::string; using std::vector;

typedef float v4 __attribute__((vector_size(16)));
static inline v4 load(const float* p) { v4 v; __builtin_memcpy(&v, p, 16); return v; }
static inline v4 splat(float x) { return v4{x, x, x, x}; }

struct V3 { float r, g, b; };
static V3 operator*(V3 a, float k) { return {a.r * k, a.g * k, a.b * k}; }
static V3 operator+(V3 a, V3 b) { return {a.r + b.r, a.g + b.g, a.b + b.b}; }
static V3 mix(V3 a, V3 b, float t) { return a * (1 - t) + b * t; }
static float clamp01(float x) { return x < 0 ? 0 : x > 1 ? 1 : x; }
static const uint32_t CLOTH[6] = {0x3a2a26, 0x22303e, 0x3a3524, 0x34263a, 0x23362f, 0x40302c};
static float step_(float a, float b, float x) { x = clamp01((x - a) / (b - a)); return x * x * (3 - 2 * x); }
static V3 hex(uint32_t c) { return {float(c >> 16 & 255), float(c >> 8 & 255), float(c & 255)}; }

static inline float len2(float a, float b) { return std::sqrt(a * a + b * b); }
static uint32_t hash(uint32_t x) { x ^= x >> 16; x *= 0x7feb352dU; x ^= x >> 15; x *= 0x846ca68bU; return x ^ x >> 16; }
static float rnd(int a, int b = 0, int c = 0) { return hash(uint32_t(a) * 73856093u ^ uint32_t(b) * 19349663u ^ uint32_t(c) * 83492791u) / 4294967296.f; }
static float noise(float x, int s) { int i = int(std::floor(x)); float f = x - i; f = f * f * (3 - 2 * f); return rnd(i, s) * (1 - f) + rnd(i + 1, s) * f; }
static float noise2(float x, float y, int s) {
    int i = int(std::floor(x)), j = int(std::floor(y)); float f = x - i, g = y - j; f = f * f * (3 - 2 * f); g = g * g * (3 - 2 * g);
    return (rnd(i, j, s) * (1 - f) + rnd(i + 1, j, s) * f) * (1 - g) + (rnd(i, j + 1, s) * (1 - f) + rnd(i + 1, j + 1, s) * f) * g;
}
static float fbm(float x, int s) { return noise(x, s) * .5f + noise(x * 2.1f, s + 1) * .27f + noise(x * 4.3f, s + 2) * .15f + noise(x * 9.1f, s + 3) * .08f; }
static float fbm2(float x, float y, int s) { return noise2(x, y, s) * .55f + noise2(x * 2.2f, y * 2.2f, s + 1) * .3f + noise2(x * 4.7f, y * 4.7f, s + 2) * .15f; }

struct Figure { float x; int look; float face; };
struct Shot { int start, end; bool close; int focus; };
struct Talk { int start, end, fig; };
struct Scene {
    int w = 1280, h = 536, fps = 24, frames = 1, seed = 1;
    string set = "coast", hour = "dusk", wav; bool hold = false;
    float tension = .2f, lighting = .8f, fog = .02f, cutoff = 18000, hope = 1, pace = 0;
    vector<Figure> figs; vector<Shot> shots; vector<Talk> talk;
} S;

struct Grade { V3 top, low, light, far, near; };
static Grade grade() {
    struct P { const char* set; uint32_t dusk[5], night[5], dawn[5]; };
    static const P table[] = {
        {"station", {0x0a1026, 0x24365e, 0x9fd0ff, 0x35466a, 0x0a0e18}, {0x05070f, 0x1a2036, 0xff8a5c, 0x2a3048, 0x07080e}, {0x10203a, 0x47789a, 0xfff0c8, 0x587d95, 0x0f1a24}},
        {"coast",   {0x24365a, 0xe89a6a, 0xffd9a0, 0x6d6a84, 0x141a28}, {0x070d1c, 0x2a4460, 0xcfe4ff, 0x22344a, 0x060a12}, {0x5c86ac, 0xffd8b4, 0xfff2d0, 0x8a9cb0, 0x1f2c3a}},
        {"desert",  {0x5a2f4c, 0xf59a4a, 0xffe0a0, 0xb0604a, 0x2a1418}, {0x0e1230, 0x54407a, 0xe8e0ff, 0x3c3260, 0x0d0b1a}, {0x6fa8b8, 0xffdfa0, 0xfff6d8, 0xd09a70, 0x4a2c24}},
        {"city",    {0x1a1c3a, 0xc2587a, 0xffb080, 0x4a3a5e, 0x100e1c}, {0x070a16, 0x1f4a5c, 0xffc070, 0x1c3444, 0x05070d}, {0x6a80a0, 0xf4c8b0, 0xffeed0, 0x7c8498, 0x1c2230}},
        {"forest",  {0x2c4a62, 0xd8a890, 0xffe6c4, 0x64808c, 0x0e1a20}, {0x08121c, 0x355a68, 0xdcf0ff, 0x26444e, 0x050b0e}, {0x86a8bc, 0xffe4cc, 0xfff6e4, 0x9cb4bc, 0x24363c}},
    };
    for (auto& p : table) if (S.set == p.set) {
        const uint32_t* c = S.hour == "night" ? p.night : S.hour == "dawn" ? p.dawn : p.dusk;
        return {hex(c[0]), hex(c[1]), hex(c[2]), hex(c[3]), hex(c[4])};
    }
    std::cerr << "unknown set " << S.set << "\n"; exit(2);
}

// -------------------------------------------------------------- the painted set

struct Layer {
    int w, h; float par, depth; vector<float> px;  // premultiplied rgba
    Layer(int w, int h, float par, float depth) : w(w), h(h), par(par), depth(depth), px(size_t(w) * h * 4) {}
    void put(int x, int y, V3 c, float a) {
        float* p = &px[(size_t(y) * w + x) * 4];
        p[0] = p[0] * (1 - a) + c.r * a; p[1] = p[1] * (1 - a) + c.g * a; p[2] = p[2] * (1 - a) + c.b * a; p[3] = p[3] * (1 - a) + a;
    }
};
static const float HORIZON = .66f, FEET = .93f;
static Grade G;
static float sunU, sunV, wideU;  // wideU: layer width in u

template <class F> static void paint(Layer& L, F f) {
    int n = max(1u, std::thread::hardware_concurrency()); vector<std::thread> ts;
    for (int t = 0; t < n; t++) ts.emplace_back([&, t] {
        for (int y = t; y < L.h; y += n) for (int x = 0; x < L.w; x++) f(x, y, (x + .5f) / L.h, (y + .5f) / L.h);
    });
    for (auto& t : ts) t.join();
}
// Coverage of "below the line h(u)", antialiased over one pixel.
static float under(float v, float h, int H) { return clamp01((v - h) * H + .5f); }
static float box(float u, float v, float u0, float v0, float u1, float v1, int H) {
    return clamp01(min(u - u0, u1 - u) * H + .5f) * clamp01(min(v - v0, v1 - v) * H + .5f);
}

static vector<Layer> buildSet() {
    int H = S.h, W = int(S.w * 1.7f), s = S.seed; wideU = float(W) / H;
    sunU = wideU * (.36f + .3f * rnd(s, 5)); sunV = S.hour == "night" ? .2f : S.hour == "dawn" ? .5f : .55f;
    bool station = S.set == "station", city = S.set == "city", night = S.hour == "night";
    vector<Layer> L;
    L.emplace_back(W, H, .06f, 1.f); L.emplace_back(W, H, .22f, .75f); L.emplace_back(W, H, .5f, .42f); L.emplace_back(W, H, 1.f, .08f);

    paint(L[0], [&](int x, int y, float u, float v) {
        float t = clamp01(v / HORIZON); V3 c = mix(G.top, G.low, std::pow(t, 1.7f));
        float du = u - sunU, d = std::sqrt(du * du + (v - sunV) * (v - sunV));
        if (night || station) {  // stars
            int cx = int(u * 60), cy = int(v * 60); float r = rnd(cx, cy, s);
            if (r > .82f) { float sx = (cx + rnd(cx, cy, s + 1)) / 60, sy = (cy + rnd(cx, cy, s + 2)) / 60;
                float q = len2(u - sx, v - sy) * H; c = c + V3{220, 228, 255} * (clamp01(1.4f - q) * (r - .8f) * 4.f * (1 - t * .8f)); }
        }
        if (station) {  // a planet, lit from one side
            float R = .34f, q = d / R; 
            if (q < 1.25f) {
                float nz = std::sqrt(max(0.f, 1 - q * q)), lit = clamp01((-du * .7f - (v - sunV) * .5f) / R + nz * .35f);
                float band = fbm2(u * 3, v * 14 + fbm(u * 4, s) * 2, s + 9);
                V3 p = mix(G.far, G.light, band) * (lit * 1.05f + .03f);
                float edge = clamp01((R - d) * H); c = mix(c, p, edge);
                c = c + G.light * (.4f * std::exp(-max(0.f, d - R) * 26) * (1 - edge) * clamp01(.6f - du / R));
            }
        } else {
            float R = night ? .045f : .07f, disc = clamp01((R - d) * H + .5f), veil = night ? .9f : .85f;
            float cloud = fbm2(u * 1.6f + 3, v * 7, s + 40); cloud = step_(.5f, .8f, cloud) * (city || S.set == "coast" ? .8f : .45f);
            c = c + G.light * (.5f * std::exp(-d * 7.f) + .22f * std::exp(-d * 2.2f));
           
            c = mix(c, mix(G.far, G.light, .25f + .5f * std::exp(-d * 3.f)), cloud * .7f);
            c = {min(c.r, 255.f), min(c.g, 255.f), min(c.b, 255.f)};
            c = mix(c, mix(G.light, {255, 255, 255}, .55f), disc * veil * (1 - cloud * .55f));
        }
        L[0].put(x, y, c, 1);
    });

    // Three receding planes. Each set differs only in the shape of its skyline.
    for (int k = 1; k <= 3; k++) {
        Layer& A = L[k]; float q = (k - 1) / 2.f; V3 tint = mix(G.far, G.near, q * .9f), lit = mix(tint, G.light, .25f - q * .1f);
        paint(A, [&, k](int x, int y, float u, float v) {
            float h = 2, shade = 0; bool window = false; V3 glow{0, 0, 0}; float ga = 0;
            if (station) {
                if (k == 1) {  // hull wall with wide windows
                    float m = 1.35f, a = std::fmod(u + rnd(s) * m, m) - m / 2, b = v - .37f;
                    float dx = max(std::fabs(a) - .5f, 0.f), dy = max(std::fabs(b) - .2f, 0.f), d = len2(dx, dy) - .06f;
                    float wall = clamp01(d * H + .5f); shade = .35f * std::exp(-max(d, 0.f) * 30) + .1f * (std::fmod(v, .12f) < .004f);
                    float strut = clamp01((.006f - std::fabs(a)) * H + .5f); wall = max(wall, strut);
                    if (wall > 0) A.put(x, y, mix(tint, G.light, shade) * (v < .4f ? .55f + v : .95f), wall); return;
                }
                if (k == 2) {  // consoles and pipes
                    int i = int(std::floor(u / .3f)); float r = rnd(i, s, 3), top = r > .35f ? .62f - .14f * r : 2;
                    float a = box(u, v, i * .3f + .015f, top, i * .3f + .285f, .9f, H);
                    float pipe = clamp01((.012f - std::fabs(v - .08f - .012f * (r > .5f))) * H + .5f); a = max(a, pipe);
                    if (a > 0) { int gx = int((u - i * .3f) / .024f), gy = int((v - top) / .03f); float lr = rnd(i * 37 + gx, gy, s);
                        bool lamp = v < top + .16f && lr > .72f && box(u, v, i * .3f + gx * .024f + .006f, top + gy * .03f + .01f, i * .3f + gx * .024f + .018f, top + gy * .03f + .018f, H) > .5f;
                        A.put(x, y, lamp ? mix(G.light, hex(0xff5040), lr > .95f) : mix(tint, G.light, .12f * std::exp(-max(0.f, v - top) * 40)), a); }
                    return;
                }
                h = .8f; float a = under(v, h, H), z = (v - h) / (1 - h);
                float seam = std::fabs(std::fmod((u - wideU / 2) / (.3f + z) + 50, .25f) - .125f) < .003f ? .1f : 0;
                if (a > 0) A.put(x, y, mix(tint * 1.3f, G.low, .3f * (1 - z) + seam), a); return;
            }
            if (city) {
                float cw = k == 1 ? .11f : k == 2 ? .2f : .42f;
                if (k < 3) {
                    int i = int(std::floor(u / cw)); float r = rnd(i, s, k), base = k == 1 ? .5f : .44f;
                    h = base - r * (k == 1 ? .28f : .36f); float in = u - i * cw;
                    if (rnd(i, s, k + 7) > .6f && in > cw * .3f && in < cw * .7f) h -= .035f;
                    float px = k == 1 ? .012f : .022f, py = k == 1 ? .02f : .034f; int gx = int(in / px), gy = int((v - h) / py);
                    float lr = rnd(i * 91 + gx, gy, s + k); window = lr > (night ? .74f : .84f) && v > h + .012f && std::fmod(in, px) > px * .35f && std::fmod(v - h, py) > py * .45f;
                    if (window) { glow = mix(G.light, hex(lr > .95f ? 0x7fd8e8 : 0xffd890), .5f); ga = (k == 1 ? .4f : .75f) * (.6f + .4f * rnd(gx, gy, i)); }
                } else {
                    h = .8f; float lampU = std::fmod(u + rnd(s, 2), 1.1f) - .55f;  // street lamps
                    float post = box(lampU, v, -.004f, .3f, .004f, .82f, H), arm = box(lampU, v, -.004f, .3f, .07f, .307f, H);
                    float d = len2(lampU - .066f, v - .315f), halo = std::exp(-d * 14) * .5f + clamp01((.012f - d) * H);
                    float cone = v > .315f && v < .82f ? .12f * clamp01(1 - std::fabs(lampU - .066f) / ((v - .3f) * .5f)) : 0;
                    float g = min(1.f, halo + cone); if (g > .004f) A.put(x, y, G.light, g);
                    if (max(post, arm) > 0) A.put(x, y, tint, max(post, arm));
                }
            } else if (S.set == "coast") {
                if (k == 1) { float e = std::fabs(u / wideU - (rnd(s, 8) > .5f ? 0.f : 1.f)); h = HORIZON - max(0.f, .27f * fbm(u * 1.5f, s + 3) * (1.05f - e * 1.7f)) + .002f;
                    if (h > HORIZON - .004f) h = 2; if (v > HORIZON) return; }
                if (k == 2) { // lighthouse on a rock
                    float c = wideU * (.5f + (rnd(s, 8) > .5f ? .16f : -.16f)), d = u - c, rock = HORIZON + .06f - .12f * std::exp(-d * d * 28) - .03f * fbm(u * 12, s) * std::exp(-d * d * 14);
                    float tw = .018f + .012f * clamp01((v - .28f) / .3f), tower = (v > .3f && v < .62f) ? clamp01((tw - std::fabs(d)) * H + .5f) : 0;
                    float room = box(d, v, -.013f, .268f, .013f, .296f, H), cap = clamp01((.02f - std::fabs(d) - max(0.f, .268f - v) * .9f) * H) * (v > .245f && v < .268f);
                    float rk = v < HORIZON + .07f ? under(v, rock, H) * step_(HORIZON + .07f, HORIZON + .055f, v) : 0;
                    if (rk > 0) A.put(x, y, tint, rk); if (max(tower, cap) > 0) A.put(x, y, std::fmod(v, .12f) < .05f ? lit : tint, max(tower, cap));
                    if (room > 0) A.put(x, y, S.tension > .3f && S.hour == "night" ? tint : hex(0xfff0c0), room);
                    return;
                }
                if (k == 3) { h = .83f + .012f * fbm(u * 6, s); float post = std::fabs(std::fmod(u + 9, .34f) - .17f);  // quay with railings
                    float a = max(clamp01((.006f - post) * H + .5f) * (v > .7f), clamp01((.003f - std::fabs(v - .72f - .012f * std::pow(post / .17f, 2.f) * -1)) * H + .5f));
                    if (a > 0 && v < h) A.put(x, y, tint, a); }
            } else if (S.set == "desert") {
                if (k == 1) { float m = fbm(u * 1.3f, s + 2); h = HORIZON - (m > .5f ? .16f + .03f * fbm(u * 9, s) : .16f * step_(.42f, .5f, m) + .015f); shade = .15f * noise(v * 40, s); }
                if (k == 2) { h = .7f - .07f * fbm(u * 1.4f, s + 5) ; float c = std::fmod(u + rnd(s, 4), 1.5f) - .75f;  // telegraph poles
                    float a = max(box(c, v, -.004f, .4f, .004f, .75f, H), box(c, v, -.04f, .43f, .04f, .438f, H)); 
                    float sag = .44f + .05f * (1 - std::pow(c / .75f, 2.f)); a = max(a, clamp01(1 - std::fabs(v - sag) * H) * .7f); if (a > 0 && v < h) A.put(x, y, tint, a); }
                if (k == 3) { h = .8f + .035f * fbm(u * 1.8f, s + 8); shade = .12f * step_(.55f, .7f, noise2(u * 5, v * 40 + fbm(u * 3, s) * 5, s)); }
            } else {  // forest
                float hill = (k == 1 ? .5f : k == 2 ? .64f : .84f) - (k == 3 ? .04f : .14f) * fbm(u * 1.4f, s + k), cw = k == 1 ? .035f : k == 2 ? .085f : .3f;
                h = hill; float a = 0;
                for (int j = -1; j <= 1; j++) { int i = int(std::floor(u / cw)) + j; float r = rnd(i, s, k), c = (i + .2f + .6f * r) * cw, ht = cw * (2.4f + 2.6f * rnd(i, s, k + 5));
                    if (k == 3) { if (r < .55f) continue; float tw = .016f + .014f * r; tw += .02f * step_(.7f, .86f, v); a = max(a, clamp01((tw - std::fabs(u - c - .01f * noise(v * 6, i))) * H + .5f)); continue; }
                    float foot = hill + .02f, t = (v - (foot - ht)) / ht; if (t > 0 && t < 1) { float saw = std::fmod(t * 7, 1.f); a = max(a, clamp01((ht * .2f * t * (.62f + .38f * saw) - std::fabs(u - c)) * H + .5f)); } }
                if (a > 0 && v < h) A.put(x, y, tint, a); if (k == 3) shade = .55f - .5f * (v - h) / .16f; // snow
            }
            float a = under(v, h, H); if (a <= 0) return;
            V3 c = mix(tint, lit, clamp01(1 - (v - h) * (k == 3 ? 9 : 26)) * .7f); c = mix(c, G.low, shade);
            if (window) c = mix(c, glow, ga);
            A.put(x, y, c, a);
        });
    }
    return L;
}

// ------------------------------------------------------------------ the players

static float capsule(float x, float y, float ax, float ay, float bx, float by, float ra, float rb) {
    float px = x - ax, py = y - ay, dx = bx - ax, dy = by - ay, t = clamp01((px * dx + py * dy) / (dx * dx + dy * dy + 1e-9f));
    return len2(px - dx * t, py - dy * t) - (ra + (rb - ra) * t);
}
static float smin(float a, float b, float k) { float h = clamp01(.5f + .5f * (b - a) / k); return b + (a - b) * h - k * h * (1 - h); }

// Signed distance to a person one unit tall, feet at (0,0), y up.
static float person(float x, float y, const Figure& f, float t, float talk) {
    float sway = .006f * std::sin(t * 1.3f + f.look), breath = .003f * std::sin(t * 2.1f + f.look * 2); x = x * f.face - sway * y;
    bool coat = rnd(f.look, 1) > .35f; float build = .92f + .22f * rnd(f.look, 2);
    // Only the parts near this height are measured; `far` keeps the distance honest about the rest.
    bool torso = y > .3f && y < .9f, top = y > .74f, legs = y < .62f; float d = 9, far = 9;
    if (!torso) far = min(std::fabs(y - .87f), std::fabs(y - .4f)); if (!top) far = min(far, .79f - y); if (!legs) far = min(far, y - .59f);
    if (torso) {
    d = capsule(x, y, -.004f, .755f + breath, 0, .54f, .078f * build, .06f * build);                              // torso
    d = smin(d, capsule(x, y, -.05f * build, .795f + breath, .046f * build, .795f + breath, .034f, .032f), .05f);      // shoulders
    d = smin(d, capsule(x, y, 0, .8f, .012f, .9f, .034f, .029f), .03f);                                                // neck
    }
    if (top) {
    float nod = talk * .008f * std::sin(t * 6.5f), hx = .016f + nod, hy = .925f + breath;
    float head = len2((x - hx) / .9f, y - hy) - .06f;
    head = smin(head, capsule(x, y, hx + .022f, hy - .03f, hx + .036f, hy - .045f, .026f, .015f), .025f);               // jaw
    head = smin(head, capsule(x, y, hx + .05f, hy - .004f, hx + .064f, hy - .016f, .007f, .006f), .014f);              // nose
    switch (f.look % 6) {
        case 0: head = smin(head, len2(x - hx + .06f, y - hy - .03f) - .032f, .012f); head = smin(head, len2(x - hx + .008f, y - hy - .014f) - .06f, .01f); break;  // bun
        case 1: head = smin(head, capsule(x, y, hx - .018f, hy + .012f, hx - .042f, hy - .1f, .058f, .036f), .02f); break;          // long hair
        case 2: head = min(head, capsule(x, y, hx - .09f, hy + .026f, hx + .1f, hy + .02f, .007f, .006f));                          // brimmed hat
                head = min(head, smin(capsule(x, y, hx - .028f, hy + .05f, hx + .026f, hy + .046f, .036f, .034f), capsule(x, y, hx - .05f, hy + .03f, hx + .05f, hy + .026f, .012f, .012f), .02f)); break;
        case 3: head = smin(head, capsule(x, y, hx - .022f, hy + .02f, hx + .012f, hy + .034f, .054f, .044f), .015f); break;        // full hair
        case 4: head = smin(head, capsule(x, y, hx - .02f, hy + .036f, hx + .02f, hy + .036f, .044f, .04f), .008f);                  // knit cap
                head = min(head, capsule(x, y, hx - .056f, hy + .014f, hx + .054f, hy + .014f, .012f, .012f)); break;
    }
    d = smin(d, head, .012f);
    }
    if (legs) {
    d = min(d, smin(capsule(x, y, -.022f, .54f, -.036f, .03f, .056f, .026f), capsule(x, y, .022f, .54f, .034f, .03f, .056f, .026f), .012f));  // legs
    d = min(d, capsule(x, y, -.036f, .016f, .012f, .01f, .018f, .011f)); d = min(d, capsule(x, y, .034f, .016f, .084f, .01f, .018f, .011f));
    }
    if (torso) {  // Arms hang against the body; the front one lifts when speaking.
    d = smin(d, smin(capsule(x, y, -.066f * build, .785f, -.082f * build, .63f, .032f, .027f), capsule(x, y, -.082f * build, .63f, -.062f * build, .47f, .027f, .019f), .012f), .02f);
    float g = talk * (.65f + .35f * std::sin(t * 2.3f + f.look)), ex = .074f * build + .03f * g, ey = .63f + .01f * g, wx = .07f * build + .13f * g, wy = .47f + .22f * g;
    d = smin(d, smin(capsule(x, y, .062f * build, .785f, ex, ey, .032f, .027f), capsule(x, y, ex, ey, wx, wy, .026f, .017f), .012f), .02f);
    }
    if (coat) {  // a flared coat with a straight hem
        float hem = .24f + .16f * rnd(f.look, 4), w = (.062f + .1f * clamp01((.6f - y) / .5f)) * build + .004f * std::sin(t * 1.1f + y * 9);
        float skirt = max(max(std::fabs(x + .006f) - w, hem - y), y - .62f); d = smin(d, skirt, .015f);
        d = smin(d, capsule(x, y, -.036f, .845f, .04f, .835f, .024f, .02f), .012f);  // collar
    }
    return min(d, max(far, .002f));
}

// A few workers that stay alive between frames: starting threads per frame costs more than drawing.
class Pool {
    vector<std::thread> ts; std::mutex m; std::condition_variable wake, idle; std::function<void(int)> job; int round = 0, left = 0; bool quit = false;
public:
    int n = max(1u, std::thread::hardware_concurrency());
    Pool() { for (int k = 1; k < n; k++) ts.emplace_back([this, k] {
        for (int seen = 0;;) { { std::unique_lock<std::mutex> l(m); wake.wait(l, [&] { return quit || round != seen; }); if (quit) return; seen = round; }
            job(k); std::lock_guard<std::mutex> l(m); if (!--left) idle.notify_one(); } }); }
    ~Pool() { { std::lock_guard<std::mutex> l(m); quit = true; } wake.notify_all(); for (auto& t : ts) t.join(); }
    void run(std::function<void(int)> f) { { std::lock_guard<std::mutex> l(m); job = std::move(f); left = n - 1; round++; } wake.notify_all(); job(0);
        std::unique_lock<std::mutex> l(m); idle.wait(l, [&] { return left == 0; }); }
};

struct Camera { float cu, cv, z; };
static Camera camera(int f) {
    const Shot* s = nullptr; for (auto& q : S.shots) if (f >= q.start && f < q.end) s = &q;
    float all = S.frames > 1 ? float(f) / S.frames : .4f;
    if (!s || !s->close || s->focus < 0) return {(all - .5f) * .16f, .5f, 1.02f + .05f * all};
    float t = float(f - s->start) / max(1, s->end - s->start); const Figure& g = S.figs[s->focus];
    float z = 2.35f + .16f * t; return {g.x + g.face * .12f, .585f, z};
}

int main(int argc, char** argv) {
    if (argc < 2) { std::cerr << "usage: render SCENE.txt [--layers DIR | --score]\n"; return 2; }
    std::ifstream in(argv[1]); string line;
    while (std::getline(in, line)) {
        std::istringstream is(line); string k; is >> k;
        if (k == "size") is >> S.w >> S.h; else if (k == "fps") is >> S.fps; else if (k == "frames") is >> S.frames; else if (k == "seed") is >> S.seed;
        else if (k == "set") is >> S.set; else if (k == "hour") is >> S.hour; else if (k == "wav") { std::getline(is >> std::ws, S.wav); }
        else if (k == "tension") is >> S.tension; else if (k == "lighting") is >> S.lighting; else if (k == "fog") is >> S.fog; else if (k == "cutoff") is >> S.cutoff;
        else if (k == "hope") is >> S.hope; else if (k == "brisk") is >> S.pace; else if (k == "hold") is >> S.hold;
        else if (k == "figure") { Figure f; is >> f.x >> f.look >> f.face; S.figs.push_back(f); }
        else if (k == "shot") { Shot s; string t; is >> s.start >> s.end >> t >> s.focus; s.close = t == "close"; S.shots.push_back(s); }
        else if (k == "talk") { Talk t; is >> t.start >> t.end >> t.fig; S.talk.push_back(t); }
        if (is.fail()) { std::cerr << "bad scene line: " << line << "\n"; return 2; }
    }
    if (S.w < 16 || S.h < 16 || S.w > 7680 || S.h > 4320 || S.frames < 1) { std::cerr << "bad size\n"; return 2; }
    void score(); if (!S.wav.empty()) score();
    if (argc == 3 && string(argv[2]) == "--score") return 0;
    G = grade(); auto L = buildSet();

    if (argc == 4 && string(argv[2]) == "--layers") {
        for (size_t k = 0; k < L.size(); k++) {
            vector<uint8_t> o(size_t(L[k].w) * L[k].h * 4);
            for (size_t i = 0; i < o.size(); i += 4) { float a = L[k].px[i + 3]; for (int c = 0; c < 3; c++) o[i + c] = uint8_t(min(255.f, a > 0 ? L[k].px[i + c] / a : 0)); o[i + 3] = uint8_t(a * 255); }
            std::ofstream(string(argv[3]) + "/" + std::to_string(k) + ".rgba", std::ios::binary).write((char*)o.data(), o.size());
        }
        std::cout << L[0].w << " " << L[0].h; for (V3 c : {G.top, G.low, G.light, G.far, G.near}) { char b[16]; snprintf(b, sizeof b, " #%02x%02x%02x", int(c.r), int(c.g), int(c.b)); std::cout << b; }
        std::cout << "\n"; return 0;
    }

    Pool pool; const int W = S.w, H = S.h; float asp = float(W) / H;
    bool wet = S.set == "city" || S.set == "station" || S.set == "coast"; float shore = S.set == "coast" ? HORIZON : .8f;
    V3 fogc = mix(G.low, G.far, .4f); vector<float> img(size_t(W) * H * 3); vector<uint8_t> out(img.size());
    vector<float> grain((1 << 16) + W); for (size_t i = 0; i < grain.size(); i++) grain[i] = (rnd(int(i), 77) - .5f) * 4;
    float lightDir = 1; vector<float> gest(S.figs.size());

    for (int f = 0; f < S.frames; f++) {
        float t = float(f) / S.fps; Camera C = camera(f);
        for (size_t i = 0; i < gest.size(); i++) { float want = 0; for (auto& q : S.talk) if (q.fig == int(i) && f >= q.start && f < q.end) want = 1; gest[i] += (want - gest[i]) * .12f; }
        auto rows = [&](auto fn) { std::atomic<int> next{0}; pool.run([&](int) { for (int a; (a = next.fetch_add(16)) < H;) for (int y = a; y < min(H, a + 16); y++) fn(y); }); };
        auto drawLayer = [&](const Layer& A, int y, float vAdd, float dim, float jit) {
            float z = 1 + (C.z - 1) * (.25f + .75f * A.par), half = .5f / z, cv = min(1 - half, max(half, .5f + (C.cv - .5f) * (.25f + .75f * A.par)));
            float v = cv + ((y + .5f) / H - .5f) / z; if (vAdd > 0) v = 2 * vAdd - v; float cu = wideU / 2 + C.cu * A.par;
            float fy = min(max(v * A.h - .5f, 0.f), A.h - 1.001f); int y0 = int(fy); float b = fy - y0; float fog = clamp01(S.fog * 9 * A.depth);
            float du = 1.f / H / z * A.h, fx = (cu - asp / 2 / z + jit) * A.h + du * .5f - .5f; float* o = &img[size_t(y) * W * 3];
            const float *r0 = &A.px[size_t(y0) * A.w * 4], *r1 = r0 + A.w * 4;
            const v4 e = splat(dim * (1 - fog)), fc = {fogc.r * dim * fog, fogc.g * dim * fog, fogc.b * dim * fog, 0}; const v4 vb = splat(b);
            for (int x = 0; x < W; x++, fx += du, o += 3) {
                float g = min(max(fx, 0.f), A.w - 1.001f); int x0 = int(g); const float *p = r0 + x0 * 4, *q = r1 + x0 * 4;
                if (p[3] + p[7] + q[3] + q[7] < .002f) continue;
                v4 va = splat(g - x0), t0 = load(p), t1 = load(q); t0 += (load(p + 4) - t0) * va; t1 += (load(q + 4) - t1) * va; t0 += (t1 - t0) * vb;
                float al = t0[3], k = 1 - al * dim; v4 c = t0 * e + fc * splat(al);
                o[0] = o[0] * k + c[0]; o[1] = o[1] * k + c[1]; o[2] = o[2] * k + c[2];
            }
        };
        auto vOf = [&](float y) { return C.cv + ((y + .5f) / H - .5f) / C.z; };
        lightDir = sunU > wideU / 2 ? 1 : -1;
        rows([&](int y) {
            float v = vOf(y); drawLayer(L[0], y, 0, 1, 0);
            if (S.set == "coast") {  // a moving sea, between the sky and the headlands
                float zs = 1 + (C.z - 1) * .4f, half = .5f / zs, cv = min(1 - half, max(half, .5f + (C.cv - .5f) * .4f)), sv = cv + ((y + .5f) / H - .5f) / zs;
                if (sv > HORIZON) { drawLayer(L[0], y, HORIZON, 1, .012f * std::sin(sv * 240 / (.2f + (sv - HORIZON) * 6) + t * 1.6f));
                    float near = (sv - HORIZON) / (1 - HORIZON), freq = 16 / (.08f + near); float* o = &img[size_t(y) * W * 3];
                    for (int x = 0; x < W; x++, o += 3) { float u = (float(x) / W - .5f) * asp / zs, su = u + wideU / 2 - sunU;
                        float w = noise2(u * freq * .5f + t * .5f, sv * freq * 5 - t * .9f, 31), gl = step_(.7f, .9f, w) * std::exp(-su * su * 9 / (.15f + near)); 
                        float k = .62f - .3f * near + .16f * (w - .5f); o[0] = o[0] * k + G.light.r * gl * .75f; o[1] = o[1] * k + G.light.g * gl * .75f; o[2] = o[2] * (k + .05f) + G.light.b * gl * .75f; } }
            }
            drawLayer(L[1], y, 0, 1, 0); drawLayer(L[2], y, 0, 1, 0); drawLayer(L[3], y, 0, 1, 0);
            if (wet && S.set != "coast" && v > shore) { float d = (v - shore), j = .02f * (noise(v * 60 + t * 1.5f, 5) - .5f) + .008f * (noise(v * 220 - t * 4, 6) - .5f);
                for (int k = 1; k <= 2; k++) drawLayer(L[k], y, shore, clamp01(.5f - d * 1.6f), j); }
        });
        // Players, back to front in cast order.
        for (size_t i = 0; i < S.figs.size(); i++) {
            const Figure& g = S.figs[i]; float ht = .5f * (.94f + .12f * rnd(g.look, 9)); auto X = [&](float u) { return ((u - C.cu) * C.z + asp / 2) * H; };
            int x0 = max(0, int(X(g.x - ht * .3f))), x1 = min(W, int(X(g.x + ht * .3f))); if (x1 <= x0) continue;
            V3 cloth = mix(mix(G.near, G.far, .28f), hex(CLOTH[g.look / 6 % 6]), .5f); float ph = 1 / (ht * C.z * H);
            rows([&](int y) {
                float v = vOf(y), py = (FEET - v) / ht; if (py > 1.12f) return; float* row = &img[size_t(y) * W * 3];
                if (py < 0) { // contact shadow and wet reflection
                    if (py > -.2f) for (int x = x0; x < x1; x++) { float px = ((x + .5f) / H - asp / 2) / C.z + C.cu - g.x; px /= ht; float e = std::exp(-px * px * 60 - py * py * 900) * .6f;
                        float rf = wet && S.set != "coast" ? clamp01(.5f - person(px, -py, g, t, gest[i]) / ph / 6) * .35f * (1 + py * 5) : 0; float k = 1 - max(e, rf); float* o = row + x * 3; o[0] *= k; o[1] *= k; o[2] *= k; }
                    return; }
                for (int x = x0; x < x1; x++) {
                    float px = (((x + .5f) / H - asp / 2) / C.z + C.cu - g.x) / ht, d = person(px, py, g, t, gest[i]);
                    if (d > ph) { x += int(d / ph * .6f); continue; }  // the distance says how far is safely empty
                    float cov = clamp01(.5f - d / ph), e = .006f, nx = 0, ny = 0, nn = 1;
                    if (d > -.07f) { nx = person(px + e, py, g, t, gest[i]) - d; ny = person(px, py + e, g, t, gest[i]) - d; nn = len2(nx, ny) + 1e-6f; }
                    float side = (nx * lightDir * .8f + ny * .5f) / nn, rm = clamp01(1 + d / .013f), rim = rm * std::sqrt(rm) * clamp01(side + .05f), form = clamp01(1 + d / .07f) * clamp01(side) * .1f;
                    V3 c = mix(cloth * (.55f + .3f * py), G.light, clamp01(rim * .85f + form)); float* o = row + x * 3;
                    o[0] += (c.r - o[0]) * cov; o[1] += (c.g - o[1]) * cov; o[2] += (c.b - o[2]) * cov;
                    if (d < -.075f) for (int skip = int((-.075f - d) / ph * .6f); skip > 0 && x + 1 < x1; skip--) { x++; o += 3; o[0] = c.r; o[1] = c.g; o[2] = c.b; }
                }
            });
        }
        // Weather.
        int drops = S.set == "city" ? 900 : S.set == "forest" ? 700 : S.set == "coast" ? int(500 * S.tension) : S.set == "desert" ? 160 : 60; bool rain = S.set == "city" || S.set == "coast";
        for (int i = 0; i < drops; i++) {
            float z = .4f + rnd(i, 1) * 1.2f, sp = rain ? 1.9f * z : S.set == "forest" ? .11f * z : .015f * z, dx = rain ? -.12f : S.set == "desert" ? .12f * z : .03f * std::sin(t + i);
            float yy = std::fmod(rnd(i, 2) + t * sp, 1.05f), xx = std::fmod(rnd(i, 3) * asp + (rain || S.set == "desert" ? dx * t : dx) + 20 * asp, asp); float a = rain ? .13f * z : S.set == "forest" ? .5f * z : .22f;
            int len = rain ? int(.035f * z * H) : 1, rad = rain ? 0 : S.set == "forest" ? int(z * H / 420) : 0;
            for (int k = 0; k < len; k++) for (int oy = -rad; oy <= rad; oy++) for (int ox = -rad; ox <= rad; ox++) { if (ox * ox + oy * oy > rad * rad + 1) continue;
                int py = int(yy * H) + k + oy, px = int(xx * H + k * .08f) + ox; if (px < 0 || py < 0 || px >= W || py >= H) continue; float* o = &img[(size_t(py) * W + px) * 3];
                o[0] += (G.light.r - o[0] * .6f) * a * .6f; o[1] += (G.light.g - o[1] * .6f) * a * .6f; o[2] += (G.light.b - o[2] * .6f) * a * .65f; }
        }
        // Grade: exposure and colour follow the story's tension.
        float fade = min(1.f, min((f + 1) / (S.fps * .5f), S.hold ? 1.f : (S.frames - f) / (S.fps * .5f))); if (S.frames == 1) fade = 1;
        float ex = (.76f + .42f * S.lighting) * fade, sat = 1.06f - .35f * S.tension;
        rows([&](int y) {
            float vy = (float(y) / H - .5f) * 2, vig = .16f + .16f * S.tension, vv = vy * vy * .7f; const float* __restrict p = &img[size_t(y) * W * 3];
            uint8_t* __restrict o = &out[size_t(y) * W * 3]; const float* __restrict g = &grain[hash(f * 7919 + y) & 65535];
            for (int x = 0; x < W; x++) {
                float vx = (float(x) / W - .5f) * 2, vg = ex * (1 - vig * (vx * vx + vv)), r = p[x * 3], gr = p[x * 3 + 1], b = p[x * 3 + 2], l = r * .3f + gr * .59f + b * .11f, n = g[x] * fade;
                float q0 = (l + (r - l) * sat) * vg, q1 = (l + (gr - l) * sat) * vg, q2 = (l + (b - l) * sat) * vg;
                q0 -= max(0.f, q0 - 200) * .45f; q1 -= max(0.f, q1 - 200) * .45f; q2 -= max(0.f, q2 - 200) * .45f;
                o[x * 3] = uint8_t(int(min(255.f, max(0.f, q0 + n)))); o[x * 3 + 1] = uint8_t(int(min(255.f, max(0.f, q1 + n)))); o[x * 3 + 2] = uint8_t(int(min(255.f, max(0.f, q2 + n))));
            }
        });
        if (fwrite(out.data(), 1, out.size(), stdout) != out.size()) return 1;
    }
}

// ------------------------------------------------------------------- the score

void score() {
    const int R = 44100; size_t N = size_t(double(S.frames) / S.fps * R); vector<float> l(N), r(N); const float tau = 6.2831853f;
    float root = 55.f * std::pow(2.f, int(rnd(S.seed, 60) * 7) / 12.f); bool major = S.hope > .5f && S.tension < .75f;
    static const int minorC[4][4] = {{0, 7, 12, 15}, {-4, 3, 8, 15}, {3, 10, 15, 19}, {-2, 5, 10, 14}}, majorC[4][4] = {{0, 7, 12, 16}, {5, 12, 17, 21}, {-3, 4, 9, 16}, {7, 14, 19, 23}};
    float bar = S.pace > .5f ? 2.8f : 4.6f, bed = 0, bed2 = 0, low = 0; float ph[4][3] = {}; float cut = 1 - std::exp(-tau * min(S.cutoff, 5200.f) * .32f / R); float lp1 = 0, lp2 = 0;
    vector<float> echo(R / 2), echo2(R * 37 / 100); 
    for (size_t i = 0; i < N; i++) {
        float t = float(i) / R; int b = int(t / bar); float in = t - b * bar; const int* ch = (major ? majorC : minorC)[b % 4];
        float env = std::sin(3.14159f * clamp01(in / bar)); env = std::sqrt(max(0.f, env)); float a = 0, c = 0;
        for (int k = 0; k < 4; k++) for (int d = 0; d < 3; d++) { float hz = root * 2 * std::pow(2.f, ch[k] / 12.f) * (1 + (d - 1) * .0035f); ph[k][d] += hz / R; ph[k][d] -= int(ph[k][d]);
            float q = ph[k][d], w = std::sin(tau * q) + .35f * std::sin(2 * tau * q) + .18f * std::sin(3 * tau * q); (d == 0 ? a : d == 2 ? c : low) += w * .06f * env; if (d == 1) { a += w * .04f * env; c += w * .04f * env; } }
        low = 0; lp1 += (a - lp1) * cut; lp2 += (c - lp2) * cut;
        float drone = std::sin(tau * root * .5f * t) * (.05f + .11f * S.tension) * (.75f + .25f * std::sin(t * (.6f + 2.4f * S.tension)));
        float beat = bar / (S.pace > .5f ? 8 : 4); int bi = int(t / beat); float bt = t - bi * beat, pl = 0;  // sparse plucked melody
        if (rnd(bi, S.seed, 5) > .45f) { float hz = root * 8 * std::pow(2.f, (ch[int(rnd(bi, S.seed, 6) * 4)] % 12) / 12.f); pl = std::sin(tau * hz * bt) * std::exp(-bt * 3.2f) * min(1.f, bt * 200) * .1f; }
        float pulse = S.tension > .7f ? std::sin(tau * 48 * std::fmod(t, .9f)) * std::exp(-std::fmod(t, .9f) * 16) * .3f : 0;
        float wn = rnd(int(i), 9) * 2 - 1; bed += (wn - bed) * (S.set == "city" ? .35f : .03f); bed2 += (wn - bed2) * .006f;
        float amb = S.set == "city" ? bed * .035f : S.set == "station" ? bed2 * .5f : S.set == "coast" ? bed * .3f * (.55f + .45f * std::sin(t * .8f)) : bed * .16f * (.6f + .4f * noise(t * .5f, 4));
        float e1 = echo[i % echo.size()], e2 = echo2[i % echo2.size()]; echo[i % echo.size()] = pl + lp1 * .3f + e2 * .42f; echo2[i % echo2.size()] = pl + lp2 * .3f + e1 * .42f;
        float fd = min(1.f, min(t / .6f, (float(N - i) / R) / .8f));
        l[i] = std::tanh((lp1 + drone + pl * .7f + e1 * .5f + amb + pulse) * 1.1f) * fd; r[i] = std::tanh((lp2 + drone + pl * .5f + e2 * .5f + amb * .9f + pulse) * 1.1f) * fd;
    }
    std::ofstream o(S.wav, std::ios::binary); auto u32 = [&](uint32_t x) { o.write((char*)&x, 4); }; auto u16 = [&](uint16_t x) { o.write((char*)&x, 2); };
    uint32_t bytes = uint32_t(N * 4); o << "RIFF"; u32(36 + bytes); o << "WAVEfmt "; u32(16); u16(1); u16(2); u32(R); u32(R * 4); u16(4); u16(16); o << "data"; u32(bytes);
    vector<int16_t> pcm(N * 2); for (size_t i = 0; i < N; i++) { pcm[i * 2] = int16_t(l[i] * 32000); pcm[i * 2 + 1] = int16_t(r[i] * 32000); } o.write((char*)pcm.data(), pcm.size() * 2);
}
