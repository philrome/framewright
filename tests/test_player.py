import time
from fractions import Fraction

import pytest
from PySide6.QtCore import QCoreApplication

from conftest import make_numbered, picture_number
from framewright.media.probe import probe
from framewright.playback import audio_output
from framewright.playback.player import Player
from framewright.render.scene import Scene


def run(seconds=10.0, until=lambda: False):
    end = time.perf_counter() + seconds
    while time.perf_counter() < end and not until():
        QCoreApplication.processEvents()
        time.sleep(0.001)


@pytest.fixture(params=["device", "no device"])
def player(app, request, monkeypatch):
    if request.param == "no device":
        def fail(**_):
            raise audio_output.sd.PortAudioError("none")
        monkeypatch.setattr(audio_output.sd, "OutputStream", fail)
    p = Player()
    p.output.volume = 0.0
    p.seen = []
    p.picture.connect(lambda pic: p.seen.append((time.perf_counter(), picture_number(pic.layers[0]), p.position)))
    yield p
    p.close()


@pytest.mark.parametrize("audio", [True, False])
def test_playback_is_smooth_synchronised_and_stops_on_the_last_frame(tmp_path, player, audio):
    player.open(Scene.of_media(probe(make_numbered(tmp_path / "a.mp4", 90, Fraction(30), audio=audio))))
    run(5, lambda: player.seen)
    player.seen.clear()
    began = time.perf_counter()
    player.play()
    run(8, lambda: not player.playing)
    took = time.perf_counter() - began
    run(1, lambda: player.seen[-1][1] == 89)
    assert 2.9 < took < 3.8
    numbers = [n for _, n, _ in player.seen]
    assert numbers == sorted(numbers) and numbers[-1] == 89 and player.position == 89
    assert len(set(numbers)) >= 85  # almost nothing dropped
    # Clock speed, measured in the middle where start-up cannot affect it.
    a = next(s for s in player.seen if s[1] >= 15)
    b = next(s for s in player.seen if s[1] >= 75)
    assert abs((b[0] - a[0]) - (b[1] - a[1]) / 30) < 0.08


def test_seek_step_pause_and_resume(tmp_path, player):
    player.open(Scene.of_media(probe(make_numbered(tmp_path / "a.mp4", 300, Fraction(30000, 1001), options={"g": "250"}, audio=True))))
    for target in (250, 10, 11, 10, 299, 0):
        player.seek(target)
        run(5, lambda: player.seen and player.seen[-1][1] == target)
        assert player.seen[-1][1] == target
    player.seek(100)
    player.play()
    run(0.8)
    player.seek(200)  # while playing
    run(0.5)
    player.pause()
    run(5, lambda: player.seen[-1][1] == player.position)
    assert 200 < player.position < 230 and player.seen[-1][1] == player.position


def test_fast_scrubbing_keeps_showing_pictures(tmp_path, player):
    player.open(Scene.of_media(probe(make_numbered(tmp_path / "a.mp4", 600, Fraction(30), options={"g": "250"}))))
    for target in range(0, 600, 4):
        player.seek(target)
        run(0.004)
    during = len(player.seen)
    run(5, lambda: player.seen[-1][1] == 596)
    assert player.seen[-1][1] == 596 and during > 75, during  # at least every other step of 150


def test_rapid_open_close_and_missing_file(tmp_path, player):
    item = probe(make_numbered(tmp_path / "a.mp4", 60, Fraction(30), audio=True))
    for _ in range(15):
        player.open(Scene.of_media(item))
        player.play()
        run(0.01)
    player.close()
    (tmp_path / "a.mp4").rename(tmp_path / "b.mp4")  # fails on Windows if a handle leaked
    errors = []
    player.failed.connect(errors.append)
    player.problem.connect(errors.append)
    player.open(Scene.of_media(item))
    player.play()
    run(5, lambda: len(errors) == 2)
    assert errors and not player.playing
