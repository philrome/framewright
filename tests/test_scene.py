"""Compositing and mixing of real clips."""
from dataclasses import replace
from fractions import Fraction

import numpy as np
import pytest
from PySide6.QtGui import QColor, QImage

from conftest import ffmpeg, make_numbered, picture_number
from framewright.core import project as P
from framewright.core import timeline as T
from framewright.core.animation import Key
from framewright.media.probe import probe
from framewright.render.scene import OFFLINE, Scene, SceneAudio, SceneVideo

R = Fraction(30)


@pytest.fixture(scope="module")
def clips(tmp_path_factory):
    folder = tmp_path_factory.mktemp("clips")
    long = probe(make_numbered(folder / "long.mp4", 300, R, options={"g": "250"}, audio=True))
    slow = probe(make_numbered(folder / "slow.mp4", 100, Fraction(24)))
    return long, slow


def scene(tracks, *media, **more):
    return Scene.of_project(P.Project(tracks=tracks, media=list(media), width=320, height=180), **more)


def numbers(frame):
    return [picture_number(p) for p in frame.layers]


def test_cuts_gaps_and_layers(clips):
    long, slow = clips
    v1 = P.Track("video", "V1", (P.Clip(long.id, 0, 10, 100), P.Clip(long.id, 10, 10, 20), P.Clip(long.id, 30, 10, 30)))
    v2 = P.Track("video", "V2", (P.Clip(slow.id, 35, 20, 0),))
    expected = {0: [100], 9: [109], 10: [20], 19: [29], 20: [], 30: [30], 34: [34], 35: [0], 36: [1], 54: [15]}
    for ahead in (False, True):
        video = SceneVideo(scene((v2, v1), long, slow))
        seen = [numbers(video.read(n, ahead=ahead)) for n in range(60)]
        # The 24 fps clip is sampled mid-frame, and being opaque and full size it hides the track below.
        assert {n: seen[n] for n in expected} == expected
        assert len(video._slots) <= 4
        video.close()
    hidden = SceneVideo(scene((replace(v2, muted=True), v1), long, slow))
    assert numbers(hidden.read(35)) == [35]
    hidden.close()


def test_transparent_top_layer_keeps_what_is_below(clips, tmp_path):
    image = QImage(320, 180, QImage.Format.Format_ARGB32)
    image.fill(QColor(255, 0, 0, 100))
    image.save(str(tmp_path / "logo.png"))
    logo = probe(str(tmp_path / "logo.png"))
    assert logo.alpha and not clips[0].alpha
    tracks, _ = T.insert(P.default_tracks(), clips[0], 0, R)
    tracks, _ = T.insert(tracks, logo, 0, R, tracks[0].id)
    video = SceneVideo(scene(tracks, clips[0], logo))
    layers = video.read(50).layers
    assert len(layers) == 2 and picture_number(layers[0]) == 50 and layers[1].picture.planes[0][2] == 4
    video.close()


def test_split_is_invisible_and_inaudible(clips):
    long = clips[0]
    whole, _ = T.insert(P.default_tracks(), long, 7, R)
    cut = T.split(T.split(whole, 31), 90)
    results = []
    for tracks in (whole, cut):
        audio = SceneAudio(scene(tracks, long))
        results.append(np.concatenate([audio.read(at, 2400) for at in range(0, 240_000, 2400)]))
        assert sum(map(len, audio._sounds.values())) == 1  # one open file, never re-read
        audio.close()
    assert np.abs(results[0]).max() > 0.5
    assert np.array_equal(*results)
    video = SceneVideo(scene(cut, long))
    assert [numbers(video.read(n, ahead=True)) for n in range(7, 120)] == [[n - 7] for n in range(7, 120)]
    assert len(video._slots) == 1
    video.close()


def test_mix_levels_mute_solo_and_position(clips):
    long = clips[0]
    beep = P.Clip(long.id, 15, 60, 30)  # source second 1, so it beeps at 0.5 s on the timeline
    a1, a2 = P.Track("audio", "A1", (beep,)), P.Track("audio", "A2", (replace(beep, values={"gain": -6.0206}, id="b"),))

    def peak(*tracks):
        audio = SceneAudio(scene(tracks, long))
        data = audio.read(0, 60_000)[:, 0]
        audio.close()
        loud = np.flatnonzero(np.abs(data) > 0.05)
        return (round(float(np.abs(data).max()), 2), int(loud[0])) if len(loud) else (0, 0)
    one, at = peak(a1)
    assert 0.7 < one < 0.9 and abs(at - 24000) < 60
    assert abs(peak(a1, a2)[0] - one * 1.5) < 0.02
    assert abs(peak(replace(a1, muted=True), a2)[0] - one / 2) < 0.02
    assert abs(peak(a1, replace(a2, solo=True))[0] - one / 2) < 0.02
    assert peak(replace(a1, muted=True))[0] == 0


def test_missing_media_shows_a_placeholder_or_raises(clips):
    gone = replace(clips[0], path="C:/gone/clip.mp4", id="gone")
    tracks, _ = T.insert(P.default_tracks(), gone, 0, R)
    video, audio = SceneVideo(scene(tracks, gone)), SceneAudio(scene(tracks, gone))
    assert all([x.picture for x in video.read(n).layers] == [OFFLINE] for n in (0, 1)) and "clip.mp4" in video.problem
    assert not audio.read(0, 100).any() and audio.problem == video.problem == "clip.mp4 is missing. Right-click it in the media list and choose Locate file."
    video.update(scene(tracks, replace(clips[0], id="gone")))  # relinked
    assert numbers(video.read(5)) == [5]
    video.close()
    strict = SceneVideo(scene(tracks, gone, strict=True))
    with pytest.raises(Exception):
        strict.read(0)
    strict.close()


def test_sound_shorter_than_its_clip(tmp_path):
    ffmpeg("-f", "lavfi", "-i", "sine=d=1", tmp_path / "s.wav")
    item = probe(str(tmp_path / "s.wav"))
    audio = SceneAudio(scene((P.Track("audio", "A1", (P.Clip(item.id, 0, 90),)),), item))
    data = audio.read(0, 144_000)
    assert len(data) == 144_000 and np.abs(data[:47_000]).max() > 0.1 and not data[48_100:].any()
    audio.close()


# --- speed, reverse, freeze and transitions with real files ------------------------------------------------------------

def test_speed_reverse_and_ramp_show_the_right_frames(clips):
    long = clips[0]
    ramp = (Key(0, 50.0), Key(40, 300.0), Key(80, -200.0))
    for values, offset in (({"speed": 200.0}, 20), ({"speed": -100.0}, 250), ({"speed": -300.0}, 290), ({"speed": 40.0}, 5),
                           ({"speed": 0.0}, 77), ({"speed": ramp}, 30)):
        clip = P.Clip(long.id, 0, 90, offset, values=values)
        video = SceneVideo(scene((P.Track("video", "V1", (clip,)),), long))
        seen = [numbers(video.read(n, ahead=True))[0] for n in range(90)]
        assert seen == [T.source_frame(clip, n, 300) for n in range(90)]
        assert len(video._slots) == 1
        video.close()
    assert seen[0] == 30 and max(seen) > 80


def test_transition_reads_both_clips(clips):
    long = clips[0]
    a, b = P.Clip(long.id, 0, 50, 0), P.Clip(long.id, 50, 50, 5, intro=P.Transition("wipe", 20))
    video = SceneVideo(scene((P.Track("video", "V1", (a, b)),), long))
    seen = [(numbers(f), f.layers[0].passage and f.layers[0].passage.kind) for f in (video.read(n, ahead=True) for n in range(100))]
    assert seen[39] == ([39], None) and seen[40] == ([40, 0], "wipe") and seen[59] == ([59, 14], "wipe")
    assert seen[60] == ([15], None)
    assert numbers(video.read(42)) == [42, 0]  # nothing before the start of the file: its first frame holds
    video.close()


def beeps(data):
    loud = np.abs(data[:, 0]) > 0.2
    return [int(i) for i in np.flatnonzero(loud) if not loud[max(0, i - 3000):i].any()]


def test_sound_follows_speed(clips):
    long = clips[0]  # a 50 ms beep at each whole second

    def mix(block=2400, **more):
        audio = SceneAudio(scene((P.Track("audio", "A1", (P.Clip(long.id, 0, more.pop("length", 120), **more),)),), long))
        data = np.concatenate([audio.read(at, block) for at in range(0, 192_000 // block * block, block)])
        audio.close()
        return data
    fast = mix(offset=15, values={"speed": 200.0})
    assert all(abs(b - e) < 60 for b, e in zip(beeps(fast), (12000, 36000, 60000, 84000), strict=False))
    spectrum = np.abs(np.fft.rfft(fast[12100:12900, 0]))
    assert abs(spectrum.argmax() * 60 - 2000) <= 60  # an octave up
    back = mix(offset=75, values={"speed": -100.0})  # from 2.5 s down to the start, then silence
    assert all(abs(b - e) < 60 for b, e in zip(beeps(back), (21_600, 69_600, 117_600), strict=True))
    assert not mix(values={"speed": 0.0}).any()
    # How much is asked for at a time must not matter.
    ramp = (Key(0, 60.0), Key(60, 250.0), Key(119, -80.0))
    for values in ({"speed": 130.0}, {"speed": -70.0}, {"speed": ramp}):
        a, b = mix(2400, offset=90, values=values), mix(1000, offset=90, values=values)
        assert np.abs(a).max() > 0.5 and np.abs(a - b).max() < 1e-3


def test_volume_keys_and_fades(tmp_path):
    ffmpeg("-f", "lavfi", "-i", "aevalsrc=0.5:s=48000:d=10", tmp_path / "dc.wav")  # a constant level shows gain directly
    item = probe(str(tmp_path / "dc.wav"))

    def mix(*clips):
        audio = SceneAudio(scene((P.Track("audio", "A1", clips),), item))
        data = np.concatenate([audio.read(at, 1600) for at in range(0, 160_000, 1600)])[:, 0]
        audio.close()
        return data
    level = mix(P.Clip(item.id, 0, 90, values={"gain": (Key(30, 0.0), Key(60, -20.0))}))
    assert abs(level[40_000] - 0.5) < 1e-3 and abs(level[72_000] - 0.158) < 2e-3 and abs(level[120_000] - 0.05) < 1e-3
    fade = P.Transition("fade", 30)
    level = mix(P.Clip(item.id, 0, 90, intro=fade, outro=fade))
    assert level[0] < 0.001 and abs(level[24_000] - 0.3536) < 1e-3 and abs(level[70_000] - 0.5) < 1e-3
    assert abs(level[120_000] - 0.3536) < 1e-3 and level[143_990] < 0.001 and not level[144_000:].any()
    level = mix(P.Clip(item.id, 0, 45, 60), P.Clip(item.id, 45, 45, 60, intro=fade))
    assert abs(level[72_000] - 0.7071) < 1e-3 and abs(level[47_000] - 0.5) < 1e-3 and abs(level[97_000] - 0.5) < 1e-3
