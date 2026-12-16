"""Text, captions, colour, sound tools, tracking and compound clips, used with the mouse and keyboard in the real window."""
from dataclasses import replace

import numpy as np
import pytest
from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt
from PySide6.QtGui import QDragMoveEvent, QDropEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QComboBox, QFileDialog, QMessageBox, QPlainTextEdit, QPushButton, QToolButton

from framewright.core import animation as A
from framewright.core import project as P
from framewright.core import subtitles as S
from framewright.media import listen
from framewright.render.scene import Scene, SceneAudio
from framewright.ui import captions
from framewright.ui import main_window as M
from framewright.ui.editors import CurveBox, WheelBox
from framewright.ui.graph import animated_settings
from framewright.ui.inspector import Inspector
from framewright.ui.mixer import histogram, vectorscope, waveform
from framewright.ui.timeline import EFFECT_MIME
from test_advanced import TIME, tone, wav
from test_app import media, wait, window  # noqa: F401 (fixtures)
from test_editing import ALT, CTRL, LEFT, NONE, at, editor, go, key, show  # noqa: F401 (fixtures)
from test_finding import error, move, movie, true
from test_tools import clip, clip_open, find, pull, spot  # noqa: F401 (fixtures)


def role(w, name):
    return [c for t in w.project.tracks for c in t.clips if c.role == name]


def pick(w, name, value):
    """Choose from a list in the details panel, as the mouse would."""
    box = find(w, name, QComboBox)
    box.setCurrentIndex(box.findData(value))
    box.activated.emit(box.currentIndex())


def shown(w):
    """The picture in the preview now."""
    settle(w)
    wait(lambda: not w.viewer.preview._changed and w.viewer.preview._picture is not None and w.viewer.preview._picture.layers)
    return w.viewer.preview.small(320, 180).astype(int)


def settle(w, n=12):
    for _ in range(n):
        QApplication.processEvents()
        QTest.qWait(15)


def answer(monkeypatch, name):
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a: (str(name), ""))
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a: (str(name), ""))


# --- text ------------------------------------------------------------------------------------------------------------

def test_text_is_added_typed_and_styled(clip_open):
    w = clip_open
    w.library.tabs["Text"].click()
    wait(lambda: not w.texts._waiting)
    tiles = {bytes(w.texts.list.item(i).icon().pixmap(124, 70).toImage().constBits()) for i in range(w.texts.list.count())}
    assert len(tiles) == w.texts.list.count() >= 12
    before = shown(w)
    w.texts.list.itemActivated.emit(w.texts.list.item(0))
    text, = role(w, "text")
    assert (text.start, text.length) == (30, 120) and w.timeline.selection == {text.id} and Inspector.tab == "Text"
    wait(lambda: w.canvas.clip and w.canvas.clip.id == text.id)
    settle(w)
    assert np.abs(shown(w) - before).max() > 100  # it is in the picture
    box = find(w, "Text", QPlainTextEdit)
    box.setFocus()
    box.selectAll()
    QTest.keyClicks(box, "Hello there")
    assert role(w, "text")[0].text.content == "Hello there" and find(w, "Text", QPlainTextEdit) is box
    w.undo_action.trigger()
    assert role(w, "text")[0].text.content == "Your text"  # typing is one step
    w.redo_action.trigger()

    find(w, "Italic", QToolButton).click()
    find(w, "Align right", QToolButton).click()
    pick(w, "Arrives", "pop")
    pick(w, "In steps", "letter")
    pick(w, "Spoken words", "color")
    find(w, "Size").setValue(150)
    now = role(w, "text")[0].text
    assert (now.italic, now.align, now.arrive, now.by, now.spoken, now.values["size"]) == (True, "right", "pop", "letter", "color", 150)
    find(w, "Keyframe for Size", QToolButton).click()
    assert "Text: Size" in str(animated_settings(role(w, "text")[0]))
    assert "Speed" not in w.details.widget().tabs  # it has no speed

    # Straight in the picture.
    QTest.mouseDClick(w.canvas, LEFT, NONE, spot(w, 960, 540))
    assert w.canvas.writer.isVisible() and w.canvas.writer.toPlainText() == "Hello there"
    QTest.keyClicks(w.canvas.writer, "In")
    QTest.keyClick(w.canvas.writer, Qt.Key.Key_Return)
    QTest.keyClicks(w.canvas.writer, "place")
    QTest.keyClick(w.canvas.writer, Qt.Key.Key_Escape)
    assert role(w, "text")[0].text.content == "In\nplace" and not w.canvas.writer.isVisible()
    assert find(w, "Text", QPlainTextEdit).toPlainText() == "In\nplace"


def test_text_tiles_drop_on_the_timeline(clip_open):
    w = clip_open
    mime, actions = QMimeData(), Qt.DropAction.CopyAction
    mime.setData(EFFECT_MIME, b"text lower")
    point = QPointF(at(w, "V1", 60))
    w.timeline.dragMoveEvent(QDragMoveEvent(point.toPoint(), actions, mime, LEFT, NONE))
    assert w.timeline._preview and not role(w, "text")  # only shown so far
    w.timeline.viewport().grab()
    w.timeline.dropEvent(QDropEvent(point, actions, mime, LEFT, NONE))
    text, = role(w, "text")
    assert show(w)["V1"] == [(0, 120, 0)] and abs(text.start - 55) <= 5  # on a track above, the video is untouched
    assert w.timeline._preview is None
    sticker = QMimeData()
    sticker.setData(EFFECT_MIME, b"sticker star")
    w.timeline.dragMoveEvent(QDragMoveEvent(point.toPoint(), actions, sticker, LEFT, NONE))
    w.timeline.dropEvent(QDropEvent(point, actions, sticker, LEFT, NONE))
    assert [c.sticker for c in role(w, "sticker")] == ["star"] and show(w)["V1"] == [(0, 120, 0)]
    w.timeline.setFocus()
    key(w, Qt.Key.Key_T)
    assert len(role(w, "text")) == 2
    w.timeline.opened.emit(text.id)
    assert w.timeline.selection == {text.id} and find(w, "Text", QPlainTextEdit).hasFocus()


def test_subtitles_in_and_out(clip_open, tmp_path, monkeypatch):
    w, name = clip_open, tmp_path / "in.srt"
    name.write_text("1\n00:00:00,500 --> 00:00:01,500\nOne\n\n2\n00:00:02,000 --> 00:00:03,000\nTwo\nlines\n", encoding="utf-8")
    answer(monkeypatch, name)
    w.import_subtitles()
    assert [(c.start, c.length, c.text.content) for c in role(w, "text")] == [(15, 30, "One"), (60, 30, "Two\nlines")]
    w.timeline.select({role(w, "text")[0].id})
    find(w, "Size").setValue(99)
    find(w, "Use this style for all text on the track", QPushButton).click()
    assert [c.text.values["size"] for c in role(w, "text")] == [99, 99] and role(w, "text")[1].text.content == "Two\nlines"
    answer(monkeypatch, tmp_path / "out.srt")
    w.export_subtitles()
    assert S.read_srt((tmp_path / "out.srt").read_text("utf-8")) == S.read_srt(name.read_text("utf-8"))
    (tmp_path / "bad.srt").write_text("nothing here")
    answer(monkeypatch, tmp_path / "bad.srt")
    w.import_subtitles()
    assert "no subtitles" in w.warnings[-1] and len(role(w, "text")) == 2


def test_captions_from_speech(clip_open, monkeypatch):
    """With a stand-in for the recogniser. What it hears has the right length and rate."""
    w, asked = clip_open, []
    monkeypatch.setattr(M.L, "can_transcribe", lambda: False)
    monkeypatch.setattr(captions.CaptionsDialog, "exec", lambda self: asked.append(self.findChildren(M.QLabel)[0].text()) or 0)
    w.make_captions()
    assert "not installed" in asked[0] and not role(w, "text")

    def hear(sound, model, language, stop, progress):
        asked.append((len(sound) / listen.SPEECH_RATE, model, language))
        return [S.Cue(1.0, 2.0, "Hello world", ((1.0, 1.4), (1.5, 2.0)))]
    for part in M.speech.PARTS:
        (w.models / "base").mkdir(parents=True, exist_ok=True)
        (w.models / "base" / part).touch()
    monkeypatch.setattr(M.L, "can_transcribe", lambda: True)
    monkeypatch.setattr(M.L, "transcribe", hear)

    def fill(self):
        self.style_.setCurrentIndex(self.style_.findData("caption_colour"))
        return 1
    monkeypatch.setattr(captions.CaptionsDialog, "exec", fill)
    w.make_captions()
    wait(lambda: role(w, "text"))
    text, = role(w, "text")
    assert abs(asked[1][0] - 4) < 0.1 and asked[1][1] == str(w.models / "base")
    assert (text.start, text.length, text.text.spoken) == (30, 30, "color") and text.text.words == ((0, 12), (15, 30))
    w.timeline.select({text.id})
    box = find(w, "Text", QPlainTextEdit)
    box.setPlainText("Hullo world")
    assert role(w, "text")[0].text.words  # a corrected word keeps its time
    box.setPlainText("Hullo big world")
    assert not role(w, "text")[0].text.words


# --- colour ----------------------------------------------------------------------------------------------------------

def test_colour_tab(clip_open, tmp_path, monkeypatch):
    w = clip_open
    w.details.widget().open_tab("Colour")
    before = shown(w)
    find(w, "Exposure").setValue(-1.5)
    assert [(e.kind, e.values) for e in clip(w).effects] == [("grade", {"exposure": -1.5})]
    settle(w)
    assert shown(w).mean() < before.mean() - 5
    wheel = find(w, "Highlights", WheelBox)
    QTest.mouseClick(wheel, LEFT, NONE, QPoint(48 + 21, 48))
    assert next(e for e in clip(w).effects if e.kind == "wheels").values == {"gain": (0.5, 0.0)}
    QTest.keyClick(wheel, Qt.Key.Key_Up)
    assert next(e for e in clip(w).effects if e.kind == "wheels").values == {"gain": (0.5, 0.02)}
    QTest.mouseDClick(wheel, LEFT, NONE, QPoint(48, 48))

    curve = w.details.widget().findChildren(CurveBox)[0]
    curve.resize(300, 196)
    middle = curve._spot(0.5, 0.5).toPoint()
    QTest.mousePress(curve, LEFT, NONE, middle)
    QTest.mouseMove(curve, curve._spot(0.5, 0.8).toPoint())
    QTest.mouseRelease(curve, LEFT, NONE, curve._spot(0.5, 0.8).toPoint())
    points = next(e for e in clip(w).effects if e.kind == "curves").values["main"]
    assert len(points) == 6 and abs(points[2] - 0.5) < 0.02 and abs(points[3] - 0.8) < 0.02
    QTest.mouseDClick(curve, LEFT, NONE, curve._spot(0.5, 0.8).toPoint())
    assert len(curve.value) == 4

    # These have their own tab, so the list of effects does not show them, and they can be switched off.
    w._add_effect("glow", {clip(w).id})
    assert len([b for b in w.details.widget().findChildren(QToolButton) if b.accessibleName() == "Remove effect"]) == 1
    cube = tmp_path / "warm.cube"
    cube.write_text("LUT_3D_SIZE 2\n" + "\n".join(f"{r} {g} {b * 0.2}" for b in (0, 1) for g in (0, 1) for r in (0, 1)))
    answer(monkeypatch, cube)
    w.choose_lut([clip(w).id])
    assert clip(w).effects[-1].file == str(cube)
    (tmp_path / "bad.cube").write_text("hello")
    answer(monkeypatch, tmp_path / "bad.cube")
    w.choose_lut([clip(w).id])
    assert "cannot be used" in w.warnings[-1] and clip(w).effects[-1].file == str(cube)
    settle(w)
    assert shown(w)[..., 2].mean() < before[..., 2].mean() and w.viewer.preview.renderer.problem == ""
    for button in [b for b in w.details.widget().findChildren(QPushButton) if b.text() == "Reset"]:
        button.click()
    assert [e.kind for e in clip(w).effects] == ["glow"]


def test_white_balance_and_scopes(clip_open):
    w = clip_open
    w._add_new("layer solid", 30, "")
    color = 0.7, 0.5, 0.4
    w._edit_clips([role(w, "solid")[0].id], lambda c: replace(c, values={"color": color}), "Colour")
    settle(w)
    page = w.details.widget()
    page._white_balance(color)
    settle(w)
    middle = shown(w)[90, 160]
    assert middle.max() - middle.min() <= 6, middle
    dock = next(d for d in w.docks if d.objectName() == "scopes")
    dock.show()
    dock.raise_()
    wait(lambda: w.scopes.images)
    assert set(w.scopes.images) == {"Waveform", "Histogram", "Vectorscope"}
    w.scopes.grab()

    red = np.zeros((20, 40, 3), np.uint8)
    red[:, 20:] = 200, 10, 10
    assert waveform(red, False)[255, :20].any() and waveform(red, True).shape[0] == 256
    place = np.unravel_index(vectorscope(red)[:110].sum(2).argmax(), (110, 256))
    assert place[0] < 90 and place[1] < 127  # red is up and a little to the left
    assert histogram(red)[-1, 200].tolist() == [190, 0, 0]


# --- sound -----------------------------------------------------------------------------------------------------------

def test_sound_effects_and_mixer(clip_open):
    w = clip_open
    sound = clip(w, "audio")
    w.timeline.select({sound.id})
    w.details.widget()._add_effect([sound.id], "compressor")
    page = w.details.widget()
    page.open_tab("Audio")
    assert [e.kind for e in clip(w, "audio").effects] == ["compressor"]
    find(w, "Pitch").setValue(3)
    assert clip(w, "audio").values == {"pitch": 3}
    find(w, "Remove effect", QToolButton).click()
    assert not clip(w, "audio").effects

    track = next(t for t in w.project.tracks if t.kind == "audio" and t.clips)
    dock = next(d for d in w.docks if d.objectName() == "mixer")
    dock.show()
    dock.raise_()
    settle(w, 3)
    strip = w.mixer.strips[track.id]
    strip.gain.setValue(-123)
    strip.gain.setValue(-200)
    strip.pan.setValue(-50)
    now = next(t for t in w.project.tracks if t.id == track.id)
    assert (now.gain, now.pan) == (-20, -50)
    w.undo_action.trigger()
    w.undo_action.trigger()
    assert next(t for t in w.project.tracks if t.id == track.id).gain == 0 and strip.gain.value() == 0  # one step for a whole drag
    strip.muted.click()
    assert next(t for t in w.project.tracks if t.id == track.id).muted
    strip.muted.click()
    w.viewer.player.toggle()
    wait(lambda: w.viewer.player.levels().get("", (0, 0))[0] > 0.01)
    wait(lambda: strip.meter.levels[0] > -50)
    w.viewer.player.pause()
    wait(lambda: strip.meter.levels[0] <= -60)


def test_duck_and_beats(window, tmp_path, monkeypatch):  # noqa: F811
    w = window
    speech, _ = wav(tmp_path / "speech.wav", np.where((TIME > 1) & (TIME < 2), 0.5, 0) * np.sin(TIME * 1400)), None
    beat = wav(tmp_path / "music.wav", np.where(TIME % 0.5 < 0.03, 0.8, 0.01) * np.sin(TIME * 5000))
    w.project.media = [speech, beat]
    long = round(min(speech.duration, beat.duration) * 30)
    a, b = P.Clip(speech.id, 0, long), P.Clip(beat.id, 0, long)
    audio = [replace(t, clips=(c,)) for t, c in zip((t for t in w.project.tracks if t.kind == "audio"), (a, b))]
    w._edit("Test", tuple(next((x for x in audio if x.id == t.id), t) for t in w.project.tracks))
    w.timeline.select({b.id})
    w.duck(audio[0].id)
    wait(lambda: w._stop_task is None)
    gain = next(c for t in w.project.tracks for c in t.clips if c.id == b.id).values["gain"]
    assert A.value_at(gain, 45) == -12 and A.value_at(gain, 10) == 0 and A.value_at(gain, long - 1) == 0
    if long < 90:
        pytest.skip("the sample is too short to have a beat")
    w.find_beats()
    wait(lambda: w._stop_task is None)
    marks = w.project.markers
    assert len(marks) >= 4 and all(abs(m % 15 - 15 * round(m % 15 / 15)) <= 1 for m in marks)


# --- tracking --------------------------------------------------------------------------------------------------------

@pytest.fixture
def filmed(window, tmp_path):  # noqa: F811
    """A card sliding over a wall, 60 frames, paused on frame 20."""
    w = window

    def place(n):
        return move(160 + 3 * n, 180, 1, 0.3 * n)
    item = movie(tmp_path / "card.mp4", 60, place)
    w.import_paths([tmp_path / "card.mp4"])
    wait(lambda: w.project.media)
    w.media.add_to_timeline.emit([w.project.media[0]])
    w.timeline.setFocus()
    w.viewer.seek(20)
    wait(lambda: w.timeline.playhead == 20)
    w.place, w.item = place, item
    return w


def mark(w, corners):
    """A corner pair as points on the canvas."""
    return [w.canvas._picture().map(QPointF(corners[i] * w.canvas.size_[0], corners[i + 1] * w.canvas.size_[1])).toPoint() for i in (0, 4)]


def test_track_an_object_and_attach_text(filmed):
    w = filmed
    w._use_tool("track object")  # nothing is selected: it takes the clip under the playhead
    wait(lambda: w.canvas.clip is not None)
    assert w.canvas.tool == "track object"
    corners = tuple(true(w.place, 20))
    start, end = mark(w, (*np.min(np.reshape(corners, (4, 2)), 0), 0, 0, *np.max(np.reshape(corners, (4, 2)), 0), 0, 0))
    pull(w, start, end)
    assert w._stop_task and w.task_progress.isVisible()
    wait(lambda: w._stop_task is None, 60)
    tracker, = clip(w).trackers
    keys = tracker.values["corners"]
    assert [k.frame for k in keys] == list(range(60)) and w.tracker_id == tracker.id and Inspector.tab == "Track"

    def middle(n):
        return np.reshape(A.value_at(keys, n), (4, 2)).mean(0) * (640, 360)
    assert np.abs(middle(59) - middle(20) - (117, 0)).max() < 3
    wait(lambda: w.canvas.isVisible())
    w.canvas.grab()  # path and box

    find(w, "Attach text", QPushButton).click()
    text, = role(w, "text")
    scene = Scene.of_project(w.project)
    assert text.follow.tracker == tracker.id and (text.start, text.length) == (0, 60)

    def sits(n):
        return np.reshape(scene.layer(text, n).follow, (3, 3)) if scene.layer(text, n).follow is not None else np.eye(3)
    assert not np.allclose(sits(59), sits(20)) and np.allclose(sits(20), np.eye(3), atol=1e-3)

    # Nothing is left following something that is gone.
    w.timeline.select({clip(w).id} if clip(w).trackers else {c.id for t in w.project.tracks for c in t.clips if c.trackers})
    w._choose_tracker(tracker.id)
    find(w, f"Delete {tracker.name}", QToolButton).click()
    assert not any(c.trackers for t in w.project.tracks for c in t.clips)
    settle(w)
    w.undo_action.trigger()
    assert any(c.trackers for t in w.project.tracks for c in t.clips)


def test_tracking_is_corrected_cancelled_and_used_by_masks(filmed):
    w = filmed
    w._use_tool("track object")
    wait(lambda: w.canvas.clip is not None)
    wrong = tuple(true(w.place, 20) + 0.0)
    w.canvas.set_tool("")
    w._start_tracking("object", wrong)
    w.task_progress.cancel.emit()
    wait(lambda: w._stop_task is None)
    assert not clip(w).trackers
    w._start_tracking("object", wrong)
    w._start_tracking("object", wrong)  # one at a time
    wait(lambda: w._stop_task is None, 60)
    tracker, = clip(w).trackers
    wait(lambda: w.canvas.isVisible())
    start = w.canvas._picture().map(QPointF(*(np.reshape(wrong, (4, 2)).mean(0) * w.canvas.size_))).toPoint()
    was = A.value_at(tracker.values["corners"], 20)
    pull(w, start, start + QPoint(12, 0))
    moved = A.value_at(clip(w).trackers[0].values["corners"], 20)
    assert moved[0] > was[0] + 0.005 and w.history.undo_label == "Correct tracking"
    find(w, "Continue from here", QPushButton).click()
    wait(lambda: w._stop_task is None, 60)
    keys = clip(w).trackers[0].values["corners"]
    name = f"{tracker.name} (object)"
    find(w, name, QPushButton).click()
    assert not w.tracker_id
    find(w, name, QPushButton).click()
    assert w.tracker_id == tracker.id
    assert A.value_at(keys, 5) == A.value_at(tracker.values["corners"], 5)  # what came before stays
    assert A.value_at(keys, 50)[0] > A.value_at(tracker.values["corners"], 50)[0] + 0.005

    w._use_tool("rect")
    box = np.reshape(wrong, (4, 2))
    pull(w, *mark(w, (*box.min(0), 0, 0, *box.max(0), 0, 0)))
    mask, = clip(w).masks
    find(w, "Track what is inside this mask", QPushButton).click()
    wait(lambda: w._stop_task is None, 60)
    assert clip(w).masks[0].follow.tracker == clip(w).trackers[1].id
    layer = Scene.of_project(w.project).layer(clip(w), 50)
    assert layer.masks[0].values["follow"] is not None
    w.viewer.seek(50)
    wait(lambda: w.canvas.frame == 50)
    there = w.canvas.mask_box(clip(w).masks[0]).center().x() / w.canvas.size_[0] * 640
    expected = np.reshape(true(w.place, 50), (4, 2)).mean(0)[0] * 640
    assert abs(there - expected) < 6
    pick(w, "Follows", "")
    assert clip(w).masks[0].follow is None


def test_point_and_surface_tools(filmed):
    w = filmed
    w._use_tool("track point")
    wait(lambda: w.canvas.clip is not None)
    assert w.canvas.tool == "track point"
    corner = true(w.place, 20)
    QTest.mouseClick(w.canvas, LEFT, NONE, mark(w, tuple(np.tile(np.reshape(corner, (4, 2)).mean(0), 4)))[0])
    wait(lambda: w._stop_task is None, 60)
    assert clip(w).trackers[0].mode == "point"
    w._use_tool("track planar")
    size = w.canvas.size_
    for i in (4, 0, 2, 6):  # in any order
        QTest.mouseClick(w.canvas, LEFT, NONE, w.canvas._picture().map(QPointF(corner[i] * size[0], corner[i + 1] * size[1])).toPoint())
    wait(lambda: len(clip(w).trackers) == 2, 60)
    keys = clip(w).trackers[1].values["corners"]
    assert clip(w).trackers[1].mode == "planar" and error(keys, 50, true(w.place, 50)) < 5


# --- compound clips and layers ---------------------------------------------------------------------------------------

def test_compound_clips(clip_open, monkeypatch):
    w = clip_open
    before = shown(w)
    w.timeline.setFocus()
    key(w, Qt.Key.Key_G, ALT)
    inside, = w.project.sequences
    assert all(c.role == "sequence" for t in w.project.tracks for c in t.clips) and w.project.name_of(clip(w)) == "Compound clip 1"
    settle(w)
    assert np.abs(shown(w) - before).mean() < 2  # it looks the same
    copied = clip(w)
    key(w, Qt.Key.Key_C, CTRL)
    QTest.mouseDClick(w.timeline.viewport(), LEFT, NONE, at(w, "V1", 50))
    assert w.project.open == inside.id and w.inside.isVisible() and "Compound clip 1" in w.inside_name.text()
    assert [c.role for t in w.project.tracks for c in t.clips] == ["", ""]
    wait(lambda: w.timeline.playhead == 0)
    w.timeline.setFocus()
    key(w, Qt.Key.Key_V, CTRL)
    assert not role(w, "sequence")  # it cannot hold itself
    w._edit_clips([clip(w).id], lambda c: replace(c, effects=(P.Effect("invert"),)), "Invert")
    assert Scene.of_main(w.project).frames == 120
    w._enter(P.MAIN)
    assert not w.inside.isVisible() and clip(w).id == copied.id
    w.viewer.seek(30)
    wait(lambda: w.timeline.playhead == 30)
    settle(w)
    assert np.abs(shown(w) - before).mean() > 20  # the change inside shows outside
    w.undo_action.trigger()
    assert w.project.open == inside.id  # going in and out are steps too, so undo always shows what it changes


def test_adjustment_and_colour_layers(clip_open):
    w = clip_open
    before = shown(w)
    w.library.tabs["Layers"].click()
    wait(lambda: not w.layers._waiting)
    w.layers.list.itemActivated.emit(w.layers.list.item(0))
    layer, = role(w, "adjust")
    assert Inspector.tab == "Colour" and "Track" not in w.details.widget().tabs
    find(w, "Exposure").setValue(-2)
    settle(w)
    assert shown(w).mean() < before.mean() - 8 and role(w, "adjust")[0].effects and layer.start == 30
    w.canvas.grab()
    for tab in w.details.widget().tabs.values():
        tab.click()
    w._add_new("layer solid", 30, "")
    settle(w)
    assert shown(w).std(axis=(0, 1)).max() < 3  # it covers everything


def test_a_new_layer_is_shown_and_explained(clip_open):
    """Dropped away from the playhead, changing it must still be visible."""
    w = clip_open
    w.viewer.seek(0)
    w._add_new("layer adjust", 30, "")
    settle(w)
    assert w.timeline.playhead == 30 and "Colour" in w.statusBar().currentMessage()
    w.viewer.seek(40)
    w._add_new("text plain", 20, "")
    assert w.timeline.playhead == 40  # it is there already


def test_everything_new_survives_saving(filmed, tmp_path, monkeypatch):
    w = filmed
    corners = tuple(true(w.place, 20))
    tracker = P.Tracker("Track 1", "object", {"corners": (A.Key(0, corners), A.Key(10, corners))})
    w._edit_clips([clip(w).id], lambda c: replace(c, trackers=(tracker,), effects=(P.Effect("curves"),)), "Test")
    w._add_new("text title", 5, "")
    w._edit_clips([role(w, "text")[0].id], lambda c: replace(c, follow=P.Follow(tracker.id, corners)), "Test")
    w.mixer.changed.emit(next(t.id for t in w.project.tracks if t.kind == "audio"), "gain", -3.0)
    w.timeline.select({role(w, "text")[0].id})
    w.nest()
    assert w.details.findChild(Inspector).tabs  # the new compound clip is selected, and its settings show
    w._commit("Open", **w.project.entered(w.project.sequences[0].id))
    name = tmp_path / "p.framewright"
    P.save(w.project, name)
    again = P.load(name)
    assert (again.tracks, again.sequences, again.open) == (w.project.tracks, w.project.sequences, w.project.open)
    out = SceneAudio(Scene.of_main(again))
    assert out.read(0, 100).shape == (100, 2)
    out.close()
