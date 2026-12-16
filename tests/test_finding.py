"""Tracking, subtitles, speech, beats and transcription."""
import sys
import threading
import types
from fractions import Fraction

import av
import cv2
import numpy as np
import pytest

from framewright.core import project as P
from framewright.core import subtitles as S
from framewright.core.animation import Key, value_at
from framewright.media import listen as L
from framewright.media.probe import MediaError, probe
from framewright.media.tracking import point_area, track
from framewright.render.scene import Scene
from test_advanced import RATE, TIME, tone, wav

R, W, H = Fraction(30), 640, 360
GO = threading.Event()  # never set


def texture(seed, width, height, size=9):
    """Blotches: plenty of detail at a scale that survives compression."""
    rough = np.random.default_rng(seed).integers(0, 255, (height // size + 2, width // size + 2)).astype(np.uint8)
    return cv2.resize(rough, (width, height), interpolation=cv2.INTER_CUBIC)


def movie(path, frames, place, cover=None, light=None):
    """A textured card moved over a textured wall by `place(n)`, a 3 by 3 matrix from the card's pixels."""
    wall, card = texture(1, W, H, 23) // 2 + 30, texture(2, 120, 90)
    with av.open(str(path), "w") as out:
        stream = out.add_stream("libopenh264", rate=30)
        stream.cctx.bit_rate, stream.cctx.gop_size = 12_000_000, 40
        stream.cctx.width, stream.cctx.height, stream.cctx.pix_fmt = W, H, "yuv420p"
        for n in range(frames):
            m = place(n)
            image = np.where(cv2.warpPerspective(np.full_like(card, 255), m, (W, H)) > 127, cv2.warpPerspective(card, m, (W, H)), wall)
            if cover and (box := cover(n)):
                image[box[1]:box[3], box[0]:box[2]] = texture(3, W, H, 14)[:box[3] - box[1], :box[2] - box[0]]
            if light:
                image = np.clip(image * light(n), 0, 255)
            image = image + np.random.default_rng(n).normal(0, 3, image.shape)
            out.mux(stream.encode(av.VideoFrame.from_ndarray(np.repeat(np.clip(image, 0, 255).astype(np.uint8)[..., None], 3, 2), "rgb24")))
        out.mux(stream.encode())
    return probe(str(path))


def move(x, y, scale=1.0, turn=0.0):
    c, s = np.cos(np.radians(turn)) * scale, np.sin(np.radians(turn)) * scale
    return np.array([[c, -s, x], [s, c, y], [0, 0, 1.0]]) @ np.array([[1, 0, -60], [0, 1, -45], [0, 0, 1.0]])


CARD = np.array([(0, 0), (120, 0), (120, 90), (0, 90)], np.float64)


def true(place, n, points=CARD):
    return (cv2.perspectiveTransform(points[None], place(n))[0] / (W, H)).ravel()


def error(keys, n, expected):
    """In pixels, at the worst corner."""
    return np.abs((np.array(value_at(keys, n)) - expected).reshape(4, 2) * (W, H)).max()


def test_object_is_followed_both_ways(tmp_path):
    def place(n):
        return move(150 + 3.2 * n, 180 + 60 * np.sin(n / 12), 1 + 0.006 * n, 0.5 * n)
    item = movie(tmp_path / "a.mp4", 100, place, light=lambda n: 1 - 0.004 * n)
    clip = P.Clip(item.id, 0, 90, 5)
    start = 40
    corners = tuple(true(place, start + 5))
    seen = []
    ahead = track(item, R, clip, start, corners, "object", 1, GO, seen.append)
    back = track(item, R, clip, start, corners, "object", -1, GO)
    assert [k.frame for k in ahead] == list(range(40, 90)) and [k.frame for k in back] == list(range(41))
    assert seen[-1] == 1 and seen == sorted(seen)
    for keys, frames in ((ahead, range(40, 90, 7)), (back, range(0, 41, 8))):
        for n in frames:
            assert error(keys, n, true(place, n + 5)) < 2.5, n
    fast = P.Clip(item.id, 0, 45, 95, values={"speed": -200.0})
    keys = track(item, R, fast, 10, tuple(true(place, 74)), "object", 1, GO)
    assert len(keys) >= 30 and error(keys, 30, true(place, 34)) < 3


def test_surface_tilts_and_point_moves(tmp_path):
    def place(n):
        k = n / 60
        target = np.array([(200 + 60 * k, 100 + 20 * k), (420, 90 - 30 * k), (430 + 20 * k, 260 + 40 * k), (190 + 50 * k, 250 - 30 * k)])
        return cv2.getPerspectiveTransform(CARD.astype(np.float32), target.astype(np.float32))
    item = movie(tmp_path / "a.mp4", 61, place)
    clip = P.Clip(item.id, 0, 61)
    keys = track(item, R, clip, 0, tuple(true(place, 0)), "planar", 1, GO)
    assert len(keys) == 61 and max(error(keys, n, true(place, n)) for n in range(0, 61, 10)) < 2.5

    def slide(n):
        return move(150 + 4 * n, 180)
    item = movie(tmp_path / "b.mp4", 60, slide)
    area = point_area(150 / W, 180 / H, W, H)
    keys = track(item, R, P.Clip(item.id, 0, 60), 0, area, "point", 1, GO)
    middle = np.array(value_at(keys, 59)).reshape(4, 2).mean(axis=0) * (W, H)
    assert len(keys) == 60 and np.abs(middle - (386, 180)).max() < 2


def test_hidden_objects_are_found_again(tmp_path):
    def place(n):
        return move(120 + 4 * n, 180, 1, 0.2 * n)
    item = movie(tmp_path / "a.mp4", 100, place, cover=lambda n: (270, 60, 420, 300))  # it passes behind a pillar
    keys = track(item, R, P.Clip(item.id, 0, 100), 0, tuple(true(place, 0)), "object", 1, GO)
    frames = {k.frame for k in keys}
    assert 52 not in frames and {*range(0, 20), *range(93, 100)} <= frames
    assert all(error(keys, n, true(place, n)) < 4 for n in sorted(frames))  # never sure of something wrong
    assert error(keys, 52, true(place, 52)) < 25  # in between it goes straight on


def test_objects_are_known_again_when_they_look_different(tmp_path):
    """After a cut to another shot: suddenly smaller and somewhere else."""
    def place(n):
        return move(250 + n, 180) if n < 40 else move(300 + n, 170, 0.5)
    item = movie(tmp_path / "a.mp4", 90, place)
    keys = track(item, R, P.Clip(item.id, 0, 90), 0, tuple(true(place, 0)), "object", 1, GO)
    assert {*range(0, 40), *range(50, 90)} <= {k.frame for k in keys}
    assert max(error(keys, n, true(place, n)) for n in (39, 50, 70, 89)) < 8


def test_tracking_stops_and_refuses(tmp_path):
    item = movie(tmp_path / "a.mp4", 40, lambda n: move(200, 180))
    stop = threading.Event()
    keys = track(item, R, P.Clip(item.id, 0, 40), 0, tuple(true(lambda n: move(200, 180), 0)), "object", 1, stop,
                 lambda done: done > 0.4 and stop.set())
    assert 10 < len(keys) < 25
    blank = tmp_path / "blank.mp4"
    with av.open(str(blank), "w") as out:
        stream = out.add_stream("libopenh264", rate=30)
        stream.cctx.width, stream.cctx.height, stream.cctx.pix_fmt = W, H, "yuv420p"
        for _ in range(5):
            out.mux(stream.encode(av.VideoFrame.from_ndarray(np.full((H, W, 3), 90, np.uint8), "rgb24")))
        out.mux(stream.encode())
    item = probe(str(blank))
    with pytest.raises(MediaError, match="distinctive"):
        track(item, R, P.Clip(item.id, 0, 5), 0, (0.2, 0.2, 0.6, 0.2, 0.6, 0.6, 0.2, 0.6), "object", 1, GO)


# --- subtitles -------------------------------------------------------------------------------------------------------

SRT = """﻿1
00:00:01,000 --> 00:00:02,500
<i>Hello</i> &amp; {\\an8}welcome
second line

00:00:02.200 --> 00:00:04.000 X1:10
No number, and a dot
3
00:01:00,5 --> 00:01:01,000
12
months

bad
00:00:09,000 --> 00:00:08,000
Backwards
"""


def test_srt_is_read_and_written():
    cues = S.read_srt(S.decode(SRT.encode("utf-8")))
    assert [(c.start, c.end, c.text) for c in cues] == [
        (1.0, 2.5, "Hello & welcome\nsecond line"), (2.2, 4.0, "No number, and a dot"), (60.5, 61.0, "12\nmonths")]
    assert S.read_srt(S.write_srt(cues)) == cues
    assert S.decode("caf\xe9".encode("cp1252")) == "caf\xe9" and S.decode("caf\xe9".encode("utf-16")) == "caf\xe9"
    rows = S.to_rows(cues, R, lambda start, length, cue: P.Clip("", start, length, role="text", text=P.Text(cue.text)))
    assert [[c.start for c in r] for r in rows] == [[30, 1815], [66]]  # the second one overlaps
    again = S.of_clips([c for r in rows for c in r], R)
    assert [c.text for c in again] == [c.text for c in cues] and abs(again[1].start - 2.2) < 0.02


def test_long_speech_becomes_short_captions():
    words = "This is a rather long sentence, which would never fit on a single line. And then another".split()
    times = tuple((i * 0.3, i * 0.3 + 0.25) for i in range(len(words)))
    parts = S.pieces(S.Cue(0, times[-1][1], " ".join(words), times))
    assert " ".join(p.text for p in parts) == " ".join(words) and max(len(p.text) for p in parts) <= 41
    assert all(len(p.words) == len(p.text.split()) and p.start == p.words[0][0] for p in parts)
    plain = S.Cue(0, 9, "no times " * 20)
    assert S.pieces(plain) == [plain]


# --- listening -------------------------------------------------------------------------------------------------------

def test_ducking_follows_speech(tmp_path):
    talking = ((TIME > 1) & (TIME < 1.8)) | ((TIME > 2.0) & (TIME < 2.6))
    item = wav(tmp_path / "v.wav", tone(300, 0.3) * talking + np.random.default_rng(1).normal(0, 0.002, len(TIME)))
    scene = Scene.of_project(P.Project(tracks=(P.Track("audio", "A1", (P.Clip(item.id, 10, 110),)),), media=[item]))
    sound = L.listen(scene, 10, 120, GO)
    assert len(sound) == 110 * 1600
    spoken = L.speech(sound, 110)
    assert [(abs(a - x) <= 1, abs(b - y) <= 1) for (a, b), (x, y) in zip(spoken, ((30, 54), (60, 78)))] == [(True, True)] * 2
    keys = L.duck(spoken, R, -3.0, 12.0)
    assert len(keys) == 4  # the short pause does not bring the music back up
    assert value_at(keys, 0) == -3 and value_at(keys, 57) == -15 and value_at(keys, 109) == -3
    assert L.duck([], R, -3.0, 12.0) == -3.0
    low = L.listen(scene, 10, 120, GO, 16000)
    assert len(low) == 110 * 1600 // 3 and abs(np.abs(low).max() - np.abs(sound).max()) < 0.02


def test_beats_are_found():
    time = np.arange(12 * RATE) / RATE
    rng = np.random.default_rng(1)
    for pace in (90, 128):
        gap = 60 / pace
        since = (time - 0.37) % gap
        drum = np.sin(2 * np.pi * 90 * since) * np.exp(-since * 25) * (time > 0.37)
        music = 0.6 * drum + 0.1 * np.sin(2 * np.pi * 330 * time) + rng.normal(0, 0.01, len(time))
        found = np.array(L.beats(music.astype(np.float32)))
        assert len(found) >= 10
        off = (found - 0.37 + gap / 2) % gap - gap / 2
        assert np.abs(off).max() < 0.04 and np.allclose(np.diff(found), gap, atol=0.05), pace
    assert L.beats(np.zeros(RATE * 5, np.float32)) == [] and L.beats(np.zeros(100, np.float32)) == []


def test_transcription_uses_the_optional_package(monkeypatch):
    """With a stand-in for faster-whisper, whose names were checked against version 1.2.1. No speech model is run here."""
    module, calls = types.ModuleType("faster_whisper"), []

    class WhisperModel:
        def __init__(self, model_size_or_path, device="auto", compute_type="default"):
            calls.append(model_size_or_path)

        def transcribe(self, audio, language=None, word_timestamps=False, vad_filter=False):
            assert audio.dtype == np.float32 and audio.flags.c_contiguous and word_timestamps and language is None
            word = types.SimpleNamespace
            yes = types.SimpleNamespace(start=0.5, end=1.5, text=" Hello there", words=[
                word(start=0.5, end=0.9, word=" Hello"), word(start=1.0, end=1.5, word=" there")])
            return iter([yes, types.SimpleNamespace(start=2.0, end=3.0, text=" ", words=None)]), None
    module.WhisperModel = WhisperModel
    monkeypatch.setitem(sys.modules, "faster_whisper", module)
    cues = L.transcribe(np.zeros(16000 * 3, np.float32), "a folder", "", GO)
    assert calls == ["a folder"] and cues == [S.Cue(0.5, 1.5, "Hello there", ((0.5, 0.9), (1.0, 1.5)))]
