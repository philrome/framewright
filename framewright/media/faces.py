"""Hides the faces in a clip: a blur or mosaic, and a mask for each face that moves along with it."""
from dataclasses import replace
from fractions import Fraction

import numpy as np

from ..core.animation import CURVES, Key
from ..core.project import Clip, Effect, Mask, MediaItem
from ..core.timeline import media_length, source_frame
from .decode import VideoReader
from .watch import SMALL, _corners, _Faces, _upright, cuts, photo

STYLES = {"gaussian_blur": ("radius", 0.35), "pixelate": ("block", 0.15)}  # the setting, and how large it is for a face of height 1
CLEAR = 0.7  # how sure the finder has to be once for each face. After that it follows the face when it is less sure
UNSURE = 0.4
LOOKS = 15  # times a second
WIDTH = 1280  # of the picture that is searched. Smaller misses people further away
GAP, AROUND = 1.0, 0.3  # seconds a face may be lost, and that it stays hidden before and after it is seen
ROOM = 1.5, 1.45  # the mask against what the finder calls a face, which leaves out the hair and ears
NAME = "Face "

Box = tuple[float, float, float, float, float]  # middle, width and height as fractions of the picture, and how sure it is


def _link(seen: dict[int, list[Box]], gap: int, aspect: float) -> list[list[tuple[int, Box]]]:
    """Which boxes at different frames of a shot are the same face: the nearest of about the same size."""
    tracks = []
    for n, boxes in sorted(seen.items()):
        pairs = []
        for t in tracks:
            then, a = t[-1]
            if n - then > gap:
                continue
            for b in boxes:
                size = (a[3] + b[3]) / 2
                far = np.hypot((a[0] - b[0]) * aspect, a[1] - b[1]) / size
                if far < 0.7 * (1 + (n - then) / gap) and 0.5 < a[3] / b[3] < 2:
                    pairs.append((far, id(t), id(b), t, b))
        used = set()
        for _, i, j, t, b in sorted(pairs, key=lambda p: p[0]):
            if not {i, j} & used:
                used |= {i, j}
                t.append((n, b))
        tracks += [[(n, b)] for b in boxes if id(b) not in used]
    least = min(3, len(seen))  # or it is something that looked like a face for a moment
    return [t for t in tracks if len(t) >= least and max(b[4] for _, b in t) >= CLEAR]


def find_faces(item: MediaItem, rate: Fraction, clip: Clip, cancel, progress=lambda done: None) -> list[tuple[int, int, dict[int, tuple]]]:
    """(first frame, end, {frame of the clip: (middle x, middle y, width, height)}) for each face, the largest first. Straight lines go between.

    shortcut: someone who turns round and comes back later counts as another face. Recognising them needs a second model.
    """
    finder, fit = _Faces(UNSURE), WIDTH / max(item.width, item.height, 1)
    size = max(16, round(item.width * fit)), max(16, round(item.height * fit))
    aspect = item.width / max(item.height, 1)

    def look(picture) -> list[Box]:
        return [((x + w / 2) / size[0], (y + h / 2) / size[1], w / size[0], h / size[1], sure) for x, y, w, h, sure in finder.scored(picture)]
    if item.kind == "image":
        return [(0, clip.length, {0: b[:4]}) for b in sorted(look(photo(item, size)), key=lambda b: -b[3]) if b[4] >= CLEAR]
    length, every, seen, small = media_length(item, rate), max(1, round(float(rate) / LOOKS)), {}, []
    reader = VideoReader(item.path, rate)
    try:
        for n in range(clip.length):
            if cancel.is_set():
                return []
            frame = reader.frame(source_frame(clip, n, length))
            small.append(frame.reformat(*SMALL, "rgb24").to_ndarray())
            if n % every == 0 or n == clip.length - 1:
                seen[n] = look(np.ascontiguousarray(_upright(frame, size)))
            progress((n + 1) / clip.length)
    finally:
        reader.close()
    begins, gap, around, found = [0, *cuts(small), clip.length], max(every, round(GAP * rate)), round(AROUND * rate), []
    for a, b in zip(begins, begins[1:]):
        for track in _link({n: boxes for n, boxes in seen.items() if a <= n < b}, gap, aspect):
            at, boxes = np.array([n for n, _ in track]), np.array([box[:4] for _, box in track])
            if len(at) > 2:  # takes the trembling away
                boxes[1:-1] = (boxes[:-2] + 2 * boxes[1:-1] + boxes[2:]) / 4
            typical = np.median(boxes[:, 2:], axis=0)
            keep = _corners(at, boxes / np.tile(typical, 2), 0.06)
            found.append((max(a, int(at[0]) - around), min(b, int(at[-1]) + around + 1), {int(at[i]): tuple(map(float, boxes[i])) for i in keep}))
    return sorted(found, key=lambda f: -max(box[3] for box in f[2].values()))


def _oval(x: float, y: float, w: float, h: float) -> tuple[float, ...]:
    a, b = w / 2 * ROOM[0], h / 2 * ROOM[1]
    c, d = a * 0.5523, b * 0.5523
    return tuple(round(v, 5) for v in (x, y - b, -c, 0, c, 0, x + a, y, 0, -d, 0, d, x, y + b, c, 0, -c, 0, x - a, y, 0, d, 0, -d))


def shown(clip: Clip) -> Clip:
    """The clip without what `hidden` added to it."""
    old = {e.id for e in clip.effects if e.kind in STYLES and (own := [m for m in clip.masks if m.target == e.id])
           and all(m.name.startswith(NAME) for m in own)}
    return replace(clip, effects=tuple(e for e in clip.effects if e.id not in old), masks=tuple(m for m in clip.masks if m.target not in old))


def hidden(clip: Clip, faces: list, style: str, height: float) -> Clip:
    """The clip with its faces made unrecognisable. `height` is that of its picture in project pixels."""
    clip = shown(clip)
    if not faces:
        return clip
    setting, strength = STYLES[style]
    largest = max(box[3] for *_, boxes in faces for box in boxes.values()) * height
    effect, masks = Effect(style, {setting: round(min(500.0, max(4.0, largest * strength)), 1)}), []
    for i, (first, end, boxes) in enumerate(faces, 1):
        path = tuple(Key(n, _oval(*box)) for n, box in sorted(boxes.items()))
        values = {"path": path if len(path) > 1 else path[0].value, "feather": round(0.1 * height * max(b[3] for b in boxes.values()), 1)}
        if first > 0 or end < clip.length:
            times = {0: 0.0 if first > 0 else 100.0, first: 100.0, **({end: 0.0} if end < clip.length else {})}
            values["opacity"] = tuple(Key(n, v, CURVES["Hold"]) for n, v in sorted(times.items()))
        masks.append(Mask(values, f"{NAME}{i}", target=effect.id))
    # First, so that the masks fit before anything bends the picture.
    return replace(clip, effects=(effect, *clip.effects), masks=(*clip.masks, *masks))
