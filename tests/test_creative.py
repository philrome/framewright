"""Blend modes, changed voices, stickers, reframing and stock media."""
import colorsys
import json
from dataclasses import replace
from fractions import Fraction

import cv2
import numpy as np
import pytest
from conftest import ffmpeg
from PySide6.QtCore import QPointF
from PySide6.QtWidgets import QComboBox
from test_render import H, W, ctx, draw, flat, layer  # noqa: F401
from test_tools import editor, find, go, media, wait, window  # noqa: F401
from test_watch import film

from framewright.core import animation as A
from framewright.core import project as P
from framewright.media import watch
from framewright.media.probe import probe
from framewright.render import effects as E
from framewright.render import layout as L
from framewright.render import reframe as F
from framewright.render import sound as S
from framewright.render import stickers as K
from framewright.render.renderer import BLEND, FORMULAS, Renderer
from framewright.render.scene import Frame, Passage, Scene, SceneAudio, SceneVideo, clip_values

R = Fraction(30)
BELOW, ABOVE = (200, 90, 40), (60, 150, 220)


def lum(c):
    return 0.3 * c[0] + 0.59 * c[1] + 0.11 * c[2]


# Written out per channel, apart from the shader's own version.
EXPECTED = {
    "darken": min, "lighten": max, "linear_burn": lambda a, b: max(0, a + b - 1), "burn": lambda a, b: 1 - min(1, (1 - a) / b),
    "dodge": lambda a, b: min(1, a / (1 - b)), "overlay": lambda a, b: 2 * a * b if a < .5 else 1 - 2 * (1 - a) * (1 - b),
    "hard": lambda a, b: 2 * a * b if b < .5 else 1 - 2 * (1 - a) * (1 - b),
    "soft": lambda a, b: a - (1 - 2 * b) * a * (1 - a) if b < .5 else a + (2 * b - 1) * ((((16 * a - 12) * a + 4) * a if a < .25 else a ** .5) - a),
    "difference": lambda a, b: abs(a - b), "exclusion": lambda a, b: a + b - 2 * a * b, "subtract": lambda a, b: max(0, a - b),
    "divide": lambda a, b: min(1, a / b), "vivid": lambda a, b: 1 - min(1, (1 - a) / (2 * b)) if b < .5 else min(1, a / (2 - 2 * b)),
}


def test_blend_modes(draw):  # noqa: F811
    assert set(E.BLENDS) == set(BLEND) | set(FORMULAS)
    below, above = flat(BELOW), flat(ABOVE)
    a, b = (np.array(c) / 255 for c in (BELOW, ABOVE))
    for blend in FORMULAS:
        got = draw(layer(below), layer(above, blend=blend))[90, 160] / 255
        if blend in EXPECTED:
            assert got == pytest.approx([max(0, min(1, EXPECTED[blend](x, y))) for x, y in zip(a, b)], abs=0.012), blend
        else:  # parts of the colour
            assert lum(got) == pytest.approx(lum(b if blend == "luminosity" else a), abs=0.012), blend
            if blend == "colour":
                assert colorsys.rgb_to_hsv(*got)[0] == pytest.approx(colorsys.rgb_to_hsv(*b)[0], abs=0.02)
        half = draw(layer(below), layer(above, blend=blend, opacity=50.0))[90, 160] / 255
        assert half == pytest.approx((got + a) / 2, abs=0.012), blend
        small = draw(layer(below), layer(above, blend=blend, scale=50.0))
        assert np.abs(small[5, 5] - BELOW).max() <= 1 and np.abs(small[90, 160] / 255 - got).max() < 0.012  # only where the layer is
        assert (np.abs(draw(layer(below), layer(above, blend=blend), flip=False)[90, 160] / 255 - got) < 0.012).all()


def test_blend_modes_inside_other_things(draw):  # noqa: F811
    below, above = flat(BELOW), flat(ABOVE)
    expected = draw(layer(below), layer(above, blend="difference"))[90, 160]
    inside = layer(Frame(W, H, [layer(below), layer(above, blend="difference")]))
    assert np.abs(draw(inside)[90, 160] - expected).max() <= 2
    over = layer(None)
    over.adjust = True
    assert np.abs(draw(layer(below), layer(above, blend="difference"), over)[90, 160] - expected).max() <= 2
    passage = Passage("dissolve", 1.0, 0, {})
    assert np.abs(draw(layer(below), layer(above, blend="difference", passage=passage))[90, 160] - expected).max() <= 2
    quarter = draw(layer(below), layer(above, blend="difference", left=50.0), layer(flat((0, 200, 0)), scale=20.0))
    assert tuple(quarter[90, 160]) == (0, 200, 0) and np.abs(quarter[90, 20] - BELOW).max() <= 1  # what is above is drawn as usual


# --- voices ----------------------------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def spoken(tmp_path_factory):
    """Something like a voice: a tone of 150 Hz with overtones, in bursts."""
    path = tmp_path_factory.mktemp("voice") / "voice.wav"
    parts = "+".join(f"{0.25 / k}*sin(2*PI*{150 * k}*t)" for k in range(1, 12))
    ffmpeg("-f", "lavfi", "-i", f"aevalsrc='({parts})*(0.3+0.7*gt(sin(2*PI*1.5*t),0))':s=48000:d=6", path)
    return probe(str(path))


def heard(item, at=48000, count=48000, rate=R, **changes):
    c = P.Clip(item.id, 0, 180, **changes)
    audio = SceneAudio(Scene.of_project(P.Project(tracks=(P.Track("audio", "A1", (c,)),), media=[item], rate=rate), strict=True))
    result = np.concatenate([audio.read(at + i, 1600) for i in range(0, count, 1600)])
    audio.close()
    return result


def pitch(data):
    spectrum = np.abs(np.fft.rfft(data[:, 0] * np.hanning(len(data))))
    together = np.fft.irfft(spectrum ** 2)
    return 48000 / (np.argmax(together[60:1200]) + 60)


def test_changed_voices(spoken):
    plain = heard(spoken)
    assert pitch(plain) == pytest.approx(150, rel=0.02)
    for name, (_, semitones, _) in S.VOICES.items():
        loud = heard(spoken, voice=name)
        assert np.isfinite(loud).all() and np.abs(loud - plain).mean() > 0.005, name
        assert 0.25 < np.sqrt((loud ** 2).mean() / (plain ** 2).mean()) < 4, name  # about as loud
        late = heard(spoken, at=48000 + 1600 * 10, count=16000, voice=name)  # the same wherever playback starts
        if not semitones:
            assert np.abs(late - loud[16000:32000]).max() < 0.02, name
    assert pitch(heard(spoken, voice="chipmunk")) == pytest.approx(150 * 2 ** (9 / 12), rel=0.03)
    assert pitch(heard(spoken, voice="deep")) == pytest.approx(150 * 2 ** (-4 / 12), rel=0.03)
    assert pitch(heard(spoken, voice="robot")) == pytest.approx(93.75, rel=0.02)
    both = heard(spoken, voice="chipmunk", values={"pitch": -9.0})
    assert pitch(both) == pytest.approx(150, rel=0.03)
    assert (heard(spoken, voice="unknown") == plain).all()  # from a newer version


def test_a_voice_and_a_blend_mode_are_saved(spoken):
    c = P.Clip(spoken.id, 0, 30, voice="robot", blend="soft")
    project = P.Project(media=[spoken], tracks=(P.Track("audio", "A1", (c,)),))
    assert P.from_dict(P.to_dict(project)).tracks[0].clips[0] == c
    with pytest.raises(P.ProjectError):
        P.from_dict(P.to_dict(replace(project, tracks=(P.Track("audio", "A1", (replace(c, voice=3),)),))))


# --- stickers --------------------------------------------------------------------------------------------------------

def stage(*clips, width=W, height=H, media=(), **more):
    """A project with each clip on its own track, the first one at the bottom."""
    tracks = tuple(P.Track("video", f"V{i}", (c,)) for i, c in enumerate(clips))[::-1]
    return P.Project(tracks=tracks, media=list(media), width=width, height=height, rate=R, **more)


@pytest.fixture(scope="module")
def shot(ctx, app):  # noqa: F811
    renderer = Renderer(ctx)

    def go(project, n=0):
        with ctx:  # a window may have taken over
            video = SceneVideo(Scene.of_project(project, strict=True))
            w, h = project.width, project.height
            target = ctx.framebuffer([ctx.texture((w, h), 4)])
            renderer.upload(video.read(n))
            renderer.draw(target, w, h, flip=False)
            video.close()
            return np.frombuffer(target.read(components=3, alignment=1), np.uint8).reshape(h, w, 3).astype(int)
    return go


def test_every_sticker_is_there_and_in_colour(app):
    seen, grey = {}, 0
    for name in K.SHAPES | {n: 0 for n in K.STICKERS if n.startswith("emoji_")}:
        image = K._draw(name, "#ff0000", 64)
        data = np.frombuffer(image.constBits(), np.uint8).reshape(64, 64, 4)
        solid = data[data[..., 3] > 200].astype(int)
        assert len(solid) > 150 or name == "marker" and data[32, 32, 3] > 150, name
        assert not data[0].any() and not data[:, 0].any() and not data[-1].any() and not data[:, -1].any(), name  # nothing is cut off
        grey += np.ptp(solid[:, :3], axis=1).max(initial=0) < 60
        seen.setdefault(data.tobytes(), []).append(name)
    assert grey < 25  # a ball, a skull and such. All of them, if Windows drew its emoji without colour
    assert not [names for names in seen.values() if len(names) > 1]


def test_moving_stickers(app):
    for name, (_, _, length, again, _) in K.MOVING.items():
        looks = []
        for i in range(24):
            image = K._draw(name, "#ff0000", 64, i / 23 if not again else i / 24)
            data = np.frombuffer(image.constBits(), np.uint8).reshape(64, 64, 4).astype(int)
            assert not data[0, :, 3].any() and not data[-1, :, 3].any() and not data[:, 0, 3].any() and not data[:, -1, 3].any(), (name, i)  # not cut off
            looks.append(data)
        assert len({d.tobytes() for d in looks}) >= 2, name
        assert max((d[..., 3] > 200).sum() for d in looks) > 150, name
        if again:  # it starts again without a jump
            steps = [np.abs(a - b).mean() for a, b in zip(looks, looks[1:])]
            assert np.abs(looks[-1] - looks[0]).mean() <= max(steps) * 1.5 + 1, name
    assert K.moment("m_heart", 1.25) == pytest.approx(0.25) and K.moment("m_check", 50) == 1


def test_moving_sticker_on_the_timeline(shot):
    bar = stage(replace(K.sticker_clip("m_check", 0, 60), values={"color": (0.0, 1.0, 0.0)}))
    green = [(shot(bar, n)[..., 1] > 150).sum() for n in (0, 8, 17, 18, 50)]
    assert green[0] == 0 < green[1] < green[2] and green[3] == green[4] > 100  # drawn, and then it stays


def test_sticker_in_the_picture(shot):
    play = K.sticker_clip("play", 0, 30)
    side = round(H * K.SHARE)
    picture = shot(stage(play))
    assert tuple(picture[H // 2 - side // 4, W // 2 - side // 4]) == (255, 59, 78) and picture[H // 2, W // 2].min() > 250
    rows, columns = np.nonzero(picture.max(axis=2) > 128)
    assert abs(np.ptp(rows) - side * 91 / 108) < 3 and abs(rows.mean() - H / 2) < 2 and abs(columns.mean() - W / 2) < 2
    blue = shot(stage(replace(play, values={"color": (0.0, 0.0, 1.0), "scale": 200.0, "x": 40.0})))
    assert tuple(blue[H // 2 - side // 2, W // 2 + 40 - side // 2]) == (0, 0, 255)
    video = SceneVideo(Scene.of_project(stage(replace(play, values={"scale": 300.0}))))
    first, again = (video.read(n).layers[0].picture for n in (0, 1))
    assert first is again and first.width == 3 * side or abs(first.width - 3 * side) < 4  # sharp when enlarged, and drawn once
    video.close()
    unknown = shot(stage(K.sticker_clip("from_the_future", 0, 30)))
    assert not unknown.any()


# --- another shape ---------------------------------------------------------------------------------------------------

def picture_item(path, w=1280, h=720):
    """Every spot has its own colour: red across, green down."""
    x, y = np.meshgrid(np.linspace(0, 255, w), np.linspace(0, 255, h))
    cv2.imwrite(str(path), np.dstack([np.full_like(x, 128), y, x]).astype(np.uint8))
    return probe(str(path))


def spots(project, clip, n=0):
    """Where the corners of a clip are in the frame."""
    scene = Scene.of_project(project)
    size = scene.size(clip, n)
    place = L.placement(clip_values(clip, n), size, project.width, project.height)
    if move := scene.follow(clip, clip.start + n):
        place = place * L.followed({"follow": move})
    box = place.mapRect(L.crop_box(clip_values(clip, n), size))
    return box.left(), box.top(), box.right(), box.bottom()


def again(project, size, mode="middle", centres=None):
    return replace(project, **F.reframed(project, size, mode, centres or {}))


def test_frame_sizes():
    assert [F.frame_size(s, 1920, 1080) for s in F.SHAPES] == [(1080, 1920), (1080, 1350), (1080, 1080), (1440, 1080), (1920, 1080), (2520, 1080)]
    assert F.frame_size("16:9", 1080, 1920) == (1920, 1080)
    assert F.frame_size("21:9", 7680, 4320)[0] == 8192


def test_what_fills_the_frame_fills_the_new_one(shot, tmp_path):
    item = picture_item(tmp_path / "p.png")
    plain = P.Clip(item.id, 0, 30)
    before = stage(plain, media=[item])
    tall = again(before, (180, 320))
    picture = shot(tall)
    assert tuple(picture[160, 90][:2]) == pytest.approx((127, 127), abs=3) and picture[..., 2].min() > 120  # no empty edges
    assert picture[2, 90][1] < 6 and picture[-2, 90][1] > 249 and picture[160, 1][0] == pytest.approx(255 * (0.5 - 0.5 * 81 / 256), abs=4)
    whole = shot(again(before, (180, 320), "all"))
    assert not whole[2].any() and whole[160, 1][0] < 6 and whole[160, -2][0] > 249
    zoomed = replace(before, tracks=stage(replace(plain, values={"scale": 200.0, "x": 160.0, "left": 0.0}), media=[item]).tracks)
    now = again(zoomed, (180, 320))
    # What was in the middle still is: here a quarter from the left
    assert shot(now)[160, 90][0] == pytest.approx(shot(zoomed)[90, 160][0], abs=3)
    back = again(tall, (W, H))
    assert np.abs(shot(back).astype(int) - shot(before)).max() <= 2


def test_moving_turned_cropped_and_inside_out(shot, tmp_path):
    item = picture_item(tmp_path / "p.png")
    push = {"scale": (A.Key(0, 100.0), A.Key(29, 200.0)), "x": (A.Key(0, 0.0), A.Key(29, 100.0))}
    moving = stage(P.Clip(item.id, 0, 30, values=push), media=[item])
    tall = again(moving, (180, 320))
    for n in (0, 15, 29):
        assert shot(tall, n)[160, 90][0] == pytest.approx(shot(moving, n)[90, 160][0], abs=4)
        assert shot(tall, n)[..., 2].min() > 120
    cropped = stage(P.Clip(item.id, 0, 30, values={"left": 50.0, "scale": 200.0, "x": -160.0}), media=[item])
    left, top, right, bottom = spots(again(cropped, (180, 320)), again(cropped, (180, 320)).tracks[0].clips[0])
    assert left <= 0.1 and top <= 0.1 and right >= 179.9 and bottom >= 319.9
    inner = P.Sequence("Inside", (P.Track("video", "V1", (P.Clip(item.id, 0, 30),)),), id="s")
    nested = replace(stage(P.Clip("s", 0, 30, role="sequence"), media=[item]), sequences=(inner,))
    picture = shot(again(nested, (180, 320)))
    assert picture[..., 2].min() > 120 and picture[2, 90][1] < 6 and picture[-2, 90][1] > 249
    adjust = stage(P.Clip("", 0, 30, role="adjust"))
    assert again(adjust, (180, 320)).tracks == adjust.tracks


def test_small_things_keep_their_place(tmp_path):
    item = picture_item(tmp_path / "p.png")
    corner = P.Clip(item.id, 0, 30, values={"scale": 25.0, "x": 100.0, "y": -50.0})
    sticker = replace(K.sticker_clip("star", 0, 30), values={"x": -80.0, "color": (1.0, 0.0, 0.0)})
    before = stage(corner, sticker, media=[item])
    after = again(before, (180, 320))
    a, b = spots(before, corner), spots(after, next(c for t in after.tracks for c in t.clips if c.id == corner.id))
    assert b[2] - b[0] == pytest.approx(a[2] - a[0], abs=0.5) and b[3] - b[1] == pytest.approx(a[3] - a[1], abs=0.5)
    assert (b[0] + b[2]) / 2 / 180 == pytest.approx((a[0] + a[2]) / 2 / W) and (b[1] + b[3]) / 2 / 320 == pytest.approx((a[1] + a[3]) / 2 / H)
    star = next(c for t in after.tracks for c in t.clips if c.role == "sticker")
    assert star.values["x"] == pytest.approx(-45)
    from framewright.render.text import preset_clip, text_size
    title = preset_clip("title", 0, 30, W, H)
    title = replace(title, text=replace(title.text, content="A rather long title"))
    tall = again(stage(title), (180, 320)).tracks[0].clips[0]
    assert text_size(tall, 0, 180)[0] * tall.values.get("scale", 100.0) / 100 <= 0.951 * 180


def test_what_follows_a_tracker_stays_on_it(tmp_path):
    item = picture_item(tmp_path / "p.png")
    corners = tuple(A.Key(n, tuple(v for x, y in ((.4, .4), (.5, .4), (.5, .5), (.4, .5)) for v in (x + n * 0.004, y))) for n in (0, 29))
    tracker = P.Tracker("Thing", "box", {"corners": corners}, id="t")
    main = P.Clip(item.id, 0, 30, trackers=(tracker,))
    scene = Scene.of_project(stage(main, media=[item]))
    spot = scene.tracked("t", 10)
    note = replace(K.sticker_clip("arrow", 0, 30), follow=P.Follow("t", spot, "move"), values={"x": (spot[0] - .5) * W, "y": (spot[1] - .5) * H})
    before = stage(main, note, media=[item])

    def gap(project, n):
        clip = next(c for t in project.tracks for c in t.clips if c.role)
        box, at = spots(project, clip, n), Scene.of_project(project).tracked("t", n)
        return (box[0] + box[2]) / 2 - sum(at[0::2]) / 4 * project.width, (box[1] + box[3]) / 2 - sum(at[1::2]) / 4 * project.height
    old = [gap(before, n) for n in (0, 10, 29)]
    new = [gap(again(before, (180, 320)), n) for n in (0, 10, 29)]
    assert np.ptp(old, axis=0).max() < 0.5 and np.ptp(new, axis=0).max() < 0.5


# --- finding what matters --------------------------------------------------------------------------------------------

def ball(centres, w=640, h=360, pan=0.0):
    """A grey, textured place with a red ball at these places, from 0 to 1."""
    rough = np.random.default_rng(4).integers(90, 150, (h // 10, w // 5), np.uint8)
    wall = cv2.resize(rough, (2 * w, h), interpolation=cv2.INTER_CUBIC)
    for i, c in enumerate(centres):
        image = np.repeat(wall[:, round(i * pan):round(i * pan) + w, None], 3, axis=2).copy()
        cv2.circle(image, (round(c * w), h // 2), 40, (210, 40, 30), -1)
        yield image


def find_in(item, share=0.32, **more):
    clip = P.Clip(item.id, 0, item.frames, **more)
    return watch.subject(item, R, clip, True, share, (0.0, 0.0, 1.0, 1.0), __import__("threading").Event())


def test_the_frame_follows_what_moves(tmp_path):
    path = np.concatenate([np.full(30, 0.2), np.linspace(0.2, 0.8, 60), np.full(30, 0.8)])
    for pan in (0.0, 3.0):  # also when the camera turns
        centres = find_in(film(tmp_path / f"{pan}.mp4", list(ball(path, pan=pan))))
        got = np.interp(np.arange(120), list(centres), list(centres.values()))
        assert np.abs(got - path).max() < 0.16 - 0.06, pan  # always whole in view
        assert len(centres) < 14 and np.abs(np.diff(got)).max() < 0.03


def test_the_frame_stands_still_or_jumps_with_a_cut(tmp_path):
    still = find_in(film(tmp_path / "still.mp4", list(ball(0.7 + 0.02 * np.sin(np.arange(60) / 5)))))
    assert list(still) == [0] and still[0] == pytest.approx(0.7, abs=0.05)
    a, b = list(ball([0.25] * 40)), [255 - p for p in ball([0.75] * 40)]
    cut = find_in(film(tmp_path / "cut.mp4", a + b))
    got = np.interp(np.arange(80), list(cut), list(cut.values()))
    assert np.abs(got[:40] - 0.25).max() < 0.06 and np.abs(got[40:] - 0.75).max() < 0.06
    image = next(ball([0.75]))
    cv2.imwrite(str(tmp_path / "one.png"), image[..., ::-1])
    one = probe(str(tmp_path / "one.png"))
    assert find_in(replace(one, frames=30))[0] == pytest.approx(0.75, abs=0.06)
    blank = film(tmp_path / "blank.mp4", [np.full((360, 640, 3), 90, np.uint8)] * 20)
    assert find_in(blank) == {0: pytest.approx(0.5, abs=0.02)}


def test_faces_come_first(tmp_path, monkeypatch):
    noise = np.random.default_rng(1).integers(0, 255, (360, 640, 3), np.uint8)
    assert watch._Faces().find(noise) == [] == watch._Faces().find(np.zeros((200, 300, 3), np.uint8))  # the model is there and runs
    item = film(tmp_path / "ball.mp4", list(ball([0.25] * 20 + [0.3] * 20)))
    sizes = []

    def faces(size):
        def find(self, picture):
            sizes.append(picture.shape[:2])
            h, w = picture.shape[:2]
            return [(0.8 * w - size * h / 2, 0.3 * h, size * h, size * h)]
        return find
    monkeypatch.setattr(watch._Faces, "find", faces(0.3))
    assert list(find_in(item).values()) == [pytest.approx(0.8, abs=0.05)]
    assert set(sizes) == {(360, 640)}
    cropped = watch.subject(item, R, P.Clip(item.id, 0, 40), True, 0.5, (0.5, 0.0, 1.0, 1.0), __import__("threading").Event())
    assert sizes[-1] == (360, 320) and list(cropped.values())[0] == pytest.approx(0.75, abs=0.06)  # as far as the edge allows
    monkeypatch.setattr(watch._Faces, "find", faces(0.02))  # someone far away
    assert np.mean(list(find_in(item).values())) < 0.4


# --- in the window, last because it takes the graphics over ------------------------------------------------------------

def test_stickers_are_saved_and_added_in_the_window(editor):  # noqa: F811
    w = editor
    clip = K.sticker_clip("heart", 0, 30)
    assert P.from_dict(json.loads(json.dumps(P.to_dict(stage(clip))))).tracks[0].clips == (clip,)
    w.library.tabs["Stickers"].click()
    go(w, 10)
    w.stickers.chosen.emit("sticker emoji_1f600")
    w.stickers.chosen.emit("sticker star")
    added = [c for t in w.project.tracks for c in t.clips if c.role == "sticker"]
    assert {c.sticker for c in added} == {"emoji_1f600", "star"} and {c.start for c in added} == {10}
    star = next(c for c in added if c.sticker == "star")
    w.timeline.select({star.id})
    assert w.details.widget() and star.values["color"][0] == 1.0
    wait(lambda: len([x for x in w.viewer.preview._picture.layers if x.picture]) >= 3)
    w.viewer.preview.grab()
    assert not w.warnings


def test_choosing_a_blend_mode_and_a_voice_in_the_window(editor):  # noqa: F811
    w = editor

    def now(i):
        return next(c for t in w.project.tracks for c in t.clips if c.id == i)
    for kind, label, value, field in (("video", "Blend", "difference", "blend"), ("audio", "Voice", "robot", "voice")):
        first = next(c for t in w.project.tracks if t.kind == kind for c in t.clips)
        w.timeline.select({first.id})
        box = next(b for b in w.details.widget().findChildren(QComboBox) if b.findData(value) >= 0)
        box.setCurrentIndex(box.findData(value))
        box.activated.emit(box.currentIndex())
        assert getattr(now(first.id), field) == value
    assert not w.warnings


def test_changing_the_shape_in_the_window(editor, tmp_path, monkeypatch):  # noqa: F811
    w = editor
    item = film(tmp_path / "ball.mp4", list(ball(np.linspace(0.2, 0.8, 60))))
    w._commit("Test", media=[*w.project.media, item], tracks=(P.Track("video", "V1", (P.Clip(item.id, 0, 60),)),), width=1280, height=720)
    w.show_timeline()
    before = w.project.tracks

    def choose(dialog):
        assert dialog.shape.currentData() == "9:16" and dialog.result_.text() == "720 × 1280"
        dialog.mode.setCurrentIndex(dialog.mode.findData(mode))
        return True
    monkeypatch.setattr("framewright.ui.main_window.ReframeDialog.exec", choose)
    mode = "follow"
    w.viewer.shape.click()
    wait(lambda: not w._stop_task and w.project.width == 720)
    clip = w.project.tracks[0].clips[0]
    assert len(clip.values["x"]) > 1 and w.viewer.shape.text() == "9:16"
    wait(lambda: w.viewer.preview._picture.height == 1280)
    w.viewer.preview.grab()
    w._step_history(w.history.undo)
    assert (w.project.width, w.project.tracks, w.viewer.shape.text()) == (1280, before, "16:9")
    mode = "middle"
    w.reframe()
    assert w.project.width == 720 and not A.is_animated(w.project.tracks[0].clips[0].values.get("x", 0.0))
    assert not w.warnings


# --- blurred background ----------------------------------------------------------------------------------------------

def tall_photo(path):
    """Upright, red above blue."""
    picture = np.zeros((320, 180, 3), np.uint8)
    picture[:160], picture[160:] = (0, 0, 220), (220, 0, 0)
    cv2.imwrite(str(path), picture)
    return probe(str(path))


def test_blurred_background(shot, tmp_path):
    item = tall_photo(tmp_path / "tall.png")
    plain = P.Clip(item.id, 0, 30)
    bars, filled = (shot(stage(replace(plain, backdrop=b), media=[item])) for b in ("", "blur"))
    edge = int(W / 2 - H * 180 / 320 / 2)
    assert not bars[:, :edge - 2].any() and filled[:, :edge - 2].max(axis=2).min() > 60  # no dark edge anywhere
    assert np.abs(filled[:, edge + 2:W - edge - 2] - bars[:, edge + 2:W - edge - 2]).max() <= 2  # the picture itself is untouched
    assert filled[5, 10, 0] > 200 > 20 > filled[5, 10, 2] and 60 < filled[H // 2, 10, 0] < 170  # the same colours, and soft where they meet
    # It goes by what is left after cropping, and shares colours but not other effects.
    top = shot(stage(replace(plain, backdrop="blur", values={"bottom": 50.0}), media=[item]))
    assert top[..., 2].max() < 20 and top[..., 0].min() > 200
    grey = shot(stage(replace(plain, backdrop="blur", effects=(P.Effect("color", {"saturation": -100.0}),)), media=[item]))
    assert np.ptp(grey, axis=2).max() <= 3
    # A clip that fills the frame needs none, and what is not known is left out.
    for other in ("blur", "from a newer version"):
        wide = picture_item(tmp_path / "p.png")
        assert np.array_equal(*(shot(stage(P.Clip(wide.id, 0, 30, backdrop=b), media=[wide])) for b in ("", other)))


def test_background_goes_with_its_clip(shot, tmp_path):
    item = tall_photo(tmp_path / "tall.png")
    clip = P.Clip(item.id, 0, 30, backdrop="strong")
    below = P.Clip("", 0, 30, role="solid", values={"color": (0.0, 1.0, 0.0)})
    over = shot(stage(below, clip, media=[item]))
    assert over[..., 1].max() < 5  # it covers what is below
    half = shot(stage(below, replace(clip, values={"opacity": 50.0}), media=[item]))
    assert half[5, 10] == pytest.approx(over[5, 10] / 2 + (0, 127, 0), abs=3) and half[5, W // 2] == pytest.approx(over[5, W // 2] / 2 + (0, 127, 0), abs=3)
    gone = stage(replace(clip, intro=P.Transition("fade", 10)), media=[item])
    assert shot(gone, 1)[5, 10, 0] < shot(gone, 8)[5, 10, 0] - 60
    kept = P.from_dict(json.loads(json.dumps(P.to_dict(stage(clip, media=[item])))))
    assert kept.tracks[0].clips[0].backdrop == "strong"


def test_reshape_with_a_blurred_background(shot, tmp_path):
    item = picture_item(tmp_path / "p.png")
    before = stage(P.Clip(item.id, 0, 30), K.sticker_clip("star", 0, 30), media=[item])
    tall = again(before, (180, 320), "blur")
    found = {c.role: c.backdrop for t in tall.tracks for c in t.clips}
    assert found == {"": "blur", "sticker": ""} and shot(tall)[5, 90].max() > 60
    bars = again(tall, (320, 320), "all")
    assert not any(c.backdrop for t in bars.tracks for c in t.clips)


def test_background_in_details(window, tmp_path):  # noqa: F811
    tall_photo(tmp_path / "tall.png")
    window.import_paths([tmp_path / "tall.png"])
    wait(lambda: window.project.media)
    window._append(window.project.media[:1])
    clip = next(c for t in window.project.tracks for c in t.clips)
    window.timeline.select({clip.id})
    box = find(window, "Around the picture", QComboBox)
    box.setCurrentIndex(box.findData("blur"))
    box.activated.emit(box.currentIndex())
    assert next(c for t in window.project.tracks for c in t.clips).backdrop == "blur"
    window.viewer.seek(clip.start)
    preview = window.viewer.preview
    wait(lambda: preview._picture and preview._picture.layers and isinstance(preview._picture.layers[0].picture, Frame))
    middle = QPointF(window.project.width / 2, window.project.height / 4)
    assert preview.color_at(clip.id, middle) == pytest.approx((220 / 255, 0, 0), abs=0.02)
    assert preview.color_at(clip.id, QPointF(40, 40)) == pytest.approx((0, 0, 0), abs=0.02)  # of the clip, not of its background
    window.undo_action.trigger()
    assert next(c for t in window.project.tracks for c in t.clips).backdrop == ""
