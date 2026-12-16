"""Where things are: clips on the canvas and masks on clips. The renderer and the on-screen handles both use this.

Canvas coordinates are project pixels from the top left. "Project pixels of the picture" are the same size, but measured
from the picture's own top left corner at 100% scale.
"""
import numpy as np
from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QPainterPath, QPolygonF, QTransform

Point = tuple[QPointF, QPointF, QPointF]  # point, handle before it, handle after it


def fitted(width: float, height: float, canvas_width: int, canvas_height: int) -> tuple[float, float]:
    """The size of a picture at 100% scale, in project pixels."""
    fit = min(canvas_width / width, canvas_height / height)
    return width * fit, height * fit


def placement(values: dict, size: tuple[float, float], canvas_width: int, canvas_height: int) -> QTransform:
    """Maps project pixels of the picture to the canvas."""
    w, h = size
    ax, ay = w / 2 + values["anchor_x"], h / 2 + values["anchor_y"]
    t = QTransform()
    t.translate(canvas_width / 2 - w / 2 + ax + values["x"], canvas_height / 2 - h / 2 + ay + values["y"])
    t.rotate(values["rotation"])
    t.scale(values["scale"] / 100 * values["width"] / 100, values["scale"] / 100 * values["height"] / 100)
    t.translate(-ax, -ay)
    return straightened(values, size) * t


def crop_box(values: dict, size: tuple[float, float]) -> QRectF:
    """The part of the picture that shows, once it is straightened."""
    w, h = size
    return QRectF(values["left"] / 100 * w, values["top"] / 100 * h, (100 - values["left"] - values["right"]) / 100 * w,
                  (100 - values["top"] - values["bottom"]) / 100 * h)


def straightened(values: dict, size: tuple[float, float]) -> QTransform:
    """Holds the picture still, if it is stabilised, and turns it about the middle of its crop."""
    t = QTransform()
    if moved := values.get("steady"):  # first hold it still, about its own middle
        x, y, turn, zoom = moved
        t = t.translate(size[0] * (0.5 + x), size[1] * (0.5 + y)).rotate(turn).scale(zoom, zoom).translate(-size[0] / 2, -size[1] / 2)
    if not values["tilt"]:
        return t
    c = crop_box(values, size).center()
    return t * QTransform().translate(c.x(), c.y()).rotate(values["tilt"]).translate(-c.x(), -c.y())


def matrix(t: QTransform) -> np.ndarray:
    """As a matrix for column vectors."""
    return np.array([[t.m11(), t.m21(), t.m31()], [t.m12(), t.m22(), t.m32()], [t.m13(), t.m23(), t.m33()]])


def quad(corners: tuple[float, ...], size: tuple[float, float]) -> QPolygonF:
    """Four corners given as fractions of `size`, in pixels."""
    return QPolygonF([QPointF(corners[i] * size[0], corners[i + 1] * size[1]) for i in range(0, 8, 2)])


def follow(origin: tuple[float, ...], now: tuple[float, ...], size: tuple[float, float], how: str) -> tuple[float, ...]:
    """What carries something from where a tracked area was to where it is now, as the nine numbers of a QTransform."""
    if how in ("move", "top"):
        n = 8 if how == "move" else 4  # of all corners, or only the first two, so what is above it stays as close when it gets smaller
        x, y = ((sum(now[i:n:2]) - sum(origin[i:n:2])) / (n / 2) * size[i] for i in (0, 1))
        t = QTransform.fromTranslate(x, y)
    else:
        t = QTransform.quadToQuad(quad(origin, size), quad(now, size)) or QTransform()
    return t.m11(), t.m12(), t.m13(), t.m21(), t.m22(), t.m23(), t.m31(), t.m32(), t.m33()


def followed(values: dict) -> QTransform:
    """The movement a mask or clip gets from a tracker, after its own."""
    return QTransform(*values["follow"]) if values.get("follow") else QTransform()


def mask_points(shape: tuple[float, ...], size: tuple[float, float]) -> list[Point]:
    """In project pixels of the picture, before the mask's own movement."""
    w, h = size
    result = []
    for i in range(0, len(shape), 6):
        x, y, bx, by, ax, ay = shape[i:i + 6]
        result.append((QPointF(x * w, y * h), QPointF((x + bx) * w, (y + by) * h), QPointF((x + ax) * w, (y + ay) * h)))
    return result


def mask_shape(points: list[Point], size: tuple[float, float]) -> tuple[float, ...]:
    """The reverse of mask_points."""
    w, h = size
    return tuple(n for p, b, a in points for n in (p.x() / w, p.y() / h, (b.x() - p.x()) / w, (b.y() - p.y()) / h,
                                                   (a.x() - p.x()) / w, (a.y() - p.y()) / h))


def trace(points: list[Point]) -> QPainterPath:
    path = QPainterPath(points[0][0])
    for a, b in zip(points, points[1:] + points[:1]):
        if a[2] == a[0] and b[1] == b[0]:
            path.lineTo(b[0])
        else:
            path.cubicTo(a[2], b[1], b[0])
    path.closeSubpath()
    return path


def mask_movement(values: dict, size: tuple[float, float]) -> QTransform:
    """The mask's own position, scale and rotation, about the middle of its shape."""
    centre = trace(mask_points(values["path"], size)).boundingRect().center()
    t = QTransform()
    t.translate(centre.x() + values["x"], centre.y() + values["y"])
    t.rotate(values["rotation"])
    t.scale(values["scale"] / 100, values["scale"] / 100)
    t.translate(-centre.x(), -centre.y())
    return t


def mask_outline(values: dict, size: tuple[float, float]) -> QPainterPath:
    return (mask_movement(values, size) * followed(values)).map(trace(mask_points(values["path"], size)))
