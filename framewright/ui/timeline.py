"""The multi-track timeline: drawing, selecting, dragging, trimming and track controls."""
from bisect import bisect_left
from dataclasses import dataclass, field

import numpy as np
from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QAbstractScrollArea, QInputDialog, QMenu

from ..core import animation as A
from ..core import timeline as T
from ..core.project import Clip, Project, Track
from ..core.timebase import timecode
from ..media.previews import PEAKS_PER_SECOND
from ..render.stickers import sticker_clip
from ..render.text import preset_clip
from . import theme

MEDIA_MIME = "application/x-framewright-media"
EFFECT_MIME = "application/x-framewright-effect"
HEAD = 132  # width of the track controls
RULER = 26
EDGE = 7  # how close to a clip edge the mouse must be to trim
SNAP = 9  # pixels
MIN_HEIGHT, MAX_HEIGHT = 34, 220
BUTTONS = ("muted", "solo", "locked")
ADDED_SECONDS = 4  # length of new text and layers
NEW = "text", "layer", "sticker"  # tiles that become a clip of their own; the others go on a clip


def new_clip(name: str, frame: int, project: Project) -> Clip:
    """A clip for a tile such as "text title" or "layer solid"."""
    use, kind = name.split()
    length = max(1, round(ADDED_SECONDS * project.rate))
    if use == "sticker":
        return sticker_clip(kind, frame, length)
    return preset_clip(kind, frame, length, project.width, project.height) if use == "text" else Clip("", frame, length, role=kind)


@dataclass
class _Drag:
    mode: str  # "scrub", "move", "trim", "band" or "height"
    start: QPoint
    base: tuple = ()  # tracks before the drag
    clip: Clip = None
    track: Track = None
    edge: str = ""
    ids: set = field(default_factory=set)
    began: bool = False


class Timeline(QAbstractScrollArea):
    edited = Signal(str, object)  # label, new tracks
    seek = Signal(int)
    scrub_started = Signal()
    scrub_ended = Signal()
    selection_changed = Signal()
    media_dropped = Signal(list, int, str)  # media ids, frame, track id
    effect_dropped = Signal(str, str, str)  # name as in EffectsPanel, clip id, "intro" or "outro"
    new_dropped = Signal(str, int, str)  # name of a text style or layer, frame, track id
    opened = Signal(str)  # id of a double-clicked clip
    menu_wanted = Signal(QPoint)
    activated = Signal()  # the user is working here

    def __init__(self, parent=None):
        super().__init__(parent)
        self.project = Project()
        self.selection = set()
        self.playhead = 0
        self.zoom = 4.0  # pixels per frame
        self.snapping = True
        self.ripple = False
        self.peaks = {}  # media id -> waveform
        self.images = {}  # media id -> thumbnail, shared with the media panel
        self._preview = None  # tracks while something is being dragged
        self._snapped = None  # frame of the guide line
        self._drag = None
        self._band = None
        self._target = None  # (clip id, "intro" or "outro" or "") under a dragged effect
        self.setFrameShape(QAbstractScrollArea.Shape.NoFrame)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAcceptDrops(True)
        self.viewport().setMouseTracking(True)
        self.setAccessibleName("Timeline")
        self.setMinimumHeight(120)
        self.horizontalScrollBar().valueChanged.connect(self.viewport().update)
        self.verticalScrollBar().valueChanged.connect(self.viewport().update)

    # --- state -------------------------------------------------------------------------------------------------------

    @property
    def tracks(self):
        return self._preview if self._preview is not None else self.project.tracks

    def show_project(self, project: Project):
        self.project = project
        self._cancel_drag()
        present = {c.id for t in project.tracks for c in t.clips}
        if not self.selection <= present:
            self.select(self.selection & present)
        self._resize()

    def select(self, ids: set[str]):
        self.selection = set(ids)
        self.selection_changed.emit()
        self.viewport().update()

    def selected_clips(self) -> list[Clip]:
        return [c for t in self.project.tracks for c in t.clips if c.id in self.selection]

    def set_playhead(self, frame: int, follow: bool):
        old, self.playhead = self._x(self.playhead), frame
        x = self._x(frame)
        bar = self.horizontalScrollBar()
        if follow and not HEAD <= x <= self.viewport().width() - 20:
            bar.setValue(int(frame * self.zoom) - 60)
            self.viewport().update()
            return
        for value in (old, x):
            self.viewport().update(int(value) - 8, 0, 17, self.viewport().height())

    def media(self, clip: Clip):
        return next((m for m in self.project.media if m.id == clip.media), None)

    # --- geometry ----------------------------------------------------------------------------------------------------

    def _x(self, frame: float) -> float:
        return HEAD + frame * self.zoom - self.horizontalScrollBar().value()

    def _frame(self, x: float) -> int:
        return max(0, round((x - HEAD + self.horizontalScrollBar().value()) / self.zoom))

    def _rows(self, tracks):
        y = RULER - self.verticalScrollBar().value()
        for track in tracks:
            yield track, y
            y += track.height

    def reveal(self, clip_id: str):
        """Scroll up or down to a clip's track."""
        bar = self.verticalScrollBar()
        for track, y in self._rows(self.project.tracks):
            if any(c.id == clip_id for c in track.clips):
                if y < RULER:
                    bar.setValue(bar.value() + y - RULER)
                elif y + track.height > self.viewport().height():
                    bar.setValue(bar.value() + y + track.height - self.viewport().height())

    def _track_at(self, y: float, tracks=None):
        for track, top in self._rows(self.project.tracks if tracks is None else tracks):
            if top <= y < top + track.height:
                return track, top
        return None, 0

    def _clip_at(self, point: QPoint):
        """(track, clip, edge) under the mouse. edge is "start", "end" or ""."""
        if point.x() < HEAD or point.y() < RULER:
            return None, None, ""
        track, _ = self._track_at(point.y())
        if track is None:
            return None, None, ""
        best = None
        for clip in track.clips:
            left, right = self._x(clip.start), self._x(clip.end)
            if left - 2 <= point.x() <= right + 2:
                reach = min(EDGE, (right - left) / 3)
                edge = "start" if point.x() - left < reach else "end" if right - point.x() < reach else ""
                if left <= point.x() <= right:
                    return track, clip, edge
                best = track, clip, edge
        return best or (track, None, "")

    def _resize(self):
        view = self.viewport().size()
        width = int((T.end_of(self.project.tracks) + 30 * float(self.project.rate)) * self.zoom)
        bar = self.horizontalScrollBar()
        bar.setPageStep(max(1, view.width() - HEAD))
        bar.setSingleStep(60)
        bar.setRange(0, max(0, width - view.width() + HEAD))
        height = sum(t.height for t in self.project.tracks)
        bar = self.verticalScrollBar()
        bar.setPageStep(max(1, view.height() - RULER))
        bar.setSingleStep(20)
        bar.setRange(0, max(0, height - view.height() + RULER))
        self.viewport().update()

    def resizeEvent(self, event):
        self._resize()

    def zoom_by(self, factor: float, around: float | None = None):
        """Zoom keeping the frame at x position `around`, by default the playhead, where it is."""
        if around is None:
            around = self._x(self.playhead)
            if not HEAD <= around <= self.viewport().width():
                around = (HEAD + self.viewport().width()) / 2
        frame = (around - HEAD + self.horizontalScrollBar().value()) / self.zoom
        self.zoom = min(max(self.zoom * factor, 0.002), 40.0)
        self._resize()
        self.horizontalScrollBar().setValue(round(frame * self.zoom - around + HEAD))

    def zoom_to_fit(self):
        frames = T.end_of(self.project.tracks)
        if frames:
            self.zoom = min(max((self.viewport().width() - HEAD - 40) / frames, 0.002), 40.0)
            self._resize()
            self.horizontalScrollBar().setValue(0)

    def _snap(self, frames: list[int], ignore: set[str]) -> int:
        """How far to shift so one of `frames` meets a nearby edge, marker or the playhead."""
        self._snapped = None
        if not self.snapping:
            return 0
        targets = [0, self.playhead, *self.project.markers, *T.edit_points(self.project.tracks, ignore)]
        target, frame = min(((t, f) for t in targets for f in frames), key=lambda p: abs(p[0] - p[1]))
        if abs(target - frame) * self.zoom > SNAP:
            return 0
        self._snapped = target
        return target - frame

    # --- painting ----------------------------------------------------------------------------------------------------

    def paintEvent(self, event):
        p = QPainter(self.viewport())
        area = event.rect()
        width, height = self.viewport().width(), self.viewport().height()
        p.fillRect(area, QColor("#171717"))
        p.setClipRect(QRect(HEAD, RULER, width, height).intersected(area))
        for track, y in self._rows(self.tracks):
            if y + track.height < area.top() or y > area.bottom():
                continue
            p.fillRect(HEAD, y, width, track.height - 1, QColor("#242424" if track.kind == "video" else "#202020"))
            first = max(0, bisect_left(track.clips, self._frame(max(HEAD, area.left())), key=lambda c: c.end))
            origin, painted = self._x(0), -1  # painted: last pixel column already filled by a tiny clip
            color = QColor(theme.KIND[track.kind]).darker(150)
            for clip in track.clips[first:]:
                left, width_px = origin + clip.start * self.zoom, clip.length * self.zoom
                if left > area.right():
                    self._paint_transitions(p, track, clip, y)  # half of it can lie before the clip
                    break
                if width_px >= 4:
                    self._paint_clip(p, track, clip, y, area)
                    self._paint_transitions(p, track, clip, y)
                elif (column := int(left + width_px)) > painted:  # too small for detail; skip ones sharing a pixel
                    p.fillRect(int(left), y + 1, max(1, column - int(left)), track.height - 4,
                               QColor(theme.MARK) if clip.id in self.selection else color)
                    painted = column
        if self._snapped is not None and self._drag:
            p.setPen(QPen(QColor(theme.TEXT), 1, Qt.PenStyle.DashLine))
            x = int(self._x(self._snapped))
            p.drawLine(x, RULER, x, height)
        if self._band:
            p.setPen(QColor(theme.TEXT))
            p.fillRect(self._band, QColor(255, 255, 255, 25))
            p.drawRect(self._band)
        p.setClipRect(QRect(HEAD, 0, width, height).intersected(area))
        self._paint_ruler(p, area)
        x = self._x(self.playhead)
        p.fillRect(QRectF(x - 0.5, RULER - 8, 1.5, height), QColor(theme.MARK))
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setBrush(QColor(theme.MARK))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawPolygon(QPolygonF([QPointF(x - 6, RULER - 13), QPointF(x + 6, RULER - 13), QPointF(x + 6, RULER - 7),
                                 QPointF(x, RULER), QPointF(x - 6, RULER - 7)]))
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        if area.left() < HEAD:
            p.setClipRect(QRect(0, RULER, HEAD, height))
            p.fillRect(0, RULER, HEAD, height, QColor(theme.PANEL))
            for track, y in self._rows(self.tracks):
                self._paint_head(p, track, y)
            p.setClipping(False)
            p.fillRect(0, 0, HEAD, RULER, QColor(theme.PANEL))
        if not any(t.clips for t in self.tracks):
            p.setClipping(False)
            p.setPen(QColor(theme.DIM))
            p.drawText(QRect(HEAD, RULER, width - HEAD, height - RULER), Qt.AlignmentFlag.AlignCenter,
                       "Drag media here, or double-click it in the media list")

    def _paint_ruler(self, p: QPainter, area: QRect):
        p.fillRect(QRect(HEAD, 0, self.viewport().width(), RULER), QColor(theme.PANEL))
        rate = max(1, round(self.project.rate))
        steps = [1, 2, 5, 10, *(rate * s for s in (1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 1800, 3600))]
        step = next((s for s in steps if s * self.zoom >= 90), steps[-1])
        p.setFont(QFont(theme.NUMBERS, 8))
        frame = self._frame(max(HEAD, area.left() - 100)) // step * step
        while (x := self._x(frame)) < area.right() + 100:
            p.setPen(QColor("#6a6a6a"))
            p.drawLine(int(x), 0, int(x), 11)
            for part in range(1, 5):
                small = int(x + part * step * self.zoom / 5)
                p.drawLine(small, 0, small, 4)
            p.setPen(QColor(theme.DIM))
            p.drawText(int(x) + 4, 11, timecode(frame, self.project.rate))
            frame += step
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(theme.KIND["image"]))
        for marker in self.project.markers:
            x = self._x(marker)
            p.drawPolygon(QPolygonF([QPointF(x - 5, RULER - 10), QPointF(x + 5, RULER - 10), QPointF(x, RULER - 1)]))

    def _paint_clip(self, p: QPainter, track: Track, clip: Clip, y: int, area: QRect):
        left, right = self._x(clip.start), self._x(clip.end)
        rect = QRectF(left, y + 1, max(1.0, right - left - 1), track.height - 4)
        item = self.media(clip)
        kind = {"text": "text", "sticker": "text", "solid": "text", "adjust": "text", "sequence": "sequence"}.get(clip.role)
        color = QColor(theme.KIND[kind or ("image" if item and item.kind == "image" else track.kind)])
        body = QColor.fromHsvF(color.hsvHueF(), color.hsvSaturationF(), 0.36)
        dim = track.muted or any(t.solo and t.kind == track.kind for t in self.tracks) and not track.solo
        p.save()
        if dim:
            p.setOpacity(0.45)
        p.fillRect(rect, body)
        title = QRectF(rect.left(), rect.top(), rect.width(), 16)
        inner = rect.adjusted(0, 16, 0, 0)
        if track.kind == "audio":
            self._paint_wave(p, clip, inner, color, area)
        elif (image := self.images.get(clip.media)) and inner.height() > 12 and rect.width() > 24:
            w = image.width() * inner.height() / image.height()
            p.drawImage(QRectF(rect.left(), inner.top(), min(w, rect.width()), inner.height()), image,
                        QRectF(0, 0, image.width() * min(1, rect.width() / w), image.height()))
        p.fillRect(title, color.darker(160))
        if rect.width() > 24:
            # Keep the name in view while the start of a long clip is scrolled away.
            text = title.adjusted(max(0, HEAD - title.left()) + 6, 0, -4, 0)
            p.setFont(QFont("Segoe UI", 8))
            p.setPen(QColor("#ffffff"))
            name = self.project.name_of(clip)
            gain = clip.values.get("gain", 0)
            if track.kind == "audio" and (A.is_animated(gain) or gain):
                name += "  volume moves" if A.is_animated(gain) else f"  {gain:+.1f} dB"
            if clip.speed != 100:
                name += "  speed ramp" if A.is_animated(clip.speed) else f"  {clip.speed:g}%" if clip.speed else "  frozen"
            name += "  fx" if any(e.on for e in clip.effects) else ""
            name += "  tracked" if clip.trackers else ""
            name += "  follows" if clip.follow else ""
            name += "  mask" if any(m.on for m in clip.masks) else ""
            p.drawText(text, Qt.AlignmentFlag.AlignVCenter,
                       p.fontMetrics().elidedText(name, Qt.TextElideMode.ElideRight, max(0, int(text.width()))))
        if clip.id in self.selection:
            p.setPen(QPen(QColor(theme.MARK), 2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(rect.adjusted(1, 1, -1, -1))
            self._paint_keys(p, clip, rect)
        if self._target and self._target[0] == clip.id:
            half = rect.width() / 2 if self._target[1] else rect.width()
            p.fillRect(QRectF(rect.right() - half if self._target[1] == "outro" else rect.left(), rect.top(), half, rect.height()),
                       QColor(255, 255, 255, 70))
        p.restore()

    def _paint_keys(self, p: QPainter, clip: Clip, rect: QRectF):
        frames = {k.frame for owner in (clip, *clip.effects, *clip.masks, *([clip.text] if clip.text else ())) for v in owner.values.values() if A.is_animated(v)
                  for k in v if 0 <= k.frame < clip.length}
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(theme.TEXT))
        y, last = rect.bottom() - 7, -10.0
        for frame in sorted(frames):
            x = self._x(clip.start + frame)
            if x - last >= 3:
                p.drawPolygon(QPolygonF([QPointF(x, y - 4), QPointF(x + 4, y), QPointF(x, y + 4), QPointF(x - 4, y)]))
                last = x

    def _paint_transitions(self, p: QPainter, track: Track, clip: Clip, y: int):
        i = track.clips.index(clip) if clip.intro or clip.outro else -1
        for rising, span in ((True, T.intro_span(track, i)), (False, T.outro_span(track, i))) if i >= 0 else ():
            if span:
                box = QRectF(self._x(span[0]), y + 18, (span[1] - span[0]) * self.zoom, track.height - 22)
                p.fillRect(box, QColor(0, 0, 0, 110))
                p.setPen(QColor("#ffffff"))
                p.drawRect(box)
                p.drawLine(*((box.bottomLeft(), box.topRight()) if rising else (box.topLeft(), box.bottomRight())))

    def _paint_wave(self, p: QPainter, clip: Clip, rect: QRectF, color: QColor, area: QRect):
        peaks = self.peaks.get(clip.media)
        if peaks is None or not len(peaks) or rect.height() < 6:
            return
        a, b = int(max(rect.left(), area.left(), HEAD)), int(min(rect.right(), area.right() + 1))
        if b <= a:
            return
        per_frame = PEAKS_PER_SECOND / float(self.project.rate)
        at = (np.arange(a, b + 1) - rect.left()) / self.zoom  # frames into the clip, for each pixel
        if A.is_animated(clip.speed):
            frames = np.array([clip.source(n) for n in at])
        else:
            frames = clip.offset + at * clip.speed / 100
        edges = np.clip((frames * per_frame).astype(int), 0, len(peaks) - 1)
        # The loudest peak between each pixel and the next, whichever way the sound runs.
        pairs = np.stack((np.minimum(edges[:-1], edges[1:]), np.maximum(edges[:-1], edges[1:])), 1).ravel()
        gain = clip.values.get("gain", 0)
        gain = np.array([A.value_at(gain, n) for n in at[:-1]]) if A.is_animated(gain) else gain
        level = np.maximum.reduceat(peaks, pairs)[::2] / 255 * 10 ** (gain / 20) * (np.diff(frames) != 0)
        half = rect.height() / 2 - 1
        middle = rect.top() + rect.height() / 2
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(color)
        heights = np.clip(level, 0.01, 1) * half
        top = [QPointF(a + i, middle - h) for i, h in enumerate(heights)]
        bottom = [QPointF(a + i, middle + h) for i, h in enumerate(heights)]
        p.drawPolygon(QPolygonF(top + bottom[::-1]))

    def _button_rect(self, index: int, y: int) -> QRect:
        return QRect(HEAD - 80 + index * 25, y + 5, 23, 22)

    def _paint_head(self, p: QPainter, track: Track, y: int):
        p.fillRect(0, y + track.height - 1, HEAD, 1, QColor(theme.EDGE))
        p.fillRect(0, y, 3, track.height - 1, QColor(theme.KIND[track.kind]))
        p.setFont(QFont("Segoe UI", 9))
        p.setPen(QColor(theme.TEXT))
        p.drawText(QRect(10, y + 5, HEAD - 92, 22), Qt.AlignmentFlag.AlignVCenter,
                   p.fontMetrics().elidedText(track.name, Qt.TextElideMode.ElideRight, HEAD - 92))
        for i, name in enumerate(BUTTONS):
            on = getattr(track, name)
            rect = self._button_rect(i, y)
            if name == "muted":
                icon = ("hidden" if on else "eye") if track.kind == "video" else ("muted" if on else "sound")
            else:
                icon = name
            if on:
                p.fillRect(rect, QColor("#555555"))
            p.drawPixmap(rect.x() + 4, rect.y() + 3, theme.pixmap(icon, 16, theme.TEXT if on else "#8a8a8a"))

    # --- mouse -------------------------------------------------------------------------------------------------------

    def _head_hit(self, point: QPoint):
        """(track, button name, or "height" at the lower border) in the track controls."""
        for track, y in self._rows(self.project.tracks):
            if abs(point.y() - (y + track.height - 1)) <= 3:
                return track, "height"
            if y <= point.y() < y + track.height:
                for i, name in enumerate(BUTTONS):
                    if self._button_rect(i, y).contains(point):
                        return track, name
                return track, ""
        return None, ""

    def mousePressEvent(self, event):
        point = event.position().toPoint()
        self.activated.emit()
        if event.button() != Qt.MouseButton.LeftButton:
            return
        if point.y() < RULER:
            if point.x() >= HEAD:
                self._drag = _Drag("scrub", point)
                self.scrub_started.emit()
                self._scrub(point)
            return
        if point.x() < HEAD:
            track, part = self._head_hit(point)
            if part == "height":
                self._drag = _Drag("height", point, self.project.tracks, track=track)
            elif part:
                self._toggle(track, part)
            return
        track, clip, edge = self._clip_at(point)
        adding = event.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
        if clip is None:
            if not adding:
                self.select(set())
            self._drag = _Drag("band", point, ids=set(self.selection))
            return
        # Alt reaches one clip inside a group.
        ids = {clip.id} if event.modifiers() & Qt.KeyboardModifier.AltModifier else T.linked(self.project.tracks, {clip.id})
        if adding:
            self.select(self.selection - ids if clip.id in self.selection else self.selection | ids)
        elif clip.id not in self.selection or event.modifiers() & Qt.KeyboardModifier.AltModifier:
            self.select(ids)
        if clip.id in self.selection and not track.locked:
            moving = set(self.selection) if not edge else ids
            self._drag = _Drag("trim" if edge else "move", point, self.project.tracks, clip, track, edge, moving)

    def _toggle(self, track: Track, name: str):
        value = not getattr(track, name)
        words = {"muted": ("Hide" if value else "Show") if track.kind == "video" else ("Mute" if value else "Unmute"),
                 "solo": "Solo" if value else "Unsolo", "locked": "Lock" if value else "Unlock"}
        self.edited.emit(f"{words[name]} {track.name}", T.set_track(self.project.tracks, track.id, **{name: value}))

    def _scrub(self, point: QPoint):
        self.seek.emit(self._frame(point.x()))

    def mouseMoveEvent(self, event):
        point = event.position().toPoint()
        drag = self._drag
        if drag is None:
            self._hover(point)
            return
        if drag.mode == "scrub":
            self._scrub(point)
            return
        if not drag.began and (point - drag.start).manhattanLength() < 4:
            return
        drag.began = True
        if drag.mode == "band":
            self._band = QRect(drag.start, point).normalized()
            found = {c.id for t, y in self._rows(self.project.tracks) for c in t.clips
                     if y < self._band.bottom() and y + t.height > self._band.top()
                     and self._x(c.start) < self._band.right() and self._x(c.end) > self._band.left()}
            self.select(drag.ids | T.linked(self.project.tracks, found))
            return
        if drag.mode == "height":
            height = min(max(MIN_HEIGHT, drag.track.height + point.y() - drag.start.y()), MAX_HEIGHT)
            self._preview = T.set_track(drag.base, drag.track.id, height=height)
            self.viewport().update()
            return
        delta = round((point.x() - drag.start.x()) / self.zoom)
        if drag.mode == "trim":
            edge = drag.clip.start if drag.edge == "start" else drag.clip.end
            delta += self._snap([edge + delta], drag.ids)
            self._preview = T.trim(drag.base, drag.ids, drag.edge, delta, T.lengths(self.project), self.ripple)
        else:
            moving = [c for t in drag.base for c in t.clips if c.id in drag.ids]
            delta += self._snap([p + delta for c in moving for p in (c.start, c.end)], drag.ids)
            self._preview = T.move(drag.base, drag.ids, delta, self._row_shift(drag, point), drag.track.kind)
        self.viewport().update()

    def _row_shift(self, drag: _Drag, point: QPoint) -> int:
        """How many rows down the mouse has gone, counting one beyond the edge as a request for a new track."""
        rows = [(t, y) for t, y in self._rows(drag.base) if t.kind == drag.track.kind]
        here = next(i for i, (t, _) in enumerate(rows) if t.id == drag.track.id)
        if point.y() < rows[0][1]:
            return -here - 1
        for i, (t, y) in enumerate(rows):
            if point.y() < y + t.height:
                return i - here
        return len(rows) - here if drag.track.kind == "audio" else len(rows) - 1 - here

    def _hover(self, point: QPoint):
        shape = Qt.CursorShape.ArrowCursor
        tip = ""
        if point.x() < HEAD and point.y() >= RULER:
            track, part = self._head_hit(point)
            if part == "height":
                shape = Qt.CursorShape.SizeVerCursor
            elif part:
                tip = {"muted": "Hide or show" if track.kind == "video" else "Mute", "locked": "Lock",
                       "solo": "Solo: only use this track"}[part]
        elif (hit := self._clip_at(point))[1]:
            if hit[2] and not hit[0].locked:
                shape = Qt.CursorShape.SizeHorCursor
            tip = f"{self.project.name_of(hit[1])}\n{timecode(hit[1].length, self.project.rate)}"
            tip += {"sequence": "\nDouble-click to open", "text": "\nDouble-click to edit"}.get(hit[1].role, "")
        self.viewport().setCursor(shape)
        self.viewport().setToolTip(tip)

    def mouseReleaseEvent(self, event):
        drag, preview = self._drag, self._preview
        self._cancel_drag()
        if drag is None:
            return
        if drag.mode == "scrub":
            self.scrub_ended.emit()
        elif drag.mode == "move" and not drag.began and not event.modifiers():
            self.select(T.linked(self.project.tracks, {drag.clip.id}))  # a plain click on one of several
        elif preview is not None and preview != self.project.tracks:
            label = {"move": "Move", "trim": "Trim", "height": "Resize track"}[drag.mode]
            self.edited.emit(label, preview)

    def mouseDoubleClickEvent(self, event):
        _, clip, _ = self._clip_at(event.position().toPoint())
        if clip and clip.role in ("sequence", "text") and event.button() == Qt.MouseButton.LeftButton:
            self._cancel_drag()
            self.opened.emit(clip.id)
        else:
            self.mousePressEvent(event)

    def _cancel_drag(self):
        self._drag = self._preview = self._band = self._snapped = self._target = None
        self.viewport().update()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape and self._drag:
            if self._drag.mode == "scrub":
                self.scrub_ended.emit()
            self._cancel_drag()
        else:
            event.ignore()

    def wheelEvent(self, event):
        turn = event.angleDelta().y() or event.angleDelta().x()
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.zoom_by(1.0015 ** turn, event.position().x())
        elif event.modifiers() & (Qt.KeyboardModifier.ShiftModifier | Qt.KeyboardModifier.AltModifier) \
                or event.angleDelta().x() or not self.verticalScrollBar().maximum():
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - turn)
        else:
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() - turn // 2)

    def contextMenuEvent(self, event):
        point = event.pos()
        if point.x() < HEAD:
            track, _ = self._head_hit(point)
            self._track_menu(track, event.globalPos())
            return
        _, clip, _ = self._clip_at(point)
        if clip and clip.id not in self.selection:
            self.select(T.linked(self.project.tracks, {clip.id}))
        self.menu_wanted.emit(event.globalPos())

    def _track_menu(self, track: Track | None, where: QPoint):
        tracks = self.project.tracks
        menu = QMenu(self)
        menu.addAction("Add video track", lambda: self.edited.emit("Add track", T.add_track(tracks, "video")))
        menu.addAction("Add audio track", lambda: self.edited.emit("Add track", T.add_track(tracks, "audio")))
        if track:
            menu.addSeparator()
            menu.addAction("Rename…", lambda: self._rename(track))
            menu.addAction("Delete track" + (" and its clips" if track.clips else ""), lambda: self.edited.emit(
                "Delete track", tuple(t for t in tracks if t.id != track.id))).setEnabled(
                not track.locked and sum(t.kind == track.kind for t in tracks) > 1)
        menu.exec(where)

    def _rename(self, track: Track):
        name, ok = QInputDialog.getText(self, "Rename track", "Name", text=track.name)
        if ok and name.strip():
            self.edited.emit("Rename track", T.set_track(self.project.tracks, track.id, name=name.strip()))

    # --- dropping media ----------------------------------------------------------------------------------------------

    def dragEnterEvent(self, event):
        # Files from outside go to the window.
        event.setAccepted(event.mimeData().hasFormat(MEDIA_MIME) or event.mimeData().hasFormat(EFFECT_MIME))

    def _effect_target(self, event):
        """(clip id, end) an effect would go to here, or None."""
        name = bytes(event.mimeData().data(EFFECT_MIME)).decode()
        track, clip, _ = self._clip_at(event.position().toPoint())
        if name.split()[0] in NEW:
            frame = self._frame(event.position().x() - 20)
            made = new_clip(name, frame, self.project)
            frame = max(0, frame + self._snap([frame, frame + made.length], set()))
            track, _ = self._track_at(event.position().y())
            return name, (frame, track.id if track and track.kind == "video" else "")
        if clip is None or track.locked or track.kind == "audio" and not name.startswith("transition"):
            return name, None
        end = "intro" if event.position().x() < (self._x(clip.start) + self._x(clip.end)) / 2 else "outro"
        return name, (clip.id, end if name.startswith("transition") else "")

    def dragMoveEvent(self, event):
        if event.mimeData().hasFormat(EFFECT_MIME):
            name, self._target = self._effect_target(event)
            event.setAccepted(self._target is not None)
            if name.split()[0] in NEW:
                (frame, track), self._target = self._target, None
                self._preview = T.place(self.project.tracks, new_clip(name, frame, self.project), track)
            self.viewport().update()
            return
        ids = self._dropped(event)
        track, _ = self._track_at(event.position().y())
        tracks, frame = self.project.tracks, self._drop_frame(event, ids)
        for item in (m for i in ids for m in self.project.media if m.id == i):
            tracks, added = T.insert(tracks, item, frame, self.project.rate, track.id if track else "")
            frame = max(c.end for t in tracks for c in t.clips if c.id in added)
        self._preview = tracks
        self.viewport().update()
        event.acceptProposedAction()

    def _drop_frame(self, event, ids) -> int:
        frame = self._frame(event.position().x() - 20)
        item = next(m for m in self.project.media if m.id == ids[0])
        length = T.media_length(item, self.project.rate)
        return max(0, frame + self._snap([frame, frame + length] if length else [frame], set()))

    @staticmethod
    def _dropped(event) -> list[str]:
        return bytes(event.mimeData().data(MEDIA_MIME)).decode().split()

    def dragLeaveEvent(self, event):
        self._cancel_drag()

    def dropEvent(self, event):
        if event.mimeData().hasFormat(EFFECT_MIME):
            name, target = self._effect_target(event)
            self._cancel_drag()
            if target:
                event.acceptProposedAction()
                (self.new_dropped if name.split()[0] in NEW else self.effect_dropped).emit(name, *target)
            return
        ids = self._dropped(event)
        track, _ = self._track_at(event.position().y())
        frame = self._drop_frame(event, ids)
        self._cancel_drag()
        event.acceptProposedAction()
        self.media_dropped.emit(ids, frame, track.id if track else "")
