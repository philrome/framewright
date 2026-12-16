"""Handles over the preview: moving clips, typing text, drawing and editing masks, and choosing what to track."""
import math
from dataclasses import replace

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QPolygonF, QTransform
from PySide6.QtWidgets import QMenu, QPlainTextEdit, QWidget

from ..core import animation as A
from ..core import timeline as T
from ..core.project import Clip, Mask, Tracker
from ..media.tracking import point_area
from ..render.layout import crop_box, followed, mask_movement, mask_points, mask_shape, placement, straightened, trace
from . import theme

REACH = 9  # pixels
CIRCLE = 0.5522847498  # handle length that makes a quarter circle
HINTS = {"pen": "Click for corners, drag for curves. Click the first point to finish. Escape cancels.",
         "rect": "Drag a rectangle. Hold Shift for a square. Escape cancels.",
         "ellipse": "Drag an ellipse. Hold Shift for a circle. Escape cancels.",
         "mask": "Drag points or the whole shape. Click the outline to add a point. Delete removes it. Escape when done.",
         "pick": "Click the colour you want. Escape cancels.",
         "track point": "Click a small detail that stands out. Escape cancels.",
         "track object": "Drag a box around what you want to follow. Escape cancels.",
         "track planar": "Click the four corners of the flat surface. Escape cancels.",
         "tracker": "Drag the box or its corners if it is off, then press Continue from here. Escape when done.",
         "missing": "Not found here. Drag the box onto it, then press Continue from here."}


def length(p: QPointF) -> float:
    return math.hypot(p.x(), p.y())


def split_curve(a, b, t: float):
    """A new point at `t` between two mask points, without changing the shape. Returns all three."""
    def mid(p, q):
        return p + (q - p) * t
    p0, p1, p2, p3 = a[0], a[2], b[1], b[0]
    q0, q1, q2 = mid(p0, p1), mid(p1, p2), mid(p2, p3)
    r0, r1 = mid(q0, q1), mid(q1, q2)
    s = mid(r0, r1)
    if p0 == p1 and p2 == p3:  # a straight edge stays one
        return a, (s, s, s), b
    return (a[0], a[1], q0), (s, r0, r1), (b[0], q2, b[2])


def each_shape(value: A.Value, change) -> A.Value:
    return tuple(replace(k, value=change(k.value)) for k in value) if A.is_animated(value) else change(value)


def upright(points: list[QPointF]) -> list[QPointF]:
    """Four corners clicked in any order, clockwise from the top left."""
    middle = sum(points, QPointF()) / 4
    points = sorted(points, key=lambda p: math.atan2(p.y() - middle.y(), p.x() - middle.x()))
    first = min(range(4), key=lambda i: points[i].x() + points[i].y())
    return points[first:] + points[:first]


class _Writer(QPlainTextEdit):
    """Types text right in the picture."""
    done = Signal()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.done.emit()
        else:
            super().keyPressEvent(event)

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        if event.reason() != Qt.FocusReason.PopupFocusReason:  # its own right-click menu
            self.done.emit()


class Canvas(QWidget):
    edit = Signal(object, object, str, object)  # like Inspector.edit
    picked = Signal(QPointF)  # a click on the picture, in project pixels
    mask_drawn = Signal(object)  # Mask
    tool_changed = Signal(str)
    mask_closed = Signal()
    track_drawn = Signal(str, object)  # mode, and corners as fractions of the picture
    tracker_closed = Signal()
    color_picked = Signal(QPointF)  # where, in project pixels
    view_changed = Signal(float, QPointF)  # zoom, and pan in widget pixels

    def __init__(self, parent=None):
        super().__init__(parent)
        self.clip = None
        self.frame = 0  # of the clip
        self.size_ = (16.0, 9.0)  # of the picture at 100%, in project pixels
        self.project_size = (16, 9)
        self.mask_id = self.tracker_id = ""
        self.follow, self.mask_follows = None, {}  # movement from trackers, as in Layer: of the clip, and of each mask
        self.tool = ""
        self.zoom, self.pan = 1.0, QPointF()
        self.point = -1  # selected mask point
        self._drag = None
        self._pen = []  # points of the shape being drawn, in project pixels of the picture
        self._mouse = QPointF()
        self._guides = (False, False)
        self._count = 0
        self._pressed_body = False
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName("Picture handles")
        self.writer = _Writer(self)
        self.writer.setAccessibleName("Text in the picture")
        self.writer.setStyleSheet(f"background: rgba(0, 0, 0, 215); color: white; border: 1px solid {theme.MARK}; font-size: 15pt;")
        self.writer.hide()
        self.writer.textChanged.connect(self._typed)
        self.writer.done.connect(self._stop_writing)

    def show_clip(self, clip: Clip | None, frame: int, size, project_size, mask_id: str, tracker_id="", follow=None, mask_follows=None):
        if mask_id != self.mask_id or (clip and clip.id) != (self.clip and self.clip.id):
            self.point = -1
        if self._drag and self._drag[0] != "pan" and (clip is None or (clip.id, mask_id, tracker_id) != (
                self.clip and self.clip.id, self.mask_id, self.tracker_id)):  # what was being dragged is gone
            self._drag, self._guides, self._pressed_body = None, (False, False), False
        if clip is None and self.tool:
            self.set_tool("")
        if self.writer.isVisible() and (clip is None or clip.id != self.writer.clip_id):
            self._stop_writing()
        self.clip, self.frame, self.size_, self.project_size, self.mask_id = clip, frame, size, project_size, mask_id
        self.tracker_id, self.follow, self.mask_follows = tracker_id, follow, mask_follows or {}
        self.update()

    def set_tool(self, tool: str):
        self.tool, self._pen, self._drag = tool, [], None
        self.setCursor(Qt.CursorShape.CrossCursor if tool else Qt.CursorShape.ArrowCursor)
        if tool:
            self.setFocus()
        self.tool_changed.emit(tool)
        self.update()

    # --- geometry ----------------------------------------------------------------------------------------------------

    def _view(self) -> QTransform:
        """Project pixels to widget pixels, the same way the renderer fits the picture."""
        w, h = self.project_size
        fit = min(self.width() / w, self.height() / h) * self.zoom
        return QTransform(fit, 0, 0, fit, (self.width() - w * fit) / 2 + self.pan.x(), (self.height() - h * fit) / 2 + self.pan.y())

    def _moved(self) -> QTransform:
        """Where the clip's own position puts things, to widget pixels: the view, after what the clip follows."""
        return followed({"follow": self.follow}) * self._view()

    def _values(self) -> dict:
        return T.clip_values(self.clip, self.frame)

    def _picture(self) -> QTransform:
        """Project pixels of the picture to widget pixels."""
        return placement(self._values(), self.size_, *self.project_size) * self._moved()

    def _tracker(self) -> Tracker | None:
        return next((t for t in self.clip.trackers if t.id == self.tracker_id), None) if self.clip else None

    def _marks(self, tracker: Tracker) -> list[QPointF]:
        """The tracked corners now, in project pixels of the picture."""
        c, (w, h) = A.value_at(tracker.values["corners"], self.frame), self.size_
        return [QPointF(c[i] * w, c[i + 1] * h) for i in range(0, 8, 2)]

    def _mask(self) -> Mask | None:
        return next((m for m in self.clip.masks if m.id == self.mask_id), None) if self.clip else None

    def _mask_space(self, mask: Mask):
        """(values now, its points, transform from them to widget pixels)."""
        values = A.evaluate(mask.values, A.MASK, self.frame)
        space = mask_movement(values, self.size_) * followed({"follow": self.mask_follows.get(mask.id)}) * self._picture()
        return values, mask_points(values["path"], self.size_), space

    def mask_box(self, mask: Mask) -> QRectF:
        """What a mask covers now, in project pixels of the picture."""
        _, points, space = self._mask_space(mask)
        return (space * self._picture().inverted()[0]).map(trace(points)).boundingRect()

    def _corners(self, t: QTransform) -> list[QPointF]:
        """Of what is left of the picture after cropping."""
        values = self._values()
        box = crop_box(values, self.size_)
        t = straightened(values, self.size_).inverted()[0] * t
        return [t.map(p) for p in (box.topLeft(), box.topRight(), box.bottomRight(), box.bottomLeft())]

    def _turner(self, t: QTransform) -> QPointF:
        """Where the rotation handle is: above the top edge, whichever way that points."""
        a, b, c, _ = self._corners(t)
        out = b - c
        middle = (a + b) / 2
        spot = middle + out / max(1.0, length(out)) * 26
        inside = QRectF(self.rect()).adjusted(8, 8, -8, -8)
        return spot if inside.contains(spot) else middle - out / max(1.0, length(out)) * 26  # full frame: keep it reachable

    def _pivot(self) -> QPointF:
        v, (w, h) = self._values(), self.size_
        return (straightened(v, self.size_).inverted()[0] * self._picture()).map(QPointF(w / 2 + v["anchor_x"], h / 2 + v["anchor_y"]))

    # --- painting ----------------------------------------------------------------------------------------------------

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.clip is None:
            return
        t = self._picture()
        line, dark = QPen(QColor(theme.MARK), 1.5), QPen(QColor(0, 0, 0, 150), 3)
        if self._guides != (False, False):
            view, (w, h) = self._view(), self.project_size
            p.setPen(QPen(QColor("#ffffff"), 1, Qt.PenStyle.DashLine))
            if self._guides[0]:
                p.drawLine(view.map(QPointF(w / 2, 0)), view.map(QPointF(w / 2, h)))
            if self._guides[1]:
                p.drawLine(view.map(QPointF(0, h / 2)), view.map(QPointF(w, h / 2)))
        mask = self._mask()
        for other in self.clip.masks:
            if other is not mask and other.on and (mask or self.tool):
                _, points, space = self._mask_space(other)
                p.setPen(QPen(QColor(255, 255, 255, 130), 1, Qt.PenStyle.DashLine))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawPath(space.map(trace(points)))

        def dot(spot, size, filled, round_=False):
            p.setPen(QPen(QColor("#1b1b1b"), 1))
            p.setBrush(QColor(theme.MARK) if filled else QColor("#ffffff"))
            box = QRectF(spot.x() - size, spot.y() - size, 2 * size, 2 * size)
            p.drawEllipse(box) if round_ else p.drawRect(box)

        def stroke(path):
            p.setBrush(Qt.BrushStyle.NoBrush)
            for pen in (dark, line):
                p.setPen(pen)
                p.drawPath(path)
        if self.tool:
            if self._pen:
                path = QPainterPath(self._pen[0][0])
                for a, b in zip(self._pen, self._pen[1:]):
                    path.cubicTo(a[2], b[1], b[0])
                if not self._drag and self.tool in ("pen", "track planar"):
                    end = t.inverted()[0].map(self._mouse)
                    path.cubicTo(self._pen[-1][2], end, end)
                if self.tool not in ("pen", "track planar"):
                    path = trace(self._pen)
                stroke(t.map(path))
                if self.tool in ("pen", "track planar"):
                    self._draw_handles(p, self._pen[-1], t)
                    for i, point in enumerate(self._pen):
                        near = i == 0 and len(self._pen) > 1 and length(t.map(point[0]) - self._mouse) < REACH
                        dot(t.map(point[0]), 6 if near else 4, near or i == 0)
            self._draw_hint(p, HINTS[self.tool])
        elif mask:
            _, points, space = self._mask_space(mask)
            stroke(space.map(trace(points)))
            if 0 <= self.point < len(points):
                self._draw_handles(p, points[self.point], space)
            for i, point in enumerate(points):
                dot(space.map(point[0]), 4, i == self.point)
            if not self._drag:
                self._draw_hint(p, HINTS["mask"])
        elif tracker := self._tracker():
            keys, (w, h) = tracker.values["corners"], self.size_
            found = A.is_animated(keys) and A.key_at(keys, self.frame) is not None
            if A.is_animated(keys):
                way = QPolygonF([t.map(QPointF(sum(k.value[::2]) / 4 * w, sum(k.value[1::2]) / 4 * h)) for k in keys
                                 if 0 <= k.frame < self.clip.length])
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.setPen(QPen(QColor(255, 255, 255, 190), 1.5))
                p.drawPolyline(way)
                p.setPen(QPen(QColor(theme.MARK), 3))
                p.drawPoints(way)
            marks = [t.map(m) for m in self._marks(tracker)]
            path = QPainterPath()
            path.addPolygon(QPolygonF(marks + marks[:1]))
            if not found:
                line.setStyle(Qt.PenStyle.DashLine)
            stroke(path)
            for mark in marks if tracker.mode != "point" else [sum(marks, QPointF()) / 4]:
                dot(mark, 4, False)
            if not self._drag:
                self._draw_hint(p, HINTS["tracker" if found else "missing"])
        elif self.clip.role != "adjust":  # that has no place of its own
            corners, turner = self._corners(t), self._turner(t)
            path = QPainterPath()
            path.addPolygon(QPolygonF(corners + corners[:1]))
            stroke(path)
            stroke_ = QPainterPath((corners[0] + corners[1]) / 2)
            stroke_.lineTo(turner)
            stroke(stroke_)
            for a, b in zip(corners, corners[1:] + corners[:1]):
                dot(a, 5, False)
                dot((a + b) / 2, 3.5, False)
            dot(turner, 5, False, True)
            pivot = self._pivot()
            p.setPen(QPen(QColor(theme.MARK), 1.5))
            p.drawLine(pivot - QPointF(6, 0), pivot + QPointF(6, 0))
            p.drawLine(pivot - QPointF(0, 6), pivot + QPointF(0, 6))

    def _draw_hint(self, p: QPainter, text: str):
        wrap = Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap
        area = p.fontMetrics().boundingRect(self.rect().adjusted(24, 0, -24, 0), wrap, text).adjusted(-10, -5, 10, 5)
        area.moveBottom(self.height() - 10)
        p.setBrush(QColor(0, 0, 0, 170))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(area, 3, 3)
        p.setPen(QColor("#ffffff"))
        p.drawText(area, wrap, text)

    def _draw_handles(self, p: QPainter, point, t: QTransform):
        for handle in point[1:]:
            if handle != point[0]:
                p.setPen(QPen(QColor(theme.MARK), 1))
                p.drawLine(t.map(point[0]), t.map(handle))
                p.setBrush(QColor(theme.MARK))
                p.drawEllipse(t.map(handle), 3.5, 3.5)

    # --- finding things ----------------------------------------------------------------------------------------------

    def _hit(self, at: QPointF):
        """What is under the mouse, as (kind, detail)."""
        def near(spot):
            return length(spot - at) <= REACH
        if mask := self._mask():
            _, points, space = self._mask_space(mask)
            if 0 <= self.point < len(points):
                for side in (1, 2):
                    handle = points[self.point][side]
                    if handle != points[self.point][0] and near(space.map(handle)):
                        return "handle", (self.point, side)
            for i, point in enumerate(points):
                if near(space.map(point[0])):
                    return "point", i
            for i, (a, b) in enumerate(zip(points, points[1:] + points[:1])):
                edge = QPainterPath(space.map(a[0]))
                edge.cubicTo(space.map(a[2]), space.map(b[1]), space.map(b[0]))
                gaps = [(length(edge.pointAtPercent(n / 60) - at), edge.pointAtPercent(n / 60)) for n in range(61)]
                if min(gaps, key=lambda g: g[0])[0] <= REACH - 2:
                    t = min(range(61), key=lambda n: length(self._along(a, b, n / 60, space) - at)) / 60
                    return "edge", (i, min(max(t, 0.02), 0.98))
            return ("inside", None) if space.map(trace(points)).contains(at) else (None, None)
        if tracker := self._tracker():
            marks = [self._picture().map(m) for m in self._marks(tracker)]
            if tracker.mode != "point":
                for i, mark in enumerate(marks):
                    if near(mark):
                        return "mark", i
            return ("marks", None) if QPolygonF(marks).containsPoint(at, Qt.FillRule.OddEvenFill) else (None, None)
        if self.clip and self.clip.role != "adjust":
            t = self._picture()
            if near(self._turner(t)):
                return "turn", None
            corners = self._corners(t)
            for i, (a, b) in enumerate(zip(corners, corners[1:] + corners[:1])):
                if near(a):
                    return "corner", i
                if near((a + b) / 2):
                    return "side", i
            if QPolygonF(corners).containsPoint(at, Qt.FillRule.OddEvenFill):
                return "body", None
        return None, None

    @staticmethod
    def _along(a, b, t: float, space: QTransform) -> QPointF:
        return space.map(split_curve(a, b, t)[1][0])

    # --- mouse -------------------------------------------------------------------------------------------------------

    def mousePressEvent(self, event):
        at = self._mouse = event.position()
        self._count += 1
        if event.button() == Qt.MouseButton.MiddleButton:
            self._drag = "pan", at, QPointF(self.pan)
            return
        if event.button() != Qt.MouseButton.LeftButton:
            return
        if self.tool and self.clip:
            spot = self._picture().inverted()[0].map(at)
            if self.tool == "pick":
                self.set_tool("")
                self.color_picked.emit(self._view().inverted()[0].map(at))
                return
            if self.tool == "track point":
                self.set_tool("")
                w, h = self.size_
                self.track_drawn.emit("point", point_area(spot.x() / w, spot.y() / h, w, h))
                return
            if self.tool == "track planar":
                self._pen.append((spot, spot, spot))
                if len(self._pen) == 4:
                    self.finish()
            elif self.tool != "pen":
                self._drag = "box", spot
            elif len(self._pen) > 1 and length(self._picture().map(self._pen[0][0]) - at) < REACH:
                self._drag = ("close",)
            else:
                self._pen.append((spot, spot, spot))
                self._drag = ("new",)
            self.update()
            return
        kind, detail = self._hit(at)
        mask = self._mask()
        if mask and kind:
            if kind == "point":
                if event.modifiers() & Qt.KeyboardModifier.AltModifier:
                    self._toggle_smooth(mask, detail)
                    return
                self.point = detail
            elif kind == "edge":
                self._add_point(mask, *detail)
                self.point = detail[0] + 1
                mask, kind, detail = self._mask(), "point", self.point
            elif kind == "inside":
                self.point = -1
            self._drag = "mask", kind, detail, self._mask_space(mask), at, mask
            self.update()
        elif mask:
            self.point = -1
            self.update()
        elif kind in ("mark", "marks"):
            self._drag = kind, detail, self._marks(self._tracker()), at
        elif self._tracker():
            self.tracker_closed.emit()
        elif kind:
            self._drag = kind, detail, self._values(), at, self._moved().inverted()[0].map(at), self.clip
            self._pressed_body = kind == "body"
        else:
            self.picked.emit(self._view().inverted()[0].map(at))

    def mouseMoveEvent(self, event):
        at = self._mouse = event.position()
        drag = self._drag
        if not drag:
            self._hover(at)
        elif drag[0] == "pan":
            self._set_view(self.zoom, drag[2] + at - drag[1])
        elif drag[0] == "new":
            point = self._pen[-1][0]
            out = self._picture().inverted()[0].map(at)
            far = length(self._picture().map(point) - at) > 4
            self._pen[-1] = (point, point * 2 - out, out) if far else (point, point, point)
            self.update()
        elif drag[0] == "close":  # dragging the last click shapes the first point too
            point = self._pen[0][0]
            out = self._picture().inverted()[0].map(at)
            if length(self._picture().map(point) - at) > 4:
                self._pen[0] = (point, point * 2 - out, out)
            self.update()
        elif drag[0] == "box":
            self._shape_box(drag[1], self._picture().inverted()[0].map(at), event.modifiers())
        elif drag[0] == "mask":
            self._drag_mask(drag, at, event.modifiers())
        elif drag[0] in ("mark", "marks"):
            self._drag_marks(drag, at)
        elif (at - drag[3]).manhattanLength() >= 3 or not self._pressed_body:
            self._pressed_body = False
            self._drag_clip(drag, at, event.modifiers())

    def mouseReleaseEvent(self, event):
        drag, self._drag = self._drag, None
        self._guides = False, False
        if drag and drag[0] == "close":
            self.finish()
        elif drag and drag[0] == "box" and self._pen:
            self.finish()
        elif drag and drag[0] == "body" and self._pressed_body:  # a click without moving: perhaps another clip is on top
            self.picked.emit(self._view().inverted()[0].map(event.position()))
        self.update()

    def mouseDoubleClickEvent(self, event):
        mask = self._mask()
        kind, detail = self._hit(event.position())
        if not self.tool and mask and kind == "point":
            self._toggle_smooth(mask, detail)
        elif not self.tool and kind == "body" and self.clip.role == "text":
            self.write()
        else:
            self.mousePressEvent(event)

    def _hover(self, at: QPointF):
        if self.tool:
            self.update()
            return
        kind, _ = self._hit(at)
        self.setCursor({"point": Qt.CursorShape.PointingHandCursor, "handle": Qt.CursorShape.PointingHandCursor,
                        "edge": Qt.CursorShape.CrossCursor, "inside": Qt.CursorShape.SizeAllCursor,
                        "body": Qt.CursorShape.SizeAllCursor, "turn": Qt.CursorShape.PointingHandCursor,
                        "mark": Qt.CursorShape.PointingHandCursor, "marks": Qt.CursorShape.SizeAllCursor,
                        "corner": Qt.CursorShape.SizeFDiagCursor, "side": Qt.CursorShape.SizeHorCursor
                        }.get(kind, Qt.CursorShape.ArrowCursor))
        self.setToolTip({"edge": "Click to add a point", "point": "Drag to move. Double-click for curve or corner.",
                         "turn": "Rotate. Hold Shift for steps of 15°."}.get(kind, "Double-click to type" if kind == "body" and
                                                                             self.clip.role == "text" else ""))

    # --- typing ------------------------------------------------------------------------------------------------------

    def write(self):
        """Edit the text clip right where it is."""
        box = QPolygonF(self._corners(self._picture())).boundingRect().toRect()
        box.setSize(box.size().expandedTo(QSize(240, 60)))
        box.moveCenter(QPolygonF(self._corners(self._picture())).boundingRect().center().toPoint())
        self.writer.clip_id = self.clip.id
        self.writer.blockSignals(True)
        self.writer.setPlainText(self.clip.text.content)
        self.writer.blockSignals(False)
        self.writer.setGeometry(box.intersected(self.rect().adjusted(6, 6, -6, -6)))
        self.writer.show()
        self.writer.selectAll()
        self.writer.setFocus()
        self._count += 1

    def _typed(self):
        new = self.writer.toPlainText()
        self.edit.emit([self.writer.clip_id], lambda c: replace(c, text=replace(
            c.text, content=new, words=c.text.words if len(new.split()) == len(c.text.words) else ())), "Text", ("text", self._count))

    def _stop_writing(self):
        if self.writer.isVisible():
            self.writer.hide()
            self.setFocus()

    # --- changing the clip -------------------------------------------------------------------------------------------

    def _set(self, owner, values: dict, label: str, part: str):
        n = self.frame

        def fix(clip):
            for name, value in values.items():
                old = T.settings(clip, owner).get(name, (A.MASK if owner else A.CLIP)[name].default)
                clip = T.with_setting(clip, owner, name, A.put(old, n, value))
            return clip
        self.edit.emit([self.clip.id], fix, label, ("canvas", self._count, part))

    def _drag_clip(self, drag, at: QPointF, keys):
        kind, detail, start, _, from_, _ = drag
        now = self._moved().inverted()[0].map(at)
        if kind == "body":
            x, y = start["x"] + now.x() - from_.x(), start["y"] + now.y() - from_.y()
            if keys & Qt.KeyboardModifier.ShiftModifier:
                x, y = (x, start["y"]) if abs(now.x() - from_.x()) > abs(now.y() - from_.y()) else (start["x"], y)
            near = REACH / self._view().m11()
            self._guides = abs(x) < near, abs(y) < near  # settle in the middle
            self._set(None, {"x": 0.0 if self._guides[0] else round(x, 1), "y": 0.0 if self._guides[1] else round(y, 1)},
                      "Move picture", kind)
            return
        pivot = self._moved().inverted()[0].map(self._pivot())
        a, b = from_ - pivot, now - pivot
        if kind == "turn":
            angle = start["rotation"] + (math.degrees(math.atan2(b.y(), b.x()) - math.atan2(a.y(), a.x())) + 180) % 360 - 180
            step = 15 if keys & Qt.KeyboardModifier.ShiftModifier else 0
            self._set(None, {"rotation": float(round(angle / step) * step) if step else round(angle, 1)}, "Rotate picture", kind)
        elif kind == "corner":
            self._set(None, {"scale": round(min(5000.0, start["scale"] * length(b) / max(1.0, length(a))), 1)}, "Scale picture", kind)
        else:
            back = QTransform().rotate(-start["rotation"])
            a, b = back.map(a), back.map(b)
            name = "height" if detail % 2 == 0 else "width"
            was, is_ = (a.y(), b.y()) if name == "height" else (a.x(), b.x())
            if abs(was) > 1:
                self._set(None, {name: round(min(max(-1000.0, start[name] * is_ / was), 1000.0), 1)}, "Stretch picture", kind)

    def _drag_marks(self, drag, at: QPointF):
        kind, detail, marks, start = drag
        back, (w, h) = self._picture().inverted()[0], self.size_
        by = back.map(at) - back.map(start)
        marks = [m + by if kind == "marks" or i == detail else m for i, m in enumerate(marks)]
        corners, owner, n = tuple(v for m in marks for v in (m.x() / w, m.y() / h)), self.tracker_id, self.frame

        def fix(clip):
            return T.with_setting(clip, owner, "corners", A.put(T.settings(clip, owner)["corners"], n, corners))
        self.edit.emit([self.clip.id], fix, "Correct tracking", ("canvas", self._count, "marks"))

    def _drag_mask(self, drag, at: QPointF, keys):
        _, kind, detail, (values, points, space), start, mask = drag
        back = space.inverted()[0]
        by = back.map(at) - back.map(start)
        if kind == "inside":
            layer = (followed({"follow": self.mask_follows.get(mask.id)}) * self._picture()).inverted()[0]
            by = layer.map(at) - layer.map(start)
            self._set(mask.id, {"x": values["x"] + by.x(), "y": values["y"] + by.y()}, "Move mask", kind)
            return
        points = list(points)
        if kind == "point":
            points[detail] = tuple(p + by for p in points[detail])
        else:
            i, side = detail
            point = list(points[i])
            point[side] = point[side] + by
            other = point[3 - side]
            if not keys & Qt.KeyboardModifier.AltModifier and other != point[0]:  # keep it smooth: the two stay in line
                out = point[0] - point[side]
                point[3 - side] = point[0] + out / max(1e-6, length(out)) * length(other - point[0])
            points[i] = tuple(point)
        self._put_shape(mask, values, points, "Edit mask")

    def _put_shape(self, mask: Mask, before: dict, points, label: str):
        after = {**before, "path": mask_shape(points, self.size_)}
        changes = {"path": after["path"]}
        if before["scale"] != 100 or before["rotation"]:
            # The mask turns about its middle, which has just moved. Keep the other points where they are on screen.
            shift = mask_movement(before, self.size_).map(QPointF()) - mask_movement(after, self.size_).map(QPointF())
            changes.update(x=before["x"] + shift.x(), y=before["y"] + shift.y())
        self._set(mask.id, changes, label, "shape")

    def _each(self, mask: Mask, change, label: str):
        """Change the points of every key of the shape, so it can still move between them."""
        size = self.size_

        def fix(clip):
            path = T.settings(clip, mask.id)["path"]
            return T.with_setting(clip, mask.id, "path", each_shape(path, lambda s: mask_shape(change(mask_points(s, size)), size)))
        self.edit.emit([self.clip.id], fix, label, None)

    def _add_point(self, mask: Mask, i: int, t: float):
        def change(points):
            j = (i + 1) % len(points)
            a, new, b = split_curve(points[i], points[j], t)
            points = list(points)
            points[i], points[j] = a, b
            return points[:i + 1] + [new] + points[i + 1:]
        self._each(mask, change, "Add mask point")

    def _remove_point(self, mask: Mask, i: int):
        if len(self._mask_space(mask)[1]) > 2:
            self.point = -1
            self._each(mask, lambda points: points[:i] + points[i + 1:], "Delete mask point")

    def _toggle_smooth(self, mask: Mask, i: int):
        self.point = i

        def change(points):
            p, b, a = points[i]
            before, after = points[i - 1][0], points[(i + 1) % len(points)][0]
            if b != p or a != p:
                new = p, p, p
            else:
                along = (after - before) / max(1e-6, length(after - before))
                new = p, p - along * length(p - before) / 3, p + along * length(after - p) / 3
            return [new if n == i else point for n, point in enumerate(points)]
        self._each(mask, change, "Curve or corner")

    def contextMenuEvent(self, event):
        mask = self._mask()
        kind, detail = self._hit(QPointF(event.pos()))
        if self.tool or not mask or kind not in ("point", "edge"):
            return
        menu = QMenu(self)
        if kind == "point":
            menu.addAction("Curve or corner", lambda: self._toggle_smooth(mask, detail))
            menu.addAction("Delete point", lambda: self._remove_point(mask, detail)).setEnabled(len(self._mask_space(mask)[1]) > 2)
        else:
            menu.addAction("Add point", lambda: self._add_point(mask, *detail))
        menu.exec(event.globalPos())

    # --- drawing new masks -------------------------------------------------------------------------------------------

    def _shape_box(self, a: QPointF, b: QPointF, keys):
        size = b - a
        if keys & Qt.KeyboardModifier.ShiftModifier:
            side = max(abs(size.x()), abs(size.y()))
            size = QPointF(math.copysign(side, size.x()), math.copysign(side, size.y()))
        box = QRectF(a, a + size).normalized()
        if box.width() < 2 or box.height() < 2:
            self._pen = []
        elif self.tool in ("rect", "track object"):
            self._pen = [(p, p, p) for p in (box.topLeft(), box.topRight(), box.bottomRight(), box.bottomLeft())]
        else:
            c, x, y = box.center(), QPointF(box.width() / 2, 0), QPointF(0, box.height() / 2)
            self._pen = [(c + p, c + p - d * CIRCLE, c + p + d * CIRCLE) for p, d in ((-y, x), (x, y), (y, -x), (-x, -y))]
        self.update()

    def finish(self):
        """Turn what has been drawn into a mask, or begin to track it."""
        if self.tool.startswith("track"):
            mode, (w, h) = self.tool.split()[1], self.size_
            corners = upright([point for point, _, _ in self._pen])
            self.set_tool("")
            self.track_drawn.emit(mode, tuple(v for p in corners for v in (p.x() / w, p.y() / h)))
        elif len(self._pen) >= 2:
            names = {m.name for m in self.clip.masks}
            kind = {"pen": "Mask", "rect": "Rectangle", "ellipse": "Ellipse"}[self.tool]
            name = next(n for n in (f"{kind} {i}" for i in range(1, 1000)) if n not in names)
            drawn = Mask({"path": mask_shape(self._pen, self.size_)}, name)
            self.set_tool("")
            self.mask_drawn.emit(drawn)

    def keyPressEvent(self, event):
        key, mask = event.key(), self._mask()
        if self.tool and key == Qt.Key.Key_Escape:
            self.set_tool("")
        elif self.tool == "pen" and key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.finish()
        elif self.tool == "pen" and key == Qt.Key.Key_Backspace and self._pen:
            self._pen.pop()
            self.update()
        elif mask and self.point >= 0 and key in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self._remove_point(mask, self.point)
        elif mask and key == Qt.Key.Key_Escape:
            self.mask_closed.emit()
        elif self._tracker() and key == Qt.Key.Key_Escape:
            self.tracker_closed.emit()
        else:
            event.ignore()

    # --- magnifying --------------------------------------------------------------------------------------------------

    def _set_view(self, zoom: float, pan: QPointF):
        self.zoom, self.pan = zoom, pan if zoom != 1 else QPointF()
        self.view_changed.emit(self.zoom, self.pan)
        self.update()

    def wheelEvent(self, event):
        old = self._view().inverted()[0].map(event.position())
        self.zoom = min(max(1.0, self.zoom * 1.0015 ** event.angleDelta().y()), 16.0)
        self._set_view(self.zoom, self.pan + event.position() - self._view().map(old))

    def reset_view(self):
        self._set_view(1.0, QPointF())
