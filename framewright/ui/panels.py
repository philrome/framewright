"""Media list, details panel and the project settings dialog."""
from functools import partial
from pathlib import Path

from PySide6.QtCore import QElapsedTimer, QMimeData, QPoint, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QCursor, QAction, QColor, QFont, QIcon, QImage, QPainter, QPixmap, QTextCursor
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QGridLayout,
                               QHBoxLayout, QInputDialog,
                               QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu, QPushButton, QScrollArea,
                               QSizePolicy, QSpinBox, QStackedWidget, QTextBrowser, QToolButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from ..core.project import MediaItem, Project
from ..core.timebase import RATES, rate_label, timecode
from ..media.proxies import possible
from ..render.effects import EFFECTS, GRADING, TRANSITIONS
from ..render.filters import FILTERS
from ..render.kinds import Kind
from ..render.motions import MOTIONS
from ..render.stickers import MOVING, STICKERS
from ..render.text import PRESETS
from ..system import CTRL, FILES
from . import theme
from .timeline import EFFECT_MIME, MEDIA_MIME

TILE = QSize(124, 70)


def _tile(item: MediaItem, image: QImage | None, ratio: float, proxy=False) -> QPixmap:
    """A thumbnail on a fixed-size plate, with a bar showing what kind of media it is."""
    tile = QPixmap(TILE * ratio)
    tile.setDevicePixelRatio(ratio)
    tile.fill(QColor(theme.SURROUND))
    p = QPainter(tile)
    w, h = TILE.width(), TILE.height() - 3
    if image and not image.isNull():
        size = image.size().scaled(w, h, Qt.AspectRatioMode.KeepAspectRatio)
        sharp = image.scaled(size * ratio, mode=Qt.TransformationMode.SmoothTransformation)
        sharp.setDevicePixelRatio(ratio)
        p.drawImage((w - size.width()) // 2, (h - size.height()) // 2, sharp)
    else:
        p.drawPixmap((w - 28) // 2, (h - 28) // 2, theme.pixmap(item.kind, 28, theme.KIND[item.kind]))
    p.fillRect(0, h, w, 3, QColor(theme.KIND[item.kind]))
    if item.missing:
        p.fillRect(0, 0, w, h, QColor(27, 27, 27, 200))
        p.setPen(QColor(theme.ALERT))
        p.drawText(0, 0, w, h, Qt.AlignmentFlag.AlignCenter, "File missing")
    elif item.kind != "image":
        p.setFont(QFont(theme.NUMBERS, 8))
        text = duration(item)
        box = QRect(0, 0, p.fontMetrics().horizontalAdvance(text) + 8, 15)
        box.moveBottomRight(QPoint(w - 1, h - 1))
        p.fillRect(box, QColor(0, 0, 0, 170))
        p.setPen(QColor(theme.TEXT))
        p.drawText(box, Qt.AlignmentFlag.AlignCenter, text)
        if proxy:
            box = QRect(1, 1, p.fontMetrics().horizontalAdvance("Proxy") + 8, 15)
            p.fillRect(box, QColor(0, 0, 0, 170))
            p.drawText(box, Qt.AlignmentFlag.AlignCenter, "Proxy")
    p.end()
    return tile


def duration(item: MediaItem) -> str:
    s = round(item.frames / item.rate)
    return f"{s // 60}:{s % 60:02}" if s < 3600 else f"{s // 3600}:{s // 60 % 60:02}:{s % 60:02}"


class _MediaList(QListWidget):
    def mimeData(self, rows):
        data = QMimeData()
        ids = [r.data(Qt.ItemDataRole.UserRole).id for r in rows]
        data.setData(MEDIA_MIME, " ".join(ids).encode())
        return data


class MediaPanel(QWidget):
    selected = Signal(object)  # MediaItem or None
    import_clicked = Signal()
    locate = Signal(object)
    reveal = Signal(object)
    remove = Signal(list)
    add_to_timeline = Signal(list)
    move_to_folder = Signal(list, str)
    make_proxies = Signal(list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.images = {}  # media id -> QImage
        self.proxies = {}  # media id -> path of its proxy. Filled by the window
        self.search = QLineEdit(placeholderText="Search media", clearButtonEnabled=True, accessibleName="Search media")
        self.kind = QComboBox(accessibleName="Show kind")
        for label, kind in (("All", ""), ("Video", "video"), ("Audio", "audio"), ("Images", "image")):
            self.kind.addItem(label, kind)
        self.list = _MediaList(viewMode=QListWidget.ViewMode.IconMode, resizeMode=QListWidget.ResizeMode.Adjust,
                                movement=QListWidget.Movement.Static, iconSize=TILE, gridSize=QSize(140, 104),
                                wordWrap=False, textElideMode=Qt.TextElideMode.ElideMiddle,
                                selectionMode=QAbstractItemView.SelectionMode.ExtendedSelection,
                                contextMenuPolicy=Qt.ContextMenuPolicy.CustomContextMenu, accessibleName="Media")
        self.list.setDragDropMode(QAbstractItemView.DragDropMode.DragOnly)
        self.folder = QComboBox(accessibleName="Folder")
        self.empty = QLabel("Drop files or folders here", alignment=Qt.AlignmentFlag.AlignCenter)
        self.empty.setProperty("role", "dim")
        button = QPushButton("Import media")
        button.clicked.connect(self.import_clicked)

        top = QHBoxLayout()
        top.addWidget(self.search, 1)
        top.addWidget(self.kind)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.addWidget(button)
        layout.addLayout(top)
        layout.addWidget(self.folder)
        layout.addWidget(self.empty, 1)
        layout.addWidget(self.list, 1)

        self.search.textChanged.connect(self._filter)
        self.kind.currentIndexChanged.connect(self._filter)
        self.list.currentItemChanged.connect(lambda now, _: self.selected.emit(self._media(now)))
        self.folder.currentIndexChanged.connect(self._filter)
        self.list.itemDoubleClicked.connect(lambda row: self.add_to_timeline.emit([self._media(row)]))
        self.list.customContextMenuRequested.connect(self._menu)
        delete = QAction("Remove", self.list, shortcut="Delete", shortcutContext=Qt.ShortcutContext.WidgetShortcut)
        delete.triggered.connect(self._remove)
        self.list.addAction(delete)
        self._refresh_empty()

    @staticmethod
    def _media(row: QListWidgetItem | None) -> MediaItem | None:
        return row.data(Qt.ItemDataRole.UserRole) if row else None

    def _rows(self):
        return (self.list.item(i) for i in range(self.list.count()))

    def set_media(self, media: list[MediaItem]):
        self.list.blockSignals(True)  # rebuilding is not the user selecting something
        self.list.clear()
        self.list.blockSignals(False)
        for item in media:
            self.add(item)
        self._refresh_empty()

    def add(self, item: MediaItem):
        row = QListWidgetItem()
        self._fill(row, item)
        self.list.addItem(row)
        self._filter()
        self._refresh_empty()

    def _fill(self, row: QListWidgetItem, item: MediaItem):
        row.setData(Qt.ItemDataRole.UserRole, item)
        row.setText(item.name)
        proxy = item.id in self.proxies
        row.setToolTip(item.path + ("\nHas a proxy, a light copy for smooth playback" if proxy else ""))
        tile = _tile(item, self.images.get(item.id), self.devicePixelRatio(), proxy)
        icon = QIcon(tile)
        icon.addPixmap(tile, QIcon.Mode.Selected)  # otherwise Qt tints the selected thumbnail
        row.setIcon(icon)

    def replace(self, item: MediaItem):
        """Redraw the row with this item's id, for a new thumbnail or a relinked file."""
        for row in self._rows():
            if self._media(row).id == item.id:
                self._fill(row, item)

    def set_image(self, item: MediaItem, image: QImage | None):
        if image:
            self.images[item.id] = image
            self.replace(item)

    def take(self, items: list[MediaItem]):
        gone = {i.id for i in items}
        for row in [r for r in self._rows() if self._media(r).id in gone]:
            self.list.takeItem(self.list.row(row))
        self._refresh_empty()

    def _refresh_empty(self):
        has_media = self.list.count() > 0
        names = sorted({self._media(r).folder for r in self._rows()} - {""}, key=str.casefold)
        wanted = [("All folders", None), *((n, n) for n in names), ("Not in a folder", "")] if names else []
        if wanted != [(self.folder.itemText(i), self.folder.itemData(i)) for i in range(self.folder.count())]:
            chosen = self.folder.currentData()
            self.folder.clear()
            for label, value in wanted:
                self.folder.addItem(label, value)
            self.folder.setCurrentIndex(max(0, self.folder.findData(chosen)) if chosen is not None else 0)
        self.folder.setVisible(bool(names))
        self.list.setVisible(has_media)
        self.empty.setVisible(not has_media)

    def _filter(self):
        text, kind, folder = self.search.text().casefold(), self.kind.currentData(), self.folder.currentData()
        for row in self._rows():
            item = self._media(row)
            row.setHidden(text not in item.name.casefold() or bool(kind) and kind != item.kind
                          or folder is not None and folder != item.folder)

    def current(self) -> MediaItem | None:
        return self._media(self.list.currentItem())

    def _selected(self):
        return [self._media(r) for r in self.list.selectedItems() if not r.isHidden()]

    def _remove(self):
        if items := self._selected():
            self.remove.emit(items)

    def _new_folder(self):
        name, ok = QInputDialog.getText(self, "New folder", "Name")
        if ok and name.strip():
            self.move_to_folder.emit(self._selected(), name.strip())

    def _menu(self, point):
        item = self._media(self.list.itemAt(point))
        if item is None:
            return
        menu = QMenu(self)
        menu.addAction("Add to timeline", lambda: self.add_to_timeline.emit(self._selected()))
        folders = menu.addMenu("Move to folder")
        for name in sorted({self._media(r).folder for r in self._rows()} - {""}, key=str.casefold):
            folders.addAction(name.replace("&", "&&"), partial(self.move_to_folder.emit, self._selected(), name))
        folders.addAction("New folder…", self._new_folder)
        if item.folder:
            folders.addAction("No folder", partial(self.move_to_folder.emit, self._selected(), ""))
        menu.addSeparator()
        light = [i for i in self._selected() if possible(i) and i.id not in self.proxies]
        action = menu.addAction("Make proxy for smooth playback", lambda: self.make_proxies.emit(light))
        action.setEnabled(bool(light))
        menu.addAction("Locate file…", lambda: self.locate.emit(item))
        menu.addAction(f"Show in {FILES}", lambda: self.reveal.emit(item)).setEnabled(not item.missing)
        menu.addSeparator()
        menu.addAction("Remove from project", self._remove)
        menu.exec(self.list.viewport().mapToGlobal(point))


class _EffectList(QListWidget):
    def mimeData(self, rows):
        data = QMimeData()
        data.setData(EFFECT_MIME, rows[0].data(Qt.ItemDataRole.UserRole).encode())
        return data


KINDS = {"effect": {n: k for n, k in EFFECTS.items() if n not in GRADING and n not in FILTERS}, "transition": TRANSITIONS,
         "filter": FILTERS, "motion": MOTIONS,
         "text": {n: Kind(label, group, "") for n, (label, group, _, _) in PRESETS.items()},
         "sticker": STICKERS,
         "layer": {"adjust": Kind("Adjustment layer", "Layers", ""), "solid": Kind("Solid colour", "Layers", "")}}
HINTS = {"effect": "Drag onto a clip, or select a clip and double-click here.",
         "transition": "Drag onto a clip, or select a clip and double-click here. It goes to the nearest end of the clip.",
         "filter": "Drag onto a clip, or select a clip and double-click here. A clip has one filter at a time. Set its strength in Details.",
         "motion": "Drag onto a clip, or select a clip and double-click here. Where two clips touch, it becomes the transition between them.",
         "text": "Drag to the timeline, or double-click to add it at the playhead.",
         "sticker": "Drag to the timeline, or double-click to add it at the playhead. Any of them can move more with Animations.",
         "layer": "Drag to the timeline, or double-click to add it at the playhead. An adjustment layer changes everything below it: "
                  "add it, then set colour or effects in Details."}


class EffectsPanel(QWidget):
    """Tiles of effects, filters, transitions, animations, text styles or layers. Names are "effect blur" or "transition wipe"."""
    chosen = Signal(str)
    command = Signal(str)  # the buttons below the text styles

    def __init__(self, use: str, parent=None):
        super().__init__(parent)
        self.use, self.kinds = use, KINDS[use]
        self.draw = None  # gives the sample picture for a name, or None while the preview is not ready
        what = {"text": "text styles", "motion": "animations"}.get(use, f"{use}s")
        self.search = QLineEdit(placeholderText=f"Search {what}", clearButtonEnabled=True, accessibleName=f"Search {what}")
        self.group = QComboBox(accessibleName="Group")
        self.group.addItem("All", "")
        for group in dict.fromkeys(k.group for k in self.kinds.values()):
            self.group.addItem(group, group)
        self.group.setVisible(self.group.count() > 2)
        self.list = _EffectList(viewMode=QListWidget.ViewMode.IconMode, resizeMode=QListWidget.ResizeMode.Adjust,
                                movement=QListWidget.Movement.Static, iconSize=TILE, gridSize=QSize(140, 104),
                                textElideMode=Qt.TextElideMode.ElideRight, accessibleName=what.capitalize())
        self.list.setDragDropMode(QAbstractItemView.DragDropMode.DragOnly)
        blank = QPixmap(TILE)  # keeps the place until the picture is drawn
        blank.fill(QColor(theme.CONTROL))
        for name, kind in self.kinds.items():
            row = QListWidgetItem(kind.label, self.list)
            row.setData(Qt.ItemDataRole.UserRole, f"{'effect' if use == 'filter' else use} {name}")
            row.setToolTip(kind.label)
            row.setIcon(QIcon(blank))
            row.setSizeHint(QSize(136, 100))
        self.search.setVisible(use != "layer")
        hint = QLabel(HINTS[use], wordWrap=True)
        hint.setProperty("role", "dim")
        top = QHBoxLayout()
        top.addWidget(self.search, 1)
        top.addWidget(self.group)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.addLayout(top)
        layout.addWidget(hint)
        layout.addWidget(self.list, 1)
        if use == "text":
            subtitles = QPushButton("Subtitles and captions")
            menu = QMenu(subtitles)
            for text, name in (("Import subtitles (SRT)…", "import_srt"), ("Export subtitles (SRT)…", "export_srt"),
                               ("Make captions from speech…", "captions")):
                menu.addAction(text, partial(self.command.emit, name))
            subtitles.setMenu(menu)
            layout.addWidget(subtitles)
        self.search.textChanged.connect(self._filter)
        self.group.currentIndexChanged.connect(self._filter)
        self.list.itemActivated.connect(lambda row: self.chosen.emit(row.data(Qt.ItemDataRole.UserRole)))
        self._waiting = [self.list.item(i) for i in range(self.list.count())]
        self._timer = QTimer(self, interval=15)
        self._timer.timeout.connect(self._draw_next)
        self._playing, self._since = None, QElapsedTimer()
        self._play_timer = QTimer(self, interval=50)
        self._play_timer.timeout.connect(self._play)

    def showEvent(self, event):
        super().showEvent(event)
        if self._waiting:
            self._timer.start()
        if self.use == "sticker":
            self._play_timer.start()

    def hideEvent(self, event):
        super().hideEvent(event)
        self._timer.stop()
        self._play_timer.stop()

    def _play(self):
        """Moves the sticker under the mouse, or the chosen one when the keyboard is used."""
        view = self.list.viewport()
        row = self.list.itemAt(view.mapFromGlobal(QCursor.pos())) if view.underMouse() else self.list.currentItem() if self.list.hasFocus() else None
        if row in self._waiting or (row and row.data(Qt.ItemDataRole.UserRole).split()[1] not in MOVING):
            row = None
        if row is not self._playing:
            if self._playing:
                self._show_tile(self._playing)
            self._playing = row
            self._since.start()
        if row:
            # Those that end start again after a while, or there would be nothing to see.
            _, _, length, again, _ = MOVING[row.data(Qt.ItemDataRole.UserRole).split()[1]]
            seconds = self._since.elapsed() / 1000
            self._show_tile(row, seconds if again else seconds % (length + 0.8))

    def _show_tile(self, row: QListWidgetItem, *moment) -> bool:
        image = self.draw(row.data(Qt.ItemDataRole.UserRole), *moment) if self.draw else None
        if image:
            tile = QPixmap.fromImage(image)
            icon = QIcon(tile)
            icon.addPixmap(tile, QIcon.Mode.Selected)
            row.setIcon(icon)
        return bool(image)

    def _draw_next(self):
        """One tile at a time, so opening the panel never makes the window wait."""
        if not self._waiting:
            self._timer.stop()
        elif self._show_tile(self._waiting[0]):
            self._waiting.pop(0)

    def _filter(self):
        text, group = self.search.text().casefold(), self.group.currentData()
        for i in range(self.list.count()):
            row = self.list.item(i)
            kind = self.kinds[row.data(Qt.ItemDataRole.UserRole).split()[1]]
            row.setHidden(text not in f"{kind.group} {kind.label}".casefold() or bool(group) and group != kind.group)


class Library(QWidget):
    """Everything that can go on the timeline, behind a row of large tabs."""

    COLUMNS = 5

    def __init__(self, pages: dict[str, tuple[str, QWidget]], parent=None):
        """`pages` is name -> (icon, page). A page can be behind more than one name."""
        super().__init__(parent)
        self.media, self.stack, self.tabs = pages["Media"][1], QStackedWidget(), {}
        group = QButtonGroup(self)
        grid = QGridLayout(horizontalSpacing=0, verticalSpacing=2)
        grid.setContentsMargins(4, 4, 4, 2)
        for i, (name, (icon, page)) in enumerate(pages.items()):
            self.stack.addWidget(page)
            tab = self.tabs[name] = QToolButton(text=name, icon=theme.icon(icon), checkable=True,
                                                toolButtonStyle=Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
            tab.setProperty("tab", "yes")
            tab.setStyleSheet("padding: 5px 4px;")
            tab.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            tab.clicked.connect(partial(self.open, name, page))
            group.addButton(tab)
            grid.addWidget(tab, i // self.COLUMNS, i % self.COLUMNS)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addLayout(grid)
        layout.addWidget(self.stack, 1)
        self.tabs["Media"].setChecked(True)

    def open(self, name: str, page: QWidget, *_):
        self.tabs[name].setChecked(True)
        self.stack.setCurrentWidget(page)
        if page is self.media:
            self.media.kind.setCurrentIndex(0)


def _size_text(size: int) -> str:
    return f"{size / 1e9:.2f} GB" if size >= 1e9 else f"{size / 1e6:.1f} MB" if size >= 1e6 else f"{size / 1e3:.0f} KB"


class Details(QScrollArea):
    """Facts about the selected media, or about the project when nothing is selected."""
    edit_project = Signal()
    locate = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setMinimumWidth(370)  # the same for every page, so the preview does not jump

    def show_page(self, page: QWidget, keep_position=False):
        """Replace the contents. The old ones may be what the user just clicked, so they go a moment later."""
        position = self.verticalScrollBar().value()
        if old := self.takeWidget():
            old.hide()
            old.deleteLater()
        self.setWidget(page)
        if keep_position:
            page.adjustSize()
            self.verticalScrollBar().setValue(position)

    def show_item(self, item: MediaItem | None, project: Project):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(12, 12, 12, 12)
        heading = QLabel((item or project).name, wordWrap=True)
        heading.setProperty("role", "heading")
        layout.addWidget(heading)
        if item is None:
            rows = [("Frame size", f"{project.width} × {project.height}"),
                    ("Frame rate", f"{rate_label(project.rate)} fps"), ("Media", str(len(project.media)))]
            button = QPushButton("Project settings")
            button.clicked.connect(self.edit_project)
            tip = QLabel("Click a clip on the timeline to change its size, effects, speed and sound here.", wordWrap=True)
            tip.setProperty("role", "dim")
            layout.addWidget(tip)
        else:
            rows = self._media_rows(item)
            button = None
            if item.missing:
                warning = QLabel("The file has been moved, renamed or deleted.", wordWrap=True)
                warning.setProperty("role", "alert")
                layout.addWidget(warning)
                button = QPushButton("Locate file")
                button.clicked.connect(lambda: self.locate.emit(item))
        form = QFormLayout(rowWrapPolicy=QFormLayout.RowWrapPolicy.DontWrapRows, horizontalSpacing=14)
        for name, value in rows:
            label = QLabel(name)
            label.setProperty("role", "dim")
            text = QLabel(value, wordWrap=True, textInteractionFlags=Qt.TextInteractionFlag.TextSelectableByMouse)
            form.addRow(label, text)
        layout.addLayout(form)
        if button:
            layout.addWidget(button, 0, Qt.AlignmentFlag.AlignLeft)
        layout.addStretch(1)
        self.show_page(page)

    @staticmethod
    def _media_rows(item: MediaItem):
        rows = [("Kind", item.kind.capitalize())]
        if item.kind != "audio":
            rows.append(("Frame size", f"{item.width} × {item.height}"))
        if item.kind == "video":
            rows.append(("Frame rate", f"{rate_label(item.rate)} fps"))
        if item.kind != "image":
            rows.append(("Duration", timecode(item.frames, item.rate)))
        if item.video_codec:
            rows.append(("Format" if item.kind == "image" else "Video codec", item.video_codec.upper()))
        if item.has_audio:
            channels = {1: "mono", 2: "stereo"}.get(item.channels, f"{item.channels} channels")
            rows += [("Audio codec", item.audio_codec.upper()), ("Audio", f"{item.audio_rate / 1000:g} kHz, {channels}")]
        zero_width_break = item.path.replace("\\", "\\​")  # lets long paths wrap
        if item.credit:
            rows.append(("Credit", item.credit))
        return rows + [("File size", _size_text(item.file_size)), ("Location", zero_width_break)]


class GuideDialog(QDialog):
    """The user guide, which comes with the app."""

    def __init__(self, parent=None):
        super().__init__(parent, windowTitle="Guide")
        self.text = QTextBrowser(openExternalLinks=True, accessibleName="Guide")
        self.text.setMarkdown((Path(__file__).parent.parent / "guide.md").read_text(encoding="utf-8"))
        search = QLineEdit(placeholderText="Search the guide, then press Enter", clearButtonEnabled=True, accessibleName="Search the guide")
        search.returnPressed.connect(lambda: self.find(search.text()))
        layout = QVBoxLayout(self)
        layout.addWidget(search)
        layout.addWidget(self.text)
        self.resize(820, 720)

    def find(self, words: str):
        """Go to the next place with these words, and start again from the top after the last."""
        if words and not self.text.find(words):
            self.text.moveCursor(QTextCursor.MoveOperation.Start)
            self.text.find(words)


class ShortcutsDialog(QDialog):
    """Every key and mouse gesture. The keys come from the menus, so the list cannot go out of date."""
    MOUSE = (("Preview", (("Drag a clip", "Move it"), ("Drag a corner, a side, the round handle", "Scale, stretch, rotate"),
                          ("Hold Shift", "Keep straight, or rotate in steps of 15°"), ("Wheel", "Zoom in and out"),
                          ("Drag with the middle button", "Move around while zoomed in"))),
             ("Masks", (("Drag a point or the whole shape", "Change it"), ("Click the outline", "Add a point"),
                        ("Double-click a point", "Curve or corner"), ("Hold Alt while dragging a handle", "Move one side only"),
                        ("Delete, Escape", "Remove the point, finish editing"))),
             ("Text", (("Double-click text in the preview", "Type in the picture"), ("Click beside it, Escape", "Finish"))),
             ("Tracking", (("Drag a box around something", "Follow it through the clip"),
                           ("Drag the box or its corners", "Correct it, then continue from there"))),
             ("Colour", (("Double-click a wheel or a curve point", "Reset or remove it"),)),
             ("Timeline", (("Double-click a compound clip", "Open it"), ("Drag a clip or its edge", "Move or trim"), ("Alt+click", "Select one clip of a group"),
                           (f"{CTRL}+wheel, Shift+wheel", "Zoom, scroll sideways"))),
             ("Details", (("Drag a setting's name sideways", "Change the number; hold Shift for small steps"),
                          ("Diamond", "Animate this setting with keyframes"))))

    def __init__(self, keys: list[tuple[str, str]], parent=None):
        super().__init__(parent, windowTitle="Keys and mouse")
        tree = QTreeWidget(columnCount=2, headerHidden=True, accessibleName="Keys and mouse",
                           selectionMode=QAbstractItemView.SelectionMode.NoSelection)
        for title, rows in (*self.MOUSE, ("Keys", keys)):
            group = QTreeWidgetItem(tree, [title])
            for row in rows:
                QTreeWidgetItem(group, list(row))
            group.setExpanded(True)
        tree.resizeColumnToContents(0)
        close = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        close.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(tree)
        layout.addWidget(close)
        self.resize(620, 620)


class ProjectDialog(QDialog):
    PRESETS = (("Landscape 1080p, 16:9", 1920, 1080), ("Landscape 4K, 16:9", 3840, 2160),
               ("Vertical, 9:16", 1080, 1920), ("Square, 1:1", 1080, 1080), ("Portrait, 4:5", 1080, 1350))

    def __init__(self, project: Project, title: str, accept: str, parent=None):
        super().__init__(parent, windowTitle=title)
        self.name = QLineEdit(project.name)
        self.name.selectAll()
        self.preset = QComboBox()
        for label, w, h in self.PRESETS:
            self.preset.addItem(label, (w, h))
        self.preset.addItem("Custom", None)
        self.width_box = QSpinBox(minimum=16, maximum=8192, singleStep=2, value=project.width, accessibleName="Width")
        self.height_box = QSpinBox(minimum=16, maximum=8192, singleStep=2, value=project.height, accessibleName="Height")
        self.rate = QComboBox()
        for label, rate in RATES.items():
            self.rate.addItem(f"{label} fps", rate)
        if project.rate not in RATES.values():
            self.rate.addItem(f"{rate_label(project.rate)} fps", project.rate)
        self.rate.setCurrentIndex([self.rate.itemData(i) for i in range(self.rate.count())].index(project.rate))

        size = QHBoxLayout()
        size.addWidget(self.width_box)
        size.addWidget(QLabel("×"))
        size.addWidget(self.height_box)
        size.addStretch(1)
        form = QFormLayout(verticalSpacing=10, horizontalSpacing=16)
        form.addRow("Name", self.name)
        form.addRow("Shape", self.preset)
        form.addRow("Frame size", size)
        form.addRow("Frame rate", self.rate)
        buttons = QDialogButtonBox(self)  # its window has to be known before setDefault
        ok = buttons.addButton(accept, QDialogButtonBox.ButtonRole.AcceptRole)
        ok.setDefault(True)
        buttons.addButton(QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(16)
        layout.addLayout(form)
        layout.addWidget(buttons)
        self.setMinimumWidth(380)

        self.preset.activated.connect(self._use_preset)
        self.width_box.valueChanged.connect(self._match_preset)
        self.height_box.valueChanged.connect(self._match_preset)
        self._match_preset()

    def _use_preset(self):
        if size := self.preset.currentData():
            self.width_box.setValue(size[0])
            self.height_box.setValue(size[1])

    def _match_preset(self):
        sizes = [(w, h) for _, w, h in self.PRESETS]
        size = self.width_box.value(), self.height_box.value()
        self.preset.setCurrentIndex(sizes.index(size) if size in sizes else len(sizes))

    def apply(self, project: Project):
        project.name = self.name.text().strip() or "Untitled"
        # Video encoders need even sizes.
        project.width, project.height = self.width_box.value() // 2 * 2, self.height_box.value() // 2 * 2
        project.rate = self.rate.currentData()
