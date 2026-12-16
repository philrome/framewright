"""More of the transitions in effects.py, which says how they are written."""
from ..core.animation import Param
from .kinds import Kind, amount, angle, color

SOFT = {"softness": amount("Edge softness", 5)}
K = "float k = 1.0 - abs(t * 2.0 - 1.0);\n"  # 0 at both ends and 1 in the middle
FOLD = "1.0 - abs(mod({}, 2.0) - 1.0)"  # mirrored beyond the edges


def wipe(label: str, code: str, along: str, **params) -> Kind:
    """One where `along`, from 0 to 1, says when each place changes."""
    return Kind(label, "Wipe", f"{code}\nreturn mix(a(uv), b(uv), past(t, clamp({along}, 0.0, 1.0), softness / 100.0 + 0.002));",
                {**params, **SOFT})


MORE_TRANSITIONS = {
    # --- dissolve
    "flash": Kind("White flash", "Dissolve", K + """
        return mix(t < 0.5 ? a(uv) : b(uv), vec4(tint, 1.0), k * k);""", {"tint": color("Colour", 1, 1, 1)}),
    "clouds": Kind("Clouds", "Dissolve", """
        vec2 p = square(uv);
        float n = noise(p * 3.0) * 0.6 + noise(p * 8.0 + 5.0) * 0.3 + noise(p * 20.0) * 0.1;
        return mix(a(uv), b(uv), past(t, clamp(n * 1.3 - 0.15, 0.0, 1.0), softness / 100.0 + 0.002));""", {"softness": amount("Edge softness", 25)}),
    "grainy": Kind("Grainy dissolve", "Dissolve", """
        return mix(a(uv), b(uv), step(hash(floor(uv * size / max(1.0, size.y / 540.0))), t * 1.001));"""),
    "bright_first": Kind("Bright parts first", "Dissolve", """
        vec4 x = a(uv), y = b(uv);
        return mix(x, y, past(t, 1.0 - clamp(light(x.rgb + y.rgb) / 2.0, 0.0, 1.0), 0.3));"""),
    "mosaic": Kind("Mosaic", "Dissolve", K + """
        vec2 cell = vec2(size.y / size.x, 1.0) / mix(size.y / 2.0, 10.0, sqrt(k));
        vec2 p = k < 0.02 ? uv : clamp((floor(uv / cell) + 0.5) * cell, 0.0, 1.0);
        return mix(a(p), b(p), smoothstep(0.35, 0.65, t));"""),
    # --- wipe
    "blinds": wipe("Blinds", "vec2 p = spin(-angle) * square(uv - 0.5);", "fract(p.x * count / 2.0)",
                   count=Param("Number", 10.0, 2, 80), angle=angle()),
    "checker": wipe("Chessboard", "vec2 p = floor(square(uv) * count);", "mod(p.x + p.y, 2.0) * 0.5 + fract(square(uv).x * count) * 0.5",
                    count=Param("Squares high", 6.0, 1, 40)),
    "squares": wipe("Random squares", "", "hash(floor(square(uv) * count))", count=Param("Squares high", 8.0, 1, 80)),
    "doors": wipe("Sliding doors", "vec2 p = spin(-angle) * (uv - 0.5);",
                  "abs(p.x) * 2.0 / (abs(cos(radians(angle))) + abs(sin(radians(angle))))", angle=angle()),
    "box": wipe("Rectangle", "vec2 p = abs(uv - 0.5) * 2.0;", "max(p.x, p.y)"),
    "diamond": wipe("Diamond", "vec2 p = abs(uv - 0.5);", "p.x + p.y"),
    "cross": wipe("Cross", "vec2 p = abs(uv - 0.5) * 2.0;", "min(p.x, p.y)"),
    "fan": wipe("Fan", "vec2 p = square(uv - vec2(0.5, 1.0));", "abs(atan(p.x, max(-p.y, 0.0001))) / 1.5708"),
    "pinwheel": wipe("Pinwheel", "vec2 p = square(uv - 0.5);", "fract(atan(p.y, p.x) / 6.28318 * floor(count))", count=Param("Blades", 6.0, 1, 24)),
    "spiral": wipe("Spiral", "vec2 p = square(uv - 0.5);", "(floor(length(p) * 5.0) + fract(atan(p.y, p.x) / 6.28318 + 1.0)) / 6.0"),
    "dots": wipe("Dots", "vec2 p = fract(square(uv) * count) - 0.5;", "length(p) * 0.9 + uv.x * 0.36", count=Param("Dots high", 8.0, 1, 60)),
    "stripes": wipe("Diagonal stripes", "vec2 p = square(uv);", "mod(floor((p.x + p.y) * 8.0), 2.0) < 1.0 ? uv.x : 1.0 - uv.x"),
    "waves": wipe("Wave", "", "(uv.x + sin(uv.y * 14.0) * 0.06 + 0.06) / 1.12"),
    "drips": wipe("Dripping paint", "float n = noise(vec2(uv.x * 18.0, 2.0)) * 0.6 + noise(vec2(uv.x * 50.0, 7.0)) * 0.2;", "(uv.y + 0.8 - n) / 1.8"),
    "heart": Kind("Heart", "Wipe", """
        vec2 p = square(uv - vec2(0.5, 0.48)) * vec2(1.0, -1.0) / (ease * 4.5 + 0.0001);
        float q = dot(p, p) - 0.12;
        return mix(a(uv), b(uv), step(q * q * q, p.x * p.x * p.y * p.y * p.y * 0.35) * step(0.0005, t));"""),
    "star": Kind("Star", "Wipe", """
        vec2 p = spin(t * 70.0) * square(uv - 0.5);
        float part = 0.62832, at_ = abs(mod(atan(p.x, -p.y) + part, part * 2.0) - part);  // the angle to the nearest point
        float r = 0.4 * sin(part) / (sin(at_) + 0.4 * sin(part - at_));
        return mix(a(uv), b(uv), step(length(p), t * t * 3.0 * r) * step(0.0005, t));"""),
    # --- move
    "whip": Kind("Whip pan", "Move", K + """
        vec2 d = spin(angle) * vec2(1.0, 0.0);
        vec4 sum = vec4(0.0);
        for (int i = 0; i < 24; i++) {
            vec2 p = uv + d * (ease * 2.0 + (float(i) / 24.0 - 0.5) * k * amount / 120.0);
            p = """ + FOLD.format("p") + """;
            sum += mix(a(p), b(p), smoothstep(0.42, 0.58, t));
        }
        return sum / 24.0;""", {"angle": angle("Direction"), "amount": amount("Blur", 60)}),
    "zoom_blur": Kind("Zoom blur", "Move", K + """
        vec4 sum = vec4(0.0);
        for (int i = 0; i < 24; i++) {
            vec2 p = (uv - 0.5) * (1.0 - k * (float(i) / 24.0) * amount / 110.0) + 0.5;
            sum += mix(a(p), b(p), smoothstep(0.35, 0.65, t));
        }
        return sum / 24.0;""", {"amount": amount(default=80)}),
    "pull": Kind("Pull in", "Move", """
        if (arriving > 0.5) return b((uv - 0.5) / max(ease, 0.0001) + 0.5);
        vec4 x = a((uv - 0.5) / max(1.0 - ease, 0.0001) + 0.5);
        return x + b(uv) * (1.0 - x.a);"""),
    "pop": Kind("Pop out", "Move", """
        float s = 1.0 - pow(1.0 - t, 3.0) * cos(t * 9.0);
        vec4 y = b((uv - 0.5) / max(s, 0.0001) + 0.5);
        return y + a(uv) * (1.0 - y.a) * (1.0 - smoothstep(0.75, 1.0, t) * leaving);"""),
    "spin_zoom": Kind("Spin away", "Move", """
        if (arriving > 0.5) return b(spin((1.0 - ease) * turn) * square(uv - 0.5) / square(vec2(1.0)) / max(ease, 0.0001) + 0.5);
        vec4 x = a(spin(-ease * turn) * square(uv - 0.5) / square(vec2(1.0)) / max(1.0 - ease, 0.0001) + 0.5);
        return x + b(uv) * (1.0 - x.a);""", {"turn": angle("Turn", 270)}),
    "split_move": Kind("Split apart", "Move", """
        float y = uv.y + (uv.y < 0.5 ? ease : -ease) * 0.5;
        return (uv.y < 0.5) == (y < 0.5) ? a(vec2(uv.x, y)) : b(uv);"""),
    "bars": Kind("Moving bars", "Move", """
        float many = max(2.0, count), n = floor(uv.x * many), up = mod(n, 2.0) * 2.0 - 1.0;
        float s = clamp(ease * 1.6 - n / many * 0.6, 0.0, 1.0);
        return a(uv + vec2(0.0, up * s)) + b(uv + vec2(0.0, up * (s - 1.0)));""", {"count": Param("Bars", 8.0, 2, 40)}),
    "squeeze": Kind("Squeeze", "Move", """
        float e = 1.0 - ease;
        return uv.x < e ? a(vec2(uv.x / max(e, 0.0001), uv.y)) : b(vec2((uv.x - e) / max(ease, 0.0001), uv.y));"""),
    "cube": Kind("Cube", "Move", """
        float e = ease, x;
        if (uv.x < 1.0 - e) {
            x = uv.x / max(1.0 - e, 0.0001);
            return a(vec2(x, (uv.y - 0.5) * (1.0 + 0.45 * e * (1.0 - x)) + 0.5)) * vec4(vec3(1.0 - 0.5 * e), 1.0);
        }
        x = (uv.x - 1.0 + e) / max(e, 0.0001);
        return b(vec2(x, (uv.y - 0.5) * (1.0 + 0.45 * (1.0 - e) * x) + 0.5)) * vec4(vec3(0.5 + 0.5 * e), 1.0);"""),
    "flip": Kind("Flip over", "Move", """
        float c = cos(ease * 3.14159), s = sin(ease * 3.14159), x = (uv.x - 0.5) / max(abs(c), 0.0001);
        vec2 p = vec2(x, (uv.y - 0.5) * (1.0 + x * s * 0.6 * sign(c))) + 0.5;
        return c > 0.0 ? a(p) : b(p);"""),
    "page": Kind("Turn the page", "Move", """
        vec2 d = normalize(vec2(1.0, 0.25));
        float e = ease, f = (1.0 - e) * (d.x + d.y), x = dot(uv, d);  // f is where the page is folded
        if (x > f) return b(uv) * vec4(vec3(1.0 - 0.5 * (1.0 - e) * smoothstep(0.15, 0.0, x - f)), 1.0);
        vec4 back = a(uv + d * 2.0 * (f - x));
        return back.a > 0.0 && t > 0.001 ? vec4(mix(back.rgb, vec3(0.85 * back.a), 0.75) * (0.75 + 0.25 * smoothstep(0.0, 0.08, f - x)), back.a) : a(uv);"""),
    "fall": Kind("Fall down", "Move", """
        if (arriving > 0.5) return b(uv + vec2(0.0, (1.0 - t) * (1.0 - t)));
        vec2 o = vec2(0.0, 1.0);
        vec4 x = a(spin(ease * 25.0) * square(uv - o) / square(vec2(1.0)) + o - vec2(0.0, t * t * 1.8));
        return x + b(uv) * (1.0 - x.a);"""),
    "bounce": Kind("Bounce in", "Move", """
        vec4 top = b(uv + vec2(0.0, abs(cos(t * 10.9956)) * (1.0 - t) * (1.0 - t)));
        return top + a(uv) * (1.0 - top.a) * (1.0 - smoothstep(0.7, 1.0, t) * leaving);"""),
    "tiles": Kind("Flying tiles", "Move", """
        vec2 n = vec2(8.0, 5.0), cell = floor(uv * n);
        float s = clamp(t * 1.7 - hash(cell) * 0.7, 0.0, 1.0);
        if (arriving > 0.5) s = 1.0 - s;
        vec2 f = (fract(uv * n) - 0.5) / max(1.0 - s, 0.0001);
        vec4 x = max(abs(f.x), abs(f.y)) <= 0.5 ? (arriving > 0.5 ? b((cell + 0.5 + f) / n) : a((cell + 0.5 + f) / n)) : vec4(0.0);
        if (arriving > 0.5) return x;
        return x + b(uv) * (1.0 - x.a);"""),
    # --- style
    "rgb": Kind("Colour split", "Style", K + """
        vec2 d = vec2(k * amount / 700.0, 0.0);
        float m = smoothstep(0.4, 0.6, t);
        vec4 l = mix(a(uv + d), b(uv + d), m), c = mix(a(uv), b(uv), m), r = mix(a(uv - d), b(uv - d), m);
        return vec4(l.r, c.g, r.b, max(c.a, max(l.a, r.a)));""", {"amount": amount(default=60)}),
    "shake": Kind("Shake", "Style", K + """
        float beat = floor(t * 20.0);
        vec2 d = (vec2(hash(vec2(beat, 1.0)), hash(vec2(2.0, beat))) - 0.5) * k * amount / 400.0;
        vec4 sum = vec4(0.0);
        for (int i = 0; i < 8; i++) {
            vec2 p = uv + d * (1.0 + float(i) / 8.0);
            p = """ + FOLD.format("p") + """;
            sum += t < 0.5 ? a(p) : b(p);
        }
        return sum / 8.0;""", {"amount": amount(default=60)}),
    "burn": Kind("Burn through", "Style", """
        vec2 p = square(uv);
        float n = noise(p * 4.0) * 0.65 + noise(p * 13.0) * 0.25 + noise(p * 37.0) * 0.1, e = t * 1.3 - 0.12 - n;
        float on = smoothstep(0.0, 0.1, t) * smoothstep(1.0, 0.9, t), fire = exp(-e * e * 900.0) * on;
        vec4 c = mix(a(uv), b(uv), smoothstep(0.0, 0.01, e));
        c.rgb *= 1.0 - (e < 0.0 ? smoothstep(-0.09, 0.0, e) : 0.0) * on;
        return vec4(lighten(c.rgb, vec3(1.0, 0.45, 0.1) * fire * 1.4), max(c.a, fire));"""),
    "film_roll": Kind("Film roll", "Style", K + """
        vec4 sum = vec4(0.0);
        for (int i = 0; i < 10; i++) {
            float q = uv.y + ease * 3.0 + (float(i) / 10.0 - 0.5) * k * 0.25;
            vec2 p = vec2(uv.x, fract(q));
            sum += q < 2.0 ? a(p) : b(p);
        }
        return sum / 10.0;"""),
    "tv": Kind("TV switches off", "Style", K + """
        vec2 s = vec2(1.0 - smoothstep(0.65, 1.0, k), 1.0 - smoothstep(0.0, 0.7, k) * 0.994);
        vec2 p = (uv - 0.5) / max(s, vec2(0.0001)) + 0.5;
        vec4 c = t < 0.5 ? a(p) : b(p);
        return vec4(mix(c.rgb, vec3(c.a), smoothstep(0.2, 0.8, k)), c.a);"""),
    "swirl": Kind("Swirl", "Style", K + """
        vec2 p = square(uv - 0.5);
        p = spin(k * turn * max(0.0, 1.0 - length(p))) * p / square(vec2(1.0)) + 0.5;
        p = """ + FOLD.format("p") + """;
        return mix(a(p), b(p), smoothstep(0.35, 0.65, t));""", {"turn": angle("Turn", 360)}),
    "water": Kind("Water", "Style", K + """
        vec2 q = square(uv) * 6.0, p = uv + (vec2(noise(q + t * 3.0), noise(q + 20.0 - t * 3.0)) - 0.5) * k * amount / 250.0;
        p = """ + FOLD.format("p") + """;
        return mix(a(p), b(p), smoothstep(0.3, 0.7, t));""", {"amount": amount()}),
    "kaleidoscope": Kind("Kaleidoscope", "Style", K + """
        vec2 p = square(uv - 0.5);
        float w = 6.28318 / 8.0, n = abs(mod(atan(p.y, p.x) + t * 2.0, w) - w / 2.0);
        vec2 q = vec2(cos(n), sin(n)) * length(p) / square(vec2(1.0)) + 0.5;
        q = mix(uv, """ + FOLD.format("q") + """, smoothstep(0.0, 0.35, k));
        return mix(a(q), b(q), smoothstep(0.4, 0.6, t));"""),
    "blocks": Kind("Broken signal", "Style", K + """
        vec2 cell = floor(uv * vec2(14.0, 9.0));
        float beat = floor(t * 12.0), h = hash(cell + beat * 3.1);
        vec2 p = uv + (vec2(h, hash(cell + beat + 7.0)) - 0.5) * step(0.45, h) * k * 0.4;
        p = """ + FOLD.format("p") + """;
        return t + (hash(cell + beat * 1.3) - 0.5) * k > 0.5 ? b(p) : a(p);"""),
    "lens": Kind("Lens", "Style", K + """
        vec2 p = uv - 0.5;
        p = p * (1.0 + k * (dot(p, p) * 1.6 - 0.8)) + 0.5;
        return mix(a(p), b(p), smoothstep(0.35, 0.65, t));"""),
}
