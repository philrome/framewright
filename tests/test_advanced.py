"""Phase 4 engine: titles, grading, sound effects, nested sequences, adjustment layers and links to trackers."""
import json
from dataclasses import replace
from fractions import Fraction

import av
import moderngl
import numpy as np
import pytest

from conftest import make_numbered, picture_number
from framewright.core import project as P
from framewright.core import timeline as T
from framewright.core.animation import Key
from framewright.media.probe import probe
from framewright.render import effects as E
from framewright.render import sound as S
from framewright.render import text as X
from framewright.render.grade import curve
from framewright.render.renderer import Renderer
from framewright.render.scene import Scene, SceneAudio, SceneVideo
from test_render import H, W, box, corners, draw, flat, layer  # noqa: F401 (fixtures)

R = Fraction(30)


@pytest.fixture(scope="module")
def ctx():
    return moderngl.create_standalone_context()


@pytest.fixture(scope="module")
def show(app, ctx):
    """Draw one moment of a project."""
    renderer = Renderer(ctx)

    def go(project, frame=0, width=None, height=None):
        width, height = width or project.width, height or project.height
        video = SceneVideo(Scene.of_project(project, strict=True))
        target = ctx.framebuffer([ctx.texture((width, height), 4)])
        renderer.upload(video.read(frame))
        renderer.draw(target, width, height, flip=False)
        assert renderer.problem == "" and ctx.error == "GL_NO_ERROR"
        video.close()
        return np.frombuffer(target.read(components=3, alignment=1), np.uint8).reshape(height, width, 3).astype(int)
    return go


def solid(color, start=0, length=60, **more):
    return P.Clip("", start, length, role="solid", values={"color": tuple(map(float, color)), **more.pop("values", {})}, **more)


def video_project(*rows, media=(), **more):
    """Rows from the top layer down."""
    tracks = tuple(P.Track("video", f"V{len(rows) - i}", tuple(r)) for i, r in enumerate(rows))
    return P.Project(width=W, height=H, tracks=tracks, media=list(media), **more)


# --- titles ----------------------------------------------------------------------------------------------------------

def words(content, start=0, length=60, **more):
    values = {"size": 60.0, **more.pop("style", {})}
    return P.Clip("", start, length, role="text", text=P.Text(content, values=values, **more.pop("text", {})), **more)


def ink(picture):
    """Bounds of everything that is not black: left, top, right, bottom."""
    rows, columns = np.nonzero(picture.max(axis=2) > 40)
    return columns.min(), rows.min(), columns.max(), rows.max()


def test_text_is_centred_styled_and_sharp(show):
    plain = words("HIH")
    a = ink(show(video_project([plain])))
    assert abs(a[0] + a[2] - W) <= 4 and abs(a[1] + a[3] - H) <= 14  # the middle of the line, so capitals sit a little high
    moved = ink(show(video_project([replace(plain, values={"x": 50.0, "y": -20.0})])))
    assert np.allclose(np.subtract(moved, a), (50, -20, 50, -20), atol=1)
    big = show(video_project([replace(plain, values={"scale": 200.0})]))
    assert abs((ink(big)[2] - ink(big)[0]) / (a[2] - a[0]) - 2) < 0.06
    edge = np.abs(np.diff(big[H // 2].max(axis=1)))
    assert (edge > 100).sum() >= 6  # drawn at the larger size, not blown up
    red = show(video_project([words("HIH", style={"color": (1.0, 0.0, 0.0), "stroke": 4.0, "stroke_color": (0.0, 1.0, 0.0)})]))
    assert (red[..., 0] > 200).any() and (red[..., 1] > 200).any() and red[..., 2].max() < 30
    boxed = show(video_project([words("HIH", style={"box": 100.0, "box_color": (0.0, 0.0, 1.0), "box_margin": 10.0, "box_radius": 0.0})]))
    assert ink(boxed)[0] < a[0] - 5 and (boxed[..., 2] > 240).mean() > 0.1


def test_text_wraps_and_aligns(app):
    def size(clip):
        return X.text_size(clip, 0, 1000)
    one, two = size(words("Hello there")), size(words("Hello there", style={"wrap": 20.0}))
    assert two[1] > one[1] * 1.7 and two[0] < one[0]
    assert size(words("Hello\nthere"))[1] == two[1]
    assert X.text_words(words("one two\nthree"), 1000) == ("one", "two", "three")
    long = X._layout("W" * 60, "Segoe UI", False, False, "left", 50.0, 0.0, 1.0, 300.0, "word")
    assert long.box.width() <= 300 and "".join(long.words) == "W" * 60
    assert size(words(""))[1] > 0  # an emptied title can still be found
    joined = X._layout("مرحبا ك", "Segoe UI", False, False, "left", 50.0, 0.0, 1.0, 900.0, "letter")
    assert len(joined.parts) == 1  # joined letters are not torn apart


def test_text_animation_and_spoken_words(show):
    clip = words("AA BB CC", text={"arrive": "type", "by": "word"}, style={"arrive_time": 1.0})
    widths = [(show(video_project([clip]), n).max(axis=(0, 2)) > 40).sum() for n in (0, 14, 29, 40)]
    assert widths[0] < widths[1] < widths[2] == widths[3]
    leaving = replace(clip, text=replace(clip.text, arrive="", leave="fade", by="all", values={"size": 60.0, "leave_time": 1.0}))
    assert show(video_project([leaving]), 59).max() < 60 < show(video_project([leaving]), 40).max()
    timed = words("AA BB CC", text={"spoken": "color", "words": ((0, 10), (20, 30), (40, 50))}, style={"word_color": (1.0, 0.0, 0.0)})
    def red_at(n):
        picture = show(video_project([timed]), n)
        return np.nonzero((picture[..., 0] > 200) & (picture[..., 1] < 60))[1].mean()
    assert red_at(5) < red_at(25) < red_at(55)
    half = T.split((P.Track("video", "V1", (timed,)),), 20)[0].clips[1]
    assert half.text.words == ((-20, -10), (0, 10), (20, 30))
    assert X.spoken_word(half.text, ("AA", "BB", "CC"), 0, 40) == 1
    still = words("same")
    video = SceneVideo(Scene.of_project(video_project([still])))
    assert video.read(3).layers[0].picture is video.read(4).layers[0].picture  # not drawn again
    video.close()


def test_every_style_and_movement_draws(show):
    for name in X.PRESETS:
        clip = X.preset_clip(name, 0, 90, W, H)
        picture = show(video_project([clip]), 60)
        left, top, right, bottom = ink(picture)
        assert left > 0 and right < W - 1 and bottom < H - 1, name
        assert P.Project().name_of(clip)
    for name in X.ANIMATIONS:
        clip = words("Go", text={"arrive": name, "leave": name, "by": "letter"})
        assert show(video_project([clip]), 5).max() > 0 or name == "type"


# --- clips the app draws, adjustment layers and sequences ------------------------------------------------------------

def test_adjustment_layer_changes_only_what_is_below(show):
    invert = P.Effect("invert")
    red, blue = solid((1, 0, 0)), solid((0, 0, 1), values={"scale": 50.0})
    adjust = P.Clip("", 0, 60, role="adjust", effects=(invert,))
    picture = show(video_project([blue], [adjust], [red]))
    assert tuple(picture[H // 2, W // 2]) == (0, 0, 255) and tuple(picture[5, 5]) == (0, 255, 255)
    masked = replace(adjust, masks=(P.Mask(box(0, 0, 160, 180)),), values={"opacity": 50.0})
    picture = show(video_project([masked], [red]))
    assert np.allclose(picture[90, 40], (128, 128, 128), atol=2) and tuple(picture[90, 280]) == (255, 0, 0)
    fading = replace(adjust, intro=P.Transition("dissolve", 60))
    assert abs(show(video_project([fading], [red]), 29)[90, 160, 0] - 128) < 8


def test_nested_sequence_draws_like_its_contents(show, tmp_path):
    movie = probe(make_numbered(tmp_path / "n.mp4", 60, R, audio=True))
    clips = [P.Clip(movie.id, 0, 30, 10, values={"scale": 50.0, "x": 60.0}), solid((0, 1, 0), 30, 20)]
    project = video_project([words("Hi", 5, 20)], clips, media=[movie])
    flat_ = {n: show(project, n) for n in (0, 10, 35)}
    tracks, sequence, new = T.nest(project.tracks, {c.id for t in project.tracks for c in t.clips}, "Intro")
    assert len(new) == 1 and sequence.tracks[1].clips[0].start == 0
    nested = replace(project, tracks=tracks, sequences=(sequence,))
    for n, expected in flat_.items():
        assert np.abs(show(nested, n) - expected).mean() < 2
    outer = next(c for t in tracks for c in t.clips)
    small = replace(nested, tracks=(P.Track("video", "V1", (replace(outer, values={"scale": 50.0}, effects=(P.Effect("invert"),)),)),))
    picture = show(small, 35)
    assert tuple(picture[90, 160]) == (255, 0, 255) and tuple(picture[5, 5]) == (0, 0, 0)
    # Work on the inside, come back, and save it all.
    inside = replace(nested, **nested.entered(sequence.id))
    assert inside.open == sequence.id and np.abs(show(inside, 0) - flat_[0]).mean() < 2
    assert Scene.of_main(inside).frames == 50
    P.save(inside, tmp_path / "x.fwproj")
    again = P.load(tmp_path / "x.fwproj")
    assert again.tracks == inside.tracks and again.sequences == inside.sequences
    assert replace(again, **again.entered(P.MAIN)).tracks == tracks
    doc = json.loads(json.dumps(P.to_dict(nested)))
    row = doc["sequences"][0]["tracks"][1]
    row["clips"] = [*row["clips"], {"media": sequence.id, "start": 60, "length": 5, "role": "sequence"}]
    with pytest.raises(P.ProjectError, match="contains itself"):
        P.from_dict(doc)


def test_place_finds_room(app):
    tracks = P.default_tracks()
    one = solid((1, 0, 0))
    tracks = T.place(tracks, one)
    assert tracks[1].clips == (one,)  # V1 was empty
    two = words("Title", 10, 20)
    tracks = T.place(tracks, two)
    assert tracks[0].clips == (two,)
    tracks = T.place(tracks, words("More", 15, 20))
    assert len(tracks) == 5 and tracks[0].clips


# --- following trackers ----------------------------------------------------------------------------------------------

def square(x, y, r=0.05):
    return x - r, y - r, x + r, y - r, x + r, y + r, x - r, y + r


def test_masks_and_clips_follow_a_tracker(show):
    path = (Key(0, square(0.25, 0.5)), Key(30, square(0.75, 0.5)))
    tracker = P.Tracker("Track 1", "object", {"corners": path})
    mask = P.Mask(box(70, 80, 90, 100), follow=P.Follow(tracker.id, square(0.25, 0.5)))
    base = solid((1, 0, 0), trackers=(tracker,), masks=(mask,))
    for n, x in ((0, 80), (15, 160), (30, 240)):
        left, top, right, bottom = ink(show(video_project([base]), n))
        assert abs((left + right) / 2 - x) <= 1 and right - left in (19, 20) and abs((top + bottom) / 2 - 90) <= 1
    # Another clip follows it, also after the tracked clip has been moved and cut.
    plain = replace(base, masks=(), values={"color": (0.0, 0.0, 0.0), "scale": 50.0})
    origin = Scene.of_project(video_project([plain])).tracked(tracker.id, 0)
    assert np.allclose(origin, np.array(square(0.25, 0.5)) / 2 + 0.25)
    label = solid((0, 1, 0), values={"scale": 10.0, "x": -80.0}, follow=P.Follow(tracker.id, origin))
    rows = T.split(video_project([label], [plain]).tracks, 15, {plain.id})
    project = replace(video_project([label], [plain]), tracks=rows)
    assert [round((ink(show(project, n))[0] + ink(show(project, n))[2]) / 2 / 8) for n in (0, 15, 30)] == [10, 15, 20]
    # A tracked flat surface can tilt.
    tilt = P.Tracker("Flat", "planar", {"corners": (Key(0, (0, 0, 1, 0, 1, 1, 0, 1)), Key(10, (0.2, 0.3, 0.9, 0.1, 0.9, 0.9, 0.2, 0.6)))})
    screen = solid((1, 1, 1), follow=P.Follow(tilt.id, (0, 0, 1, 0, 1, 1, 0, 1)))
    picture = show(video_project([screen], [replace(plain, trackers=(tilt,), values={"color": (0.0, 0.0, 0.0)})]), 10)
    left, top, right, bottom = ink(picture)
    assert np.allclose((left, top, right, bottom), (64, 18, 287, 161), atol=2)
    column = np.nonzero(picture[:, 70].max(axis=1) > 100)[0]
    assert abs(column[0] - 53) <= 2 and abs(column[-1] - 108) <= 2  # shorter on the far side


# --- grading ---------------------------------------------------------------------------------------------------------

def graded(draw, color, kind, file="", **values):  # noqa: F811
    return draw(layer(flat(color), [P.Effect(kind, values, file=file)]))[90, 160]


def test_grading(draw, tmp_path):  # noqa: F811
    dark, middle, bright = (40,) * 3, (128,) * 3, (215,) * 3
    for c in (dark, middle, bright, (200, 40, 90)):
        for kind in ("grade", "wheels", "curves"):
            assert np.allclose(graded(draw, c, kind), c, atol=1), kind  # nothing happens until something is changed
    assert np.allclose(graded(draw, (60, 60, 60), "grade", exposure=1.0), 120, atol=1)
    up = [graded(draw, c, "grade", shadows=100.0)[0] - c[0] for c in (dark, middle, bright)]
    assert up[0] > 30 and up[0] > up[1] > up[2] and abs(up[2]) < 5
    down = [graded(draw, c, "grade", highlights=-100.0)[0] - c[0] for c in (dark, middle, bright)]
    assert down[2] < -30 and abs(down[0]) < 5
    assert list(graded(draw, (0, 0, 0), "grade", shadows=100.0, highlights=100.0)) == [0, 0, 0]
    warm = graded(draw, middle, "grade", temperature=50.0)
    assert warm[0] > 150 and warm[2] < 105
    assert np.ptp(graded(draw, (200, 40, 90), "grade", saturation=-100.0)) <= 1
    lifted, gained = graded(draw, dark, "wheels", lift=(1.0, 0.0)), graded(draw, bright, "wheels", gain=(1.0, 0.0))
    assert lifted[0] - 40 > 40 and lifted[2] < 40 and gained[0] == 255 and gained[2] < 180
    assert np.allclose(graded(draw, middle, "wheels", gamma_level=50.0), 180, atol=2)
    steps = [graded(draw, (v,) * 3, "grade", shadows=-100.0, highlights=100.0, contrast=30.0)[0] for v in range(0, 256, 5)]
    assert all(a <= b for a, b in zip(steps, steps[1:]))  # never turns brighter into darker

    flip = graded(draw, (40, 128, 215), "curves", red=(0.0, 1.0, 1.0, 0.0))
    assert np.allclose(flip, (215, 128, 215), atol=2)
    assert graded(draw, middle, "curves", main=(0.0, 0.0, 0.5, 0.75, 1.0, 1.0))[0] in (191, 192)
    bumpy = curve((0.0, 0.0, 0.3, 0.5, 0.4, 0.5, 1.0, 1.0))
    assert np.all(np.diff(bumpy) >= -1e-9) and abs(bumpy[358] - 0.5) < 0.01

    cube = tmp_path / "swap.cube"  # swaps red and blue
    rows = [f"{b} {g} {r}" for b in (0, 0.5, 1) for g in (0, 0.5, 1) for r in (0, 0.5, 1)]
    cube.write_text("TITLE \"swap\"\nLUT_3D_SIZE 3\n# a comment\n" + "\n".join(rows))
    assert np.allclose(graded(draw, (200, 40, 90), "lut", str(cube)), (90, 40, 200), atol=1)
    assert np.allclose(graded(draw, (200, 40, 90), "lut", str(cube), amount=50.0), (145, 40, 145), atol=1)
    flat_ = tmp_path / "one.cube"
    flat_.write_text("LUT_1D_SIZE 2\n1 1 1\n0 0 0\n")
    assert np.allclose(graded(draw, (200, 40, 90), "lut", str(flat_)), (55, 215, 165), atol=2)


def test_bad_luts_are_reported(ctx, tmp_path):
    from framewright.render.scene import Frame
    for name, text in (("a.cube", "hello"), ("b.cube", "LUT_3D_SIZE 2\n0 0 0\n"), ("c.cube", None), ("d.cube", "LUT_3D_SIZE 99999\n1 1 1")):
        if text is not None:
            (tmp_path / name).write_text(text)
        renderer = Renderer(ctx)
        renderer.upload(Frame(W, H, [layer(flat((200, 0, 0)), [P.Effect("lut", file=str(tmp_path / name))])]))
        target = ctx.framebuffer([ctx.texture((W, H), 4)])
        renderer.draw(target, W, H)
        assert name in renderer.problem and target.read(components=3)[:3] == bytes((200, 0, 0))


def test_lut_and_font_paths_move_with_the_project(tmp_path):
    folder = tmp_path / "a"
    folder.mkdir()
    for name in ("look.cube", "my.ttf"):
        (folder / name).write_text("x")
    clip = solid((1, 0, 0), effects=(P.Effect("lut", file=str(folder / "look.cube")),))
    P.save(video_project([clip], fonts=(str(folder / "my.ttf"),)), folder / "p.fwproj")
    folder.rename(tmp_path / "b")
    again = P.load(tmp_path / "b" / "p.fwproj")
    assert again.tracks[0].clips[0].effects[0].file == str((tmp_path / "b" / "look.cube").resolve())
    assert again.fonts == (str((tmp_path / "b" / "my.ttf").resolve()),)


# --- sound -----------------------------------------------------------------------------------------------------------

RATE = 48000
TIME = np.arange(4 * RATE) / RATE


def wav(path, left, right=None):
    data = np.stack((left, left if right is None else right)).astype("f4")
    with av.open(str(path), "w") as out:
        stream = out.add_stream("pcm_f32le", rate=RATE)
        stream.cctx.layout = "stereo"
        frame = av.AudioFrame.from_ndarray(data.T.reshape(1, -1).copy(), "flt", "stereo")
        frame.sample_rate, frame.pts = RATE, 0
        out.mux(stream.encode(frame))
        out.mux(stream.encode())
    return probe(str(path))


def tone(pitch, loud=0.5):
    return loud * np.sin(2 * np.pi * pitch * TIME)


def test_a_label_stays_as_close_to_what_gets_smaller():
    from framewright.render.layout import follow
    big, small = (0.2, 0.2, 0.6, 0.2, 0.6, 0.6, 0.2, 0.6), (0.4, 0.5, 0.6, 0.5, 0.6, 0.7, 0.4, 0.7)
    top, middle = follow(big, small, (100, 100), "top"), follow(big, small, (100, 100), "move")
    assert np.allclose(top[6:8], (10, 30)) and np.allclose(middle[6:8], (10, 20)) and top[0] == middle[0] == 1


def heard(item, effects=(), block=2400, start=0, count=None, length=120, values=None, offset=0, **track):
    clip = P.Clip(item.id, 0, length, offset, effects=tuple(effects), values=values or {})
    project = P.Project(tracks=(P.Track("audio", "A1", (clip,), **track),), media=[item])
    audio = SceneAudio(Scene.of_project(project, strict=True))
    end = start + (count or length * 1600 - start)
    parts = [audio.read(at, min(block, end - at)) for at in range(start, end, block)]
    audio.close()
    return np.concatenate(parts)


def loud(data, pitch=None):
    if pitch is None:
        return 20 * np.log10(np.sqrt((data ** 2).mean()) + 1e-9)
    x = data[:, 0] * np.hanning(len(data))
    return 20 * np.log10(np.abs(np.fft.rfft(x))[round(pitch * len(x) / RATE)] * 4 / len(x) + 1e-9)


def test_sound_effects_do_not_depend_on_where_playback_starts(tmp_path):
    rng = np.random.default_rng(1)
    item = wav(tmp_path / "mix.wav", tone(220) * (np.sin(TIME * 9) > 0) + rng.normal(0, 0.02, len(TIME)), tone(330, 0.3))
    for kind in S.SOUNDS:
        effect = P.Effect(kind, {"denoise": {}, "voice": {"amount": 60.0}, "eq": {"bass": 6.0, "low_cut": 90.0},
                                 "channels": {"pan": 30.0, "width": 150.0}}.get(kind, {}))
        whole = heard(item, [effect])
        small = heard(item, [effect], block=1024)  # export reads in other steps than playback
        late = heard(item, [effect], start=100_000, count=20_000)
        assert np.abs(whole - small).max() < (0.02 if kind in ("compressor",) else 0.002), kind
        assert np.abs(whole[100_000:120_000] - late).max() < (0.05 if kind == "compressor" else 0.002), kind
        assert np.isfinite(whole).all() and np.abs(whole - heard(item)).max() > 0.01 or kind == "limiter", kind


def test_equalizer_noise_and_voice(tmp_path):
    two = wav(tmp_path / "two.wav", tone(100, 0.2) + tone(3500, 0.2))
    plain = heard(two)[48000:144000]
    shaped = heard(two, [P.Effect("eq", {"bass": -12.0, "high_mid": 6.0})])[48000:144000]
    assert abs(loud(shaped, 3500) - loud(plain, 3500) - 6) < 0.7 and -9 < loud(shaped, 100) - loud(plain, 100) < -5
    cut = heard(two, [P.Effect("eq", {"low_cut": 400.0})])[48000:144000]
    assert loud(cut, 100) - loud(plain, 100) < -40 and abs(loud(cut, 3500) - loud(plain, 3500)) < 0.2
    same = heard(two, [P.Effect("eq")])
    assert np.abs(same - heard(two))[4096:-4096].max() < 1e-4

    speaking = (TIME % 1 > 0.5)
    noisy = wav(tmp_path / "noisy.wav", tone(440, 0.4) * speaking + np.random.default_rng(2).normal(0, 0.02, len(TIME)))
    before, after = heard(noisy), heard(noisy, [P.Effect("denoise")])
    pause, voice = slice(50_000, 70_000), slice(75_000, 95_000)
    assert loud(after[pause]) - loud(before[pause]) < -12
    assert abs(loud(after[voice], 440) - loud(before[voice], 440)) < 1

    song = wav(tmp_path / "song.wav", tone(440, 0.3) + tone(900, 0.3), tone(440, 0.3))  # 440 in the middle, 900 on the left
    part = slice(48000, 144000)
    gone, kept = heard(song, [P.Effect("voice")])[part], heard(song, [P.Effect("voice", {"keep": 1.0})])[part]
    assert loud(gone, 440) < -50 and loud(gone, 900) > -15 and loud(kept, 440) > -15 and loud(kept, 900) < -40


def test_dynamics_and_space(tmp_path):
    steps = wav(tmp_path / "steps.wav", tone(440) * np.where(TIME < 2, 0.1, 1.6))
    squeezed = heard(steps, [P.Effect("compressor", {"threshold": -30.0, "ratio": 4.0, "makeup": 0.0})])
    before = loud(heard(steps)[150_000:170_000]) - loud(heard(steps)[50_000:70_000])
    after = loud(squeezed[150_000:170_000]) - loud(squeezed[50_000:70_000])
    assert abs(before - 24.1) < 0.2 and after < 9
    limited = heard(steps, [P.Effect("limiter", {"push": 12.0, "ceiling": -3.0})])
    assert np.abs(limited).max() <= 10 ** (-3 / 20) + 1e-6
    assert abs(loud(limited[40_000:60_000]) - loud(heard(steps)[40_000:60_000]) - 12) < 0.1

    click = np.zeros(len(TIME))
    click[1000] = 1
    item = wav(tmp_path / "click.wav", click)
    echo = heard(item, [P.Effect("echo", {"delay": 500.0, "feedback": 50.0, "mix": 100.0})])[:, 0]
    assert np.allclose(echo[[1000, 25_000, 49_000, 73_000]], (1, 1, 0.5, 0.25), atol=1e-5)
    room = heard(item, [P.Effect("reverb", {"mix": 100.0, "size": 1.0, "delay": 0.0})])
    parts = [loud(room[a:a + 4800]) for a in (6000, 20_000, 40_000)]
    assert parts[0] > parts[1] + 10 > parts[2] + 20 and loud(room[60_000:]) < -150 and np.corrcoef(room[2000:9000].T)[0, 1] < 0.3
    right = heard(item, [P.Effect("channels", {"pan": 100.0})])
    assert right[1000, 0] == 0 and right[1000, 1] == 1
    quiet = heard(item, gain=-6.0, pan=-100.0)
    assert abs(quiet[1000, 0] - 0.501) < 0.001 and quiet[1000, 1] == 0


def pitch_of(data):
    x = np.abs(np.fft.rfft(data[:, 0] * np.hanning(len(data)), 1 << 19))
    return np.argmax(x) * RATE / (1 << 19)


def test_pitch_and_speed(tmp_path):
    item = wav(tmp_path / "a.wav", tone(440))
    part = slice(24_000, 120_000)
    fifth = heard(item, values={"pitch": 7.0})[part]
    assert abs(pitch_of(fifth) - 659.3) < 3 and abs(loud(fifth) - loud(heard(item)[part])) < 0.5
    for speed in (50.0, 150.0, -100.0):
        kept = heard(item, values={"speed": speed, "keep_pitch": 1.0}, length=80, offset=110 if speed < 0 else 0)
        assert abs(pitch_of(kept[24_000:90_000]) - 440) < 2, speed
        assert loud(kept[24_000:90_000]) > loud(heard(item)[part]) - 1
    ramp = (Key(0, 50.0), Key(79, 150.0))
    assert abs(pitch_of(heard(item, values={"speed": ramp, "keep_pitch": 1.0}, length=80)[24_000:90_000]) - 440) < 2
    assert abs(pitch_of(heard(item, values={"speed": 150.0}, length=80)[24_000:90_000]) - 660) < 2  # as before
    # Timing stays right: notes that begin at whole seconds begin at half seconds at double speed.
    notes = wav(tmp_path / "c.wav", tone(440) * (TIME % 1 < 0.3) * (TIME > 0.9))
    fast = np.abs(heard(notes, values={"speed": 200.0, "keep_pitch": 1.0}, length=60)[:, 0])
    for s in (0.5, 1, 1.5):
        begins = np.argmax(fast[int((s - 0.1) * RATE):int((s + 0.1) * RATE)] > 0.2)
        assert abs(begins - 0.1 * RATE) < 1000


def test_nested_sound_and_levels(tmp_path):
    item = wav(tmp_path / "a.wav", tone(440))
    inner = P.Sequence("In", (P.Track("audio", "A1", (P.Clip(item.id, 30, 60, 10, values={"gain": -6.0}),)),))
    clip = P.Clip(inner.id, 15, 60, 15, role="sequence", effects=(P.Effect("channels", {"pan": -100.0}),))
    project = P.Project(tracks=(P.Track("audio", "A1", (clip,)),), media=[item], sequences=(inner,))
    audio = SceneAudio(Scene.of_project(project, strict=True))
    data = np.concatenate([audio.read(at, 1600) for at in range(0, 80 * 1600, 1600)])
    assert np.abs(data[:30 * 1600 - 50]).max() == 0 and np.abs(data[31 * 1600:, 1]).max() == 0
    assert abs(np.abs(data[40 * 1600:50 * 1600, 0]).max() - 0.5 * 10 ** (-6 / 20)) < 0.001
    audio.read(40 * 1600, 1600)
    assert abs(audio.levels[project.tracks[0].id][0] - 0.2506) < 0.001
    audio.close()
