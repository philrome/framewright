"""More of the effects in effects.py, which says how they are written."""
from ..core.animation import Param
from .kinds import Kind, amount, angle, color, pixels

# What falls or rises: every layer is a grid that moves, with something at a random place in some of its cells.
# BODY draws it, from f, the place in the cell with 0 in the middle, r, its size, and a random number h.
PARTICLES = """
    vec4 c = at(uv);
    vec3 o = plain(c);
    vec2 p = square(inside(uv));
    float T = time / 30.0 * speed / 50.0;
    for (int i = 0; i < 5; i++) {
        float k = float(i), many = mix(FEW, MANY, k / 4.0);
        vec2 g = p * many + vec2(sin(T * 0.6 + k * 2.1) * SWAY + k * 7.31, RISE * T * (2.0 + k * 0.3) + k * 3.7);
        vec2 cell = floor(g);
        float h = hash(cell + k * 17.0);
        if (h > density / 100.0) continue;
        h = fract(h * 91.7);
        float r = big / 100.0 * (0.18 + 0.14 * hash(cell + 5.0 + k));
        vec2 f = fract(g) - 0.5 - (vec2(hash(cell + 9.0), hash(cell + 21.0)) - 0.5) * 0.5;
        BODY
    }
    return with(c, clamp(o, 0.0, 1.0));"""


def particles(label: str, body: str, few=4.0, many=12.0, sway=0.5, rise=-1.0, density=45.0) -> Kind:
    code = PARTICLES
    for word, value in (("FEW", few), ("MANY", many), ("SWAY", sway), ("RISE", rise)):
        code = code.replace(word, f"{value:.2f}")
    return Kind(label, "Weather and particles", code.replace("BODY", body), {
        "density": amount("Amount", density), "big": amount("Size", 50, 5, 150), "speed": amount("Speed", 50, 0, 300)})


BLUR = {
    "tilt_shift": Kind("Miniature (tilt shift)", "Blur and sharpen", """
        vec2 p = spin(-angle) * (square(inside(uv)) - square(vec2(0.5, y / 100.0)));
        float far = smoothstep(band / 200.0, band / 200.0 + 0.25, abs(p.y));
        vec4 c = mix(at(uv), soft, far);
        return with(c, clamp(mix(vec3(light(plain(c))), plain(c), 1.0 + vivid / 100.0), 0.0, 1.0));""",
        {"radius": pixels("Blur", 18), "band": amount("Sharp band", 25), "y": amount("Height", 55), "angle": angle(),
         "vivid": amount("Colour", 25)}, blur="radius"),
    "edge_blur": Kind("Blurred edges", "Blur and sharpen", """
        float d = length((inside(uv) - vec2(x, y) / 100.0) * 2.0) / 1.4142;
        return mix(at(uv), soft, smoothstep(clear / 100.0, clear / 100.0 + 0.4, d));""",
        {"radius": pixels("Blur", 25), "clear": amount("Clear area", 30), "x": amount("Centre X"), "y": amount("Centre Y")}, blur="radius"),
    "bokeh": Kind("Lens blur (bokeh)", "Blur and sharpen", """
        vec4 sum = vec4(0.0);
        float all_ = 0.0;
        for (int i = 0; i < 72; i++) {
            vec4 s = at(uv + spin(float(i) * 137.508) * vec2(sqrt(float(i) / 72.0) * radius, 0.0) * unit / size);
            float w = 1.0 + pow(light(s.rgb), 6.0) * shine / 8.0;
            sum += s * w;
            all_ += w;
        }
        return sum / all_;""", {"radius": pixels("Radius", 20, 200), "shine": amount("Bright spots", 60)}),
    "frosted": Kind("Frosted glass", "Blur and sharpen", """
        vec4 sum = vec4(0.0);
        vec2 p = floor(uv * size / unit / 2.0);
        for (int i = 0; i < 6; i++) sum += at(uv + (vec2(hash(p + float(i)), hash(p + 40.0 + float(i))) - 0.5) * amount * unit / size);
        return sum / 6.0;""", {"amount": pixels("Amount", 30, 300)}),
    "smooth_skin": Kind("Smooth skin", "Blur and sharpen", """
        vec4 c = at(uv);
        vec3 o = plain(c), sum = o;
        float all_ = 1.0;
        for (int i = 1; i < 48; i++) {
            vec3 s = plain(at(uv + spin(float(i) * 137.508) * vec2(sqrt(float(i) / 48.0) * radius, 0.0) * unit / size));
            float w = exp(-dot(s - o, s - o) * 90.0);
            sum += s * w;
            all_ += w;
        }
        float red = o.r - max(o.g, o.b);
        float skin = mix(1.0, smoothstep(0.02, 0.1, red) * smoothstep(0.55, 0.35, red) * smoothstep(0.12, 0.3, o.r), only);
        return with(c, mix(o, sum / all_, skin * amount / 100.0));""",
        {"amount": amount(default=70), "radius": pixels("Radius", 12, 60), "only": Param("Only skin colours", 1.0, 0, 1, kind="switch")}),
    "dream": Kind("Dreamy", "Blur and sharpen", """
        vec4 c = at(uv);
        vec3 s = plain(soft), p = plain(c);
        return with(c, mix(p, lighten(p, s * s * 0.9), amount / 100.0));""",
        {"amount": amount(default=70), "radius": pixels("Softness", 22)}, blur="radius"),
}

LIGHT = {
    "rays": Kind("Light rays", "Light", """
        vec4 c = at(uv);
        vec2 from = outside(vec2(x, y) / 100.0);
        vec3 sum = vec3(0.0);
        float shift = hash(uv * size) / 40.0;
        for (int i = 0; i < 40; i++) {
            float f = float(i) / 40.0 + shift;
            vec3 s = at(mix(uv, from, f * reach / 100.0)).rgb;
            sum += s * smoothstep(level / 100.0, 1.0, light(s)) * (1.0 - f);
        }
        return with(c, lighten(plain(c), sum / 14.0 * tint * amount / 50.0));""",
        {"amount": amount(default=80, high=300), "x": amount("From X", 70, -50, 150), "y": amount("From Y", 10, -50, 150),
         "reach": amount("Length", 70), "level": amount("Only brighter than", 35), "tint": color("Colour", 1, 0.92, 0.75)}),
    "flash": Kind("Flash", "Light", """
        vec4 c = at(uv);
        float k = exp(-mod(time, max(every, 2.0)) / max(fade, 0.5)) * amount / 100.0;
        return with(c, mix(plain(c), tint, k));""",
        {"amount": amount(default=90), "every": Param("Frames between flashes", 20.0, 2, 600),
         "fade": Param("Fades over", 5.0, 1, 100, " frames"), "tint": color("Colour", 1, 1, 1)}),
    "disco": Kind("Disco lights", "Light", """
        vec4 c = at(uv);
        vec2 p = square(inside(uv) - vec2(0.5, -0.1));
        vec3 add = vec3(0.0);
        for (int i = 0; i < 6; i++) {
            float k = float(i), turn = sin(time * speed / 2500.0 * (1.0 + k * 0.13) + k * 1.9) * 1.1;
            float d = abs(atan(p.x, p.y) - turn);
            add += rainbow(k / 6.0 + time / 400.0) * smoothstep(0.16, 0.0, d) * (1.1 - length(p) * 0.5);
        }
        return with(c, lighten(plain(c) * (1.0 - dark / 100.0), add * amount / 100.0));""",
        {"amount": amount(default=70), "speed": amount("Speed", 50, 0, 300), "dark": amount("Darken the picture", 25)}),
    "orbs": Kind("Light spots", "Light", """
        vec4 c = at(uv);
        vec2 p = square(inside(uv));
        vec3 add = vec3(0.0);
        for (int i = 0; i < 18; i++) {
            float k = float(i), r = (0.03 + 0.09 * hash(vec2(k, 1.0))) * big / 50.0;
            vec2 go = vec2(hash(vec2(k, 4.0)), hash(vec2(k, 5.0))) - 0.5;
            vec2 o = square(fract(vec2(hash(vec2(k, 2.0)), hash(vec2(k, 3.0))) + time * speed / 60000.0 * go));
            float d = length(p - o), edge = smoothstep(r, r * 0.9, d) * (0.45 + 0.55 * smoothstep(r * 0.6, r, d));
            add += mix(tint, rainbow(hash(vec2(k, 6.0))), colors / 100.0) * edge * (0.28 + 0.28 * sin(time / 25.0 + k * 2.0));
        }
        return with(c, lighten(plain(c), max(add, 0.0) * amount / 60.0));""",
        {"amount": amount(default=60), "big": amount("Size", 50, 5, 200), "speed": amount("Speed", 50, 0, 500),
         "colors": amount("Many colours", 30), "tint": color("Colour", 1, 0.8, 0.45)}),
    "rainbow": Kind("Rainbow light", "Light", """
        vec4 c = at(uv);
        vec2 p = spin(-angle) * square(inside(uv) - 0.5);
        float band = p.x * 1.2 - time * speed / 8000.0 + noise(p * 3.0) * 0.15;
        vec3 add = rainbow(fract(band)) * smoothstep(0.25, 0.8, noise(p * 1.6 + time / 200.0 + 3.0) + 0.25);
        return with(c, lighten(plain(c), add * amount / 130.0));""",
        {"amount": amount(), "angle": angle(default=25), "speed": amount("Speed", 50, -300, 300)}),
    "spotlight": Kind("Spotlight", "Light", """
        vec4 c = at(uv);
        float d = length(square(inside(uv)) - square(vec2(x, y) / 100.0)), r = reach / 100.0;
        float lit_ = smoothstep(r * (1.0 + softness / 100.0) + 0.001, r * (1.0 - softness / 150.0), d);
        return with(c, min(plain(c) * mix(1.0 - amount / 100.0, 1.0 + lit / 100.0, lit_), 1.0));""",
        {"amount": amount("Darkness", 80), "lit": amount("Brighter inside", 15), "reach": amount("Size", 30),
         "softness": amount("Edge softness", 40), "x": amount("Centre X"), "y": amount("Centre Y")}),
    "flare": Kind("Sun flare", "Light", """
        vec4 c = at(uv);
        vec2 p = square(inside(uv) - 0.5), s = square(vec2(x, y) / 100.0 - 0.5), d = p - s;
        float r = length(d), turn = atan(d.y, d.x);
        vec3 add = tint * (0.06 / (r + 0.05) - 0.03 + exp(-r * 7.0) * (0.5 + 0.35 * sin(turn * 12.0 + time / 60.0) * sin(turn * 7.0)));
        add += tint * exp(-abs(d.y) * 90.0) * exp(-abs(d.x) * 2.2) * 0.5;
        for (int i = 1; i < 6; i++) {
            float k = float(i), g = length(p + s * (k * 0.42 - 0.6)), w = 0.03 + 0.025 * k;
            add += rainbow(k * 0.17) * smoothstep(w, w * 0.8, g) * 0.1;
        }
        return with(c, lighten(plain(c), max(add, 0.0) * amount / 70.0));""",
        {"amount": amount(default=80, high=200), "x": amount("Sun X", 75, -20, 120), "y": amount("Sun Y", 20, -20, 120),
         "tint": color("Colour", 1, 0.85, 0.6)}),
    "neon": Kind("Neon edges", "Light", """
        vec2 d = unit * width / size;
        vec3 x = at(uv + d * vec2(1, 0)).rgb - at(uv - d * vec2(1, 0)).rgb, y = at(uv + d * vec2(0, 1)).rgb - at(uv - d * vec2(0, 1)).rgb;
        float e = clamp(length(x) + length(y), 0.0, 1.5);
        vec4 c = at(uv);
        vec3 paint = mix(tint, rainbow(fract(inside(uv).x + inside(uv).y * 0.5 + time / 120.0)), colors / 100.0);
        return with(c, lighten(plain(c) * (1.0 - dark / 100.0), paint * e * amount / 50.0));""",
        {"amount": amount(default=80, high=300), "width": Param("Width", 2.5, 0.5, 20, " px", 0.5),
         "dark": amount("Darken the picture", 70), "colors": amount("Many colours", 100), "tint": color("Colour", 0.1, 0.9, 1)}),
}

COLOUR = {
    "duotone": Kind("Two colours (duotone)", "Colour", """
        vec4 c = at(uv);
        return with(c, mix(plain(c), mix(dark, bright, smoothstep(0.05, 0.95, light(plain(c)))), amount / 100.0));""",
        {"amount": amount(default=100), "dark": color("Dark parts", 0.16, 0.05, 0.42), "bright": color("Bright parts", 1, 0.72, 0.3)}),
    "thermal": Kind("Heat camera", "Colour", """
        vec4 c = at(uv);
        float l = clamp(light(plain(c)), 0.0, 1.0);
        vec3 h = clamp(vec3(l * 3.0 - 0.7, l * 2.6 - 1.4, l < 0.35 ? l * 2.8 : 1.4 - l * 2.4), 0.0, 1.0);
        h.b += smoothstep(0.88, 1.0, l) * (1.0 - h.b);
        return with(c, mix(plain(c), h, amount / 100.0));""", {"amount": amount(default=100)}),
    "night_vision": Kind("Night vision", "Colour", """
        vec4 c = at(uv);
        vec2 p = inside(uv);
        float l = pow(clamp(light(plain(c)), 0.0, 1.0), 0.7) * 1.15 + (hash(floor(uv * size / unit / 2.0) + time * 7.0) - 0.5) * 0.22;
        l *= 0.88 + 0.12 * sin(p.y * 700.0);
        l *= smoothstep(0.75, 0.35, length(p - 0.5));
        return with(c, clamp(mix(plain(c), vec3(0.2, 1.0, 0.35) * l, amount / 100.0), 0.0, 1.0));""", {"amount": amount(default=100)}),
    "color_pop": Kind("Keep one colour", "Colour", """
        vec4 c = at(uv);
        vec3 p = plain(c), k = keep - light(keep), h = p - light(p);
        float same = dot(normalize(k + 1e-5), normalize(h + 1e-5));
        float m = smoothstep(1.0 - near_ / 60.0 - 0.002, 1.0 - near_ / 110.0, same) * smoothstep(0.02, 0.12, length(h));
        return with(c, mix(mix(p, vec3(light(p)), amount / 100.0), p, m));""",
        {"amount": amount("Grey the rest", 100), "keep": color("Colour to keep", 0.85, 0.15, 0.1), "near_": amount("Similar colours", 25)}),
    "cycle": Kind("Changing colours", "Colour", """
        vec4 c = at(uv);
        float turn = radians(time * speed / 25.0 + 20.0);
        vec3 p = plain(c), k = vec3(0.57735);
        return with(c, clamp(p * cos(turn) + cross(k, p) * sin(turn) + k * dot(k, p) * (1.0 - cos(turn)), 0.0, 1.0));""",
        {"speed": amount("Speed", 50, -500, 500)}),
    "threshold": Kind("Pure black and white", "Colour", """
        vec4 c = at(uv);
        float w = 0.005 + softness / 250.0;
        return with(c, vec3(smoothstep(level / 100.0 - w, level / 100.0 + w, light(plain(c)))));""",
        {"level": amount("Level", 50), "softness": amount("Softness", 5)}),
    "solarize": Kind("Solarise", "Colour", """
        vec4 c = at(uv);
        vec3 p = plain(c), s = mix(p, 1.0 - p, smoothstep(level / 100.0 - 0.05, level / 100.0 + 0.05, p)) * 1.4;
        return with(c, clamp(mix(p, s, amount / 100.0), 0.0, 1.0));""", {"amount": amount(default=100), "level": amount("Level", 45)}),
}

MOTION = {
    "shake": Kind("Shake", "Motion", """
        float T = time * speed / 250.0, k = amount / 1400.0;
        vec2 d = vec2(noise(vec2(T, 1.0)) - 0.5, noise(vec2(3.0, T)) - 0.5) * 2.0 * k;
        vec2 p = spin((noise(vec2(T, 9.0)) - 0.5) * amount / 12.0) * square(inside(uv) - 0.5) / (1.0 + 2.0 * k) / square(vec2(1.0));
        vec4 sum = vec4(0.0);
        for (int i = 0; i < 6; i++) sum += pic(p + 0.5 + d * (1.0 + float(i) * 0.08));
        return sum / 6.0;""", {"amount": amount(), "speed": amount("Speed", 60, 0, 300)}),
    "pulse": Kind("Zoom pulse", "Motion", """
        float k = exp(-mod(time, max(every, 2.0)) / max(every * 0.25, 1.0)) * amount / 250.0;
        vec4 sum = vec4(0.0);
        for (int i = 0; i < 12; i++) sum += pic((inside(uv) - 0.5) / (1.0 + k * (1.0 + float(i) * 0.04)) + 0.5);
        return sum / 12.0;""", {"amount": amount(), "every": Param("Frames between beats", 15.0, 2, 600)}),
    "swing": Kind("Swing", "Motion", """
        float turn = sin(time / 30.0 * speed / 25.0 * 3.14159) * most;
        vec2 p = spin(-turn) * square(inside(uv) - vec2(0.5, 0.0)) / (1.0 + most / 60.0);
        return pic(p / square(vec2(1.0)) + vec2(0.5, 0.0));""",
        {"most": Param("Angle", 8.0, 0, 90, "°"), "speed": amount("Speed", 50, 0, 300)}),
    "bounce": Kind("Bounce", "Motion", """
        float h = abs(sin(time / max(every, 2.0) * 3.14159)) * amount / 400.0;
        return pic(inside(uv) + vec2(0.0, h));""", {"amount": amount("Height", 40), "every": Param("Frames per bounce", 18.0, 2, 600)}),
    "breathe": Kind("Slow zoom in and out", "Motion", """
        float s = 1.0 + amount / 250.0 * (0.5 - 0.5 * cos(time / max(every, 2.0) * 6.28318));
        return pic((inside(uv) - 0.5) / s + 0.5);""",
        {"amount": amount("Zoom", 60), "every": Param("Frames per breath", 90.0, 2, 3000)}),
    "turning": Kind("Keep turning", "Motion", """
        vec2 p = spin(-time * speed / 50.0) * square(inside(uv) - 0.5) / square(vec2(1.0)) / 1.2;
        return pic(p + 0.5);""", {"speed": amount("Speed", 50, -1000, 1000)}),
    "roll": Kind("Rolling picture", "Motion", """
        return at(outside(fract(inside(uv) + time * vec2(across, down) / 6000.0)));""",
        {"down": amount("Down", 80, -500, 500), "across": amount("Across", 0, -500, 500)}),
    "echo_frames": Kind("Double vision", "Motion", """
        float turn = time * speed / 900.0;
        vec2 d = vec2(cos(turn), sin(turn * 1.3)) * distance_ * unit / size;
        return (at(uv) * 2.0 + at(uv + d) + at(uv - d)) / 4.0;""", {"distance_": pixels("Distance", 40), "speed": amount("Speed", 50, 0, 500)}),
}

SPLIT = {
    "grid": Kind("Split screen", "Split screen", """
        vec2 n = vec2(across, down), p = inside(uv) * n, f = fract(p);
        if (flip > 0.5) f = mix(f, 1.0 - f, mod(floor(p), 2.0));
        vec2 e = min(f, 1.0 - f) / n * size * area.zw / unit;
        vec4 c = at(outside(f));
        return min(e.x, e.y) < gap / 2.0 && gap > 0.0 ? vec4(0.0, 0.0, 0.0, c.a) : c;""",
        {"across": Param("Across", 2.0, 1, 12), "down": Param("Down", 2.0, 1, 12), "gap": pixels("Gap", 0, 100),
         "flip": Param("Mirror every other one", 0.0, 0, 1, kind="switch")}),
    "three": Kind("Three strips", "Split screen", """
        vec2 p = inside(uv);
        float row = floor(min(p.y, 0.9999) * 3.0);
        bool middle = row == 1.0;
        vec2 q = vec2(p.x - 0.5, p.y - (row + 0.5) / 3.0) / (middle ? 1.0 : 1.0 + zoom / 100.0) + 0.5;
        vec4 c = at(outside(q));
        return middle ? c : with(c, plain(c) * (1.0 - dark / 100.0));""",
        {"zoom": amount("Zoom outer strips", 30), "dark": amount("Darken outer strips", 25)}),
    "kaleidoscope": Kind("Kaleidoscope", "Split screen", """
        vec2 p = square(inside(uv) - 0.5);
        float w = 6.28318 / max(2.0, floor(count)), turn = atan(p.y, p.x) + radians(angle + time * speed / 50.0);
        turn = abs(mod(turn, w) - w / 2.0);
        return pic(vec2(cos(turn), sin(turn)) * length(p) / square(vec2(1.0)) + 0.5);""",
        {"count": Param("Pieces", 8.0, 2, 32), "angle": angle(), "speed": amount("Speed", 30, -500, 500)}),
    "tunnel": Kind("Picture in picture tunnel", "Split screen", """
        vec2 p = inside(uv) - 0.5;
        float r = max(abs(p.x), abs(p.y)) * 2.0, s = clamp(each_ / 100.0, 0.1, 0.95), go = fract(time * speed / 3000.0);
        float k = floor(log(max(r, 1e-4)) / log(s) + go) - go;
        return pic(p / pow(s, k) + 0.5);""", {"each_": amount("Each one's size", 70, 10, 95), "speed": amount("Speed", 30, -300, 300)}),
    "slices": Kind("Shifted slices", "Split screen", """
        vec2 p = inside(uv);
        p.y += (mod(floor(p.x * max(2.0, count)), 2.0) * 2.0 - 1.0) * shift / 100.0 * cos(time * speed / 1000.0);
        return pic(p);""", {"count": Param("Slices", 6.0, 2, 60), "shift": amount("Shift", 15), "speed": amount("Speed", 50, 0, 500)}),
}

DISTORT = {
    "swirl": Kind("Swirl", "Distort", """
        vec2 o = vec2(x, y) / 100.0, p = square(inside(uv) - o);
        float k = smoothstep(reach / 100.0, 0.0, length(p));
        return pic(spin(turn * k * k) * p / square(vec2(1.0)) + o);""",
        {"turn": angle("Turn", 180), "reach": amount("Size", 60, 1, 200), "x": amount("Centre X"), "y": amount("Centre Y")}),
    "bulge": Kind("Bulge and pinch", "Distort", """
        vec2 o = vec2(x, y) / 100.0, p = square(inside(uv) - o);
        float r = length(p) / (reach / 100.0), k = r < 1.0 ? pow(max(r, 1e-4), amount / 100.0) : 1.0;
        return pic(p * k / square(vec2(1.0)) + o);""",
        {"amount": amount(default=60, low=-60), "reach": amount("Size", 45, 1, 200), "x": amount("Centre X"), "y": amount("Centre Y")}),
    "water": Kind("Water", "Distort", """
        vec2 p = inside(uv), q = square(p) * 6.0 * detail / 50.0;
        float T = time * speed / 1500.0;
        vec2 d = vec2(noise(q + vec2(T, T * 0.7)) - 0.5, noise(q + vec2(-T * 0.8, T) + 20.0) - 0.5);
        vec4 c = pic(p + d * amount / 800.0);
        return with(c, lighten(plain(c), vec3(pow(noise(q * 1.7 + d * 2.0 + T), 4.0) * amount / 250.0)));""",
        {"amount": amount(), "detail": amount("Detail", 50, 5, 300), "speed": amount("Speed", 50, 0, 500)}),
    "drops": Kind("Ripples on water", "Distort", """
        vec2 p = square(inside(uv)), d = vec2(0.0);
        for (int i = 0; i < 5; i++) {
            float T = time * speed / 2500.0 + float(i) * 0.37, age = fract(T), n = floor(T);
            vec2 v = p - square(vec2(hash(vec2(n, float(i))), hash(vec2(float(i), n + 5.0))));
            float r = length(v), w = r - age * 0.6;
            d += v / max(r, 0.001) * sin(w * 70.0) * exp(-w * w * 250.0) * (1.0 - age);
        }
        return pic(inside(uv) + d * amount / 2500.0);""", {"amount": amount(default=70), "speed": amount("Speed", 50, 0, 500)}),
    "heat": Kind("Heat haze", "Distort", """
        vec2 p = inside(uv), q = square(p) * vec2(25.0, 9.0);
        float n = noise(q + vec2(0.0, time * speed / 300.0)) - 0.5;
        return pic(p + vec2(n, n * 0.5) * amount / 2500.0 * (0.4 + p.y));""", {"amount": amount(default=60), "speed": amount("Speed", 50, 0, 500)}),
    "ribbed": Kind("Ribbed glass", "Distort", """
        vec2 p = spin(-angle) * square(inside(uv) - 0.5);
        float f = fract(p.x * count) - 0.5;
        p.x += f * amount / 100.0 * 4.0 / count;
        vec4 c = pic(spin(angle) * p / square(vec2(1.0)) + 0.5);
        return with(c, plain(c) * (1.0 - abs(f) * 0.5 * amount / 100.0));""",
        {"amount": amount(default=70), "count": Param("Ribs", 24.0, 2, 200), "angle": angle()}),
    "jelly": Kind("Jelly", "Distort", """
        vec2 p = inside(uv);
        p += vec2(sin(p.y * 9.0 + time * speed / 250.0), cos(p.x * 8.0 + time * speed / 280.0)) * amount / 2200.0;
        return pic(p);""", {"amount": amount(), "speed": amount("Speed", 50, 0, 500)}),
    "crystal": Kind("Crystal", "Distort", """
        vec2 p = square(inside(uv)) * count, cell = floor(p), f = fract(p);
        float up = step(f.x + f.y, 1.0);
        vec2 h = vec2(hash(cell + up * 13.0), hash(cell + up * 31.0 + 7.0)) - 0.5;
        vec4 c = pic(inside(uv) + h * amount / 900.0);
        return with(c, clamp(plain(c) * (1.0 + h.x * amount / 250.0), 0.0, 1.0));""",
        {"amount": amount(), "count": Param("Pieces", 9.0, 2, 80)}),
}

STYLE = {
    "oil": Kind("Oil painting", "Art", """
        vec4 c = at(uv);
        vec3 best = plain(c);
        float least = 1e9;
        vec2 d = vec2(radius * unit / 4.0) / size;
        for (int q = 0; q < 4; q++) {  // of the four squares around here, the smoothest one
            vec2 s = vec2(q % 2 == 0 ? -1.0 : 1.0, q < 2 ? -1.0 : 1.0);
            vec3 sum = vec3(0.0), squares = vec3(0.0);
            for (int i = 0; i < 25; i++) {
                vec3 v = plain(at(uv + s * d * vec2(i % 5, i / 5)));
                sum += v / 25.0;
                squares += v * v / 25.0;
            }
            float spread = dot(squares - sum * sum, vec3(1.0));
            if (spread < least) { least = spread; best = sum; }
        }
        best = mix(vec3(light(best)), best, 1.0 + vivid / 100.0);
        return with(c, clamp(best * (0.97 + 0.06 * noise(uv * size / unit * vec2(0.5, 0.15))), 0.0, 1.0));""",
        {"radius": pixels("Brush", 8, 60), "vivid": amount("Colour", 25)}),
    "sketch": Kind("Pencil drawing", "Art", """
        vec4 c = at(uv);
        float l = light(plain(c)), line = pow(clamp(l / max(light(plain(soft)), 0.02), 0.0, 1.0), 1.0 + strength / 12.0);
        vec2 p = uv * size / unit;
        float hatch = smoothstep(0.35, 0.65, noise(vec2(p.x + p.y, (p.x - p.y) * 0.12) * 0.45)) * smoothstep(0.55, 0.1, l) * 0.4;
        vec3 paper = mix(vec3(0.97, 0.96, 0.93), plain(c), colors / 100.0);
        return with(c, mix(paper, vec3(0.12), clamp(1.0 - line + hatch, 0.0, 1.0)));""",
        {"radius": pixels("Line width", 6, 60), "strength": amount("Strength", 60), "colors": amount("Colour", 0)}, blur="radius"),
    "comic": Kind("Comic book", "Art", """
        vec4 c = at(uv);
        vec3 p = plain(c);
        vec2 x = vec2(unit * 1.5 / size.x, 0.0), y = vec2(0.0, unit * 1.5 / size.y);
        float e = length(at(uv + x).rgb - at(uv - x).rgb) + length(at(uv + y).rgb - at(uv - y).rgb);
        vec3 o = floor(clamp(mix(vec3(light(p)), p, 1.6), 0.0, 1.0) * 5.0 + 0.5) / 5.0;
        vec2 q = spin(45.0) * (uv * size / unit) / dots;
        float paper = smoothstep(0.0, 0.15, length(fract(q) - 0.5) - sqrt(clamp(1.0 - light(p), 0.0, 1.0)) * 0.5);
        o = mix(o * 0.72, o * 1.1, paper);
        return with(c, clamp(o * (1.0 - smoothstep(0.35, 0.7, e * ink / 50.0)), 0.0, 1.0));""",
        {"dots": Param("Dot size", 8.0, 2, 80, " px"), "ink": amount("Ink lines", 60, high=200)}),
    "halftone": Kind("Newspaper dots", "Art", """
        vec4 c = at(uv);
        vec2 q = spin(angle) * (uv * size / unit) / dots, middle = spin(-angle) * ((floor(q) + 0.5) * dots) * unit / size;
        float l = light(plain(at(middle))), d = length(fract(q) - 0.5);
        float k = smoothstep(-0.06, 0.06, d - sqrt(clamp(1.0 - l, 0.0, 1.0)) * 0.62);
        return with(c, mix(ink, paper, k));""",
        {"dots": Param("Dot size", 10.0, 2, 100, " px"), "angle": angle(default=30), "ink": color("Ink", 0.08, 0.08, 0.1),
         "paper": color("Paper", 0.95, 0.92, 0.85)}),
    "emboss": Kind("Emboss", "Art", """
        vec2 d = spin(angle) * vec2(width, 0.0) * unit / size;
        vec4 c = at(uv);
        vec3 e = 0.5 + (at(uv + d).rgb - at(uv - d).rgb) * 1.5;
        return with(c, clamp(mix(plain(c), vec3(light(e)), amount / 100.0), 0.0, 1.0));""",
        {"amount": amount(default=80), "width": Param("Depth", 2.0, 0.5, 20, " px", 0.5), "angle": angle(default=45)}),
    "vhs": Kind("VHS tape", "Retro", """
        vec2 p = inside(uv);
        float k = amount / 100.0, beat = floor(time / 2.0), line = floor(p.y * 240.0);
        float tear = smoothstep(0.02, 0.0, abs(p.y - fract(time / 190.0))) + smoothstep(0.96, 1.0, p.y);
        float d = (hash(vec2(line, beat)) - 0.5) * (0.0025 + tear * 0.05) * k + sin(p.y * 12.0 + time / 7.0) * 0.0012 * k;
        vec2 q = p + vec2(d, 0.0), s = vec2(0.005 * k, 0.0);
        vec3 v = plain(pic(q)), far = vec3(plain(pic(q + s)).r, v.g, plain(pic(q - s * 1.6)).b);
        v = mix(v, light(v) + (far - light(far)) * 1.15, k);
        v += (hash(vec2(floor(p.x * 320.0), line) + beat * 3.0) - 0.5) * (0.1 + tear * 0.6) * k;
        v = mix(v, v * vec3(0.94, 0.9, 0.98) + 0.05, k) * (1.0 - 0.1 * k * step(0.5, fract(p.y * 240.0)));
        return with(at(uv), clamp(v, 0.0, 1.0));""", {"amount": amount(default=80)}),
    "crt": Kind("Old TV screen", "Retro", """
        vec2 p = inside(uv) - 0.5;
        p = p * (1.0 + dot(p, p) * curve / 250.0) + 0.5;
        if (outer(p)) return vec4(0.0, 0.0, 0.0, at(uv).a);
        vec2 n = p * size * area.zw / unit, e = p * (1.0 - p);
        vec4 c = at(outside(p));
        float s = 0.5 + 0.5 * cos(n.y / lines * 6.28318), m = mod(n.x, 3.0);
        vec3 grille = 0.75 + 0.5 * vec3(step(m, 1.0), step(abs(m - 1.5), 0.5), step(2.0, m));
        vec3 v = plain(c) * mix(vec3(1.0), grille * (0.55 + 0.65 * s), amount / 100.0);
        v *= 1.0 - 0.06 * amount / 100.0 * sin(p.y * 4.0 - time / 8.0);
        return with(c, clamp(v * pow(16.0 * e.x * e.y, 0.18), 0.0, 1.0));""",
        {"amount": amount("Lines", 60), "lines": Param("Line height", 5.0, 2, 40, " px"), "curve": amount("Curved glass", 40)}),
    "eight_bit": Kind("8-bit game", "Retro", """
        vec2 p = inside(uv), cell = vec2(block) * unit / (size * area.zw), n = floor(p / cell);
        vec4 c = at(outside(clamp((n + 0.5) * cell, 0.0, 1.0)));
        float order = fract(dot(mod(n, 2.0), vec2(0.5, 0.75))) - 0.375;
        vec3 v = mix(vec3(light(plain(c))), plain(c), 1.35);
        return with(c, clamp(floor(v * (levels - 1.0) + 0.5 + order * 0.8) / (levels - 1.0), 0.0, 1.0));""",
        {"block": Param("Block size", 8.0, 1, 200, " px"), "levels": Param("Levels", 4.0, 2, 16)}),
    "signal": Kind("Bad signal", "Retro", """
        vec2 p = inside(uv), b = floor(p * vec2(16.0, 12.0));
        float beat = floor(time / 3.0), k = amount / 100.0, on = step(1.0 - 0.35 * k, hash(b + beat * 1.7));
        vec4 c = pic(p + (vec2(hash(b + beat), hash(b + beat + 5.0)) - 0.5) * on * 0.25 * k);
        vec3 v = mix(plain(c), rainbow(hash(b + beat * 2.0)) * light(plain(c)) * 1.6, on * step(0.75, hash(b + beat + 9.0)));
        float flakes = hash(floor(uv * size / unit / 2.0) + time * 3.1), row = step(0.93, hash(vec2(floor(p.y * 40.0), beat)));
        return with(c, clamp(mix(v, vec3(flakes), 0.18 * k + 0.5 * k * row), 0.0, 1.0));""", {"amount": amount()}),
    "super8": Kind("Home movie", "Retro", """
        float beat = floor(time / 2.0), k = amount / 100.0;
        vec2 p = inside(uv);
        vec4 c = pic(p + (vec2(hash(vec2(beat, 1.0)), hash(vec2(beat, 2.0))) - 0.5) * 0.008 * k);
        vec3 v = plain(c);
        v = mix(v, pow(v, vec3(0.85, 0.95, 1.15)) * vec3(1.1, 1.0, 0.82) + vec3(0.05, 0.02, 0.0), k);
        v *= 1.0 + (hash(vec2(beat, 3.0)) - 0.5) * 0.12 * k;
        v += (hash(floor(uv * size / unit / 2.0) + beat * 11.0) - 0.5) * 0.14 * k;
        v += vec3(1.0, 0.4, 0.1) * smoothstep(0.75, 1.0, p.x + noise(vec2(beat / 9.0, p.y * 2.0)) * 0.3) * 0.45 * k;
        float edge = length(max(abs(p - 0.5) * 2.0 - 0.86, 0.0)) / 0.14;
        return with(c, clamp(v * mix(1.0, smoothstep(1.05, 0.9, edge), k), 0.0, 1.0));""", {"amount": amount(default=90)}),
}

PARTICLE = {
    "snow": particles("Snow", "o = mix(o, vec3(1.0), smoothstep(r, r * 0.2, length(f)) * 0.9);", density=55.0),
    "rain": Kind("Rain", "Weather and particles", """
        vec4 c = at(uv);
        vec2 p = square(inside(uv));
        float T = time / 30.0 * speed / 50.0, drops = 0.0;
        for (int i = 0; i < 4; i++) {
            float k = float(i), across = (p.x + p.y * slant / 200.0) * (35.0 + k * 22.0) + k * 5.3, column = floor(across);
            float y = p.y * (1.6 + k * 0.5) - T * (3.2 + hash(vec2(column, k))) + hash(vec2(k, column)) * 9.0, f = fract(y);
            float on = step(hash(vec2(column, floor(y) + k * 3.0)), density / 100.0);
            drops += on * smoothstep(0.35, 0.0, abs(fract(across) - 0.5)) * smoothstep(0.72, 0.98, f) * step(f, 0.985) * (0.6 - k * 0.1);
        }
        return with(c, lighten(plain(c) * (1.0 - density / 500.0), vec3(0.75, 0.85, 1.0) * drops));""",
        {"density": amount("Amount", 60), "slant": amount("Wind", 20, -100), "speed": amount("Speed", 50, 0, 300)}),
    "fog": Kind("Fog", "Weather and particles", """
        vec4 c = at(uv);
        vec2 p = square(inside(uv)) * 2.2, w = vec2(time * speed / 4000.0, 0.0);
        float n = noise(p + w) * 0.5 + noise(p * 2.1 - w * 1.3 + 4.0) * 0.3 + noise(p * 4.3 + w * 2.0 + 9.0) * 0.2;
        return with(c, mix(plain(c), tint, smoothstep(0.75 - amount / 130.0, 1.05 - amount / 200.0, n + inside(uv).y * 0.18)));""",
        {"amount": amount(default=45), "speed": amount("Speed", 50, -500, 500), "tint": color("Colour", 0.85, 0.88, 0.92)}),
    "sparkles": particles("Sparkles", """
        float on = pow(max(0.0, sin(time / 9.0 + h * 40.0)), 3.0);
        vec2 q = abs(f) / (r * 2.2);
        float star = pow(clamp(1.0 - sqrt(q.x) - sqrt(q.y), 0.0, 1.0), 1.5) * 4.0 + exp(-dot(q, q) * 60.0);
        o = lighten(o, mix(vec3(1.0, 0.95, 0.75), rainbow(h), 0.25) * star * on);""", few=3.0, many=9.0, sway=0.1, rise=0.05, density=60.0),
    "bubbles": particles("Bubbles", """
        float d = length(f) / r, shine = smoothstep(0.22, 0.1, length(f / r + vec2(0.4))) * 0.8;
        vec3 skin = mix(vec3(0.8, 0.95, 1.0), rainbow(fract(atan(f.y, f.x) / 6.28 + h)), 0.35);
        o = lighten(o, smoothstep(1.0, 0.94, d) * smoothstep(0.6, 1.0, d) * 0.7 * skin + shine);""", few=2.5, many=7.0, rise=0.5, density=35.0),
    "confetti": particles("Confetti", """
        vec2 q = spin(time * (2.0 + h * 5.0) + h * 360.0) * f / vec2(1.0, max(0.25, abs(sin(time / 8.0 + h * 9.0))));
        vec2 e = abs(q) - r * vec2(0.45, 0.8);
        o = mix(o, rainbow(h) * 0.85 + 0.1, smoothstep(0.02, 0.0, max(e.x, e.y)));""", few=5.0, many=12.0),
    "hearts": particles("Hearts", """
        vec2 q = f / r * vec2(1.15, -1.15) + vec2(0.0, 0.1);
        float s = dot(q, q) - 1.0;
        s = s * s * s - q.x * q.x * q.y * q.y * q.y;
        o = mix(o, mix(vec3(1.0, 0.2, 0.35), vec3(1.0, 0.55, 0.7), h), smoothstep(0.03, -0.03, s) * 0.92);""",
                        few=3.0, many=8.0, rise=0.4, density=35.0),
    "embers": particles("Embers", """
        float near_ = dot(f, f) / (r * r);
        o = lighten(o, vec3(1.0, 0.45, 0.12) * (exp(-near_ * 9.0) * 1.6 + exp(-near_ * 60.0) * 2.0) * (0.5 + 0.5 * sin(time / 3.0 + h * 50.0)));""",
                        few=5.0, many=14.0, rise=0.9),
    "petals": particles("Petals", """
        vec2 q = spin(time * (1.0 + h * 2.0) + h * 360.0) * f / r / vec2(1.0, 0.45 + 0.25 * sin(time / 11.0 + h * 20.0));
        float d = length(q) + 0.25 * q.x;
        o = mix(o, mix(vec3(1.0, 0.72, 0.82), vec3(0.95, 0.5, 0.65), smoothstep(0.1, 0.9, d)), smoothstep(1.0, 0.85, d) * 0.95);""",
                        few=4.0, many=9.0, sway=1.2, rise=-0.6, density=40.0),
    "stars": particles("Starry", """
        o = lighten(o, vec3(0.9, 0.95, 1.0) * exp(-dot(f, f) / (r * r) * 30.0) * (0.6 + 0.4 * sin(time / 6.0 + h * 60.0)) * 2.4);""",
                       few=8.0, many=26.0, sway=0.0, rise=0.03, density=60.0),
    "fireworks": Kind("Fireworks", "Weather and particles", """
        vec4 c = at(uv);
        vec2 p = square(inside(uv));
        vec3 add = vec3(0.0);
        for (int i = 0; i < 4; i++) {
            float k = float(i), T = time * speed / 2200.0 + k * 0.29, n = floor(T), age = fract(T);
            vec2 d = p - square(vec2(0.15 + 0.7 * hash(vec2(n, k)), 0.12 + 0.4 * hash(vec2(k + 4.0, n))));
            d.y -= age * age * 0.12;
            float way = atan(d.y, d.x) / 6.28318 * 40.0, r = length(d);
            float reach = (1.0 - exp(-age * 4.0)) * (0.2 + 0.12 * hash(vec2(mod(floor(way), 40.0), n + k)));
            float beside = (fract(way) - 0.5) * 6.28318 / 40.0 * max(r, 0.02);
            float trail = exp(-beside * beside * 60000.0) * smoothstep(0.07, 0.0, reach - r) * step(r, reach + 0.004);
            add += mix(rainbow(hash(vec2(n, k + 8.0))), vec3(1.0), 0.25) * trail * (1.0 - age) * 1.8;
            add += vec3(1.0, 0.9, 0.7) * exp(-r * 25.0 - age * 14.0);
        }
        return with(c, lighten(plain(c) * (1.0 - dark / 100.0), add));""",
        {"speed": amount("Speed", 50, 5, 200), "dark": amount("Darken the picture", 30)}),
}

FRAMES = {
    "bars": Kind("Cinema bars", "Frames", """
        vec4 c = at(uv);
        vec2 e = abs(inside(uv) - 0.5) * 2.0;
        float shape = square(vec2(1.0)).x;
        return e.y > shape / ratio || e.x > ratio / shape ? vec4(tint, 1.0) * c.a : c;""",
        {"ratio": Param("Width to height", 2.35, 0.3, 5, "", 0.05), "tint": color("Colour", 0, 0, 0)}),
    "border": Kind("Border and round corners", "Frames", """
        vec4 c = at(uv);
        vec2 s = size * area.zw / unit, p = abs(inside(uv) - 0.5) * s;
        float r = min(corner, min(s.x, s.y) / 2.0);
        vec2 q = p - s / 2.0 + r;
        float d = length(max(q, 0.0)) + min(max(q.x, q.y), 0.0) - r;
        float line = clamp(0.5 + (d + width) * unit, 0.0, 1.0) * step(0.001, width);
        return mix(c, vec4(tint, 1.0) * c.a, line) * clamp(0.5 - d * unit, 0.0, 1.0);""",
        {"width": pixels("Width", 16), "corner": pixels("Round corners", 40, 2000), "tint": color("Colour", 1, 1, 1)}),
    "feather": Kind("Soft edges", "Frames", """
        vec2 p = inside(uv), e = min(p, 1.0 - p) * size * area.zw / unit / max(width, 0.01);
        return at(uv) * smoothstep(0.0, 1.0, e.x) * smoothstep(0.0, 1.0, e.y);""", {"width": pixels("Width", 80, 1000)}),
    "polaroid": Kind("Instant photo", "Frames", """
        vec2 p = inside(uv), s = vec2(edge / 100.0 / square(vec2(1.0)).x, edge / 100.0);
        vec2 q = (p - s) / vec2(1.0 - 2.0 * s.x, 1.0 - s.y * 4.0), e = min(q, 1.0 - q);
        if (outer(q)) return with(at(uv), vec3(0.96, 0.95, 0.92) * (0.98 + 0.03 * noise(uv * size / unit * 0.6)));
        vec4 c = at(outside(q));
        vec3 v = mix(vec3(light(plain(c))), plain(c), 0.88) * vec3(1.03, 1.0, 0.93) * 0.94 + 0.04;
        return with(c, clamp(v * (0.85 + 0.15 * smoothstep(0.0, 0.02, min(e.x, e.y))), 0.0, 1.0));""", {"edge": amount("Border", 6, 1, 20)}),
    "filmstrip": Kind("Film strip", "Frames", """
        vec2 p = inside(uv);
        float b = edge / 100.0;
        if (p.y > b && p.y < 1.0 - b) return at(outside(vec2(p.x, (p.y - b) / (1.0 - 2.0 * b))));
        float y = (p.y < b ? p.y : 1.0 - p.y) / b;
        vec2 h = abs(vec2(fract(square(p).x / b * 0.9 + time * speed / 3000.0) - 0.5, y - 0.5)) - vec2(0.2, 0.26);
        return with(at(uv), vec3(h.x < 0.0 && h.y < 0.0 ? 0.9 : 0.04));""",
        {"edge": amount("Border", 10, 2, 30), "speed": amount("Speed", 50, -500, 500)}),
    "viewfinder": Kind("Camera screen", "Frames", """
        vec4 c = at(uv);
        vec2 s = size * area.zw / unit, p = inside(uv) * s;
        float small = min(s.x, s.y), m = small * 0.06, w = max(1.5, small * 0.004), far = small * 0.09;
        vec2 q = min(p, s - p) - m, o = abs(p - s / 2.0), b = vec2(s.x - m * 2.0 - p.x, p.y - m * 1.75);
        bool on = (abs(q.x) < w && q.y > -w && q.y < far) || (abs(q.y) < w && q.x > -w && q.x < far);  // the corners
        on = on || (o.x < w * 0.6 && o.y < far * 0.4) || (o.y < w * 0.6 && o.x < far * 0.4);  // the cross in the middle
        bool battery = b.x > 0.0 && b.x < far * 0.6 && b.y > 0.0 && b.y < far * 0.3;
        bool hollow = b.x > far * 0.35 && b.x < far * 0.6 - w && b.y > w && b.y < far * 0.3 - w;
        float red = clamp((far * 0.16 - length(p - m * 2.0)) * unit + 0.5, 0.0, 1.0) * step(fract(time / 40.0), 0.6);
        vec3 v = mix(plain(c), vec3(1.0), on || battery && !hollow ? amount / 100.0 : 0.0);
        return with(c, mix(v, vec3(0.95, 0.12, 0.1), red));""", {"amount": amount("Strength", 90)}),
    "binoculars": Kind("Binoculars", "Frames", """
        vec4 c = at(uv);
        vec2 p = square(inside(uv) - 0.5);
        float r = reach / 100.0, d = min(length(p - vec2(r * 0.75, 0.0)), length(p + vec2(r * 0.75, 0.0)));
        return with(c, plain(c) * smoothstep(r, r * 0.95, d));""", {"reach": amount("Size", 40, 5, 100)}),
}
MORE = {**BLUR, **LIGHT, **COLOUR, **MOTION, **SPLIT, **DISTORT, **STYLE, **PARTICLE, **FRAMES}
