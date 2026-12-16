"""The keyframe editor: the curve of one animated setting, with keys and Bezier handles to drag."""
from dataclasses import replace

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import QHBoxLayout, QLabel, QListWidget, QToolButton, QVBoxLayout, QWidget

from ..core import animation as A
from ..core import timeline as T
from ..core.project import Clip
from ..render import effects as E
from ..render.sound import SOUNDS
from . import theme
from .inspector import Inspector, can_paste, paste_keys

LEFT, TOP, RIGHT, BOTTOM = 56, 24, 16, 14  # margins around the plot
REACH = 8  # pixels
STRAIGHT = (1 / 3, 1 / 3, 2 / 3, 2 / 3)  # the same line as LINEAR, with handles clear of the keys


def animated_settings(clip: Clip) -> list[tuple[str, str, str | None, str, A.Param]]:
    """(clip id, label, owner, name, param) of everything that moves in a clip."""
    owners, kinds = [("", None, A.CLIP)], {**E.EFFECTS, **SOUNDS}
    if clip.text:
        owners.append(("Text: ", "text", A.TEXT))
    owners += [(kinds[e.kind].label + ": ", e.id, kinds[e.kind].params) for e in clip.effects if e.kind in kinds]
    owners += [(m.name + ": ", m.id, A.MASK) for m in clip.masks]
    return [(clip.id, prefix + p.label, owner, name, p) for prefix, owner, params in owners for name, p in params.items()
            if A.is_animated(T.settings(clip, owner).get(name))]


class Plot(QWidget):
    edit = Signal(object, str, object)  # function from value to value, undo label, merge key
    seek = Signal(int)  # frame of the clip

    def __init__(self, parent=None):
        super().__init__(parent)
        self.clip = self.param = None
        self.value = ()
        self.playhead = 0
        self.chosen = set()  # frames of selected keys
        self.span = None  # (first, last) frame in view, or None for the whole clip
        self._drag = None
        self._count = 0
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName("Keyframe graph")
        self.setMinimumSize(200, 90)

    def show_value(self, clip: Clip | None, param: A.Param | None, value, playhead: int):
        self.clip, self.param, self.value, self.playhead = clip, param, value, playhead
        self.chosen &= {k.frame for k in value}
        if not self._drag:
            self._range()
        self.update()

    @property
    def flat(self) -> bool:
        """Colours and shapes have no single height, so only their timing is drawn."""
        return isinstance(self.value[0].value, tuple)

    def _range(self):
        """Fix the height scale, so it does not jump during a drag."""
        if not self.value or self.flat:
            self.low, self.high = 0.0, 1.0
            return
        levels = [A.value_at(self.value, k.frame + (b.frame - k.frame) * i / 12)
                  for k, b in zip(self.value, self.value[1:]) for i in range(12)] + [self.value[-1].value]
        room = max((max(levels) - min(levels)) * 0.15, abs(levels[0]) * 0.05, 1.0)
        self.low, self.high = min(levels) - room, max(levels) + room

    # --- geometry ----------------------------------------------------------------------------------------------------

    def _view(self):
        return self.span or (0, max(1, self.clip.length - 1))

    def _x(self, frame: float) -> float:
        a, b = self._view()
        return LEFT + (frame - a) / (b - a) * (self.width() - LEFT - RIGHT)

    def _y(self, level: float) -> float:
        return self.height() - BOTTOM - (level - self.low) / (self.high - self.low) * (self.height() - TOP - BOTTOM)

    def _frame(self, x: float) -> float:
        a, b = self._view()
        return a + (x - LEFT) / max(1, self.width() - LEFT - RIGHT) * (b - a)

    def _level(self, y: float) -> float:
        return self.low + (self.height() - BOTTOM - y) / max(1, self.height() - TOP - BOTTOM) * (self.high - self.low)

    def _spot(self, key: A.Key) -> QPointF:
        return QPointF(self._x(key.frame), self._y(0.5 if self.flat else key.value))

    def _handles(self):
        """(key index the curve belongs to, which end, position) beside selected keys."""
        for i, (a, b) in enumerate(zip(self.value, self.value[1:])):
            if a.curve and not self.flat:
                for end, key in ((0, a), (1, b)):
                    if key.frame in self.chosen:
                        x, y = (STRAIGHT if a.curve == A.LINEAR else a.curve)[end * 2:end * 2 + 2]
                        yield i, end, QPointF(self._x(a.frame + (b.frame - a.frame) * x), self._y(a.value + (b.value - a.value) * y))

    # --- painting ----------------------------------------------------------------------------------------------------

    def paintEvent(self, _):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#171717"))
        if not self.value:
            p.setPen(QColor(theme.DIM))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                       "Select a clip with keyframes. Add some with the diamonds in Details." if self.clip is None or
                       self.param is None else "")
            return
        p.setFont(QFont(theme.NUMBERS, 8))
        right = self.width() - RIGHT
        first, last = self._x(0), self._x(self.clip.length - 1)
        p.fillRect(QRectF(max(LEFT, first), TOP - 6, min(right, last) - max(LEFT, first), self.height()), QColor("#202020"))
        if not self.flat:
            for i in range(5):
                level = self.low + (self.high - self.low) * i / 4
                y = self._y(level)
                p.setPen(QColor("#333333"))
                p.drawLine(LEFT, int(y), right, int(y))
                p.setPen(QColor(theme.DIM))
                p.drawText(QRectF(0, y - 8, LEFT - 6, 16), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                           f"{level:.4g}")
        a, b = self._view()
        step = next(s for s in (1, 2, 5, 10, 15, 30, 60, 150, 300, 900, 1800, 9000, 10 ** 9) if (right - LEFT) / (b - a) * s >= 60)
        for frame in range(int(a // step * step), int(b) + 1, step):
            if (x := self._x(frame)) >= LEFT:
                p.setPen(QColor("#333333"))
                p.drawLine(int(x), TOP - 6, int(x), self.height())
                p.setPen(QColor(theme.DIM))
                p.drawText(QPointF(x + 3, 12), str(frame))
        p.setClipRect(QRectF(LEFT - 8, 0, right - LEFT + 16, self.height()))
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor(theme.TEXT), 1.5))
        spots = [self._spot(k) for k in self.value]
        path = QPainterPath(QPointF(min(LEFT - 8.0, spots[0].x()), spots[0].y()))
        path.lineTo(spots[0])
        for i, (k, n) in enumerate(zip(self.value, self.value[1:])):
            if not k.curve:
                path.lineTo(spots[i + 1].x(), spots[i].y())
                path.lineTo(spots[i + 1])
            elif self.flat:
                path.lineTo(spots[i + 1])
            else:
                d, e = spots[i], spots[i + 1] - spots[i]
                x1, y1, x2, y2 = k.curve
                path.cubicTo(d.x() + e.x() * x1, d.y() + e.y() * y1, d.x() + e.x() * x2, d.y() + e.y() * y2,
                             spots[i + 1].x(), spots[i + 1].y())
        path.lineTo(max(right + 8.0, spots[-1].x()), spots[-1].y())
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)
        for i, end, spot in self._handles():
            p.setPen(QPen(QColor(theme.MARK), 1))
            p.drawLine(spots[i + end], spot)
            p.setBrush(QColor("#171717"))
            p.drawEllipse(spot, 4, 4)
        for k, spot in zip(self.value, spots):
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(theme.MARK if k.frame in self.chosen else theme.TEXT))
            p.drawPolygon(QPolygonF([spot + QPointF(0, -6), spot + QPointF(6, 0), spot + QPointF(0, 6), spot + QPointF(-6, 0)]))
        p.fillRect(QRectF(self._x(self.playhead) - 0.5, 0, 1.5, self.height()), QColor(theme.MARK))
        if self._drag and self._drag[0] == "band":
            p.setPen(QColor(theme.TEXT))
            p.setBrush(QColor(255, 255, 255, 25))
            p.drawRect(self._drag[2])

    # --- mouse and keys ----------------------------------------------------------------------------------------------

    def _change(self, new, label: str, merge=None):
        self.edit.emit(lambda value: new, label, merge)

    def mousePressEvent(self, event):
        if not self.value or event.button() != Qt.MouseButton.LeftButton:
            return
        point = event.position()
        self._count += 1
        self._range()
        if point.y() < TOP - 6:
            self._drag = ("scrub",)
            self.seek.emit(round(self._frame(point.x())))
            return
        adding = event.modifiers() & (Qt.KeyboardModifier.ShiftModifier | Qt.KeyboardModifier.ControlModifier)
        hit = min(self.value, key=lambda k: (self._spot(k) - point).manhattanLength())
        if (self._spot(hit) - point).manhattanLength() < REACH + 2:
            if adding:
                self.chosen ^= {hit.frame}
            elif hit.frame not in self.chosen:
                self.chosen = {hit.frame}
            self._drag = "keys", self.value, set(self.chosen), point, hit
        elif handle := next((h for h in self._handles() if (h[2] - point).manhattanLength() < REACH + 2), None):
            self._drag = "handle", self.value, *handle[:2]
        else:
            self.chosen = self.chosen if adding else set()
            self._drag = "band", point, QRectF(point, point), set(self.chosen)
        self.update()

    def mouseMoveEvent(self, event):
        point, drag = event.position(), self._drag
        if not drag:
            return
        if drag[0] == "scrub":
            self.seek.emit(round(self._frame(point.x())))
        elif drag[0] == "band":
            box = QRectF(drag[1], point).normalized()
            self._drag = "band", drag[1], box, drag[3]
            self.chosen = drag[3] | {k.frame for k in self.value if box.contains(self._spot(k))}
        elif drag[0] == "handle":
            _, value, i, end = drag
            a, b = value[i], value[i + 1]
            x = min(max(0.0, (self._frame(point.x()) - a.frame) / (b.frame - a.frame)), 1.0)
            y = (self._level(point.y()) - a.value) / (b.value - a.value) if b.value != a.value else float(end)
            old = STRAIGHT if a.curve == A.LINEAR else a.curve
            curve = (x, y, *old[2:]) if end == 0 else (*old[:2], x, y)
            self._change(tuple(replace(k, curve=curve) if k is a else k for k in value), "Curve", ("curve", self._count))
        else:
            _, value, frames, start, hit = drag
            moving = [k for k in value if k.frame in frames]
            by = round(self._frame(point.x()) - self._frame(start.x()))
            up = 0 if self.flat else self._level(point.y()) - self._level(start.y())
            if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:  # one direction only
                by, up = (by, 0) if abs(point.x() - start.x()) > abs(point.y() - start.y()) else (0, up)
            elif abs(point.y() - start.y()) < 4:
                up = 0  # retiming should not nudge the value
            if self.param.low is not None and not self.flat:
                up = min(max(up, self.param.low - min(k.value for k in moving)), self.param.high - max(k.value for k in moving))
            moved = {k.frame + by: k if self.flat else replace(k, value=k.value + up) for k in moving}
            rest = {k.frame: k for k in value if k.frame not in frames}
            new = tuple(replace(k, frame=f) for f, k in sorted({**rest, **moved}.items()))
            self.chosen = set(moved)
            self._change(new, "Move keyframes", ("keys", self._count))
        self.update()

    def mouseReleaseEvent(self, _):
        self._drag = None
        if self.value:
            self._range()
        self.update()

    def mouseDoubleClickEvent(self, event):
        """Add a key on the curve."""
        if self.value and event.position().y() >= TOP - 6:
            frame = round(self._frame(event.position().x()))
            if A.key_at(self.value, frame) is None:
                self.chosen = {frame}
                self._change(A.toggle_key(self.value, frame), "Add keyframe")

    def wheelEvent(self, event):
        if not self.value:
            return
        a, b = self._view()
        if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            by = -(event.angleDelta().y() or event.angleDelta().x()) / 1200 * (b - a)
            self.span = a + by, b + by
        else:
            at, factor = self._frame(event.position().x()), 1.0015 ** -event.angleDelta().y()
            if (b - a) * factor < 5:
                return
            self.span = at - (at - a) * factor, at + (b - at) * factor
            if self.span[1] - self.span[0] >= self.clip.length * 1.5:
                self.span = None
        self.update()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self.delete()
        elif event.key() == Qt.Key.Key_A and event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.chosen = {k.frame for k in self.value}
            self.update()
        else:
            event.ignore()

    def delete(self):
        if self.chosen:
            left = tuple(k for k in self.value if k.frame not in self.chosen)
            self._change(left or self.value[0].value, "Delete keyframes")

    def set_curve(self, curve: tuple):
        chosen = self.chosen or {k.frame for k in self.value}
        self._change(tuple(replace(k, curve=curve) if k.frame in chosen else k for k in self.value), "Keyframe curve")


class Graph(QWidget):
    """The plot with its list of settings and buttons."""
    edit = Signal(object, object, str, object)  # like Inspector.edit
    seek = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.clips = []
        self.settings = []  # one for each row of the list
        self.playhead = 0
        self.list = QListWidget(accessibleName="Animated settings")
        self.list.setFixedWidth(190)
        self.plot = Plot()
        bar = QHBoxLayout()
        bar.setContentsMargins(6, 4, 6, 4)
        self.buttons = []
        for text, tip, action in (
                *((name, f"{name} from the selected keyframes", lambda c=curve: self.plot.set_curve(c))
                  for name, curve in A.CURVES.items()),
                ("Copy", "Copy the selected keyframes", self.copy), ("Paste", "Paste at the playhead", self.paste),
                ("Delete", "Delete the selected keyframes", self.plot.delete), ("Show all", "Show the whole clip", self._fit)):
            b = QToolButton(text=text, toolTip=tip, autoRaise=True)
            b.clicked.connect(lambda _=False, a=action: a())
            self.buttons.append(b)
            bar.addWidget(b)
            if text in ("Hold", "Delete"):
                bar.addSpacing(14)
        bar.addStretch(1)
        hint = QLabel("Double-click the curve to add a keyframe")
        hint.setProperty("role", "dim")
        bar.addWidget(hint)
        right = QVBoxLayout()
        right.setSpacing(0)
        right.addLayout(bar)
        right.addWidget(self.plot, 1)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.list)
        layout.addLayout(right, 1)
        self.list.currentItemChanged.connect(lambda *_: self._show())
        self.plot.edit.connect(self._edited)
        self.plot.seek.connect(self._seek)
        self.show_clips([], 0)

    def show_clips(self, clips: list[Clip], playhead: int):
        if {c.id for c in clips} != {c.id for c in self.clips}:
            self.plot.span, self.plot.chosen = None, set()
        chosen = self.current()
        wanted = []
        for clip in clips:
            for setting in animated_settings(clip):
                # Sound linked to a picture has the same speed, which is listed and changed once.
                if setting[2:4] != (None, "speed") or not any(w[2:4] == (None, "speed") for w in wanted):
                    wanted.append(setting)
        self.clips, self.playhead = clips, playhead
        if [w[:4] for w in wanted] != [s[:4] for s in self.settings]:
            added = [w for w in wanted if w[:4] not in [s[:4] for s in self.settings]]
            self.settings = wanted
            self.list.blockSignals(True)
            self.list.clear()
            self.list.addItems([w[1] for w in wanted])
            show = added[-1] if added else chosen
            row = next((i for i, w in enumerate(wanted) if show and w[:4] == show[:4]), 0)
            self.list.setCurrentRow(row if wanted else -1)
            self.list.blockSignals(False)
        for b in self.buttons:
            b.setEnabled(bool(wanted))
        self._show()

    def current(self):
        row = self.list.currentRow()
        return self.settings[row] if 0 <= row < len(self.settings) else None

    def clip(self) -> Clip:
        return next(c for c in self.clips if c.id == self.current()[0])

    def _show(self):
        if setting := self.current():
            clip, (_, _, owner, name, param) = self.clip(), setting
            self.plot.show_value(clip, param, T.settings(clip, owner)[name], self.playhead - clip.start)
        else:
            self.plot.show_value(None, None, (), 0)

    def _seek(self, frame: int):
        clip = self.clip()
        self.seek.emit(clip.start + min(max(0, frame), clip.length - 1))

    def _edited(self, change, label: str, merge):
        clip_id, _, owner, name, param = self.current()
        ids = [c.id for c in self.clips if A.is_animated(c.speed)] if name == "speed" and owner is None else [clip_id]
        self.edit.emit(ids, lambda c: T.with_setting(
            c, owner, name, change(T.settings(c, owner).get(name, param.default))), label, merge and (*merge, clip_id))

    def _fit(self):
        self.plot.span = None
        self.plot.update()

    def copy(self):
        chosen = [k for k in self.plot.value if k.frame in self.plot.chosen]
        if chosen:
            Inspector.copied = [replace(k, frame=k.frame - chosen[0].frame) for k in chosen]

    def paste(self):
        at = self.playhead - self.clip().start
        if can_paste(self.plot.value[0].value, Inspector.copied):
            self.plot.chosen = {k.frame + at for k in Inspector.copied}
            self.plot.edit.emit(lambda value: paste_keys(value, Inspector.copied, at), "Paste keyframes", None)
