"""Finding faces in a clip, and hiding them."""
import threading
from dataclasses import replace
from fractions import Fraction

import numpy as np
import pytest
from PySide6.QtWidgets import QLabel, QMessageBox, QPushButton
from test_creative import shot, stage  # noqa: F401
from test_render import H, W, ctx  # noqa: F401
from test_tools import editor, find, wait, window  # noqa: F401
from test_watch import film

from framewright.core import animation as A
from framewright.core import project as P
from framewright.media import faces as F
from framewright.media import watch

R = Fraction(30)


def box(x, y=0.5, h=0.2, sure=0.9):
    return x, y, h * 0.4, h, sure


def test_the_same_face_is_followed():
    walk = {n: [box(0.2 + n * 0.005), box(0.8 - n * 0.005, 0.3)] for n in range(0, 60, 2)}
    a, b = F._link(walk, 30, 16 / 9)
    assert len(a) == len(b) == 30 and a[-1][1][0] > 0.4 > 0.2 < b[-1][1][0] < 0.6
    walk = {n: [] if 20 <= n < 40 else [box(0.5, sure=0.45 if n else 0.9)] for n in range(0, 60, 2)}
    assert len(F._link(walk, 30, 1)) == 1  # looked away for a moment, and unclear after the start
    assert len(F._link(walk, 10, 1)) == 1  # what comes back later has no clear look of its own, so it is not a face
    assert F._link({n: [box(0.5, sure=0.5)] for n in range(9)}, 9, 1) == []  # never clear
    assert F._link({n: [box(0.5)] if n == 4 else [] for n in range(9)}, 9, 1) == []  # there for one moment
    assert len(F._link({n: [box(0.1 if n % 2 else 0.9)] for n in range(8)}, 1, 1)) == 0  # jumps about


@pytest.fixture
def walker(tmp_path, monkeypatch):
    """A film in which a white square stands for a face. It walks to the right, and is there from frame 15 to 44."""
    def picture(n):
        p = np.full((180, 320, 3), 60, np.uint8)
        p[::2, ::2] = 90  # fine detail, which a blur takes away
        if 15 <= n < 45:
            x = 40 + (n - 15) * 5
            p[60:100, x:x + 32] = 255
            p[60:100:2, x:x + 32:2] = 120
        return p

    def scored(self, picture):
        near = np.argwhere(picture[..., 0].astype(int) > 150)
        if not len(near):
            return []
        (top, left), (bottom, right) = near.min(axis=0), near.max(axis=0)
        return [(float(left), float(top), float(right - left), float(bottom - top), 0.9)]
    monkeypatch.setattr(watch._Faces, "scored", scored)
    return film(tmp_path / "walk.mp4", [picture(n) for n in range(60)])


def test_a_face_is_hidden_while_it_is_there(walker, shot):  # noqa: F811
    clip = P.Clip(walker.id, 0, 60)
    found = F.find_faces(walker, R, clip, threading.Event())
    assert len(found) == 1
    first, end, boxes = found[0]
    assert first <= 15 - 8 and 45 + 8 <= end <= 56 and len(boxes) < 12  # few keys, as it walks in a straight line
    for style in F.STYLES:
        done = F.hidden(clip, found, style, 180)
        plain, now = stage(clip, media=[walker]), stage(done, media=[walker])
        for n in (16, 30, 43):
            x = 40 + (n - 15) * 5
            face = np.s_[64:96, x + 3:x + 29]
            assert np.ptp(shot(now, n)[face][..., 0], axis=0).mean() < 0.6 * np.ptp(shot(plain, n)[face][..., 0], axis=0).mean(), (style, n)
            assert np.abs(shot(now, n)[:30] - shot(plain, n)[:30]).max() <= 2  # nothing else changes
        for n in (1, 58):
            assert np.abs(shot(now, n) - shot(plain, n)).max() <= 2
    again = F.hidden(done, found, "gaussian_blur", 180)  # takes the place of what was there
    assert len(again.effects) == len(again.masks) == 1 and F.shown(again) == clip
    own = replace(clip, effects=(P.Effect("gaussian_blur", id="mine"),), masks=(P.Mask({"path": F._oval(.5, .5, .1, .1)}, target="mine"),))
    assert F.shown(F.hidden(own, found, "pixelate", 180)) == own  # what someone made stays


def test_stopping_and_speed(walker):
    stop = threading.Event()
    stop.set()
    assert F.find_faces(walker, R, P.Clip(walker.id, 0, 60), stop) == []
    back = P.Clip(walker.id, 0, 30, offset=60, values={"speed": -200.0})
    (_, _, boxes), = F.find_faces(walker, R, back, threading.Event())
    path = [b[0] for _, b in sorted(boxes.items())]
    assert path[0] > path[-1]  # backwards


def test_hide_faces_in_the_window(window, walker, monkeypatch):  # noqa: F811
    window._use(replace(P.Project(media=[walker], rate=R, width=W, height=H), tracks=(P.Track("video", "V1", (P.Clip(walker.id, 0, 60, id="c"),)), P.Track("audio", "A1"))), None)
    window.timeline.select({"c"})

    def clip():
        return window.project.tracks[0].clips[0]
    find(window, "Blur faces", QPushButton).click()
    wait(lambda: clip().effects)
    assert clip().effects[0].kind == "gaussian_blur" and [m.name for m in clip().masks] == ["Face 1"]
    assert any("1 found" in label.text() for label in window.details.widget().findChildren(QLabel))
    find(window, "Mosaic", QPushButton).click()
    wait(lambda: clip().effects[0].kind == "pixelate")
    assert len(clip().masks) == 1
    window.details.widget()._remove_item("masks", clip().masks[0].id, "Delete mask")
    assert not clip().effects and not clip().masks  # showing the only face does not blur everything
    for _ in range(3):
        window.undo_action.trigger()
    assert not clip().effects and not clip().masks
    said = []
    monkeypatch.setattr(QMessageBox, "information", lambda *a: said.append(a[1]))
    monkeypatch.setattr(watch._Faces, "scored", lambda *_: [])
    window.hide_faces("pixelate")
    wait(lambda: said)
    assert said == ["No faces found"] and not clip().effects
    window.hide_faces("pixelate")
    window._edit_clips(["c"], lambda c: replace(c, length=30), "Shorter")
    wait(lambda: len(said) == 2)
    assert said[1] == "Not all faces hidden"


def test_a_hidden_mask_costs_nothing_and_shows_the_picture():
    values = F.hidden(P.Clip("m", 0, 60), [(10, 20, {10: (0.5, 0.5, 0.1, 0.1)})], "pixelate", 1080).masks[0].values
    assert [A.value_at(values["opacity"], n) for n in (0, 9, 10, 19, 20, 59)] == [0, 0, 100, 100, 0, 0]
