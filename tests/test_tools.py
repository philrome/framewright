"""The inspector, keyframe editor, preview handles and pen, used with the mouse and keyboard in the real window."""
from dataclasses import replace

import pytest
from PySide6.QtCore import QEvent, QMimeData, QPoint, QPointF, Qt, QRect
from PySide6.QtGui import QDragMoveEvent, QDropEvent, QMouseEvent, QPixmap, QRegion
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QLineEdit, QPushButton, QSpinBox, QToolButton

from framewright.core import animation as A
from framewright.core import project as P
from framewright.core import timeline as T
from framewright.render import effects as E
from framewright.render.filters import FILTERS
from framewright.ui import main_window as M
from framewright.ui.graph import animated_settings
from framewright.ui.inspector import Inspector, Section
from framewright.ui.timeline import EFFECT_MIME
from test_app import media, wait, window  # noqa: F401 (fixtures)
from test_editing import ALT, CTRL, LEFT, NONE, SHIFT, at, editor, go, key, show  # noqa: F401 (fixtures)

NONE_BUTTON = Qt.MouseButton.NoButton


@pytest.fixture
def clip_open(editor):  # noqa: F811
    """The clip selected, paused on frame 30, with handles on it."""
    w = editor
    Section.closed = set()
    go(w, 30)
    QTest.mouseClick(w.timeline.viewport(), LEFT, NONE, at(w, "V1", 50))
    wait(lambda: w.canvas.clip is not None and w.canvas.isVisible() and w.viewer.preview._picture)
    return w


def clip(w, kind="video"):
    return next(t.clips[0] for t in w.project.tracks if t.kind == kind and t.clips)


def find(w, name, kind=QDoubleSpinBox, nth=0):
    found = [b for b in w.details.widget().findChildren(kind) if b.accessibleName() == name or
             hasattr(b, "text") and b.text() == name]
    return found[nth]


def spot(w, x, y):
    """A place on the canvas, in project pixels, as a point in the preview."""
    return w.canvas._view().map(QPointF(x, y)).toPoint()


def pull(w, start, end, keys=NONE):
    QTest.mousePress(w.canvas, LEFT, keys, start)
    for i in range(1, 6):
        point = QPointF(start + (end - start) * i / 5)  # QTest.mouseMove cannot hold Shift
        QApplication.sendEvent(w.canvas, QMouseEvent(QEvent.Type.MouseMove, point, w.canvas.mapToGlobal(point), NONE_BUTTON,
                                                     LEFT, keys))
    QTest.mouseRelease(w.canvas, LEFT, keys, end)


def near(a, b, by=6):
    return abs(a - b) <= by


def test_inspector_numbers_keyframes_and_undo(clip_open):
    w = clip_open
    find(w, "Scale").setValue(50)
    find(w, "Scale").setValue(60)
    assert clip(w).values == {"scale": 60.0} and w.history.undo_label == "Scale"
    page = w.details.widget()
    find(w, "Keyframe for Position X", QToolButton).click()
    go(w, 60)
    assert w.details.widget() is page  # refreshed, not rebuilt
    find(w, "Position X").setValue(300)
    assert clip(w).values["x"] == (A.Key(30, 0.0), A.Key(60, 300.0))
    go(w, 45)
    assert find(w, "Position X").value() == 150
    find(w, "Previous keyframe", QToolButton, 0).click()
    assert w.timeline.playhead == 30
    find(w, "Keyframe for Position X", QToolButton).click()
    assert clip(w).values["x"] == (A.Key(60, 300.0),)
    for _ in range(3):
        w._step_history(w.history.undo)
    assert clip(w).values == {"scale": 60.0}
    w._step_history(w.history.undo)
    assert clip(w).values == {}
    w.timeline.select({clip(w).id})
    find(w, "Opacity").setValue(20)
    assert clip(w).values == {"opacity": 20.0} and clip(w, "audio").values == {}


def test_dragging_the_picture(clip_open):
    w = clip_open
    W, H = w.project.width, w.project.height
    find(w, "Scale").setValue(50)
    pull(w, spot(w, W / 2, H / 2), spot(w, W / 2 + 300, H / 2 - 200))
    assert near(clip(w).values["x"], 300) and near(clip(w).values["y"], -200) and w.history.undo_label == "Move picture"
    w._step_history(w.history.undo)
    assert "x" not in clip(w).values
    pull(w, spot(w, W / 2, H / 2), spot(w, W / 2 + 300, H / 2 - 200), SHIFT)
    assert clip(w).values["y"] == 0
    w._step_history(w.history.undo)
    pull(w, spot(w, W * 3 / 4, H * 3 / 4), spot(w, W * 7 / 8, H * 7 / 8))
    assert near(clip(w).values["scale"], 75, 1)
    pull(w, w.canvas._turner(w.canvas._picture()).toPoint(), spot(w, W * 0.95, H / 2))
    assert near(clip(w).values["rotation"], 90, 1)
    w._reset_position()
    assert clip(w).values == {}
    assert w.canvas._turner(w.canvas._picture()).y() > 0  # still reachable when the picture fills the canvas


def test_pen_draws_curves_and_points_can_be_edited(clip_open):
    w = clip_open
    W, H = w.project.width, w.project.height
    key(w, Qt.Key.Key_P)
    assert w.canvas.tool == "pen"
    corners = [(400, 200), (1400, 200), (1400, 800), (400, 800)]
    for x, y in corners[:3]:
        QTest.mouseClick(w.canvas, LEFT, NONE, spot(w, x, y))
    pull(w, spot(w, *corners[3]), spot(w, 300, 700))  # a curved one
    QTest.mouseClick(w.canvas, LEFT, NONE, spot(w, *corners[0]))
    mask = clip(w).masks[0]
    path = mask.values["path"]
    assert len(path) == 24 and w.canvas.tool == "" and w.mask_id == mask.id
    for i, (x, y) in enumerate(corners):
        assert near(path[i * 6] * W, x) and near(path[i * 6 + 1] * H, y)
        assert (path[i * 6 + 2:i * 6 + 6] == (0, 0, 0, 0)) == (i < 3)
    assert near(path[22] * W, -100) and near(path[23] * H, -100) and near(path[20] * W, 100)

    pull(w, spot(w, 1400, 200), spot(w, 1500, 100))
    assert near(clip(w).masks[0].values["path"][6] * W, 1500) and w.history.undo_label == "Edit mask"
    QTest.mouseClick(w.canvas, LEFT, NONE, spot(w, 1450, 450))  # on the right edge
    path = clip(w).masks[0].values["path"]
    assert len(path) == 30 and near(path[13] * H, 450, 8)
    QTest.keyClick(w.canvas, Qt.Key.Key_Delete)
    assert len(clip(w).masks[0].values["path"]) == 24
    QTest.mouseClick(w.canvas, LEFT, ALT, spot(w, 1400, 800))  # corner to curve
    assert any(clip(w).masks[0].values["path"][14:18])
    pull(w, spot(w, 900, 500), spot(w, 1000, 560))
    values = clip(w).masks[0].values
    assert near(values["x"], 100) and near(values["y"], 60)
    QTest.keyClick(w.canvas, Qt.Key.Key_Escape)
    assert w.mask_id == ""


def test_animated_mask_points(clip_open):
    w = clip_open
    W = w.project.width
    w._use_tool("rect")
    pull(w, spot(w, 400, 200), spot(w, 1000, 800))
    assert clip(w).masks[0].name == "Rectangle 1"
    find(w, "Keyframe for Shape", QToolButton).click()
    go(w, 60)
    pull(w, spot(w, 1000, 800), spot(w, 1200, 900))
    keys = clip(w).masks[0].values["path"]
    assert [k.frame for k in keys] == [30, 60] and near(keys[0].value[12] * W, 1000) and near(keys[1].value[12] * W, 1200)
    go(w, 45)
    assert near(w.canvas._mask_space(w.canvas._mask())[1][2][0].x(), 1100)
    QTest.mouseClick(w.canvas, LEFT, NONE, spot(w, 700, 200))  # a new point goes into every key
    assert [len(k.value) for k in clip(w).masks[0].values["path"]] == [30, 30]
    w._use_tool("ellipse")
    pull(w, spot(w, 1300, 200), spot(w, 1500, 600), SHIFT)
    ellipse = clip(w).masks[1].values["path"]
    assert near((ellipse[6] - ellipse[18]) * W, 400) and w.mask_id == clip(w).masks[1].id

    find(w, "Rectangle 1", QPushButton).click()  # the list in the details chooses which one is edited
    assert w.mask_id == clip(w).masks[0].id
    find(w, "Rectangle 1", QPushButton).click()
    assert not w.mask_id


def test_masks_on_rotated_masks_keep_still(clip_open):
    """Editing one point of a turned and scaled mask must not move the others."""
    w = clip_open
    w._use_tool("rect")
    pull(w, spot(w, 600, 300), spot(w, 1200, 700))
    find(w, "Rotation", nth=1).setValue(30)
    find(w, "Scale", nth=1).setValue(80)

    def places():
        _, points, space = w.canvas._mask_space(w.canvas._mask())
        return [space.map(p[0]) for p in points]
    before = places()
    target = before[0] + QPointF(-30, -20)
    pull(w, before[0].toPoint(), target.toPoint())
    after = places()
    assert all((a - b).manhattanLength() < 1 for a, b in zip(before[1:], after[1:]))
    assert (after[0] - target).manhattanLength() < 3


def test_effects_panel_drop_and_limits(clip_open):
    w = clip_open
    mime = QMimeData()
    mime.setData(EFFECT_MIME, b"effect gaussian_blur")
    point, actions = QPointF(at(w, "V1", 50)), Qt.DropAction.CopyAction
    w.timeline.dragMoveEvent(QDragMoveEvent(point.toPoint(), actions, mime, LEFT, NONE))
    assert w.timeline._target == (clip(w).id, "")
    w.timeline.dropEvent(QDropEvent(point, actions, mime, LEFT, NONE))
    w._apply_to_selection("effect glow")
    assert [e.kind for e in clip(w).effects] == ["gaussian_blur", "glow"] and not clip(w, "audio").effects
    find(w, "Later", QToolButton).click()
    assert [e.kind for e in clip(w).effects] == ["glow", "gaussian_blur"]
    w._use_tool("rect")
    pull(w, spot(w, 600, 300), spot(w, 1200, 700))
    use = find(w, "Used for", QComboBox)
    use.setCurrentIndex(2)
    use.activated.emit(2)
    assert clip(w).masks[0].target == clip(w).effects[1].id
    find(w, "Remove effect", QToolButton, 1).click()
    assert len(clip(w).effects) == 1 and not clip(w).masks


def test_every_effect_can_be_added_and_shown(clip_open):
    w = clip_open
    names = [n for n in E.EFFECTS if n not in FILTERS]
    for i in range(0, len(names), 25):
        w._edit_clips([clip(w).id], lambda c, i=i: replace(c, effects=tuple(P.Effect(n) for n in names[i:i + 25])), "Effects")
        wait(lambda: w.viewer.preview._picture.layers and [e.kind for e in w.viewer.preview._picture.layers[-1].effects] == names[i:i + 25])
        w.viewer.preview.grab()
        assert w.viewer.preview.renderer.problem == ""


def test_transitions_at_cuts_and_ends(clip_open):
    w = clip_open
    go(w, 60)
    key(w, Qt.Key.Key_S)
    first, second = (t.clips for t in w.project.tracks if t.name == "V1").__next__()
    w.timeline.select({first.id})
    w._apply_to_selection("transition wipe")  # the playhead is on the cut, so it goes there
    v, a = (next(t.clips for t in w.project.tracks if t.name == n) for n in ("V1", "A1"))
    assert v[1].intro.kind == "wipe" and a[1].intro.kind == "fade" and v[0].outro is None
    w._drop_effect("transition dissolve", v[0].id, "intro")
    assert next(t for t in w.project.tracks if t.name == "V1").clips[0].intro.kind == "dissolve"
    find(w, "Length", QSpinBox).setValue(12)
    assert {t.clips[0].intro.length for t in w.project.tracks if t.clips} == {12}
    box = find(w, "At the start", QComboBox)
    box.setCurrentIndex(0)
    box.activated.emit(0)
    assert all(t.clips[0].intro is None for t in w.project.tracks if t.clips)


def test_speed_reverse_and_freeze(clip_open):
    w = clip_open
    for value in (150, 50, 200):
        find(w, "Speed").setValue(value)
    assert show(w) == {"V1": [(0, 60, 0)], "A1": [(0, 60, 0)]}
    w._step_history(w.history.undo)
    assert show(w)["V1"] == [(0, 120, 0)]
    find(w, "Reverse", QPushButton).click()
    assert clip(w).speed == clip(w, "audio").speed == -100
    from test_app import shown_number
    go(w, 20)
    wait(lambda: shown_number(w) == 99)
    key(w, Qt.Key.Key_F, SHIFT)
    assert [c[:2] for c in show(w)["V1"]] == [(0, 20), (20, 60), (80, 100)]
    assert [c[:2] for c in show(w)["A1"]] == [(0, 20), (80, 100)]
    go(w, 70)
    wait(lambda: shown_number(w) == 99)


def test_speed_of_an_effect_is_not_the_speed_of_the_clip(clip_open):
    w = clip_open
    for kind in ("cycle", "turning"):
        w._add_effect(kind, {clip(w).id})
    for nth, value in enumerate((150, -70)):
        [b for b in w.details.findChildren(QDoubleSpinBox) if b.accessibleName() == "Speed" and b.isVisible()][nth].setValue(value)
    assert [e.values["speed"] for e in clip(w).effects] == [150, -70]
    assert clip(w).speed == 100 and show(w)["V1"] == [(0, 120, 0)]
    next(b for b in w.details.findChildren(QToolButton) if b.accessibleName() == "Reset Speed" and b.isVisible()).click()
    assert A.value_at(T.settings(clip(w), clip(w).effects[0].id).get("speed", 50), 0) == 50
    for e in clip(w).effects:
        w._edit_clips({clip(w).id}, lambda c, e=e: T.with_setting(c, e.id, "speed", A.put(A.toggle_key(50.0, 0), 20, 90.0)), "Keys")
    assert sum(s[3] == "speed" for s in animated_settings(clip(w))) == 2 == sum(s[3] == "speed" for s in w.graph.settings)


def test_keyframe_editor(clip_open):
    w = clip_open
    for frame, value in ((10, 0), (50, 400), (90, 100)):
        go(w, frame)
        if value == 0:
            find(w, "Keyframe for Position X", QToolButton).click()
        else:
            find(w, "Position X").setValue(value)
    dock = next(d for d in w.docks if d.objectName() == "keyframes")
    dock.raise_()
    plot = w.graph.plot
    wait(lambda: plot.isVisible() and plot.height() > 60)

    def keys():
        return clip(w).values["x"]

    def move(start, end, mods=NONE):
        QTest.mousePress(plot, LEFT, mods, start.toPoint())
        for i in range(1, 5):
            QTest.mouseMove(plot, (start + (end - start) * i / 4).toPoint())
        QTest.mouseRelease(plot, LEFT, mods, end.toPoint())
    start = plot._spot(keys()[1])
    move(start, QPointF(plot._x(60), start.y()))
    assert near(keys()[1].frame, 60, 1) and keys()[1].value == 400
    find_button = {b.text(): b for b in w.graph.buttons}
    find_button["Ease in and out"].click()
    assert keys()[1].curve == A.CURVES["Ease in and out"] and keys()[0].curve == A.LINEAR
    (_, _, handle), = [h for h in plot._handles() if h[1] == 0]
    move(handle, handle + QPointF(60, -30))
    assert keys()[1].curve[0] > 0.45 and keys()[1].curve[2:] == A.CURVES["Ease in and out"][2:]
    QTest.keyClick(plot, Qt.Key.Key_A, CTRL)
    first = plot._spot(keys()[0])
    before = [k.frame for k in keys()]
    move(first, first + QPointF(plot._x(5) - plot._x(0), 0))
    assert all(near(a.frame - b, 5, 1) for a, b in zip(keys(), before))
    QTest.mouseDClick(plot, LEFT, NONE, QPoint(round(plot._x(30)), plot.height() // 2))
    assert len(keys()) == 4
    QTest.keyClick(plot, Qt.Key.Key_Delete)
    assert len(keys()) == 3
    QTest.keyClick(plot, Qt.Key.Key_A, CTRL)
    w.graph.copy()
    find(w, "Keyframe for Position Y", QToolButton).click()
    assert w.graph.current()[3] == "y"  # the new one is on show
    w.graph.paste()
    assert [k.value for k in clip(w).values["y"]][-3:] == [k.value for k in keys()]
    assert not any(clip(w).values["x"] is k for k in Inspector.copied)


def test_picking_the_key_colour(clip_open):
    w = clip_open
    w._add_effect("chroma", {clip(w).id})
    find(w, "Pick it from the preview", QToolButton).click()
    assert w.canvas.tool == "pick"
    number = 30  # bars: bit 1 is white, bit 0 black
    W, H = w.project.width, w.project.height
    wait(lambda: w.viewer.preview._picture.layers and w.viewer.preview._picture.layers[0].effects)
    QTest.mouseClick(w.canvas, LEFT, NONE, spot(w, W * 0.15, H / 2))
    assert number >> 1 & 1 and min(clip(w).effects[0].values["screen"]) > 0.98
    find(w, "Pick it from the preview", QToolButton).click()
    QTest.mouseClick(w.canvas, LEFT, NONE, spot(w, W * 0.05, H / 2))
    assert max(clip(w).effects[0].values["screen"]) < 0.02


def test_a_text_colour_is_picked_from_the_picture_behind_it(clip_open):
    w = clip_open
    w._add_new("text plain", w.timeline.playhead, "")
    wait(lambda: len(w.viewer.preview._picture.layers) == 2)
    assert w.canvas.clip.role == "text"
    W, H = w.project.width, w.project.height
    for x, seen in ((0.05, lambda c: max(c) < 0.02), (0.15, lambda c: min(c) > 0.98)):  # the black and the white bar, as above
        find(w, "Pick it from the preview", QToolButton).click()
        QTest.mouseClick(w.canvas, LEFT, NONE, spot(w, W * x, H / 2))
        assert seen(w.canvas.clip.text.values["color"])


def test_clicking_pictures_selects_clips_and_zoom(clip_open):
    w = clip_open
    top = P.Clip(w.item.id, 0, 120, values={"scale": 30.0, "x": -500.0})
    tracks = tuple(replace(t, clips=(top,)) if t.name == "V2" else t for t in w.project.tracks)
    w._commit("Add", tracks=tracks)
    w.timeline.select(set())
    W, H = w.project.width, w.project.height
    QTest.mouseClick(w.canvas, LEFT, NONE, spot(w, W / 2 - 500, H / 2))
    assert w.timeline.selection == {top.id}
    QTest.mouseClick(w.canvas, LEFT, NONE, spot(w, W * 0.9, H / 2))
    assert top.id not in w.timeline.selection and len(w.timeline.selection) == 2
    before = w.canvas._view().inverted()[0].map(QPointF(100, 80))
    w.canvas.zoom, w.canvas.pan = 1.0, QPointF()
    from PySide6.QtGui import QWheelEvent
    w.canvas.wheelEvent(QWheelEvent(QPointF(100, 80), QPointF(100, 80), QPoint(), QPoint(0, 480), Qt.MouseButton.NoButton,
                                    NONE, Qt.ScrollPhase.NoScrollPhase, False))
    after = w.canvas._view().inverted()[0].map(QPointF(100, 80))
    assert w.canvas.zoom > 1.9 and (before - after).manhattanLength() < 0.01  # zooms about the mouse


def test_handles_hide_during_playback(clip_open):
    w = clip_open
    key(w, Qt.Key.Key_Space)
    assert not w.canvas.isVisible()
    wait(lambda: w.timeline.playhead > 45)
    key(w, Qt.Key.Key_Space)
    assert w.canvas.isVisible() and w.canvas.frame == w.timeline.playhead


def test_sound_only_export_dialog(clip_open, tmp_path):
    w = clip_open
    dialog = M.ExportDialog(w.project, str(tmp_path), set(), w)
    for suffix in (".mp3", ".wav"):
        dialog.codec.setCurrentIndex(dialog.codec.findData(suffix))
        s = dialog.settings()
        assert s.codec == "" and s.path.suffix == suffix and not dialog.width_box.isEnabled()
    dialog.codec.setCurrentIndex(0)
    assert dialog.settings().path.suffix == ".mp4" and dialog.width_box.isEnabled() and dialog.settings().codec == "H.264"


def test_everything_survives_saving(clip_open, tmp_path):
    w = clip_open
    w._use_tool("ellipse")
    pull(w, spot(w, 600, 300), spot(w, 1200, 700))
    find(w, "Keyframe for Shape", QToolButton).click()
    for name in ("effect chroma", "effect glow", "transition clock"):
        w._apply_to_selection(name)
    w._save_to(tmp_path / "all.fwproj")
    assert P.load(w.path) == w.project
    w._load(w.path)
    assert len(clip(w).effects) == 2 and clip(w).intro.kind == "clock"


def test_easy_to_find(clip_open):
    """The tools are beside the preview, changed settings offer a reset, and the key list matches the menus."""
    w = clip_open
    pen = w.viewer.tools["pen"]
    pen.click()
    assert pen.isChecked() and w.canvas.tool == "pen"
    pen.click()
    assert not pen.isChecked() and w.canvas.tool == ""
    w.timeline.select({clip(w).id})
    reset = find(w, "Reset Scale", QToolButton)
    assert reset.isHidden()
    find(w, "Scale").setValue(40)
    assert not reset.isHidden()
    reset.click()
    assert find(w, "Scale").value() == 100 and reset.isHidden()
    keys = dict((text, k) for k, text in w._shortcuts())
    assert keys["Freeze frame"] == "Shift+F" and keys["Draw a mask with the pen"] == "P" and keys["Split at playhead"] == "S"
    M.ShortcutsDialog(w._shortcuts(), w).grab()
    guide = M.GuideDialog(w)
    guide.find("Privacy")
    guide.grab()
    assert guide.text.textCursor().selectedText() == "Privacy"


def test_library_tiles_and_tabs(clip_open):
    w = clip_open
    from framewright.render.effects import EFFECTS
    from framewright.ui import samples
    assert all(set(v) <= set(EFFECTS[k].params) for k, v in samples.STRONG.items())
    for tab, panel in (("Effects", w.effects), ("Transitions", w.transitions)):
        w.library.tabs[tab].click()
        wait(lambda: not panel._waiting, 60)
        pictures = {bytes(panel.list.item(i).icon().pixmap(124, 70).toImage().constBits()) for i in range(panel.list.count())}
        assert len(pictures) == panel.list.count() > 10  # every tile looks different
    w.library.tabs["Effects"].click()
    w.effects.list.itemActivated.emit(w.effects.list.item(0))
    assert len(clip(w).effects) == 1 and Inspector.tab == "Effects" and find(w, "Radius").isVisible()
    assert not find(w, "Scale").isVisible()
    for _ in range(2):  # everything fits across the panel, whichever tab is open
        for tab in w.details.widget().tabs.values():
            tab.click()
            QApplication.processEvents()
            assert w.details.widget().width() <= w.details.viewport().width()
        w._use_tool("rect")
        pull(w, spot(w, 400, 200), spot(w, 1000, 800))
    w._show_own_audio()
    assert [w.media._media(r).name for r in w.media._rows() if not r.isHidden()] == ["tone.mp3"]


def test_a_drag_ends_when_its_clip_goes_away(clip_open):
    """Playback can end, or an undo can remove the clip, while the mouse button is still down."""
    w, c = clip_open, clip_open.canvas
    tracks = w.project.tracks
    for take in ("corner", "body", "pan"):
        w.timeline.select({clip(w).id})
        QApplication.processEvents()
        start = c._corners(c._picture())[2].toPoint() if take == "corner" else spot(w, 700, 400)
        button = Qt.MouseButton.MiddleButton if take == "pan" else LEFT
        QTest.mousePress(c, button, NONE, start)
        assert c._drag[0] == take
        w.timeline.select(set())
        QApplication.processEvents()
        assert c.clip is None
        point = QPointF(start - QPoint(30, 30))
        c.mouseMoveEvent(QMouseEvent(QEvent.Type.MouseMove, point, c.mapToGlobal(point), NONE_BUTTON, button, NONE))
        assert bool(c._drag) == (take == "pan")  # moving the view needs no clip
        QTest.mouseRelease(c, button, NONE, point.toPoint())
    assert w.project.tracks == tracks


def test_the_playhead_leaves_transitions_whole(clip_open):
    """Only a strip around the playhead is painted again, and half of a transition lies before the clip it belongs to."""
    w = clip_open
    go(w, 60)
    key(w, Qt.Key.Key_S)
    w._drop_effect("transition dissolve", next(t for t in w.project.tracks if t.name == "V1").clips[1].id, "intro")
    go(w, 0)
    view = w.timeline.viewport()
    whole = view.grab()
    after, cut = QPixmap(whole), int(w.timeline._x(60))
    for x in range(int(w.timeline._x(40)), cut, 8):
        strip = QRect(x - 8, 0, 17, view.height())
        view.render(after, strip.topLeft(), QRegion(strip))
    half = QRect(int(w.timeline._x(40)), 0, cut - int(w.timeline._x(40)) - 2, view.height())
    before, now = (picture.copy(half).toImage() for picture in (whole, after))
    changed = [(x, y) for x in range(half.width()) for y in range(0, half.height(), 3) if abs(before.pixelColor(x, y).lightness() - now.pixelColor(x, y).lightness()) > 25]
    assert not changed


@pytest.mark.parametrize("open_it", ["export_dialog", "edit_project"])
def test_return_accepts(clip_open, monkeypatch, open_it):
    """A Mac puts Cancel first, and used to take it for Return."""
    seen = []

    def look(dialog):
        dialog.accept, accepted = lambda: None, []
        dialog.show()
        QApplication.processEvents()
        default = [b.text() for b in dialog.findChildren(QPushButton) if b.isDefault()]
        dialog.findChild(QDialogButtonBox).accepted.connect(lambda: accepted.append(1))
        QTest.keyClick(dialog.findChild(QLineEdit), Qt.Key.Key_Return)
        seen.append((default, accepted))
        dialog.close()
        return 0
    monkeypatch.setattr(QDialog, "exec", look)
    getattr(clip_open, open_it)()
    (default, accepted), = seen
    assert len(default) == 1 and "Cancel" not in default[0] and accepted
