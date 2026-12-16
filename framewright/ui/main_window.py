"""The main window: menus, panels and the life of a project."""
import logging
import os
import threading
from dataclasses import replace
from functools import partial
from pathlib import Path

from PySide6.QtCore import QByteArray, QPointF, QRectF, QSettings, QStandardPaths, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QFontDatabase, QGuiApplication, QKeySequence
from PySide6.QtWidgets import (QDockWidget, QFileDialog, QHBoxLayout, QLabel, QMainWindow, QMenu, QMessageBox, QSizePolicy, QTabWidget,
                               QToolBar, QToolButton, QVBoxLayout, QWidget)

from .. import APP_NAME, VERSION
from ..core import animation as A
from ..core import project as P
from ..core import subtitles as S
from ..core import timeline as T
from ..core.recovery import Recovery
from ..export.exporter import ExportQueue
from ..media import listen as L
from ..media import faces, online, proxies, speech, tracking, voices, watch
from ..media.decode import HARDWARE
from ..media.previews import thumbnail, waveform
from ..media.probe import AUDIO_EXT, IMAGE_EXT, MEDIA_EXT, VIDEO_EXT, probe
from ..render.filters import FILTERS
from ..render.grade import read_cube
from ..render.layout import crop_box, followed, placement, straightened
from ..render.motions import MOVES
from ..render.scene import Scene, SceneVideo, offline_media
from ..render import reframe
from ..render.text import preset_clip
from ..system import DECODER, FILES, reveal
from . import theme
from .captions import CaptionsDialog
from .crop import CropDialog, cropped
from .export_dialog import ExportDialog, ExportProgress
from .graph import Graph
from .inspector import Inspector
from .jobs import Jobs
from .mixer import Mixer, Scopes
from .online import OnlinePanel, StockPanel
from .panels import Details, EffectsPanel, GuideDialog, Library, MediaPanel, ProjectDialog, ShortcutsDialog
from .reframe import ReframeDialog
from .speak import RecordDialog, SpeakDialog
from .timeline import Timeline, new_clip
from .viewer import Viewer

log = logging.getLogger(__name__)
AUTOSAVE_MS = 20_000
LAYOUT = 5  # raise when panels are added, so older saved layouts are not used
FREEZE_SECONDS = 2
PROJECT_FILTER = f"{APP_NAME} project (*{P.EXTENSION})"


def _patterns(extensions) -> str:
    return " ".join(f"*{e}" for e in sorted(extensions))


class MainWindow(QMainWindow):
    task_moved = Signal(float)  # progress of the background task, from its thread
    proxy_made = Signal(str, str)  # media id and path, from the same thread
    download_moved = Signal(str, object)  # id of a sound, share from 0 to 1

    def __init__(self, data: Path):
        super().__init__()
        self.cache = data / "cache"
        self.settings = QSettings(str(data / "settings.ini"), QSettings.Format.IniFormat)
        self.recovery = Recovery(data / "recovery")
        self.models = data / "models"  # for speech, downloaded when first used
        self.jobs = Jobs(self)
        self.project = P.Project()
        self.history = T.History()
        self.copied = []
        self.path = None
        self.dirty = False
        self._recovery_due = False
        self._importing = self._import_batch = 0
        self._failures = []
        self._shown = None  # what the viewer last got from the timeline
        self.mask_id = self.tracker_id = ""  # the mask or tracking being edited in the preview
        self._stop_task = None  # set this event to stop the background task. None when there is no such task
        self._fonts = {}  # font file -> its families, of those added in this run
        self._speed_edit = None  # (clip ids, tracks before, tracks after) of the last speed change
        self._pick = None  # what to do with the next colour picked

        self.viewer = Viewer()
        self.media = MediaPanel()
        self.effects, self.transitions = EffectsPanel("effect"), EffectsPanel("transition")
        self.texts, self.layers, self.stickers = EffectsPanel("text"), EffectsPanel("layer"), EffectsPanel("sticker")
        self.online, self.stock = OnlinePanel(self.jobs), StockPanel(self.jobs)
        self.stock_folder = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.MoviesLocation)) / "Framewright"
        self.music_folder = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.MusicLocation)) / "Framewright"
        self.filters, self.motions = EffectsPanel("filter"), EffectsPanel("motion")
        self.library = Library({"Media": ("video", self.media), "Stock": ("shop", self.stock), "Audio": ("audio", self.online), "Text": ("text", self.texts),
                                "Stickers": ("sticker", self.stickers),
                                "Effects": ("effects", self.effects), "Transitions": ("transition", self.transitions),
                                "Filters": ("filter", self.filters), "Animations": ("animate", self.motions), "Layers": ("layers", self.layers)})
        self.mixer, self.scopes = Mixer(self.viewer.player.levels), Scopes(self.viewer.preview)
        self.graph = Graph()
        self.details = Details()
        self.timeline = Timeline()
        self.timeline.images = self.media.images
        self.exports = ExportQueue(self)
        self.export_progress, self.task_progress = ExportProgress(), ExportProgress()
        self.setCentralWidget(self.viewer)
        self._build_docks()
        self._build_menus()
        self.statusBar().addPermanentWidget(self.task_progress)
        self.statusBar().addPermanentWidget(self.export_progress)
        self.setAcceptDrops(True)
        self.resize(1440, 860)
        self._default_layout = self.saveState(LAYOUT)
        self.restoreGeometry(self.settings.value("geometry", QByteArray()))
        self.restoreState(self.settings.value("layout", QByteArray()), LAYOUT)

        self.viewer.preview.failed.connect(lambda message: QMessageBox.critical(
            self, "Preview unavailable", f"The graphics driver could not start the preview. Updating it may help.\n\n"
                                         f"{message}"))
        self.media.selected.connect(self._select)
        self.media.import_clicked.connect(self.import_dialog)
        self.media.locate.connect(self.locate)
        self.media.reveal.connect(self._reveal)
        self.media.remove.connect(self._remove)
        self.details.locate.connect(self.locate)
        self.media.add_to_timeline.connect(self._append)
        self.media.move_to_folder.connect(self._move_to_folder)
        self.media.make_proxies.connect(self.make_proxies)
        self.proxy_made.connect(self._got_proxy)
        self.viewer.player.struggling.connect(self._suggest_proxies)
        self.details.edit_project.connect(self.edit_project)
        self.viewer.tool_wanted.connect(self._use_tool)
        for panel in (self.effects, self.transitions, self.filters, self.motions, self.texts, self.layers, self.stickers):
            panel.draw = self.viewer.preview.sample
            panel.chosen.connect((lambda name: self._add_new(name, self.timeline.playhead, "")) if panel in (self.texts, self.layers, self.stickers) else
                                 self._apply_to_selection)
            panel.command.connect(lambda name: self._command(name, None))
        self.online.volume = lambda: self.viewer.player.output.volume
        for page in (self.online, self.stock):
            page.wanted.connect(partial(self.add_online, page))
            page.credits_wanted.connect(self.copy_credits)
            self.download_moved.connect(page.show_progress)
        self.online.own_wanted.connect(self._show_own_audio)
        self.online.record_wanted.connect(self.record_voice)
        self.online.speak_wanted.connect(self.speak)
        self.online.listening.connect(self.viewer.player.pause)
        self.viewer.player.playing_changed.connect(lambda on: on and self.online.stop())
        self.viewer.shape.clicked.connect(self.reframe)
        self.mixer.changed.connect(lambda track, field, value: self._commit(
            {"gain": "Track volume", "pan": "Track pan"}.get(field, "Track"), ("mixer", track, field) if field in ("gain", "pan") else None,
            tracks=T.set_track(self.project.tracks, track, **{field: value})))
        self.task_progress.cancel.connect(lambda: self._stop_task and self._stop_task.set())
        self.task_moved.connect(self.task_progress.set)
        self.graph.edit.connect(self._edit_clips)
        self.graph.seek.connect(self.viewer.seek)
        canvas = self.canvas = self.viewer.preview.canvas
        canvas.edit.connect(self._edit_clips)
        canvas.picked.connect(self._pick_clip)
        canvas.mask_drawn.connect(self._add_mask)
        canvas.mask_closed.connect(lambda: self._choose_mask(""))
        canvas.track_drawn.connect(self._start_tracking)
        canvas.tracker_closed.connect(lambda: self._choose_tracker(""))
        canvas.color_picked.connect(self._pick_color)
        self.viewer.timeline_wanted.connect(self.show_timeline)
        self.viewer.media_wanted.connect(lambda: self._select(self.media.current()))
        self.viewer.timeline_moved.connect(self._moved)
        self.viewer.player.playing_changed.connect(lambda playing: playing or self._moved(self.viewer.timeline_position))
        t = self.timeline
        t.edited.connect(lambda label, tracks: self._commit(label, tracks=tracks))
        t.activated.connect(self.show_timeline)
        t.seek.connect(self.viewer.seek)
        t.scrub_started.connect(self.viewer.hold)
        t.scrub_ended.connect(self.viewer.release)
        t.selection_changed.connect(self._show_details)
        t.effect_dropped.connect(self._drop_effect)
        t.media_dropped.connect(self._drop_media)
        t.new_dropped.connect(self._add_new)
        t.opened.connect(self._open_clip)
        t.menu_wanted.connect(lambda where: self.clip_menu.exec(where))
        self.exports.started.connect(lambda s: self.export_progress.begin(s.path.name, len(self.exports.waiting)))
        self.exports.progress.connect(self.export_progress.set)
        self.exports.finished.connect(self._exported)
        self.export_progress.cancel.connect(self.exports.cancel)
        self._autosave = QTimer(self, interval=AUTOSAVE_MS)
        self._autosave.timeout.connect(self.autosave)
        self._autosave.start()
        self._show_project()

    # --- construction ------------------------------------------------------------------------------------------------

    def _dock(self, name: str, title: str, widget: QWidget, area) -> QDockWidget:
        dock = QDockWidget(title, self, objectName=name)
        dock.setWidget(widget)
        self.addDockWidget(area, dock)
        for signal in (dock.dockLocationChanged, dock.topLevelChanged, dock.visibilityChanged):
            signal.connect(lambda *_: self._dock_titles.start(0))
        return dock

    def _show_titles(self):
        """A panel that is one of several tabs has its name on the tab already."""
        for dock in self.docks:
            tabbed = bool(self.tabifiedDockWidgets(dock)) and not dock.isFloating()
            if tabbed != (dock.titleBarWidget() is not None):
                dock.setTitleBarWidget(QWidget() if tabbed else None)

    def _build_docks(self):
        self._dock_titles = QTimer(self, singleShot=True)
        self._dock_titles.timeout.connect(self._show_titles)
        self.setCorner(Qt.Corner.BottomLeftCorner, Qt.DockWidgetArea.BottomDockWidgetArea)
        self.setCorner(Qt.Corner.BottomRightCorner, Qt.DockWidgetArea.BottomDockWidgetArea)
        left = self._dock("library", "Library", self.library, Qt.DockWidgetArea.LeftDockWidgetArea)
        right = self._dock("details", "Details", self.details, Qt.DockWidgetArea.RightDockWidgetArea)
        self.timeline_bar = QToolBar()
        holder = QWidget()
        layout = QVBoxLayout(holder)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.timeline_bar)
        self.inside = QWidget()  # only shown while a compound clip is open
        row = QHBoxLayout(self.inside)
        row.setContentsMargins(6, 2, 6, 2)
        leave = QToolButton(text="Back to the main timeline", icon=theme.icon("left"), toolTip="Close this compound clip",
                            toolButtonStyle=Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        leave.clicked.connect(lambda: self._enter(P.MAIN))
        self.inside_name = QLabel()
        self.inside_name.setStyleSheet(f"color: {theme.MARK};")
        row.addWidget(leave)
        row.addWidget(self.inside_name)
        row.addStretch(1)
        self.inside.hide()
        layout.addWidget(self.inside)
        layout.addWidget(self.timeline, 1)
        bottom = self._dock("timeline", "Timeline", holder, Qt.DockWidgetArea.BottomDockWidgetArea)
        graph = self._dock("keyframes", "Keyframes", self.graph, Qt.DockWidgetArea.BottomDockWidgetArea)
        mixer = self._dock("mixer", "Mixer", self.mixer, Qt.DockWidgetArea.BottomDockWidgetArea)
        scopes = self._dock("scopes", "Scopes", self.scopes, Qt.DockWidgetArea.LeftDockWidgetArea)
        self.tabifyDockWidget(bottom, graph)
        self.tabifyDockWidget(graph, mixer)
        self.tabifyDockWidget(left, scopes)
        bottom.raise_()
        left.raise_()
        self.setTabPosition(Qt.DockWidgetArea.AllDockWidgetAreas, QTabWidget.TabPosition.North)
        self.docks = [left, right, bottom, graph, mixer, scopes]
        self.resizeDocks([left, right], [340, 370], Qt.Orientation.Horizontal)
        self.resizeDocks([bottom], [330], Qt.Orientation.Vertical)

    def _switch(self, menu, text, name, slot) -> QAction:
        """A menu entry that is on or off, and remembered."""
        action = QAction(text, self, checkable=True, checked=self.settings.value(f"use/{name}", True, bool))
        action.toggled.connect(lambda on: (self.settings.setValue(f"use/{name}", on), slot()))
        menu.addAction(action)
        return action

    def _action(self, menu, text, slot, shortcut=None) -> QAction:
        action = QAction(text, self)
        if shortcut:
            action.setShortcut(shortcut)
        action.triggered.connect(lambda: slot())
        menu.addAction(action)
        return action

    def _build_menus(self):
        file = self.menuBar().addMenu("&File")
        new = self._action(file, "&New project…", self.new_project, "Ctrl+N")
        open_ = self._action(file, "&Open project…", self.open_dialog, "Ctrl+O")
        self.recent = file.addMenu("Open &recent")
        self.recent.aboutToShow.connect(self._fill_recent)
        file.addSeparator()
        save = self._action(file, "&Save", self.save, "Ctrl+S")
        self._action(file, "Save &as…", self.save_as, "Ctrl+Shift+S")
        self._action(file, "Project se&ttings…", self.edit_project)
        self._action(file, "C&hange shape…", self.reframe)
        file.addSeparator()
        self._action(file, "&Import media…", self.import_dialog, "Ctrl+I")
        export = self._action(file, "&Export…", self.export_dialog, "Ctrl+E")
        file.addSeparator()
        self._action(file, "E&xit", self.close, "Ctrl+Q")

        self._build_edit_menu()
        clip = self.menuBar().addMenu("&Clip")
        for tool, text, keys in (("pen", "Draw a mask with the &pen", "P"), ("rect", "Draw a &rectangle mask", None),
                                 ("ellipse", "Draw an &ellipse mask", None)):
            self._action(clip, text, partial(self._use_tool, tool), keys).setIcon(theme.icon(tool))
        clip.addSeparator()
        reverse = self._action(clip, "Re&verse", self.reverse)
        freeze = self._action(clip, "&Freeze frame", self.freeze, "Shift+F")
        shots = self._action(clip, "Split into sce&nes", self.split_scenes)
        self._action(clip, "Sta&bilise", lambda: self.stabilise("normal"))
        self._action(clip, "Blur &faces", lambda: self.hide_faces("gaussian_blur"))
        self._action(clip, "Remove bac&kground", self.remove_background)
        clip.addSeparator()
        self._action(clip, "Reset position and &size", self._reset_position)
        clip.addSeparator()
        for mode, text in (("point", "Track a p&oint"), ("object", "Track an o&bject"), ("planar", "Track a flat &surface")):
            self._action(clip, text, partial(self._use_tool, f"track {mode}")).setIcon(theme.icon(mode))
        clip.addSeparator()
        nest = self._action(clip, "Make &compound clip", self.nest, "Alt+G")
        self._action(clip, "Back to the main &timeline", lambda: self._enter(P.MAIN))
        add = self.menuBar().addMenu("&Insert")
        self._action(add, "&Text", lambda: self._add_new("text plain", self.timeline.playhead, ""), "T").setIcon(theme.icon("text"))
        self._action(add, "&Adjustment layer", lambda: self._add_new("layer adjust", self.timeline.playhead, "")).setIcon(theme.icon("layers"))
        self._action(add, "S&olid colour", lambda: self._add_new("layer solid", self.timeline.playhead, ""))
        add.addSeparator()
        self._action(add, "&Record voice…", self.record_voice).setIcon(theme.icon("mic"))
        self._action(add, "Text to s&peech…", self.speak)
        add.addSeparator()
        self._action(add, "&Import subtitles (SRT)…", self.import_subtitles)
        self._action(add, "&Export subtitles (SRT)…", self.export_subtitles)
        self._action(add, "Make &captions from speech…", self.make_captions)
        self.clip_menu.addSeparator()
        self.clip_menu.addActions([reverse, freeze, shots, nest])
        play = self.menuBar().addMenu("&Playback")
        v = self.viewer
        self._action(play, "&Play or pause", v.player.toggle, "Space")
        play.addSeparator()
        self._action(play, "&Forward one frame", lambda: v.step(1), "Right")
        self._action(play, "&Back one frame", lambda: v.step(-1), "Left")
        self._action(play, "Forward 10 frames", lambda: v.step(10), "Shift+Right")
        self._action(play, "Back 10 frames", lambda: v.step(-10), "Shift+Left")
        self._action(play, "Go to &start", lambda: v.seek(0), "Home")
        self._action(play, "Go to &end", v.seek_end, "End")
        play.addSeparator()
        self._action(play, "&Make proxies for large footage", self.make_proxies)
        self.use_proxies = self._switch(play, "Use pro&xies in the preview", "proxies", self._show_proxies)
        self.use_proxies.setIconText("Proxies")
        self.use_proxies.setToolTip("Play light copies of large footage. Exports always use the original files.")
        v.proxies.setDefaultAction(self.use_proxies)
        self._action(play, "&Delete proxies…", self.delete_proxies)
        play.addSeparator()
        self.use_hardware = self._switch(play, "Decode with the &graphics card", "hardware", self._set_hardware)
        self._set_hardware()

        view = self.menuBar().addMenu("&View")
        for dock in self.docks:
            view.addAction(dock.toggleViewAction())
        view.addSeparator()
        self._action(view, "&Fit picture in the preview", self.viewer.preview.canvas.reset_view)
        self._action(view, "&Reset layout", lambda: self.restoreState(self._default_layout, LAYOUT))

        help_ = self.menuBar().addMenu("&Help")
        self._action(help_, "&Guide", lambda: GuideDialog(self).exec())
        self._action(help_, "&Keys and mouse", lambda: ShortcutsDialog(self._shortcuts(), self).exec(), "F1")
        self._action(help_, f"&About {APP_NAME}", lambda: QMessageBox.about(
            self, f"About {APP_NAME}", f"{APP_NAME} {VERSION}\n\nBuilt with Qt, FFmpeg, ModernGL, NumPy, OpenCV, PortAudio, ONNX Runtime, CTranslate2 and winrt.\n"
            "Free for everyone, under the MIT licence. The licences of the other parts are in the folder \"licences\" where the app is installed."))

        bar = self.addToolBar("Project")
        bar.setObjectName("project")
        bar.setMovable(False)
        for action, label in ((new, "New"), (open_, "Open"), (save, "Save")):
            action.setIconText(label)
            bar.addAction(action)
        bar.addSeparator()
        bar.addAction(self.undo_action)
        bar.addAction(self.redo_action)

        def spacer():
            space = QWidget()
            space.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
            return space
        self.title = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
        for widget in (spacer(), self.title, spacer()):
            bar.addWidget(widget)
        export.setIconText("Export")
        bar.addAction(export)
        bar.widgetForAction(export).setProperty("primary", "yes")

    def _shortcuts(self) -> list[tuple[str, str]]:
        return [(", ".join(k.toString() for k in action.shortcuts()), action.text().replace("&", "").rstrip("…"))
                for action in self.findChildren(QAction) if action.parent() is self and action.shortcuts()]

    def _build_edit_menu(self):
        """The same actions serve the menu, the timeline's toolbar and its right-click menu."""
        edit = self.menuBar().addMenu("&Edit")
        here = Qt.ShortcutContext.WidgetShortcut  # only while the timeline has focus; lists and boxes use these keys too
        t = self.timeline

        def add(text, slot, keys=None, icon=None, local=False, toggle=None):
            action = self._action(edit, text, slot)
            action.setShortcuts([QKeySequence(k) for k in (keys or "").split()])
            if icon:
                action.setIcon(theme.icon(icon))
            if local:
                action.setShortcutContext(here)
                t.addAction(action)
            if toggle is not None:
                action.setCheckable(True)
                action.setChecked(toggle)
            action.setToolTip(text.replace("&", "") + (f" ({keys.split()[0]})" if keys else ""))
            return action

        self.undo_action = add("Undo", lambda: self._step_history(self.history.undo), "Ctrl+Z", "undo")
        self.redo_action = add("Redo", lambda: self._step_history(self.history.redo), "Ctrl+Y Ctrl+Shift+Z", "redo")
        edit.addSeparator()
        cut = add("Cut", self.cut, "Ctrl+X")
        copy = add("Copy", self.copy, "Ctrl+C")
        paste = add("Paste at playhead", self.paste, "Ctrl+V")
        twice = add("Duplicate", self.duplicate, "Ctrl+D")
        every = add("Select all clips", lambda: t.select({c.id for x in self.project.tracks for c in x.clips}),
                    "Ctrl+A", local=True)
        edit.addSeparator()
        split = add("Split at playhead", self.split, "S", "split")
        crop = add("Crop and straighten…", self.crop, "C", "crop")
        delete = add("Delete", lambda: self.delete(t.ripple), "Delete", "trash", local=True)
        close = add("Delete and close gap", lambda: self.delete(True), "Shift+Delete", "ripple", local=True)
        edit.addSeparator()
        group = add("Group", lambda: self._group(True), "Ctrl+G")
        ungroup = add("Ungroup, or unlink sound", lambda: self._group(False), "Ctrl+Shift+G")
        edit.addSeparator()
        marker = add("Add or remove marker", self.toggle_marker, "M", "marker")
        add("Previous cut or marker", lambda: self._jump(-1), "Up", local=True)
        add("Next cut or marker", lambda: self._jump(1), "Down", local=True)
        edit.addSeparator()
        self.snap_action = add("Snapping", lambda: setattr(t, "snapping", self.snap_action.isChecked()), "N", "magnet",
                               toggle=True)
        self.ripple_action = add("Close gaps while trimming and deleting",
                                 lambda: setattr(t, "ripple", self.ripple_action.isChecked()), "R", "ripple", toggle=False)
        edit.addSeparator()
        closer = add("Zoom in", lambda: t.zoom_by(1.5), "Ctrl+= =", "plus")
        wider = add("Zoom out", lambda: t.zoom_by(1 / 1.5), "Ctrl+- -", "minus")
        fit = add("Show whole timeline", t.zoom_to_fit, "Shift+Z", "fit")

        for action in (split, delete, crop, marker, None, self.snap_action, self.ripple_action, None, wider, closer, fit):
            self.timeline_bar.addAction(action) if action else self.timeline_bar.addSeparator()
        for action, label in ((split, "Split"), (delete, "Delete"), (crop, "Crop"), (marker, "Marker"), (self.snap_action, "Snap"),
                              (self.ripple_action, "Close gaps")):
            action.setIconText(label)
            self.timeline_bar.widgetForAction(action).setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.clip_menu = QMenu(self)
        for action in (split, crop, None, cut, copy, paste, twice, every, None, delete, close, None, group, ungroup):
            self.clip_menu.addAction(action) if action else self.clip_menu.addSeparator()

    # --- project -----------------------------------------------------------------------------------------------------

    def _show_project(self):
        self._update_title()
        self._load_fonts()
        self.mixer.show_project(self.project)
        self._show_inside()
        self.media.images.clear()
        self.timeline.peaks.clear()
        self.timeline.select(set())
        self.media.set_media(self.project.media)
        self.timeline.show_project(self.project)
        self.viewer.timeline_position = 0
        self._shown = None
        self.viewer.open(None)
        self.show_timeline()
        self._show_details()
        for item in self.project.media:
            self._load_previews(item)
        QTimer.singleShot(0, self.timeline.zoom_to_fit)

    def reframe(self):
        """Make the whole project vertical, square or wide."""
        project = self.project
        dialog = ReframeDialog(project.width, project.height, self)
        if not dialog.exec():
            return
        size, mode, centres, before = dialog.size_, dialog.mode.currentData(), {}, project.tracks
        waiting = [w for w in reframe.windows(project, size, mode) if not w.item.missing]

        def finish():
            self._commit("Change shape", **reframe.reframed(project, size, mode, centres))
            self.show_timeline()
            self.statusBar().showMessage(f"The video is now {size[0]} × {size[1]}. Look through it, and undo if you want it back as it was.", 10_000)

        def work(stop, progress):
            for i, w in enumerate(waiting):
                centres[w.clip.id] = watch.subject(w.item, project.rate, w.clip, w.across, w.share, w.crop, stop,
                                                   lambda done, i=i: progress((i + done) / len(waiting)))

        def ready(_):
            if project.tracks != before:
                QMessageBox.information(self, "Not changed", "The timeline was edited while the videos were being watched. Change the shape again.")
            else:
                finish()
        if waiting:
            self._run_task("videos", work, ready, "Shape not changed", "Watching the")
        else:
            finish()

    def _update_title(self):
        a, b = self.project.width, self.project.height
        self.viewer.shape.setText(next((s for s in reframe.SHAPES if reframe.frame_size(s, a, b) == (a, b)), f"{a} × {b}"))
        self.setWindowTitle(f"{self.project.name}[*] - {APP_NAME}")
        self.setWindowModified(self.dirty)
        self.title.setText(self.project.name + (", not saved" if self.dirty else ""))
        for action, word, label in ((self.undo_action, "Undo", self.history.undo_label),
                                    (self.redo_action, "Redo", self.history.redo_label)):
            action.setEnabled(bool(label))
            action.setText(f"{word} {label.lower()}" if label else word)

    def _changed(self):
        self.dirty = self._recovery_due = True
        self._update_title()

    def _commit(self, label: str, key=None, **changes):
        """Make one undoable change to the project."""
        if all(getattr(self.project, name) == value for name, value in changes.items()):
            return
        self.history.record(self.project, label, key)
        for name, value in changes.items():
            setattr(self.project, name, value)
        self._refresh()

    def _step_history(self, step):
        media = self.project.media
        step(self.project)
        if self.project.media != media:
            self.media.set_media(self.project.media)
            if self.viewer.item and self.viewer.item not in self.project.media:
                self.show_timeline()
        self._refresh()

    def _refresh(self):
        """Bring every panel up to date after a change."""
        self._changed()
        self.timeline.show_project(self.project)
        self.mixer.show_project(self.project)
        self._show_inside()
        if self.viewer.on_timeline:
            self.show_timeline()
        self._show_details()

    def show_timeline(self):
        p = self.project
        shown = ([(t.kind, t.clips, t.muted, t.solo, t.gain, t.pan) for t in p.tracks], [(m.id, m.path) for m in p.media],
                 p.width, p.height, p.rate, p.open, p.sequences)
        if not self.viewer.on_timeline or shown != self._shown:  # renaming or resizing a track changes no picture
            self._shown = shown
            self.viewer.show_timeline(Scene.of_project(p))

    def _show_details(self):
        clips, frame = self.timeline.selected_clips(), self.timeline.playhead
        if self.mask_id not in {m.id for c in clips for m in c.masks}:
            self.mask_id = ""
        if self.tracker_id not in {t.id for c in clips for t in c.trackers}:
            self.tracker_id = ""
        page, shape = self.details.widget(), Inspector.shape(clips, self.mask_id, self.tracker_id)
        if not clips:
            self.details.show_item(self.viewer.item, self.project)
        elif isinstance(page, Inspector) and page.shape(page.clips, page.mask_id, page.tracker_id) == shape:
            page.refresh(clips, self.project, frame)
        else:
            same = isinstance(page, Inspector) and {c.id for c in page.clips} == {c.id for c in clips}
            page = Inspector(clips, self.project, frame, self.mask_id, self.tracker_id)
            page.edit.connect(self._edit_clips)
            page.seek.connect(self.viewer.seek)
            page.tool_wanted.connect(self._use_tool)
            page.mask_chosen.connect(self._choose_mask)
            page.pick_wanted.connect(self._want_color)
            page.tracker_chosen.connect(self._choose_tracker)
            page.command.connect(self._command)
            self.details.show_page(page, keep_position=same)
        self.graph.show_clips(clips, frame)
        self._show_handles()

    def _moved(self, frame: int):
        playing = self.viewer.player.playing
        self.timeline.set_playhead(frame, follow=playing)
        if not playing and self.timeline.selection:  # the panels catch up when playback stops
            self._show_details()

    def _command(self, name: str, value):
        """What a button in a panel asks for."""
        {"speed": lambda: self._set_speed(value), "reverse": self.reverse, "freeze": self.freeze, "font": self.add_font,
         "same_style": lambda: self._same_style(value), "lut": lambda: self.choose_lut(value), "duck": lambda: self.duck(value),
         "beats": self.find_beats, "track": lambda: self._track_again(*value), "track_mask": lambda: self._track_mask(value),
         "attach_text": lambda: self._attach_text(value), "import_srt": self.import_subtitles, "export_srt": self.export_subtitles,
         "captions": self.make_captions, "crop": self.crop, "steady": lambda: self.stabilise(value), "faces": lambda: self.hide_faces(value), "speak": self.speak}[name]()

    def _show_handles(self):
        """Put handles on the selected clip that is under the playhead."""
        frame = self.timeline.playhead
        clip = next((c for t in self.project.tracks if t.kind == "video" and not t.locked and not t.muted for c in t.clips
                     if c.id in self.timeline.selection and c.start <= frame < c.end), None)
        size = self.project.width, self.project.height
        if clip is None:
            self.canvas.show_clip(None, 0, (16, 9), size, "")
            return
        n, scene = frame - clip.start, Scene.of_project(self.project)
        layer = scene.layer(clip, n)
        self.canvas.show_clip(clip, n, scene.size(clip, n), size, self.mask_id, self.tracker_id, layer.follow,
                              {m.id: m.values.get("follow") for m in layer.masks})

    def _use(self, project: P.Project, path: Path | None, dirty=False):
        self.project, self.path, self.dirty, self._recovery_due = project, path, dirty, dirty
        self.recovery.clear()
        self.history = T.History()
        self._importing, self._failures = 0, []
        self.media.proxies.clear()
        self._show_proxies()
        self._show_project()

    def _confirm_leave(self) -> bool:
        """Offer to save. False means stay."""
        if not self.dirty:
            return True
        B = QMessageBox.StandardButton
        answer = QMessageBox.question(self, APP_NAME, f"Save changes to {self.project.name}?",
                                      B.Save | B.Discard | B.Cancel, B.Save)
        return self.save() if answer == B.Save else answer == B.Discard

    def new_project(self):
        if not self._confirm_leave():
            return
        project = P.Project()
        dialog = ProjectDialog(project, "New project", "Create project", self)
        if dialog.exec():
            dialog.apply(project)
            self._use(project, None)

    def edit_project(self):
        dialog = ProjectDialog(self.project, "Project settings", "Apply", self)
        if dialog.exec():
            new = replace(self.project)
            dialog.apply(new)
            factor = new.rate / self.project.rate
            def fit(x):  # a sequence, or the project with the one that is open
                return {"tracks": T.rescale(x.tracks, factor), "markers": tuple(sorted({round(m * factor) for m in x.markers}))} \
                    if factor != 1 else {}
            self._commit("Project settings", name=new.name, width=new.width, height=new.height, rate=new.rate, **{
                "tracks": self.project.tracks, "markers": self.project.markers, **fit(self.project),
                "sequences": tuple(replace(s, **fit(s)) for s in self.project.sequences)})

    def open_dialog(self):
        if self._confirm_leave():
            name, _ = QFileDialog.getOpenFileName(self, "Open project", self._folder("project"), PROJECT_FILTER)
            if name:
                self._load(Path(name))

    def open_path(self, path: Path):
        if self._confirm_leave():
            self._load(path)

    def _load(self, path: Path):
        try:
            project = P.load(path)
        except P.ProjectError as e:
            try:
                project = P.load(P.backup(path))
            except P.ProjectError:
                QMessageBox.critical(self, "Project not opened", f"{path.name}\n\n{e}")
                return
            if QMessageBox.question(self, "Project not opened", f"{path.name}\n\n{e}\n\nOpen the version from before the last save "
                                    "instead?") != QMessageBox.StandardButton.Yes:
                return
            self._use(project, path, dirty=True)
        else:
            self._use(project, path)
        self._remember(path)
        missing = sum(i.missing for i in project.media)
        if missing:
            self.statusBar().showMessage(f"{missing} media file{'s are' if missing > 1 else ' is'} missing. "
                                         "Right-click one and choose Locate file.", 15_000)

    def save(self) -> bool:
        return self._save_to(self.path) if self.path else self.save_as()

    def save_as(self) -> bool:
        start = str(self.path or Path(self._folder("project")) / (self.project.name + P.EXTENSION))
        name, _ = QFileDialog.getSaveFileName(self, "Save project", start, PROJECT_FILTER)
        if not name:
            return False
        path = Path(name)
        return self._save_to(path if path.suffix.lower() == P.EXTENSION else path.with_name(path.name + P.EXTENSION))

    def _save_to(self, path: Path) -> bool:
        if self.path is None and self.project.name == P.Project.name:
            self.project.name = path.stem
        try:
            P.save(self.project, path)
        except OSError as e:
            QMessageBox.critical(self, "Project not saved", f"{path}\n\n{e.strerror or e}\n\nYour work is still open. "
                                                            "Try another folder.")
            return False
        self.path, self.dirty, self._recovery_due = path, False, False
        self.recovery.clear()
        self._remember(path)
        self._update_title()
        self.statusBar().showMessage(f"Saved {path}", 5000)
        return True

    def autosave(self):
        if not self._recovery_due:
            return
        try:
            self.recovery.write(self.project, self.path)
            self._recovery_due = False
        except OSError as e:
            log.exception("Autosave failed")
            self.statusBar().showMessage(f"Autosave failed: {e.strerror or e}. Save your project now.")

    def offer_recovery(self):
        """Ask about work left by a crash. Anything not restored or discarded is offered again next time."""
        for file in self.recovery.orphans():
            try:
                project, saved = Recovery.read(file)
            except P.ProjectError:
                log.exception("Unreadable recovery file %s", file)
                file.replace(file.with_suffix(".damaged"))
                continue
            box = QMessageBox(QMessageBox.Icon.Question, "Recover unsaved work",
                              f"{APP_NAME} closed unexpectedly while {project.name} had unsaved changes.", parent=self)
            restore = box.addButton("Restore", QMessageBox.ButtonRole.AcceptRole)
            discard = box.addButton("Discard", QMessageBox.ButtonRole.DestructiveRole)
            box.addButton("Decide later", QMessageBox.ButtonRole.RejectRole)
            box.exec()
            if box.clickedButton() is restore:
                self._use(project, saved, dirty=True)
                self.autosave()  # ours is on disk before the old copy goes
                if not self._recovery_due:
                    file.unlink()
                return
            if box.clickedButton() is discard:
                file.unlink()

    # --- timeline edits ----------------------------------------------------------------------------------------------

    def _edit(self, label: str, tracks, select: set[str] | None = None):
        self._commit(label, tracks=tracks)
        if select is not None:
            self.timeline.select(select)
        self.show_timeline()

    def _drop_media(self, ids: list[str], frame: int, track_id: str):
        tracks, added = self.project.tracks, set()
        for item in (m for i in ids for m in self.project.media if m.id == i):
            tracks, new = T.insert(tracks, item, frame, self.project.rate, track_id)
            frame = max(c.end for t in tracks for c in t.clips if c.id in new)
            added |= new
        first = not any(t.clips for t in self.project.tracks)
        self._edit("Add to timeline", tracks, added)
        self.timeline.setFocus()
        if first:
            self.timeline.zoom_to_fit()

    def _append(self, items):
        """Add after everything else, so nothing is overwritten."""
        self._drop_media([i.id for i in items], T.end_of(self.project.tracks), "")

    def split(self):
        """Split the selected clips under the playhead, or every clip there if none of them is selected."""
        frame, tracks = self.timeline.playhead, self.project.tracks
        chosen = T.split(tracks, frame, self.timeline.selection)
        self._edit("Split", chosen if chosen != tracks else T.split(tracks, frame))

    def delete(self, ripple: bool):
        self._edit("Delete", T.delete(self.project.tracks, self.timeline.selection, ripple))

    def copy(self):
        self.copied = T.copy(self.project.tracks, self.timeline.selection) or self.copied

    def cut(self):
        self.copy()
        self._edit("Cut", T.delete(self.project.tracks, self.timeline.selection, self.timeline.ripple))

    def _paste(self, label, copied, frame):
        # Media may have been removed since, and a compound clip cannot go inside itself.
        every = self.project.all_sequences()
        have = {"", *(m.id for m in self.project.media), *(s.id for s in every if self.project.open not in P.uses(s.id, every))}
        copied = [c for c in copied if c[2].media in have]
        if copied:
            self._edit(label, *T.paste(self.project.tracks, copied, frame))

    def paste(self):
        self._paste("Paste", self.copied, self.timeline.playhead)

    def duplicate(self):
        clips = self.timeline.selected_clips()
        if clips:
            self._paste("Duplicate", T.copy(self.project.tracks, self.timeline.selection), max(c.end for c in clips))

    def _group(self, together: bool):
        self._edit("Group" if together else "Ungroup",
                   T.group(self.project.tracks, self.timeline.selection, together))

    # --- settings of clips -------------------------------------------------------------------------------------------

    def _edit_clips(self, ids, change, label: str, key=None):
        self._commit(label, key, tracks=T.change_clips(self.project.tracks, set(ids), change))

    def _set_speed(self, percent: float):
        """Dragging through several speeds always starts from the original clip, so no footage is lost on the way."""
        ids, last = frozenset(self.timeline.selection), self._speed_edit
        again = last and last[0] == ids and last[2] is self.project.tracks
        before = last[1] if again else self.project.tracks
        after = T.set_speed(before, set(ids), percent, self.timeline.ripple)
        self._commit("Speed", ("speed", ids, id(before)), tracks=after)
        self._speed_edit = ids, before, self.project.tracks

    def reverse(self):
        tracks = self.project.tracks
        for clip in self.timeline.selected_clips():
            if not A.is_animated(clip.speed):
                tracks = T.set_speed(tracks, {clip.id}, -clip.speed)
        self._edit("Reverse", tracks)

    def freeze(self):
        """Hold the picture under the playhead: of the selected clips, or of the top one if none is there."""
        frame, tracks = self.timeline.playhead, self.project.tracks
        length = round(FREEZE_SECONDS * self.project.rate)
        held = T.freeze(tracks, frame, self.timeline.selection, length)
        if held == tracks and (top := self._clip_under(None)):
            held = T.freeze(tracks, frame, T.linked(tracks, {top.id}), length)
        self._edit("Freeze frame", held)

    def crop(self):
        """Crop the selected clip, or the top one at the playhead, in a window of its own."""
        self.show_timeline()
        self.viewer.player.pause()
        pictures = [c for t in self.project.tracks if t.kind == "video" and not t.locked for c in t.clips if c.role in ("", "sequence")]
        chosen = [c for c in pictures if c.id in self.timeline.selection]
        frame, clip = self.timeline.playhead, None
        if chosen:
            clip = min(chosen, key=lambda c: max(c.start - frame, frame - c.end + 1, 0))
        elif not self.timeline.selection and (top := self._clip_under(None)) in pictures:
            clip = top
            self.timeline.select(T.linked(self.project.tracks, {clip.id}))
        if clip is None or clip.role == "" and self._item(clip).missing or self.viewer.preview.renderer is None:
            self.statusBar().showMessage("Select a video or picture on the timeline first.", 6000)
            return
        n, scene = min(max(0, frame - clip.start), clip.length - 1), Scene.of_project(self.project)
        item = scene.item(clip)
        fit = min(1.0, 1600 / max(item.width, item.height))
        size = (self.project.width, self.project.height) if clip.role else (max(2, round(item.width * fit)), max(2, round(item.height * fit)))
        bare = replace(clip, start=0, values={"speed": clip.speed}, effects=(), masks=(), blend="normal", intro=None, outro=None, follow=None)
        video = SceneVideo(replace(scene, tracks=(P.Track("video", "", (bare,)),), width=size[0], height=size[1], proxies=self.viewer.light))
        try:
            dialog = CropDialog(clip, n, (item.width, item.height), self.project, lambda at: self.viewer.preview.still(video.read(at), *size), self)
            if dialog.exec():
                sides = dialog.view.sides()
                self._edit_clips([clip.id], lambda c: cropped(c, n, scene.size(clip, n), (self.project.width, self.project.height), sides), "Crop")
        finally:
            video.close()

    def _reset_position(self):
        names = ("x", "y", "scale", "width", "height", "rotation", "anchor_x", "anchor_y")
        self._edit_clips(self.timeline.selection, lambda c: replace(
            c, values={n: v for n, v in c.values.items() if n not in names}), "Reset position")

    def _clip_under(self, point: QPointF | None, role: str | None = None):
        """The top clip at the playhead, at `point` of the picture and with `role` if given."""
        frame, scene = self.timeline.playhead, Scene.of_project(self.project)
        for track in self.project.tracks:
            if track.kind != "video" or track.muted or track.locked:
                continue
            if (clip := T.clip_at(track, frame)) and clip.role != "adjust" and role in (None, clip.role):
                size = scene.size(clip, frame - clip.start)
                values = T.clip_values(clip, frame - clip.start)
                place = placement(values, size, self.project.width, self.project.height) * followed({"follow": scene.follow(clip, frame)})
                back, possible = place.inverted()
                if point is None or possible and crop_box(values, size).contains(straightened(values, size).map(back.map(point))):
                    return clip
        return None

    def _pick_clip(self, point: QPointF):
        clip = self._clip_under(point)
        self.timeline.select(T.linked(self.project.tracks, {clip.id}) if clip else set())

    def _use_tool(self, tool: str):
        self.show_timeline()
        self.viewer.player.pause()
        tracks = tool.startswith("track")
        if self.canvas.clip is None or tracks and self._item(self.canvas.clip) is None:
            clip = self._clip_under(None, "" if tracks else None)
            self.timeline.select(T.linked(self.project.tracks, {clip.id}) if clip else set())
        if self.canvas.clip is None or tracks and (self._item(self.canvas.clip) is None or self._item(self.canvas.clip).kind != "video"):
            self.statusBar().showMessage("Put the playhead on a video clip first.", 6000)
            return
        if tracks:
            self._choose_mask("")
        self.canvas.set_tool("" if self.canvas.tool == tool else tool)

    def _want_color(self, use):
        self._pick = use
        self.canvas.tool = ""
        self._use_tool("pick")

    def _pick_color(self, point: QPointF):
        clip = self.canvas.clip
        color = self.viewer.preview.color_at(clip.id, point, around=clip.role in ("text", "sticker"))  # text and stickers have no picture around them
        if color and self._pick:
            self._pick(color)
        elif not color:
            self.statusBar().showMessage("There is no picture here to pick a colour from.", 6000)

    def _add_mask(self, mask):
        clip = self.canvas.clip
        self._edit_clips([clip.id], lambda c: replace(c, masks=(*c.masks, mask)), "Add mask")
        self._choose_mask(mask.id)

    def _choose_mask(self, mask_id: str):
        self.mask_id = mask_id
        if mask_id:
            Inspector.tab, self.tracker_id = "Mask", ""
        self._show_details()
        if mask_id:
            self.canvas.setFocus()

    def _apply_to_selection(self, name: str):
        clips = self.timeline.selected_clips()
        if not clips:
            self.statusBar().showMessage("Select a clip on the timeline first.", 6000)
        elif name.startswith("transition"):
            frame = self.timeline.playhead
            for clip in (c for c in clips if not any(c in t.clips for t in self.project.tracks if t.kind == "audio")):
                self._add_transition(name.split()[1], clip.id, "intro" if abs(frame - clip.start) <= abs(frame - clip.end) else "outro")
        elif name.startswith("motion"):
            self._add_motion(name.split()[1], {c.id for c in clips})
        else:
            self._add_effect(name.split()[1], {c.id for c in clips})

    def _drop_effect(self, name: str, clip_id: str, end: str):
        use, kind = name.split()
        self.show_timeline()
        self.timeline.select(T.linked(self.project.tracks, {clip_id}))
        if use == "transition":
            self._add_transition(kind, clip_id, end)
        else:
            (self._add_motion if use == "motion" else self._add_effect)(kind, {clip_id})

    def _add_effect(self, kind: str, ids: set[str]):
        Inspector.tab = "Effects"  # show what can be changed about it
        pictures = {c.id for t in self.project.tracks if t.kind == "video" for c in t.clips}

        def change(c):
            if kind in FILTERS:  # one at a time
                c = replace(c, effects=tuple(e for e in c.effects if e.kind not in FILTERS))
            return T.with_effect(c, P.Effect(kind))
        self._edit_clips(ids & pictures, change, "Filter" if kind in FILTERS else "Add effect")

    def _add_motion(self, name: str, ids: set[str]):
        """An animation from the library."""
        where, kind, values = MOVES[name]
        if where == "effect":
            self._add_effect(kind, ids)
            return
        Inspector.tab = "Transition"
        pictures = {c.id for t in self.project.tracks if t.kind == "video" for c in t.clips}
        self._edit_clips(ids & pictures, lambda c: replace(c, **{where: P.Transition(
            kind, max(1, min(round(self.project.rate * 0.6), c.length // 2)), values)}), "Animation")

    # --- text and layers ---------------------------------------------------------------------------------------------

    def _add_new(self, name: str, frame: int, track_id: str):
        """Put a text style or a layer from the library on the timeline."""
        self.show_timeline()
        self.viewer.player.pause()
        clip = new_clip(name, frame, self.project)
        first = not any(t.clips for t in self.project.tracks)
        Inspector.tab = {"text": "Text", "adjust": "Colour"}.get(clip.role, "Video")
        self._edit(f"Add {clip.role if clip.role in ('text', 'sticker') else 'layer'}", T.place(self.project.tracks, clip, track_id), {clip.id})
        if not clip.start <= self.timeline.playhead < clip.end:  # or changing it would show nothing
            self.viewer.seek(clip.start)
        self.timeline.reveal(clip.id)
        self.timeline.setFocus()
        if first:
            self.timeline.zoom_to_fit()
        if clip.role == "adjust":
            self.statusBar().showMessage("This layer changes nothing yet. Set its Colour in Details, or drop a filter or an effect on it.", 12_000)

    def _open_clip(self, clip_id: str):
        clip = next(c for t in self.project.tracks for c in t.clips if c.id == clip_id)
        if clip.role == "sequence":
            self._enter(clip.media)
            return
        Inspector.tab = "Text"
        self.timeline.select({clip_id})
        page = self.details.widget()
        page.open_tab("Text")
        page.words.setFocus()
        page.words.selectAll()

    def _same_style(self, clip_id: str):
        model = next(c for t in self.project.tracks for c in t.clips if c.id == clip_id)
        ids = {c.id for t in self.project.tracks if any(c.id == clip_id for c in t.clips) for c in t.clips if c.role == "text"}
        self._edit_clips(ids, lambda c: replace(
            c, values=model.values, effects=tuple(replace(e, id=P.new_id()) for e in model.effects), blend=model.blend,
            text=replace(model.text, content=c.text.content, words=c.text.words)) if c.id != clip_id else c, "Use style for all")

    def _load_fonts(self) -> list[str]:
        """Make the project's own fonts available. Returns those that could not be read."""
        bad = []
        for file in self.project.fonts:
            if file not in self._fonts:
                number = QFontDatabase.addApplicationFont(file)
                if number < 0:
                    bad.append(file)
                    continue
                self._fonts[file] = QFontDatabase.applicationFontFamilies(number)
        if bad:
            self.statusBar().showMessage(f"Font not found: {', '.join(Path(f).name for f in bad)}. Another one is shown instead.", 15_000)
        return bad

    def add_font(self):
        name, _ = QFileDialog.getOpenFileName(self, "Add a font", self._folder("font"), "Fonts (*.ttf *.otf *.ttc)")
        if not name:
            return
        self.settings.setValue("folder/font", str(Path(name).parent))
        before, self.project.fonts = self.project.fonts, (*self.project.fonts, name)
        bad = self._load_fonts()
        self.project.fonts = before
        if name in bad:
            QMessageBox.warning(self, "Font not added", f"{Path(name).name} is not a font this computer can use.")
            return
        texts, family = {c.id for c in self.timeline.selected_clips() if c.role == "text"}, self._fonts[name][0]
        self._commit("Add font", fonts=tuple(dict.fromkeys((*before, name))), tracks=T.change_clips(
            self.project.tracks, texts, lambda c: replace(c, text=replace(c.text, font=family))))

    def choose_lut(self, ids: list[str]):
        name, _ = QFileDialog.getOpenFileName(self, "Choose a LUT", self._folder("lut"), "LUTs (*.cube)")
        if not name:
            return
        self.settings.setValue("folder/lut", str(Path(name).parent))
        try:
            read_cube(name)
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, "LUT not used", f"{Path(name).name} cannot be used: {getattr(e, 'strerror', None) or e}.")
            return
        self._edit_clips(ids, lambda c: replace(c, effects=tuple(replace(e, file=name) if e.kind == "lut" else e for e in c.effects))
                         if any(e.kind == "lut" for e in c.effects) else T.with_effect(c, P.Effect("lut", file=name)), "LUT")

    # --- subtitles ---------------------------------------------------------------------------------------------------

    def _add_captions(self, cues: list[S.Cue], style: str, label: str):
        p, tracks, ids = self.project, self.project.tracks, set()

        def make(start, length, cue):
            clip = preset_clip(style, start, length, p.width, p.height, cue.text)
            words = tuple((round(float(a * p.rate) - start, 2), round(float(b * p.rate) - start, 2)) for a, b in cue.words)
            return replace(clip, text=replace(clip.text, words=words)) if words else clip
        for row in S.to_rows(cues, p.rate, make):
            tracks = T.add_track(tracks, "video", T.SLIM)
            tracks = (replace(tracks[0], clips=tuple(row)), *tracks[1:])
            ids |= {c.id for c in row}
        self._edit(label, tracks)
        Inspector.tab = "Text"
        self.statusBar().showMessage(f"Added {len(ids)} caption{'s' if len(ids) != 1 else ''}. Select one to change its style, then use that "
                                     "style for all.", 12_000)

    def import_subtitles(self):
        name, _ = QFileDialog.getOpenFileName(self, "Import subtitles", self._folder("subtitles"), "Subtitles (*.srt);;All files (*)")
        if not name:
            return
        self.settings.setValue("folder/subtitles", str(Path(name).parent))
        try:
            cues = S.read_srt(S.decode(Path(name).read_bytes()))
        except OSError as e:
            QMessageBox.warning(self, "Subtitles not imported", f"{Path(name).name}: {e.strerror or e}")
            return
        if not cues:
            QMessageBox.warning(self, "Subtitles not imported", f"{Path(name).name} has no subtitles in the SRT format.")
            return
        self._add_captions(cues, "caption", "Import subtitles")

    def export_subtitles(self):
        """The text on the tracks with a selected text clip, or all text if none is selected."""
        tracks = [t for t in self.project.tracks if t.kind == "video" and not t.muted]
        chosen = [t for t in tracks if any(c.role == "text" and c.id in self.timeline.selection for c in t.clips)]
        cues = S.of_clips([c for t in chosen or tracks for c in t.clips], self.project.rate)
        if not cues:
            QMessageBox.information(self, "No subtitles", "There is no text on the timeline yet.")
            return
        name, _ = QFileDialog.getSaveFileName(self, "Export subtitles", str(Path(self._folder("subtitles")) / f"{self.project.name}.srt"),
                                              "Subtitles (*.srt)")
        if not name:
            return
        self.settings.setValue("folder/subtitles", str(Path(name).parent))
        try:
            Path(name).write_text(S.write_srt(cues), encoding="utf-8")
        except OSError as e:
            QMessageBox.critical(self, "Subtitles not saved", f"{name}\n\n{e.strerror or e}")
            return
        self.statusBar().showMessage(f"Saved {len(cues)} subtitles to {name}", 8000)

    def make_captions(self):
        heard = [t for t in self.project.tracks if t.kind == "audio" and t.clips]
        folder = self.models
        dialog = CaptionsDialog(heard, L.can_transcribe(), folder, self)
        if not dialog.exec():
            return
        if not heard:
            QMessageBox.information(self, "No sound", "Put something with speech on the timeline first.")
            return
        only = dialog.track.currentData()
        scene = self._listen_to({only} if only else {t.id for t in heard})
        model, language, style = (box.currentData() for box in (dialog.model, dialog.language, dialog.style_))

        def work(stop, progress):
            sound = L.listen(scene, 0, scene.frames, stop, L.SPEECH_RATE, lambda done: progress(done * 0.2))
            return [piece for cue in L.transcribe(sound, str(folder / model) if model in speech.MODELS else model, language, stop, lambda done: progress(0.2 + done * 0.8)) for piece in S.pieces(cue)]

        def done(cues):
            if cues:
                self._add_captions(cues, style, "Captions")
            else:
                QMessageBox.information(self, "No captions", "No speech was found.")

        def hear(_=None):
            self._run_task("speech", work, done, "Captions not made", "Listening to")
        if model in speech.MODELS and not speech.have(model, folder):
            self._run_task(f"speech model ({speech.megabytes(model)})", lambda stop, progress: speech.fetch(model, folder, stop.is_set, progress), hear,
                           "Speech model not downloaded", "Downloading the")
        else:
            hear()

    # --- work in the background --------------------------------------------------------------------------------------

    def _run_task(self, name: str, work, done, failed: str, verb: str):
        """Run `work(stop, progress)` behind a progress bar, then `done(result)` unless it was cancelled."""
        if self._stop_task:
            self.statusBar().showMessage("Wait until the present task is finished, or cancel it.", 6000)
            return
        stop = self._stop_task = threading.Event()
        project = self.project
        self.task_progress.begin(name, 0, verb)

        def finished(result, error):
            self._stop_task = None
            self.task_progress.hide()
            if stop.is_set() or project is not self.project:
                self.statusBar().showMessage("Cancelled.", 4000)
            elif error:
                QMessageBox.warning(self, failed, str(error)[:1].upper() + str(error)[1:] + ".")
            else:
                done(result)
        self.jobs.run(partial(work, stop, self.task_moved.emit), finished)

    def _listen_to(self, track_ids: set[str]) -> Scene:
        """The timeline with only these tracks to be heard."""
        tracks = tuple(replace(t, muted=t.id not in track_ids, solo=False) for t in self.project.tracks)
        return Scene.of_project(replace(self.project, tracks=tracks))

    def duck(self, track_id: str):
        """Turn the selected sound down wherever there is speech on a track."""
        clips = [c for t in self.project.tracks if t.kind == "audio" for c in t.clips if c.id in self.timeline.selection]
        first, last = min(c.start for c in clips), max(c.end for c in clips)
        scene, rate = self._listen_to({track_id}), self.project.rate

        def done(spoken):
            def fix(clip):
                now = clip.values.get("gain", 0.0)
                base = max(k.value for k in now) if A.is_animated(now) else now
                here = [(max(0, a - clip.start), min(clip.length, b - clip.start)) for a, b in spoken if a < clip.end and b > clip.start]
                return T.with_setting(clip, None, "gain", L.duck(here, rate, base, 12.0))
            if not spoken:
                QMessageBox.information(self, "No speech found", "Nothing is loud enough on that track during the selected clip.")
                return
            self._edit_clips({c.id for c in clips}, fix, "Turn down under speech")
            self.statusBar().showMessage("Turned down by 12 dB during speech. Change it with the keyframes of Volume.", 10_000)
        self._run_task("speech", lambda stop, progress: [(a + first, b + first) for a, b in L.speech(L.listen(
            scene, first, last, stop, progress=progress), last - first)], done, "Sound not changed", "Listening for")

    def find_beats(self):
        clips = [c for t in self.project.tracks if t.kind == "audio" for c in t.clips if c.id in self.timeline.selection]
        first, last = min(c.start for c in clips), max(c.end for c in clips)
        own, rate = {c.id for c in clips}, self.project.rate
        tracks = tuple(replace(t, muted=t.kind == "video", solo=False, clips=tuple(c for c in t.clips if c.id in own)) for t in self.project.tracks)
        scene = Scene.of_project(replace(self.project, tracks=tracks))

        def done(found):
            if not found:
                QMessageBox.information(self, "No beats found", "This has no steady beat, or it is shorter than three seconds.")
                return
            marks = {first + round(b * rate) for b in found}
            self._commit("Find beats", markers=tuple(sorted({*self.project.markers, *marks})))
            self.statusBar().showMessage(f"Added {len(marks)} markers. Clips snap to them, and Up and Down jump between them.", 10_000)
        self._run_task("beats", lambda stop, progress: L.beats(L.listen(scene, first, last, stop, progress=progress)), done,
                       "Beats not found", "Listening for")

    # --- watching the picture ----------------------------------------------------------------------------------------

    def _films(self, kinds=("video",)) -> list:
        """The selected videos, or the one at the playhead."""
        self.show_timeline()
        films = {m.id for m in self.project.media if m.kind in kinds}
        clips = [c for t in self.project.tracks if t.kind == "video" and not t.locked for c in t.clips if not c.role and c.media in films]
        under = self._clip_under(None)
        found = [c for c in clips if c.id in self.timeline.selection] or [c for c in clips if c is under and not self.timeline.selection]
        if not found:
            self.statusBar().showMessage(f"Select a {' or '.join(kinds).replace('image', 'photo')} on the timeline first.", 6000)
        return found

    def stabilise(self, level: str):
        """Hold the picture still, or as it was filmed if `level` is empty."""
        clips, rate, steady = self._films(), self.project.rate, {}
        if not level:
            self._edit_clips([c.id for c in clips], lambda c: replace(c, steady=None), "Stabilise")
            return

        def known(c):  # what it shows has been measured before
            length = T.media_length(self._item(c), rate)
            return c.steady and all(0 <= T.source_frame(c, n, length) - c.steady.first < len(c.steady.path) for n in range(c.length))
        waiting = [c for c in clips if not known(c)]
        self._edit_clips([c.id for c in clips if c not in waiting], lambda c: replace(c, steady=replace(c.steady, level=level)), "Stabilise")
        if not waiting:
            return
        items = [self._item(c) for c in waiting]

        def work(stop, progress):
            for i, (c, item) in enumerate(zip(waiting, items)):
                steady[c.id] = watch.shaking(item, rate, c, level, stop, lambda done, i=i: progress((i + done) / len(waiting)))

        def done(_):
            self._edit_clips(list(steady), lambda c: replace(c, steady=steady[c.id]), "Stabilise")
            self.statusBar().showMessage("Stabilised. Choose how much under Video > Stabilise in Details.", 8000)
        self._run_task("camera", work, done, "Not stabilised", "Watching the")
        self._show_details()

    def remove_background(self):
        """Keep only the people in the selected clips, or everything again."""
        if clips := self._films(("video", "image")):
            only = "" if all(c.cutout for c in clips) else "people"
            self._edit_clips([c.id for c in clips], lambda c: replace(c, cutout=only), "Remove background")

    def hide_faces(self, style: str):
        """Blur every face in the selected clips, or cover it with a mosaic."""
        clips, rate, found = self._films(("video", "image")), self.project.rate, {}
        clips = [c for c in clips if not self._item(c).missing]
        if not clips:
            return
        items, scene = [self._item(c) for c in clips], Scene.of_project(self.project)
        heights = {c.id: scene.size(c, 0)[1] for c in clips}

        def work(stop, progress):
            for i, (c, item) in enumerate(zip(clips, items)):
                found[c.id] = faces.find_faces(item, rate, c, stop, lambda done, i=i: progress((i + done) / len(clips)))

        def same(c):  # it still shows what was looked at
            return next(((c.media, c.offset, c.length, c.speed) == (o.media, o.offset, o.length, o.speed) for o in clips if o.id == c.id), False)

        def done(_):
            now = [c.id for t in self.project.tracks for c in t.clips if same(c)]
            count = sum(len(found[i]) for i in now)
            if len(now) < len(clips):
                QMessageBox.information(self, "Not all faces hidden", "A clip was changed while it was being watched. Hide the faces in it again.")
            elif not count:
                QMessageBox.information(self, "No faces found", "No clear face was found. You can still cover one by hand: add Gaussian blur or Mosaic, "
                                                                "draw an ellipse on the face and choose what it is used for in the Mask tab.")
            if count:
                self._edit_clips([i for i in now if found[i]], lambda c: faces.hidden(c, found[c.id], style, heights[c.id]), "Hide faces")
                self.statusBar().showMessage(f"{count} {'face is' if count == 1 else 'faces are'} hidden. Watch the whole clip: one can be missed.", 12_000)
        self._run_task("video for faces", work, done, "Faces not hidden", "Searching the")

    def split_scenes(self):
        """Cut the selected videos wherever a new shot begins."""
        clips, rate = self._films(), self.project.rate
        if not clips:
            return
        items = [self._item(c) for c in clips]

        def work(stop, progress):
            return [(c, watch.shots(item, rate, c, stop, lambda done, i=i: progress((i + done) / len(clips))))
                    for i, (c, item) in enumerate(zip(clips, items))]

        def done(found):
            tracks, count = self.project.tracks, 0
            for clip, frames in found:
                if clip not in [c for t in tracks for c in t.clips]:  # changed while it was being watched
                    continue
                ids = T.linked(tracks, {clip.id})
                for n in frames:
                    old = {c.id for t in tracks for c in t.clips}
                    tracks = T.split(tracks, clip.start + n, ids)
                    ids |= {c.id for t in tracks for c in t.clips} - old
                    count += 1
            if not count:
                QMessageBox.information(self, "One scene", "No place was found where the picture changes to another shot.")
                return
            self._edit("Split into scenes", tracks, set())
            self.statusBar().showMessage(f"Split in {count} place{'s' if count != 1 else ''}.", 8000)
        self._run_task("scenes", work, done, "Not split", "Looking for")

    # --- tracking ----------------------------------------------------------------------------------------------------

    def _item(self, clip) -> P.MediaItem | None:
        return next((m for m in self.project.media if m.id == clip.media), None)

    def _choose_tracker(self, tracker_id: str):
        self.tracker_id = tracker_id
        if tracker_id:
            Inspector.tab, self.mask_id = "Track", ""
        self._show_details()

    def _track(self, clip, corners, mode: str, directions: tuple[int, ...], use):
        """Follow `corners` from the playhead on. `use(keys)` stores the result."""
        item, rate, start = self._item(clip), self.project.rate, self.canvas.frame

        def work(stop, progress):
            keys = {}
            for i, direction in enumerate(directions):
                keys |= {k.frame: k for k in tracking.track(item, rate, clip, start, corners, mode, direction, stop,
                                                            lambda done, i=i: progress((i + done) / len(directions)))}
            return tuple(keys[n] for n in sorted(keys))

        def done(keys):
            now = next((c for t in self.project.tracks for c in t.clips if c.id == clip.id), None)
            if now is None or (now.offset, now.length, now.speed, now.media) != (clip.offset, clip.length, clip.speed, clip.media):
                QMessageBox.information(self, "Not used", "The clip was changed while it was being tracked. Please track it again.")
                return
            use(keys)
            asked = (clip.length - start if 1 in directions else 0) + (start + 1 if -1 in directions else 0) - (len(directions) == 2)
            missing = 1 - len(keys) / max(1, asked)
            self.statusBar().showMessage("Tracked the whole way." if missing <= 0 else f"It could not be seen for {missing:.0%} of the time. "
                                         "Where that is, it moves in a straight line. You can correct it.", 12_000)
        self._run_task(f"in {item.name}", work, done, "Not tracked", "Tracking")

    def _start_tracking(self, mode: str, corners: tuple[float, ...]):
        clip = self.canvas.clip
        names = {t.name for c in self.timeline.selected_clips() for t in c.trackers}
        name = next(n for n in (f"Track {i}" for i in range(1, 1000)) if n not in names)

        def use(keys):
            tracker = P.Tracker(name, mode, {"corners": keys})
            self._edit_clips([clip.id], lambda c: replace(c, trackers=(*c.trackers, tracker)), "Track")
            self._choose_tracker(tracker.id)
        self._track(clip, corners, mode, (1, -1), use)

    def _track_again(self, tracker_id: str, direction: int):
        """From the playhead on, keeping what is on its other side."""
        clip, n = self.canvas.clip, self.canvas.frame
        tracker = next((t for t in clip.trackers if t.id == tracker_id), None) if clip else None
        if tracker is None:
            self.statusBar().showMessage("Put the playhead on the clip first.", 6000)
            return

        def use(keys):
            def fix(c):
                old = T.settings(c, tracker_id)["corners"]
                kept = tuple(k for k in old if (k.frame - n) * direction < 0) if A.is_animated(old) else ()
                return T.with_setting(c, tracker_id, "corners", tuple(sorted((*kept, *keys), key=lambda k: k.frame)))
            self._edit_clips([clip.id], fix, "Track again")
        self._track(clip, A.value_at(tracker.values["corners"], n), tracker.mode, (direction,), use)

    def _track_mask(self, mask_id: str):
        """Follow what is inside a mask, and make the mask follow it."""
        clip = self.canvas.clip
        mask = next((m for m in clip.masks if m.id == mask_id), None) if clip else None
        if mask is None:
            self.statusBar().showMessage("Put the playhead on the clip first.", 6000)
            return
        box, (w, h) = self.canvas.mask_box(mask), self.canvas.size_
        x, y, right, bottom = box.left() / w, box.top() / h, box.right() / w, box.bottom() / h
        corners = x, y, right, y, right, bottom, x, bottom

        def use(keys):
            tracker = P.Tracker(mask.name, "object", {"corners": keys})
            self._edit_clips([clip.id], lambda c: replace(c, trackers=(*c.trackers, tracker), masks=tuple(
                replace(m, follow=P.Follow(tracker.id, corners)) if m.id == mask_id else m for m in c.masks)), "Track mask")
        self._track(clip, corners, "object", (1, -1), use)

    def _attach_text(self, tracker_id: str):
        clip, frame = self.canvas.clip, self.timeline.playhead
        if clip is None:
            self.statusBar().showMessage("Put the playhead on the clip first.", 6000)
            return
        p = self.project
        corners = Scene.of_project(p).tracked(tracker_id, frame)
        text = preset_clip("caption_box", clip.start, clip.length, p.width, p.height, "Label")
        x, y = sum(corners[::2]) / 4 - 0.5, min(corners[1::2]) - 0.5  # just above it
        text = replace(text, values={"x": round(x * p.width, 1), "y": round(y * p.height - 0.05 * p.height, 1)},
                       follow=P.Follow(tracker_id, corners, "top"))
        Inspector.tab = "Text"
        self._edit("Attach text", T.place(p.tracks, text), {text.id})

    # --- compound clips ----------------------------------------------------------------------------------------------

    def nest(self):
        """Turn the selected clips into one."""
        if not self.timeline.selection:
            self.statusBar().showMessage("Select the clips to combine first.", 6000)
            return
        names = {s.name for s in self.project.all_sequences()}
        name = next(n for n in (f"Compound clip {i}" for i in range(1, 1000)) if n not in names)
        tracks, sequence, new = T.nest(self.project.tracks, self.timeline.selection, name)
        if sequence:
            self._commit("Make compound clip", tracks=tracks, sequences=(*self.project.sequences, sequence))
            self.timeline.select(new)
            self.timeline.reveal(min(new, key=lambda i: not any(c.id == i for t in tracks if t.kind == "video" for c in t.clips)))
            self.statusBar().showMessage("Double-click the compound clip to change what is inside.", 8000)

    def _enter(self, sequence_id: str):
        """Work inside a compound clip, or go back to the main timeline."""
        if sequence_id == self.project.open:
            return
        self.viewer.player.pause()
        self.timeline.select(set())
        self._commit("Open timeline", **self.project.entered(sequence_id))
        self.show_timeline()
        self.viewer.seek(0)
        self.timeline.zoom_to_fit()

    def _show_inside(self):
        self.inside.setVisible(self.project.open != P.MAIN)
        self.inside_name.setText(f"You are inside {self.project.open_name}")

    def _add_transition(self, kind: str, clip_id: str, end: str):
        """At a cut the transition belongs to the clip after it. Linked sound gets a fade of the same length."""
        tracks = self.project.tracks
        Inspector.tab = "Transition"
        for track in tracks:
            for i, clip in enumerate(track.clips):
                if clip.id not in T.linked(tracks, {clip_id}):
                    continue
                target, side = clip.id, end
                if end == "outro" and i + 1 < len(track.clips) and track.clips[i + 1].start == clip.end:
                    target, side = track.clips[i + 1].id, "intro"
                new = P.Transition("fade" if track.kind == "audio" else kind, round(self.project.rate))
                tracks = T.change_clips(tracks, {target}, lambda c: replace(c, **{side: new}))
        self._commit("Transition", tracks=tracks)

    def toggle_marker(self):
        markers = set(self.project.markers) ^ {self.timeline.playhead}
        self._commit("Marker", markers=tuple(sorted(markers)))

    def _jump(self, direction: int):
        self.show_timeline()
        here = self.timeline.playhead
        points = {0, *self.project.markers, *T.edit_points(self.project.tracks)}
        beyond = [p for p in points if (p - here) * direction > 0]
        if beyond:
            self.viewer.seek(min(beyond, key=lambda p: abs(p - here)))

    # --- export ------------------------------------------------------------------------------------------------------

    def export_dialog(self):
        scene = Scene.of_main(self.project, strict=True)
        if not scene.frames:
            QMessageBox.information(self, "Nothing to export", "Add some media to the timeline first.")
            return
        if missing := offline_media(scene):
            QMessageBox.warning(self, "Media is missing", "Find these files first, with Locate file in the media list:\n\n"
                                + "\n".join(missing[:12]))
            return
        if (fonts := self._load_fonts()) and QMessageBox.question(
                self, "Fonts are missing", "Other fonts will be used instead of these. Export anyway?\n\n"
                + "\n".join(Path(f).name for f in fonts)) != QMessageBox.StandardButton.Yes:
            return
        sources = {os.path.normcase(m.path) for m in self.project.media}
        dialog = ExportDialog(self.project, self._folder("export"), sources, self)
        if dialog.exec():
            settings = dialog.settings()
            self.settings.setValue("folder/export", str(settings.path.parent))
            self.exports.add(scene, settings)
            if self.exports.waiting:
                self.export_progress.waiting = len(self.exports.waiting)

    def _exported(self, settings, problem: str):
        self.export_progress.hide()
        if problem == "Cancelled":
            self.statusBar().showMessage(f"Export of {settings.path.name} cancelled.", 8000)
        elif problem:
            QMessageBox.critical(self, "Export failed", f"{settings.path.name}\n\n{problem}")
        else:
            box = QMessageBox(QMessageBox.Icon.Information, "Export finished", f"{settings.path.name} is ready.",
                              QMessageBox.StandardButton.Close, self)
            box.addButton(f"Show in {FILES}", QMessageBox.ButtonRole.ActionRole).clicked.connect(
                lambda: self._reveal_path(settings.path))
            box.setModal(False)  # it may finish while the user is editing
            box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
            box.show()

    # --- recent files and folders ------------------------------------------------------------------------------------

    def _folder(self, kind: str) -> str:
        return self.settings.value(f"folder/{kind}", str(Path.home()))

    def _recent_list(self) -> list[str]:
        value = self.settings.value("recent", [])
        return [value] if isinstance(value, str) else list(value or [])  # Qt stores a one-item list as text

    def _remember(self, path: Path):
        self.settings.setValue("folder/project", str(path.parent))
        self.settings.setValue("recent", [str(path), *(r for r in self._recent_list() if r != str(path))][:10])

    def _fill_recent(self):
        self.recent.clear()
        for name in self._recent_list():
            self.recent.addAction(name.replace("&", "&&"), partial(self.open_path, Path(name)))
        if self.recent.isEmpty():
            self.recent.addAction("No recent projects").setEnabled(False)

    # --- media -------------------------------------------------------------------------------------------------------

    def import_dialog(self):
        names, _ = QFileDialog.getOpenFileNames(
            self, "Import media", self._folder("media"),
            f"All media ({_patterns(MEDIA_EXT)});;Video ({_patterns(VIDEO_EXT)});;Audio ({_patterns(AUDIO_EXT)});;"
            f"Images ({_patterns(IMAGE_EXT)});;All files (*)")
        if names:
            self.settings.setValue("folder/media", str(Path(names[0]).parent))
            self.import_paths([Path(n) for n in names])

    def import_paths(self, paths: list[Path]):
        files = []
        for path in paths:
            if path.is_dir():
                files += sorted(f for f in path.rglob("*") if f.suffix.lower() in MEDIA_EXT and f.is_file())
            else:
                files.append(path)
        have = {os.path.normcase(i.path) for i in self.project.media}
        fresh = {os.path.normcase(os.path.abspath(f)): f for f in files}
        fresh = [f for key, f in fresh.items() if key not in have]
        if not fresh:
            self.statusBar().showMessage("Already in this project." if files else "No media files found there.", 5000)
            return
        if not self._importing:
            self._import_batch += 1
        self._importing += len(fresh)
        self._show_progress()
        for file in fresh:
            self.jobs.run(partial(probe, str(file)), partial(self._imported, self.project, file))

    def _show_progress(self):
        self.statusBar().showMessage(f"Importing {self._importing} file{'s' if self._importing != 1 else ''}…")

    def _imported(self, project, file: Path, item, error):
        if project is not self.project:  # another project was opened meanwhile
            return
        self._importing -= 1
        if error:
            self._failures.append(f"{file.name}: {error}")
        else:
            self.history.record(project, "Import", ("import", self._import_batch))
            project.media = [*project.media, item]
            self.media.add(item)
            self._refresh()
            self._load_previews(item)
        if self._importing:
            self._show_progress()
            return
        self.statusBar().showMessage("Import finished.", 4000)
        if self._failures:
            failures, self._failures = self._failures, []
            more = f"\n…and {len(failures) - 12} more" if len(failures) > 12 else ""
            QMessageBox.warning(self, "Some files were not imported", "\n".join(failures[:12]) + more)

    # --- sounds from the internet ------------------------------------------------------------------------------------

    def add_online(self, page, found):
        """Download something and put it at the playhead."""
        if found.id in page.busy:
            return
        project, report = self.project, partial(self.download_moved.emit, found.id)
        page.show_progress(found.id, 0.0)
        folder = self.music_folder if page is self.online else self.stock_folder

        def work():
            path = online.download(found, folder, self.jobs.cancel.is_set, report)
            return path and replace(probe(str(path)), credit=found.credit)

        def done(item, error):
            page.show_progress(found.id, None)
            if error:
                QMessageBox.warning(self, "Not added", f"“{found.title}” was not added: {error}.")
            elif project is self.project and item:
                if item.kind == "audio":
                    self._add_sounds([(item, self.timeline.playhead, 0)], "Add sound")
                else:
                    self._add_picture(item)
                self._say_added(item)
        self.jobs.run(work, done)

    def _add_picture(self, item):
        """Put a photo or video at the playhead, above what is there. Its sound, if any, goes where there is room."""
        frame, rate, tracks = self.timeline.playhead, self.project.rate, self.project.tracks
        have = next((m for m in self.project.media if os.path.normcase(m.path) == os.path.normcase(item.path)), None)
        used, first = have or item, not any(t.clips for t in tracks)
        length = T.media_length(used, rate) or max(1, round(T.STILL_SECONDS * rate))
        clip = P.Clip(used.id, frame, length, link=P.new_id() if used.has_audio else "")
        main = next((t.id for t in reversed(tracks) if t.kind == "video"), "")
        added, tracks = {clip.id}, T.place(tracks, clip, main)
        if used.has_audio:
            sound = P.Clip(used.id, frame, length, link=clip.link)
            tracks = T.place_sound(tracks, sound)
            added.add(sound.id)
        self._commit("Add stock", media=self.project.media if have else [*self.project.media, item], tracks=tracks)
        if not have:
            self.media.add(item)
            self._load_previews(item)
        self.timeline.select(added)
        self.show_timeline()
        self.timeline.reveal(clip.id)
        if first:
            self.timeline.zoom_to_fit()

    def _add_sounds(self, sounds: list, label: str):
        """Put (item, frame, frames to leave out at its start) on audio tracks with room. What is there already stays."""
        tracks, media, added, rate = self.project.tracks, list(self.project.media), set(), self.project.rate
        first, new = not any(t.clips for t in tracks), []
        for item, frame, lead in sounds:
            have = next((m for m in media if os.path.normcase(m.path) == os.path.normcase(item.path)), None)
            if have is None:
                media.append(item)
                new.append(item)
            item = have or item
            length = T.media_length(item, rate) or 1
            lead = min(lead, length - 1)
            clip = P.Clip(item.id, frame, length - lead, lead)
            tracks = T.place_sound(tracks, clip)
            added.add(clip.id)
        self._commit(label, media=media, tracks=tracks)
        for item in new:
            self.media.add(item)
            self._load_previews(item)
        self.timeline.select(added)
        self.show_timeline()
        self.timeline.reveal(next(c.id for t in tracks for c in t.clips if c.id in added))
        if first:
            self.timeline.zoom_to_fit()

    def record_voice(self):
        self.show_timeline()
        self.viewer.player.pause()
        self.online.stop()
        dialog, frame = RecordDialog(self.viewer.player, self.music_folder, self), self.timeline.playhead
        dialog.exec()
        self.viewer.seek(frame)
        if not dialog.path:
            return
        try:
            item = probe(str(dialog.path))
        except Exception as e:
            log.warning("Recording not readable", exc_info=True)
            QMessageBox.warning(self, "Not added", f"The recording could not be added: {e}. It is in {dialog.path}.")
            return
        self._add_sounds([(item, frame, round(dialog.lead * self.project.rate))], "Record voice")
        if dialog.recorder.problem or dialog.recorder.lost:
            QMessageBox.warning(self, "Part is missing", f"Saving stopped early: {dialog.recorder.problem}." if dialog.recorder.problem else
                                "The computer was too busy for a moment, so a small part may be missing. Listen to it, and record again if needed.")
        self.statusBar().showMessage(f"Added the recording. It is saved as {dialog.path}", 8000)

    def speak(self):
        """Read the selected texts aloud, or one that is typed."""
        self.show_timeline()
        self.viewer.player.pause()
        self.online.stop()
        texts = sorted((c for c in self.timeline.selected_clips() if c.role == "text" and c.text.content.strip()), key=lambda c: c.start)
        dialog = SpeakDialog(self.jobs, [c.text.content for c in texts], self.viewer.player.output.volume, self)
        if not dialog.exec():
            return
        said, starts = dialog.said, [c.start for c in texts] or [self.timeline.playhead]

        def work(stop, progress):
            made = []
            self.music_folder.mkdir(parents=True, exist_ok=True)
            for i, (text, *how) in enumerate(said):
                if stop.is_set():
                    break
                path = voices.free_name(self.music_folder, f"Voice - {text[:40]}")
                path.write_bytes(voices.speak(text, *how))
                made.append(probe(str(path)))
                progress((i + 1) / len(said))
            return made

        def done(items):
            sounds, at = [], 0
            for item, start in zip(items, starts):
                at = max(at, start)  # a long one pushes the next back, so they never talk at the same time
                sounds.append((item, at, 0))
                at += T.media_length(item, self.project.rate) or 1
            self._add_sounds(sounds, "Text to speech")
        self._run_task("speech", work, done, "Not read aloud", "Making")

    def _say_added(self, item):
        self.statusBar().showMessage(f"Added {item.name}." + (" Name the maker where you publish: use Copy credits." if "CC BY" in item.credit else ""), 10_000)

    def _show_own_audio(self):
        self.library.open("Media", self.media)
        self.media.kind.setCurrentIndex(self.media.kind.findData("audio"))

    def copy_credits(self):
        """Names the makers of the sounds that are used."""
        used = {c.media for s in (self.project, *self.project.sequences) for t in s.tracks for c in t.clips}
        lines = [m.credit for m in self.project.media if m.credit and m.id in used]
        if not lines:
            self.statusBar().showMessage("Nothing from the online library is on the timeline yet.", 6000)
            return
        QGuiApplication.clipboard().setText("\n".join(dict.fromkeys(lines)))
        self.statusBar().showMessage(f"Copied {len(lines)} credit{'s' if len(lines) != 1 else ''}. Paste them in the description of your video.", 8000)

    def _load_previews(self, item):
        if item.missing:
            return

        def image_ready(image, _):
            self.media.set_image(item, image)
            self.timeline.viewport().update()

        def peaks_ready(peaks, _):
            if peaks is not None:
                self.timeline.peaks[item.id] = peaks
                self.timeline.viewport().update()
                if self.viewer.item and self.viewer.item.id == item.id:
                    self.viewer.scrub.set_peaks(peaks)
        self.jobs.run(partial(thumbnail, item, self.cache), image_ready)
        self.jobs.run(partial(proxies.find, item, self.cache / "proxies"), lambda path, _: path and self._got_proxy(item.id, path))
        if item.has_audio:
            self.jobs.run(partial(waveform, item, self.cache, self.jobs.cancel), peaks_ready)

    # --- proxies -----------------------------------------------------------------------------------------------------

    def _large(self) -> list:
        """Large footage in the project that has no proxy yet."""
        return [m for m in self.project.media if proxies.possible(m) and m.width * m.height >= proxies.LARGE and m.id not in self.media.proxies]

    def make_proxies(self, items=None):
        items = self._large() if items is None else items
        if not items:
            self.statusBar().showMessage("Nothing needs a proxy. For smaller footage, right-click it in the media list.", 8000)
            return

        def work(stop, progress):
            for n, item in enumerate(items):
                if path := proxies.make(item, self.cache / "proxies", stop.is_set, lambda done: progress((n + done) / len(items))):
                    self.proxy_made.emit(item.id, path)  # each can be used as soon as it is there

        def done(_):
            self.statusBar().showMessage("Proxies are ready. The preview uses them, and exports use the original files.", 8000)
        self._run_task(items[0].name if len(items) == 1 else f"{len(items)} files", work, done, "Proxies not finished", "Making proxies for")

    def _got_proxy(self, media_id: str, path: str):
        for item in self.project.media:
            if item.id == media_id:
                self.media.proxies[media_id] = path
                self.media.replace(item)
        self._show_proxies()

    def _show_proxies(self):
        self.viewer.use_proxies(self.media.proxies if self.use_proxies.isChecked() else {})
        self.viewer.proxies.setVisible(bool(self.media.proxies))

    def _suggest_proxies(self):
        idle = self.media.proxies and not self.use_proxies.isChecked()
        self.statusBar().showMessage("The preview cannot keep up. " + (
            "Switch on Proxies below the picture." if idle else
            "Playback > Make proxies for large footage makes it smooth." if self._large() else
            "Choose Half or Quarter quality below the picture."), 12_000)

    def delete_proxies(self):
        files = list((self.cache / "proxies").glob("*.mp4"))
        if self._stop_task:
            self.statusBar().showMessage("Wait until the present task is finished, or cancel it.", 6000)
            return
        if not files:
            self.statusBar().showMessage("There are no proxies.", 5000)
            return
        size = sum(f.stat().st_size for f in files) / 1e6
        if QMessageBox.question(self, "Delete proxies", f"Delete {len(files)} prox{'y' if len(files) == 1 else 'ies'} of all projects and free "
                                f"{size:,.0f} MB? Your own files stay as they are, and proxies can be made again.") != QMessageBox.StandardButton.Yes:
            return
        self.media.proxies.clear()
        self._show_proxies()
        item, position, timeline = self.viewer.item, self.viewer.player.position, self.viewer.on_timeline
        self.viewer.player.close()  # Windows does not delete files that are open
        for file in files:
            try:
                file.unlink()
            except OSError as e:
                log.warning("Proxy not deleted: %s", e)
        self.media.set_media(self.project.media)
        if timeline:
            self._shown = None
            self.show_timeline()
        elif item:
            self.viewer.open(item)
        self.viewer.seek(position)
        left = len(list((self.cache / "proxies").glob("*.mp4")))
        self.statusBar().showMessage(f"{left} could not be deleted because they are in use." if left else "Proxies deleted.", 6000)

    def _set_hardware(self):
        """Applies to files opened from now on."""
        HARDWARE["device"] = DECODER if self.use_hardware.isChecked() else ""
        if self.viewer.player.scene:
            scene, position = self.viewer.player.scene, self.viewer.player.position
            self.viewer.player.open(scene, position, self.viewer.on_timeline)

    def _select(self, item):
        """Show one media item in the viewer."""
        self.timeline.select(set())
        self.viewer.open(item)
        if item and item.id in self.timeline.peaks:
            self.viewer.scrub.set_peaks(self.timeline.peaks[item.id])
        self._show_details()

    def _remove(self, items):
        gone = {i.id for i in items}
        used = sum(c.media in gone for s in self.project.all_sequences() for t in s.tracks for c in t.clips)

        def without(tracks):
            return tuple(replace(t, clips=tuple(c for c in t.clips if c.media not in gone)) for t in tracks)
        if self.viewer.item and self.viewer.item.id in gone:
            self.viewer.open(None)
        self.media.take(items)
        self._commit("Remove media", media=[i for i in self.project.media if i.id not in gone], tracks=without(self.project.tracks),
                     sequences=tuple(replace(s, tracks=without(s.tracks)) for s in self.project.sequences))
        clips = f", along with {used} clip{'s' if used > 1 else ''} on the timeline" if used else ""
        self.statusBar().showMessage(f"Removed {len(items)} from the project{clips}. The files on disk are untouched.", 8000)

    def _move_to_folder(self, items, folder: str):
        ids = {i.id for i in items}
        self._commit("Move to folder", media=[replace(m, folder=folder) if m.id in ids else m for m in self.project.media])
        self.media.set_media(self.project.media)

    def _reveal(self, item):
        self._reveal_path(item.path)

    @staticmethod
    def _reveal_path(path):
        reveal(path)

    def locate(self, item):
        suffixes = {"video": VIDEO_EXT, "audio": AUDIO_EXT, "image": IMAGE_EXT}[item.kind]
        name, _ = QFileDialog.getOpenFileName(self, f"Locate {item.name}", self._folder("media"),
                                              f"{item.kind.capitalize()} ({_patterns(suffixes)});;All files (*)")
        if name:
            self.relink(item, Path(name))

    def relink(self, item, file: Path):
        """Use `file` for `item`, and look beside it for anything else that is missing."""
        self._relink_one(item, file, report=True)
        for other in self.project.media:
            beside = file.parent / other.name
            if other is not item and other.missing and beside.is_file():
                self._relink_one(other, beside, report=False)

    def _relink_one(self, item, file: Path, report: bool):
        project = self.project

        def ready(found, error):
            if project is not self.project or item not in project.media:
                return
            try:
                if error:
                    raise P.ProjectError(str(error))
                linked = replace(project, media=list(project.media))
                P.relink(linked, item, found)
            except P.ProjectError as e:
                if report:
                    QMessageBox.warning(self, "File not linked", str(e))
                return
            self.history.record(project, "Locate file", ("locate", file.parent))
            project.media = linked.media
            self.media.proxies.pop(found.id, None)
            self._show_proxies()
            self.media.replace(found)
            self._load_previews(found)
            if self.viewer.item is item:
                self._select(found)
            self._refresh()
        self.jobs.run(partial(probe, str(file)), ready)

    # --- window events -----------------------------------------------------------------------------------------------

    def dragEnterEvent(self, event):
        if any(u.isLocalFile() for u in event.mimeData().urls()):
            event.acceptProposedAction()

    def dropEvent(self, event):
        paths = [Path(u.toLocalFile()) for u in event.mimeData().urls() if u.isLocalFile()]
        event.acceptProposedAction()
        # Finish the drop first, so a question to the user does not freeze File Explorer.
        if len(paths) == 1 and paths[0].suffix.lower() == P.EXTENSION:
            QTimer.singleShot(0, partial(self.open_path, paths[0]))
        else:
            QTimer.singleShot(0, partial(self.import_paths, paths))

    def closeEvent(self, event):
        if self.exports.current and QMessageBox.question(
                self, APP_NAME, "An export is still running. Stop it and exit?") != QMessageBox.StandardButton.Yes:
            event.ignore()
            return
        if not self._confirm_leave():
            event.ignore()
            return
        self.exports.close()
        self.settings.setValue("geometry", self.saveGeometry())
        self.settings.setValue("layout", self.saveState(LAYOUT))
        self._autosave.stop()
        if self._stop_task:
            self._stop_task.set()
        self.online.stop()
        self.viewer.player.close()
        self.jobs.close()
        self.recovery.close()
        event.accept()
