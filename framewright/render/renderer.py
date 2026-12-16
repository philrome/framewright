"""Draws frames with OpenGL, on screen for preview and off screen for export.

Inside, every texture has its top row first and holds premultiplied colour. A clip without effects or masks is drawn
straight from its source. Otherwise it goes through floating point textures in this order: effects, then crop and the
masks that cut out the clip, then effects that reach outside the picture (glow, shadow), then onto the canvas.
"""
import logging
import math
import os

import moderngl
import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage, QOpenGLContext, QPainter, QPainterPathStroker, QTransform

from ..media import hdr
from ..media.decode import Picture
from ..media.hdr import yuv_to_rgb
from . import effects as E
from .grade import curve_table, read_cube
from .layout import fitted, followed, mask_outline, matrix, placement, straightened
from .scene import Frame, Layer

log = logging.getLogger(__name__)

PLACE = """
#version 330
in vec2 corner;
uniform mat3 place;
uniform vec2 pad;  // room for a soft edge, as a fraction of the picture
out vec2 uv;
void main() {
    uv = corner + (corner * 2.0 - 1.0) * pad;
    vec3 p = place * vec3(uv, 1.0);
    gl_Position = vec4(p.xy, 0.0, p.z);  // p.z is 1 unless a planar tracker tilts the picture
}
"""
WHOLE = """
#version 330
in vec2 corner;
out vec2 uv;
void main() { uv = corner; gl_Position = vec4(corner * 2.0 - 1.0, 0.0, 1.0); }
"""
COVER = """
uniform vec4 crop;  // left, top, right, bottom
uniform mat3 lying;  // from the picture to the picture as it lies, held still and straightened
float within(vec2 p, vec4 box) {
    vec2 e = min(p - box.xy, box.zw - p) / max(fwidth(p), vec2(1e-6)) + 0.5;
    return clamp(e.x, 0.0, 1.0) * clamp(e.y, 0.0, 1.0);
}
float cover(vec2 p) {
    return min(within((lying * vec3(p, 1.0)).xy, crop), within(p, vec4(0.0, 0.0, 1.0, 1.0)));
}
"""
LAYER = """
#version 330
uniform sampler2D plane0, plane1, plane2, matte;
uniform bool cut_out;
uniform bool yuv, paired, premultiplied;  // paired: both colour differences are in plane1
uniform vec3 offset;
uniform float gain;
uniform int hdr;  // 1 for PQ, 2 for HLG
uniform vec3 knee_curve;
uniform mat3 to_709;
uniform mat3 to_rgb, turn;
uniform float opacity;
uniform vec4 area;
in vec2 uv;
out vec4 color;
""" + COVER + """
vec3 to_sdr(vec3 e) {  // see media/hdr.py
    vec3 light;
    if (hdr == 2) {
        light = mix((exp((e - 0.55991073) / 0.17883277) + 0.28466892) / 12.0, e * e / 3.0, vec3(lessThanEqual(e, vec3(0.5))));
        light *= pow(max(dot(light, vec3(0.2627, 0.678, 0.0593)), 1e-6), 0.2) * 1000.0 / """ + str(hdr.WHITE) + """;
    } else {
        vec3 p = pow(e, vec3(1.0 / 78.84375));
        light = pow(max(p - 0.8359375, 0.0) / (18.8515625 - 18.6875 * p), vec3(1.0 / 0.1593017578125)) * 10000.0 / """ + str(hdr.WHITE) + """;
    }
    light = max(to_709 * light, 0.0);
    float most = clamp(max(light.r, max(light.g, light.b)), 1e-6, """ + str(hdr.PEAK) + """);
    if (most > """ + str(hdr.KNEE) + """) light *= knee_curve.x * (most + knee_curve.y) / (most + knee_curve.z) / most;
    return pow(clamp(light, 0.0, 1.0), vec3(1.0 / 2.4));
}
void main() {
    vec2 whole = (uv - area.xy) / area.zw;
    vec2 p = (turn * vec3(whole, 1.0)).xy;
    vec4 c;
    if (yuv) {
        vec2 second = paired ? texture(plane1, p).rg : vec2(texture(plane1, p).r, texture(plane2, p).r);
        c = vec4(clamp(to_rgb * (vec3(texture(plane0, p).r, second) * gain - offset), 0.0, 1.0), 1.0);
        if (hdr > 0) c.rgb = to_sdr(c.rgb);
    } else {
        c = texture(plane0, p);
        if (!premultiplied) c.rgb *= c.a;
    }
    if (cut_out) c *= texture(matte, p).r;
    color = c * opacity * cover(whole);
}
"""
CUT = """
#version 330
uniform sampler2D image, mask;
uniform vec4 area;
in vec2 uv;
out vec4 color;
""" + COVER + """
void main() { color = texture(image, uv) * texture(mask, uv).r * cover((uv - area.xy) / area.zw); }
"""
BLUR = """
#version 330
uniform sampler2D image;
uniform vec2 along;  // one pixel
uniform float sigma, threshold;
in vec2 uv;
out vec4 color;
void main() {
    vec4 sum = vec4(0.0);
    float total = 0.0;
    int reach = int(ceil(sigma * 3.0));
    for (int i = -reach; i <= reach; i++) {
        float w = exp(-0.5 * float(i * i) / max(sigma * sigma, 1e-4));
        vec4 c = texture(image, uv + along * float(i));
        if (threshold > 0.0) c *= smoothstep(threshold - 0.05, threshold + 0.1, dot(c.rgb, vec3(0.2126, 0.7152, 0.0722)));
        sum += c * w;
        total += w;
    }
    color = sum / total;
}
"""
COPY = """
#version 330
uniform sampler2D image;
in vec2 uv;
out vec4 color;
void main() { color = texture(image, uv); }
"""
STRENGTH = """
#version 330
uniform sampler2D image;
uniform float factor, invert;
in vec2 uv;
out vec4 color;
void main() { color = vec4(abs(texture(image, uv).r - invert) * factor); }
"""
MIX = """
#version 330
uniform sampler2D image, other, mask;
uniform float factor;
in vec2 uv;
out vec4 color;
void main() { color = mix(texture(image, uv), texture(other, uv), texture(mask, uv).r * factor); }
"""
TO_PLANE = """
#version 330
uniform sampler2D image;
uniform vec3 weights;
uniform float offset;
in vec2 uv;
out float value;
void main() { value = dot(texture(image, uv).rgb, weights) + offset; }
"""
EFFECT = """
#version 330
uniform sampler2D image, soft_image, curves;
uniform sampler3D lut;
uniform float lut_size;
uniform vec2 size;
uniform float unit, time;
uniform vec4 area;
in vec2 uv;
out vec4 color;
"""
TRANSITION = """
#version 330
uniform sampler2D image, going, coming;
uniform vec2 size;
uniform float t, time, leaving, arriving;  // leaving is 1 when nothing takes the place of `a`, arriving when nothing was before `b`
in vec2 uv;
out vec4 color;
const vec4 area = vec4(0.0, 0.0, 1.0, 1.0);
#define ease (t * t * (3.0 - 2.0 * t))
bool beyond(vec2 p) { return any(lessThan(p, vec2(0.0))) || any(greaterThan(p, vec2(1.0))); }
vec4 a(vec2 p) { return beyond(p) ? vec4(0.0) : texture(going, p); }
vec4 b(vec2 p) { return beyond(p) ? vec4(0.0) : texture(coming, p); }
"""
# Blend modes that need to know what is below. `a` is that and `b` the layer, both from 0 to 1.
FORMULAS = {
    "darken": "min(a, b)", "lighten": "max(a, b)", "linear_burn": "max(a + b - 1.0, 0.0)",
    "burn": "burn(a, b)", "dodge": "dodge(a, b)", "overlay": "hard(b, a)", "hard": "hard(a, b)", "soft": "soft(a, b)",
    "vivid": "mix(burn(a, 2.0 * b), dodge(a, 2.0 * b - 1.0), step(0.5, b))",
    "difference": "abs(a - b)", "exclusion": "a + b - 2.0 * a * b", "subtract": "max(a - b, 0.0)",
    "divide": "min(a / max(b, 1e-4), 1.0)",
    "hue": "with_light(with_spread(b, spread(a)), light(a))", "saturation": "with_light(with_spread(a, spread(b)), light(a))",
    "colour": "with_light(b, light(a))", "luminosity": "with_light(a, light(b))",
}
COMPOSITE = """
#version 330
uniform sampler2D image, other;  // what is below, and the layer, both premultiplied
in vec2 uv;
out vec4 color;
vec3 hard(vec3 a, vec3 b) { return mix(2.0 * a * b, 1.0 - 2.0 * (1.0 - a) * (1.0 - b), step(0.5, b)); }
vec3 burn(vec3 a, vec3 b) { return mix(1.0 - min((1.0 - a) / max(b, 1e-4), 1.0), vec3(1.0), step(1.0 - 1e-4, a)); }
vec3 dodge(vec3 a, vec3 b) { return mix(min(a / max(1.0 - b, 1e-4), 1.0), vec3(0.0), step(a, vec3(1e-4))); }
vec3 soft(vec3 a, vec3 b) {
    vec3 d = mix(((16.0 * a - 12.0) * a + 4.0) * a, sqrt(a), step(0.25, a));
    return mix(a - (1.0 - 2.0 * b) * a * (1.0 - a), a + (2.0 * b - 1.0) * (d - a), step(0.5, b));
}
float light(vec3 c) { return dot(c, vec3(0.3, 0.59, 0.11)); }
float spread(vec3 c) { return max(c.r, max(c.g, c.b)) - min(c.r, min(c.g, c.b)); }
vec3 with_light(vec3 c, float to) {
    c += to - light(c);
    float low = min(c.r, min(c.g, c.b)), high = max(c.r, max(c.g, c.b));
    if (low < 0.0) c = to + (c - to) * to / max(to - low, 1e-5);
    if (high > 1.0) c = to + (c - to) * (1.0 - to) / max(high - to, 1e-5);
    return c;
}
vec3 with_spread(vec3 c, float to) {
    float low = min(c.r, min(c.g, c.b));
    return (c - low) * to / max(spread(c), 1e-5);
}
void main() {
    vec4 below = texture(image, uv), over = texture(other, uv);
    vec3 a = clamp(below.rgb / max(below.a, 1e-5), 0.0, 1.0), b = clamp(over.rgb / max(over.a, 1e-5), 0.0, 1.0);
    vec3 both = clamp(FORMULA, 0.0, 1.0);
    color = vec4(over.rgb * (1.0 - below.a) + below.rgb * (1.0 - over.a) + both * below.a * over.a, below.a + over.a * (1.0 - below.a));
}
"""
# From an upright position to one in a picture that is still to be rotated counter-clockwise.
AS_IT_IS = 1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0
TURNS = {0: ((1, 0, 0), (0, 1, 0)), 90: ((0, -1, 1), (1, 0, 0)), 180: ((-1, 0, 1), (0, -1, 1)),
         270: ((0, 1, 0), (-1, 0, 1))}
BLEND = {"normal": (moderngl.ONE, moderngl.ONE_MINUS_SRC_ALPHA), "add": (moderngl.ONE, moderngl.ONE),
         "screen": (moderngl.ONE, moderngl.ONE_MINUS_SRC_COLOR),
         "multiply": (moderngl.DST_COLOR, moderngl.ONE_MINUS_SRC_ALPHA)}
MOST_PIXELS = 4096  # longest side of the textures clips are processed in


class QtLoader:
    """Gives ModernGL the OpenGL library Qt is using, which may be the software fallback."""

    def load_opengl_function(self, name):
        return QOpenGLContext.currentContext().getProcAddress(name.encode()) or 0

    def load(self, name):
        return self.load_opengl_function(name)

    def release(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass


def wrap_current_context() -> moderngl.Context:
    moderngl.init_context(loader=QtLoader())
    return moderngl.get_context()


class _Textures:
    """GPU textures for one picture, reused while the next picture has the same shape."""

    def __init__(self, ctx):
        self.ctx = ctx
        self.textures = []
        self.picture = self.matte = None

    def upload(self, picture: Picture):
        if picture is self.picture:  # a still, or a repeated frame
            return
        self.picture = picture
        dtype = "nu2" if picture.deep else "f1"
        shapes = [((w, h), n, dtype) for w, h, n, _ in picture.planes]
        if shapes != [(t.size, t.components, t.dtype) for t in self.textures]:
            self.release()
            self.textures = [self.ctx.texture(size, n, alignment=1, dtype=dtype) for size, n, _ in shapes]
            for texture in self.textures:
                texture.repeat_x = texture.repeat_y = False
        for texture, (_, _, _, data) in zip(self.textures, picture.planes):
            texture.write(data, alignment=1)
            texture.build_mipmaps()  # keeps large footage clean when drawn small
        if self.matte and (not picture.matte or self.matte.size != picture.matte[:2]):
            self.matte.release()
            self.matte = None
        if picture.matte:
            self.matte = self.matte or self.ctx.texture(picture.matte[:2], 1, alignment=1)
            self.matte.repeat_x = self.matte.repeat_y = False
            self.matte.write(picture.matte[2], alignment=1)

    def release(self):
        for texture in self.textures:
            texture.release()
        if self.matte:
            self.matte.release()
        self.textures, self.matte = [], None


class _Group:
    """The textures of a nested sequence."""

    def __init__(self, ctx):
        self.ctx, self.layers = ctx, []

    def upload(self, frame: Frame):
        upload_all(self.ctx, self.layers, frame.layers)

    def release(self):
        upload_all(self.ctx, self.layers, [])


def upload_all(ctx, stack: list, layers: list[Layer]):
    """Put the pictures of `layers` on the GPU, reusing the textures in `stack`."""
    while len(stack) > len(layers):
        stack.pop().release()
    for i, layer in enumerate(layers):
        kind = _Group if isinstance(layer.picture, Frame) else _Textures
        if i == len(stack):
            stack.append(kind(ctx))
        elif type(stack[i]) is not kind:
            stack[i].release()
            stack[i] = kind(ctx)
        if layer.picture is not None:
            stack[i].upload(layer.picture)


class _Target:
    """A texture that can be drawn into."""

    def __init__(self, ctx, size, components, dtype):
        self.kind = size, components, dtype
        self.size = size
        self.idle = 0
        self.texture = ctx.texture(size, components, dtype=dtype)
        self.texture.repeat_x = self.texture.repeat_y = False
        self.buffer = ctx.framebuffer([self.texture])

    def release(self):
        self.buffer.release()
        self.texture.release()


class Renderer:
    def __init__(self, ctx: moderngl.Context):
        self.ctx = ctx
        self.corners = ctx.buffer(np.array([0, 0, 1, 0, 0, 1, 1, 1], "f4").tobytes())
        self.frame = None
        self.layers = []
        self.problem = ""  # an effect this graphics driver could not run
        self._programs = {}
        self._free = {}  # kind -> targets not in use
        self._masks = {}  # what was drawn -> texture
        self._tables = {}  # curves, or the path of a LUT -> texture, or None if it cannot be used
        self._quad("layer", PLACE, LAYER)  # so a driver that cannot do this fails at the start

    # --- plumbing ----------------------------------------------------------------------------------------------------

    def _quad(self, name: str, vertex: str, fragment: str):
        """The compiled program and a quad to draw with it."""
        if name not in self._programs:
            program = self.ctx.program(vertex, fragment)
            self._programs[name] = program, self.ctx.vertex_array(program, [(self.corners, "2f", "corner")])
        return self._programs[name]

    @staticmethod
    def _run(quad, textures: dict, **uniforms):
        program, array = quad
        for i, (name, texture) in enumerate(textures.items()):
            if name in program:  # the compiler drops those the code does not use
                texture.use(i)
                program[name] = i
        for name, value in uniforms.items():
            if name in program:
                program[name] = value
        array.render(moderngl.TRIANGLE_STRIP)

    def _take(self, size, components=4, dtype="f2") -> _Target:
        """A texture to draw into, made current. Its contents are undefined."""
        free = self._free.setdefault((size, components, dtype), [])
        target = free.pop() if free else _Target(self.ctx, size, components, dtype)
        target.idle = 0
        target.texture.filter = moderngl.LINEAR, moderngl.LINEAR  # mipmaps from its last use are out of date
        self._onto(target)
        return target

    def _onto(self, target: _Target):
        target.buffer.use()
        self.ctx.viewport = (0, 0, *target.size)

    def _give(self, *targets: _Target):
        for target in targets:
            self._free.setdefault(target.kind, []).append(target)

    def _tidy(self):
        """Free textures that have not been needed for a while."""
        for kind, free in list(self._free.items()):
            for target in list(free):
                target.idle += 1
                if target.idle > 60:
                    target.release()
                    free.remove(target)
            if not free:
                del self._free[kind]
        while len(self._masks) > 32:
            self._masks.pop(next(iter(self._masks))).release()

    def upload(self, frame: Frame | None):
        self.frame = frame
        upload_all(self.ctx, self.layers, frame.layers if frame else [])

    # --- drawing -----------------------------------------------------------------------------------------------------

    def draw(self, target, width: int, height: int, surround=(0.0, 0.0, 0.0), zoom=1.0, pan=(0.0, 0.0), flip=True):
        """Fit the frame's canvas inside a width x height framebuffer. `surround` fills what is left over.

        `zoom` and `pan` (in target pixels) magnify the view. `flip` is for the screen, whose first row is at the bottom.
        """
        target.use()
        self.ctx.viewport = (0, 0, width, height)
        self.ctx.disable(moderngl.BLEND)
        self.ctx.clear(*surround, 1.0)
        if self.frame is None:
            return
        fit = min(width / self.frame.width, height / self.frame.height) * zoom
        w, h = max(1, round(self.frame.width * fit)), max(1, round(self.frame.height * fit))
        left, top = round((width - w) / 2 + pan[0]), round((height - h) / 2 + pan[1])
        view = left, height - h - top if flip else top, w, h

        def back():
            """Return to the canvas after drawing into other textures."""
            target.use()
            self.ctx.viewport = view
            self.ctx.enable(moderngl.BLEND)
        # A viewport may stick out of the framebuffer, but the cleared area must not.
        x, y = max(0, view[0]), max(0, view[1])
        black = x, y, min(width, view[0] + w) - x, min(height, view[1] + h) - y
        if black[2] > 0 and black[3] > 0:
            self.ctx.clear(0.0, 0.0, 0.0, 1.0, viewport=black)
        self.canvas = self.frame.width, self.frame.height
        if any(layer.adjust or layer.blend in FORMULAS for layer in self.frame.layers):  # it needs the picture so far in a texture
            shrink = min(1.0, MOST_PIXELS / max(w, h))
            whole = self._take((max(1, round(w * shrink)), max(1, round(h * shrink))))
            self.ctx.clear(0.0, 0.0, 0.0, 1.0)
            self._compose(self.frame, self.layers, whole)
            back()
            self.ctx.blend_func = *BLEND["normal"], moderngl.ONE, moderngl.ONE_MINUS_SRC_ALPHA
            self._picture([whole.texture], QTransform(2, 0, 0, -2 if flip else 2, -1, 1 if flip else -1), None, premultiplied=True)
            self._give(whole)
        else:
            self._stack(self.frame, self.layers, w, h, flip, back)
        self._tidy()

    def _compose(self, frame: Frame, stack: list, target: _Target):
        """Draw a frame's layers over what is in a texture."""
        def back():
            self._onto(target)
            self.ctx.enable(moderngl.BLEND)
        self._stack(frame, stack, *target.size, False, back, target)
        self.ctx.disable(moderngl.BLEND)

    def _stack(self, frame: Frame, stack: list, w: int, h: int, flip: bool, back, target: _Target | None = None):
        pairs = list(zip(frame.layers, stack))
        while pairs:
            layer, textures = pairs.pop(0)
            if layer.adjust:
                self._adjust(layer, target)
                continue
            if layer.passage is None:
                if layer.blend not in FORMULAS:
                    self._draw_layer(layer, textures, w, h, flip, back, layer.blend)
                    continue
                over = self._take(target.size)
                self.ctx.clear()

                def onto(over=over):
                    self._onto(over)
                    self.ctx.enable(moderngl.BLEND)
                self._draw_layer(layer, textures, w, h, False, onto, "normal")
                self._blend(over, target, layer.blend)
                self._give(over)
                back()
                continue
            together = [(layer, textures)]
            if pairs and pairs[0][0].passage is layer.passage and not pairs[0][0].adjust:
                together.append(pairs.pop(0))
            self._draw_transition(together, w, h, flip, back, target)

    def _blend(self, over: _Target, target: _Target, blend: str):
        """Put a picture over what is in `target`, with one of the FORMULAS."""
        self.ctx.disable(moderngl.BLEND)
        before = self._take(target.size)
        self._run(self._quad("copy", WHOLE, COPY), {"image": target.texture})
        self._onto(target)
        self._run(self._quad("blend " + blend, WHOLE, COMPOSITE.replace("FORMULA", FORMULAS[blend])),
                  {"image": before.texture, "other": over.texture})
        self._give(before)

    def _adjust(self, layer: Layer, target: _Target):
        """Apply a layer's effects to everything below it. Its transitions fade the effects in and out."""
        size = target.size
        work = size, size[0] / self.canvas[0], (0.0, 0.0, 1.0, 1.0), self.canvas, 0.0
        self.ctx.disable(moderngl.BLEND)
        before, now = [self._take(size) for _ in range(2)]
        for copy in (before, now):
            self._onto(copy)
            self._run(self._quad("copy", WHOLE, COPY), {"image": target.texture})
        for effect in layer.effects:
            now = self._apply(effect, E.EFFECTS[effect.kind], layer, now, work)
        mask = self._mask([m for m in layer.masks if not m.target], work)
        factor = layer.values["opacity"] / 100
        if layer.passage:
            factor *= layer.passage.t if layer.coming else 1 - layer.passage.t
        self._onto(target)
        self._run(self._quad("mix", WHOLE, MIX), {"image": before.texture, "other": now.texture, "mask": mask.texture}, factor=factor)
        self._give(before, now, mask)

    def _draw_transition(self, pairs, width: int, height: int, flip: bool, back, target: _Target | None = None):
        passage = pairs[0][0].passage
        shrink = min(1.0, MOST_PIXELS / max(width, height))
        size = max(1, round(width * shrink)), max(1, round(height * shrink))
        sides = {}
        for coming in (False, True):
            side = sides[coming] = self._take(size)
            self.ctx.clear()

            def onto(side=side):
                self._onto(side)
                self.ctx.enable(moderngl.BLEND)
            for layer, textures in pairs:
                if layer.coming == coming:
                    self._draw_layer(layer, textures, *size, False, onto, "normal")
            self.ctx.disable(moderngl.BLEND)
        result = self._take(size)
        name = passage.kind if passage.kind in E.TRANSITIONS else "dissolve"
        self._run(self._custom("transition " + name, TRANSITION, E.TRANSITIONS[name]),
                  {"going": sides[False].texture, "coming": sides[True].texture, "image": sides[passage.t > 0.5].texture},
                  size=size, t=passage.t, time=float(passage.time),
                  leaving=float(not any(layer.coming for layer, _ in pairs)),
                  arriving=float(all(layer.coming for layer, _ in pairs)), **passage.values)
        blend = pairs[-1][0].blend
        if blend in FORMULAS:
            self._blend(result, target, blend)
            back()
        else:
            back()
            self.ctx.blend_func = *BLEND[blend], moderngl.ONE, moderngl.ONE_MINUS_SRC_ALPHA
            place = QTransform(2, 0, 0, -2 if flip else 2, -1, 1 if flip else -1)
            self._picture([result.texture], place, None, premultiplied=True)
        self._give(result, *sides.values())

    def _custom(self, name: str, prelude: str, kind: E.Kind):
        """Compile an entry of the effects file, or a plain copy if this graphics driver refuses it."""
        if name not in self._programs:
            types = {"color": "vec3", "wheel": "vec2"}
            settings = "".join(f"uniform {types.get(p.kind, 'float')} {n};\n" for n, p in kind.params.items() if p.kind != "curve")
            soft = "vec4 soft = texture(soft_image, uv);\n" if kind.blur else ""
            try:
                self._quad(name, WHOLE, f"{prelude}{settings}{E.HELPERS}vec4 result() {{\n{soft}{kind.code}\n}}\n"
                                        "void main() { color = result(); }")
            except moderngl.Error as e:
                log.error("%s does not compile: %s", name, e)
                self.problem = f"{kind.label} does not work with this graphics driver."
                self._programs[name] = self._quad("copy", WHOLE, COPY)
        return self._programs[name]

    def _draw_layer(self, layer: Layer, textures: _Textures, width: int, height: int, flip: bool, back, blend: str):
        """Draw a clip on a canvas that is width x height pixels. `back` makes that canvas current."""
        p, values, canvas, nested = layer.picture, layer.values, self.canvas, isinstance(layer.picture, Frame)
        w, h = (p.height, p.width) if not nested and p.rotation % 180 == 90 else (p.width, p.height)
        size = layer.size or fitted(w, h, *canvas)
        # Project pixels to the device's -1 to 1, with the top at 1 on the screen and at -1 in textures.
        device = QTransform(2 / canvas[0], 0, 0, (-2 if flip else 2) / canvas[1], -1, 1 if flip else -1)
        place = placement(values, size, *canvas) * followed({"follow": layer.follow}) * device
        crop = values["left"] / 100, values["top"] / 100, 1 - values["right"] / 100, 1 - values["bottom"] / 100
        bleed = layer.bleed
        if bleed:  # from here on the picture includes it
            place = QTransform.fromTranslate(-bleed, -bleed) * place
            crop = tuple(c if c == i // 2 else (bleed + c * size[i % 2]) / (size[i % 2] + 2 * bleed) for i, c in enumerate(crop))
            size = size[0] + 2 * bleed, size[1] + 2 * bleed
        lying = AS_IT_IS
        if values["tilt"] or values.get("steady"):
            sides = {"left": crop[0] * 100, "top": crop[1] * 100, "right": 100 - crop[2] * 100, "bottom": 100 - crop[3] * 100}
            t = straightened({**values, **sides}, size)
            lying = tuple(matrix(QTransform.fromScale(*size) * t * QTransform.fromScale(1 / size[0], 1 / size[1])).T.flatten())
        if nested:  # draw the sequence first, then use it like any other picture
            fine = min(width / canvas[0] * min(2.0, max(0.25, values["scale"] / 100)), MOST_PIXELS / max(canvas))
            self.ctx.disable(moderngl.BLEND)
            whole = self._take((max(1, round(p.width * fine)), max(1, round(p.height * fine))))
            self.ctx.clear()
            self._compose(p, textures.layers, whole)
            whole.texture.build_mipmaps()
            textures, w = whole, whole.size[0]
        opacity = values["opacity"] / 100

        def ready():
            back()
            self.ctx.blend_func = *BLEND[blend], moderngl.ONE, moderngl.ONE_MINUS_SRC_ALPHA
        if not layer.effects and not layer.masks:
            ready()
            self._source(textures, QTransform.fromScale(*size) * place, (width, height), crop, opacity, lying=lying)
            if nested:
                self._give(textures)
            return

        # Work at the size it will be seen at, up to double, but not finer than the source or the project.
        view = width / canvas[0]
        unit = min(view * min(2.0, max(1.0, values["scale"] / 100)), max(min(view, 1.0), w / size[0]))
        kinds = [(e, E.EFFECTS[e.kind]) for e in layer.effects]
        margin = math.ceil(max((sum(e.values[m] for m in k.margin) * 1.5 for e, k in kinds), default=0))
        full = size[0] + 2 * margin, size[1] + 2 * margin
        unit = min(unit, MOST_PIXELS / max(full))
        pixels = max(2, round(full[0] * unit)), max(2, round(full[1] * unit))
        area = margin / full[0], margin / full[1], size[0] / full[0], size[1] / full[1]
        work = pixels, unit, area, (size[0] - 2 * bleed, size[1] - 2 * bleed), margin + bleed

        self.ctx.disable(moderngl.BLEND)
        now = self._take(pixels)
        self.ctx.clear()
        self._source(textures, QTransform(2, 0, 0, 2, -1, -1), pixels, (0.0, 0.0, 1.0, 1.0), 1.0, area)
        if nested:
            self._give(textures)
        for effect, kind in kinds:
            if not kind.margin:
                now = self._apply(effect, kind, layer, now, work)
        mask = self._mask([m for m in layer.masks if not m.target], work)
        cut = self._take(pixels)
        self._run(self._quad("cut", WHOLE, CUT), {"image": now.texture, "mask": mask.texture}, area=area, crop=crop, lying=lying)
        self._give(now, mask)
        now = cut
        for effect, kind in kinds:
            if kind.margin:
                now = self._apply(effect, kind, layer, now, work)
        now.texture.build_mipmaps()
        ready()
        self._picture([now.texture], QTransform.fromScale(*full) * QTransform.fromTranslate(-margin, -margin) * place,
                      (width, height), opacity=opacity, premultiplied=True)
        self._give(now)

    def _source(self, textures: _Textures, place: QTransform, pixels, crop, opacity, area=(0.0, 0.0, 1.0, 1.0), lying=AS_IT_IS):
        if isinstance(textures, _Target):
            self._picture([textures.texture], place, pixels, crop, opacity, area, premultiplied=True, lying=lying)
            return
        p, more = textures.picture, {}
        if p.matrix:
            m, offset = yuv_to_rgb(p.matrix, p.full_range)
            more = {"to_rgb": tuple(m.T.flatten()), "offset": offset, "gain": p.gain, "paired": len(p.planes) == 2,
                    "hdr": {"pq": 1, "hlg": 2}.get(p.transfer, 0), "knee_curve": hdr.CURVE, "to_709": tuple(hdr.BT2020_TO_709.T.flatten())}
        turn = TURNS[round(p.rotation / 90) * 90 % 360]
        self._picture(textures.textures, place, pixels, crop, opacity, area, turn, yuv=bool(p.matrix), lying=lying, matte=textures.matte, **more)

    def _picture(self, textures: list, place: QTransform, pixels, crop=(0.0, 0.0, 1.0, 1.0), opacity=1.0,
                 area=(0.0, 0.0, 1.0, 1.0), turn=TURNS[0], yuv=False, premultiplied=False, lying=AS_IT_IS, matte=None, **more):
        """Draw a picture. `place` puts its corners (0,0) and (1,1) on the canvas, which has `pixels`.

        Without `pixels` it covers the whole canvas. Otherwise it gets a pixel of room all round for soft edges.
        """
        m = matrix(place)
        pad = (0.0, 0.0) if pixels is None else tuple(
            1.5 / max(1.0, math.hypot(m[0, i] * pixels[0], m[1, i] * pixels[1]) / 2) for i in (0, 1))
        turn = np.array([*turn, (0, 0, 1)], float)
        self._run(self._quad("layer", PLACE, LAYER), {f"plane{i}": textures[min(i, len(textures) - 1)] for i in range(3)} | {"matte": matte or textures[0]},
                  place=tuple(m.T.flatten()), pad=pad, crop=crop, opacity=opacity, area=area, turn=tuple(turn.T.flatten()),
                  yuv=yuv, premultiplied=premultiplied, lying=lying, cut_out=matte is not None, **more)

    # --- effects and masks -------------------------------------------------------------------------------------------

    def _apply(self, effect, kind: E.Kind, layer: Layer, now: _Target, work) -> _Target:
        pixels, unit, area, _, _ = work
        textures, more = {"image": now.texture}, {}
        if kind.curves or kind.file:
            table = self._table(effect, kind)
            if table is None:
                return now
            textures["curves" if kind.curves else "lut"], more = table, {"lut_size": float(table.size[0])}
        if kind.blur:
            threshold = effect.values[kind.threshold] / 100 if kind.threshold else 0.0
            soft = self._blur(now, effect.values[kind.blur] * unit / 2, threshold)
            textures["soft_image"] = soft.texture
        after = self._take(pixels)
        self._run(self._custom("effect " + effect.kind, EFFECT, kind), textures, size=pixels, unit=unit, area=area,
                  time=float(layer.time), **more, **effect.values)
        if kind.blur:
            self._give(soft)
        masks = [m for m in layer.masks if m.target == effect.id]
        if masks:
            mask = self._mask(masks, work)
            mixed = self._take(pixels)
            self._run(self._quad("mix", WHOLE, MIX), {"image": now.texture, "other": after.texture, "mask": mask.texture},
                      factor=1.0)
            self._give(mask, after)
            after = mixed
        self._give(now)
        return after

    def _table(self, effect, kind: E.Kind):
        """The texture with an effect's curves or LUT. None if its file cannot be used."""
        key = effect.file if kind.file else tuple(effect.values[n] for n in kind.curves)
        if key not in self._tables:
            while len(self._tables) > 24:
                if old := self._tables.pop(next(iter(self._tables))):
                    old.release()
            texture = None
            if kind.curves:
                table = curve_table(key).astype("f4")
                texture = self.ctx.texture((len(table), 1), 3, table.tobytes(), dtype="f4")
                texture.repeat_x = texture.repeat_y = False
            elif key:
                try:
                    cube = read_cube(key)
                    texture = self.ctx.texture3d(cube.shape[:3], 3, cube.tobytes(), dtype="f4")
                    texture.repeat_x = texture.repeat_y = texture.repeat_z = False
                except (OSError, ValueError) as e:
                    self.problem = f"The LUT {os.path.basename(key)} cannot be used: {getattr(e, 'strerror', None) or e}"
            self._tables[key] = texture
        return self._tables[key]

    def _blur(self, source: _Target, sigma: float, threshold=0.0) -> _Target:
        """Gaussian blur. Wide ones are done on a reduced copy, which looks the same and costs far less."""
        size, components, dtype = source.kind
        now, blur = source, self._quad("blur", WHOLE, BLUR)
        if threshold:  # pick out the bright parts before they are averaged with their surroundings
            now = self._take(size, components, dtype)
            self._run(blur, {"image": source.texture}, along=(0.0, 0.0), sigma=0.0, threshold=threshold)
        while sigma > 5 and min(size) > 8:
            size, sigma = (max(1, size[0] // 2), max(1, size[1] // 2)), sigma / 2
            smaller = self._take(size, components, dtype)
            self._run(self._quad("copy", WHOLE, COPY), {"image": now.texture})
            if now is not source:
                self._give(now)
            now = smaller
        for along in ((1 / size[0], 0.0), (0.0, 1 / size[1])):
            after = self._take(size, components, dtype)
            self._run(blur, {"image": now.texture}, along=along, sigma=sigma, threshold=0.0)
            if now is not source:
                self._give(now)
            now = after
        return now

    def _mask(self, masks: list, work) -> _Target:
        """Combine masks, in order, into one that is 1 where the picture stays."""
        pixels, unit, area, size, margin = work
        result = self._take(pixels, 1)
        self.ctx.clear(*[0.0 if masks and masks[0].mode == "add" else 1.0] * 4)
        for mask in masks:
            if mask.values["opacity"] <= 0 and mask.mode != "intersect" and not mask.invert:
                continue  # such as a face that is not in the picture now
            shape, soft = self._mask_texture(mask.values, pixels, unit, size, margin), None
            if mask.values["feather"] > 0:
                drawn = self._take(pixels, 1)
                self._run(self._quad("copy", WHOLE, COPY), {"image": shape})
                soft = self._blur(drawn, mask.values["feather"] * unit / 2)
                self._give(drawn)
                shape = soft.texture
            self._onto(result)
            self.ctx.enable(moderngl.BLEND)
            # With m the mask and r the result so far: add r+m-rm, subtract r(1-m), intersect rm.
            self.ctx.blend_func = {"add": (moderngl.ONE, moderngl.ONE_MINUS_SRC_COLOR),
                                   "subtract": (moderngl.ZERO, moderngl.ONE_MINUS_SRC_COLOR),
                                   "intersect": (moderngl.ZERO, moderngl.SRC_COLOR)}[mask.mode]
            self._run(self._quad("strength", WHOLE, STRENGTH), {"image": shape}, factor=mask.values["opacity"] / 100,
                      invert=float(mask.invert))
            self.ctx.disable(moderngl.BLEND)
            if soft:
                self._give(soft)
        return result

    def _mask_texture(self, values: dict, pixels, unit: float, size, margin: int):
        """The sharp shape, drawn with antialiasing by Qt and kept until it changes."""
        key = (pixels, size, margin, values.get("follow"), *(values[n] for n in ("path", "x", "y", "scale", "rotation", "expansion")))
        if key in self._masks:
            self._masks[key] = self._masks.pop(key)  # most recent last
            return self._masks[key]
        image = QImage(*pixels, QImage.Format.Format_Grayscale8)
        image.fill(0)
        outline = mask_outline(values, size)
        p = QPainter(image)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.scale(unit, unit)
        p.translate(margin, margin)
        p.fillPath(outline, QColor("white"))
        if values["expansion"]:
            stroker = QPainterPathStroker()
            stroker.setWidth(abs(values["expansion"]) * 2)
            stroker.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            edge = stroker.createStroke(outline)
            edge.setFillRule(Qt.FillRule.WindingFill)
            p.fillPath(edge, QColor("white" if values["expansion"] > 0 else "black"))
        p.end()
        rows = np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), image.bytesPerLine())[:, :image.width()]
        texture = self.ctx.texture(pixels, 1, rows.tobytes(), alignment=1)
        texture.repeat_x = texture.repeat_y = False
        self._masks[key] = texture
        return texture

    # --- export ------------------------------------------------------------------------------------------------------

    def planes(self, frame: Frame, width: int, height: int) -> list[bytes]:
        """Render off screen and return Y, Cb and Cr planes (4:2:0, BT.709, limited range), top row first."""
        self.upload(frame)
        canvas = self._take((width, height), 4, "f1")
        self.draw(canvas.buffer, width, height, flip=False)
        self.ctx.disable(moderngl.BLEND)
        m, offsets = yuv_to_rgb("bt709", False)
        half, result = (width // 2, height // 2), []
        for size, weights, offset in zip(((width, height), half, half), np.linalg.inv(m), offsets):
            plane = self._take(size, 1, "f1")
            self._run(self._quad("plane", WHOLE, TO_PLANE), {"image": canvas.texture}, weights=tuple(weights), offset=offset)
            result.append(plane.buffer.read(components=1, alignment=1))
            self._give(plane)
        self._give(canvas)
        return result
