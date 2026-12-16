"""Gives a project another shape, such as vertical from landscape, and keeps every clip where it belongs.

Clips that fill the frame fill the new one, showing the part of the picture that matters most. Everything else keeps its size and its
place in the frame.
"""
from collections.abc import Callable
from dataclasses import dataclass, replace

from ..core import animation as A
from ..core.animation import Key, Value
from ..core.project import Clip, MediaItem, Project
from . import layout as L
from .scene import Scene
from .text import text_size

SHAPES = {"9:16": "Vertical, 9:16", "4:5": "Portrait, 4:5", "1:1": "Square, 1:1", "4:3": "Classic, 4:3", "16:9": "Landscape, 16:9", "21:9": "Cinema, 21:9"}
MODES = {"follow": "Follow faces and movement", "middle": "Keep the middle", "blur": "Show everything, on a blurred background", "all": "Show everything, with bars"}
AHEAD = 0.5  # percent of the frame that may be missing for a clip to count as filling it


def frame_size(shape: str, width: int, height: int) -> tuple[int, int]:
    """The shorter side stays as it is. Video encoders need even sizes."""
    a, b = map(int, shape.split(":"))
    short = min(width, height)
    size = (short * a / b, short) if a > b else (short, short * b / a)
    return tuple(min(8192, round(n / 2) * 2) for n in size)


@dataclass(frozen=True)
class Window:
    """The part of a clip's picture that fits in the new frame."""
    clip: Clip
    item: MediaItem
    across: bool  # it can move sideways, otherwise up and down
    share: float  # of the picture, inside its crop
    crop: tuple[float, float, float, float]  # left, top, right and bottom, as fractions of the picture


def _times(value: Value, factor: float) -> Value:
    return tuple(replace(k, value=k.value * factor) for k in value) if A.is_animated(value) else value * factor


class _Fit:
    """How one clip that fills the frame goes into another."""

    def __init__(self, clip: Clip, item: MediaItem | None, old: tuple[int, int], new: tuple[int, int], mode: str):
        self.clip, self.item, self.mode, self.new = clip, item, mode, new
        v = self.v = A.evaluate(clip.values, A.CLIP, clip.length // 2)
        media = item is not None and item.kind != "sequence"
        self.w, self.h = L.fitted(item.width or 16, item.height or 9, *old) if media else old
        self.w2, self.h2 = L.fitted(item.width or 16, item.height or 9, *new) if media else new
        self.crop = v["left"] / 100, v["top"] / 100, 1 - v["right"] / 100, 1 - v["bottom"] / 100
        across, down = (self.crop[2] - self.crop[0]) * abs(v["width"]) / 100, (self.crop[3] - self.crop[1]) * abs(v["height"]) / 100
        self.part = across * self.w2, down * self.h2
        shown = L.placement({**v, "tilt": 0.0}, (self.w, self.h), *old).mapRect(L.crop_box(v, (self.w, self.h)))
        loose = [old[0] * AHEAD / 100, old[1] * AHEAD / 100]
        wide = shown.left() <= loose[0] and shown.right() >= old[0] - loose[0]
        high = shown.top() <= loose[1] and shown.bottom() >= old[1] - loose[1]
        self.main = min(self.part) > 0 and v["scale"] > 0 and v["rotation"] % 360 == 0 and (wide or high)
        if not self.main:
            return
        before = max(old[0] / (across * self.w), old[1] / (down * self.h)) if wide and high else v["scale"] / 100
        after = (min if mode == "all" else max)(new[0] / self.part[0], new[1] / self.part[1])
        self.factor = after / (v["scale"] / 100 if mode == "all" else before)  # for the scale
        self.still = not clip.follow and not any(A.is_animated(clip.values.get(n, 0.0)) for n in (
            "x", "y", "scale", "rotation", "width", "height", "anchor_x", "anchor_y", "left", "right", "top", "bottom"))

    def window(self) -> Window | None:
        """What has to be looked for, if there is a choice."""
        if not (self.main and self.still and self.mode == "follow" and self.item and self.item.kind != "sequence"):
            return None
        scale = self.v["scale"] / 100 * self.factor
        shares = [self.new[i] / (self.part[i] * scale) for i in (0, 1)]
        across = shares[0] < shares[1]
        return Window(self.clip, self.item, across, min(shares), self.crop) if min(shares) < 0.99 else None

    def values(self, centres: dict[int, float] | None, across: bool) -> dict:
        """The new settings. `centres` is where the middle of the frame goes, from 0 to 1 across the crop, at some frames of the clip."""
        v, factor, result = self.v, self.factor, dict(self.clip.values)
        moves = self.w2 * factor / self.w, self.h2 * factor / self.h
        result["scale"] = _times(result.get("scale", 100.0), factor)
        for name, change in (("anchor_x", self.w2 / self.w), ("anchor_y", self.h2 / self.h), ("x", moves[0]), ("y", moves[1])):
            if name in result:
                result[name] = _times(result[name], change)
        if not self.still:
            return result
        scale = v["scale"] / 100 * factor
        for i, (name, side, stretch) in enumerate((("x", self.w2, "width"), ("y", self.h2, "height"))):
            size, anchor = scale * v[stretch] / 100, A.value_at(result.get("anchor_" + name, 0.0), 0)
            low, high, share = self.crop[i], self.crop[i + 2], self.new[i] / (self.part[i] * scale)

            def position(centre, size=size, anchor=anchor, side=side, low=low, high=high):
                """Puts a point of the crop in the middle of the frame."""
                return -(anchor + ((low + centre * (high - low) - 0.5) * side - anchor) * size)

            def inside(centre, share=share):  # without an empty edge
                return 0.5 if share >= 1 else min(max(centre, share / 2), 1 - share / 2)
            if centres and across == (i == 0):
                keys = tuple(Key(n, round(position(inside(c)), 2)) for n, c in sorted(centres.items()))
                result[name] = keys if len(keys) > 1 else keys[0].value
            else:  # keep what was in the middle
                zero, one = position(0.0), position(1.0)
                centre = (result.get(name, 0.0) - zero) / (one - zero) if self.mode != "all" else 0.5
                result[name] = round(position(inside(centre)), 2)
        return result


def windows(project: Project, size: tuple[int, int], mode: str) -> list[Window]:
    """Clips for which the best part has to be found first."""
    scene, old = Scene.of_project(project), (project.width, project.height)
    return [w for s in project.all_sequences() for t in s.tracks if t.kind == "video" for c in t.clips if c.role == ""
            if (w := _Fit(c, scene.item(c), old, size, mode).window())]


def reframed(project: Project, size: tuple[int, int], mode: str, centres: dict[str, dict[int, float]]) -> dict:
    """The fields of the project to change. `centres` is clip id -> what `watch.subject` found."""
    scene, old = Scene.of_project(project), (project.width, project.height)
    grow = min(size) / min(old)
    blurred, mode = mode == "blur", "all" if mode == "blur" else mode
    across, down = size[0] / old[0], size[1] / old[1]

    def clip(c: Clip) -> Clip:
        if c.role == "adjust":
            return c
        size_before = scene.size(c, 0) if c.role != "sequence" else old
        if c.role in ("text", "sticker"):
            c, factor = replace(c, values=_moved(c)), 1.0
            if c.role == "text":
                text = {n: _times(c.text.values.get(n, p.default), grow) for n, p in A.TEXT.items() if p.unit == " px"} if grow != 1 else {}
                c = replace(c, text=replace(c.text, values={**c.text.values, **text}))
                wide = text_size(c, 0, size[0])[0] * A.value_at(c.values.get("scale", 100.0), 0) / 100
                factor = min(1.0, 0.95 * size[0] / max(wide, 1))
            return replace(c, values={**c.values, "scale": _times(c.values.get("scale", 100.0), factor)}) if factor < 1 else c
        fit = _Fit(c, scene.item(c) if c.role != "sequence" else None, old, size, mode)
        inner = fit.w2 / fit.w
        if fit.main:
            window = fit.window()
            values = fit.values(centres.get(c.id), window is not None and window.across)
        else:
            factor = grow / inner
            shown = size_before[0] * inner * fit.v["scale"] / 100 * abs(fit.v["width"]) / 100 * factor
            factor *= min(1.0, 0.95 * size[0] / shown) if shown else 1.0
            values = {**_moved(c), "scale": _times(c.values.get("scale", 100.0), factor)}
            for name in ("anchor_x", "anchor_y"):
                if name in values:
                    values[name] = _times(values[name], inner)
        masks = tuple(replace(m, values={**m.values, **{n: _times(m.values[n], inner) for n in ("x", "y", "feather", "expansion") if n in m.values}})
                      for m in c.masks)
        backdrop = c.backdrop
        if fit.main and mode == "all" and c.role in ("", "sequence"):
            backdrop = (c.backdrop or "blur") if blurred else ""
        return replace(c, values={n: v for n, v in values.items() if v != A.CLIP[n].default}, masks=masks, backdrop=backdrop)

    def _moved(c: Clip) -> dict:
        return {**c.values, **{n: _times(c.values[n], f) for n, f in (("x", across), ("y", down)) if n in c.values}}

    def every(change: Callable[[Clip], Clip], sequences):
        return tuple(replace(s, tracks=tuple(replace(t, clips=tuple(change(c) for c in t.clips)) if t.kind == "video" else t for t in s.tracks))
                     for s in sequences)
    opened, *others = every(clip, project.all_sequences())
    after = replace(project, width=size[0], height=size[1], tracks=opened.tracks, sequences=tuple(others))

    # What moves along with a tracker goes by where that was at the start, which has another place now.
    result = []
    for s in after.all_sequences():
        was = replace(scene, tracks=next(o.tracks for o in project.all_sequences() if o.id == s.id))
        now = replace(Scene.of_project(after), tracks=s.tracks)

        def attach(c: Clip, was=was, now=now) -> Clip:
            if not c.follow:
                return c
            spots = {n: p for n in range(c.start, c.end) if (p := was.tracked(c.follow.tracker, n))}
            if not spots:
                return c
            start = min(spots, key=lambda n: sum((a - b) ** 2 for a, b in zip(spots[n], c.follow.origin)))
            return replace(c, follow=replace(c.follow, origin=now.tracked(c.follow.tracker, start)))
        result += every(attach, [s])
    return {"width": size[0], "height": size[1], "tracks": result[0].tracks, "sequences": tuple(result[1:])}
