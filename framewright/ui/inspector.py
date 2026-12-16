"""Settings of the selected clips: text, motion, colour, masks, tracking, effects, transitions, speed and sound."""
import math
import os
from dataclasses import replace
from functools import partial

from PySide6.QtCore import QEvent, QPoint, QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QColorDialog, QComboBox, QDoubleSpinBox, QFontComboBox, QGridLayout,
                               QHBoxLayout, QLabel, QMenu, QPlainTextEdit, QPushButton, QSizePolicy, QSpinBox, QToolButton, QVBoxLayout,
                               QWidget)

from ..core import animation as A
from ..core import timeline as T
from ..core.project import Clip, Effect, Follow, Project, Transition
from ..core.steady import LEVELS
from ..core.timebase import timecode
from ..media.between import MODES as SLOW_MOTION
from ..media.faces import NAME as FACE
from ..render import effects as E
from ..render import text as X
from ..render.filters import FILTERS
from ..render.scene import Scene
from ..render.sound import SOUNDS, VOICES
from ..render.scene import BACKDROPS
from ..render.stickers import MOVING, SHAPES
from . import theme
from .editors import CurveBox, WheelBox

MOTION = ("x", "y", "scale", "rotation")
MORE_MOTION = ("width", "height", "anchor_x", "anchor_y")
CROP = ("left", "right", "top", "bottom", "tilt")
FONT = ("size", "color", "spacing", "line", "wrap")
GRADIENT = ("gradient", "color2", "gradient_angle")
OUTLINE = ("stroke", "stroke_color")
SHADOW = ("shadow", "shadow_color", "shadow_distance", "shadow_angle", "shadow_blur")
BACKGROUND = ("box", "box_color", "box_margin", "box_radius")
TRACKED = {"point": "Point", "object": "Object", "planar": "Flat surface"}
MODES = {"add": "Add", "subtract": "Subtract", "intersect": "Intersect"}


def button(icon: str, tip: str, action, checked: bool | None = None) -> QToolButton:
    b = QToolButton(icon=theme.icon(icon), toolTip=tip, accessibleName=tip, autoRaise=True)
    if checked is not None:
        b.setCheckable(True)
        b.setChecked(checked)
    b.setProperty("small", "yes")
    b.clicked.connect(lambda: action())
    return b


class _Name(QLabel):
    """A setting's name. Dragging it sideways changes the number beside it."""

    def __init__(self, text: str, box=None):
        super().__init__(text)
        self.box = box
        self.setProperty("role", "dim")
        self.setToolTip("Drag sideways to change. Right-click for more." if box else "Right-click for more.")
        if box:
            self.setCursor(Qt.CursorShape.SizeHorCursor)

    def mousePressEvent(self, event):
        self.at = event.position().x(), self.box.value() if self.box else 0

    def mouseMoveEvent(self, event):
        if self.box and event.buttons() & Qt.MouseButton.LeftButton:
            fine = 0.1 if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1
            self.box.setValue(self.at[1] + (event.position().x() - self.at[0]) * self.box.singleStep() * fine)


class _Number(QDoubleSpinBox):
    def __init__(self, param: A.Param):
        super().__init__(minimum=param.low, maximum=param.high, singleStep=param.step, suffix=param.unit,
                         decimals=2 if param.step < 1 else 1, keyboardTracking=False)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumWidth(84)  # room for what is usual, not for the longest number allowed

    def wheelEvent(self, event):
        if self.hasFocus():  # otherwise scrolling the panel would change settings by accident
            super().wheelEvent(event)
        else:
            event.ignore()


class Section(QWidget):
    closed = {"Stretch and anchor", "Gradient", "Outline", "Shadow", "Background", "Colour wheels", "Curves"}  # shared, so panels stay as the user left them

    def __init__(self, title: str):
        super().__init__()
        self.title = title
        self.head = QToolButton(text=title, checkable=True, autoRaise=True, checked=title not in self.closed,
                                toolButtonStyle=Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.head.setStyleSheet("font-weight: 600; background: transparent; padding: 4px 2px;")
        self.body = QWidget()
        self.rows = QVBoxLayout(self.body)
        self.rows.setContentsMargins(4, 0, 0, 8)
        self.rows.setSpacing(4)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        layout.addWidget(self.head)
        layout.addWidget(self.body)
        self.head.toggled.connect(self._show)
        self._show(self.head.isChecked())

    def _show(self, opened: bool):
        self.head.setArrowType(Qt.ArrowType.DownArrow if opened else Qt.ArrowType.RightArrow)
        self.body.setVisible(opened)
        (self.closed.discard if opened else self.closed.add)(self.title)


class Inspector(QWidget):
    TABS = ("Text", "Video", "Colour", "Audio", "Speed", "Mask", "Track", "Effects", "Transition")
    edit = Signal(object, object, str, object)  # clip ids, function from clip to clip, undo label, merge key
    seek = Signal(int)
    tool_wanted = Signal(str)  # "pen", "rect" or "ellipse"
    pick_wanted = Signal(object)  # function to call with the colour clicked in the preview
    mask_chosen = Signal(str)  # mask id, or "" for none
    tracker_chosen = Signal(str)  # tracker id, or "" for none
    command = Signal(str, object)  # what the window has to do, and with what
    tab = "Video"  # shared, so the next clip opens on the same one
    copied = None  # keyframes, shared with the graph editor

    def __init__(self, clips: list[Clip], project: Project, playhead: int, mask_id: str, tracker_id: str = ""):
        super().__init__()
        self.clips, self.project, self.playhead, self.mask_id, self.tracker_id = clips, project, playhead, mask_id, tracker_id
        self.sections, self.tabs = {}, {}
        self.updates = []  # functions that show the present values
        kinds = {c.id: t.kind for t in project.tracks for c in t.clips}
        kinds_of = self.media_kinds = {"": "", **{m.id: m.kind for m in project.media}}
        self.video = [c.id for c in clips if kinds[c.id] == "video"]
        self.audio = [c.id for c in clips if kinds[c.id] == "audio"]
        self.setAccessibleName("Clip settings")
        self.page = QVBoxLayout(self)
        self.page.setContentsMargins(10, 10, 10, 10)
        self.page.setSpacing(6)
        self._heading()
        tabs = QVBoxLayout()
        tabs.setSpacing(2)
        self.page.addLayout(tabs)
        roles = {c.id: c.role for c in clips}
        if texts := [i for i in self.video if roles[i] == "text"]:
            self._text(texts)
        if self.video:
            if solids := [i for i in self.video if roles[i] == "solid" or self.clip([i]).sticker in SHAPES | MOVING]:
                self._params(self._section("Colour", "Video"), solids, None, {"color": A.CLIP["color"]})
            placed = [i for i in self.video if roles[i] != "adjust"]
            if placed:
                motion = self._section("Position and size", "Video")
                self._params(motion, placed, None, {n: A.CLIP[n] for n in MOTION})
                self._params(self._section("Stretch and anchor", "Video"), placed, None, {n: A.CLIP[n] for n in MORE_MOTION})
                if films := [i for i in self.video if not roles[i] and kinds_of[self.clip([i]).media] == "video"]:
                    layout = self._section("Stabilise", "Video")
                    self._choice(layout, films, "Shaking", {"": "As filmed", **{n: level[0] for n, level in LEVELS.items()}},
                                 lambda c: c.steady.level if c.steady else "", lambda level: self.command.emit("steady", level))
                    note = QLabel("Takes away the shaking of the camera. It zooms in a little to hide the edges.", wordWrap=True)
                    note.setProperty("role", "dim")
                    layout.addWidget(note)
            look = self._section("Opacity and blending" if placed else "Strength", "Video")
            self._params(look, self.video, None, {"opacity": A.CLIP["opacity"]})
            if placed:
                self._blend(look)
                if pictures := [i for i in self.video if roles[i] in ("", "sequence")]:
                    if seen := [i for i in pictures if kinds_of.get(self.clip([i]).media) in ("video", "image")]:
                        layout = self._section("Remove background", "Video")
                        people = QCheckBox("Keep only the people", checked=self.clip(seen).cutout == "people")
                        people.clicked.connect(lambda on: self._change(seen, "Remove background", cutout="people" if on else ""))
                        self.updates.append(lambda: people.setChecked(self.clip(seen).cutout == "people"))
                        self._line(layout, people, None)
                        note = QLabel("For people close to the camera. Groups far away, people seen from behind, animals and things are not found well. "
                                      "Put what should be behind them on the track below.", wordWrap=True)
                        note.setProperty("role", "dim")
                        layout.addWidget(note)
                    layout = self._section("Blurred background", "Video")
                    self._choice(layout, pictures, "Around the picture", {"": "Nothing", **{n: label for n, (label, _) in BACKDROPS.items()}},
                                 lambda c: c.backdrop, lambda name: self._change(pictures, "Background", backdrop=name))
                    note = QLabel("A large, blurred copy of the picture fills the empty parts of the frame, such as the bars next to a vertical video.", wordWrap=True)
                    note.setProperty("role", "dim")
                    layout.addWidget(note)
                layout = self._section("Crop", "Video")
                crop = QPushButton(theme.icon("crop"), "Crop and straighten…", toolTip="Choose what to keep by dragging in the picture (C)")
                crop.clicked.connect(lambda: self.command.emit("crop", None))
                self._line(layout, crop, None)
                self._params(layout, placed, None, {n: A.CLIP[n] for n in CROP})
            self._colour()
            self._masks()
            if placed:
                self._track(roles)
            if seen := [i for i in self.video if not roles[i] and kinds_of[self.clip([i]).media] in ("video", "image")]:
                self._faces(seen)
            self._effects(self.video, {n: k for n, k in E.EFFECTS.items() if n not in E.GRADING}, "Effects")
        if self.audio:
            self._sound()
        if not {"text", "sticker", "solid", "adjust"} & set(roles.values()):
            self._speed()
        self._transitions()
        self.page.addStretch(1)
        group = QButtonGroup(self)
        names = [n for n in self.TABS if n in self.sections]
        columns = len(names) if len(names) < 6 else (len(names) + 1) // 2  # two rows when one is too narrow
        for i, name in enumerate(names):
            tab = self.tabs[name] = QToolButton(text=name, checkable=True, autoRaise=True)
            tab.setStyleSheet("padding: 5px 2px;")
            tab.setProperty("tab", "yes")
            tab.clicked.connect(partial(self.open_tab, name))
            group.addButton(tab)
            if i % columns == 0:
                row = QHBoxLayout()
                row.setSpacing(0)
                tabs.addLayout(row)
            row.addWidget(tab, 1)  # in equal columns, so two rows line up
            tab.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        for _ in range(-len(names) % columns):
            row.addStretch(1)
        self.open_tab(Inspector.tab if Inspector.tab in self.tabs else next(iter(self.tabs)), keep=False)
        self.refresh(clips, project, playhead)

    def open_tab(self, name: str, *_, keep=True):
        if keep:
            Inspector.tab = name
        self.tabs[name].setChecked(True)
        for tab, sections in self.sections.items():
            for section in sections:
                section.setVisible(tab == name)

    @staticmethod
    def shape(clips: list[Clip], mask_id: str, tracker_id: str = ""):
        """What decides which controls there are. While it stays the same, `refresh` is enough."""
        return mask_id, tracker_id, [(
            c.id, c.blend, [(e.id, e.on) for e in c.effects if e.kind not in E.GRADING],
            [(m.id, m.name, m.mode, m.invert, m.on, m.target, m.follow) for m in c.masks],
            [(t.id, t.name) for t in c.trackers], c.follow, c.text and replace(c.text, content="", words=(), values={}),
            c.intro and c.intro.kind, c.outro and c.outro.kind) for c in clips]

    def refresh(self, clips: list[Clip], project: Project, playhead: int):
        self.clips, self.project, self.playhead = clips, project, playhead
        for update in self.updates:
            update()

    def clip(self, ids: list[str]) -> Clip:
        return next(c for c in self.clips if c.id == ids[0])

    def frame(self, clip: Clip) -> int:
        """The playhead as a frame of the clip. Outside it, the nearest end."""
        return min(max(0, self.playhead - clip.start), clip.length - 1)

    # --- building ----------------------------------------------------------------------------------------------------

    def _heading(self):
        heading = QLabel()
        heading.setProperty("role", "heading")
        times = QLabel()
        times.setProperty("role", "dim")

        def update():
            names = {self.project.name_of(c) for c in self.clips}
            heading.setText(heading.fontMetrics().elidedText(names.pop() if len(names) == 1 else f"{len(self.clips)} clips",
                                                             Qt.TextElideMode.ElideMiddle, 330))
            start, end = min(c.start for c in self.clips), max(c.end for c in self.clips)
            rate = self.project.rate
            times.setText(f"{timecode(start, rate)} to {timecode(end, rate)}, {timecode(end - start, rate)} long")
        self.updates.append(update)
        self.page.addWidget(heading)
        self.page.addWidget(times)

    def _section(self, title: str, tab: str) -> QVBoxLayout:
        section = Section(title)
        self.sections.setdefault(tab, []).append(section)
        self.page.addWidget(section)
        return section.rows

    def _params(self, layout: QVBoxLayout, ids: list[str], owner: str | None, params: dict[str, A.Param]):
        grid = QGridLayout(horizontalSpacing=6, verticalSpacing=4)
        grid.setColumnStretch(2, 1)
        for row, (name, param) in enumerate(params.items()):
            self._param(grid, row, ids, owner, name, param)
        layout.addLayout(grid)

    def _param(self, grid: QGridLayout, row: int, ids: list[str], owner, name: str, param: A.Param):
        animated, label, editor, back, ahead, undo = self._control(ids, owner, name, param)
        for column, widget in enumerate((animated, label, editor, back, ahead)):
            grid.addWidget(widget, row, column)
        grid.addWidget(undo, row, 3)  # shares its place with "previous keyframe"; only one of them is ever shown

    def _control(self, ids: list[str], owner, name: str, param: A.Param):
        """Everything that shows and changes one setting: keyframe button, name, editor, previous, next and reset."""
        def present():
            clip = self.clip(ids)
            return T.settings(clip, owner).get(name, param.default), self.frame(clip)

        def change(new):
            """`new(value, frame)` gives the value to store in each clip."""
            def fix(clip):
                old = T.settings(clip, owner).get(name, param.default)
                return T.with_setting(clip, owner, name, new(old, self.frame(clip)))
            self.edit.emit(ids, fix, param.label, ("param", tuple(ids), owner, name, self.playhead))

        def put(value):
            old, n = present()
            if A.value_at(old, n) != value:
                if name == "speed" and owner is None and not A.is_animated(old):
                    self.command.emit("speed", value)
                else:
                    change(lambda v, n: A.put(v, n, value))
        animated = QToolButton(icon=theme.icon("key"), autoRaise=True, accessibleName=f"Keyframe for {param.label}")
        animated.setProperty("small", "yes")
        animated.clicked.connect(lambda: change(A.toggle_key))
        editor = box = None
        if param.kind == "color":
            swatch = QPushButton(accessibleName=param.label)
            swatch.setFixedHeight(24)
            editor = QWidget()
            row_ = QHBoxLayout(editor)
            row_.setContentsMargins(0, 0, 0, 0)
            row_.addWidget(swatch, 1)
            row_.addWidget(button("pick", "Pick it from the preview", lambda: self.pick_wanted.emit(put)))

            def pick():
                old, n = present()
                chosen = QColorDialog.getColor(QColor.fromRgbF(*A.value_at(old, n)), self, param.label)
                if chosen.isValid():
                    put(chosen.getRgbF()[:3])
            swatch.clicked.connect(pick)
        elif param.kind == "switch":
            editor = QCheckBox(accessibleName=param.label)
            editor.clicked.connect(lambda on: put(float(on)))
        elif param.kind == "wheel":
            editor = WheelBox(param.label)
            editor.changed.connect(put)
        elif param.kind == "curve":
            editor = CurveBox(param.label, {"red": "#ff6b5e", "green": "#63cf72", "blue": "#6d9bff"}.get(name, "#ffffff"))
            editor.changed.connect(put)
        elif param.kind == "shape":
            editor = QLabel("Edit it in the preview")
            editor.setProperty("role", "dim")
        else:
            editor = box = _Number(param)
            editor.setAccessibleName(param.label)
            editor.valueChanged.connect(put)
        label = _Name(param.label, box)
        label.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        back = button("left", "Previous keyframe", lambda: jump(-1))
        ahead = button("right", "Next keyframe", lambda: jump(1))

        def jump(direction):
            value, _ = present()
            clip = self.clip(ids)
            here = self.playhead - clip.start
            frames = [k.frame for k in value if (k.frame - here) * direction > 0 and 0 <= k.frame < clip.length]
            if frames:
                self.seek.emit(clip.start + (min(frames) if direction > 0 else max(frames)))

        def reset():
            if name == "speed" and owner is None and not A.is_animated(present()[0]):
                self.command.emit("speed", 100.0)
            else:
                change(lambda v, n: param.default)
        undo = button("undo", f"Reset {param.label}", reset)

        def menu(point: QPoint):
            value, n = present()
            moving = A.is_animated(value)
            m = QMenu(self)
            if param.kind != "shape":
                m.addAction("Reset", reset)
            m.addAction("Remove animation", lambda: change(lambda v, n: A.value_at(v, n))).setEnabled(moving)
            m.addSeparator()
            m.addAction("Copy keyframes", lambda: setattr(Inspector, "copied", [replace(k, frame=k.frame - value[0].frame)
                                                                                for k in value])).setEnabled(moving)
            m.addAction("Paste keyframes here", lambda: change(lambda v, n: paste_keys(v, Inspector.copied, n))).setEnabled(
                can_paste(A.value_at(value, n), Inspector.copied))
            m.exec(label.mapToGlobal(point))
        label.customContextMenuRequested.connect(menu)

        def update():
            value, n = present()
            moving, now = A.is_animated(value), A.value_at(value, n)
            here = A.key_at(value, n) is not None
            animated.setIcon(theme.icon("key" if here else "key_off", theme.MARK if moving else theme.DIM))
            animated.setToolTip("Remove this keyframe" if here else "Add a keyframe here" if moving else "Animate with keyframes")
            back.setVisible(moving)
            ahead.setVisible(moving)
            undo.setVisible(not moving and param.kind != "shape" and now != param.default)
            if param.kind == "color":
                swatch.setStyleSheet(f"background: {QColor.fromRgbF(*now).name()}; border: 1px solid #777777;")
            elif param.kind == "switch":
                editor.setChecked(now > 0.5)
            elif param.kind in ("wheel", "curve"):
                editor.set(now)
            elif box:
                box.blockSignals(True)
                box.setValue(now)
                box.blockSignals(False)
        self.updates.append(update)
        return animated, label, editor, back, ahead, undo

    def _line(self, layout, *widgets) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(4)
        for widget in widgets:
            row.addStretch(1) if widget is None else row.addWidget(widget)
        layout.addLayout(row)
        return row

    def _combo(self, choices: dict, chosen, action, name: str) -> QComboBox:
        box = QComboBox(accessibleName=name)
        box.setMinimumWidth(90)
        for value, label in choices.items():
            box.addItem(label, value)
        box.setCurrentIndex(max(0, box.findData(chosen)))
        box.activated.connect(lambda: action(box.currentData()))
        box.installEventFilter(self)
        return box

    def _choice(self, layout, ids: list[str], text: str, choices: dict, read, action):
        """A setting without keyframes that is chosen from a list."""
        box = self._combo(choices, read(self.clip(ids)), action, text)

        def update():
            box.setCurrentIndex(max(0, box.findData(read(self.clip(ids)))))
        self.updates.append(update)
        self._line(layout, QLabel(text), box).setStretch(1, 1)

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.Wheel:  # scroll the panel, not the choice
            event.ignore()
            return True
        return False

    def _change(self, ids, label, **changes):
        self.edit.emit(ids, lambda c: replace(c, **changes), label, None)

    def _blend(self, layout):
        box = self._combo(E.BLENDS, self.clip(self.video).blend, lambda b: self._change(self.video, "Blend mode", blend=b),
                          "Blend mode")
        label = QLabel("Blend mode")
        label.setProperty("role", "dim")
        self._line(layout, label, box)

    def _holder(self, field: str, item_id: str) -> list[str]:
        """The clip an effect, mask or tracker belongs to. Copies of a clip have the same ones, so only the first counts."""
        return [c.id for c in self.clips if any(i.id == item_id for i in getattr(c, field))][:1]

    def _change_item(self, field: str, item_id: str, label: str, **changes):
        """Change one effect or mask."""
        self.edit.emit(self._holder(field, item_id), lambda c: replace(c, **{field: tuple(
            replace(i, **changes) if i.id == item_id else i for i in getattr(c, field))}), label, None)

    def _remove_item(self, field: str, item_id: str, label: str):
        def fix(c):
            gone = next((i for i in getattr(c, field) if i.id == item_id), None)
            c = replace(c, **{field: tuple(i for i in getattr(c, field) if i.id != item_id)})
            if field == "masks" and gone and gone.target and gone.name.startswith(FACE) and not any(m.target == gone.target for m in c.masks):
                c = replace(c, effects=tuple(e for e in c.effects if e.id != gone.target))  # or the whole picture would be blurred
            # A mask that limited a removed effect has nothing left to do.
            return replace(c, masks=tuple(m if not m.follow or m.follow.tracker != item_id else replace(m, follow=None)
                                          for m in c.masks if m.target != item_id))
        self.edit.emit(self._holder(field, item_id), fix, label, None)

    def _first_only(self, layout, ids):
        if len(ids) > 1:
            note = QLabel("These belong to the first selected clip.", wordWrap=True)
            note.setProperty("role", "dim")
            layout.addWidget(note)

    def _masks(self):
        layout, clip = self._section("Masks", "Mask"), self.clip(self.video)
        self._first_only(layout, self.video)
        tools = []
        for tool, text, tip in (("pen", "Pen", "Draw any shape in the preview (P)"), ("rect", "Rectangle", "Draw a rectangle"),
                                ("ellipse", "Ellipse", "Draw an ellipse")):
            b = QPushButton(theme.icon(tool), text, toolTip=tip)
            b.clicked.connect(partial(self.tool_wanted.emit, tool))
            tools.append(b)
        self._line(layout, *tools)
        effects = {e.id: f"Limits {E.EFFECTS[e.kind].label}" for e in clip.effects if e.kind in E.EFFECTS}
        for m in clip.masks:
            chosen = m.id == self.mask_id
            name = QPushButton(m.name, checkable=True, checked=chosen, toolTip="Edit this mask in the preview")
            name.clicked.connect(lambda on, i=m.id: self.mask_chosen.emit(i if on else ""))
            change = partial(self._change_item, "masks", m.id, "Mask")
            self._line(layout, button("eye" if m.on else "hidden", "Switch on or off", partial(change, on=not m.on)), name,
                       button("trash", f"Delete {m.name}", partial(self._remove_item, "masks", m.id, "Delete mask")))
            if chosen:
                name.setStyleSheet(f"border: 1px solid {theme.MARK};")
                invert = QCheckBox("Invert", checked=m.invert)
                invert.clicked.connect(lambda on, change=change: change(invert=on))
                self._line(layout, self._combo(MODES, m.mode, lambda v, change=change: change(mode=v), "Combine"),
                           invert, None)
                if effects:
                    self._line(layout, self._combo({"": "Cuts out the clip", **effects}, m.target,
                                                   lambda v, change=change: change(target=v), "Used for"))
                self._follow_choice(layout, {t.id: t.name for t in clip.trackers}, m.follow, partial(self._mask_follows, m.id))
                if self.can_track(clip):
                    track = QPushButton(theme.icon("object"), "Track what is inside this mask")
                    track.setToolTip("Find where it goes in the whole clip, and make the mask follow it")
                    track.clicked.connect(partial(self.command.emit, "track_mask", m.id))
                    self._line(layout, track, None)
                self._params(layout, self.video[:1], m.id, A.MASK)

    # --- text --------------------------------------------------------------------------------------------------------

    def _restyle(self, ids, label: str, **changes):
        self.edit.emit(ids, lambda c: replace(c, text=replace(c.text, **changes)), label, None)

    def _text(self, ids: list[str]):
        layout, text = self._section("Text", "Text"), self.clip(ids).text
        box = self.words = QPlainTextEdit(accessibleName="Text", placeholderText="Type here", tabChangesFocus=True)
        box.setFixedHeight(76)

        def typed():
            new = box.toPlainText()
            if new != self.clip(ids).text.content:
                # The times of words stay right as long as there are as many of them.
                self.edit.emit(ids[:1], lambda c: replace(c, text=replace(
                    c.text, content=new, words=c.text.words if len(new.split()) == len(c.text.words) else ())), "Text", ("text", ids[0]))

        def update():
            if box.toPlainText() != (now := self.clip(ids).text.content):
                box.blockSignals(True)
                box.setPlainText(now)
                box.blockSignals(False)
        box.textChanged.connect(typed)
        self.updates.append(update)
        layout.addWidget(box)
        speak = QPushButton(theme.icon("audio"), "Read aloud…", toolTip="Have a voice of this computer say this text")
        speak.clicked.connect(lambda: self.command.emit("speak", None))
        self._line(layout, speak, None)
        if len(ids) > 1:
            note = QLabel("Typing changes the first one. Everything below changes all of them.", wordWrap=True)
            note.setProperty("role", "dim")
            layout.addWidget(note)
        font = QFontComboBox(accessibleName="Font", editable=False)
        font.setCurrentFont(text.font)
        font.setMinimumWidth(120)
        font.activated.connect(lambda: self._restyle(ids, "Font", font=font.currentFont().family()))
        font.installEventFilter(self)
        more = button("plus", "Add a font file", lambda: self.command.emit("font", None))
        row = self._line(layout, font, more)
        row.setStretch(0, 1)
        self._line(layout, button("bold", "Bold", lambda: self._restyle(ids, "Bold", bold=not text.bold), text.bold),
                   button("italic", "Italic", lambda: self._restyle(ids, "Italic", italic=not text.italic), text.italic),
                   *(button(f"align_{side}", f"Align {side}", partial(self._restyle, ids, "Align", align=side), text.align == side)
                     for side in ("left", "center", "right")), None)
        self._params(layout, ids, "text", {n: A.TEXT[n] for n in FONT})
        for title, names in (("Gradient", GRADIENT), ("Outline", OUTLINE), ("Shadow", SHADOW), ("Background", BACKGROUND)):
            self._params(self._section(title, "Text"), ids, "text", {n: A.TEXT[n] for n in names})
        moving = self._section("Animation", "Text")
        for label, field in (("Arrives", "arrive"), ("Leaves", "leave"), ("In steps", "by")):
            choices = X.BY if field == "by" else {"": "No animation", **{n: a[0] for n, a in X.ANIMATIONS.items()}}
            name = QLabel(label)
            name.setProperty("role", "dim")
            name.setFixedWidth(60)
            self._line(moving, name, self._combo(choices, getattr(text, field), lambda v, field=field: self._restyle(
                ids, "Text animation", **{field: v}), label), None)
        self._params(moving, ids, "text", {n: A.TEXT[n] for n in ("arrive_time", "leave_time")})
        spoken = self._section("Spoken words", "Text")
        self._line(spoken, self._combo(X.SPOKEN, text.spoken, lambda v: self._restyle(ids, "Spoken words", spoken=v), "Spoken words"), None)
        if text.spoken in ("color", "box"):
            self._params(spoken, ids, "text", {"word_color": A.TEXT["word_color"]})
        if text.spoken and not text.words:
            note = QLabel("The times of the words are not known, so they are spread over the clip.", wordWrap=True)
            note.setProperty("role", "dim")
            spoken.addWidget(note)
        same = QPushButton("Use this style for all text on the track")
        same.setToolTip("Copies the look, the animation and the position, but not the words")
        same.clicked.connect(lambda: self.command.emit("same_style", ids[0]))
        self._line(layout, same, None)

    # --- colour ------------------------------------------------------------------------------------------------------

    def _grading(self, title: str, kind: str):
        """A section for one colour effect, with a switch and a reset. Changing anything adds the effect."""
        layout = self._section(title, "Colour")
        on = QCheckBox("On", toolTip="Compare with and without")
        reset = QPushButton("Reset")

        def effects(clip):
            return [e for e in clip.effects if e.kind == kind]
        on.clicked.connect(lambda now: self.edit.emit(self.video, lambda c: replace(c, effects=tuple(
            replace(e, on=now) if e.kind == kind else e for e in c.effects)), "Switch colour", None))
        reset.clicked.connect(lambda: self.edit.emit(self.video, lambda c: replace(c, effects=tuple(
            e for e in c.effects if e.kind != kind)), "Reset colour", None))

        def update():
            now = effects(self.clip(self.video))
            on.setEnabled(bool(now))
            on.setChecked(bool(now) and now[0].on)
            reset.setEnabled(any(effects(self.clip([i])) for i in self.video))
        self.updates.append(update)
        return layout, (on, None, reset)

    def _colour(self):
        layout, line = self._grading("Light and colour", "grade")
        white = QPushButton(theme.icon("pick"), "White balance", toolTip="Click this, then something in the preview that should be grey or white")
        white.clicked.connect(lambda: self.pick_wanted.emit(self._white_balance))
        self._line(layout, line[0], white, *line[1:])
        self._params(layout, self.video, "kind:grade", E.EFFECTS["grade"].params)

        layout, line = self._grading("LUT", "lut")
        choose = QPushButton("Choose a file…", toolTip="A .cube file with a ready-made look")
        choose.clicked.connect(lambda: self.command.emit("lut", self.video))
        self._line(layout, line[0], choose, *line[1:])
        chosen = QLabel()
        chosen.setProperty("role", "dim")
        layout.addWidget(chosen)

        def update():
            file = next((e.file for e in self.clip(self.video).effects if e.kind == "lut"), "")
            chosen.setText(chosen.fontMetrics().elidedText(os.path.basename(file) or "No file chosen", Qt.TextElideMode.ElideMiddle, 320))
        self.updates.append(update)
        self._params(layout, self.video, "kind:lut", E.EFFECTS["lut"].params)

        layout, line = self._grading("Colour wheels", "wheels")
        self._line(layout, *line)
        params, columns = E.EFFECTS["wheels"].params, QHBoxLayout()
        for name in ("lift", "gamma", "gain"):
            animated, label, wheel, back, ahead, undo = self._control(self.video, "kind:wheels", name, params[name])
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            column, keys = QVBoxLayout(), QHBoxLayout()
            keys.setSpacing(0)
            for widget in (animated, back, ahead, undo):
                keys.addWidget(widget)
            keys.addStretch(1)
            column.addWidget(label)
            column.addWidget(wheel)
            column.addLayout(keys)
            columns.addLayout(column)
        layout.addLayout(columns)
        self._params(layout, self.video, "kind:wheels", {n: params[n] for n in ("lift_level", "gamma_level", "gain_level")})

        layout, line = self._grading("Curves", "curves")
        self._line(layout, *line)
        head, group, pages = QHBoxLayout(), QButtonGroup(self), []
        head.setSpacing(0)
        layout.addLayout(head)
        for name, param in E.EFFECTS["curves"].params.items():
            animated, label, box, back, ahead, undo = self._control(self.video, "kind:curves", name, param)
            page = QWidget()
            column, keys = QVBoxLayout(page), QHBoxLayout()
            column.setContentsMargins(0, 0, 0, 0)
            for widget in (animated, label, back, ahead, undo):
                keys.addWidget(widget)
            keys.addStretch(1)
            column.addLayout(keys)
            column.addWidget(box)
            layout.addWidget(page)
            tab = QToolButton(text=param.label, checkable=True, checked=not pages, autoRaise=True)
            page.setVisible(not pages)
            pages.append(page)
            tab.clicked.connect(lambda _, page=page: [p.setVisible(p is page) for p in pages])
            group.addButton(tab)
            head.addWidget(tab)
        head.addStretch(1)

    def _white_balance(self, color):
        r, g, b = (max(c, 0.004) for c in color)
        warm = min(max((b - r) / (b + r), -0.5), 0.5)  # what makes red and blue equal
        tint = min(max(1 - r * (1 + warm) / g, -0.5), 0.5)  # and then green
        values = {"temperature": round(200 * warm, 1), "tint": round(200 * tint, 1)}

        def fix(clip):
            for name, value in values.items():
                old = T.settings(clip, "kind:grade").get(name, 0.0)
                clip = T.with_setting(clip, "kind:grade", name, A.put(old, self.frame(clip), value))
            return clip
        self.edit.emit(self.video, fix, "White balance", None)

    # --- tracking ----------------------------------------------------------------------------------------------------

    def can_track(self, clip: Clip) -> bool:
        return not clip.role and any(m.id == clip.media and m.kind == "video" for m in self.project.media)

    def _follow_choice(self, layout, trackers: dict[str, str], now: Follow | None, change):
        """What something follows, and how. `change` gets a tracker id and "all" or "move"."""
        if not trackers:
            return
        label = QLabel("Follows")
        label.setProperty("role", "dim")
        how = self._combo({"all": "Position, size, turn", "move": "Position only", "top": "Position of its top edge"}, now.how if now else "all",
                          lambda v: change(now.tracker, v), "How to follow")
        how.setVisible(now is not None)
        self._line(layout, label, self._combo({"": "Nothing", **trackers}, now.tracker if now else "",
                                              lambda v: change(v, now.how if now else "all"), "Follows"), how, None)

    def _mask_follows(self, mask_id: str, tracker_id: str, how: str):
        clip = self.clip(self._holder("masks", mask_id))
        tracker = next((t for t in clip.trackers if t.id == tracker_id), None)
        follow = tracker and Follow(tracker_id, A.value_at(tracker.values["corners"], self.frame(clip)), how)
        self._change_item("masks", mask_id, "Follow", follow=follow)

    def _track(self, roles):
        clip = self.clip(self.video)
        if self.can_track(clip):
            layout = self._section("Track something in this clip", "Track")
            self._first_only(layout, self.video)
            hint = QLabel("Choose what to follow, then mark it in the preview. Text, stickers and masks can then move with it.", wordWrap=True)
            hint.setProperty("role", "dim")
            layout.addWidget(hint)
            tools = []
            for mode, tip in (("point", "Click a small detail that stands out"), ("object", "Drag a box around a face or an object"),
                              ("planar", "Click the four corners of a screen, sign or wall")):
                b = QPushButton(theme.icon(mode), TRACKED[mode], toolTip=tip)
                b.clicked.connect(partial(self.tool_wanted.emit, f"track {mode}"))
                tools.append(b)
            self._line(layout, *tools)
            for t in clip.trackers:
                chosen = t.id == self.tracker_id
                name = QPushButton(f"{t.name} ({TRACKED.get(t.mode, t.mode).lower()})", checkable=True, checked=chosen,
                                   toolTip="Show and correct it in the preview")
                name.clicked.connect(lambda on, i=t.id: self.tracker_chosen.emit(i if on else ""))
                self._line(layout, name, button("trash", f"Delete {t.name}", partial(self._remove_item, "trackers", t.id, "Delete tracking")))
                if chosen:
                    name.setStyleSheet(f"border: 1px solid {theme.MARK};")
                    state = QLabel(wordWrap=True)
                    state.setProperty("role", "dim")

                    def update(i=t.id, state=state):
                        now = self.clip(self.video)
                        keys = next((x.values["corners"] for x in now.trackers if x.id == i), ())
                        known = {k.frame for k in keys} if A.is_animated(keys) else set()
                        share = sum(0 <= f < now.length for f in known) / now.length
                        here = "" if self.frame(now) in known else " It is not found at the playhead: drag the box onto it there, then continue."
                        state.setText(f"Found in {share:.0%} of the clip.{here}")
                    self.updates.append(update)
                    layout.addWidget(state)
                    again = QPushButton("Continue from here", toolTip="After correcting the box, track again from the playhead to the end")
                    again.clicked.connect(partial(self.command.emit, "track", (t.id, 1)))
                    back = QPushButton("Backwards", toolTip="Track again from the playhead back to the start")
                    back.clicked.connect(partial(self.command.emit, "track", (t.id, -1)))
                    self._line(layout, again, back)
                    text = QPushButton(theme.icon("text"), "Attach text", toolTip="Add text that moves along with this")
                    text.clicked.connect(partial(self.command.emit, "attach_text", t.id))
                    self._line(layout, text, None)
        layout = self._section("Move along with something", "Track")
        ids = [i for i in self.video if roles[i] != "adjust"]
        own = {t.id for c in self.clips for t in c.trackers}
        others = {t.id: f"{t.name} on {self.project.name_of(c)}" for track in self.project.tracks for c in track.clips
                  for t in c.trackers if t.id not in own}

        def change(tracker_id, how):
            def fix(c):
                frame = c.start + self.frame(c)
                origin = Scene.of_project(self.project).tracked(tracker_id, frame) if tracker_id else None
                return replace(c, follow=Follow(tracker_id, origin, how) if origin else None)
            self.edit.emit(ids, fix, "Follow", None)
        if others:
            self._follow_choice(layout, others, self.clip(ids).follow, change)
        note = QLabel("This clip keeps its place next to what it follows from the playhead on." if others else
                      "Nothing to follow yet. Track something in another clip first.", wordWrap=True)
        note.setProperty("role", "dim")
        layout.addWidget(note)

    # --- sound -------------------------------------------------------------------------------------------------------

    def _sound(self):
        layout = self._section("Sound", "Audio")
        self._params(layout, self.audio, None, {n: A.CLIP[n] for n in ("gain", "pitch")})
        duck = QPushButton("Turn down under speech", toolTip="Makes this quieter whenever someone speaks on the track you choose")
        menu = QMenu(duck)
        own = set(self.audio)
        for track in self.project.tracks:
            if track.kind == "audio" and any(c.id not in own for c in track.clips):
                menu.addAction(f"Speech is on {track.name}", partial(self.command.emit, "duck", track.id))
        duck.setMenu(menu)
        duck.setEnabled(not menu.isEmpty())
        beats = QPushButton("Find beats", toolTip="Puts a marker on every beat of the music, for cutting to")
        beats.clicked.connect(lambda: self.command.emit("beats", None))
        self._line(layout, duck, beats)
        self._choice(self._section("Voice changer", "Audio"), self.audio, "Voice", {"": "As recorded", **{n: v[0] for n, v in VOICES.items()}},
                     lambda c: c.voice, lambda name: self._change(self.audio, "Voice changer", voice=name))
        self._effects(self.audio, SOUNDS, "Audio")

    # --- effects -----------------------------------------------------------------------------------------------------

    def _faces(self, ids: list[str]):
        layout = self._section("Hide faces", "Effects")
        row = []
        for style, text, tip in (("gaussian_blur", "Blur faces", "Find every face and blur it"), ("pixelate", "Mosaic", "Find every face and cover it with a mosaic")):
            b = QPushButton(text, toolTip=tip)
            b.clicked.connect(partial(self.command.emit, "faces", style))
            row.append(b)
        self._line(layout, *row, None)
        found = sum(m.name.startswith(FACE) and bool(m.target) for m in self.clip(ids).masks)
        note = QLabel(f"{found} found. Each has a mask in the Mask tab: delete a mask to show that face again." if found else
                      "Each face gets a mask that moves along, so you can correct it. Watch the whole clip before you share it: a face can be missed.", wordWrap=True)
        note.setProperty("role", "dim")
        layout.addWidget(note)

    def _effects(self, ids: list[str], kinds: dict[str, E.Kind], tab: str):
        layout, clip = self._section("Effects" if tab == "Effects" else "Sound effects", tab), self.clip(ids)
        shown = [e for e in clip.effects if e.kind not in E.GRADING]
        add = QPushButton(theme.icon("plus"), "Add effect" if tab == "Effects" else "Add sound effect")
        menu = QMenu(add)
        groups = {}
        for kind, effect in kinds.items():
            if kind in FILTERS:  # these are chosen by how they look, in the library
                continue
            if effect.group not in groups:
                groups[effect.group] = menu.addMenu(effect.group)
            groups[effect.group].addAction(effect.label, partial(self._add_effect, ids, kind))
        add.setMenu(menu)
        self._line(layout, add, None)
        if shown:
            self._first_only(layout, ids)
        for i, e in enumerate(shown):
            kind = kinds.get(e.kind)
            title = QLabel(kind.label if kind else f"Unknown effect: {e.kind}", wordWrap=True)

            def move(step, i=i):
                def fix(c):
                    items = list(c.effects)
                    a, b = (next(j for j, x in enumerate(items) if x.id == shown[k].id) for k in (i, i + step))
                    items[a], items[b] = items[b], items[a]
                    return replace(c, effects=tuple(items))
                self.edit.emit(ids[:1], fix, "Reorder effects", None)
            up, down = button("up", "Earlier", partial(move, -1)), button("down", "Later", partial(move, 1))
            up.setEnabled(i > 0)
            down.setEnabled(i < len(shown) - 1)
            row = self._line(layout, button("eye" if e.on else "hidden", "Switch on or off",
                                            partial(self._change_item, "effects", e.id, "Effect", on=not e.on)),
                             title, up, down,
                             button("trash", "Remove effect", partial(self._remove_item, "effects", e.id, "Remove effect")))
            row.setStretch(1, 1)
            if kind and e.on:
                self._params(layout, ids[:1], e.id, kind.params)

    def _add_effect(self, ids: list[str], kind: str):
        self.edit.emit(ids, lambda c: T.with_effect(c, Effect(kind)), "Add effect", None)

    def _speed(self):
        layout = self._section("Speed", "Speed")
        self._params(layout, [c.id for c in self.clips], None, {"speed": A.CLIP["speed"]})
        reverse, freeze = QPushButton("Reverse"), QPushButton("Freeze frame")
        reverse.clicked.connect(lambda: self.command.emit("reverse", None))
        freeze.clicked.connect(lambda: self.command.emit("freeze", None))
        freeze.setToolTip("Hold the picture at the playhead for two seconds (Shift+F)")
        freeze.setEnabled(bool(self.video))
        self._line(layout, reverse, freeze)
        curves = QGridLayout(spacing=6)
        for i, (name, (text, points)) in enumerate(A.SPEED_CURVES.items()):
            b = QToolButton(text=text, icon=curve_icon(points), iconSize=QSize(84, 36), toolButtonStyle=Qt.ToolButtonStyle.ToolButtonTextUnderIcon,
                            toolTip=f"{text}: fast and slow parts. Change them with the keyframes of Speed", accessibleName=f"Speed curve {text}")
            b.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            b.clicked.connect(partial(self.command.emit, "speed", points))
            curves.addWidget(b, i // 3, i % 3)
        title = QLabel("Speed curves")
        title.setProperty("role", "dim")
        layout.addWidget(title)
        layout.addLayout(curves)
        even = QPushButton("Same speed throughout", toolTip="Take the curve away")
        even.clicked.connect(partial(self.command.emit, "speed", 100.0))
        self.updates.append(lambda: even.setVisible(any(A.is_animated(c.speed) for c in self.clips)))
        layout.addWidget(even)
        if films := [c.id for c in self.clips if c.id in self.video and self.media_kinds.get(c.media) == "video"]:
            self._choice(layout, films, "Smooth slow motion", SLOW_MOTION, lambda c: c.smooth, lambda mode: self.edit.emit(
                films, lambda c: replace(c, smooth=mode), "Smooth slow motion", None))
        if self.audio:
            self._params(layout, self.audio, None, {"keep_pitch": A.CLIP["keep_pitch"]})
        self.updates.append(lambda: reverse.setEnabled(not any(A.is_animated(c.speed) for c in self.clips)))

    def _transitions(self):
        layout = self._section("Transitions" if self.video else "Fades", "Transition")
        names = {"": "None", **{k: t.label for k, t in E.TRANSITIONS.items()}}
        for end, text in (("intro", "At the start"), ("outro", "At the end")):
            ids = self.video or self.audio
            now = getattr(self.clip(ids), end)
            label = QLabel(text)
            label.setProperty("role", "dim")
            length = QSpinBox(minimum=2, maximum=10_000, suffix=" frames", keyboardTracking=False, accessibleName="Length")
            length.setVisible(now is not None)

            def choose(kind, end=end):
                sound = set(self.audio)

                def fix(c):
                    old = getattr(c, end)
                    new = Transition("fade" if c.id in sound else kind, old.length if old else round(self.project.rate))
                    return replace(c, **{end: new if kind else None})
                self.edit.emit([c.id for c in self.clips], fix, "Transition", None)

            def resize(frames, end=end):
                self.edit.emit([c.id for c in self.clips], lambda c: replace(c, **{end: replace(getattr(c, end), length=frames)})
                               if getattr(c, end) else c, "Transition length", ("length", end, *(c.id for c in self.clips)))

            def update(end=end, ids=ids, length=length):
                if value := getattr(self.clip(ids), end):
                    length.blockSignals(True)
                    length.setValue(value.length)
                    length.blockSignals(False)
            length.valueChanged.connect(resize)
            self.updates.append(update)
            choices = names if self.video else {"": "None", "fade": "Fade"}
            self._line(layout, label, self._combo(choices, now.kind if now else "", choose, text), length)
            if now and self.video and (params := E.TRANSITIONS[now.kind].params if now.kind in E.TRANSITIONS else {}):
                self._fixed(layout, ids, end, params)

    def _fixed(self, layout, ids, end: str, params: dict[str, A.Param]):
        """Settings of a transition, which do not need keyframes of their own."""
        self._params(layout, ids, end, params)
        grid = layout.itemAt(layout.count() - 1).layout()
        for row in range(len(params)):
            grid.itemAtPosition(row, 0).widget().hide()
            grid.itemAtPosition(row, 1).widget().setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)


def curve_icon(points) -> QIcon:
    """The shape of a speed curve."""
    image = QPixmap(168, 72)
    image.fill(Qt.GlobalColor.transparent)
    p = QPainter(image)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    keys, path = A.speed_keys(points, 150), QPainterPath()
    for x in range(151):
        y = 62 - math.log(A.value_at(keys, x) / 30) / math.log(800 / 30) * 52
        path.lineTo(x + 9, y) if x else path.moveTo(x + 9, y)
    p.setPen(QPen(QColor(theme.MARK), 5))
    p.drawPath(path)
    p.end()
    return QIcon(image)


def can_paste(now, copied: list[A.Key] | None) -> bool:
    """Numbers go with numbers, colours with colours, and shapes with shapes of as many points."""
    def size(value):
        return len(value) if isinstance(value, tuple) else 0
    return bool(copied) and size(now) == size(copied[0].value)


def paste_keys(value: A.Value, copied: list[A.Key], frame: int) -> A.Value:
    """Put copied keys into a value, the first at `frame`, replacing any they land on."""
    new = {k.frame + frame: replace(k, frame=k.frame + frame) for k in copied}
    old = {k.frame: k for k in value} if A.is_animated(value) else {}
    return tuple(k for _, k in sorted({**old, **new}.items()))
