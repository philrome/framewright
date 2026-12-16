"""Stabilising, finding scenes, smooth slow motion, recording and reading aloud."""
import math
import threading
import wave
from dataclasses import replace
from fractions import Fraction

import av
import cv2
import moderngl
import numpy as np
import pytest
from PySide6.QtWidgets import QComboBox, QPushButton
from test_tools import clip, editor, find, go, media, wait, window  # noqa: F401

from conftest import make_numbered, picture_number
from framewright.core import project as P
from framewright.core import steady as ST
from framewright.core import timeline as T
from framewright.core.animation import Key
from framewright.media import between, voices, watch
from framewright.media.decode import Picture
from framewright.media.probe import MediaError, probe
from framewright.playback import recorder
from framewright.render.renderer import Renderer
from framewright.render.scene import Scene, SceneVideo
from framewright.ui import speak

R = Fraction(30)


def film(path, pictures, rate=30):
    with av.open(str(path), "w") as out:
        h, w = pictures[0].shape[:2]
        stream = out.add_stream("libopenh264", rate=rate)
        stream.cctx.bit_rate = 40_000_000
        stream.cctx.width, stream.cctx.height, stream.cctx.pix_fmt = w, h, "yuv420p"
        for image in pictures:
            out.mux(stream.encode(av.VideoFrame.from_ndarray(image, "rgb24")))
        out.mux(stream.encode())
    return probe(str(path))


def scenery(seed=1, w=1200, h=800):
    """Something with detail everywhere and nothing near black."""
    rng = np.random.default_rng(seed)
    image = np.zeros((h, w, 3), np.uint8)
    for size in (12, 40, 110):
        part = cv2.resize(rng.integers(0, 255, (h // size + 1, w // size + 1, 3), np.uint8), (w, h), interpolation=cv2.INTER_CUBIC)
        image = cv2.addWeighted(image, 0.5, part, 0.6, 0)
    return np.clip(image.astype(int) // 2 + 90, 0, 255).astype(np.uint8)


def shaken(count=90, w=640, h=360):
    """A slow pan filmed by a nervous hand: the pictures."""
    world, rng = scenery(), np.random.default_rng(2)
    shake = np.stack([np.convolve(rng.normal(0, s, count + 2), (0.3, 0.4, 0.3), "valid") for s in (6, 6, 0.8)], axis=1)
    result = []
    for i, (x, y, turn) in enumerate(shake):
        m = cv2.getRotationMatrix2D((600, 400), turn, 1)
        m[:, 2] += (w / 2 - 600 - i * 1.5 + 60 + x, h / 2 - 400 + y)
        result.append(cv2.warpAffine(world, m, (w, h), flags=cv2.INTER_AREA))
    return result


@pytest.fixture(scope="module")
def shaky(tmp_path_factory):
    return film(tmp_path_factory.mktemp("shaky") / "shaky.mp4", shaken())


def restless(pictures):
    """How unevenly the picture moves, in pixels, from one frame to the next."""
    grey = [cv2.cvtColor(p, cv2.COLOR_RGB2GRAY) for p in pictures]
    moves = np.array([watch.camera_move(a, b)[:2] for a, b in zip(grey, grey[1:])])
    return float(np.abs(np.diff(moves, axis=0)).mean()), moves.mean(axis=0)


def shown(item, c, frames, w=640, h=360):
    ctx = moderngl.create_standalone_context()
    renderer, target = Renderer(ctx), ctx.framebuffer([ctx.texture((w, h), 4)])
    project = P.Project(tracks=(P.Track("video", "V1", (c,)),), media=[item], width=w, height=h)
    video, result = SceneVideo(Scene.of_project(project, strict=True)), []
    for n in frames:
        renderer.upload(video.read(n))
        renderer.draw(target, w, h)
        result.append(np.frombuffer(target.read(components=3, alignment=1), np.uint8).reshape(h, w, 3)[::-1].copy())
    video.close()
    assert renderer.problem == ""
    return result


def test_stabilising_takes_the_shaking_away(shaky):
    c = P.Clip(shaky.id, 0, 80, 5)
    before, pan = restless(shown(shaky, c, range(0, 80)))
    path = watch.shaking(shaky, R, c, "normal", threading.Event())
    for level, better in (("normal", 4), ("little", 1.3), ("smooth", 5)):
        pictures = shown(shaky, replace(c, steady=replace(path, level=level)), range(0, 80))
        after, kept = restless(pictures)
        assert after < before / better, (level, before, after)
        assert kept == pytest.approx(pan, abs=0.5)  # the pan itself is still there
        assert min(p.min() for p in pictures) > 40  # no edge shows
    # Cutting, reversing and another frame rate keep the same picture on the same moment.
    whole = replace(c, steady=path)
    right = T._from(whole, 30, id="right")
    assert T.clip_values(right, 10)["steady"] == T.clip_values(whole, 40)["steady"]
    back = T.set_speed((P.Track("video", "V1", (whole,)),), {whole.id}, -100)[0].clips[0]
    assert T.clip_values(back, 0)["steady"] == T.clip_values(whole, 79)["steady"]
    double = T.rescale((P.Track("video", "V1", (whole,)),), Fraction(2))[0].clips[0]
    assert T.clip_values(double, 40)["steady"] == pytest.approx(T.clip_values(whole, 20)["steady"], abs=0.02)
    again = P.from_dict(P.to_dict(P.Project(media=[shaky], tracks=(P.Track("video", "V1", (replace(whole, smooth="flow"),)),))))
    assert again.tracks[0].clips[0].steady == path and again.tracks[0].clips[0].smooth == "flow"


def test_evening_out_keeps_steady_movement_and_big_shakes_stay_covered():
    line = np.outer(np.arange(50.0), (1, 2, 0, 0))
    assert ST.evened(line, 8) == pytest.approx(line)
    rng = np.random.default_rng(3)
    wild = P.Steady(0, tuple(map(tuple, rng.normal(0, (0.2, 0.2, 8, 0.05), (200, 4)))), 30.0, 16 / 9)
    for level in ST.LEVELS:
        moves = ST.corrections(replace(wild, level=level)).copy()
        assert moves[:, 3].max() < ST.LEVELS[level][2] * 1.3
        zoom = 1.0  # the corrections hold the zoom already
        check = np.column_stack((moves[:, :3], np.log(moves[:, 3])))
        assert ST.covers(check, zoom * 1.002, 16 / 9).all()
    assert ST.correction(wild, -50) == ST.correction(wild, 0)


def test_stabilising_needs_something_to_see(tmp_path):
    plain = film(tmp_path / "plain.mp4", [np.full((180, 320, 3), 128, np.uint8)] * 20)
    with pytest.raises(MediaError, match="detail"):
        watch.shaking(plain, R, P.Clip(plain.id, 0, 20), "normal", threading.Event())


def test_scenes_are_found_but_flashes_and_pans_are_not(tmp_path):
    a, b, c = (scenery(s) for s in (4, 5, 6))
    pictures = [a[200:380, i * 12:i * 12 + 320] for i in range(30)]  # a fast pan
    pictures[14] = np.full_like(pictures[14], 250)  # a camera flash
    pictures += [b[100 + i:280 + i, 100:420] for i in range(25)] + [c[300:480, 300:620]] * 20 + [b[100:280, 600:920]] * 5
    item = film(tmp_path / "shots.mp4", pictures)
    assert watch.shots(item, R, P.Clip(item.id, 0, len(pictures)), threading.Event()) == [30, 55, 75]
    assert watch.shots(item, R, P.Clip(item.id, 0, 40, 20), threading.Event()) == [10, 35]
    assert watch.cuts([]) == []


# --- slow motion -----------------------------------------------------------------------------------------------------

def square(x, deep=False, w=320, h=180):
    luma = cv2.resize(np.random.default_rng(7).integers(60, 110, (18, 32), np.uint8), (w, h), interpolation=cv2.INTER_CUBIC)
    luma[60:120, x:x + 60] = cv2.resize(np.random.default_rng(8).integers(170, 240, (12, 12), np.uint8), (60, 60))
    half = np.full((h // 2, w // 2), 128, np.uint8)
    kind = (lambda p: (p.astype(np.uint16) << 2).tobytes()) if deep else np.ndarray.tobytes
    return Picture([(w, h, 1, kind(luma)), (w // 2, h // 2, 1, kind(half)), (w // 2, h // 2, 1, kind(half))], w, h, matrix="bt709", deep=deep,
                   gain=65535 / (255 << 2) if deep else 1.0)


@pytest.mark.parametrize("deep", [False, True])
def test_new_frames_show_the_movement_half_way(deep):
    maker, a, b = between.Between(), square(100, deep), square(116, deep)

    def off(picture, x):
        p, q = between._plane(picture, 0).astype(float), between._plane(square(x, deep), 0).astype(float)
        return np.abs(p - q)[50:130, 90:190].mean() / (4 if deep else 1)
    for share in (0.25, 0.5, 0.75):
        made = maker.make(a, b, share, "flow")
        assert off(made, 100 + round(16 * share)) < 5 < off(maker.make(a, b, share, "blend"), 100 + round(16 * share))
    other = replace(b, planes=[(320, 180, 1, scenery(9, 320, 180)[..., 0].tobytes()), *a.planes[1:]]) if not deep else None
    if other:  # nothing in common: show one of the two, not a mixture
        assert maker.make(a, other, 0.3, "flow") is a and maker.make(a, other, 0.7, "flow") is other


def test_slow_motion_uses_every_frame_of_fast_footage(tmp_path):
    fast = probe(make_numbered(tmp_path / "fast.mp4", 240, Fraction(120)))
    for smooth, expected in (("", [0, 0, 0, 0, 4, 4]), ("blend", [1, 2, 3, 4, 5, 6])):
        c = P.Clip(fast.id, 0, 100, 0, values={"speed": 25.0}, smooth=smooth)
        video = SceneVideo(Scene.of_project(P.Project(tracks=(P.Track("video", "V1", (c,)),), media=[fast], width=320, height=180)))
        seen = [picture_number(video.read(n).layers[0]) for n in (0, 1, 2, 3, 4, 5)]
        steps = np.diff(seen)
        assert (steps == 1).all() if smooth else max(steps) == 4, (smooth, seen)
        video.read(99)  # beyond the end it holds
        video.close()


def test_smooth_motion_reaches_the_picture_and_leaves_normal_speed_alone(tmp_path):
    world = scenery(10)
    item = film(tmp_path / "pan.mp4", [world[200:380, 8 * i:8 * i + 320] for i in range(30)])
    c = P.Clip(item.id, 0, 50, 0, values={"speed": 50.0}, smooth="flow")
    moves, plain = (restless(shown(item, x, range(4, 24), 320, 180))[0] for x in (c, replace(c, smooth="")))
    assert moves < 1 and plain > 3  # even, instead of stopping at every other frame
    same = [shown(item, P.Clip(item.id, 0, 30, smooth=s), (3, 7), 320, 180) for s in ("", "flow")]
    assert (np.array(same[0]) == np.array(same[1])).all()
    ramp = replace(c, values={"speed": (Key(0, 200.0), Key(10, 0.0), Key(20, -50.0))})
    shown(item, ramp, range(0, 50, 7), 320, 180)


# --- recording and reading aloud -------------------------------------------------------------------------------------

class Microphone:
    """Stands in for a real one, so that the tests never listen to the room."""
    latency = 0.01

    def __init__(self, *, callback, channels, **_):
        self.callback, self.channels, self.on = callback, channels, False

    def start(self):
        self.on = True
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _run(self):
        status, at = type("S", (), {"input_overflow": False})(), 0
        while self.on:
            t = np.arange(at, at + 480) / 48000
            wave_ = (12000 * np.sin(2 * np.pi * 440 * t)).astype(np.int16)
            self.callback(np.repeat(wave_[:, None], self.channels, 1), 480, None, status)
            at += 480
            threading.Event().wait(0.005)

    def abort(self):
        self.on = False
        self.thread.join()

    def close(self):
        pass


@pytest.fixture
def microphone(monkeypatch):
    monkeypatch.setattr(recorder.sd, "InputStream", Microphone)
    monkeypatch.setattr(recorder.sd, "query_devices", lambda *a: {"max_input_channels": 1, "name": "Test"})
    monkeypatch.setattr(speak, "microphones", lambda: [(None, "Test")])


def test_recorder(microphone, tmp_path):
    r = recorder.Recorder()
    r.listen()
    wait(lambda: r.level > 0.3)
    for name in ("a.wav", "b.wav"):
        r.record(tmp_path / "new" / name)
        wait(lambda: r.samples > 9600)
        r.stop()
        with wave.open(str(tmp_path / "new" / name)) as f:
            assert f.getnframes() == r.samples and f.getframerate() == 48000 and f.getnchannels() == 1
            sound = np.frombuffer(f.readframes(9600), np.int16)
        assert np.abs(sound).max() == pytest.approx(12000, rel=0.01) and not r.problem
    r.close()


def test_recording_in_the_window(microphone, editor, tmp_path, monkeypatch):  # noqa: F811
    w = editor
    w.music_folder = tmp_path / "Music"
    go(w, 30)
    before = [t.clips for t in w.project.tracks if t.clips]

    def use(dialog):
        dialog.show()
        dialog.button.click()
        wait(lambda: dialog.recorder.samples > 48000 and len(dialog._offsets) > 5)
        dialog.button.click()
        return dialog.result()
    monkeypatch.setattr(speak.RecordDialog, "exec", use)
    w.record_voice()
    item = next(m for m in w.project.media if m.name.startswith("Recording"))
    placed = next(c for t in w.project.tracks for c in t.clips if c.media == item.id)
    assert placed.start == 30 and w.timeline.playhead == 30 and 0 <= placed.offset < 30 and placed.length > 5
    assert all(b in [t.clips for t in w.project.tracks] for b in before) and not w.warnings
    w._step_history(w.history.undo)
    assert item not in w.project.media and before == [t.clips for t in w.project.tracks if t.clips]
    monkeypatch.setattr(speak.RecordDialog, "exec", lambda d: (d.button.click(), wait(lambda: d.recorder.samples > 100), d.reject()))
    w.record_voice()
    assert len(list(w.music_folder.iterdir())) == 1  # a cancelled one is not kept


@pytest.mark.skipif(not voices.voices(), reason="Windows has no voice here")
def test_reading_aloud(editor, tmp_path, monkeypatch):  # noqa: F811
    voice = voices.voices()[0].id
    plain = voices.seconds(voices.speak("One, two, three & <four>.", voice))
    assert 1 < plain < 6 and voices.seconds(voices.speak("One, two, three & <four>.", voice, 2.0)) < 0.75 * plain
    assert voices.free_name(tmp_path, 'a/b:"c"?\n').name == "a b c.wav"
    w = editor
    w.music_folder = tmp_path / "Music"
    for frame, words in ((10, "This first text is much too long for its place."), (40, "Second.")):
        go(w, frame)
        w._add_new("text plain", frame, "")
        ids = set(w.timeline.selection)
        w._edit_clips(ids, lambda c, words=words: replace(c, length=20, text=replace(c.text, content=words)), "Text")
    texts = {c.id for t in w.project.tracks for c in t.clips if c.role == "text"}
    w.timeline.select(texts)
    monkeypatch.setattr(speak.SpeakDialog, "exec", lambda d: d.add.isEnabled() and d.text.isReadOnly())
    w.speak()
    wait(lambda: sum(m.name.startswith("Voice") for m in w.project.media) == 2)
    ids = {m.id for m in w.project.media if m.name.startswith("Voice")}
    a, b = sorted((c for t in w.project.tracks for c in t.clips if c.media in ids), key=lambda c: c.start)
    assert a.start == 10 and b.start == a.end > 40

    def hear(d):
        d.text.setPlainText("")
        assert not d.add.isEnabled()
        d.text.setPlainText("Hello")
        d.hear.click()
        wait(lambda: d.listener.state == "playing")
        wait(lambda: not d.listener.state)
        assert d.hear.text() == "Listen"
        d.reject()
        return 0
    monkeypatch.setattr(speak.SpeakDialog, "exec", hear)
    w.timeline.select(set())
    w.speak()
    assert not w.warnings


def test_stabilise_split_and_smooth_in_the_window(editor, shaky, tmp_path, monkeypatch):  # noqa: F811
    w = editor
    a, b = scenery(11), scenery(12)
    shots = film(tmp_path / "two shots.mp4", [a[:180, i:i + 320] for i in range(20)] + [b[:180, i:i + 320] for i in range(20)])
    w._commit("Test", media=[*w.project.media, shaky, shots])
    w.media.set_media(w.project.media)
    w._append([shaky, shots])
    films = [c for t in w.project.tracks for c in t.clips if c.media in (shaky.id, shots.id)]
    first, second = sorted(films, key=lambda c: c.start)

    def now(i):
        return next(c for t in w.project.tracks for c in t.clips if c.id == i)
    go(w, first.start + 10)
    w.timeline.select({first.id})
    box = find(w, "Shaking", QComboBox)
    box.setCurrentIndex(box.findData("smooth"))
    box.activated.emit(box.currentIndex())
    wait(lambda: now(first.id).steady and not w._stop_task)
    assert now(first.id).steady.level == "smooth" and find(w, "Shaking", QComboBox).currentData() == "smooth"
    wait(lambda: any("steady" in layer.values for layer in w.viewer.preview._picture.layers))
    w.viewer.preview.grab()
    path = now(first.id).steady.path
    w.stabilise("little")
    assert now(first.id).steady.path is path and now(first.id).steady.level == "little"  # not measured again
    w.stabilise("")
    assert now(first.id).steady is None
    box = find(w, "Smooth slow motion", QComboBox)
    box.setCurrentIndex(box.findData("flow"))
    box.activated.emit(box.currentIndex())
    assert now(first.id).smooth == "flow"

    w.timeline.select({second.id})
    w.split_scenes()
    wait(lambda: not w._stop_task)
    parts = [c for t in w.project.tracks for c in t.clips if c.media == shots.id]
    assert [(c.start - second.start, c.length) for c in parts] == [(0, 20), (20, 20)]
    said = []
    monkeypatch.setattr("framewright.ui.main_window.QMessageBox.information", lambda *a: said.append(a[-1]))
    w.timeline.select({parts[0].id})
    w.split_scenes()
    wait(lambda: said)
    assert not w.warnings
