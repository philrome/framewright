"""Keyframes, speed and transitions as arithmetic, without any media."""
from dataclasses import replace
from fractions import Fraction

import pytest

from framewright.core import animation as A
from framewright.core import project as P
from framewright.core import timeline as T
from framewright.core.animation import Key


def test_curves_and_holding():
    value = (Key(10, 0.0), Key(20, 100.0, ()), Key(30, 50.0, A.CURVES["Ease in and out"]), Key(50, 150.0))
    assert [A.value_at(value, n) for n in (0, 10, 15, 20, 29, 30, 50, 99)] == [0, 0, 50, 100, 100, 50, 150, 150]
    assert abs(A.value_at(value, 40) - 100) < 1e-4 and A.value_at(value, 33) < 60 and A.value_at(value, 47) > 140
    # CSS "ease", a published curve, passes through these points.
    assert abs(A._ease((0.25, 0.1, 0.25, 1.0), 0.5) - 0.8024) < 1e-3
    assert A.value_at((Key(0, (0.0, 1.0)), Key(4, (1.0, 0.0))), 1) == (0.25, 0.75)


def test_adding_and_removing_keys():
    assert A.put(5.0, 3, 7.0) == 7.0
    v = A.toggle_key(5.0, 3)
    v = A.put(v, 13, 15.0)
    assert A.value_at(v, 8) == 10
    v = A.toggle_key(v, 8)
    assert [k.frame for k in v] == [3, 8, 13] and A.value_at(v, 8) == 10
    for n in (8, 3, 13):
        v = A.toggle_key(v, n)
    assert v == 15.0
    assert len(A.stretch((Key(0, 1.0), Key(1, 2.0), Key(100, 3.0)), 0.1)) == 2  # keys that land together merge


def clip(**more):
    return P.Clip("v", 100, 60, 20, **more)


def indexes(c, length=200):
    return [T.source_frame(c, n, length) for n in range(c.length)]


def one(c):
    return (P.Track("video", "V1", (c,)),)


def test_speed_reverse_and_back():
    tracks = one(clip())
    for percent, length, expected in ((200, 30, range(20, 80, 2)), (-100, 60, range(79, 19, -1)),
                                      (50, 120, [n // 2 for n in range(40, 160)]), (100, 60, range(20, 80))):
        tracks = T.set_speed(tracks, {tracks[0].clips[0].id}, percent)
        c = tracks[0].clips[0]
        assert c.length == length
        assert indexes(c) == list(expected)


def test_splits_and_trims_do_not_change_what_plays():
    ramp = (Key(0, 100.0), Key(30, 400.0), Key(60, -100.0))
    for speed in (100.0, 37.0, -150.0, 0.0, ramp):
        c = clip(values={"speed": speed, "x": (Key(5, 0.0), Key(50, 90.0))})
        whole = [(T.source_frame(c, n, 200), round(A.value_at(c.values["x"], n), 6)) for n in range(60)]
        pieces = T.split(T.split(one(c), 117), 141)[0].clips
        seen = [(T.source_frame(p, n, 200), round(A.value_at(p.values["x"], n), 6)) for p in pieces for n in range(p.length)]
        assert seen == whole
        there = T.trim(one(c), {c.id}, "start", 25, {"v": 200})
        back = T.trim(there, {c.id}, "start", -25, {"v": 200})[0].clips[0]
        assert indexes(back) == [w[0] for w in whole]


def test_trim_stops_at_the_end_of_the_footage_at_any_speed():
    for percent in (200, -200, 50, -100):
        c = T.set_speed(one(clip()), set(), 100)[0].clips[0]
        c = T.set_speed(one(c), {c.id}, percent)[0].clips[0]
        c = replace(c, start=1000)
        for edge, sign in (("start", -1), ("end", 1)):
            c = T.trim(one(c), {c.id}, edge, sign * 999, {"v": 200})[0].clips[0]
        assert c.length == round(200 / abs(percent) * 100)
        assert min(indexes(c)) <= 1 and max(indexes(c)) >= 198


def test_speed_pushes_later_clips_only_with_ripple():
    a, b = P.Clip("v", 0, 60), P.Clip("v", 60, 60)
    tracks = (P.Track("video", "V1", (a, b)),)
    slow = T.set_speed(tracks, {a.id}, 50)[0].clips
    assert [(c.start, c.length) for c in slow] == [(0, 60), (60, 60)]
    slow = T.set_speed(tracks, {a.id}, 50, ripple=True)[0].clips
    assert [(c.start, c.length) for c in slow] == [(0, 120), (120, 60)]


def test_freeze_holds_one_frame_and_moves_the_rest():
    v, a = clip(link="x", values={"x": (Key(0, 0.0), Key(60, 60.0))}), clip(link="x")
    tracks = (P.Track("video", "V1", (v,)), P.Track("audio", "A1", (a,)))
    video, audio = T.freeze(tracks, 130, {v.id, a.id}, 45)
    assert [(c.start, c.length) for c in video.clips] == [(100, 30), (130, 45), (175, 30)]
    assert [(c.start, c.length) for c in audio.clips] == [(100, 30), (175, 30)]
    assert set(indexes(video.clips[1])) == {50} and video.clips[1].values["x"] == 30
    assert indexes(video.clips[0])[-1] == 49 and indexes(video.clips[2])[0] == 50


def test_transitions_span_the_cut():
    fade = P.Transition("dissolve", 20)
    a, b = P.Clip("v", 0, 50, id="a"), P.Clip("v", 50, 50, id="b", intro=fade, outro=fade)
    track = P.Track("video", "V1", (a, b))

    def at(n):
        out, into, what, t = T.showing(track, n)
        return out and out.id, into and into.id, round(t, 3) if what else None
    assert at(39) == (None, "a", None) and at(40) == ("a", "b", 0.025) and at(59) == ("a", "b", 0.975)
    assert at(60) == (None, "b", None) and at(79) == (None, "b", None) and at(80) == ("b", None, 0.025)
    assert at(99) == ("b", None, 0.975) and at(100) == (None, None, None)
    alone = replace(track, clips=(b,))
    assert T.showing(alone, 50)[:2] == (None, b) and T.showing(alone, 50)[3] == 0.025 and T.showing(alone, 49)[1] is None
    long = replace(track, clips=(replace(a, length=4, start=46), replace(b, intro=replace(fade, length=500))))
    assert T.intro_span(long, 1) == (46, 75, True)
    left, right = T.split((track,), 70)[0].clips[1:]
    assert (left.intro, left.outro, right.intro, right.outro) == (fade, None, None, fade)


def test_project_file_keeps_everything_and_refuses_nonsense():
    square = (0.2, 0.2, 0, 0, 0, 0, 0.8, 0.2, 0, 0, 0, 0, 0.5, 0.8, 0.1, 0, -0.1, 0)
    c = clip(values={"x": (Key(-3, 1.5), Key(9, 2.0, ())), "opacity": 50.0}, blend="screen",
             effects=(P.Effect("chroma", {"color": (0.0, 1.0, 0.0), "tolerance": (Key(0, 10.0),)}),),
             masks=(P.Mask({"path": (Key(0, square), Key(5, square)), "feather": 4.0}, target="e", mode="subtract"),),
             intro=P.Transition("wipe", 12, {"angle": 30.0}))
    import json
    project = P.Project(media=[P.MediaItem("v.mp4", "video", id="v")], tracks=one(c))
    doc = json.loads(json.dumps(P.to_dict(project)))
    assert P.from_dict(json.loads(json.dumps(doc))) == project
    saved = doc["tracks"][0]["clips"][0]
    for where, name, bad in ((saved["values"], "x", "left"), (saved["values"], "x", [{"frame": 1}]),
                             (saved["masks"][0]["values"], "path", [0, 1, 2]), (saved, "offset", float("nan")),
                             (saved["masks"][0], "mode", "xor"), (saved["intro"], "length", 0)):
        good, where[name] = where[name], bad
        with pytest.raises(P.ProjectError):
            P.from_dict(json.loads(json.dumps(doc)))
        where[name] = good


def test_version_2_volume_is_carried_over():
    doc = P.to_dict(P.Project(media=[P.MediaItem("v.mp4", "video", id="v")], tracks=one(clip())))
    doc["version"] = 2
    old = doc["tracks"][0]["clips"][0]
    for name in ("values", "effects", "masks", "blend", "intro", "outro"):
        del old[name]
    old["gain"] = -6.0
    assert P.from_dict(doc).tracks[0].clips[0].values == {"gain": -6.0}


def test_rate_change_keeps_animation_in_step():
    c = clip(values={"x": (Key(0, 0.0), Key(30, 30.0)), "speed": -50.0}, intro=P.Transition("dissolve", 10))
    c2 = T.rescale(one(c), Fraction(2))[0].clips[0]
    assert (c2.start, c2.length, c2.offset, c2.intro.length) == (200, 120, 40, 20)
    assert [k.frame for k in c2.values["x"]] == [0, 60]
