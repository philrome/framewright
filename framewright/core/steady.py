"""From the shaking that was measured in a clip to the movement that takes it away."""
from collections import OrderedDict

import numpy as np

from .project import Steady

# Level -> what the app calls it, over how many seconds the movement is evened out, and how far it may zoom in to hide the edges.
LEVELS = {"normal": ("Recommended", 0.6, 1.18), "little": ("Less cropping", 0.3, 1.08), "smooth": ("Smoothest", 1.6, 1.4)}
_made = OrderedDict()  # (id of a path, the rest) -> (that path, its corrections), because hashing a long path takes too long


def evened(values: np.ndarray, width: float) -> np.ndarray:
    """A weighted average over time. A steady movement stays as it is, also at both ends."""
    reach = max(1, min(int(width * 3), len(values) - 1))
    if len(values) < 3:
        return values
    weights = np.exp(-0.5 * (np.arange(-reach, reach + 1) / max(width, 1e-6)) ** 2)
    weights /= weights.sum()
    padded = np.concatenate((2 * values[0] - values[reach:0:-1], values, 2 * values[-1] - values[-2:-reach - 2:-1]))
    return np.stack([np.convolve(padded[:, i], weights, "valid") for i in range(values.shape[1])], axis=1)


def covers(moves: np.ndarray, zoom: float, aspect: float) -> np.ndarray:
    """For each movement, whether the moved picture, zoomed in, still fills the whole frame."""
    x, y, turn, grow = moves[:, 0] * aspect, moves[:, 1], np.radians(moves[:, 2]), np.exp(moves[:, 3])
    fine = np.ones(len(moves), bool)
    for cx, cy in ((-0.5, -0.5), (0.5, -0.5), (0.5, 0.5), (-0.5, 0.5)):
        px, py = cx * aspect / zoom - x, cy / zoom - y
        qx, qy = (px * np.cos(turn) + py * np.sin(turn)) / grow, (py * np.cos(turn) - px * np.sin(turn)) / grow
        fine &= (abs(qx) <= 0.5 * aspect + 1e-9) & (abs(qy) <= 0.5 + 1e-9)
    return fine


def corrections(steady: Steady) -> np.ndarray:
    """For each media frame: shift in widths and heights, turn in degrees, and size, where 1 is unchanged."""
    key = id(steady.path), steady.level, steady.per_second, steady.aspect
    if key in _made:
        _made.move_to_end(key)
        return _made[key][1]
    _, seconds, most = LEVELS[steady.level]
    path = np.array(steady.path, np.float64).reshape(-1, 4)
    moves = evened(path, seconds * steady.per_second) - path
    # Where that would need more zoom than allowed, take away less of the shaking, and change over to that gradually.
    low, high = np.zeros(len(moves)), np.ones(len(moves))
    whole = covers(moves, most, steady.aspect)
    for _ in range(12):
        middle = (low + high) / 2
        fine = covers(moves * middle[:, None], most, steady.aspect)
        low, high = np.where(fine, middle, low), np.where(fine, high, middle)
    share, reach = np.where(whole, 1.0, low), max(1, round(steady.per_second / 2))
    if not whole.all():
        around = np.lib.stride_tricks.sliding_window_view(np.pad(share, reach, "edge"), 2 * reach + 1).min(axis=1)
        share = np.convolve(np.pad(around, reach, "edge"), np.ones(2 * reach + 1) / (2 * reach + 1), "valid")
    moves = moves * share[:, None]
    low, high = 1.0, most
    for _ in range(12):
        middle = (low + high) / 2
        low, high = (low, middle) if covers(moves, middle, steady.aspect).all() else (middle, high)
    moves[:, :2] *= high
    moves[:, 3] = np.exp(moves[:, 3]) * high
    _made[key] = steady.path, moves
    if len(_made) > 64:
        _made.popitem(last=False)
    return moves


def correction(steady: Steady, at: float) -> tuple[float, float, float, float]:
    """At one place in the media. Beyond what was measured, the nearest end counts."""
    moves = corrections(steady)
    at = min(max(at - steady.first, 0.0), len(moves) - 1.0)
    i = min(int(at), len(moves) - 1)
    j = min(i + 1, len(moves) - 1)
    return tuple(float(v) for v in moves[i] + (moves[j] - moves[i]) * (at - i))


def rescaled(steady: Steady, factor: float) -> Steady:
    """The same for another project frame rate."""
    path = np.array(steady.path, np.float64)
    first, count = round(steady.first * factor), max(1, round(len(path) * factor))
    at = (np.arange(count) + first) / factor - steady.first
    new = np.stack([np.interp(at, np.arange(len(path)), path[:, i]) for i in range(4)], axis=1)
    return Steady(first, tuple(map(tuple, new.round(6).tolist())), steady.per_second * factor, steady.aspect, steady.level)
