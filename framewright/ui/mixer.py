"""The sound mixer and the colour scopes."""
import numpy as np
from PySide6.QtCore import QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QLabel, QScrollArea, QSlider, QToolButton, QVBoxLayout, QWidget

from ..core.project import Project
from . import theme

LOWEST = -60.0  # dB at the bottom of a meter


class Meter(QWidget):
    """How loud the left and right side are, with a line at the recent peak."""

    def __init__(self, name: str):
        super().__init__()
        self.levels, self.peaks = [LOWEST] * 2, [LOWEST] * 2
        self.setFixedWidth(16)
        self.setMinimumHeight(60)
        self.setAccessibleName(name)
        self.setToolTip("Loudness. Red means it is too loud and will distort.")

    def show_levels(self, levels: tuple[float, float]):
        new = [max(LOWEST, 20 * np.log10(max(v, 1e-6))) for v in levels]
        now = [max(n, old - 2.5) for n, old in zip(new, self.levels)]  # falls slowly, so it can be read
        peaks = [max(n, old - 0.5) for n, old in zip(now, self.peaks)]
        if (now, peaks) != (self.levels, self.peaks):
            self.levels, self.peaks = now, peaks
            self.update()

    def paintEvent(self, _):
        p, h = QPainter(self), self.height()
        p.fillRect(self.rect(), QColor("#101010"))

        def y(db):
            return h * (1 - (min(db, 6.0) - LOWEST) / (6 - LOWEST))
        for i, (level, peak) in enumerate(zip(self.levels, self.peaks)):
            for low, high, color in ((LOWEST, -12, "#4e9a68"), (-12, -3, "#c9a52c"), (-3, 6, "#d0493a")):
                if level > low:
                    p.fillRect(QRectF(1 + i * 8, y(min(level, high)), 6, y(low) - y(min(level, high))), QColor(color))
            if peak > LOWEST:
                p.fillRect(QRectF(1 + i * 8, y(peak), 6, 1.5), QColor("#ffffff" if peak < 0 else "#ff5a48"))


class _Strip(QWidget):
    def __init__(self, track, changed):
        super().__init__()
        self.setFixedWidth(96)
        self.name = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
        self.meter = Meter(f"Loudness of {track.name}")
        self.gain = QSlider(Qt.Orientation.Vertical, minimum=-600, maximum=120, pageStep=30, accessibleName=f"Volume of {track.name}")
        self.gain.setMinimumHeight(70)
        self.gain.setToolTip("Volume of the whole track. Double-click the number to reset.")
        self.value = QToolButton(autoRaise=True, toolTip="Click to set the volume back to 0 dB")
        self.value.setStyleSheet("padding: 1px;")
        self.pan = QSlider(Qt.Orientation.Horizontal, minimum=-100, maximum=100, accessibleName=f"Pan of {track.name}")
        self.muted = QToolButton(text="M", checkable=True, toolTip="Mute", accessibleName=f"Mute {track.name}")
        self.solo = QToolButton(text="S", checkable=True, toolTip="Solo: only hear this track", accessibleName=f"Solo {track.name}")
        self.gain.valueChanged.connect(lambda v: changed(track.id, "gain", 0.0 if abs(v) < 6 else v / 10))
        self.value.clicked.connect(lambda: self.gain.setValue(0))
        self.pan.valueChanged.connect(lambda v: changed(track.id, "pan", 0.0 if abs(v) < 5 else float(v)))
        self.muted.clicked.connect(lambda on: changed(track.id, "muted", on))
        self.solo.clicked.connect(lambda on: changed(track.id, "solo", on))
        middle, buttons = QHBoxLayout(), QHBoxLayout()
        for widget in (self.gain, self.meter):
            middle.addWidget(widget)
        for widget in (self.muted, self.solo):
            widget.setProperty("small", "yes")
            widget.setFixedWidth(28)
            buttons.addWidget(widget)
        column = QVBoxLayout(self)
        column.setContentsMargins(6, 6, 6, 6)
        column.setSpacing(3)
        column.addWidget(self.name)
        column.addWidget(self.pan)
        column.addLayout(middle, 1)
        column.addWidget(self.value, 0, Qt.AlignmentFlag.AlignCenter)
        column.addLayout(buttons)

    def show_track(self, track):
        self.name.setText(self.name.fontMetrics().elidedText(track.name, Qt.TextElideMode.ElideRight, 82))
        for slider, value in ((self.gain, round(track.gain * 10)), (self.pan, round(track.pan))):
            slider.blockSignals(True)
            slider.setValue(value)
            slider.blockSignals(False)
        self.value.setText(f"{track.gain:+.1f} dB" if track.gain else "0 dB")
        side = "middle" if not track.pan else f"{abs(track.pan):.0f}% {'left' if track.pan < 0 else 'right'}"
        self.pan.setToolTip(f"Left and right: {side}")
        self.muted.setChecked(track.muted)
        self.solo.setChecked(track.solo)


class Mixer(QScrollArea):
    """Volume, pan and loudness of every audio track."""
    changed = Signal(str, str, object)  # track id, field, value

    def __init__(self, levels, parent=None):
        """`levels()` gives the loudness of each track id now, and of everything together as ""."""
        super().__init__(parent)
        self.levels, self.strips = levels, {}
        self.setWidgetResizable(True)
        self.setAccessibleName("Mixer")
        self.total = Meter("Loudness of everything")
        self._timer = QTimer(self, interval=50)
        self._timer.timeout.connect(self._meter)

    def show_project(self, project: Project):
        tracks = [t for t in project.tracks if t.kind == "audio"]
        if list(self.strips) != [t.id for t in tracks]:
            page = QWidget()
            row = QHBoxLayout(page)
            row.setContentsMargins(6, 4, 6, 4)
            self.strips = {t.id: _Strip(t, self.changed.emit) for t in tracks}
            self.total = Meter("Loudness of everything")
            for strip in self.strips.values():
                row.addWidget(strip)
            column = QVBoxLayout()
            column.addWidget(QLabel("All", alignment=Qt.AlignmentFlag.AlignCenter))
            column.addWidget(self.total, 1, Qt.AlignmentFlag.AlignHCenter)
            row.addLayout(column)
            row.addStretch(1)
            if old := self.takeWidget():
                old.deleteLater()  # a button on it may be what was just clicked
            self.setWidget(page)
        for track in tracks:
            self.strips[track.id].show_track(track)

    def showEvent(self, event):
        super().showEvent(event)
        self._timer.start()

    def hideEvent(self, event):
        super().hideEvent(event)
        self._timer.stop()

    def _meter(self):
        now = self.levels()
        for key, meter in ((k, s.meter) for k, s in self.strips.items()):
            meter.show_levels(now.get(key, (0.0, 0.0)))
        self.total.show_levels(now.get("", (0.0, 0.0)))


# --- scopes ----------------------------------------------------------------------------------------------------------

def _glow(counts: np.ndarray, colors: np.ndarray) -> np.ndarray:
    """Counts as brightness, times a colour for each place."""
    level = np.log1p(counts) / np.log1p(max(4.0, np.percentile(counts, 99.8)))
    return np.clip(level[..., None] * colors, 0, 255)


def waveform(picture: np.ndarray, parade: bool) -> np.ndarray:
    """Brightness (or each colour, side by side) from bottom to top, for every column of the picture."""
    h, w, _ = picture.shape
    if parade:
        panes = [waveform(np.repeat(picture[..., c:c + 1], 3, 2), False)[:, ::3] * np.array(color) for c, color in
                 enumerate(((1, 0.3, 0.3), (0.35, 1, 0.35), (0.4, 0.55, 1)))]
        return np.concatenate(panes, 1)
    light = np.round(picture @ (0.2126, 0.7152, 0.0722)).astype(int)
    counts = np.zeros((256, w))
    np.add.at(counts, (255 - light, np.broadcast_to(np.arange(w), (h, w))), 1)
    return _glow(counts, np.array([200.0, 220.0, 200.0]))


def histogram(picture: np.ndarray) -> np.ndarray:
    """How much of the picture has each level, dark to light, for red, green and blue."""
    result = np.zeros((128, 256, 3))
    counts = np.stack([np.bincount(picture[..., c].ravel(), minlength=256) for c in range(3)], 1).astype(float)
    heights = np.minimum(128, counts / max(1.0, np.sort(counts[1:-1].ravel())[-6]) * 120)  # solid areas do not flatten the rest
    result[np.arange(128, 0, -1)[:, None, None] <= heights[None]] = 190
    return result


def vectorscope(picture: np.ndarray) -> np.ndarray:
    """Colour as a direction from the middle, and how strong it is as the distance."""
    r, g, b = np.moveaxis(picture.astype(float) / 255, 2, 0)
    y = 0.2126 * r + 0.7152 * g + 0.0722 * b
    u, v = np.round(127.5 + (b - y) / 1.8556 * 240).astype(int), np.round(127.5 - (r - y) / 1.5748 * 240).astype(int)
    counts = np.zeros((256, 256))
    np.add.at(counts, (np.clip(v, 0, 255), np.clip(u, 0, 255)), 1)
    cb, cr = (np.arange(256) - 127.5) / 240, (127.5 - np.arange(256)[:, None]) / 240
    level = 0.6
    red, blue = level + 1.5748 * cr, level + 1.8556 * cb
    green = (level - 0.2126 * red - 0.0722 * blue) / 0.7152
    return _glow(counts, np.clip(np.stack(np.broadcast_arrays(red, green, blue), 2), 0.15, 1) * 255)


class Scopes(QWidget):
    """What is in the picture, in numbers rather than by eye. Only works while it can be seen."""
    KINDS = (("Waveform", lambda p: waveform(p, False)), ("Colour parade", lambda p: waveform(p, True)), ("Histogram", histogram),
             ("Vectorscope", vectorscope))

    def __init__(self, preview, parent=None):
        super().__init__(parent)
        self.preview, self._seen, self.images = preview, None, {}
        self.boxes = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        for chosen in (0, 2, 3):
            box = QComboBox(accessibleName="Scope")
            for name, _ in self.KINDS:
                box.addItem(name)
            box.setCurrentIndex(chosen)
            view = _View(self, box)
            box.currentIndexChanged.connect(self._again)
            layout.addWidget(box)
            layout.addWidget(view, 1)
            self.boxes.append((box, view))
        self._timer = QTimer(self, interval=120)
        self._timer.timeout.connect(self.refresh)

    def showEvent(self, event):
        super().showEvent(event)
        self._again()
        self._timer.start()

    def hideEvent(self, event):
        super().hideEvent(event)
        self._timer.stop()

    def _again(self):
        self._seen = None
        self.refresh()

    def refresh(self):
        if self._seen == self.preview.shown:
            return
        picture = self.preview.small(256, 144)
        if picture is None:
            return
        self._seen = self.preview.shown
        self.images = {}
        for box, view in self.boxes:
            name, draw = self.KINDS[box.currentIndex()]
            if name not in self.images:
                data = np.ascontiguousarray(draw(picture).astype(np.uint8))
                self.images[name] = QImage(data.tobytes(), data.shape[1], data.shape[0], data.shape[1] * 3, QImage.Format.Format_RGB888).copy()
            view.update()


class _View(QWidget):
    def __init__(self, scopes: Scopes, box: QComboBox):
        super().__init__()
        self.scopes, self.box = scopes, box
        self.setMinimumHeight(70)
        self.setAccessibleName("Scope picture")

    def paintEvent(self, _):
        p, name = QPainter(self), self.box.currentText()
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.fillRect(self.rect(), QColor("#0c0c0c"))
        area = QRectF(self.rect())
        if name == "Vectorscope":
            side = min(area.width(), area.height())
            area = QRectF((self.width() - side) / 2, (self.height() - side) / 2, side, side)
        if image := self.scopes.images.get(name):
            p.drawImage(area, image)
        p.setPen(QPen(QColor(255, 255, 255, 45), 1))
        if name == "Vectorscope":
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.drawEllipse(area.adjusted(area.width() * 0.03, area.width() * 0.03, -area.width() * 0.03, -area.width() * 0.03))
            p.drawLine(area.center().toPoint().x(), int(area.top()), area.center().toPoint().x(), int(area.bottom()))
            p.drawLine(int(area.left()), area.center().toPoint().y(), int(area.right()), area.center().toPoint().y())
            # Skin of every shade lies along this line.
            away = area.width() * 0.45
            p.setPen(QPen(QColor(theme.MARK), 1, Qt.PenStyle.DashLine))
            p.drawLine(area.center(), area.center() + type(area.center())(-0.55 * away, -0.83 * away))
        else:
            for i in range(1, 4):
                if name == "Histogram":
                    p.drawLine(int(area.width() * i / 4), 0, int(area.width() * i / 4), self.height())
                else:
                    p.drawLine(0, int(area.height() * i / 4), self.width(), int(area.height() * i / 4))
