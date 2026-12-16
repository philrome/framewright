"""The little pictures on the effect and transition tiles. Both scenes are drawn here, so no artwork is shipped."""
from functools import cache

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter, QPolygonF

from ..core.project import Clip, Effect, Mask
from ..media.decode import Picture
from ..render.effects import EFFECTS, TRANSITIONS
from ..render.more_effects import MORE
from ..render.motions import MOVES
from ..render.scene import Frame, Layer, Passage
from ..render.stickers import MOVING, SHARE, draw_sticker, sticker_clip
from ..render.text import draw_text, preset_clip

WIDTH, HEIGHT = 248, 140
GREEN = "#22b14c"
# Stronger than the defaults where those would not show at this size, or do nothing until changed.
STRONG = {"color": {"contrast": 30.0, "saturation": 60.0, "warmth": 40.0}, "gaussian_blur": {"radius": 6.0},
          "directional_blur": {"length_": 30.0}, "sharpen": {"amount": 300.0}, "pixelate": {"block": 9.0},
          "wave": {"height": 5.0, "length_": 70.0}, "split": {"distance_": 5.0}, "shadow": {"distance_": 8.0, "radius": 5.0},
          "grade": {"exposure": 0.3, "temperature": 45.0, "shadows": 50.0, "vibrance": 70.0},
          "wheels": {"lift": (-0.6, -0.7), "gain": (0.6, 0.25)}, "curves": {"main": (0.0, 0.0, 0.3, 0.12, 0.7, 0.88, 1.0, 1.0)},
          "smooth_skin": {"only": 0.0, "amount": 100.0}, "threshold": {"level": 62.0}, "border": {"width": 5.0, "corner": 16.0}, "color_pop": {"keep": (0.25, 0.49, 0.33)},
          "chroma": {"screen": QColor(GREEN).getRgbF()[:3]}}

# How far along a moving sticker is shown while it stands still. The others are shown at 0.3, or at their end if they have one.
POSES = {"m_count": 0.1, "m_loading": 0.6, "m_subscribe": 0.2, "m_check": 1.0}

# How far along each transition is shown, where the middle says little.
MOMENTS = {"tv": 0.2, "flash": 0.3, "pop": 0.15, "bounce": 0.22, "shake": 0.42, "heart": 0.35, "whip": 0.5, "page": 0.55}


@cache
def picture(name: str) -> Picture:
    image = QImage(WIDTH, HEIGHT, QImage.Format.Format_RGBA8888)
    p = QPainter(image)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)

    def hill(color, *points):
        p.setBrush(QColor(color))
        p.drawPolygon(QPolygonF([QPointF(0, HEIGHT), *(QPointF(x, y) for x, y in points), QPointF(WIDTH, HEIGHT)]))
    if name == "screen":  # a figure before a green screen
        image.fill(QColor(GREEN))
        p.setBrush(QColor("#d8573c"))
        p.drawRoundedRect(QRectF(84, 82, 80, 80), 24, 24)
        p.setBrush(QColor("#f0c9a4"))
        p.drawEllipse(QPointF(124, 56), 24, 28)
    else:
        sky = QLinearGradient(0, 0, 0, HEIGHT)
        day = name == "day"
        sky.setColorAt(0, QColor("#4d8fd0" if day else "#1d2250"))
        sky.setColorAt(1, QColor("#f7dcae" if day else "#a04a78"))
        p.fillRect(image.rect(), sky)
        p.setBrush(QColor("#fff3c4"))
        p.drawEllipse(QPointF(178 if day else 60, 42), 16, 16)
        hill("#5d7f9c" if day else "#4b3a72", (0, 92), (60, 50), (110, 94), (166, 62), (248, 104))
        hill("#3f7d53" if day else "#2a2350", (0, 116), (80, 98), (160, 118), (248, 96))
    p.end()
    return Picture([(WIDTH, HEIGHT, 4, image.constBits().tobytes())], WIDTH, HEIGHT)


def frame(use: str, kind: str, seconds: float | None = None) -> Frame:
    """The picture for a tile. `seconds` is for a sticker that is moving."""
    if use == "sticker":
        clip = sticker_clip(kind, 0, 90)
        layer = Layer.of_clip(clip, 0)
        layer.values["scale"] = 88 / SHARE / 100 * 100
        if seconds is None and kind in MOVING:
            _, _, length, again, _ = MOVING[kind]
            seconds = length * POSES.get(kind, 0.3 if again else 1.0)
        (_, layer.picture), layer.size, layer.bleed = draw_sticker(clip, layer.values, seconds or 0.0, WIDTH, HEIGHT, 3)
        return Frame(WIDTH, HEIGHT, [layer])
    if use != "text":
        return Frame(WIDTH, HEIGHT, layers(use, kind))
    width, height = 1920, 1080
    clip = preset_clip(kind, 0, 90, width, height)
    (_, text), size, bleed = draw_text(clip, 50, width, 30, 0.4)
    layer = Layer.of_clip(Clip("", 0, 90, values={"scale": min(260.0, 90 * width / size[0])}), 50)  # large enough to read here
    layer.picture, layer.size, layer.bleed = text, size, bleed
    return Frame(width, height, [layer])


def layers(use: str, kind: str) -> list[Layer]:
    def layer(name, effects=(), **values):
        result = Layer.of_clip(Clip("", 0, 100, values=values, effects=effects), 20)
        result.picture = picture(name)
        return result
    if use == "motion":
        where, kind, values = MOVES[kind]
        if where != "effect":
            side = layer("day")
            side.passage = Passage(kind, 0.6 if where == "intro" else 0.4, 9, {**{n: p.default for n, p in TRANSITIONS[kind].params.items()}, **values})
            side.coming = where == "intro"
            return [side]
    if use == "transition":
        passage = Passage(kind, MOMENTS.get(kind, 0.45), 9, {n: p.default for n, p in TRANSITIONS[kind].params.items()})
        pair = [layer("day"), layer("night")]
        for side, coming in zip(pair, (False, True)):
            side.passage, side.coming = passage, coming
        return pair
    if use == "layer":
        if kind == "adjust":  # it changes the right half
            half = Mask({"path": (0.5, 0, 0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 1, 1, 0, 0, 0, 0, 0.5, 1, 0, 0, 0, 0)})
            over = Layer.of_clip(Clip("", 0, 100, masks=(half,), effects=(Effect("wheels", {"gain": (-0.6, -0.5)}),
                                                                         Effect("grade", {"contrast": 40.0}))), 20)
            over.adjust = True
            return [layer("day"), over]
        plain = layer("day")
        plain.picture = Picture([(1, 1, 4, bytes((41, 82, 140, 255)))], WIDTH, HEIGHT)
        return [plain]
    values = {n: p.default * 0.3 for n, p in EFFECTS[kind].params.items() if p.unit == " px"} if kind in MORE else {}
    effect = (Effect(kind, {**values, **STRONG.get(kind, {})}),)
    if kind == "chroma":
        return [layer("night"), layer("screen", effect)]
    if kind in ("shadow", "glow"):  # these reach outside the picture
        return [layer("night"), layer("day", effect, scale=65.0)]
    return [layer("day", effect)]
