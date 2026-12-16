"""The crop window: choose the part of a clip to keep, its shape, and straighten it."""
import math
from dataclasses import replace

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen, QTransform
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QHBoxLayout, QLabel, QPushButton, QSlider, QVBoxLayout,
                               QWidget)

from ..core import animation as A
from ..core.project import Clip
from ..core.timebase import timecode
from . import theme

REACH = 12  # pixels
SIDES = ("left", "right", "top", "bottom")
RATIOS = (("16:9  YouTube", 16 / 9), ("9:16  TikTok, Reels, Shorts", 9 / 16), ("1:1  Square", 1.0), ("4:5  Instagram post", 4 / 5), ("4:3", 4 / 3), ("3:4", 3 / 4),
          ("2:1", 2.0), ("2.35:1  Cinema", 2.35), ("1.85:1  Cinema", 1.85))


def cropped(clip: Clip, frame: int, size: tuple[float, float], canvas: tuple[int, int], sides: dict[str, float]) -> Clip:
    """Crop a clip, then make what is left fill the frame again as the whole picture did.

    `sides` has "tilt" and the four sides in percent. If any of them is animated, only keys at `frame` are set.
    """
    old = {n: clip.values.get(n, 0.0) for n in (*SIDES, "tilt")}
    if any(A.is_animated(v) for v in old.values()):
        return replace(clip, values={**clip.values, **{n: A.put(old[n], frame, v) for n, v in sides.items()}})

    def part(v):
        w, h = (100 - v["left"] - v["right"]) / 100 * size[0], (100 - v["top"] - v["bottom"]) / 100 * size[1]
        centre = (v["left"] - v["right"]) / 200 * size[0], (v["top"] - v["bottom"]) / 200 * size[1]
        return min(canvas[0] / max(w, 1e-3), canvas[1] / max(h, 1e-3)), centre
    (before, a), (after, b) = part(old), part(sides)
    values = {**clip.values, **sides}

    def change(name, by):
        value = clip.values.get(name, A.CLIP[name].default)
        low, high = A.CLIP[name].low, A.CLIP[name].high

        def one(v):
            return round(min(max(by(v), low), high), 3)
        values[name] = tuple(replace(k, value=one(k.value)) for k in value) if A.is_animated(value) else one(value)
    change("scale", lambda v: v * after / before)
    for name, step in (("x", b[0] - a[0]), ("y", b[1] - a[1])):  # the clip now turns and scales about the middle of what is left
        change(f"anchor_{name}", lambda v, step=step: v + step)
        change(name, lambda v, step=step: v - step)
    return replace(clip, values={n: v for n, v in values.items() if v != A.CLIP[n].default})


class CropView(QWidget):
    """The picture with a box to drag. Lengths are in pixels of the picture."""
    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.image = QImage()
        self.full = 16.0, 9.0
        self.centre, self.size_ = QPointF(8, 4.5), (16.0, 9.0)  # the centre is a place in the picture
        self.tilt = 0.0
        self.ratio = None  # width / height, or None for any
        self._drag = None
        self.setMinimumSize(560, 340)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName("Crop box")
        self.setAccessibleDescription("Arrow keys move the box. Plus and minus change its size.")

    # --- geometry ----------------------------------------------------------------------------------------------------

    def _turn(self) -> QTransform:
        """From the picture to the picture as it lies straightened, about its middle."""
        m = QPointF(self.full[0] / 2, self.full[1] / 2)
        return QTransform().translate(m.x(), m.y()).rotate(self.tilt).translate(-m.x(), -m.y())

    def _view(self) -> QTransform:
        w, h = self.full
        a = math.radians(abs(self.tilt))
        wide, high = w * math.cos(a) + h * math.sin(a), h * math.cos(a) + w * math.sin(a)
        s = min((self.width() - 32) / wide, (self.height() - 32) / high)
        return QTransform().translate(self.width() / 2, self.height() / 2).scale(s, s).translate(-w / 2, -h / 2)

    def box(self) -> QRectF:
        """On the straightened picture."""
        c, (w, h) = self._turn().map(self.centre), self.size_
        return QRectF(c.x() - w / 2, c.y() - h / 2, w, h)

    def _fits(self, box: QRectF) -> bool:
        """Whether only picture is inside, and the sides can be stored as percentages."""
        back, (w, h) = self._turn().inverted()[0], self.full
        c, e = back.map(box.center()), 1e-6 * max(w, h)
        flat = QRectF(c.x() - box.width() / 2, c.y() - box.height() / 2, box.width(), box.height())
        corners = [back.map(p) for p in (box.topLeft(), box.topRight(), box.bottomLeft(), box.bottomRight())]
        return all(-e <= p.x() <= w + e and -e <= p.y() <= h + e for p in (*corners, flat.topLeft(), flat.bottomRight()))

    def _use(self, box: QRectF):
        self.centre, self.size_ = self._turn().inverted()[0].map(box.center()), (box.width(), box.height())
        self.update()
        self.changed.emit()

    def _towards(self, start: QRectF, end: QRectF):
        """Go from one box towards another, as far as the picture allows."""
        low, high = 0.0, 1.0

        def mix(f):
            return QRectF(*(p + (q - p) * f for p, q in zip(start.getRect(), end.getRect())))
        if not self._fits(end):
            for _ in range(24):
                middle = (low + high) / 2
                low, high = (middle, high) if self._fits(mix(middle)) else (low, middle)
            end = mix(low)
        self._use(end)

    def _grown(self, centre: QPointF, width: float, height: float):
        """The largest box of this shape, at most this size, around a place on the straightened picture."""
        self._towards(QRectF(centre, centre), QRectF(centre.x() - width / 2, centre.y() - height / 2, width, height))

    # --- changes -----------------------------------------------------------------------------------------------------

    def set_tilt(self, tilt: float):
        self.tilt = tilt
        box = self.box()
        self._grown(box.center(), self.wanted[0], self.wanted[1])

    def set_ratio(self, ratio: float | None):
        self.ratio = ratio
        if ratio:
            w, h = self.full
            width = min(w, h * ratio)
            self._grown(QPointF(w / 2, h / 2), width, width / ratio)
            self.wanted = self.size_
        self.setFocus()

    def set_all(self, centre: QPointF, size: tuple[float, float], tilt: float):
        self.centre, self.size_, self.tilt, self.wanted = centre, size, tilt, size
        self.update()
        self.changed.emit()

    def sides(self) -> dict[str, float]:
        (w, h), (bw, bh), c = self.full, self.size_, self.centre
        values = {"left": (c.x() - bw / 2) / w, "right": 1 - (c.x() + bw / 2) / w, "top": (c.y() - bh / 2) / h, "bottom": 1 - (c.y() + bh / 2) / h}
        return {**{n: round(min(max(v * 100, 0.0), 100.0), 4) for n, v in values.items()}, "tilt": round(self.tilt, 2)}

    def keyPressEvent(self, event):
        step = max(self.full) / 100
        move = {Qt.Key.Key_Left: (-step, 0), Qt.Key.Key_Right: (step, 0), Qt.Key.Key_Up: (0, -step), Qt.Key.Key_Down: (0, step)}.get(event.key())
        box = self.box()
        if move:
            self._towards(box, box.translated(*move))
        elif event.key() in (Qt.Key.Key_Plus, Qt.Key.Key_Equal, Qt.Key.Key_Minus):
            f = 1 / 1.05 if event.key() == Qt.Key.Key_Minus else 1.05
            end = QRectF(0, 0, max(8.0, box.width() * f), max(8.0, box.height() * f))
            end.moveCenter(box.center())
            self._towards(box, end)
            self.wanted = self.size_
        else:
            event.ignore()

    def _hit(self, at: QPointF):
        """(horizontal, vertical) side under the mouse, each -1, 0 or 1. (0, 0) is inside, None is elsewhere."""
        box = self._view().mapRect(self.box())
        if not box.adjusted(-REACH, -REACH, REACH, REACH).contains(at):
            return None
        x = -1 if abs(at.x() - box.left()) <= REACH else 1 if abs(at.x() - box.right()) <= REACH else 0
        y = -1 if abs(at.y() - box.top()) <= REACH else 1 if abs(at.y() - box.bottom()) <= REACH else 0
        return x, y

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and (hit := self._hit(event.position())):
            self._drag = hit, self._view().inverted()[0].map(event.position()), self.box()

    def mouseMoveEvent(self, event):
        if not self._drag:
            hit = self._hit(event.position())
            shape = {None: Qt.CursorShape.ArrowCursor, (0, 0): Qt.CursorShape.SizeAllCursor}.get(hit) if hit in (None, (0, 0)) else (
                Qt.CursorShape.SizeHorCursor if hit[1] == 0 else Qt.CursorShape.SizeVerCursor if hit[0] == 0 else
                Qt.CursorShape.SizeFDiagCursor if hit[0] == hit[1] else Qt.CursorShape.SizeBDiagCursor)
            self.setCursor(shape)
            return
        (x, y), start, box = self._drag
        by = self._view().inverted()[0].map(event.position()) - start
        if (x, y) == (0, 0):  # along each edge separately, so it slides along the border of the picture
            self._towards(box, box.translated(by.x(), 0))
            self._towards(self.box(), self.box().translated(0, by.y()))
            return
        least = max(self.full) * 0.02
        w, h = max(least, box.width() + x * by.x()), max(least, box.height() + y * by.y())
        if self.ratio:
            w = h * self.ratio if x == 0 else w if y == 0 else max(w, h * self.ratio)
            h = w / self.ratio
        left = box.left() if x > 0 else box.right() - w if x < 0 else box.center().x() - w / 2
        top = box.top() if y > 0 else box.bottom() - h if y < 0 else box.center().y() - h / 2
        self._towards(box, QRectF(left, top, w, h))
        self.wanted = self.size_

    def mouseReleaseEvent(self, _):
        self._drag = None

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        p.fillRect(self.rect(), QColor(theme.SURROUND))
        view = self._view()
        p.setTransform(self._turn() * view)
        p.drawImage(QRectF(0, 0, *self.full), self.image)
        p.resetTransform()
        box = view.mapRect(self.box())
        outside = QPainterPath()
        outside.addRect(QRectF(self.rect()))
        outside.addRect(box)
        p.fillPath(outside, QColor(0, 0, 0, 165))
        p.setPen(QPen(QColor(255, 255, 255, 110), 1))
        for f in (1 / 3, 2 / 3):
            p.drawLine(QPointF(box.left() + box.width() * f, box.top()), QPointF(box.left() + box.width() * f, box.bottom()))
            p.drawLine(QPointF(box.left(), box.top() + box.height() * f), QPointF(box.right(), box.top() + box.height() * f))
        p.setPen(QPen(QColor(theme.MARK if self.hasFocus() else "#ffffff"), 1.5))
        p.drawRect(box)
        p.setPen(QPen(QColor("#ffffff"), 4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
        far = min(18.0, box.width() / 3, box.height() / 3)
        for x, dx in ((box.left(), far), (box.right(), -far)):
            for y, dy in ((box.top(), far), (box.bottom(), -far)):
                p.drawLine(QPointF(x, y), QPointF(x + dx, y))
                p.drawLine(QPointF(x, y), QPointF(x, y + dy))
        for a, b in ((QPointF(box.center().x(), box.top()), (far / 2, 0)), (QPointF(box.center().x(), box.bottom()), (far / 2, 0)),
                     (QPointF(box.left(), box.center().y()), (0, far / 2)), (QPointF(box.right(), box.center().y()), (0, far / 2))):
            p.drawLine(a - QPointF(*b), a + QPointF(*b))


class CropDialog(QDialog):
    def __init__(self, clip: Clip, frame: int, size: tuple[int, int], project, read, parent=None):
        """`size` is that of the source in pixels. `read(frame)` gives the whole picture at a frame of the clip."""
        super().__init__(parent, windowTitle="Crop")
        self.read, self.project = read, project
        self.view = CropView()
        self.view.full = float(size[0]), float(size[1])
        self.ratio = QComboBox(accessibleName="Shape")
        self.ratio.addItem("Free", None)
        self.ratio.addItem("Original", size[0] / size[1])
        self.ratio.addItem("Same as the project", project.width / project.height)
        for label, ratio in RATIOS:
            self.ratio.addItem(label, ratio)
        self.tilt = QSlider(Qt.Orientation.Horizontal, minimum=-450, maximum=450, accessibleName="Straighten")
        self.degrees = QDoubleSpinBox(minimum=-45, maximum=45, singleStep=0.5, decimals=1, suffix="°", accessibleName="Straighten, in degrees")
        self.place = QSlider(Qt.Orientation.Horizontal, minimum=0, maximum=max(0, clip.length - 1), value=frame, accessibleName="Moment in the clip")
        self.place.setVisible(clip.length > 1)
        self.time, self.result = QLabel(), QLabel()
        self.result.setProperty("role", "dim")
        reset = QPushButton("Reset", autoDefault=False)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel, self)
        apply = buttons.addButton("Apply crop", QDialogButtonBox.ButtonRole.AcceptRole)
        apply.setDefault(True)

        moment = QHBoxLayout()
        moment.addWidget(self.place, 1)
        moment.addWidget(self.time)
        tools = QHBoxLayout()
        for widget in (QLabel("Shape"), self.ratio, QLabel("   Straighten")):
            tools.addWidget(widget)
        tools.addWidget(self.tilt, 1)
        tools.addWidget(self.degrees)
        tools.addWidget(reset)
        end = QHBoxLayout()
        end.addWidget(self.result, 1)
        end.addWidget(buttons)
        layout = QVBoxLayout(self)
        layout.addWidget(self.view, 1)
        for row in (moment, tools, end):
            layout.addLayout(row)
        self.resize(860, 640)

        self.view.changed.connect(self._describe)
        self.ratio.currentIndexChanged.connect(lambda: self.view.set_ratio(self.ratio.currentData()))
        self.tilt.valueChanged.connect(lambda v: self.degrees.setValue(v / 10))
        self.degrees.valueChanged.connect(self._straighten)
        self.place.valueChanged.connect(self._show)
        reset.clicked.connect(self._reset)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        v = {n: A.value_at(clip.values.get(n, 0.0), frame) for n in (*SIDES, "tilt")}
        w, h = self.view.full
        centre = QPointF((100 + v["left"] - v["right"]) / 200 * w, (100 + v["top"] - v["bottom"]) / 200 * h)
        box = max(w * 0.02, (100 - v["left"] - v["right"]) / 100 * w), max(h * 0.02, (100 - v["top"] - v["bottom"]) / 100 * h)
        self.view.set_all(centre, box, v["tilt"])
        if not self.view._fits(self.view.box()):  # numbers typed in Details can leave empty corners
            self.view._grown(self.view.box().center(), *box)
        self.degrees.blockSignals(True)
        self.degrees.setValue(v["tilt"])
        self.degrees.blockSignals(False)
        self._set_slider(v["tilt"])
        self._show(frame)
        self.view.setFocus()

    def _set_slider(self, degrees: float):
        self.tilt.blockSignals(True)
        self.tilt.setValue(round(degrees * 10))
        self.tilt.blockSignals(False)

    def _straighten(self, degrees: float):
        self._set_slider(degrees)
        self.view.set_tilt(degrees)

    def _reset(self):
        self.ratio.setCurrentIndex(0)
        self.degrees.setValue(0)
        w, h = self.view.full
        self.view.set_all(QPointF(w / 2, h / 2), (w, h), 0.0)

    def _show(self, frame: int):
        self.view.image = self.read(frame)
        self.time.setText(timecode(frame, self.project.rate))
        self.view.update()

    def _describe(self):
        w, h = self.view.size_
        self.result.setText(f"Keeps {round(w)} × {round(h)} of {round(self.view.full[0])} × {round(self.view.full[1])} pixels")
