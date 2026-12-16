"""Pictures between two frames, for smooth slow motion."""
from dataclasses import replace
from functools import lru_cache

import cv2
import numpy as np

from .decode import Picture

LONGEST = 640  # movement is looked for in pictures of this size
MODES = {"": "Off", "blend": "Blend frames (fast)", "flow": "Make new frames (best)"}


def _plane(picture: Picture, i: int) -> np.ndarray:
    w, h, parts, data = picture.planes[i]
    return np.frombuffer(data, np.uint16 if picture.deep else np.uint8).reshape(h, w, parts)


def _small(picture: Picture) -> np.ndarray:
    image = _plane(picture, 0)
    if picture.deep:
        image = np.clip(image * (picture.gain / 257), 0, 255).astype(np.uint8)
    image = cv2.cvtColor(image, cv2.COLOR_RGBA2GRAY) if image.shape[2] == 4 else image[..., 0]
    fit = min(1.0, LONGEST / max(image.shape))
    return cv2.resize(image, (max(16, round(image.shape[1] * fit)), max(16, round(image.shape[0] * fit))), interpolation=cv2.INTER_AREA)


@lru_cache(8)
def _places(w: int, h: int) -> np.ndarray:
    """Where each pixel is."""
    return np.dstack(np.meshgrid(np.arange(w, dtype=np.float32), np.arange(h, dtype=np.float32)))


def _way(flow: np.ndarray, share: float, w: int, h: int, memory=None) -> np.ndarray:
    """Where each pixel of a w x h picture comes from when everything goes `share` of the way along the flow."""
    way = cv2.resize(flow * np.float32([-share * w / flow.shape[1], -share * h / flow.shape[0]]), (w, h), memory, interpolation=cv2.INTER_LINEAR)
    return cv2.add(way, _places(w, h), way)


def _moved(image: np.ndarray, way: np.ndarray) -> np.ndarray:
    return cv2.remap(image, way, None, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)


class Between:
    """Makes pictures between neighbours. It keeps the movement found last, because slow motion needs it several times."""

    def __init__(self):
        self._finder = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_FAST)
        self._pair, self._flows = None, None
        self._memory = {}  # used again for each picture, because asking for this much takes longer than filling it

    def _look(self, a: Picture, b: Picture):
        """Movement both ways. None if the two do not show the same thing, as at a cut."""
        p, q = _small(a), _small(b)
        there, back = self._finder.calc(p, q, None), self._finder.calc(q, p, None)
        apart = cv2.absdiff(p, q).mean()
        h, w = p.shape
        left = cv2.absdiff(_moved(p, _way(there, 0.5, w, h)), _moved(q, _way(back, 0.5, w, h))).mean()
        return None if apart > 20 and left > 0.5 * apart else (there, back)

    def make(self, a: Picture, b: Picture, share: float, mode: str) -> Picture:
        """`share` is how far from a to b, from 0 to 1."""
        if [p[:3] for p in a.planes] != [p[:3] for p in b.planes]:
            return a if share < 0.5 else b
        if mode == "flow":
            if self._pair is None or self._pair[0] is not a or self._pair[1] is not b:
                self._pair, self._flows = (a, b), self._look(a, b)
            if self._flows is None:
                return a if share < 0.5 else b
        planes, ways = [], {}
        for i, (w, h, parts, _) in enumerate(a.planes):
            p, q = _plane(a, i), _plane(b, i)
            if mode == "flow":
                if (w, h) not in ways:
                    ways[w, h] = self._memory[w, h] = [_way(flow, part, w, h, memory) for flow, part, memory in zip(
                        self._flows, (share, 1 - share), self._memory.get((w, h), (None, None)))]
                p, q = (_moved(*pair) for pair in zip((p, q), ways[w, h]))
            planes.append((w, h, parts, cv2.addWeighted(p, 1 - share, q, share, 0).tobytes()))
        return replace(a, planes=planes)
