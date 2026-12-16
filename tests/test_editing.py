"""Edits with the mouse and keyboard in the real window, checked on screen and in the exported file."""
from fractions import Fraction

import pytest
from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt
from PySide6.QtGui import QDragMoveEvent, QDropEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDialog, QDoubleSpinBox, QInputDialog, QMessageBox

from conftest import picture_number
from framewright.core import project as P
from framewright.export.exporter import ExportSettings
from framewright.media.decode import VideoReader
from framewright.media.probe import probe
from framewright.render.scene import Scene
from framewright.ui import main_window as M
from framewright.ui.timeline import HEAD, MEDIA_MIME, RULER
from test_app import choose, media, shown_number, wait, window  # noqa: F401 (fixtures)

LEFT, NONE = Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
CTRL, SHIFT, ALT = (Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.ShiftModifier,
                    Qt.KeyboardModifier.AltModifier)


@pytest.fixture
def editor(window, media):  # noqa: F811
    """The window with clip.mp4 (120 timeline frames at 30 fps, with sound) at the start of V1 and A1."""
    window.import_paths([media])
    wait(lambda: len(window.media.images) == 2 and len(window.timeline.peaks) == 2)
    item = next(m for m in window.project.media if m.name == "clip.mp4")
    window.media.add_to_timeline.emit([item])
    window.item = item
    window.timeline.zoom = 4.0
    window.timeline._resize()
    window.timeline.horizontalScrollBar().setValue(0)
    window.activateWindow()
    window.timeline.setFocus()
    wait(window.timeline.hasFocus)
    return window


def show(window):  # noqa: F811
    return {t.name: [(c.start, c.length, c.offset) for c in t.clips] for t in window.project.tracks if t.clips}


def at(window, name, frame, dy=30):  # noqa: F811
    y = next(y for t, y in window.timeline._rows(window.project.tracks) if t.name == name)
    return QPoint(round(window.timeline._x(frame)), y + dy)


def drag(window, start, end, keys=NONE):  # noqa: F811
    view = window.timeline.viewport()
    QTest.mousePress(view, LEFT, keys, start)
    for i in range(1, 6):
        QTest.mouseMove(view, start + (end - start) * i / 5)
    QTest.mouseRelease(view, LEFT, keys, end)


def go(window, frame):  # noqa: F811
    QTest.mouseClick(window.timeline.viewport(), LEFT, NONE, QPoint(round(window.timeline._x(frame)), 8))
    assert window.timeline.playhead == frame


def key(window, k, mods=NONE):  # noqa: F811
    QTest.keyClick(window.timeline, k, mods)


def test_split_move_trim_delete_and_undo(editor):
    w = editor
    assert show(w) == {"V1": [(0, 120, 0)], "A1": [(0, 120, 0)]}
    go(w, 40)
    wait(lambda: shown_number(w) == 40)
    key(w, Qt.Key.Key_S)
    assert show(w) == {"V1": [(0, 40, 0), (40, 80, 40)], "A1": [(0, 40, 0), (40, 80, 40)]}

    QTest.mouseClick(w.timeline.viewport(), LEFT, NONE, at(w, "V1", 80))
    assert len(w.timeline.selection) == 2  # with its sound
    drag(w, at(w, "V1", 80), at(w, "V1", 110))
    assert show(w)["V1"] == show(w)["A1"] == [(0, 40, 0), (70, 80, 40)]
    go(w, 50)
    wait(lambda: w.viewer.preview._picture.layers == [])  # the gap is black
    drag(w, at(w, "V1", 100), at(w, "V1", 71))  # one frame short: snaps to the first clip
    assert show(w)["V1"][1] == (40, 80, 40)

    drag(w, at(w, "V1", 40) + QPoint(2, 0), at(w, "V1", 60) + QPoint(2, 0))
    assert show(w)["V1"] == show(w)["A1"] == [(0, 40, 0), (60, 60, 60)]
    drag(w, at(w, "V1", 40) - QPoint(3, 0), at(w, "V1", 20) - QPoint(3, 0))
    assert show(w)["V1"][0] == (0, 20, 0)
    go(w, 70)
    wait(lambda: shown_number(w) == 70)

    QTest.mouseClick(w.timeline.viewport(), LEFT, NONE, at(w, "V1", 10))
    key(w, Qt.Key.Key_Delete, SHIFT)
    assert show(w)["V1"] == show(w)["A1"] == [(40, 60, 60)]

    for expected in ([(0, 20, 0), (60, 60, 60)], [(0, 40, 0), (60, 60, 60)]):
        key(w, Qt.Key.Key_Z, CTRL)
        assert show(w)["V1"] == expected
    for _ in range(4):
        key(w, Qt.Key.Key_Z, CTRL)
    assert show(w)["V1"] == [(0, 120, 0)]
    for _ in range(6):
        key(w, Qt.Key.Key_Y, CTRL)
    assert show(w)["V1"] == [(40, 60, 60)]
    w._save_to(w.cache.parent / "e.fwproj")
    assert P.load(w.path) == w.project


def test_ripple_mode(editor):
    w = editor
    go(w, 40)
    key(w, Qt.Key.Key_S)
    key(w, Qt.Key.Key_R)
    drag(w, at(w, "V1", 40) + QPoint(2, 0), at(w, "V1", 50) + QPoint(2, 0))
    assert show(w)["V1"] == show(w)["A1"] == [(0, 40, 0), (40, 70, 50)]
    drag(w, at(w, "V1", 40) - QPoint(3, 0), at(w, "V1", 30) - QPoint(3, 0))
    assert show(w)["V1"] == show(w)["A1"] == [(0, 30, 0), (30, 70, 50)]
    QTest.mouseClick(w.timeline.viewport(), LEFT, NONE, at(w, "V1", 10))
    key(w, Qt.Key.Key_Delete)
    assert show(w)["V1"] == [(0, 70, 50)]


def test_tracks_alt_select_band_and_new_track(editor):
    w = editor
    drag(w, at(w, "V1", 50), at(w, "V2", 50))
    assert show(w) == {"V2": [(0, 120, 0)], "A1": [(0, 120, 0)]}
    drag(w, at(w, "V2", 50), at(w, "V2", 50) - QPoint(0, 45))
    assert w.project.tracks[0].name == "V3" and w.project.tracks[0].clips
    drag(w, at(w, "A1", 50), at(w, "A1", 60), ALT)  # only the sound
    assert show(w) == {"V3": [(0, 120, 0)], "A1": [(10, 120, 0)]}
    w.timeline.select(set())
    drag(w, at(w, "V2", 150), at(w, "A1", 100))
    assert len(w.timeline.selection) == 2
    key(w, Qt.Key.Key_G, CTRL | SHIFT)
    QTest.mouseClick(w.timeline.viewport(), LEFT, NONE, at(w, "A1", 50))
    assert len(w.timeline.selection) == 1
    QTest.mouseClick(w.timeline.viewport(), LEFT, CTRL, at(w, "V3", 50))
    assert len(w.timeline.selection) == 2
    before = show(w)
    QTest.mousePress(w.timeline.viewport(), LEFT, NONE, at(w, "A1", 50))
    QTest.mouseMove(w.timeline.viewport(), at(w, "A1", 90))
    QTest.mouseMove(w.timeline.viewport(), at(w, "A1", 91))
    assert w.timeline._preview is not None
    key(w, Qt.Key.Key_Escape)
    QTest.mouseRelease(w.timeline.viewport(), LEFT, NONE, at(w, "A1", 91))
    assert show(w) == before


def test_track_buttons_and_height(editor):
    w = editor

    def press(name, button):
        y = next(y for t, y in w.timeline._rows(w.project.tracks) if t.name == name)
        QTest.mouseClick(w.timeline.viewport(), LEFT, NONE, w.timeline._button_rect(button, y).center())
        return next(t for t in w.project.tracks if t.name == name)
    go(w, 20)
    wait(lambda: shown_number(w) == 20)
    assert press("V1", 0).muted
    wait(lambda: w.viewer.preview._picture.layers == [])
    assert not press("V1", 0).muted
    assert press("A1", 1).solo
    assert press("V1", 2).locked
    drag(w, at(w, "V1", 50), at(w, "V1", 80))
    assert show(w)["V1"] == [(0, 120, 0)]
    key(w, Qt.Key.Key_A, CTRL)
    key(w, Qt.Key.Key_Delete)
    assert show(w) == {"V1": [(0, 120, 0)]}  # the locked track keeps its clip
    y = at(w, "A1", 0, 57).y()
    drag(w, QPoint(60, y), QPoint(60, y + 40))
    assert next(t for t in w.project.tracks if t.name == "A1").height == 98


def test_clipboard_markers_and_navigation(editor):
    w = editor
    QTest.mouseClick(w.timeline.viewport(), LEFT, NONE, at(w, "V1", 50))
    key(w, Qt.Key.Key_C, CTRL)
    QTest.mouseClick(w.timeline.viewport(), LEFT, NONE, QPoint(round(w.timeline._x(130)), 8))
    assert w.timeline.playhead == 120  # no further than the end
    key(w, Qt.Key.Key_V, CTRL)
    assert show(w)["V1"] == show(w)["A1"] == [(0, 120, 0), (120, 120, 0)]
    key(w, Qt.Key.Key_D, CTRL)
    assert [c[0] for c in show(w)["V1"]] == [0, 120, 240]
    key(w, Qt.Key.Key_X, CTRL)
    assert [c[0] for c in show(w)["V1"]] == [0, 120]
    go(w, 60)
    key(w, Qt.Key.Key_M)
    assert w.project.markers == (60,)
    seen = []
    key(w, Qt.Key.Key_Up)
    for _ in range(3):
        key(w, Qt.Key.Key_Down)
        seen.append(w.timeline.playhead)
    assert seen == [60, 120, 240]


def test_volume_is_one_undo_step_and_typing_is_not_a_shortcut(editor):
    w = editor
    QTest.mouseClick(w.timeline.viewport(), LEFT, NONE, at(w, "V1", 50))
    box = next(b for b in w.details.widget().findChildren(QDoubleSpinBox) if b.accessibleName() == "Volume")
    for value in (-3, -6, -9.5):
        box.setValue(value)
    gains = {t.name: t.clips[0].values.get("gain") for t in w.project.tracks if t.clips}
    assert gains["A1"] == -9.5 and w.history.undo_label == "Volume"
    w._step_history(w.history.undo)
    assert all("gain" not in c.values for t in w.project.tracks for c in t.clips)
    w.media.search.setFocus()
    QTest.keyClicks(w.media.search, "srnm ")
    assert w.media.search.text() == "srnm " and show(w)["V1"] == [(0, 120, 0)] and not w.viewer.player.playing


def test_dragging_media_in_and_removing_it(editor):
    w = editor
    still, tone = (next(m for m in w.project.media if m.name == n) for n in ("still.png", "tone.mp3"))
    mime = QMimeData()
    mime.setData(MEDIA_MIME, f"{still.id} {tone.id}".encode())
    point = QPointF(at(w, "V2", 60) + QPoint(20, 0))
    actions = Qt.DropAction.CopyAction
    w.timeline.dragMoveEvent(QDragMoveEvent(point.toPoint(), actions, mime, LEFT, NONE))
    assert len(w.timeline.tracks[0].clips) == 1 and not w.project.tracks[0].clips  # shown, not done yet
    w.timeline.dropEvent(QDropEvent(point, actions, mime, LEFT, NONE))
    assert show(w)["V2"] == [(60, 150, 0)] and show(w)["A2"][0][0] == 210
    go(w, 100)
    wait(lambda: len(w.viewer.preview._picture.layers) >= 1 and w.viewer.preview._picture.layers[-1].picture.planes[0][2] == 4)
    w._remove([still])
    assert "V2" not in show(w)
    w._step_history(w.history.undo)
    assert show(w)["V2"] == [(60, 150, 0)] and still in w.project.media
    assert any(w.media._media(r).id == still.id for r in w.media._rows())


def test_switching_between_media_and_timeline(editor):
    w = editor
    go(w, 30)
    choose(w, "clip.mp4")
    assert not w.viewer.on_timeline and not w.viewer.scrub.isHidden()
    wait(lambda: shown_number(w) == 0)
    w.viewer.tabs.button(0).click()
    wait(lambda: shown_number(w) == 30)
    assert w.timeline.playhead == 30 and w.viewer.scrub.isHidden()
    key(w, Qt.Key.Key_Space)
    wait(lambda: w.timeline.playhead > 50)
    key(w, Qt.Key.Key_S)  # editing while playing
    wait(lambda: w.timeline.playhead > 70)
    key(w, Qt.Key.Key_Space)
    wait(lambda: shown_number(w) == w.timeline.playhead)
    assert len(show(w)["V1"]) == 2


def test_rate_change_and_folders(editor, monkeypatch):
    w = editor

    def accept(dialog):
        dialog.rate.setCurrentIndex(dialog.rate.findText("60 fps"))
        return QDialog.DialogCode.Accepted
    monkeypatch.setattr(M.ProjectDialog, "exec", accept)
    w.edit_project()
    assert w.project.rate == 60 and show(w)["V1"] == [(0, 240, 0)]
    w._step_history(w.history.undo)
    assert w.project.rate == 30 and show(w)["V1"] == [(0, 120, 0)]
    choose(w, "tone.mp3")
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("Music", True))
    w.media._new_folder()
    assert w.media.folder.findText("Music") == 1
    w.media.folder.setCurrentIndex(1)
    assert [w.media._media(r).name for r in w.media._rows() if not r.isHidden()] == ["tone.mp3"]


def test_export_queue_while_editing(editor, tmp_path, monkeypatch):
    w = editor
    finished = []
    w.exports.finished.connect(lambda s, problem: finished.append((s.path.name, problem)))
    monkeypatch.setattr(QMessageBox, "show", lambda box: None)
    go(w, 40)
    key(w, Qt.Key.Key_S)
    QTest.mouseClick(w.timeline.viewport(), LEFT, NONE, at(w, "V1", 10))
    key(w, Qt.Key.Key_Delete, SHIFT)
    for name in ("one.mp4", "two.mp4"):
        w.exports.add(Scene.of_project(w.project, strict=True),
                      ExportSettings(tmp_path / name, 320, 180, Fraction(30), hardware=False))
    assert w.export_progress.isVisibleTo(w)
    key(w, Qt.Key.Key_Z, CTRL)  # must not reach the exports already queued
    wait(lambda: len(finished) == 2, 30)
    assert finished == [("one.mp4", ""), ("two.mp4", "")] and not w.export_progress.isVisibleTo(w)
    for name in ("one.mp4", "two.mp4"):
        item = probe(str(tmp_path / name))
        reader = VideoReader(item.path, item.rate)
        assert item.frames == 80 and [picture_number(reader.read(n)) for n in (0, 79)] == [40, 119]
        reader.close()


def test_export_dialog_protects_sources(editor, tmp_path, monkeypatch):
    w = editor
    dialog = M.ExportDialog(w.project, str(tmp_path), {M.os.path.normcase(w.item.path)}, w)
    dialog.path.setText(w.item.path)
    dialog._accept()
    assert dialog.result() == 0 and "destroy" in w.warnings[-1]
    dialog.path.setText(str(tmp_path / "missing" / "x.mp4"))
    dialog._accept()
    assert dialog.result() == 0
    dialog.path.setText(str(tmp_path / "film.v2"))
    dialog.preset.setCurrentIndex(3)
    dialog._use_preset()
    dialog._accept()
    s = dialog.settings()
    assert dialog.result() == 1 and (s.path.name, s.width, s.height, s.rate) == ("film.v2.mp4", 1080, 1920, 30)


def test_long_timeline_stays_quick(editor):
    import time
    w = editor
    clips = [P.Clip(w.item.id, i * 50, 50, i % 60) for i in range(5000)]
    tracks = tuple(P.Track(t.kind, t.name, tuple(P.Clip(c.media, c.start, c.length, c.offset) for c in clips))
                   for t in w.project.tracks)
    w._commit("Fill", tracks=tracks)
    for zoom in (4.0, 0.005):
        w.timeline.zoom = zoom
        w.timeline._resize()
        start = time.perf_counter()
        for _ in range(5):
            w.timeline.viewport().grab()
        each = (time.perf_counter() - start) / 5
        print(f"20,000 clips at zoom {zoom}: {each * 1000:.1f} ms per repaint")
        assert each < 0.1
    start = time.perf_counter()
    w.timeline.zoom = 4.0
    w.timeline._resize()
    w.split()
    print(f"split: {(time.perf_counter() - start) * 1000:.0f} ms")
