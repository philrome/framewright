"""The preview: GPU picture, scrub strip and transport controls."""
import logging
from dataclasses import replace

import numpy as np
from PySide6.QtCore import QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPixmap
from PySide6.QtOpenGLWidgets import QOpenGLWidget
from PySide6.QtWidgets import (QButtonGroup, QComboBox, QHBoxLayout, QLabel, QSlider, QStackedWidget, QToolButton, QVBoxLayout,
                               QWidget)

from ..core.project import MediaItem
from ..core.timebase import timecode
from ..media.previews import PEAKS_PER_SECOND
from ..playback.player import Player
from ..render.renderer import Renderer, wrap_current_context
from ..render.scene import Frame, Scene
from . import samples, theme
from .canvas import Canvas

log = logging.getLogger(__name__)


class PreviewWidget(QOpenGLWidget):
    failed = Signal(str)
    problem = Signal(str)  # an effect the graphics driver could not run
    SURROUND = QColor(theme.SURROUND).getRgbF()[:3]

    def __init__(self, parent=None):
        super().__init__(parent)
        self.renderer = None
        self._picture = None
        self._changed = False
        self.shown = 0  # counts the pictures, so others can tell when there is a new one
        self._problem = ""
        self.canvas = Canvas(self)
        self.canvas.view_changed.connect(lambda *_: self.update())
        self.setMinimumSize(240, 135)
        self.setAccessibleName("Video preview")

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.canvas.setGeometry(self.rect())

    def color_at(self, clip_id: str, point, around=False) -> tuple[float, ...] | None:
        """The colour of a clip at a place on the canvas, before effects and masks. With `around`, of everything but that clip, as it is seen."""
        every = shown = self._picture.layers if self._picture else ()
        # A clip with a blurred background is a picture of both, with the clip itself on top.
        shown = [x.picture.layers[-1] if isinstance(x.picture, Frame) and x.picture.layers and x.picture.layers[-1].clip == x.clip else x for x in shown]
        layers = [replace(layer, effects=(), masks=(), blend="normal", passage=None, values={**layer.values, "opacity": 100.0})
                  for layer in shown if layer.clip == clip_id] if not around else [layer for layer in every if layer.clip != clip_id]
        if not layers or self.renderer is None:
            return None
        self.makeCurrent()
        ctx, w, h = self.renderer.ctx, self._picture.width, self._picture.height
        texture = ctx.texture((w, h), 4)
        target = ctx.framebuffer([texture])
        try:
            self.renderer.upload(Frame(w, h, layers))
            self.renderer.draw(target, w, h, flip=False)
            x, y = min(max(0, int(point.x()) - 2), w - 5), min(max(0, int(point.y()) - 2), h - 5)
            pixels = np.frombuffer(target.read((x, y, 5, 5), components=3, alignment=1), np.uint8).reshape(-1, 3)
        finally:
            target.release()
            texture.release()
            self._changed = True  # the picture on show has to be uploaded again
            self.doneCurrent()
            self.update()
        return tuple(round(float(v) / 255, 4) for v in pixels.mean(axis=0))

    def sample(self, name: str, seconds: float | None = None) -> QImage | None:
        """What an effect or transition does to the sample picture. None while the preview is not ready."""
        if self.renderer is None:
            return None
        use, kind = name.split()
        return self.still(samples.frame(use, kind, seconds), samples.WIDTH, samples.HEIGHT)

    def still(self, frame: Frame, *size: int) -> QImage:
        """Draw something else than what is on show."""
        self.makeCurrent()
        texture = self.renderer.ctx.texture(size, 4)
        target = self.renderer.ctx.framebuffer([texture])
        try:
            self.renderer.upload(frame)
            self.renderer.draw(target, *size)
            data = target.read(components=3, alignment=1)
        finally:
            target.release()
            texture.release()
            self._changed = True
            self.doneCurrent()
            self.update()
        return QImage(data, *size, size[0] * 3, QImage.Format.Format_RGB888).flipped(Qt.Orientation.Vertical)

    def small(self, width: int, height: int) -> np.ndarray | None:
        """The picture on show in a small size, for the scopes. None if there is none."""
        if self.renderer is None or self._picture is None:
            return None
        self.makeCurrent()
        texture = self.renderer.ctx.texture((width, height), 4)
        target = self.renderer.ctx.framebuffer([texture])
        try:
            if self._changed:
                self.renderer.upload(self._picture)
                self._changed = False
            self.renderer.draw(target, width, height, flip=False)
            data = target.read(components=3, alignment=1)
        finally:
            target.release()
            texture.release()
            self.doneCurrent()
        return np.frombuffer(data, np.uint8).reshape(height, width, 3)

    def show_picture(self, picture):
        self._picture, self._changed = picture, True
        self.shown += 1
        self.update()

    def initializeGL(self):
        try:
            ctx = wrap_current_context()
            log.info("OpenGL %s on %s", ctx.info["GL_VERSION"], ctx.info["GL_RENDERER"])
            self.renderer = Renderer(ctx)
        except Exception as e:
            log.exception("The preview could not start")
            self.renderer = None
            QTimer.singleShot(0, lambda: self.failed.emit(str(e)))  # a dialog must not open while painting
        self._changed = True

    def paintGL(self):
        if self.renderer is None:
            return
        screen = self.renderer.ctx.detect_framebuffer(self.defaultFramebufferObject())
        if self._changed:
            self.renderer.upload(self._picture)
            self._changed = False
        ratio = self.devicePixelRatio()
        self.renderer.draw(screen, round(self.width() * ratio), round(self.height() * ratio), self.SURROUND,
                           zoom=self.canvas.zoom, pan=(self.canvas.pan.x() * ratio, self.canvas.pan.y() * ratio))
        if self.renderer.problem != self._problem:
            self._problem = self.renderer.problem
            self.problem.emit(self._problem)


class ScrubBar(QWidget):
    """The whole clip from left to right, with its waveform, time marks and playhead."""
    started = Signal()
    moved = Signal(int)
    ended = Signal()
    RULER = 18
    STEPS = (1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 1800, 3600, 7200)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.item = None
        self.position = 0
        self.peaks = None
        self._background = None
        self.setFixedHeight(64)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName("Clip position")

    def set_item(self, item: MediaItem | None):
        self.item, self.peaks, self.position, self._background = item, None, 0, None
        self.update()

    def set_peaks(self, peaks):
        self.peaks, self._background = peaks, None
        self.update()

    def set_position(self, frame: int):
        old, self.position = self._x(self.position), frame
        for x in (old, self._x(frame)):
            self.update(int(x) - 8, 0, 16, self.height())

    def _x(self, frame: int) -> float:
        last = self.item.frames - 1 if self.item else 0
        return 1 + (self.width() - 3) * frame / last if last else 1

    def resizeEvent(self, _):
        self._background = None

    def _paint_background(self):
        ratio = self.devicePixelRatio()
        self._background = QPixmap(self.size() * ratio)
        self._background.setDevicePixelRatio(ratio)
        self._background.fill(QColor("#222222"))
        if not self.item or self.item.frames < 2:
            return
        p = QPainter(self._background)
        seconds = self.item.frames / float(self.item.rate)
        step = next((s for s in self.STEPS if s / seconds * self.width() >= 72), self.STEPS[-1])
        p.setFont(QFont(theme.NUMBERS, 8))
        for s in range(0, int(seconds) + 1, step):
            x = self._x(round(s * self.item.rate))
            p.setPen(QColor("#5a5a5a"))
            p.drawLine(int(x), 0, int(x), self.RULER - 4)
            p.setPen(QColor(theme.DIM))
            p.drawText(int(x) + 4, 12, f"{s // 60}:{s % 60:02}" if s < 3600 else f"{s // 3600}:{s // 60 % 60:02}:00")
        if self.peaks is not None and len(self.peaks):
            # Place peaks by time, because sound and picture are not always the same length.
            width = self.width()
            edges = (np.arange(width + 1) * seconds * PEAKS_PER_SECOND / width).astype(int)
            half = (self.height() - self.RULER) / 2
            middle = self.RULER + half
            color = QColor(theme.KIND["audio"])
            for x in range(width):
                block = self.peaks[edges[x]:max(edges[x] + 1, edges[x + 1])]
                if len(block):
                    h = max(0.5, int(block.max()) / 255 * (half - 3))
                    p.fillRect(QRectF(x, middle - h, 1, 2 * h), color)
        p.end()

    def paintEvent(self, _):
        if self._background is None:
            self._paint_background()
        p = QPainter(self)
        p.drawPixmap(0, 0, self._background)
        if self.item and self.item.frames > 1:
            x = self._x(self.position)
            p.fillRect(QRectF(x - 1, 0, 2, self.height()), QColor(theme.MARK))
            p.fillRect(QRectF(x - 5, 0, 10, 5), QColor(theme.MARK))

    def _scrub(self, event):
        last = self.item.frames - 1
        self.moved.emit(min(max(0, round((event.position().x() - 1) / max(1, self.width() - 3) * last)), last))

    def mousePressEvent(self, event):
        if self.item and self.item.frames > 1 and event.button() == Qt.MouseButton.LeftButton:
            self.started.emit()
            self._scrub(event)

    def mouseMoveEvent(self, event):
        if self.item and self.item.frames > 1 and event.buttons() & Qt.MouseButton.LeftButton:
            self._scrub(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.ended.emit()


class Viewer(QWidget):
    """Shows either one media item or the timeline."""
    timeline_moved = Signal(int)
    timeline_wanted = Signal()
    media_wanted = Signal()
    tool_wanted = Signal(str)  # "pen", "rect" or "ellipse"
    TOOLS = (("pen", "Pen mask", "Draw a mask of any shape on the selected clip (P)"),
             ("rect", "Rectangle", "Draw a rectangular mask on the selected clip"),
             ("ellipse", "Ellipse", "Draw an elliptical mask on the selected clip"))
    QUALITY = (("Full", 1), ("Half", 2), ("Quarter", 4))

    def __init__(self, parent=None):
        super().__init__(parent)
        self.item = None  # the media on show, or None
        self.light = {}  # media id -> proxy to show for it
        self.on_timeline = False
        self.timeline_position = 0
        self.player = Player(self)
        self.preview = PreviewWidget()
        self.message = QLabel(alignment=Qt.AlignmentFlag.AlignCenter, wordWrap=True)
        self.message.setStyleSheet(f"background: {theme.SURROUND}; color: {theme.DIM}; padding: 40px; font-size: 11pt;")
        self.stack = QStackedWidget()
        self.stack.addWidget(self.message)
        self.stack.addWidget(self.preview)
        self.scrub = ScrubBar()

        self.time = QLabel("00:00:00:00")
        self.time.setProperty("role", "timecode")
        self.time.setAccessibleName("Current time")
        self.length = QLabel("")
        self.length.setProperty("role", "duration")
        self.quality = QComboBox(toolTip="Preview quality. Lower it if playback stutters.", accessibleName="Preview quality")
        for name, divisor in self.QUALITY:
            self.quality.addItem(name, divisor)
        self.volume = QSlider(Qt.Orientation.Horizontal, minimum=0, maximum=100, value=100, accessibleName="Volume")
        self.volume.setFixedWidth(90)

        self.buttons = {}
        bar = QHBoxLayout()
        bar.setContentsMargins(10, 4, 10, 8)
        bar.addWidget(self.time)
        bar.addSpacing(6)
        bar.addWidget(self.length)
        bar.addStretch(1)
        for key, icon, tip, action in (
                ("start", "start", "Go to start (Home)", lambda: self.seek(0)),
                ("back", "back", "Back one frame (Left)", lambda: self.step(-1)),
                ("play", "play", "Play or pause (Space)", self.player.toggle),
                ("forward", "forward", "Forward one frame (Right)", lambda: self.step(1)),
                ("end", "end", "Go to end (End)", self.seek_end)):
            self.buttons[key] = self._button(icon, tip, action)
            bar.addWidget(self.buttons[key])
        bar.addStretch(1)
        self.mute = self._button("sound", "Mute", None)
        self.mute.setCheckable(True)
        bar.addWidget(self.mute)
        bar.addWidget(self.volume)
        bar.addSpacing(8)
        self.shape = QToolButton(focusPolicy=Qt.FocusPolicy.NoFocus, accessibleName="Change shape",
                                 toolTip="Shape of the video. Click to make it vertical, square or wide")
        bar.addWidget(self.shape)
        self.proxies = QToolButton(focusPolicy=Qt.FocusPolicy.NoFocus)  # the window gives it its action
        self.proxies.hide()
        bar.addWidget(self.proxies)
        bar.addWidget(self.quality)

        self.tabs = QButtonGroup(self)
        head = QHBoxLayout()
        head.setContentsMargins(6, 4, 6, 4)
        for i, (text, signal) in enumerate((("Timeline", self.timeline_wanted), ("Selected media", self.media_wanted))):
            tab = QToolButton(text=text, checkable=True)
            tab.clicked.connect(signal)
            self.tabs.addButton(tab, i)
            head.addWidget(tab)
        head.addStretch(1)
        self.tools = {}
        for name, text, tip in self.TOOLS:
            tool = self.tools[name] = QToolButton(icon=theme.icon(name), text=text, toolTip=tip, checkable=True,
                                                  toolButtonStyle=Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            tool.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            tool.clicked.connect(lambda _, name=name: (self.tool_wanted.emit(name), self._show_tool(self.preview.canvas.tool)))
            head.addWidget(tool)
        self.preview.canvas.tool_changed.connect(self._show_tool)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addLayout(head)
        layout.addWidget(self.stack, 1)
        layout.addWidget(self.scrub)
        layout.addLayout(bar)

        self.player.picture.connect(self._picture)
        self.player.position_changed.connect(self._position)
        self.player.playing_changed.connect(self._playing)
        self.player.failed.connect(self._failed)
        self.player.problem.connect(self._problem)
        self.preview.problem.connect(self._problem)
        self.scrub.started.connect(self.hold)
        self.scrub.moved.connect(self.player.seek)
        self.scrub.ended.connect(self.release)
        self.volume.valueChanged.connect(self._set_volume)
        self.mute.toggled.connect(self._set_volume)
        self.quality.currentIndexChanged.connect(lambda: self.player.set_divisor(self.quality.currentData()))
        self._resume = False
        self.open(None)

    def _button(self, icon, tip, action):
        button = QToolButton(icon=theme.icon(icon), toolTip=tip, accessibleName=tip, iconSize=QSize(18, 18))
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # every action is also in the Playback menu with a key
        if action:
            button.clicked.connect(lambda: action())
        return button

    def open(self, item: MediaItem | None):
        """Show one media item."""
        self.item, self.on_timeline = item, False
        missing = item is not None and item.missing
        scene = replace(Scene.of_media(item), proxies=self.light) if item and not missing else None
        self.player.open(scene)
        self.preview.show_picture(None)
        self.scrub.set_item(item if scene else None)
        self._adapt(scene)
        if item is None:
            self.message.setText("Import media, then select it to preview it here.")
        elif missing:
            self.message.setText(f"{item.name} is missing.\nRight-click it in the media list and choose Locate file.")
        else:
            self.message.setText(item.name)
        self.stack.setCurrentIndex(1 if scene and item.kind != "audio" else 0)

    def show_timeline(self, scene: Scene):
        """Show the timeline, or an edited version of it."""
        scene = replace(scene, proxies=self.light)
        if self.on_timeline and self.player.scene:
            self.player.update(scene)
        else:
            self.item, self.on_timeline = None, True
            self.player.open(scene, self.timeline_position, past_end=True)
            self.preview.show_picture(None)
            self.scrub.set_item(None)
        self._adapt(scene)
        self.stack.setCurrentIndex(1)

    def use_proxies(self, paths: dict):
        """Show these light copies from now on, keeping the place."""
        if paths != self.light:
            self.light = dict(paths)
            if self.player.scene:
                self.player.update(replace(self.player.scene, proxies=self.light))

    def _adapt(self, scene: Scene | None):
        self.tabs.button(0 if self.on_timeline else 1).setChecked(True)
        if not self.on_timeline:
            self.preview.canvas.reset_view()
        self.preview.canvas.setVisible(self.on_timeline and not self.player.playing)
        for button in self.tools.values():
            button.setVisible(self.on_timeline)
        self.scrub.setVisible(not self.on_timeline)  # the timeline itself does this job
        playable = scene is not None and scene.frames > 1
        for button in self.buttons.values():
            button.setEnabled(playable)
        self.length.setText(f"/ {timecode(scene.frames, scene.rate)}" if playable else "")
        self._position(self.player.position)

    def _show_tool(self, active: str):
        for name, button in self.tools.items():
            button.setChecked(name == active)

    def step(self, frames: int):
        self.player.pause()
        self.player.seek(self.player.position + frames)

    def seek(self, frame: int):
        self.player.seek(frame)

    def seek_end(self):
        self.player.pause()
        self.player.seek(self.player.last)

    def _picture(self, picture):
        self.preview.show_picture(picture)

    def _position(self, frame: int):
        if self.on_timeline:
            self.timeline_position = frame
            self.timeline_moved.emit(frame)
        else:
            self.scrub.set_position(frame)
        self.time.setText(timecode(frame, self.player.scene.rate) if self.player.scene else "00:00:00:00")

    def _playing(self, playing: bool):
        self.buttons["play"].setIcon(theme.icon("pause" if playing else "play"))
        self.preview.canvas.setVisible(self.on_timeline and not playing)  # handles would only be in the way

    def _failed(self, message: str):
        self.message.setText(f"{self.item.name if self.item else 'The timeline'} could not be played.\n{message}")
        self.stack.setCurrentIndex(0)

    def _problem(self, message: str):
        self.window().statusBar().showMessage(f"Playback problem: {message}", 10_000)

    def hold(self):
        """Pause while the user drags the position."""
        self._resume = self.player.playing
        self.player.pause()

    def release(self):
        if self._resume:
            self.player.play()
        self._resume = False

    def _set_volume(self):
        muted = self.mute.isChecked()
        self.mute.setIcon(theme.icon("muted" if muted else "sound"))
        self.player.output.volume = 0.0 if muted else (self.volume.value() / 100) ** 2  # closer to how loudness feels
