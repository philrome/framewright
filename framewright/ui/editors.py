"""Colour wheels and curves for the details panel."""
import math

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QConicalGradient, QPainter, QPainterPath, QPen, QRadialGradient
from PySide6.QtWidgets import QWidget

from ..render.grade import STEPS, STRAIGHT, curve
from . import theme


class WheelBox(QWidget):
    """A direction and strength of colour, as x and y from -1 to 1. Red is to the right."""
    changed = Signal(object)

    def __init__(self, name: str):
        super().__init__()
        self.value = 0.0, 0.0
        self.setFixedSize(96, 96)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName(name)
        self.setToolTip("Drag towards a colour. Double-click to reset.")

    def set(self, value):
        self.value = value
        self.update()

    def _put(self, x: float, y: float):
        far = max(1.0, math.hypot(x, y))
        self.changed.emit((round(x / far, 3), round(y / far, 3)))

    def _drag(self, event):
        p, r = event.position() - QPointF(48, 48), 42
        self._put(p.x() / r, -p.y() / r)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag(event)

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.MouseButton.LeftButton:
            self._drag(event)

    def mouseDoubleClickEvent(self, event):
        self._put(0.0, 0.0)

    def keyPressEvent(self, event):
        step = {Qt.Key.Key_Left: (-0.02, 0), Qt.Key.Key_Right: (0.02, 0), Qt.Key.Key_Up: (0, 0.02), Qt.Key.Key_Down: (0, -0.02)}
        if event.key() in step:
            x, y = step[event.key()]
            self._put(self.value[0] + x, self.value[1] + y)
        else:
            event.ignore()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        middle, circle = QPointF(48, 48), QRectF(6, 6, 84, 84)
        hues = QConicalGradient(middle, 0)
        for i in range(13):
            hues.setColorAt(i / 12, QColor.fromHsvF(i / 12 % 1, 0.75, 0.75))
        p.setPen(QPen(QColor(theme.MARK if self.hasFocus() else "#000000"), 1.5))
        p.setBrush(hues)
        p.drawEllipse(circle)
        fade = QRadialGradient(middle, 42)
        fade.setColorAt(0, QColor(70, 70, 70, 255))
        fade.setColorAt(1, QColor(70, 70, 70, 60))
        p.setBrush(fade)
        p.drawEllipse(circle)
        p.setPen(QPen(QColor(255, 255, 255, 60), 1))
        p.drawLine(QPointF(48, 8), QPointF(48, 88))
        p.drawLine(QPointF(8, 48), QPointF(88, 48))
        spot = QPointF(48 + self.value[0] * 42, 48 - self.value[1] * 42)
        p.setPen(QPen(QColor("#ffffff"), 1.5))
        p.drawLine(middle, spot)
        p.setPen(QPen(QColor("#000000"), 1))
        p.setBrush(QColor("#ffffff"))
        p.drawEllipse(spot, 5, 5)


class CurveBox(QWidget):
    """How bright each level becomes: dark to light from left to right, and from bottom to top."""
    changed = Signal(object)
    EDGE = 8

    def __init__(self, name: str, color: str):
        super().__init__()
        self.value, self.color, self.held = STRAIGHT, QColor(color), -1
        self.setFixedHeight(196)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName(name)
        self.setToolTip("Click the line to add a point and drag it. Double-click a point to remove it.")

    def set(self, value):
        self.value = value
        self.update()

    def _points(self) -> list[tuple[float, float]]:
        return list(zip(self.value[::2], self.value[1::2]))

    def _spot(self, x: float, y: float) -> QPointF:
        e = self.EDGE
        return QPointF(e + x * (self.width() - 2 * e), self.height() - e - y * (self.height() - 2 * e))

    def _level(self, at: QPointF) -> tuple[float, float]:
        e = self.EDGE
        return (min(max((at.x() - e) / (self.width() - 2 * e), 0.0), 1.0),
                min(max((self.height() - e - at.y()) / (self.height() - 2 * e), 0.0), 1.0))

    def _near(self, at: QPointF) -> int:
        far = [(self._spot(*p) - at).manhattanLength() for p in self._points()]
        return far.index(min(far)) if min(far) < 13 else -1

    def _put(self, points):
        self.changed.emit(tuple(round(n, 4) for p in points for n in p))

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return
        self.held = self._near(event.position())
        if self.held < 0:
            x, y = self._level(event.position())
            points = self._points()
            if len(points) < 16 and 0.01 < x < 0.99 and all(abs(x - p[0]) > 0.01 for p in points):
                points = sorted([*points, (x, y)])
                self.held = points.index((x, y))
                self._put(points)

    def mouseMoveEvent(self, event):
        points = self._points()
        if not event.buttons() & Qt.MouseButton.LeftButton:
            self.setCursor(Qt.CursorShape.SizeAllCursor if self._near(event.position()) >= 0 else Qt.CursorShape.CrossCursor)
        elif 0 <= self.held < len(points):
            x, y = self._level(event.position())
            low = points[self.held - 1][0] + 0.01 if self.held else 0.0
            high = points[self.held + 1][0] - 0.01 if self.held + 1 < len(points) else 1.0
            points[self.held] = min(max(x, low), high), y
            self._put(points)

    def mouseReleaseEvent(self, event):
        self.held = -1

    def mouseDoubleClickEvent(self, event):
        i, points = self._near(event.position()), self._points()
        if 0 < i < len(points) - 1:
            self.held = -1
            self._put(points[:i] + points[i + 1:])

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor("#151515"))
        p.setPen(QPen(QColor("#343434"), 1))
        for i in range(5):
            p.drawLine(self._spot(i / 4, 0), self._spot(i / 4, 1))
            p.drawLine(self._spot(0, i / 4), self._spot(1, i / 4))
        p.drawLine(self._spot(0, 0), self._spot(1, 1))
        table = curve(self.value)
        path = QPainterPath(self._spot(0, table[0]))
        for i in range(8, STEPS, 8):
            path.lineTo(self._spot(i / (STEPS - 1), table[i]))
        path.lineTo(self._spot(1, table[-1]))
        p.setPen(QPen(self.color, 2))
        p.drawPath(path)
        p.setPen(QPen(QColor("#000000"), 1))
        for i, point in enumerate(self._points()):
            p.setBrush(QColor(theme.MARK if i == self.held else "#ffffff"))
            p.drawEllipse(self._spot(*point), 4.5, 4.5)
