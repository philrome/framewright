"""Searching, hearing and adding sounds, photos and videos from the internet, against a small server on this computer."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from conftest import ffmpeg
from PySide6.QtGui import QGuiApplication
from test_tools import editor, go, media, wait, window  # noqa: F401

from framewright.core import project as P
from framewright.media import online
from framewright.playback.listener import Listener


@pytest.fixture
def server(tmp_path, monkeypatch):
    ffmpeg("-f", "lavfi", "-i", "sine=d=3", tmp_path / "song.mp3")
    song = (tmp_path / "song.mp3").read_bytes()
    ffmpeg("-f", "lavfi", "-i", "color=red:s=200x100", "-frames:v", "1", tmp_path / "red.png")
    ffmpeg("-f", "lavfi", "-i", "color=blue:s=320x180:r=30:d=2", "-f", "lavfi", "-i", "sine=d=2", tmp_path / "blue.webm")
    picture, film = (tmp_path / "red.png").read_bytes(), (tmp_path / "blue.webm").read_bytes()
    asked = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            asked.append((self.path, self.headers["User-Agent"]))
            if self.path.startswith("/commons"):
                def file(i, name, licence="CC BY 4.0", w=640, h=360, size=1000, **more):
                    texts = {"LicenseShortName": licence, "LicenseUrl": "https://cc.test/by", "Artist": '<a href="//x">Ann &amp; Bo</a>'}
                    return {"pageid": i, "index": 9 - i, "title": f"File:{name}", "videoinfo": [{
                        "url": f"{base}/{name}?utm=1", "thumburl": f"{base}/thumb.png?utm=1", "descriptionurl": "https://c.test/1", "width": w, "height": h, "size": size,
                        "duration": 2, "extmetadata": {n: {"value": v} for n, v in texts.items()}, "derivatives": [
                            {"transcodekey": f"{n}.vp9.webm", "src": f"{base}/{n}.webm", "width": n_w, "height": n_h, "bandwidth": 8000}
                            for n, n_w, n_h in (("2160p", 3840, 2160), ("1080p", 1920, 1080), ("720p", 1280, 720))], **more}]}
                still = "bitmap" in self.path
                body = {"error": {"code": "cirrussearch-too-busy-error"}} if "busy" in self.path else {"query": {"pages": [
                    file(1, "Sea.webm") if not still else file(1, "Sea.jpg", w=1600, h=900), file(7, "Tiny.webm", w=320, h=180), file(2, "Shared.webm", "CC BY-SA 4.0"), file(3, "Own.webm", "Copyrighted"),
                    file(4, "Huge.ogv", "CC0", 3840, 2160), file(5, "Old.webm", "Public domain"), file(6, "Silent.gif", "CC BY-NC 2.0")]}, "continue": {}}
                data = json.dumps(body).encode()
            elif self.path.endswith((".png", ".jpg")):
                data = picture
            elif self.path.endswith(".webm"):
                data = film
            elif self.path.startswith("/photos"):
                body = {"results": [{"id": f"p{i}", "title": f"File:Photo {i}", "creator": "WP", "url": f"{base}/{i}.{x}", "license": "cc0", "attribution": "By WP.",
                                     "thumbnail": f"{base}/{i}.png", "width": 2048, "height": 1365} for i, x in enumerate(("jpg", "svg", "png"))], "page_count": 1}
                data = json.dumps(body).encode()
            elif self.path.startswith("/api"):
                def one(i, **more):
                    return {"id": f"aa-{i}", "title": f"Song {i}", "creator": "Some: One", "url": f"{base}/song{i}.mp3", "duration": 3000, "license": "by",
                            "attribution": f"Song {i} by Some One is licensed under CC BY 4.0.", "filetype": "mp32", "foreign_landing_url": "https://x.test/1", **more}
                body = {"results": [one(1), one(2, license="by-nc"), one(3, url="file:///c:/x.mp3"), one(4, license="cc0", title=None)], "page_count": 2}
                data = b"<html>" if "q=broken" in self.path else json.dumps(body).encode()
            elif self.path == "/away.mp3":
                self.send_response(302)
                self.send_header("Location", "ftp://example.test/x.mp3")
                self.end_headers()
                return
            elif self.path == "/gone.mp3":
                self.send_error(404)
                return
            else:
                data = song
            self.send_response(200)
            self.send_header("Content-Length", str(len(data) + (500 if self.path == "/short.mp3" else 0)))
            self.end_headers()
            self.wfile.write(data)
    http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    base = f"http://127.0.0.1:{http.server_port}"
    threading.Thread(target=http.serve_forever, daemon=True).start()
    monkeypatch.setattr(online, "API", f"{base}/api/")
    monkeypatch.setattr(online, "PHOTOS", f"{base}/photos/")
    monkeypatch.setattr(online, "COMMONS", f"{base}/commons")
    monkeypatch.setattr(online, "SCHEMES", ("http",))
    monkeypatch.setattr(online, "WAIT", 0)
    yield base, asked
    http.shutdown()


def sound(url, **more):
    return online.Found(**{"id": "ab-12", "title": 'A/B: "C"?', "creator": "Me", "url": url, "seconds": 3, "licence": "cc0", "credit": "Me", **more})


def test_search_keeps_only_what_is_free(server):
    found, more = online.search("happy song", "music", 1)
    assert [f.title for f in found] == ["Song 1", "Untitled"] and more and found[0].extension == "mp3"
    assert "https://x.test/1" in found[0].credit
    path, agent = server[1][0]
    assert "q=happy+song" in path and "license=cc0%2Cpdm%2Cby" in path and agent == "Framewright (video editor)"
    assert not online.search("x", "sound", 2)[1]
    with pytest.raises(online.OnlineError, match="understood"):
        online.search("broken", "music")


def test_download(server, tmp_path, monkeypatch):
    base, folder, shares = server[0], tmp_path / "Music" / "new", []
    path = online.download(sound(f"{base}/a.mp3"), folder, progress=shares.append)
    assert path.name == "A B C - Me (ab12).mp3" and path.read_bytes() == (tmp_path / "song.mp3").read_bytes() and shares[-1] == 1
    count = len(server[1])
    assert online.download(sound(f"{base}/a.mp3"), folder) == path and len(server[1]) == count  # not fetched twice
    for name, text in (("gone", "no longer"), ("short", "lost"), ("away", "safe")):
        with pytest.raises(online.OnlineError, match=text):
            online.download(sound(f"{base}/{name}.mp3", id=name), folder)
    assert online.download(sound(f"{base}/b.mp3", id="b"), folder, cancelled=lambda: True) is None
    with pytest.raises(online.OnlineError, match="safe"):
        online.download(sound("file:///c:/windows/win.ini", id="c"), folder)
    monkeypatch.setattr(online, "MOST", 1000)
    with pytest.raises(online.OnlineError, match="large"):
        online.download(sound(f"{base}/d.mp3", id="d"), folder)
    assert [p.name for p in folder.iterdir()] == [path.name]  # nothing half finished is left
    monkeypatch.setattr(online, "SCHEMES", ("https",))
    with pytest.raises(online.OnlineError, match="connection"):
        online.search("x", "music") if monkeypatch.setattr(online, "API", "https://127.0.0.1:9/") is None else None


def test_listen_while_it_arrives(server):
    listener = Listener()
    listener.start(f"{server[0]}/song.mp3", 0.0)
    wait(lambda: listener.poll()[0] == "playing")
    wait(lambda: listener.poll()[1] > 0.3)
    listener.start(f"{server[0]}/gone.mp3", 0.0)
    wait(lambda: listener.poll()[0] == "failed")
    listener.start(f"{server[0]}/song.mp3", 0.0)
    wait(lambda: listener.poll()[0] == "ended")
    listener.stop()
    assert listener.poll()[0] == ""


def test_search_listen_and_add_in_the_window(server, editor, tmp_path):  # noqa: F811
    w, panel = editor, editor.online
    w.music_folder = tmp_path / "Music"
    w.library.tabs["Audio"].click()
    wait(lambda: panel.rows.count() == 2)
    panel.browse.setCurrentIndex(panel.browse.findText("Calm"))
    panel.browse.activated.emit(panel.browse.currentIndex())
    wait(lambda: panel.more.isVisible() and panel.rows.count() == 2)
    assert "q=Calm" in server[1][-1][0]
    panel.more.click()
    wait(lambda: panel.rows.count() == 4 and not panel.more.isVisible())
    row = panel.rows.itemAt(0).widget()
    row.play.click()
    wait(lambda: " of " in row.note.text())
    row.play.click()
    assert row.note.text() == row.about and panel.playing is None
    go(w, 20)
    before = [t for t in w.project.tracks if t.kind == "audio" for c in t.clips]
    row.add.click()
    wait(lambda: not panel.busy)
    item = next(m for m in w.project.media if m.credit)
    placed = [c for t in w.project.tracks for c in t.clips if c.media == item.id]
    assert len(placed) == 1 and placed[0].start == 20 and w.timeline.selection == {placed[0].id}
    assert all(t in w.project.tracks or t.clips in [x.clips for x in w.project.tracks] for t in before)  # nothing was overwritten
    row.add.click()
    wait(lambda: not panel.busy and sum(c.media == item.id for t in w.project.tracks for c in t.clips) == 2)
    assert sum(bool(m.credit) for m in w.project.media) == 1
    w.copy_credits()
    assert QGuiApplication.clipboard().text() == item.credit
    assert P.from_dict(P.to_dict(w.project)).media[-1].credit == item.credit
    panel.search.setText("broken")
    panel.find()
    wait(lambda: "understood" in panel.state.text())
    assert panel.more.text() == "Try again"
    panel.own_wanted.emit()
    assert w.media.isVisible() and item.name in [w.media._media(r).name for r in w.media._rows() if not r.isHidden()]
    assert not w.warnings


def test_search_photos_and_videos(server):
    base = server[0]
    found, more = online.search("sea", "photo")
    assert [(f.title, f.extension, f.thumb) for f in found] == [("Photo 0", "jpg", f"{base}/0.png"), ("Photo 2", "png", f"{base}/2.png")] and not more
    found, more = online.search("sea", "video")
    assert more and [(f.title, f.licence, f.url, f.width) for f in found] == [  # in the order of the search, without what has to be shared alike
        ("Old", "pdm", f"{base}/Old.webm", 640), ("Huge", "cc0", f"{base}/1080p.webm", 1920), ("Sea", "by", f"{base}/Sea.webm", 640)]
    assert found[2].credit == '"Sea" by Ann & Bo is licensed under CC BY 4.0. https://cc.test/by Found at https://c.test/1'
    assert "haslicense" in server[1][-1][0] and "filetype%3Avideo" in server[1][-1][0]
    assert [(f.title, f.extension) for f in online.search("sea", "photos")[0]] == [("Sea", "jpg")]
    with pytest.raises(online.OnlineError, match="busy"):
        online.search("busy", "video")


def test_stock_in_the_window(server, editor, tmp_path):  # noqa: F811
    w, panel = editor, editor.stock
    w.stock_folder = tmp_path / "Stock"
    w.library.tabs["Stock"].click()
    wait(lambda: panel.list.count() == 2)

    def shown(row, red):
        c = row.icon().pixmap(panel.TILE).toImage().pixelColor(40, 40)
        return (c.red() > 200 and c.blue() < 60) == red
    wait(lambda: all(shown(panel.list.item(i), True) for i in range(2)))
    go(w, 20)
    before = {c.id: c for t in w.project.tracks for c in t.clips}
    panel.list.itemActivated.emit(panel.list.item(0))
    wait(lambda: not panel.busy)
    now = {c.id: c for t in w.project.tracks for c in t.clips}
    assert all(now.get(i) == c for i, c in before.items())  # nothing was overwritten
    photo, = (c for i, c in now.items() if i not in before)
    assert photo.start == 20 and w.timeline.selection == {photo.id} and w.project.media[-1].kind == "image"
    next(b for b in panel.kinds.buttons() if b.text() == "Videos").click()
    wait(lambda: panel.list.count() == 3)
    assert panel.list.item(2).text() == "0:02  Sea"
    panel.list.itemActivated.emit(panel.list.item(2))
    wait(lambda: not panel.busy)
    film = w.project.media[-1]
    clips = [(t.kind, c) for t in w.project.tracks for c in t.clips if c.media == film.id]
    assert sorted(k for k, _ in clips) == ["audio", "video"] and clips[0][1].link == clips[1][1].link != "" and {c.start for _, c in clips} == {20}
    w.copy_credits()
    assert "By WP." in QGuiApplication.clipboard().text() and "Ann & Bo" in QGuiApplication.clipboard().text()
    w._step_history(w.history.undo)
    assert not [c for t in w.project.tracks for c in t.clips if c.media == film.id]
    assert not w.warnings
