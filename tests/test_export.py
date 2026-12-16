"""Exports real edits, then decodes the files and checks them."""
import threading
from fractions import Fraction

import av
import numpy as np
import pytest
from PySide6.QtGui import QColor, QImage, QOffscreenSurface

from conftest import ffmpeg, make_numbered, picture_number
from framewright.core import project as P
from framewright.core import timeline as T
from framewright.core.animation import Key
from framewright.export.exporter import (ENCODERS, SOUND_FILES, Cancelled, ExportSettings, export, pick_encoder,
                                         suggested_mbps)
from framewright.media.decode import AudioReader, VideoReader
from framewright.media.probe import probe
from framewright.render.scene import Scene

R = Fraction(30)


@pytest.fixture(scope="module")
def surface(app):
    s = QOffscreenSurface()
    s.create()
    return s


@pytest.fixture(scope="module")
def long(tmp_path_factory):
    return probe(make_numbered(tmp_path_factory.mktemp("e") / "long.mp4", 300, R, options={"g": "250"}, audio=True))


def sound(path):
    reader = AudioReader(str(path))
    parts = []
    while (data := reader.read()) is not None:
        parts.append(data)
    reader.close()
    return np.concatenate(parts)


def edit(item, width=320, height=180):
    """Source frames 60-89, then 200-239, then a 10-frame gap, then 0-29."""
    v = [P.Clip(item.id, 0, 30, 60), P.Clip(item.id, 30, 40, 200), P.Clip(item.id, 80, 30, 0)]
    a = [P.Clip(c.media, c.start, c.length, c.offset) for c in v]
    tracks = P.Track("video", "V1", tuple(v)), P.Track("audio", "A1", tuple(a))
    return Scene.of_project(P.Project(tracks=tracks, media=[item], width=width, height=height))


EXPECTED = [*range(60, 90), *range(200, 240), *[0] * 10, *range(30)]


@pytest.mark.parametrize("codec,hardware,suffix", [
    ("H.264", False, ".mp4"), ("H.265", False, ".mov"), ("AV1", False, ".mp4"),
    ("H.264", True, ".mov"), ("H.265", True, ".mp4"), ("AV1", True, ".mp4")])
def test_every_frame_and_the_sound_land_where_they_should(long, surface, tmp_path, codec, hardware, suffix):
    path = tmp_path / f"out{suffix}"
    used = export(edit(long), ExportSettings(path, 320, 180, R, codec, 4, hardware=hardware), surface)
    assert used in ENCODERS[codec] and (hardware or used == ENCODERS[codec][-1])
    item = probe(str(path))
    assert (item.width, item.height, item.rate, item.frames, item.has_audio) == (320, 180, R, 110, True)
    assert abs(item.duration - 110 / 30) < 0.001
    reader = VideoReader(str(path), R)
    assert [picture_number(reader.read(n)) for n in range(110)] == EXPECTED
    reader.close()
    data = sound(path)[:, 0]
    assert abs(len(data) - 176_000) <= 1024
    loud = np.abs(data) > 0.3
    # Beeps are at whole seconds of the source: frame 60 is at 0, frame 210 at 40, frame 0 at 80.
    starts = [i for i in np.flatnonzero(loud) if not loud[max(0, i - 2000):i].any()]
    assert len(starts) == 3 and all(abs(s - f * 1600) < 60 for s, f in zip(starts, (0, 40, 80))), starts
    assert list(tmp_path.iterdir()) == [path]


def test_colours_survive_export(surface, tmp_path):
    colors = [(200, 60, 30), (20, 180, 90), (40, 70, 220), (255, 255, 255), (0, 0, 0), (128, 128, 128)]
    image = QImage(360, 120, QImage.Format.Format_RGB32)
    for x in range(360):
        for y in range(120):
            image.setPixelColor(x, y, QColor(*colors[x // 60]))
    image.save(str(tmp_path / "c.png"))
    item = probe(str(tmp_path / "c.png"))
    tracks, _ = T.insert(P.default_tracks(), item, 0, R)
    scene = Scene.of_project(P.Project(tracks=T.trim(tracks, {tracks[1].clips[0].id}, "end", -145, {item.id: None}),
                                       media=[item], width=360, height=120))
    export(scene, ExportSettings(tmp_path / "c.mp4", 360, 120, R, video_mbps=20, hardware=False), surface)
    # Decoded by FFmpeg itself, so a mistake in our own colour maths cannot cancel out.
    ffmpeg("-i", tmp_path / "c.mp4", "-vf", "scale=in_color_matrix=bt709:in_range=tv,format=rgb24", "-frames:v", 1,
           tmp_path / "back.png")
    back = QImage(str(tmp_path / "back.png"))
    for i, color in enumerate(colors):
        got = back.pixelColor(i * 60 + 30, 60).getRgb()[:3]
        assert max(abs(a - b) for a, b in zip(got, color)) <= 3, (got, color)
    with av.open(str(tmp_path / "c.mp4")) as f:
        c = f.streams.video[0].cctx
        assert (int(c.colorspace), int(c.color_primaries), int(c.color_trc), int(c.color_range)) == (1, 1, 1, 1)


def test_other_size_and_rate(long, surface, tmp_path):
    path = tmp_path / "tall.mp4"
    export(edit(long), ExportSettings(path, 322, 640, Fraction(60000, 1001), hardware=False), surface)
    item = probe(str(path))
    assert (item.width, item.height, item.rate) == (322, 640, Fraction(60000, 1001))
    assert abs(item.duration - 110 / 30) < 0.02
    picture = VideoReader(str(path), R).read(20)
    luma = np.frombuffer(picture.planes[0][3], np.uint8).reshape(640, 322)
    assert luma[:200].max() <= 18 and luma[445:].max() <= 18 and luma[320].max() > 200  # letterboxed


def test_cancel_and_failure_leave_nothing_behind(long, surface, tmp_path):
    stop = threading.Event()
    settings = ExportSettings(tmp_path / "x.mp4", 320, 180, R, hardware=False)
    with pytest.raises(Cancelled):
        export(edit(long), settings, surface, lambda done: done > 0.3 and stop.set(), stop.is_set)
    settings.path.write_bytes(b"older export")
    stop.clear()
    with pytest.raises(Cancelled):
        export(edit(long), settings, surface, lambda done: stop.set(), stop.is_set)
    assert [f.name for f in tmp_path.iterdir()] == ["x.mp4"] and settings.path.read_bytes() == b"older export"
    with pytest.raises(OSError):
        export(edit(long), ExportSettings(tmp_path / "no" / "x.mp4", 320, 180, R, hardware=False), surface)


def test_a_missing_lut_stops_the_export(long, surface, tmp_path):
    clip = P.Clip(long.id, 0, 10, effects=(P.Effect("lut", file=str(tmp_path / "gone.cube")),))
    scene = Scene((P.Track("video", "V1", (clip,)),), {long.id: long}, 320, 180, Fraction(30), strict=True)
    with pytest.raises(RuntimeError, match="gone.cube"):
        export(scene, ExportSettings(tmp_path / "out.mp4", 320, 180, Fraction(30)), surface)
    assert not list(tmp_path.iterdir())


def test_hardware_falls_back_when_it_cannot_open(monkeypatch, tmp_path):
    monkeypatch.setitem(ENCODERS, "H.264", ("h264_nothing", "libopenh264"))
    assert pick_encoder(ExportSettings(tmp_path / "x.mp4", 320, 180, R)) == "libopenh264"
    assert 8 <= suggested_mbps(1920, 1080, R, "H.264") <= 16 and 35 <= suggested_mbps(3840, 2160, R, "H.264") <= 60


@pytest.mark.parametrize("suffix", SOUND_FILES)
def test_sound_only(long, surface, tmp_path, suffix):
    path = tmp_path / f"out{suffix}"
    export(edit(long), ExportSettings(path, 320, 180, R, ""), surface)
    item = probe(str(path))
    assert item.kind == "audio" and abs(item.duration - 110 / 30) < 0.06
    data = sound(path)[:, 0]
    loud = np.abs(data) > 0.3
    starts = [i for i in np.flatnonzero(loud) if not loud[max(0, i - 2000):i].any()]
    assert len(starts) == 3 and all(abs(s - f * 1600) < 60 for s, f in zip(starts, (0, 40, 80))), starts
    assert list(tmp_path.iterdir()) == [path]


def test_exported_animation_reverse_and_masks(long, surface, tmp_path):
    """Everything from Phase 3 at once, through the encoder and back."""
    half = tuple(v for x, y in ((0, 0), (1, 0), (1, 0.5), (0, 0.5)) for v in (x, y, 0, 0, 0, 0))
    clip = P.Clip(long.id, 0, 60, 100, values={"speed": -100.0, "opacity": (Key(0, 100.0), Key(50, 100.0), Key(59, 0.0))},
                  masks=(P.Mask({"path": half}),), effects=(P.Effect("invert"),))
    scene = Scene.of_project(P.Project(tracks=(P.Track("video", "V1", (clip,)),), media=[long], width=320, height=180))
    export(scene, ExportSettings(tmp_path / "x.mp4", 320, 180, R, video_mbps=8, hardware=False), surface)
    reader = VideoReader(str(tmp_path / "x.mp4"), R)
    for n in (0, 20, 50, 59):
        picture = reader.read(n)
        luma = np.frombuffer(picture.planes[0][3], np.uint8).reshape(180, 320)
        assert luma[100:].max() <= 18
        if n <= 50:
            row = luma[40]
            bits = sum(1 << bit for bit in range(10) if row[int((bit + 0.5) * 32)] < 125)
            assert bits == 99 - n
        else:
            assert luma.max() <= 20
    reader.close()
