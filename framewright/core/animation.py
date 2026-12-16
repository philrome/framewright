"""Values that can change over time, and the settings every clip has.

A value is a number, a tuple of numbers (a colour or a mask shape), or a tuple of Keys. Key positions count frames
from the start of the clip they belong to, and may lie outside it after trimming.
"""
from bisect import bisect_right
from dataclasses import dataclass, replace
from functools import lru_cache
from math import floor

LINEAR = (0.0, 0.0, 1.0, 1.0)
CURVES = {"Linear": LINEAR, "Ease in": (0.42, 0.0, 1.0, 1.0), "Ease out": (0.0, 0.0, 0.58, 1.0),
          "Ease in and out": (0.42, 0.0, 0.58, 1.0), "Hold": ()}


@dataclass(frozen=True)
class Key:
    frame: int
    value: float | tuple[float, ...]
    curve: tuple[float, ...] = LINEAR  # cubic Bezier (x1, y1, x2, y2) to the next key; empty holds until it


Value = float | tuple[float, ...] | tuple[Key, ...]


@dataclass(frozen=True)
class Param:
    label: str
    default: float | tuple[float, ...]
    low: float = 0.0
    high: float = 100.0
    unit: str = ""
    step: float = 1.0
    kind: str = ""  # "", "color", "switch", "shape", "wheel" (a direction from the middle) or "curve"


CLIP = {
    "x": Param("Position X", 0.0, -20000, 20000, " px"), "y": Param("Position Y", 0.0, -20000, 20000, " px"),
    "scale": Param("Scale", 100.0, 0, 5000, " %"),
    "width": Param("Stretch width", 100.0, -1000, 1000, " %"), "height": Param("Stretch height", 100.0, -1000, 1000, " %"),
    "rotation": Param("Rotation", 0.0, -36000, 36000, "°"),
    "anchor_x": Param("Anchor X", 0.0, -20000, 20000, " px"), "anchor_y": Param("Anchor Y", 0.0, -20000, 20000, " px"),
    "opacity": Param("Opacity", 100.0, 0, 100, " %"),
    "left": Param("Crop left", 0.0, 0, 100, " %"), "right": Param("Crop right", 0.0, 0, 100, " %"),
    "top": Param("Crop top", 0.0, 0, 100, " %"), "bottom": Param("Crop bottom", 0.0, 0, 100, " %"),
    "tilt": Param("Straighten", 0.0, -45, 45, "°", 0.5),  # turns the picture inside its crop
    "speed": Param("Speed", 100.0, -1000, 1000, " %", 5),
    "gain": Param("Volume", 0.0, -60, 12, " dB", 0.5),
    "pitch": Param("Pitch", 0.0, -24, 24, " semitones", 1),
    "keep_pitch": Param("Keep pitch when speed changes", 0.0, 0, 1, kind="switch"),
    "color": Param("Colour", (0.16, 0.32, 0.55), 0, 1, kind="color"),  # of a solid
}
WHITE, BLACK = (1.0, 1.0, 1.0), (0.0, 0.0, 0.0)
TEXT = {
    "size": Param("Size", 90.0, 4, 2000, " px"), "color": Param("Colour", WHITE, 0, 1, kind="color"),
    "spacing": Param("Letter spacing", 0.0, -100, 500, " px"), "line": Param("Line spacing", 100.0, 40, 400, " %"),
    "wrap": Param("Wrap at", 85.0, 5, 400, " % of frame"),
    "gradient": Param("Gradient", 0.0, 0, 1, kind="switch"), "color2": Param("Second colour", (1.0, 0.6, 0.1), 0, 1, kind="color"),
    "gradient_angle": Param("Gradient angle", 90.0, -360, 360, "°"),
    "stroke": Param("Outline width", 0.0, 0, 200, " px"), "stroke_color": Param("Outline colour", BLACK, 0, 1, kind="color"),
    "shadow": Param("Shadow strength", 0.0, 0, 100, " %"), "shadow_color": Param("Shadow colour", BLACK, 0, 1, kind="color"),
    "shadow_distance": Param("Shadow distance", 6.0, 0, 300, " px"), "shadow_angle": Param("Shadow angle", 45.0, -360, 360, "°"),
    "shadow_blur": Param("Shadow softness", 8.0, 0, 200, " px"),
    "box": Param("Background strength", 0.0, 0, 100, " %"), "box_color": Param("Background colour", BLACK, 0, 1, kind="color"),
    "box_margin": Param("Background margin", 24.0, 0, 400, " px"), "box_radius": Param("Background corners", 12.0, 0, 400, " px"),
    "arrive_time": Param("Arrives in", 0.6, 0.05, 20, " s", 0.1), "leave_time": Param("Leaves in", 0.6, 0.05, 20, " s", 0.1),
    "word_color": Param("Spoken word colour", (1.0, 0.85, 0.1), 0, 1, kind="color"),
}
MASK = {
    "path": Param("Shape", (), kind="shape"),
    "x": Param("Move X", 0.0, -20000, 20000, " px"), "y": Param("Move Y", 0.0, -20000, 20000, " px"),
    "scale": Param("Scale", 100.0, 0, 5000, " %"), "rotation": Param("Rotation", 0.0, -36000, 36000, "°"),
    "feather": Param("Feather", 0.0, 0, 1000, " px"), "expansion": Param("Expansion", 0.0, -1000, 1000, " px"),
    "opacity": Param("Opacity", 100.0, 0, 100, " %"),
}


def is_animated(value: Value) -> bool:
    return isinstance(value, tuple) and bool(value) and isinstance(value[0], Key)


@lru_cache(4096)
def _ease(curve: tuple, x: float) -> float:
    """How far the value has gone when the time between two keys is `x` of the way through."""
    if not curve:
        return 0.0
    if curve == LINEAR:
        return x
    x1, y1, x2, y2 = curve
    low, high = 0.0, 1.0
    for _ in range(30):  # x(t) never goes backwards, so halving always finds it
        t = (low + high) / 2
        if 3 * (1 - t) ** 2 * t * x1 + 3 * (1 - t) * t * t * x2 + t ** 3 < x:
            low = t
        else:
            high = t
    return 3 * (1 - t) ** 2 * t * y1 + 3 * (1 - t) * t * t * y2 + t ** 3


def value_at(value: Value, frame: float):
    if not is_animated(value):
        return value
    i = bisect_right(value, frame, key=lambda k: k.frame) - 1
    if i < 0:
        return value[0].value
    a = value[i]
    if i == len(value) - 1 or frame == a.frame:
        return a.value
    b = value[i + 1]
    f = _ease(a.curve, (frame - a.frame) / (b.frame - a.frame))
    if isinstance(a.value, tuple):
        if len(a.value) != len(b.value):  # shapes with different points cannot blend
            return a.value
        return tuple(p + (q - p) * f for p, q in zip(a.value, b.value))
    return a.value + (b.value - a.value) * f


def evaluate(values: dict[str, Value], params: dict[str, Param], frame: float) -> dict:
    """Every setting as it is at one moment."""
    return {name: value_at(values.get(name, p.default), frame) for name, p in params.items()}


def key_at(value: Value, frame: int) -> Key | None:
    return next((k for k in value if k.frame == frame), None) if is_animated(value) else None


def put(value: Value, frame: int, new) -> Value:
    """Change a value at one moment: the key there, a new key if it is animated, or else the constant."""
    if not is_animated(value):
        return new
    old = key_at(value, frame)
    before = [k for k in value if k.frame < frame]
    curve = old.curve if old else before[-1].curve if before else LINEAR
    return tuple(sorted([*(k for k in value if k is not old), Key(frame, new, curve)], key=lambda k: k.frame))


def toggle_key(value: Value, frame: int) -> Value:
    """Add a key holding the present value, or remove the one there. Removing the last leaves a constant."""
    if not is_animated(value):
        return (Key(frame, value),)
    old = key_at(value, frame)
    if old is None:
        return put(value, frame, value_at(value, frame))
    return tuple(k for k in value if k is not old) or old.value


def shift(value: Value, frames: int) -> Value:
    return tuple(replace(k, frame=k.frame + frames) for k in value) if frames and is_animated(value) else value


def stretch(value: Value, factor) -> Value:
    if factor == 1 or not is_animated(value):
        return value
    kept = {round(k.frame * factor): k for k in value}
    return tuple(replace(k, frame=f) for f, k in kept.items())


# --- speed -----------------------------------------------------------------------------------------------------------

BLOCK = 1024
# Speed along a clip: (how far into it, percent). The clip's length is chosen so that the same footage is used.
SPEED_CURVES = {
    "montage": ("Montage", ((0, 100), (0.18, 500), (0.36, 50), (0.55, 400), (0.73, 50), (1, 150))),
    "hero": ("Hero", ((0, 100), (0.28, 500), (0.4, 50), (0.62, 50), (0.74, 500), (1, 100))),
    "bullet": ("Bullet", ((0, 500), (0.34, 500), (0.44, 35), (0.62, 35), (0.72, 500), (1, 500))),
    "jump": ("Jump", ((0, 100), (0.4, 100), (0.5, 800), (0.6, 100), (1, 100))),
    "flash_in": ("Flash in", ((0, 700), (0.3, 500), (0.5, 80), (1, 100))),
    "flash_out": ("Flash out", ((0, 100), (0.5, 80), (0.7, 500), (1, 700))),
}


def speed_keys(points, length: int) -> tuple[Key, ...]:
    return tuple(Key(round(at * length), float(percent), CURVES["Ease in and out"]) for at, percent in points)


@lru_cache(512)
def _travel(speed: tuple[Key, ...], block: int) -> tuple[float, ...]:
    """Source frames passed since the clip began, at each frame of a block (and the first of the next)."""
    if block < 0:
        total = _travel(speed, block + 1)[0] if block < -1 else 0.0
        result = [total]
        for n in range((block + 1) * BLOCK - 1, block * BLOCK - 1, -1):
            result.append(result[-1] - value_at(speed, n) / 100)
        return tuple(reversed(result))
    result = [_travel(speed, block - 1)[-1] if block else 0.0]
    for n in range(block * BLOCK, (block + 1) * BLOCK):
        result.append(result[-1] + value_at(speed, n) / 100)
    return tuple(result)


def source_at(offset: float, speed: Value, frame: float) -> float:
    """Position in the media, in timeline frames, `frame` frames after the clip began."""
    if not is_animated(speed):
        return offset + frame if speed == 100 else offset + frame * speed / 100
    whole = floor(frame)
    table = _travel(speed, whole // BLOCK)
    a, b = table[whole % BLOCK], table[whole % BLOCK + 1]
    return offset + a + (b - a) * (frame - whole)
