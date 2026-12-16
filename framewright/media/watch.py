"""Things found by watching a clip: how the camera shakes, and where one shot ends and the next begins."""
from fractions import Fraction
from pathlib import Path

import cv2
import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage

from ..core.project import Clip, MediaItem, Steady
from ..core.timeline import media_length, source_frame
from .decode import VideoReader
from .probe import MediaError, load_image
from .tracking import FLOW, _upright, grey

POINTS = 300
SMALL = 64, 36


# --- shaking ---------------------------------------------------------------------------------------------------------

def camera_move(before: np.ndarray, after: np.ndarray) -> np.ndarray | None:
    """How the picture as a whole moved: x and y in pixels, turn in degrees and zoom as a logarithm. None if that is unclear."""
    h, w = before.shape
    # The same number of points in each part, or one detailed thing that moves by itself would count as the camera.
    parts, starts = (3, 4), []
    for row in range(parts[0]):
        for column in range(parts[1]):
            y, x = row * h // parts[0], column * w // parts[1]
            found = cv2.goodFeaturesToTrack(before[y:(row + 1) * h // parts[0], x:(column + 1) * w // parts[1]], POINTS // 12, 0.01, 8)
            if found is not None:
                starts.append(found + np.float32([[x, y]]))
    if not starts:
        return None
    start = np.concatenate(starts)
    there, ok, _ = cv2.calcOpticalFlowPyrLK(before, after, start, None, **FLOW)
    back, ok2, _ = cv2.calcOpticalFlowPyrLK(after, before, there, None, **FLOW)
    good = (ok.ravel() & ok2.ravel()).astype(bool) & (np.linalg.norm((start - back).reshape(-1, 2), axis=1) < 0.7)
    middle = np.float32([w / 2, h / 2])
    p, q = start.reshape(-1, 2)[good] - middle, there.reshape(-1, 2)[good] - middle
    if len(p) < 8 or len(p) < 0.25 * len(start):
        return None
    m, agree = cv2.estimateAffinePartial2D(p, q, ransacReprojThreshold=1.5)
    if m is None or agree.sum() < max(6, 0.3 * len(p)):
        return None
    size = np.hypot(m[0, 0], m[1, 0])
    return np.array([m[0, 2], m[1, 2], np.degrees(np.arctan2(m[1, 0], m[0, 0])), np.log(size)]) if 0.8 < size < 1.25 else None


def shaking(item: MediaItem, rate: Fraction, clip: Clip, level: str, cancel, progress=lambda done: None) -> Steady | None:
    """Measure the camera in the part of the media a clip shows, and a second on either side so it can be made longer."""
    length = media_length(item, rate)
    shown = [source_frame(clip, n, length) for n in range(clip.length)]
    first, last = max(0, min(shown) - round(rate)), min(length - 1, max(shown) + round(rate))
    reader, before, path, clear = VideoReader(item.path, rate), None, [np.zeros(4)], 0
    try:
        for i in range(first, last + 1):
            if cancel.is_set():
                return None
            now = grey(reader.read(i))
            if before is not None:
                move = camera_move(before, now)  # None where the shot changes, which is not a movement
                clear += move is not None
                path.append(path[-1] + (0 if move is None else move / (now.shape[1], now.shape[0], 1, 1)))
            before = now
            progress((i - first + 1) / (last - first + 1))
    finally:
        reader.close()
    if clear < (len(path) - 1) / 2 or len(path) < 3:
        raise MediaError("there is not enough detail in the picture to see how the camera moves")
    return Steady(first, tuple(tuple(round(float(v), 6) for v in p) for p in path), float(rate), before.shape[1] / before.shape[0], level)


# --- shots -----------------------------------------------------------------------------------------------------------

def cuts(pictures: list[np.ndarray]) -> list[int]:
    """Where a new shot begins, from a small version of each picture. A flash, or fast movement, does not count."""
    if len(pictures) < 3:
        return []
    p = np.stack(pictures).astype(np.float32)
    far = np.zeros(len(p))
    far[1:] = np.abs(p[1:] - p[:-1]).mean(axis=(1, 2, 3))
    found = []
    for i in range(1, len(p)):
        near = np.concatenate((far[max(1, i - 8):i], far[i + 1:i + 9]))
        if far[i] < 12 or far[i] < 3 * np.median(near) + 4 or far[i] < far[max(1, i - 2):i + 3].max():
            continue
        after = p[min(len(p) - 1, i + 3)]  # the picture before a flash comes back after it
        if np.abs(after - p[i - 1]).mean() < 0.4 * far[i]:
            continue
        found.append(i)
    return found


def shots(item: MediaItem, rate: Fraction, clip: Clip, cancel, progress=lambda done: None) -> list[int]:
    """Frames of the clip at which another shot begins."""
    length, pictures = media_length(item, rate), []
    reader = VideoReader(item.path, rate)
    try:
        for n in range(clip.length):
            if cancel.is_set():
                return []
            frame = reader.frame(source_frame(clip, n, length)).reformat(*SMALL, "rgb24")
            pictures.append(frame.to_ndarray())
            progress((n + 1) / clip.length)
    finally:
        reader.close()
    return cuts(pictures)


# --- what to look at -------------------------------------------------------------------------------------------------

PLACES = 49  # where the middle of the frame can be
STEPS = 6  # times a second that a place is chosen


def _interest(now: np.ndarray, before: np.ndarray | None) -> np.ndarray:
    """How much each spot of a small picture draws the eye: it moves otherwise than the camera, or its colour stands out."""
    lab = cv2.GaussianBlur(cv2.cvtColor(now, cv2.COLOR_RGB2LAB).astype(np.float32), (0, 0), 3)
    stands_out = np.linalg.norm(lab - lab.mean(axis=(0, 1)), axis=2)
    result = 0.5 * (stands_out / (stands_out.max() + 12)) ** 2
    if before is not None:
        a, b = (cv2.cvtColor(p, cv2.COLOR_RGB2GRAY) for p in (before, now))
        seen = np.ones(a.shape, np.float32)
        if (move := camera_move(a, b)) is not None:
            h, w = a.shape
            m = cv2.getRotationMatrix2D((w / 2, h / 2), -move[2], float(np.exp(move[3])))
            m[:, 2] += move[:2]
            a, seen = cv2.warpAffine(a, m, (w, h)), cv2.warpAffine(seen, m, (w, h))
        change = np.where(seen < 0.999, 0, cv2.absdiff(a, b)).astype(np.float32)  # what came into view did not move
        moves = cv2.GaussianBlur(change, (0, 0), 4)
        result = result + (moves / (moves.max() + 10)) ** 2
    return result


class _Faces:
    """Finds faces with YuNet (MIT), a small model that comes with the app. It says where faces are, not whose."""

    def __init__(self, sure=0.7):
        model = np.frombuffer(Path(__file__).with_name("faces.onnx").read_bytes(), np.uint8)
        self.finder = cv2.FaceDetectorYN.create("onnx", model, np.empty(0, np.uint8), (320, 320), sure)

    def find(self, picture: np.ndarray) -> list[tuple[float, float, float, float]]:
        """Left, top, width and height of each, in pixels of an RGB picture."""
        return [f[:4] for f in self.scored(picture)]

    def scored(self, picture: np.ndarray) -> list[tuple[float, float, float, float, float]]:
        """The same, and how sure it is."""
        self.finder.setInputSize(picture.shape[1::-1])
        found = self.finder.detect(cv2.cvtColor(picture, cv2.COLOR_RGB2BGR))[1]
        return [] if found is None else [(*map(float, f[:4]), float(f[14])) for f in found]

    def added(self, profiles: list[np.ndarray], picture: np.ndarray, across: bool) -> list[np.ndarray]:
        """Profiles with the faces in the same picture counting most: large ones decide, small ones in a crowd hardly."""
        faces, result = self.find(picture), [p / max(p.sum(), 1e-6) for p in profiles]
        if not faces:
            return result
        count = len(result[0])
        spots, scale = np.zeros(count), count / picture.shape[1 if across else 0]
        for x, y, w, h in faces:
            low, size = (x, w) if across else (y, h)
            a = min(max(0, round(low * scale)), count - 1)
            spots[a:max(a + 1, round((low + size) * scale))] += h * h
        share = max(h for *_, h in faces) / min(picture.shape[:2])
        return [p + 8 * min(1, share / 0.12) ** 2 * spots / spots.sum() for p in result]


def _path(profiles: np.ndarray, share: float) -> np.ndarray:
    """The calmest way to keep what matters in view. `profiles` is [moment, place]: how much there is to see."""
    centres = np.linspace(share / 2, 1 - share / 2, PLACES)
    at = (np.arange(profiles.shape[1]) + 0.5) / profiles.shape[1]
    near = np.clip(1 - np.abs(at - centres[:, None]) / (share / 2), 0, None)  # best in the middle of the frame
    parts = profiles / np.maximum(profiles.sum(axis=1, keepdims=True), 1e-6)
    cost = -(parts @ near.T) + 0.2 * np.abs(centres - 0.5)  # when in doubt, the middle
    step = 25 * ((centres[:, None] - centres) / share) ** 2 + 0.02 * (centres[:, None] != centres)
    total, came = cost[0], []
    for now in cost[1:]:
        ways = total[:, None] + step
        came.append(ways.argmin(axis=0))
        total = ways.min(axis=0) + now
    best = [int(total.argmin())]
    for back in reversed(came):
        best.append(int(back[best[-1]]))
    return centres[best[::-1]]


def _corners(at: np.ndarray, values: np.ndarray, close: float) -> list[int]:
    """The fewest points whose straight lines stay `close` to all of them."""
    if len(at) < 3:
        return list(range(len(at)))
    part = ((at - at[0]) / (at[-1] - at[0])).reshape(-1, *[1] * (values.ndim - 1))
    off = np.abs(values - (values[0] + part * (values[-1] - values[0]))).reshape(len(at), -1).max(axis=1)
    worst = int(off.argmax())
    if off[worst] <= close:
        return [0, len(at) - 1]
    return _corners(at[:worst + 1], values[:worst + 1], close)[:-1] + [worst + i for i in _corners(at[worst:], values[worst:], close)]


def photo(item: MediaItem, size: tuple[int, int]) -> np.ndarray:
    """A photo in RGB."""
    image = load_image(item.path).scaled(*size, mode=Qt.TransformationMode.SmoothTransformation).convertToFormat(QImage.Format.Format_RGB888)
    return np.frombuffer(image.constBits(), np.uint8).reshape(size[1], -1)[:, :size[0] * 3].reshape(size[1], size[0], 3).copy()


def subject(item: MediaItem, rate: Fraction, clip: Clip, across: bool, share: float, crop: tuple[float, float, float, float],
            cancel, progress=lambda done: None) -> dict[int, float]:
    """Where the middle of a smaller frame should be at some frames of the clip, from 0 to 1 across the crop. Straight lines go between.

    Faces come first, then movement and colour.
    """
    faces = _Faces()
    fit = 192 / max(item.width, item.height, 1)
    size = max(16, round(item.width * fit)), max(16, round(item.height * fit))
    (left, right), (top, bottom) = ((round(crop[i] * size[i]), max(round(crop[i + 2] * size[i]), round(crop[i] * size[i]) + 4)) for i in (0, 1))
    box = slice(top, bottom), slice(left, right)

    def profile(now, before):
        return _interest(now, before).sum(axis=0 if across else 1)

    def large(picture):  # the same part, big enough to see faces in
        h, w = picture.shape[:2]
        return np.ascontiguousarray(picture[round(top * h / size[1]):round(bottom * h / size[1]), round(left * w / size[0]):round(right * w / size[0])])
    sharp = tuple(round(n * 640 / max(size)) for n in size)
    if item.kind == "image":
        rows = photo(item, sharp)
        picture = cv2.resize(rows, size, interpolation=cv2.INTER_AREA)[box].copy()
        return {0: float(_path(np.stack(faces.added([profile(picture, None)], large(rows), across)), share)[0])}
    length, small, every = media_length(item, rate), [], max(1, round(float(rate) / STEPS))
    alone, moving, before = [], [], None  # what there is to see every few frames, without and with the movement since the last time
    reader = VideoReader(item.path, rate)
    try:
        for n in range(clip.length):
            if cancel.is_set():
                return {}
            frame = reader.frame(source_frame(clip, n, length))
            picture = np.ascontiguousarray(_upright(frame, size)[box])
            small.append(cv2.resize(picture, SMALL, interpolation=cv2.INTER_AREA))
            if n % every == 0:
                a, b = faces.added([profile(picture, None), profile(picture, before)], large(_upright(frame, sharp)), across)
                alone.append(a)
                moving.append(b)
                before = picture
            progress((n + 1) / clip.length)
    finally:
        reader.close()
    begins, result = [0, *cuts(small), clip.length], {}
    for a, b in zip(begins, begins[1:]):  # each shot by itself, so the frame jumps with the picture
        moments = np.arange(-(-a // every), (b - 1) // every + 1)
        if not len(moments):
            result[a] = result[b - 1] = 0.5
            continue
        path = _path(np.stack([moving[i] if (i - 1) * every >= a else alone[i] for i in moments]), share)
        moments = moments * every
        moments[0] = a
        if np.ptp(path) < share * 0.12:  # standing still looks better than creeping
            result[a] = result[b - 1] = float(np.median(path))
            continue
        wide = STEPS // 2
        window = np.hanning(2 * wide + 3)[1:-1]
        path = np.convolve(np.pad(path, wide, "edge"), window / window.sum(), "valid")
        for i in _corners(moments, path, share * 0.015):
            result[int(moments[i])] = float(path[i])
        result[b - 1] = float(path[-1])
    return result if len(set(result.values())) > 1 else {0: next(iter(result.values()))}
