"""Drives the real main window with real media."""
import time
from fractions import Fraction

import numpy as np
import pytest
from PySide6.QtCore import QEvent, QCoreApplication, QPoint, Qt
from PySide6.QtGui import QColor, QImage, QSurfaceFormat
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QFileDialog, QMessageBox

from conftest import ffmpeg, make_numbered, read_number
from framewright.core import project as P
from framewright.core.recovery import Recovery
from framewright.ui import theme
from framewright.ui.main_window import MainWindow
from framewright.ui.panels import ProjectDialog


def wait(until, seconds=10):
    end = time.perf_counter() + seconds
    while not until():
        assert time.perf_counter() < end, "timed out"
        QCoreApplication.processEvents()
        time.sleep(0.002)


def shown_number(window):
    """Read the frame number off the pixels actually drawn in the preview."""
    image = window.viewer.preview.grabFramebuffer()
    w, h = image.width(), image.height()
    row = [image.pixelColor(x, h // 2).red() for x in range(w)]
    lit = min(w, h * 16 / 9)  # the picture is 16:9 and centred
    left = (w - lit) / 2
    xs = (left + (np.arange(320) + 0.5) / 320 * lit).astype(int)
    return read_number(np.array([[row[x] for x in xs]]), 320)


@pytest.fixture
def media(tmp_path):
    folder = tmp_path / "media"
    folder.mkdir()
    make_numbered(folder / "clip.mp4", 120, Fraction(30000, 1001), audio=True)
    ffmpeg("-f", "lavfi", "-i", "sine=d=2", folder / "tone.mp3")
    still = QImage(400, 300, QImage.Format.Format_RGB32)
    still.fill(QColor("orange"))
    still.save(str(folder / "still.png"))
    return folder


@pytest.fixture
def window(app, tmp_path, monkeypatch):
    surface = QSurfaceFormat()
    surface.setVersion(3, 3)
    surface.setProfile(QSurfaceFormat.OpenGLContextProfile.CoreProfile)
    QSurfaceFormat.setDefaultFormat(surface)
    if app.styleSheet() != theme.STYLE:  # setting it styles every window there is again
        theme.dress(app)
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a: warnings.append(a[-1]))
    monkeypatch.setattr(QMessageBox, "critical", lambda *a: warnings.append(a[-1]))
    w = MainWindow(tmp_path / "data")
    w.warnings = warnings
    w.viewer.volume.setValue(0)
    w.show()
    yield w
    w.dirty = False
    w.close()
    w.deleteLater()  # or each test makes the next one slower
    app.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def choose(window, name):
    panel = window.media
    row = next(r for r in panel._rows() if panel._media(r).name == name)
    panel.list.setCurrentItem(row)
    return panel._media(row)


def test_import_preview_save_and_reopen(window, media, tmp_path, monkeypatch):
    (media / "broken.mp4").write_bytes(b"nope" * 1000)
    window.import_paths([media])
    wait(lambda: window.warnings and len(window.media.images) == 2)
    assert "broken.mp4" in window.warnings[0]
    assert sorted(i.name for i in window.project.media) == ["clip.mp4", "still.png", "tone.mp3"]
    window.import_paths([media / "clip.mp4"])
    assert len(window.project.media) == 3  # no duplicates

    choose(window, "clip.mp4")
    wait(lambda: shown_number(window) == 0 and window.viewer.scrub.peaks is not None)
    QTest.keyClick(window, Qt.Key.Key_Right)
    QTest.keyClick(window, Qt.Key.Key_Right, Qt.KeyboardModifier.ShiftModifier)
    wait(lambda: shown_number(window) == 11)
    QTest.keyClick(window, Qt.Key.Key_End)
    wait(lambda: shown_number(window) == 119)
    bar = window.viewer.scrub
    QTest.mouseClick(bar, Qt.MouseButton.LeftButton, pos=QPoint(round(bar._x(60)), 40))
    wait(lambda: abs(window.viewer.player.position - 60) <= 1 and shown_number(window) == window.viewer.player.position)
    window.viewer.quality.setCurrentIndex(2)
    QTest.keyClick(window, Qt.Key.Key_Space)
    wait(lambda: window.viewer.player.position > 80)
    QTest.keyClick(window, Qt.Key.Key_Space)
    wait(lambda: shown_number(window) == window.viewer.player.position)
    assert not window.viewer.player.playing, (window.viewer.player.position, window.isActiveWindow())

    choose(window, "still.png")
    wait(lambda: window.viewer.preview.grabFramebuffer().pixelColor(
        window.viewer.preview.rect().center()).name() == "#ffa500")
    choose(window, "tone.mp3")
    assert window.viewer.stack.currentIndex() == 0

    file = tmp_path / "my film"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a: (str(file), ""))
    assert window.isWindowModified() and window.save() and not window.isWindowModified()
    before = window.project
    assert before.name == "my film"
    window.open_path(file.with_name("my film.fwproj"))
    assert window.project is not before and window.project == before
    wait(lambda: len(window.media.images) == 2)


def test_missing_files_are_found_together(window, media, tmp_path):
    window.import_paths([media])
    wait(lambda: len(window.media.images) == 2 and len(window.timeline.peaks) == 2)  # nothing is reading the files
    window._save_to(tmp_path / "p.fwproj")
    window._select(None)
    moved = tmp_path / "elsewhere"
    media.rename(moved)
    window.open_path(tmp_path / "p.fwproj")
    assert all(i.missing for i in window.project.media)
    item = choose(window, "clip.mp4")
    window.relink(item, moved / "tone.mp3")  # wrong kind
    wait(lambda: window.warnings)
    item = choose(window, "clip.mp4")
    window.relink(item, moved / "clip.mp4")
    wait(lambda: not any(i.missing for i in window.project.media) and shown_number(window) == 0)
    assert window.dirty


def test_search_filter_and_remove(window, media):
    window.import_paths([media])
    wait(lambda: len(window.project.media) == 3)
    panel = window.media
    panel.search.setText("CLIP")
    assert [panel._media(r).name for r in panel._rows() if not r.isHidden()] == ["clip.mp4"]
    panel.search.clear()
    panel.kind.setCurrentIndex(2)
    assert [panel._media(r).name for r in panel._rows() if not r.isHidden()] == ["tone.mp3"]
    panel.kind.setCurrentIndex(0)
    choose(window, "tone.mp3")
    window.activateWindow()
    panel.list.setFocus()
    wait(panel.list.hasFocus)
    QTest.keyClick(panel.list, Qt.Key.Key_Delete)
    assert len(window.project.media) == 2 and (media / "tone.mp3").exists()


def test_autosave_is_restored_and_removed_by_saving(window, media, tmp_path, monkeypatch):
    window.import_paths([media / "still.png"])
    wait(lambda: window.project.media)
    window.autosave()
    project, _ = Recovery.read(window.recovery.file)
    assert project == window.project
    orphan = window.recovery.file.with_name("crashed.json")
    orphan.write_bytes(window.recovery.file.read_bytes())
    window._use(P.Project(), None)
    monkeypatch.setattr(QMessageBox, "exec", lambda box: setattr(box, "picked", box.buttons()[0]))
    monkeypatch.setattr(QMessageBox, "clickedButton",
                        lambda box: next(b for b in box.buttons() if b.text() == "Restore"))
    window.offer_recovery()
    assert window.project == project and window.dirty
    assert not orphan.exists() and window.recovery.file.exists()
    window._save_to(tmp_path / "r.fwproj")
    assert not window.recovery.file.exists()


def test_failed_save_keeps_work(window, tmp_path):
    window._changed()
    assert window._save_to(tmp_path / "no such folder" / "a.fwproj") is False
    assert window.dirty and window.warnings


def test_project_dialog(app):
    project = P.Project()
    dialog = ProjectDialog(project, "t", "ok")
    dialog.name.setText("Short")
    dialog.preset.setCurrentIndex(2)
    dialog._use_preset()
    dialog.rate.setCurrentIndex(3)
    dialog.apply(project)
    assert (project.name, project.width, project.height, project.rate) == ("Short", 1080, 1920, Fraction(30000, 1001))
    dialog.width_box.setValue(1001)
    assert dialog.preset.currentText() == "Custom"
    dialog.apply(project)
    assert project.width == 1000


def test_a_damaged_project_opens_from_its_backup(window, media, tmp_path, monkeypatch):
    path = tmp_path / "film.fwproj"
    window.import_paths([media / "still.png"])
    wait(lambda: window.project.media)
    window._save_to(path)
    path.write_text("{ half a fi", encoding="utf-8")
    window._use(P.Project(), None)
    window.open_path(path)  # nothing to fall back on yet
    assert not window.project.media and window.warnings
    P.backup(path).write_text(__import__("json").dumps(P.to_dict(P.Project("before"), tmp_path)), encoding="utf-8")
    monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.StandardButton.Yes)
    window.open_path(path)
    assert (window.project.name, window.path, window.dirty) == ("before", path, True)
    window._save_to(path)
    assert P.load(path).name == "before"
