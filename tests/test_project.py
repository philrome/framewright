import json
import subprocess
import sys
from fractions import Fraction

import pytest

from framewright.core import project as P
from framewright.core.recovery import Recovery
from framewright.core.timebase import RATES, seconds_to_frame, snap_rate, timecode


def sample(folder):
    clip = folder / "media" / "clip é.mp4"
    clip.parent.mkdir(exist_ok=True)
    clip.write_bytes(b"x")
    item = P.MediaItem(str(clip), "video", width=1080, height=1920, rate=Fraction(30000, 1001), frames=300)
    return P.Project("Тест", 1080, 1920, Fraction(24000, 1001), media=[item])


def test_round_trip_and_backup(tmp_path):
    project = sample(tmp_path)
    file = tmp_path / "a.fwproj"
    P.save(project, file)
    assert P.load(file) == project
    project.name = "second"
    P.save(project, file)
    assert P.load(file).name == "second"
    assert json.loads((tmp_path / "a.fwproj.bak").read_text("utf-8"))["name"] == "Тест"


def test_moved_folder_still_finds_media(tmp_path):
    old, new = tmp_path / "old", tmp_path / "new"
    old.mkdir()
    P.save(sample(old), old / "a.fwproj")
    old.rename(new)
    item = P.load(new / "a.fwproj").media[0]
    assert not item.missing and "new" in item.path


@pytest.mark.parametrize("text", ["", "{", "[]", "null", "{}", '{"format": "framewright-project", "version": 1}',
                                  '{"format": "framewright-project", "version": 99}', '{"format": "other"}',
                                  '{"format":"framewright-project","version":1,"rate":"1/0","media":[]}'])
def test_bad_files_give_a_readable_error_and_are_untouched(tmp_path, text):
    file = tmp_path / "bad.fwproj"
    file.write_text(text)
    with pytest.raises(P.ProjectError):
        P.load(file)
    assert file.read_text() == text


def test_migration_runs_in_order(monkeypatch):
    doc = P.to_dict(P.Project("old")) | {"version": 1}
    monkeypatch.setattr(P, "VERSION", 3)
    monkeypatch.setattr(P, "MIGRATIONS", {1: lambda d: d.update(name=d["name"] + "+2"),
                                          2: lambda d: d.update(name=d["name"] + "+3")})
    assert P.from_dict(doc).name == "old+2+3"


def test_phase_1_project_opens(tmp_path):
    project = sample(tmp_path)
    doc = P.to_dict(project) | {"version": 1}
    del doc["tracks"], doc["markers"], doc["media"][0]["alpha"], doc["media"][0]["folder"]
    opened = P.from_dict(doc)
    assert [t.name for t in opened.tracks] == ["V2", "V1", "A1", "A2"] and opened.media[0].path == project.media[0].path


@pytest.mark.parametrize("clip", [{"media": "nope"}, {"length": 0}, {"offset": float("inf")}, {"start": -5}])
def test_invalid_clips_are_refused(tmp_path, clip):
    project = sample(tmp_path)
    doc = P.to_dict(project)
    doc["tracks"][0]["clips"] = [{"media": project.media[0].id, "start": 0, "length": 5, **clip}]
    with pytest.raises(P.ProjectError):
        P.from_dict(doc)


def test_relink_keeps_identity_and_rejects_other_kinds(tmp_path):
    project = sample(tmp_path)
    old = project.media[0]
    with pytest.raises(P.ProjectError):
        P.relink(project, old, P.MediaItem("x.mp3", "audio"))
    P.relink(project, old, P.MediaItem("new.mp4", "video"))
    assert project.media[0].path == "new.mp4" and project.media[0].id == old.id


def test_recovery_after_a_real_process_kill(tmp_path):
    code = ("import sys,os;from pathlib import Path;from framewright.core.recovery import Recovery;"
            "from framewright.core.project import Project;"
            f"r=Recovery(Path(r'{tmp_path}'));r.write(Project('lost work'),None);print('ready',flush=True);"
            "sys.stdin.read()")
    child = subprocess.Popen([sys.executable, "-c", code], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    assert child.stdout.readline().strip() == "ready"
    mine = Recovery(tmp_path)
    assert mine.orphans() == []  # still running, so not ours to take
    child.kill()
    child.wait()
    [file] = mine.orphans()
    project, saved = Recovery.read(file)
    assert (project.name, saved) == ("lost work", None)


def test_clean_close_leaves_nothing(tmp_path):
    r = Recovery(tmp_path)
    r.write(P.Project(), None)
    r.close()
    assert list(tmp_path.iterdir()) == []


def test_frame_arithmetic():
    for rate in RATES.values():
        for n in (0, 1, 999, 107892, 5_000_000):
            assert seconds_to_frame(float(n / rate), rate) == n
    assert snap_rate(Fraction(2997, 100)) == Fraction(30000, 1001)
    assert snap_rate(Fraction(15)) == 15
    assert timecode(90061 * 25 + 7, Fraction(25)) == "25:01:01:07"
