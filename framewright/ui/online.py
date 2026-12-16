"""Searching the internet from the library: free music and sound effects, and free photos and videos."""
import html
from functools import partial

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QImage, QPixmap
from PySide6.QtWidgets import (QButtonGroup, QComboBox, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QPushButton, QScrollArea,
                               QSizePolicy, QToolButton, QVBoxLayout, QWidget)

from ..media import online
from ..playback.listener import Listener
from . import theme
from .jobs import Jobs

BROWSE = {
    "music": ("Happy", "Calm", "Epic", "Sad", "Love", "Energetic", "Dark", "Funny", "Cinematic", "Ambient", "Electronic", "Dance", "Hip hop", "Rock",
              "Pop", "Jazz", "Blues", "Classical", "Piano", "Guitar", "Acoustic", "Folk", "Reggae", "Chill", "Summer", "Christmas", "Travel", "Corporate"),
    "sound": ("Whoosh", "Click", "Pop", "Ding", "Notification", "Camera shutter", "Keyboard", "Applause", "Crowd", "Laugh", "Footsteps", "Door", "Car",
              "Rain", "Thunder", "Wind", "Sea waves", "Birds", "Dog", "Cat", "Fire", "Explosion", "Glass", "Bell", "Drum roll", "Suspense", "Glitch",
              "Game", "Magic", "Cash register"),
    "photo": ("Nature", "Mountains", "Beach", "Forest", "Sky", "Sunset", "City", "Street", "People", "Family", "Office", "Business", "Technology",
              "Food", "Coffee", "Travel", "Sport", "Music", "Animals", "Flowers", "Winter", "Christmas", "Wedding", "Texture", "Paper", "Space"),
    "video": ("Nature", "Waterfall", "Sea waves", "Forest", "Clouds", "Sunset", "City", "Traffic", "Train", "Aerial", "Timelapse", "Slow motion", "People",
              "Cooking", "Coffee", "Dance", "Sport", "Birds", "Cat", "Dog", "Flowers", "Rain", "Snow", "Fire", "Fireworks", "Space", "Earth"),
}


BROWSE["photos"] = BROWSE["photo"]


class _Row(QWidget):
    """One sound: listen, what it is, and add."""

    def __init__(self, found: online.Found, panel):
        super().__init__()
        self.found = found
        self.play = QToolButton(icon=theme.icon("play"), accessibleName=f"Listen to {found.title}", toolTip="Listen", autoRaise=True)
        self.play.clicked.connect(partial(panel.listen, self))
        title = self.title = QLabel(textFormat=Qt.TextFormat.PlainText)
        title.setToolTip(found.title)
        title.setMinimumWidth(40)
        title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        title.setText(found.title)
        seconds = max(1, round(found.seconds))
        self.about = f"{seconds // 60}:{seconds % 60:02}  {found.creator}"
        self.note = QLabel(self.about, textFormat=Qt.TextFormat.PlainText)
        self.note.setToolTip(f"{online.LICENCES[found.licence]}\n{found.credit}")
        self.note.setProperty("role", "dim")
        self.note.setMinimumWidth(40)
        self.note.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.add = QToolButton(icon=theme.icon("plus"), accessibleName=f"Add {found.title}", toolTip="Download it and add it at the playhead", autoRaise=True)
        self.add.clicked.connect(lambda: panel.wanted.emit(found))
        words = QVBoxLayout(spacing=0)
        words.addWidget(title)
        words.addWidget(self.note)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 3, 0, 3)
        layout.addWidget(self.play)
        layout.addLayout(words, 1)
        layout.addWidget(self.add)


class Finder(QWidget):
    """Kinds to choose from, a search box, and what was found. Each page shows that in its own way."""
    wanted = Signal(object)  # online.Found: download it and put it on the timeline
    credits_wanted = Signal()
    KINDS = ()  # (name, label, what the search box says)
    SOURCE = ""  # where it comes from
    FIRST = ""  # what to search for when nothing is typed

    def __init__(self, jobs: Jobs, results: QWidget, parent=None):
        super().__init__(parent)
        self.jobs, self.busy = jobs, {}
        self.kind, self.page, self._turn, self._asked = self.KINDS[0][0], 0, 0, False
        self.kinds, self.top = QButtonGroup(self), QHBoxLayout(spacing=4)
        for kind, text, _ in self.KINDS:
            b = QPushButton(text, checkable=True, checked=kind == self.kind)
            b.clicked.connect(partial(self._use_kind, kind))
            self.kinds.addButton(b)
            self.top.addWidget(b, 1)
        self.search = QLineEdit(clearButtonEnabled=True, accessibleName="Search online")
        self.search.returnPressed.connect(self.find)
        self.browse = QComboBox(accessibleName="Browse")
        self.browse.activated.connect(self._browse)
        self.state = QLabel(wordWrap=True, textFormat=Qt.TextFormat.PlainText, alignment=Qt.AlignmentFlag.AlignCenter)
        self.state.setProperty("role", "dim")
        self.more = QPushButton("Show more")
        self.more.clicked.connect(lambda: self._load(self.page + 1))
        credits = QPushButton("Copy credits", toolTip="Text that names the makers of what you used. Paste it where you publish the video")
        credits.clicked.connect(self.credits_wanted)
        source = QLabel(self.SOURCE, wordWrap=True)
        source.setProperty("role", "dim")
        find = QHBoxLayout()
        find.addWidget(self.search, 1)
        find.addWidget(self.browse)
        bottom = QHBoxLayout()
        bottom.addWidget(source, 1)
        bottom.addWidget(credits)
        self.all = QVBoxLayout(self)
        self.all.setContentsMargins(8, 8, 8, 8)
        self.all.addLayout(self.top)
        self.all.addLayout(find)
        self.all.addWidget(results, 1)
        self.all.addLayout(bottom)
        self._fill_browse()

    def showEvent(self, event):
        super().showEvent(event)
        if not self._asked:
            self.find()

    def _fill_browse(self):
        self.search.setPlaceholderText(next(hint for kind, _, hint in self.KINDS if kind == self.kind))
        self.browse.clear()
        self.browse.addItem("Browse", "")
        for word in BROWSE[self.kind]:
            self.browse.addItem(word, word)

    def _use_kind(self, kind: str):
        if kind != self.kind:
            self.kind = kind
            self.search.clear()
            self._fill_browse()
            self.find()

    def _browse(self):
        self.search.setText(self.browse.currentData())
        self.find()

    def find(self):
        self._asked = True
        self._clear()
        self._load(1)

    def _load(self, page: int):
        self._turn += 1
        self.state.setText("Searching…")
        self.state.show()
        self.more.hide()
        self.jobs.run(partial(online.search, self.search.text().strip() or self.FIRST, self.kind, page), partial(self._loaded, self._turn, page))

    def _loaded(self, turn: int, page: int, result, error):
        if turn != self._turn:  # something else was searched meanwhile
            return
        if error:
            self._asked = page > 1  # try again when the page is next opened
            self.state.setText(f"Nothing to show: {error}.")
            self.more.setText("Try again")
            self.more.setVisible(True)
            self.page = page - 1
            return
        found, more = result
        self.page = page
        for f in found:
            self._add(f)
            if f.id in self.busy:
                self.show_progress(f.id, self.busy[f.id])
        self.state.setText("" if self._count() else "Nothing found. Try another word, in English if you can.")
        self.state.setVisible(not self._count())
        self.more.setText("Show more")
        self.more.setVisible(more)


class OnlinePanel(Finder):
    KINDS = (("music", "Music", "Search songs, press Enter"), ("sound", "Sound effects", "Search sounds, press Enter"))
    SOURCE = "Free to use in any video. Some ask you to name the maker. Found with Openverse."
    own_wanted = Signal()  # the sounds already in the project
    record_wanted = Signal()
    speak_wanted = Signal()
    listening = Signal()

    def __init__(self, jobs: Jobs, parent=None):
        self.rows = QVBoxLayout(spacing=0)
        content = QWidget()
        inside = QVBoxLayout(content)
        inside.setContentsMargins(0, 0, 4, 0)
        inside.addLayout(self.rows)
        area = QScrollArea(widgetResizable=True, horizontalScrollBarPolicy=Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        area.setWidget(content)
        super().__init__(jobs, area, parent)
        self.area = area
        inside.addWidget(self.state)
        inside.addWidget(self.more)
        inside.addStretch(1)
        self.listener = Listener()
        self.volume = lambda: 1.0
        self.playing = None  # the row being listened to
        own = QPushButton("My audio", toolTip="Sounds that are in this project already")
        own.clicked.connect(self.own_wanted)
        self.top.addWidget(own, 1)
        make = QHBoxLayout(spacing=4)
        for icon, text, signal in (("mic", "Record voice", self.record_wanted), ("text", "Text to speech", self.speak_wanted)):
            b = QPushButton(theme.icon(icon), text)
            b.clicked.connect(signal)
            make.addWidget(b, 1)
        self.all.addLayout(make)
        self._timer = QTimer(self, interval=150)
        self._timer.timeout.connect(self._follow)

    def hideEvent(self, event):
        super().hideEvent(event)
        self.stop()

    def _clear(self):
        self.stop()
        while item := self.rows.takeAt(0):
            item.widget().hide()
            item.widget().deleteLater()

    def _add(self, found: online.Found):
        self.rows.addWidget(_Row(found, self))

    def _count(self) -> int:
        return self.rows.count()

    # --- listening ---------------------------------------------------------------------------------------------------

    def listen(self, row: _Row):
        again = row is self.playing
        self.stop()
        if again:
            return
        self.listening.emit()
        self.playing = row
        row.play.setIcon(theme.icon("pause"))
        row.play.setToolTip("Stop")
        row.note.setText("Loading…")
        self.listener.start(row.found.url, self.volume())
        self._timer.start()

    def stop(self):
        self._timer.stop()
        self.listener.stop()
        if row := self.playing:
            self.playing = None
            row.play.setIcon(theme.icon("play"))
            row.play.setToolTip("Listen")
            row.note.setText(row.about)

    def _follow(self):
        state, heard = self.listener.poll()
        row = self.playing
        if state in ("ended", "failed"):
            self.stop()
            if state == "failed":
                row.note.setText("This one cannot be played now.")
        elif state == "playing":
            row.note.setText(f"{int(heard) // 60}:{int(heard) % 60:02} of {row.about}")

    # --- adding ------------------------------------------------------------------------------------------------------

    def show_progress(self, found_id: str, share: float | None):
        """`share` is None when it is finished."""
        if share is None:
            self.busy.pop(found_id, None)
        else:
            self.busy[found_id] = share
        for i in range(self.rows.count()):
            row = self.rows.itemAt(i).widget()
            if row.found.id == found_id:
                row.add.setEnabled(share is None)
                row.add.setIcon(theme.icon("plus") if share is None else theme.icon("down"))
                row.add.setToolTip("Download it and add it at the playhead" if share is None else f"Downloading, {share:.0%}")
                if row is not self.playing:
                    row.note.setText(row.about if share is None else f"Downloading… {share:.0%}")


class StockPanel(Finder):
    """Photos and videos, as pictures."""
    KINDS = (("photo", "Photos", "Search photos, press Enter"), ("photos", "More photos", "Search photos, press Enter"),
             ("video", "Videos", "Search videos, press Enter"))
    SOURCE = "Free to use in any video. Some ask you to name the maker. From the WordPress photo directory and Wikimedia Commons."
    FIRST = "nature"
    TILE = QSize(144, 96)

    def __init__(self, jobs: Jobs, parent=None):
        results = QWidget()
        inside = QVBoxLayout(results)
        inside.setContentsMargins(0, 0, 0, 0)
        tiles = QListWidget(viewMode=QListWidget.ViewMode.IconMode, resizeMode=QListWidget.ResizeMode.Adjust, movement=QListWidget.Movement.Static,
                            iconSize=self.TILE, gridSize=QSize(154, 124), textElideMode=Qt.TextElideMode.ElideRight, accessibleName="Found online")
        inside.addWidget(tiles, 1)
        super().__init__(jobs, results, parent)
        self.list, self._search = tiles, 0  # which search this is
        self.blank = QPixmap(self.TILE)  # keeps the place until the picture is there
        self.blank.fill(QColor(theme.CONTROL))
        hint = QLabel("Double-click to download it and add it at the playhead.", wordWrap=True)
        hint.setProperty("role", "dim")
        row = QHBoxLayout()
        row.addWidget(hint, 1)
        row.addWidget(self.more)
        inside.addWidget(self.state)
        inside.addLayout(row)
        tiles.itemActivated.connect(lambda row: self.wanted.emit(row.data(Qt.ItemDataRole.UserRole)))

    def _clear(self):
        self._search += 1
        self.list.clear()

    def _count(self) -> int:
        return self.list.count()

    def _row(self, found_id: str) -> QListWidgetItem | None:
        return next((r for i in range(self.list.count()) if (r := self.list.item(i)).data(Qt.ItemDataRole.UserRole).id == found_id), None)

    @staticmethod
    def _label(found: online.Found) -> str:
        seconds = round(found.seconds)
        return f"{seconds // 60}:{seconds % 60:02}  {found.title}" if seconds else found.title

    def _add(self, found: online.Found):
        row = QListWidgetItem(QIcon(self.blank), self._label(found), self.list)
        row.setData(Qt.ItemDataRole.UserRole, found)
        row.setSizeHint(QSize(150, 120))
        row.setToolTip("<br>".join(html.escape(line) for line in (
            found.title, f"{found.creator}, {found.width} × {found.height}", online.LICENCES[found.licence])))
        search = self._search

        def work():
            if search != self._search:  # something else was searched meanwhile
                return None
            image = QImage.fromData(online.small_picture(found.thumb))
            return image.scaled(self.TILE, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation)

        def done(image, error):
            row = self._row(found.id)
            if error or image is None or image.isNull() or row is None:
                return
            picture = QPixmap.fromImage(image.copy((image.width() - self.TILE.width()) // 2, (image.height() - self.TILE.height()) // 2,
                                                   self.TILE.width(), self.TILE.height()))
            icon = QIcon(picture)
            icon.addPixmap(picture, QIcon.Mode.Selected)
            row.setIcon(icon)
        if found.thumb:
            self.jobs.run(work, done)

    def show_progress(self, found_id: str, share: float | None):
        """`share` is None when it is finished."""
        if share is None:
            self.busy.pop(found_id, None)
        else:
            self.busy[found_id] = share
        if row := self._row(found_id):
            row.setText(self._label(row.data(Qt.ItemDataRole.UserRole)) if share is None else f"Downloading… {share:.0%}")
