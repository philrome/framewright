"""Every effect and transition: its settings and its shader.

To add one, add an entry here. The panels, keyframes, project file and export need no other change.

An effect's code is a GLSL function body returning the new premultiplied colour at `uv` (0,0 is the top left). It can use
`image`, `size` (pixels of the image), `unit` (pixels per project pixel), `time` (frames), its settings by name, and the
helpers below. `at(p)` is the picture at p, and `inside(uv)` is the position within the picture without its margin.
"""
from ..core.animation import Param
from .filters import FILTERS
from .kinds import Kind, amount, angle, color, pixels
from .more_effects import MORE
from .more_transitions import MORE_TRANSITIONS

HELPERS = """
vec4 at(vec2 p) { return texture(image, p); }
vec2 inside(vec2 p) { return (p - area.xy) / area.zw; }
vec2 outside(vec2 p) { return p * area.zw + area.xy; }
vec3 plain(vec4 c) { return c.a > 0.0 ? c.rgb / c.a : vec3(0.0); }
vec4 with(vec4 c, vec3 rgb) { return vec4(rgb * c.a, c.a); }
float light(vec3 c) { return dot(c, vec3(0.2126, 0.7152, 0.0722)); }
float hash(vec2 p) { vec3 q = fract(vec3(p.xyx) * 0.1031); q += dot(q, q.yzx + 33.33); return fract((q.x + q.y) * q.z); }
float noise(vec2 p) {
    vec2 i = floor(p), f = smoothstep(0.0, 1.0, fract(p));
    return mix(mix(hash(i), hash(i + vec2(1, 0)), f.x), mix(hash(i + vec2(0, 1)), hash(i + vec2(1, 1)), f.x), f.y);
}
vec2 square(vec2 p) { return p * vec2(size.x * area.z / (size.y * area.w), 1.0); }  // in heights of the picture
bool outer(vec2 p) { return any(lessThan(p, vec2(0.0))) || any(greaterThan(p, vec2(1.0))); }
vec4 pic(vec2 p) { return at(outside(1.0 - abs(mod(p, 2.0) - 1.0))); }  // at a place in the picture, mirrored beyond its edges
vec3 lighten(vec3 p, vec3 add) { return 1.0 - (1.0 - clamp(p, 0.0, 1.0)) * (1.0 - clamp(add, 0.0, 1.0)); }
vec3 rainbow(float h) { return clamp(abs(mod(h * 6.0 + vec3(0.0, 4.0, 2.0), 6.0) - 3.0) - 1.0, 0.0, 1.0); }
float past(float now, float along, float s) { return smoothstep(0.0, 1.0, (now * (1.0 + s) - along) / s); }  // for wipes
vec3 look(vec3 p, float contrast, float colour, float warm, float magenta, float fade, vec3 low, vec3 high) {  // see filters.py
    p = clamp(mix(vec3(light(p)), p * vec3(1.0 + warm * 0.5, 1.0 - magenta * 0.5, 1.0 - warm * 0.5), colour), 0.0, 1.0);
    p = contrast > 0.0 ? mix(p, p * p * (3.0 - 2.0 * p), contrast * 2.0) : mix(p, vec3(0.5), -contrast);
    float l = clamp(light(p), 0.0, 1.0);
    p += low * (1.0 - l) * (1.0 - l) * 1.6 + high * l * 1.2;
    return clamp(p * (1.0 - fade) + fade, 0.0, 1.0);
}
mat2 spin(float degrees) { float a = radians(degrees); return mat2(cos(a), sin(a), -sin(a), cos(a)); }
vec3 leak(vec2 p, float t) {
    float a = noise(p * vec2(1.5, 0.8) + vec2(t * 0.9, t * 0.35)), b = noise(p * vec2(0.8, 1.4) - vec2(t * 0.6, t * 0.5) + 7.0);
    return vec3(1.0, 0.45, 0.12) * smoothstep(0.45, 0.95, a) * 1.3 + vec3(1.0, 0.15, 0.3) * smoothstep(0.5, 1.0, b);
}
"""

EFFECTS = {
    # --- blur and sharpen
    "gaussian_blur": Kind("Gaussian blur", "Blur and sharpen", "return soft;", {"radius": pixels("Radius", 20)}, blur="radius"),
    "directional_blur": Kind("Directional blur", "Blur and sharpen", """
        vec2 move = spin(angle) * vec2(length_, 0.0) * unit / size / 32.0;
        vec4 sum = vec4(0.0);
        for (int i = 0; i < 33; i++) sum += at(uv + move * (float(i) - 16.0));
        return sum / 33.0;""", {"length_": pixels("Length", 60), "angle": angle()}),
    "motion_blur": Kind("Zoom and spin blur", "Blur and sharpen", """
        vec2 centre = outside(vec2(x, y) / 100.0);
        vec4 sum = vec4(0.0);
        for (int i = 0; i < 33; i++) {
            float f = float(i) / 32.0 - 0.5;
            sum += at(centre + spin(turn * f) * ((uv - centre) * size) / size * (1.0 + zoom / 100.0 * f));
        }
        return sum / 33.0;""", {"zoom": amount("Zoom", 20), "turn": angle("Spin"), "x": amount("Centre X"), "y": amount("Centre Y")}),
    "sharpen": Kind("Sharpen", "Blur and sharpen", """
        vec4 c = at(uv);
        return with(c, clamp(plain(c) + (plain(c) - plain(soft)) * amount / 50.0, 0.0, 1.0));""",
        {"amount": amount(high=500), "radius": Param("Radius", 2.0, 0.5, 50, " px", 0.5)}, blur="radius"),
    # --- light
    "glow": Kind("Glow and bloom", "Light", """
        vec4 c = at(uv);
        vec3 add = soft.rgb * tint * amount / 50.0;
        return vec4(1.0 - (1.0 - min(c.rgb, 1.0)) * (1.0 - min(add, 1.0)), max(c.a, min(1.0, light(add))));""",
        {"amount": amount(high=300), "radius": pixels("Radius", 40), "threshold": amount("Only brighter than", 50),
         "tint": color("Colour", 1, 1, 1)}, blur="radius", threshold="threshold", margin=("radius",)),
    "light_leak": Kind("Light leak", "Light", """
        vec4 c = at(uv);
        vec3 add = leak(inside(uv) * 1.5 + seed, time * speed / 5000.0) * amount / 100.0;
        return with(c, 1.0 - (1.0 - plain(c)) * (1.0 - clamp(add, 0.0, 1.0)));""",
        {"amount": amount(default=70), "speed": amount("Speed", 50), "seed": Param("Pattern", 0.0, 0, 1000)}),
    "vignette": Kind("Vignette", "Light", """
        vec4 c = at(uv);
        vec2 p = (inside(uv) - 0.5) * 2.0;
        float edge = smoothstep(reach / 100.0 * 1.4142, reach / 100.0 * 1.4142 * (1.0 - softness / 101.0), length(p));
        return with(c, plain(c) * mix(1.0 - amount / 100.0, 1.0, edge));""",
        {"amount": amount(default=60), "reach": amount("Size", 90, high=200), "softness": amount("Softness", 70)}),
    "shadow": Kind("Drop shadow", "Light", """
        vec4 c = at(uv);
        float a = texture(soft_image, uv - spin(angle) * vec2(distance_, 0.0) * unit / size).a * opacity / 100.0;
        return c + vec4(tint * a, a) * (1.0 - c.a);""",
        {"distance_": pixels("Distance", 20), "angle": angle(default=45), "radius": pixels("Softness", 15),
         "opacity": amount("Opacity", 60), "tint": color("Colour", 0, 0, 0)}, blur="radius", margin=("distance_", "radius")),
    # --- colour
    "color": Kind("Colour adjust", "Colour", """
        vec4 c = at(uv);
        vec3 p = plain(c) * exp2(exposure);
        p = p * vec3(1.0 + warmth / 250.0, 1.0, 1.0 - warmth / 250.0);
        p = (p - 0.5) * (1.0 + contrast / 100.0) + 0.5 + brightness / 200.0;
        p = mix(vec3(light(p)), p, 1.0 + saturation / 100.0);
        float a = radians(hue);
        vec3 k = vec3(0.57735);
        p = p * cos(a) + cross(k, p) * sin(a) + k * dot(k, p) * (1.0 - cos(a));
        return with(c, clamp(p, 0.0, 1.0));""",
        {"exposure": Param("Exposure", 0.0, -5, 5, " stops", 0.1), "brightness": amount("Brightness", 0, -100),
         "contrast": amount("Contrast", 0, -100), "saturation": amount("Saturation", 0, -100, 200),
         "warmth": amount("Warmth", 0, -100), "hue": angle("Hue")}),
    "grade": Kind("Light and colour", "Colour", """
        vec4 c = at(uv);
        vec3 p = plain(c) * exp2(exposure);
        p *= vec3(1.0 + temperature / 200.0, 1.0 - tint / 200.0, 1.0 - temperature / 200.0);
        p = p * (1.0 + whites / 300.0);
        p += blacks / 400.0 * (1.0 - clamp(p, 0.0, 1.0));
        p = (p - 0.5) * (1.0 + contrast / 100.0) + 0.5;
        float l = clamp(light(p), 0.0, 1.0);
        float m = mix(l, pow(l, exp2(-shadows / 100.0)), (1.0 - l) * (1.0 - l));  // both ends stay where they are
        m = 1.0 - mix(1.0 - m, pow(1.0 - m, exp2(highlights / 100.0)), m * m);
        p = max(p, 0.0) * (l > 0.001 ? m / l : 1.0);
        float vivid = clamp(max(p.r, max(p.g, p.b)) - min(p.r, min(p.g, p.b)), 0.0, 1.0);
        p = mix(vec3(light(p)), p, (1.0 + saturation / 100.0) * (1.0 + vibrance / 100.0 * (1.0 - vivid)));
        float a = radians(hue);
        vec3 k = vec3(0.57735);
        p = p * cos(a) + cross(k, p) * sin(a) + k * dot(k, p) * (1.0 - cos(a));
        return with(c, clamp(p, 0.0, 1.0));""",
        {"exposure": Param("Exposure", 0.0, -5, 5, " stops", 0.1), "contrast": amount("Contrast", 0, -100),
         "highlights": amount("Highlights", 0, -100), "shadows": amount("Shadows", 0, -100),
         "whites": amount("Whites", 0, -100), "blacks": amount("Blacks", 0, -100),
         "temperature": amount("Temperature", 0, -100), "tint": amount("Green to magenta", 0, -100),
         "saturation": amount("Saturation", 0, -100, 200), "vibrance": amount("Vibrance", 0, -100), "hue": angle("Hue")}),
    "wheels": Kind("Colour wheels", "Colour", """
        vec4 c = at(uv);
        vec3 p = plain(c);
        mat3x2 spokes = mat3x2(1.0, 0.0, -0.5, 0.86603, -0.5, -0.86603);  // red, green and blue on the wheel
        vec3 up = 1.0 + gain * spokes * 0.5 + gain_level / 100.0, low = lift * spokes * 0.25 + lift_level / 200.0;
        vec3 mid = exp2(gamma * spokes + gamma_level / 50.0);
        p = max(p * up, 0.0);
        p += low * (1.0 - p);
        return with(c, clamp(pow(max(p, 0.0), 1.0 / mid), 0.0, 1.0));""",
        {"lift": Param("Shadows", (0.0, 0.0), -1, 1, kind="wheel"), "lift_level": amount("Shadows level", 0, -100),
         "gamma": Param("Midtones", (0.0, 0.0), -1, 1, kind="wheel"), "gamma_level": amount("Midtones level", 0, -100),
         "gain": Param("Highlights", (0.0, 0.0), -1, 1, kind="wheel"), "gain_level": amount("Highlights level", 0, -100)}),
    "curves": Kind("Curves", "Colour", """
        vec4 c = at(uv);
        vec3 p = clamp(plain(c), 0.0, 1.0) * (1.0 - 1.0 / lut_size) + 0.5 / lut_size;
        return with(c, vec3(texture(curves, vec2(p.r, 0.5)).r, texture(curves, vec2(p.g, 0.5)).g, texture(curves, vec2(p.b, 0.5)).b));""",
        {n: Param(label, (0.0, 0.0, 1.0, 1.0), 0, 1, kind="curve")
         for n, label in (("main", "All"), ("red", "Red"), ("green", "Green"), ("blue", "Blue"))},
        curves=("main", "red", "green", "blue")),
    "lut": Kind("LUT", "Colour", """
        vec4 c = at(uv);
        vec3 p = clamp(plain(c), 0.0, 1.0);
        return with(c, mix(p, texture(lut, p * (1.0 - 1.0 / lut_size) + 0.5 / lut_size).rgb, amount / 100.0));""",
        {"amount": amount("Strength", 100)}, file="lut"),
    "tint": Kind("Black and white, tint", "Colour", """
        vec4 c = at(uv);
        vec3 p = plain(c);
        return with(c, mix(p, light(p) * tint, amount / 100.0));""",
        {"amount": amount(default=100), "tint": color("Colour", 1, 1, 1)}),
    "invert": Kind("Invert", "Colour", "vec4 c = at(uv); return with(c, mix(plain(c), 1.0 - plain(c), amount / 100.0));",
                   {"amount": amount(default=100)}),
    "posterize": Kind("Posterize", "Colour", """
        vec4 c = at(uv);
        return with(c, floor(plain(c) * (levels - 1.0) + 0.5) / (levels - 1.0));""", {"levels": Param("Levels", 6.0, 2, 64)}),
    # --- keying
    "chroma": Kind("Chroma key (green or blue screen)", "Keying", """
        vec4 c = at(uv);
        vec3 p = plain(c);
        mat3 m = mat3(0.2126, -0.1146, 0.5, 0.7152, -0.3854, -0.4542, 0.0722, 0.5, -0.0458);  // to BT.709 Y, Cb, Cr
        vec2 key = (m * screen).yz, here = (m * p).yz;
        float far = length(here - key);
        float keep = smoothstep(tolerance / 200.0, (tolerance + softness + 0.01) / 200.0, far);
        keep = clamp((keep - shrink / 200.0) / (1.0 - shrink / 100.0 + 0.0001), 0.0, 1.0);
        vec2 along = normalize(key + 1e-6);
        // Take the screen's hue out of what is left, but leave neighbours such as yellow alone.
        vec2 clean = here - along * max(0.0, dot(here, along)) * smoothstep(0.6, 0.9, dot(normalize(here + 1e-6), along))
                     * spill / 100.0;
        float y = (m * p).x;
        vec3 rgb = vec3(y + 1.5748 * clean.y, y - 0.1873 * clean.x - 0.4681 * clean.y, y + 1.8556 * clean.x);
        if (view > 0.5) return vec4(vec3(keep), 1.0);
        float a = c.a * keep;
        return vec4(clamp(rgb, 0.0, 1.0) * a, a);""",
        {"screen": color("Screen colour", 0, 0.8, 0.1), "tolerance": amount("Tolerance", 35), "softness": amount("Edge softness", 15),
         "shrink": amount("Clean up edges", 10, high=90), "spill": amount("Remove spill", 80),
         "view": Param("Show the matte", 0.0, 0, 1, kind="switch")}),
    # --- distort
    "lens": Kind("Lens distortion", "Distort", """
        vec2 p = inside(uv) - 0.5;
        p *= 1.0 + amount / 100.0 * (dot(p, p) * 2.0 - (amount > 0.0 ? 1.0 : 0.0));
        p += 0.5;
        return any(lessThan(p, vec2(0.0))) || any(greaterThan(p, vec2(1.0))) ? vec4(0.0) : at(outside(p));""",
        {"amount": amount(default=30, low=-100)}),
    "wave": Kind("Wave", "Distort", """
        vec2 along = spin(angle) * vec2(1.0, 0.0), p = uv * size / unit;
        float w = sin(dot(p, along) / max(length_, 1.0) * 6.28318 + time * speed / 250.0) * height;
        return at(uv + vec2(-along.y, along.x) * w * unit / size);""",
        {"height": pixels("Height", 15), "length_": Param("Length", 200.0, 1, 4000, " px"), "angle": angle(),
         "speed": amount("Speed", 50, -500, 500)}),
    "mirror": Kind("Flip and mirror", "Distort", """
        vec2 p = inside(uv);
        if (flip_x > 0.5) p.x = 1.0 - p.x;
        if (flip_y > 0.5) p.y = 1.0 - p.y;
        if (half_ > 0.5) p.x = p.x > 0.5 ? 1.0 - p.x : p.x;
        return at(outside(p));""",
        {"flip_x": Param("Flip left to right", 1.0, 0, 1, kind="switch"), "flip_y": Param("Flip top to bottom", 0.0, 0, 1, kind="switch"),
         "half_": Param("Reflect the left half", 0.0, 0, 1, kind="switch")}),
    "pixelate": Kind("Mosaic (pixelate)", "Distort", """
        vec2 p = inside(uv), cell = vec2(block) * unit / (size * area.zw);
        return at(outside(clamp((floor(p / cell) + 0.5) * cell, 0.0, 1.0)));""", {"block": Param("Block size", 30.0, 1, 1000, " px")}),
    # --- style
    "split": Kind("RGB split (chromatic aberration)", "Style", """
        vec2 p = inside(uv) - 0.5;
        vec2 d = (spin(angle) * vec2(distance_, 0.0) + p * edges * 2.0) * unit / size;
        vec4 r = at(uv + d), g = at(uv), b = at(uv - d);
        return vec4(r.r, g.g, b.b, max(g.a, max(r.a, b.a)));""",
        {"distance_": pixels("Distance", 6), "angle": angle(), "edges": pixels("More at the edges", 0)}),
    "glitch": Kind("Glitch", "Style", """
        float t = floor(time / max(1.0, hold));
        float row = floor(inside(uv).y * 24.0 + hash(vec2(t, 3.0)) * 5.0);
        float on = step(1.0 - amount / 130.0, hash(vec2(row, t)));
        float d = (hash(vec2(row, t + 9.0)) - 0.5) * on * amount / 250.0;
        float s = amount / 8000.0 * (1.0 + 4.0 * on);
        vec4 g = at(uv + vec2(d, 0.0)), r = at(uv + vec2(d + s, 0.0)), b = at(uv + vec2(d - s, 0.0));
        return vec4(r.r, g.g, b.b, max(g.a, max(r.a, b.a)));""",
        {"amount": amount(), "hold": Param("Frames per change", 3.0, 1, 60)}),
    "grain": Kind("Noise and grain", "Style", """
        vec4 c = at(uv);
        vec2 p = floor(uv * size / unit / grain) + time * vec2(17.0, 59.0);
        vec3 n = vec3(hash(p), hash(p + 31.7), hash(p + 71.3)) - 0.5;
        n = mix(vec3(n.r), n, colored / 100.0);
        return with(c, clamp(plain(c) + n * amount / 100.0, 0.0, 1.0));""",
        {"amount": amount(default=20), "grain": Param("Grain size", 1.5, 1, 20, " px", 0.5), "colored": amount("Colour", 0)}),
    "film": Kind("Old film", "Style", """
        float beat = floor(time / 2.0);
        vec2 p = inside(uv);
        vec4 c = at(uv + vec2(0.0, (hash(vec2(beat, 1.0)) - 0.5) * 0.006 * amount / 50.0));
        vec3 o = plain(c);
        float y = light(o) * (0.93 + 0.14 * hash(vec2(beat, 2.0)));
        o = mix(o, y * vec3(1.08, 0.95, 0.75), amount / 100.0);
        o += (hash(floor(uv * size / unit / 1.5) + beat * 13.0) - 0.5) * 0.25 * amount / 100.0;
        float x = hash(vec2(beat, 5.0));
        o += step(0.6, hash(vec2(beat, 6.0))) * smoothstep(0.0012, 0.0, abs(p.x - x)) * 0.35 * damage / 100.0;
        vec2 spot = vec2(hash(vec2(beat, 7.0)), hash(vec2(beat, 8.0)));
        o -= step(0.7, hash(vec2(beat, 9.0))) * smoothstep(0.012, 0.008, length((p - spot) * vec2(1.6, 1.0))) * damage / 100.0;
        o *= 1.0 - 0.5 * amount / 100.0 * smoothstep(0.5, 1.0, length(p - 0.5) * 1.2);
        return with(c, clamp(o, 0.0, 1.0));""", {"amount": amount(default=80), "damage": amount("Scratches and dust", 60)}),
    "film_burn": Kind("Film burn", "Style", """
        vec4 c = at(uv);
        float n = noise(inside(uv) * 4.0 + time / 60.0) * 0.7 + noise(inside(uv) * 13.0 - time / 40.0) * 0.3;
        float e = n - 1.0 + amount / 100.0 * 1.1;
        vec3 fire = mix(vec3(1.0, 0.35, 0.05), vec3(1.0, 0.95, 0.75), smoothstep(0.0, 0.18, e));
        return with(c, mix(plain(c), fire, smoothstep(-0.12, 0.02, e)));""", {"amount": amount(default=40)}),
    "edges": Kind("Find edges", "Style", """
        vec2 d = unit * width / size;
        vec3 x = vec3(0.0), y = vec3(0.0);
        for (int i = -1; i <= 1; i++) {
            float w = i == 0 ? 2.0 : 1.0;
            x += w * (at(uv + d * vec2(1, i)).rgb - at(uv + d * vec2(-1, i)).rgb);
            y += w * (at(uv + d * vec2(i, 1)).rgb - at(uv + d * vec2(i, -1)).rgb);
        }
        vec4 c = at(uv);
        vec3 e = clamp(sqrt(x * x + y * y) * strength / 100.0, 0.0, 1.0);
        return with(c, mix(plain(c), e, amount / 100.0));""",
        {"amount": amount(default=100), "strength": amount("Strength", 100, high=500), "width": Param("Width", 1.0, 0.5, 10, " px", 0.5)}),
}

EFFECTS.update(MORE)
EFFECTS.update(FILTERS)

# A transition's code returns the mix of `a` (going) and `b` (coming), each premultiplied, at progress `t` from 0 to 1.
# Either side is empty when there is nothing there, which makes every transition also work as a fade in or out.
SOFT = {"softness": amount("Edge softness", 5)}
GRADING = ("grade", "wheels", "curves", "lut")  # these have a panel of their own instead of being in the list of effects

TRANSITIONS = {
    "dissolve": Kind("Dissolve", "Dissolve", "return mix(a(uv), b(uv), t);"),
    "dip": Kind("Fade through a colour", "Dissolve", """
        vec4 c = t < 0.5 ? a(uv) : b(uv);
        return mix(c, vec4(tint, 1.0), 1.0 - abs(t * 2.0 - 1.0));""", {"tint": color("Colour", 0, 0, 0)}),
    "blur": Kind("Blur", "Dissolve", """
        float r = (1.0 - abs(t * 2.0 - 1.0)) * amount / 100.0 * 0.08;
        vec4 sum = vec4(0.0);
        for (int i = 0; i < 48; i++) {
            vec2 p = uv + spin(float(i) * 137.508) * vec2(sqrt(float(i) / 48.0) * r, 0.0) * vec2(size.y / size.x, 1.0);
            sum += mix(a(p), b(p), smoothstep(0.3, 0.7, t));
        }
        return sum / 48.0;""", {"amount": amount()}),
    "wipe": Kind("Wipe", "Wipe", """
        vec2 d = spin(angle) * vec2(1.0, 0.0);
        float along = dot(uv - 0.5, d) / (abs(d.x) + abs(d.y)) + 0.5, s = softness / 100.0 + 0.0005;
        return mix(a(uv), b(uv), smoothstep(0.0, 1.0, (t * (1.0 + s) - along) / s));""", {"angle": angle(), **SOFT}),
    "iris": Kind("Circle", "Wipe", """
        vec2 p = (uv - vec2(x, y) / 100.0) * size / length(size), far = max(vec2(x, y), 100.0 - vec2(x, y)) / 100.0 * size / length(size);
        float s = softness / 100.0 + 0.002;
        return mix(a(uv), b(uv), smoothstep(0.0, 1.0, (t * (length(far) + s) - length(p)) / s));""",
        {"x": amount("Centre X"), "y": amount("Centre Y"), **SOFT}),
    "clock": Kind("Clock", "Wipe", """
        vec2 p = (uv - 0.5) * size;
        float turn = fract(atan(p.x, -p.y) / 6.28318 + 1.0), s = softness / 200.0 + 0.002;
        return mix(a(uv), b(uv), smoothstep(0.0, 1.0, (t * (1.0 + s) - turn) / s));""", {**SOFT}),
    "shapes": Kind("Diamonds", "Wipe", """
        vec2 cell = fract(uv * vec2(count, count * size.y / size.x)) - 0.5;
        float d = abs(cell.x) + abs(cell.y);
        return mix(a(uv), b(uv), smoothstep(0.0, 0.04, t * 1.5 - 0.04 - d - uv.x * 0.4 * (1.0 - t)));""",
        {"count": Param("Number across", 12.0, 2, 60)}),
    "slide": Kind("Slide over", "Move", """
        vec2 d = spin(angle) * vec2(1.0, 0.0);
        d /= max(abs(d.x), abs(d.y));
        if (leaving > 0.5) return a(uv + d * ease);
        vec4 top = b(uv - d * (1.0 - ease));
        return top + a(uv) * (1.0 - top.a);""", {"angle": angle("Comes from")}),
    "push": Kind("Push", "Move", """
        vec2 d = spin(angle) * vec2(1.0, 0.0);
        d /= max(abs(d.x), abs(d.y));
        return a(uv + d * ease) + b(uv + d * (ease - 1.0));""", {"angle": angle("Comes from")}),
    "zoom": Kind("Zoom", "Move", """
        float s = 1.0 + amount / 50.0;
        return mix(a((uv - 0.5) / mix(1.0, s, ease) + 0.5), b((uv - 0.5) / mix(1.0 / s, 1.0, ease) + 0.5),
                   smoothstep(0.3, 0.7, t));""", {"amount": amount()}),
    "spin": Kind("Spin", "Move", """
        vec4 sum = vec4(0.0);
        for (int i = 0; i < 12; i++) {
            float r = (ease + (float(i) / 12.0 - 0.5) * 0.1 * (1.0 - abs(2.0 * t - 1.0))) * turn;
            vec2 p = (uv - 0.5) * size, q = spin(-r) * p / size + 0.5, w = spin(turn - r) * p / size + 0.5;
            sum += t < 0.5 ? a(abs(1.0 - abs(1.0 - q))) : b(abs(1.0 - abs(1.0 - w)));
        }
        return sum / 12.0;""", {"turn": angle("Turn", 180)}),
    "glitch": Kind("Glitch", "Style", """
        float k = 1.0 - abs(t * 2.0 - 1.0), beat = floor(t * 14.0), row = floor(uv.y * 20.0);
        float d = (hash(vec2(row, beat)) - 0.5) * step(0.5, hash(vec2(beat, row + 4.0))) * k * amount / 150.0, s = k * amount / 2500.0;
        bool other = t + (hash(vec2(beat, row * 1.7)) - 0.5) * k > 0.5;
        vec2 p = uv + vec2(d, 0.0), o = vec2(s, 0.0);
        vec4 x = other ? b(p) : a(p);
        return vec4(other ? b(p + o).r : a(p + o).r, x.g, other ? b(p - o).b : a(p - o).b, x.a);""", {"amount": amount()}),
    "ripple": Kind("Ripple", "Style", """
        vec2 p = (uv - 0.5) * size / size.y;
        float r = length(p), k = 1.0 - abs(t * 2.0 - 1.0);
        vec2 q = uv + p / max(r, 0.001) * sin(r * 40.0 - t * 25.0) * k * amount / 1500.0;
        return mix(a(q), b(q), smoothstep(0.25, 0.75, t));""", {"amount": amount()}),
    "light_leak": Kind("Light leak", "Style", """
        float k = 1.0 - abs(t * 2.0 - 1.0);
        vec4 c = mix(a(uv), b(uv), smoothstep(0.35, 0.65, t));
        vec3 add = clamp((leak(uv * 1.4, t * 1.5) + vec3(1.0, 0.7, 0.4) * k) * k * amount / 50.0, 0.0, 1.0);
        return vec4(1.0 - (1.0 - c.rgb) * (1.0 - add), max(c.a, k * light(add)));""", {"amount": amount()}),
}
TRANSITIONS.update(MORE_TRANSITIONS)
SOUND_FADE = Kind("Fade", "Sound", "")

# In groups: plain, darker, lighter, more contrast, differences, and parts of the colour. The renderer has the arithmetic.
BLENDS = {"normal": "Normal", "darken": "Darken", "multiply": "Multiply", "burn": "Colour burn", "linear_burn": "Linear burn",
          "lighten": "Lighten", "screen": "Screen", "dodge": "Colour dodge", "add": "Add", "overlay": "Overlay", "soft": "Soft light",
          "hard": "Hard light", "vivid": "Vivid light", "difference": "Difference", "exclusion": "Exclusion", "subtract": "Subtract",
          "divide": "Divide", "hue": "Hue", "saturation": "Saturation", "colour": "Colour", "luminosity": "Luminosity"}
