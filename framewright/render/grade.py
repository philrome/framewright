"""Curves and LUT files for colour grading."""
from functools import lru_cache

import numpy as np

STEPS = 1024
STRAIGHT = (0.0, 0.0, 1.0, 1.0)  # a curve is x and y of each point, in order of x


@lru_cache(64)
def curve(points: tuple[float, ...]) -> np.ndarray:
    """A smooth line through the points that never overshoots them (monotone cubic), at STEPS places from 0 to 1."""
    x, y = np.array(points[::2]), np.array(points[1::2])
    keep = np.concatenate(([True], np.diff(x) > 1e-5))
    x, y, at = x[keep], y[keep], np.linspace(0, 1, STEPS)
    if len(x) < 3:
        return np.clip(np.interp(at, x, y), 0, 1)
    h, d = np.diff(x), np.diff(y) / np.diff(x)
    a, b = d[:-1], d[1:]
    smooth = a * b > 0  # elsewhere the line is flat, so hills and valleys stay where the points are
    inner = np.zeros(len(a))
    w1, w2 = 2 * h[1:] + h[:-1], h[1:] + 2 * h[:-1]
    inner[smooth] = (w1 + w2)[smooth] / (w1[smooth] / a[smooth] + w2[smooth] / b[smooth])
    m = np.concatenate((d[:1], inner, d[-1:]))
    i = np.clip(np.searchsorted(x, at, side="right") - 1, 0, len(h) - 1)
    t = (np.clip(at, x[0], x[-1]) - x[i]) / h[i]
    result = ((1 + 2 * t) * (1 - t) ** 2 * y[i] + t * (1 - t) ** 2 * h[i] * m[i] + t * t * (3 - 2 * t) * y[i + 1]
              + t * t * (t - 1) * h[i] * m[i + 1])
    return np.clip(result, 0, 1)


def curve_table(curves: list[tuple[float, ...]]) -> np.ndarray:
    """What the main curve followed by the red, green and blue ones does to each level: STEPS rows of 3."""
    main, *colours = map(curve, curves)
    return np.stack([np.interp(main, np.linspace(0, 1, STEPS), c) for c in colours], 1)


def read_cube(path: str) -> np.ndarray:
    """A .cube LUT as [blue, green, red, channel], 0 to 1. One-dimensional ones are turned into a cube."""
    size = flat = 0
    low, high, rows = [0.0] * 3, [1.0] * 3, []
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            words = line.split("#")[0].split()
            if not words or words[0] == "TITLE":
                continue
            if words[0] == "LUT_3D_SIZE":
                size = int(words[1])
            elif words[0] == "LUT_1D_SIZE":
                flat = int(words[1])
            elif words[0] in ("DOMAIN_MIN", "DOMAIN_MAX"):
                (low if words[0] == "DOMAIN_MIN" else high)[:] = map(float, words[1:4])
            elif words[0][0] in "0123456789-.+":
                rows.append([float(v) for v in words[:3]])
            if not (2 <= size <= 128 or 2 <= flat <= 65536) and rows or len(rows) > 128 ** 3:
                break
    if not (2 <= size <= 128 or 2 <= flat <= 65536):
        raise ValueError("it is not a .cube LUT")
    if len(rows) != (size ** 3 if size else flat) or any(len(r) != 3 for r in rows):
        raise ValueError("it is damaged")
    table = np.array(rows, np.float32)
    if not np.isfinite(table).all():
        raise ValueError("it is damaged")
    if (low, high) != ([0.0] * 3, [1.0] * 3):
        raise ValueError("LUTs for an input range other than 0 to 1 are not supported")
    if size:
        return table.reshape(size, size, size, 3)
    steps = np.linspace(0, 1, 64)
    r, g, b = (np.interp(steps, np.linspace(0, 1, flat), table[:, i]) for i in range(3))
    cube = np.empty((64, 64, 64, 3), np.float32)
    cube[..., 0], cube[..., 1], cube[..., 2] = r, g[:, None], b[:, None, None]
    return cube
