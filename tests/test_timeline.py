import random
from dataclasses import replace
from fractions import Fraction

import pytest

from framewright.core import project as P
from framewright.core import timeline as T

R = Fraction(30)
VIDEO = P.MediaItem("v.mp4", "video", id="v", rate=R, frames=100, has_audio=True)
LENGTHS = {"v": 100, "i": None}


def build(**rows):
    """build(V1=[(start, length, offset)]) with clip ids like V1.0"""
    names = ["V2", "V1", "A1", "A2"]
    return tuple(P.Track("video" if n[0] == "V" else "audio", n, tuple(
        P.Clip("v", *c, id=f"{n}.{i}") for i, c in enumerate(rows.get(n, []))), id=n) for n in names)


def show(tracks):
    return {t.name: [(c.start, c.length, c.offset) for c in t.clips] for t in tracks if t.clips}


def check(tracks):
    for t in tracks:
        assert all(c.length > 0 and c.start >= 0 for c in t.clips)
        assert all(a.end <= b.start for a, b in zip(t.clips, t.clips[1:])), show(tracks)
    ids = [c.id for t in tracks for c in t.clips]
    assert len(ids) == len(set(ids))


def test_insert_places_linked_sound_on_the_matching_track():
    tracks, ids = T.insert(build(), VIDEO, 10, R, "V2")
    assert show(tracks) == {"V2": [(10, 100, 0)], "A2": [(10, 100, 0)]}
    assert T.linked(tracks, {next(iter(ids))}) == ids and len(ids) == 2
    locked = T.set_track(T.set_track(build(), "V1", locked=True), "V2", locked=True)
    tracks, _ = T.insert(locked, VIDEO, 0, R)
    assert tracks[0].name == "V3" and tracks[0].clips
    still = P.MediaItem("i.png", "image", id="i")
    assert show(T.insert(build(), still, 0, Fraction(24))[0]) == {"V1": [(0, 120, 0)]}


def test_source_length_follows_timeline_rate():
    assert T.media_length(replace(VIDEO, rate=Fraction(25), frames=50), Fraction(60)) == 120
    assert T.media_length(replace(VIDEO, rate=Fraction(30000, 1001), frames=300), Fraction(30000, 1001)) == 300


def test_overwrite_trims_splits_and_covers():
    t = T.overwrite(build(V1=[(0, 30), (30, 30, 5), (60, 30)])[1], [P.Clip("v", 20, 45)])
    assert [(c.start, c.length, c.offset) for c in t.clips] == [(0, 20, 0), (20, 45, 0), (65, 25, 5)]
    t = T.overwrite(build(V1=[(0, 90, 3)])[1], [P.Clip("v", 40, 10)])
    assert [(c.start, c.length, c.offset) for c in t.clips] == [(0, 40, 3), (40, 10, 0), (50, 40, 53)]


def test_split_keeps_halves_linked_to_their_own_partner():
    tracks, _ = T.insert(build(), VIDEO, 0, R)
    tracks = T.split(tracks, 40)
    assert show(tracks) == {"V1": [(0, 40, 0), (40, 60, 40)], "A1": [(0, 40, 0), (40, 60, 40)]}
    left, right = tracks[1].clips
    assert T.linked(tracks, {left.id}) == {left.id, tracks[2].clips[0].id}
    assert T.linked(tracks, {right.id}) == {right.id, tracks[2].clips[1].id}
    assert T.split(tracks, 40) == tracks and T.split(tracks, 0) == tracks  # nothing to cut at an edge


def test_delete_and_ripple():
    tracks = build(V1=[(0, 10), (10, 10), (25, 10)], A1=[(5, 50)])
    assert show(T.delete(tracks, {"V1.1"})) == {"V1": [(0, 10, 0), (25, 10, 0)], "A1": [(5, 50, 0)]}
    assert show(T.delete(tracks, {"V1.0", "V1.1"}, ripple=True)) == {"V1": [(5, 10, 0)], "A1": [(5, 50, 0)]}
    assert T.delete(T.set_track(tracks, "V1", locked=True), {"V1.0"})[1].clips == tracks[1].clips


def test_move_between_tracks_stops_at_zero_and_makes_tracks():
    tracks = build(V1=[(10, 10), (20, 10)], A1=[(10, 10)])
    assert show(T.move(tracks, {"V1.0", "A1.0"}, -50)) == {"V1": [(0, 10, 0), (20, 10, 0)], "A1": [(0, 10, 0)]}
    assert show(T.move(tracks, {"V1.0", "A1.0"}, 5, -1, "video")) == {
        "V2": [(15, 10, 0)], "V1": [(20, 10, 0)], "A1": [(15, 10, 0)]}
    up = T.move(tracks, {"V1.0", "A1.0"}, 0, -9, "video")
    assert [t.name for t in up][0] == "V3" and show(up) == {"V3": [(10, 10, 0)], "V1": [(20, 10, 0)], "A1": [(10, 10, 0)]}
    down = T.move(tracks, {"A1.0"}, 0, 9, "audio")
    assert down[-1].name == "A3" and down[-1].clips
    assert show(T.move(tracks, {"V1.0"}, 0, 9, "video")) == show(tracks)  # video cannot enter audio rows
    assert show(T.move(T.set_track(tracks, "V2", locked=True), {"V1.0"}, 0, -1, "video")) == show(tracks)


def test_trim_limits():
    tracks = build(V1=[(0, 20, 0), (30, 20, 5), (60, 20, 80)])
    go = lambda clip, edge, delta, ripple=False: show(T.trim(tracks, {clip}, edge, delta, LENGTHS, ripple))["V1"]
    assert go("V1.1", "start", -3)[1] == (27, 23, 2)
    assert go("V1.1", "start", -50)[1] == (25, 25, 0)  # start of the source
    assert go("V1.1", "start", 99)[1] == (49, 1, 24)
    assert go("V1.1", "end", 99)[1] == (30, 30, 5)  # next clip
    assert go("V1.2", "end", 99)[2] == (60, 20, 80)  # end of the source
    assert go("V1.0", "start", -5)[0] == (0, 20, 0)
    assert go("V1.1", "end", 15, True) == [(0, 20, 0), (30, 35, 5), (75, 20, 80)]
    assert go("V1.1", "start", 4, True) == [(0, 20, 0), (30, 16, 9), (56, 20, 80)]


def test_images_extend_freely():
    tracks = (P.Track("video", "V1", (P.Clip("i", 50, 10, id="x"),)),)
    assert show(T.trim(tracks, {"x"}, "start", -50, LENGTHS)) == {"V1": [(0, 60, 0)]}
    assert show(T.trim(tracks, {"x"}, "end", 900, LENGTHS)) == {"V1": [(50, 910, 0)]}


def test_copy_paste_and_group():
    tracks, ids = T.insert(build(), VIDEO, 0, R, "V2")
    pasted, new = T.paste(tracks, T.copy(tracks, ids), 200)
    assert show(pasted) == {"V2": [(0, 100, 0), (200, 100, 0)], "A2": [(0, 100, 0), (200, 100, 0)]}
    assert not new & ids and T.linked(pasted, {next(iter(new))}) == new
    only_v1 = tuple(t for t in build() if t.id in ("V1", "A1"))
    assert [t.name for t in T.paste(only_v1, T.copy(tracks, ids), 0)[0]] == ["V2", "V1", "A1", "A2"]
    assert all(not c.link for t in T.group(pasted, new, False) for c in t.clips if c.id in new)


def test_rate_change_keeps_times_and_neighbours():
    tracks = T.rescale(build(V1=[(0, 33), (33, 1), (34, 66, 10)]), Fraction(24, 30))
    check(tracks)
    assert tracks[1].clips[0].end == tracks[1].clips[1].start and tracks[1].clips[-1].end == 80


def test_undo_redo_and_merging():
    project, history = P.Project(tracks=build()), T.History()
    empty = project.tracks
    history.record(project, "Add")
    project.tracks, _ = T.insert(empty, VIDEO, 0, R)
    added = project.tracks
    for n in range(5):
        history.record(project, "Volume", key="gain")
        project.tracks = T.set_clips(added, {c.id for t in added for c in t.clips}, values={"gain": float(n)})
    final = project.tracks
    history.undo(project)
    assert project.tracks is added and (history.undo_label, history.redo_label) == ("Add", "Volume")
    history.undo(project)
    history.undo(project)  # nothing left, harmless
    assert project.tracks is empty
    history.redo(project)
    history.redo(project)
    assert project.tracks is final
    history.undo(project)
    history.record(project, "Other")
    assert history.redo_label == ""


@pytest.mark.parametrize("seed", range(20))
def test_random_edits_never_break_the_timeline(seed):
    rng = random.Random(seed)
    tracks = build()
    for _ in range(150):
        every = [c.id for t in tracks for c in t.clips]
        ids = T.linked(tracks, set(rng.sample(every, min(len(every), rng.randint(1, 3))))) if every else set()
        action = rng.randrange(10)
        if action == 0 or not ids:
            tracks, _ = T.insert(tracks, VIDEO, rng.randrange(400), R, rng.choice(tracks).id)
        elif action == 1:
            tracks = T.split(tracks, rng.randrange(400), rng.choice([None, ids]))
        elif action == 2:
            tracks = T.delete(tracks, ids, rng.random() < 0.5)
        elif action in (3, 4):
            tracks = T.move(tracks, ids, rng.randint(-200, 200), rng.randint(-2, 2), rng.choice(["video", "audio"]))
        elif action in (5, 6):
            tracks = T.trim(tracks, ids, rng.choice(["start", "end"]), rng.randint(-80, 80), LENGTHS, rng.random() < 0.5)
        elif action == 8:
            ids = {c.id for t in tracks for c in t.clips if c.id in ids and c.speed}  # a frozen clip has no footage to spread
            tracks = T.set_speed(tracks, ids, rng.choice([-250, -100, 33, 100, 100, 400]), rng.random() < 0.5)
        elif action == 9:
            tracks = T.freeze(tracks, rng.randrange(400), ids, rng.randint(1, 60))
        else:
            tracks, _ = T.paste(tracks, T.copy(tracks, ids), rng.randrange(400))
        check(tracks)
        for c in (c for t in tracks for c in t.clips):
            # Lengths round to whole frames, each worth up to 4 source frames at the fastest speed used here.
            assert all(-4 <= c.source(n) <= 104 for n in (0, c.length)), c
        assert [t.kind for t in tracks] == sorted((t.kind for t in tracks), reverse=True)
    project = P.Project(tracks=tracks, media=[VIDEO])
    assert P.from_dict(P.to_dict(project)) == project
