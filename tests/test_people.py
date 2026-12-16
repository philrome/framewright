"""Taking the background away, and downloading the models for captions."""
import hashlib
import io
import json
import time
from dataclasses import replace
from fractions import Fraction

import cv2
import numpy as np
import pytest
from PySide6.QtWidgets import QCheckBox
from test_creative import shot, stage  # noqa: F401
from test_render import H, W, ctx  # noqa: F401
from test_tools import editor, find, window  # noqa: F401
from test_watch import film

from framewright.core import project as P
from framewright.media import cutout as C
from framewright.media import speech
from framewright.media.cutout import cut_out as real_cut_out
from framewright.media.decode import Picture
from framewright.media.online import OnlineError
from framewright.media.probe import probe
from framewright.render.scene import Scene, SceneVideo

R = Fraction(30)
GREEN = P.Clip("", 0, 30, role="solid", values={"color": (0.0, 1.0, 0.0)})


@pytest.fixture
def left_half(monkeypatch):
    """A stand-in for the model: people are always in the left half."""
    asked = []

    class People:
        def find(self, rgb):
            asked.append(rgb.shape)
            found = np.zeros(rgb.shape[:2], np.float32)
            found[:, :rgb.shape[1] // 2] = 1
            return found
    people = People()
    monkeypatch.setattr(C, "_people", lambda: people)
    return asked


def photo(path, color=(0, 0, 200), w=W, h=H):
    cv2.imwrite(str(path), np.full((h, w, 3), color, np.uint8))
    return probe(str(path))


def test_the_model_is_there_and_finds_nobody_in_a_plain_wall():
    plain = Picture([(320, 180, 4, bytes((120, 130, 140, 255)) * 320 * 180)], 320, 180)
    w, h, data = real_cut_out(plain).matte
    assert w % 32 == h % 32 == 0 and min(w, h) == 512 and len(data) == w * h
    assert np.frombuffer(data, np.uint8).mean() < 60


def test_every_kind_of_picture_is_understood():
    red = (81, 90, 240)  # BT.601 video levels
    planes = [(64, 64, 1, bytes([red[0]]) * 4096), (32, 32, 2, bytes(red[1:]) * 1024)]
    paired = C.small(Picture(planes, 64, 64, matrix="bt601"))
    apart = C.small(Picture([planes[0], (32, 32, 1, bytes([red[1]]) * 1024), (32, 32, 1, bytes([red[2]]) * 1024)], 64, 64, matrix="bt601"))
    rgba = C.small(Picture([(64, 64, 4, bytes((255, 0, 0, 255)) * 4096)], 64, 64))
    for got in (paired, apart, rgba):
        assert got.shape == (512, 512, 3) and got[200, 200] == pytest.approx((1, 0, 0), abs=0.02)
    ten = np.full((64, 64, 1), 502, np.uint16), np.full((32, 32, 2), 512, np.uint16)  # middle grey in 10 bits
    deep = C.small(Picture([(64, 64, 1, ten[0].tobytes()), (32, 32, 2, ten[1].tobytes())], 64, 64, matrix="bt709", deep=True, gain=65535 / 1023))
    assert deep[9, 9] == pytest.approx((0.5, 0.5, 0.5), abs=0.01)


def test_scraps_go_and_people_stay():
    found = np.zeros((200, 300), np.uint8)
    found[20:180, 20:120] = 255
    found[60:160, 200:240] = 250  # a second person
    found[5:20, 270:290] = 255  # a scrap, with a soft edge
    found[3:5, 268:292] = 20
    got = C._without_scraps(found)
    assert (got[:, :250] == found[:, :250]).all() and not got[:, 250:].any()
    assert not C._without_scraps(np.zeros((9, 9), np.uint8)).any()


def test_only_the_people_are_shown(shot, left_half, tmp_path):  # noqa: F811
    item = photo(tmp_path / "p.png")
    got = shot(stage(GREEN, P.Clip(item.id, 0, 30, cutout="people"), media=[item]))
    assert got[90, 40] == pytest.approx((200, 0, 0), abs=2) and got[90, 280] == pytest.approx((0, 255, 0), abs=2)
    plain = shot(stage(GREEN, P.Clip(item.id, 0, 30, cutout="something newer"), media=[item]))
    assert plain[90, 280] == pytest.approx((200, 0, 0), abs=2)
    # With a blurred background, it is what was behind them that is blurred.
    both = shot(stage(GREEN, P.Clip(item.id, 0, 30, cutout="people", backdrop="blur"), media=[item]))
    assert both[90, 280] == pytest.approx((200, 0, 0), abs=3)


def test_turned_footage(left_half):
    lying = Picture([(320, 180, 4, bytes((200, 0, 0, 255)) * 320 * 180)], 320, 180, rotation=90)
    w, h, data = real_cut_out(lying).matte
    assert left_half[-1][0] > left_half[-1][1] and w > h  # looked at upright, and kept as the file has it
    upright = np.rot90(np.frombuffer(data, np.uint8).reshape(h, w))
    assert upright[:, 10].all() and not upright[:, -10].any()


def test_a_picture_is_looked_at_once(left_half, tmp_path):
    item, clip = photo(tmp_path / "p.png"), film(tmp_path / "f.mp4", [np.full((180, 320, 3), n * 8, np.uint8) for n in range(10)])
    for media in (item, clip):
        left_half.clear()
        video = SceneVideo(Scene.of_project(stage(P.Clip(media.id, 0, 10, cutout="people"), media=[media]), strict=True))
        for n in (3, 3, 3):
            assert video.read(n).layers[0].picture.matte
        video.close()
        assert len(left_half) == 1


def test_when_the_graphics_card_gives_up():
    people = C._People()
    expected = people.find(np.full((64, 64, 3), 0.5, np.float32))

    class Broken:
        def run(self, *_):
            raise RuntimeError("device removed")
    people.session, people.fast = Broken(), True
    assert people.find(np.full((64, 64, 3), 0.5, np.float32)) == pytest.approx(expected, abs=0.02) and not people.fast


def test_remove_background_in_the_window(window, left_half, tmp_path):  # noqa: F811
    item = photo(tmp_path / "p.png")
    window._use(P.Project(media=[item], rate=R, width=W, height=H, tracks=(P.Track("video", "V1", (P.Clip(item.id, 0, 60, id="c"),)),)), None)
    window.timeline.select({"c"})

    def now():
        return window.project.tracks[0].clips[0].cutout
    find(window, "Keep only the people", QCheckBox).click()
    assert now() == "people"
    kept = P.from_dict(json.loads(json.dumps(P.to_dict(window.project))))
    assert kept.tracks[0].clips[0].cutout == "people"
    window.remove_background()
    assert now() == "" and not find(window, "Keep only the people", QCheckBox).isChecked()
    window.undo_action.trigger()
    assert now() == "people"


# --- models for speech -----------------------------------------------------------------------------------------------

def test_downloading_a_model(tmp_path, monkeypatch):
    big = bytes(range(256)) * 2000
    files = {part: b"{}" for part in speech.PARTS} | {"model.bin": big}
    asked = []

    def give(url):
        asked.append(url)
        return io.BytesIO(files[url.rsplit("/", 1)[1]])
    monkeypatch.setattr(speech, "open_address", give)
    monkeypatch.setitem(speech.MODELS, "base", replace(speech.MODELS["base"], size=len(big), check=hashlib.sha256(big).hexdigest()))
    moved = []
    assert not speech.have("base", tmp_path)
    speech.fetch("base", tmp_path, progress=moved.append)
    assert speech.have("base", tmp_path) and moved[-1] == 1 and (tmp_path / "base/model.bin").read_bytes() == big
    assert all(speech.MODELS["base"].version in url and url.startswith("https://") for url in asked)

    for wrong in (big[:-1], big + b"more", b"x" + big[1:], b""):  # cut short, too long, changed and empty
        files["model.bin"] = wrong
        with pytest.raises(OnlineError):
            speech.fetch("base", tmp_path / "other")
        assert not speech.have("base", tmp_path / "other") and not list((tmp_path / "other").iterdir())
    speech.fetch("base", tmp_path / "stopped", cancelled=lambda: True)
    assert not list((tmp_path / "stopped").iterdir())
    assert speech.megabytes("medium") == "1.5 GB" and speech.megabytes("small") == "486 MB"


def test_what_is_kept_does_not_take_long():
    start = time.perf_counter()
    C._without_scraps(np.full((512, 896), 255, np.uint8))
    assert time.perf_counter() - start < 0.2
