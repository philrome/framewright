"""Frame cache, proxies, graphics card decoding, 10-bit and HDR."""
import os
from dataclasses import replace
from fractions import Fraction

import numpy as np
import pytest
from conftest import close, ffmpeg, make_numbered, picture_number
from PySide6.QtWidgets import QMenu, QMessageBox
from test_app import wait, window  # noqa: F401 (fixtures)

from framewright.core import project as P
from framewright.media import decode, hdr, proxies
from framewright.media.decode import Picture, VideoReader
from framewright.media.framecache import FrameCache, share_of_memory
from framewright.media.probe import probe
from framewright.render.scene import Scene, SceneVideo
from framewright.system import DECODER


def big(path, rate=30, frames=60, size="2560x1440", *more):
    """Large footage whose picture changes in every frame, from dark to light."""
    ffmpeg("-f", "lavfi", "-i", f"color=black:s={size}:r={rate},format=yuv420p,geq=lum='16+N*3':cb=128:cr=128", "-frames:v", frames,
           "-c:v", "libx264", "-preset", "ultrafast", "-crf", 8, "-g", 20, "-colorspace", "bt709", *more, path)
    return probe(str(path))


def level(picture) -> float:
    """Which frame of `big` this is."""
    _, _, _, data = picture.planes[0]
    luma = np.frombuffer(data, np.uint16 if picture.deep else np.uint8)
    return (luma.mean() * (picture.gain / 257 if picture.deep else 1) - 16) / 3


def test_cache_forgets_the_oldest_first():
    cache, make = FrameCache(100), lambda: Picture([(1, 1, 1, bytes(40))], 1, 1)
    cache.put("a", make())
    cache.put("b", make())
    assert cache.get("a")
    cache.put("c", make())
    assert cache.get("b") is None and cache.get("a") and cache.get("c") and cache.size == 80
    cache.put("c", make())
    assert cache.size == 80
    cache.clear()
    assert cache.size == 0 and cache.get("a") is None
    assert 256 << 20 <= share_of_memory() <= 2 << 30


def test_pictures_are_decoded_once_and_shared(tmp_path, monkeypatch):
    path = make_numbered(tmp_path / "a.mp4", 120, Fraction(30))
    cache = FrameCache(100_000_000)
    first = VideoReader(path, Fraction(30), cache)
    assert [picture_number(first.read(n)) for n in (*range(40, 80), 10, 9, 8)] == [*range(40, 80), 10, 9, 8]
    second = VideoReader(path, Fraction(30), cache)
    monkeypatch.setattr(VideoReader, "_frame", lambda *_: pytest.fail("decoded again"))
    assert [picture_number(second.read(n)) for n in (79, 78, 40, 60, 8, 7)] == [79, 78, 40, 60, 8, 7]
    monkeypatch.undo()
    assert picture_number(second.read(100)) == 100
    first.close()
    second.close()
    os.utime(path, (1, 1))  # a different version of the file must not be mixed up with this one
    third = VideoReader(path, Fraction(30), cache)
    assert cache.get((*third._key, 50, 1)) is None
    third.close()


def test_large_footage_decodes_the_same_with_and_without_the_graphics_card(tmp_path, monkeypatch):
    item = big(tmp_path / "big.mp4")
    readers = [VideoReader(item.path, item.rate)]
    monkeypatch.setitem(decode.HARDWARE, "device", "")
    readers.append(VideoReader(item.path, item.rate))
    assert readers[1].hardware == ""
    for n in (0, 59, 31, 30, 29, 5):
        a, b = (r.read(n) for r in readers)
        assert round(level(a)) == round(level(b)) == n
    for r in readers:
        r.close()


def test_a_failing_graphics_card_is_replaced_by_the_processor(tmp_path, monkeypatch):
    item = big(tmp_path / "big.mp4", frames=20)
    monkeypatch.setitem(decode.HARDWARE, "device", "no such device")
    reader = VideoReader(item.path, item.rate)
    assert reader.hardware == "" and round(level(reader.read(7))) == 7
    reader.close()
    reader, works = VideoReader(item.path, item.rate), VideoReader._frame

    def fails(self, index):
        if self.hardware:
            raise RuntimeError("device removed")
        return works(self, index)
    reader.hardware = "d3d11va"
    monkeypatch.setitem(decode.HARDWARE, "device", "")
    monkeypatch.setattr(VideoReader, "_frame", fails)
    assert round(level(reader.read(9))) == 9 and reader.hardware == ""
    reader.close()


@pytest.mark.parametrize("pixels", ["yuv420p10le", "yuv422p10le", "yuv444p12le"])
def test_ten_bit_footage_keeps_its_colour_and_fine_steps(tmp_path, render, pixels):
    ffmpeg("-f", "lavfi", "-i", f"color=0x4080c0:s=320x180:r=10:d=0.5,format=gbrp,scale=out_color_matrix=bt709:out_range=tv,format={pixels}", "-c:v", "libx265", "-crf", 4,
           "-x265-params", "log-level=error", "-colorspace", "bt709", "-color_range", "tv", tmp_path / "a.mp4")
    reader = VideoReader(str(tmp_path / "a.mp4"), Fraction(10))
    picture = reader.read(0)
    assert picture.deep
    for p in (picture, reader.read(0, 2)):
        assert close(render(p, 320, 180)[90, 160], (0x40, 0x80, 0xC0), 4)
    reader.close()


@pytest.mark.parametrize("transfer", ["pq", "hlg"])
def test_hdr_is_fitted_to_a_normal_screen(render, transfer):
    """The picture shader and the thumbnails use the same sums, which keep mid-tones and the order of brightness."""
    steps = np.linspace(0, 1023, 64).round().astype(np.uint16)
    luma = np.repeat(steps, 4)[None].repeat(16, 0)
    grey = np.full_like(luma, 512)
    picture = Picture([(256, 16, 1, plane.tobytes()) for plane in (luma, grey, grey)], 256, 16, matrix="bt2020", full_range=True,
                      deep=True, gain=65535 / (255 << 2), transfer=transfer)
    shown = render(picture, 256, 16)[8, 2::4].astype(float)
    wanted = hdr.to_sdr(np.repeat((steps / 1020).clip(0, 1)[:, None], 3, 1), transfer) * 255
    assert np.abs(shown - wanted).max() <= 2
    assert (np.diff(shown[:, 0]) >= 0).all() and shown[0].max() == 0 and shown[-1].min() > 250
    white = {"pq": 0.58, "hlg": 0.75}[transfer]  # plain white, which is bright but leaves room for highlights
    assert 0.75 < hdr.to_sdr(np.full(3, white), transfer)[0] < 0.95


@pytest.mark.parametrize("name, rate, more", [("a.mp4", 30, ()), ("b.ts", "30000/1001", ("-bf", 2)), ("c.mp4", 25, ("-vf", "setpts='if(gt(N,20),PTS+3/25/TB,PTS)'", "-fps_mode", "vfr"))])
def test_a_proxy_shows_the_same_frame_everywhere(tmp_path, name, rate, more):
    ffmpeg("-f", "lavfi", "-i", f"color=black:s=2560x1440:r={rate},format=yuv420p,geq=lum='16+N*3':cb=128:cr=128", *more, "-frames:v", 60,
           "-c:v", "libx264", "-preset", "ultrafast", "-crf", 8, "-g", 20, tmp_path / name)
    item, seen = probe(str(tmp_path / name)), []
    assert proxies.possible(item) and not proxies.find(item, tmp_path / "p")
    path = proxies.make(item, tmp_path / "p", progress=seen.append)
    assert path == proxies.find(item, tmp_path / "p") and seen == sorted(seen) and seen[-1] > 0.9
    for grid in (item.rate, Fraction(24), Fraction(60)):
        small, whole = proxies.ProxyReader(path, grid), VideoReader(item.path, grid)
        for n in (0, 1, 19, 20, 21, 23, 25, 47, 46, 3):
            a, b = small.read(n, 4), whole.read(n)
            assert round(level(a)) == round(level(b)), (grid, n)
            assert (a.width, a.height, a.rotation, a.matrix) == (b.width, b.height, b.rotation, b.matrix)
            assert a.planes[0][:2] == (1280, 720)
        small.close()
        whole.close()


def test_proxy_of_a_phone_video_stays_upright(tmp_path, render):
    ffmpeg("-f", "lavfi", "-i", "color=red:s=2560x720:r=10:d=0.5", "-f", "lavfi", "-i", "color=blue:s=2560x720:r=10:d=0.5",
           "-filter_complex", "vstack", "-c:v", "libx264", "-crf", 5, tmp_path / "flat.mp4")
    ffmpeg("-display_rotation", 90, "-i", tmp_path / "flat.mp4", "-c", "copy", tmp_path / "r.mp4")
    item = probe(str(tmp_path / "r.mp4"))
    path = proxies.make(item, tmp_path / "p")
    whole, small = VideoReader(item.path, item.rate), proxies.ProxyReader(path, item.rate)
    a, b = render(whole.read(0), 90, 160), render(small.read(0), 90, 160)
    assert np.abs(a.astype(int) - b).mean() < 3
    whole.close()
    small.close()


def test_proxies_in_a_scene_and_when_they_are_damaged(tmp_path):
    item = big(tmp_path / "big.mp4")
    path = proxies.make(item, tmp_path / "p")
    scene = Scene.of_media(item)
    assert scene.proxies == {}  # what exports get

    def size(scene, n):
        video = SceneVideo(scene, FrameCache(10_000_000))
        picture = video.read(n).layers[0].picture
        video.close()
        assert round(level(picture)) == n
        return picture.planes[0][0]
    assert size(scene, 30) == 2560 and size(replace(scene, proxies={item.id: path}), 30) == 1280
    inside = P.Sequence("Inside", tracks=scene.tracks)
    outer = replace(scene, tracks=(P.Track("video", "V1", (P.Clip(inside.id, 0, 60, role="sequence"),)),), sequences={inside.id: inside},
                    proxies={item.id: path})
    video = SceneVideo(outer)
    assert video.read(12).layers[0].picture.layers[0].picture.planes[0][0] == 1280
    video.close()
    with open(path, "r+b") as f:
        f.truncate(2000)
    assert size(replace(scene, proxies={item.id: path}), 30) == 2560
    os.unlink(path)
    assert size(replace(scene, proxies={item.id: path}), 31) == 2560


def test_proxies_are_not_left_half_made_or_out_of_date(tmp_path):
    item = big(tmp_path / "big.mp4")
    calls = iter(range(1000))
    assert proxies.make(item, tmp_path / "p", lambda: next(calls) > 10) == ""
    assert list((tmp_path / "p").iterdir()) == []
    proxies.make(item, tmp_path / "p")
    os.utime(item.path, (1, 1))
    assert proxies.find(item, tmp_path / "p") == ""
    for other in (replace(item, alpha=True), replace(item, width=1280, height=720), replace(item, kind="image")):
        assert not proxies.possible(other)


def test_idle_large_files_are_closed_to_save_memory(tmp_path, monkeypatch):
    item = big(tmp_path / "big.mp4")
    items = [replace(item, id=str(i), path=item.path.replace("big", f"big{i}")) for i in range(4)]
    for i in items:
        os.link(item.path, i.path)
    clips = tuple(P.Clip(m.id, n * 5, 5) for n, m in enumerate(items))
    video = SceneVideo(Scene((P.Track("video", "V1", clips),), {m.id: m for m in items}, 1920, 1080, Fraction(30)))
    monkeypatch.setattr(SceneVideo, "MOST_PIXELS", 2 * 2560 * 1440)
    for n in range(20):
        assert round(level(video.read(n).layers[0].picture)) == n % 5
        assert len(video._slots) <= 2
    video.close()


def test_a_fault_while_reading_stops_the_export(tmp_path, app, monkeypatch):
    from PySide6.QtGui import QOffscreenSurface

    from framewright.export.exporter import ExportSettings, export
    surface = QOffscreenSurface()
    surface.create()
    item, works = probe(make_numbered(tmp_path / "a.mp4", 60, Fraction(30))), SceneVideo.read

    def read(self, frame, *args, **more):
        if frame == 20:
            raise OSError("drive removed")
        return works(self, frame, *args, **more)
    monkeypatch.setattr(SceneVideo, "read", read)
    with pytest.raises(OSError, match="drive removed"):
        export(Scene.of_media(item), ExportSettings(tmp_path / "out.mp4", 320, 180, Fraction(30), hardware=False), surface)
    assert [f.name for f in tmp_path.iterdir()] == ["a.mp4"]


def plane_width(w):
    frame = w.viewer.preview._picture
    return frame.layers[-1].picture.planes[0][0] if frame and frame.layers else 0


def test_making_using_and_deleting_proxies_in_the_window(window, tmp_path, monkeypatch):  # noqa: F811
    w = window
    big(tmp_path / "big.mp4")
    w.import_paths([tmp_path / "big.mp4"])
    wait(lambda: w.project.media)
    item = w.project.media[0]
    w._append([item])
    w.viewer.seek(25)
    wait(lambda: plane_width(w) == 2560)
    assert w.viewer.proxies.isHidden()
    w.make_proxies()
    wait(lambda: plane_width(w) == 1280, 60)
    wait(lambda: w._stop_task is None)
    assert w.viewer.player.position == 25 and round(level(w.viewer.preview._picture.layers[-1].picture)) == 25
    assert not w.viewer.proxies.isHidden() and not w._large() and "proxy" in w.media.list.item(0).toolTip()
    assert Scene.of_main(w.project, strict=True).proxies == {}  # what is exported
    w.viewer.proxies.click()
    wait(lambda: plane_width(w) == 2560)
    assert w.settings.value("use/proxies", True, bool) is False
    w.viewer.proxies.click()
    wait(lambda: plane_width(w) == 1280)
    w._select(item)
    wait(lambda: plane_width(w) == 1280)
    w.show_timeline()

    w._use(P.Project(media=[item], tracks=w.project.tracks, width=1920, height=1080), None)  # opened again later
    wait(lambda: item.id in w.media.proxies)
    monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.StandardButton.Yes)
    w.delete_proxies()
    wait(lambda: plane_width(w) == 2560)
    assert not list((w.cache / "proxies").iterdir()) and w.viewer.proxies.isHidden() and w._large() == [item]


def test_cancelling_and_the_media_menu(window, tmp_path, monkeypatch):  # noqa: F811
    w = window
    big(tmp_path / "big.mp4", 30, 300)
    w.import_paths([tmp_path / "big.mp4"])
    wait(lambda: w.project.media)
    seen = {}

    class Menu(QMenu):
        def exec(self, *_):
            seen.update({a.text(): a for a in self.actions()})
    monkeypatch.setattr("framewright.ui.panels.QMenu", Menu)
    w.media.list.setCurrentRow(0)
    w.media._menu(w.media.list.visualItemRect(w.media.list.item(0)).center())
    seen["Make proxy for smooth playback"].trigger()
    assert w._stop_task
    w.task_progress.cancel.emit()
    wait(lambda: w._stop_task is None)
    assert not w.media.proxies and not list((w.cache / "proxies").glob("*"))


def test_advice_when_playback_cannot_keep_up(window, tmp_path, monkeypatch):  # noqa: F811
    w = window
    big(tmp_path / "big.mp4", 30, 200)
    w.import_paths([tmp_path / "big.mp4"])
    wait(lambda: w.project.media)
    w._append(w.project.media)
    works = SceneVideo.read

    def slow(*args, **more):
        import time
        time.sleep(0.15)
        return works(*args, **more)
    monkeypatch.setattr(SceneVideo, "read", slow)
    w.viewer.seek(0)
    w.viewer.player.play()
    wait(lambda: "Make proxies" in w.statusBar().currentMessage(), 8)
    w.viewer.player.pause()


def test_switching_graphics_card_decoding(window, tmp_path):  # noqa: F811
    w = window
    big(tmp_path / "big.mp4")
    w.import_paths([tmp_path / "big.mp4"])
    wait(lambda: w.project.media)
    w._append(w.project.media)
    w.viewer.seek(9)
    wait(lambda: plane_width(w) == 2560)
    w.use_hardware.trigger()
    assert decode.HARDWARE["device"] == ""
    wait(lambda: w.viewer.player.video.source and w.viewer.player.video.source._slots and w.viewer.player.video.source._slots[0].reader)
    assert w.viewer.player.position == 9 and w.viewer.player.video.source._slots[0].reader.hardware == ""
    w.use_hardware.trigger()
    assert decode.HARDWARE["device"] == DECODER
