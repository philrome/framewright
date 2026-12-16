"""Follows a point, an object or a flat surface through a clip. Uses OpenCV, on the processor."""
from fractions import Fraction
from pathlib import Path

import cv2
import numpy as np

from ..core.animation import Key
from ..core.project import Clip, MediaItem
from ..core.timeline import media_length, source_frame
from .decode import Picture, VideoReader
from .probe import MediaError

LONGEST = 960  # pictures are made this small first; results are still finer than a pixel
POINT_BOX = 0.03  # half the size of the area around a tracked point, as a share of the longer side
FLOW = {"winSize": (21, 21), "maxLevel": 4, "criteria": (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 30, 0.01)}


def grey(picture: Picture) -> np.ndarray:
    """Upright, with square pixels, and no larger than needed."""
    w, h, parts, data = picture.planes[0]
    image = np.frombuffer(data, np.uint16 if picture.deep else np.uint8).reshape(h, w, parts)
    if picture.deep:
        image = np.clip(image * (picture.gain / 257), 0, 255).astype(np.uint8)
    image = cv2.cvtColor(image, cv2.COLOR_RGBA2GRAY) if parts == 4 else image[..., 0]
    scale = min(1.0, LONGEST / max(picture.width, picture.height))
    image = cv2.resize(image, (max(16, round(picture.width * scale)), max(16, round(picture.height * scale))), interpolation=cv2.INTER_AREA)
    return np.ascontiguousarray(np.rot90(image, round(picture.rotation / 90) % 4))


def _upright(frame, size: tuple[int, int]) -> np.ndarray:
    """A frame of a video in RGB, turned the way it is shown. `size` is how large it is then."""
    picture = frame.reformat(*(size[::-1] if frame.rotation % 180 else size), "rgb24").to_ndarray()
    return np.rot90(picture, round(frame.rotation / 90))


def _moved(h: np.ndarray, points: np.ndarray) -> np.ndarray:
    return cv2.perspectiveTransform(points.reshape(-1, 1, 2).astype(np.float64), h).reshape(-1, 2)


class Recogniser:
    """Knows an object again when it turns or changes shape, with VitTrack (Apache 2.0), a small model that comes with the app.

    Its box trembles, and it cannot tell similar objects apart well. So Follower leads, and this helps when that gets lost.
    """
    SURE, LEAP = 0.6, 0.75  # how sure it has to be, and when the size is suddenly another: that is often what covers the object

    def __init__(self, picture: np.ndarray, corners: np.ndarray):
        net = cv2.dnn.readNetFromONNX(np.frombuffer(Path(__file__).with_name("objects.onnx").read_bytes(), np.uint8))
        self.model = cv2.TrackerVit_create(net)
        self._learn(picture, corners, np.eye(3))

    def _learn(self, picture: np.ndarray, corners: np.ndarray, movement: np.ndarray):
        size = picture.shape[1::-1]
        low, high = (np.clip(v, 0, size) for v in (corners.min(axis=0), corners.max(axis=0)))
        if (high - low).min() >= 4:
            self.model.init(picture, (*np.round(low).astype(int).tolist(), *np.round(high - low).astype(int).tolist()))
        self.box = *(low + high) / 2, np.sqrt(np.prod(np.maximum(1, high - low)))  # middle and size while both agreed
        self.then = movement  # at that time

    def look(self, picture: np.ndarray) -> tuple[float, float, float] | None:
        """Middle and size of the object, if it is sure."""
        ok, (x, y, w, h) = self.model.update(picture)
        if not ok or min(w, h) <= 0:
            return None
        size = np.sqrt(w * h)
        need = self.SURE if 0.75 < size / self.box[2] < 1.33 else self.LEAP
        return (x + w / 2, y + h / 2, size) if self.model.getTrackingScore() >= need else None

    def movement(self, box: tuple[float, float, float]) -> np.ndarray:
        """Since the first picture, when the object is at `box` now."""
        (x, y, size), (x0, y0, size0) = box, self.box
        k = size / size0
        return np.array([[k, 0, x - k * x0], [0, k, y - k * y0], [0, 0, 1]]) @ self.then

    def agree(self, picture: np.ndarray, box: tuple[float, float, float] | None, follower: "Follower"):
        """Remember how its box lies on what the follower is sure of."""
        corners = _moved(follower.now, follower.corners)
        if box is None:
            return
        if cv2.pointPolygonTest(corners.astype(np.float32), box[:2], False) >= 0:
            self.box, self.then = box, follower.now
        else:  # it went after something else
            self._learn(picture, corners, follower.now)


class Follower:
    """Where an area of the first picture is in each of the next ones."""

    def __init__(self, first: np.ndarray, corners: np.ndarray, mode: str):
        self.mode, self.size = mode, (first.shape[1], first.shape[0])
        self.corners = corners.astype(np.float64)
        self.first = self.recent = self.last = first  # the start, the last clear view, and the picture before
        self.now = self.recent_at = np.eye(3)  # movement since the first picture
        self.lost = self.age = 0  # for how many pictures it has been gone, and since the last clear view
        self.points = self._features(first, self.corners)
        if len(self.points) < (1 if mode == "point" else 4):
            raise MediaError("there is nothing distinctive enough to follow here. Choose an area with corners or texture")

    def _area(self, corners: np.ndarray) -> np.ndarray:
        mask = np.zeros(self.size[::-1], np.uint8)
        cv2.fillPoly(mask, [np.round(np.clip(corners, -1e4, 1e4)).astype(np.int32)], 255)
        return mask

    def _features(self, image: np.ndarray, corners: np.ndarray) -> np.ndarray:
        found = cv2.goodFeaturesToTrack(image, 150, 0.01, 4, mask=self._area(corners))
        return np.zeros((0, 2), np.float32) if found is None else found.reshape(-1, 2)

    def _between(self, a: np.ndarray, b: np.ndarray, points: np.ndarray, share: float) -> np.ndarray | None:
        """How `points` move from picture a to b. None unless at least `share` of them agree."""
        if not len(points):
            return None
        start = points.astype(np.float32).reshape(-1, 1, 2)
        there, ok, _ = cv2.calcOpticalFlowPyrLK(a, b, start, None, **FLOW)
        back, ok2, _ = cv2.calcOpticalFlowPyrLK(b, a, there, None, **FLOW)  # only believe points that find their way back
        good = (ok.ravel() & ok2.ravel()).astype(bool) & (np.linalg.norm((start - back).reshape(-1, 2), axis=1) < 1)
        p, q = start.reshape(-1, 2)[good], there.reshape(-1, 2)[good]
        need = max(1 if self.mode == "point" else 4, round(share * len(points)))
        if len(p) < need:
            return None
        if self.mode == "point":
            step = np.median(q - p, axis=0)
            if (np.linalg.norm(q - p - step, axis=1) < 2).sum() < need:
                return None
            return np.array([[1, 0, step[0]], [0, 1, step[1]], [0, 0, 1]], np.float64)
        if self.mode == "planar" and len(p) >= 8:
            h, agree = cv2.findHomography(p, q, cv2.RANSAC, 2.0)
        else:
            h, agree = cv2.estimateAffinePartial2D(p, q, ransacReprojThreshold=2.0)
            h = None if h is None else np.vstack((h, (0, 0, 1)))
        return h if h is not None and agree.sum() >= need else None

    def _likeness(self, image: np.ndarray, view: np.ndarray, at: np.ndarray, guess: np.ndarray, every=False) -> float:
        """How much the area in `image` looks like `view` moved there, from -1 to 1. Lighting makes no difference.

        With `every` it is how much the least alike ninth of the area does, which shows when something begins to cover it.
        """
        corners = _moved(guess, self.corners)
        area = cv2.contourArea(corners.astype(np.float32))
        if not np.isfinite(corners).all() or area < 12 or not cv2.isContourConvex(corners.astype(np.float32)):
            return -1
        x, y = np.maximum(0, np.floor(corners.min(axis=0))).astype(int)
        right, bottom = np.minimum(self.size, np.ceil(corners.max(axis=0)) + 1).astype(int)
        mask = self._area(corners)[y:bottom, x:right] > 0 if right > x and bottom > y else np.zeros(0)
        if mask.sum() < 0.35 * area:
            return -1  # mostly outside the picture
        warped = cv2.warpPerspective(view, guess @ np.linalg.inv(at), self.size, borderMode=cv2.BORDER_REPLICATE)
        a, b = (cv2.GaussianBlur(i[y:bottom, x:right], (5, 5), 0).astype(np.float64) for i in (warped, image))
        parts = [slice(None)]
        if every:
            rows, columns = (np.arange(n) * 3 // n for n in a.shape)
            parts = [np.ix_(rows == i, columns == j) for i in range(3) for j in range(3)]
        worst = 1.0
        for part in parts:
            p, q = a[part][mask[part]], b[part][mask[part]]
            if every and (len(p) < 20 or max(p.std(), q.std()) < 5):  # too small or plain to compare
                continue
            p, q = p - p.mean(), q - q.mean()
            worst = min(worst, float((p * q).sum() / np.sqrt((p * p).sum() * (q * q).sum() + 1e-6)))
        return worst

    def _check(self, image: np.ndarray, guess: np.ndarray | None, strict=False) -> np.ndarray | None:
        """Line a guess up with the first picture, so errors do not add up, and only accept it if it looks right."""
        if guess is None:
            return None
        for view, at in ((self.first, np.eye(3)), (self.recent, self.recent_at)):
            warped = cv2.warpPerspective(view, guess @ np.linalg.inv(at), self.size, borderMode=cv2.BORDER_REPLICATE)
            finer = self._between(warped, image, _moved(guess, self.points), 0.3)
            if finer is not None:
                better = finer @ guess
                jump = np.abs(_moved(better, self.corners) - _moved(guess, self.corners)).max()
                if jump < 0.25 * np.ptp(self.corners, axis=0).max() and self._likeness(image, view, at, better) >= 0.7:
                    return better
        if not strict and self._likeness(image, self.recent, self.recent_at, guess) >= 0.75:
            return guess
        return None

    def _search(self, image: np.ndarray) -> np.ndarray | None:
        """Look for the last clear view elsewhere, further away the longer it has been gone."""
        tries = [self._match(image, turn) for turn in ((0,) if self.mode == "point" or not self.lost else (0, -10, 10, -20, 20))]
        best, place = max(tries, key=lambda t: t[0])
        return place if best >= 0.5 else None  # a low bar, because _check is strict

    def _match(self, image: np.ndarray, turn: float) -> tuple[float, np.ndarray | None]:
        """(likeness, movement) of the best place nearby for the last clear view, turned by some degrees."""
        middle = _moved(self.now, self.corners).mean(axis=0)
        now = np.vstack((cv2.getRotationMatrix2D(middle, turn, 1), (0, 0, 1))) @ self.now
        corners = _moved(now, self.corners)
        warped = cv2.warpPerspective(self.recent, now @ np.linalg.inv(self.recent_at), self.size, borderMode=cv2.BORDER_REPLICATE)
        a, b = np.maximum(0, corners.min(axis=0)).astype(int), np.minimum(self.size, corners.max(axis=0) + 1).astype(int)
        if (b - a).min() < 6:
            return -1, None
        reach = (0.1 + 0.03 * self.lost) * max(self.size)
        low, high = np.maximum(0, a - reach).astype(int), np.minimum(self.size, b + reach).astype(int)
        half = 0.5 if (b - a).min() > 24 else 1.0  # a coarse look is enough
        patch, around = (cv2.resize(i, None, fx=half, fy=half, interpolation=cv2.INTER_AREA)
                         for i in (warped[a[1]:b[1], a[0]:b[0]], image[low[1]:high[1], low[0]:high[0]]))
        _, best, _, spot = cv2.minMaxLoc(cv2.matchTemplate(around, patch, cv2.TM_CCOEFF_NORMED))
        dx, dy = np.array(spot) / half + low - a
        return best, np.array([[1, 0, dx], [0, 1, dy], [0, 0, 1]], np.float64) @ now

    def put(self, image: np.ndarray, movement: np.ndarray) -> np.ndarray:
        """Go on from here, with this picture as the last clear view."""
        self.last = self.recent = image
        self.now = self.recent_at = movement
        self.lost = self.age = 0
        return _moved(movement, self.corners)

    def step(self, image: np.ndarray) -> np.ndarray | None:
        """Corners in the next picture, or None while what is followed cannot be seen."""
        found = None
        if not self.lost:
            moved = self._between(self.last, image, self._features(self.last, _moved(self.now, self.corners)), 0.2)
            found = self._check(image, None if moved is None else moved @ self.now)
        if found is None:
            found = self._check(image, self._search(image), strict=True)
        self.last = image
        if found is None:
            self.lost += 1
            return None
        # A new clear view is only taken now and then. From one picture to the next, even something sliding over the area
        # changes so little that it would be mistaken for the area itself.
        self.age += 1
        if self.age >= 10 and self._likeness(image, self.recent, self.recent_at, found, every=True) > 0.6:
            self.recent, self.recent_at, self.age = image, found, 0
        self.now, self.lost = found, 0
        return _moved(found, self.corners)


def track(item: MediaItem, rate: Fraction, clip: Clip, start: int, corners: tuple[float, ...], mode: str, direction: int,
          cancel, progress=lambda done: None) -> tuple[Key, ...]:
    """Follow `corners` (fractions of the picture) from frame `start` of the clip to its end, or its beginning if
    `direction` is -1. Gives a key for every frame where it could be seen."""
    frames = range(start, clip.length) if direction > 0 else range(start, -1, -1)
    length, keys = media_length(item, rate), []
    reader = VideoReader(item.path, rate)
    try:
        follower = recogniser = None
        for count, n in enumerate(frames):
            if cancel.is_set():
                break
            at = source_frame(clip, n, length)
            image = grey(reader.read(at))
            size = np.array((image.shape[1], image.shape[0]))
            colour = np.ascontiguousarray(_upright(reader.frame(at), image.shape[1::-1])[..., ::-1]) if mode == "object" else None
            if follower is None:
                found = np.array(corners).reshape(4, 2) * size
                follower = Follower(image, found, mode)
                recogniser = Recogniser(colour, found) if mode == "object" else None
            else:
                found = follower.step(image)
                if recogniser:
                    box = recogniser.look(colour)
                    if found is not None:
                        recogniser.agree(colour, box, follower)
                    elif box:
                        found = follower.put(image, recogniser.movement(box))
            if found is not None:
                keys.append(Key(n, tuple(round(float(v), 5) for v in (found / size).ravel())))
            progress((count + 1) / len(frames))
    finally:
        reader.close()
    return tuple(sorted(keys, key=lambda k: k.frame))


def point_area(x: float, y: float, width: float, height: float) -> tuple[float, ...]:
    """Corners of the small square around a point, all as fractions of the picture."""
    r = POINT_BOX * max(width, height)
    a, b = r / width, r / height
    return x - a, y - b, x + a, y - b, x + a, y + b, x - a, y + b
