import random
import threading
from fractions import Fraction

import numpy as np
import pytest
from PySide6.QtGui import QColor, QImage

from conftest import close, ffmpeg, make_numbered, picture_number
from framewright.media.decode import AUDIO_RATE, AudioReader, VideoReader, image_picture
from framewright.media.previews import thumbnail, waveform
from framewright.media.probe import MediaError, probe

NTSC = Fraction(30000, 1001)


@pytest.mark.parametrize("name,rate,codec,options", [
    ("ntsc.mp4", NTSC, "libx264", {"g": "250", "bf": "3"}),
    ("ntsc.mkv", NTSC, "libx264", {"g": "250", "bf": "3"}),  # millisecond timestamps
    ("film.mov", Fraction(24000, 1001), "libx265", {"x265-params": "log-level=error"}),
    ("fast.mp4", Fraction(60), "libx264", {"g": "30"}),
    ("pal.ts", Fraction(25), "libx264", {"g": "50", "bf": "2"}),  # non-zero start time, no index
    ("av1.webm", Fraction(30), "libsvtav1", {"preset": "8", "crf": "15"}),
])
def test_every_seek_lands_on_the_exact_frame(tmp_path, name, rate, codec, options):
    path = make_numbered(tmp_path / name, 400, rate, codec, options, audio=name == "pal.ts")
    item = probe(path)
    assert (item.kind, item.rate, item.frames) == ("video", rate, 400)
    reader = VideoReader(path, item.rate)
    rng = random.Random(1)
    order = [0, 399, 0, 398, 1, *range(90, 130), *range(130, 120, -1), *(rng.randrange(400) for _ in range(25))]
    assert [picture_number(reader.read(n)) for n in order] == order
    assert picture_number(reader.read(200, divisor=2)) == 200
    reader.close()


@pytest.mark.parametrize("name", ["av.mp4", "av.ts", "av.mkv"])
def test_audio_is_sample_aligned_with_picture(tmp_path, name):
    path = make_numbered(tmp_path / name, 150, Fraction(30), audio=True)
    reader = AudioReader(path)
    for start in (0, 48000, 100_000, 30_000, 0):
        reader.seek(start)
        data = []
        while sum(map(len, data)) < 60_000:
            data.append(reader.read())
        loud = np.flatnonzero(np.abs(np.concatenate(data)[:, 0]) > 0.3) + start
        first_beep = -(-start // 48000) * 48000
        assert abs(int(loud[0]) - first_beep) < 60 or start % 48000 < 2400  # about 1 ms
    assert np.array_equal(data[0][:, 0], data[0][:, 1])
    reader.close()


def test_audio_resampling_and_length(tmp_path):
    for name, args in (("a.mp3", []), ("a.flac", []), ("a.wav", ["-ac", 6]), ("a.ogg", ["-c:a", "libopus", "-ar", 48000])):
        ffmpeg("-f", "lavfi", "-i", "sine=440:r=44100:d=3", *args, tmp_path / name)
        item = probe(str(tmp_path / name))
        assert item.kind == "audio" and abs(item.duration - 3) < 0.1
        reader = AudioReader(item.path)
        total = 0
        while (data := reader.read()) is not None:
            total += len(data)
        assert abs(total - 3 * AUDIO_RATE) < 5000, name
        reader.close()


def test_music_with_cover_art_is_audio(tmp_path):
    ffmpeg("-f", "lavfi", "-i", "sine=d=1", "-f", "lavfi", "-i", "color=red:s=64x64:d=1", "-map", 0, "-map", 1,
           "-frames:v", 1, "-c:v", "mjpeg", "-disposition:v", "attached_pic", tmp_path / "song.mp3")
    assert probe(str(tmp_path / "song.mp3")).kind == "audio"


def test_unknown_duration_is_measured(tmp_path):
    ffmpeg("-f", "lavfi", "-i", "testsrc=s=160x90:r=25:d=4", "-c:v", "libvpx", "-live", 1, tmp_path / "live.webm")
    assert abs(probe(str(tmp_path / "live.webm")).duration - 4) < 0.1


def test_unreadable_files_report_errors(tmp_path):
    for name in ("junk.mp4", "junk.png", "empty.mp3"):
        (tmp_path / name).write_bytes(b"" if "empty" in name else b"not media" * 500)
        with pytest.raises(MediaError) as e:
            probe(str(tmp_path / name))
        assert str(e.value)
    with pytest.raises(MediaError):
        probe(str(tmp_path / "absent.mp4"))


def test_damaged_video_keeps_playing(tmp_path):
    path = make_numbered(tmp_path / "x.ts", 300, Fraction(25), options={"g": "25"})
    data = bytearray(open(path, "rb").read())
    middle = len(data) // 2
    data[middle:middle + 3000] = bytes(3000)
    open(path, "wb").write(data)
    reader = VideoReader(path, Fraction(25))
    assert picture_number(reader.read(10)) == 10 and picture_number(reader.read(290)) == 290


# --- rendering -------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("matrix", ["bt601", "bt709", "bt2020"])
@pytest.mark.parametrize("full", [False, True])
@pytest.mark.parametrize("fmt", ["yuv420p", "yuv444p", "yuv420p10le"])
def test_colours(tmp_path, render, matrix, full, fmt):
    color = (200, 60, 30)
    space = {"bt601": "smpte170m", "bt709": "bt709", "bt2020": "bt2020nc"}[matrix]
    span = "pc" if full else "tv"
    ffmpeg("-f", "lavfi", "-i", "color=0xC83C1E:s=128x72:r=10:d=0.5", "-vf",
           f"format=gbrp,scale=out_color_matrix={matrix}:out_range={span},format={fmt}",
           "-c:v", "libx264", "-qp", 1, "-colorspace", space, "-color_range", span, tmp_path / "c.mp4")
    reader = VideoReader(str(tmp_path / "c.mp4"), Fraction(10))
    for divisor in (1, 2):
        assert close(render(reader.read(0, divisor), 128, 72)[36, 64], color), divisor


@pytest.mark.parametrize("turn", [90, 180, 270])
def test_rotated_phone_video(tmp_path, render, turn):
    # Red on top, blue below, stored sideways with a display matrix that puts it upright again.
    ffmpeg("-f", "lavfi", "-i", "color=red:s=90x80:r=10:d=0.5", "-f", "lavfi", "-i", "color=blue:s=90x80:r=10:d=0.5",
           "-filter_complex", f"vstack,rotate={turn}*PI/180:ow={'90:oh=160' if turn == 180 else '160:oh=90'}",
           "-c:v", "libx264", "-crf", 5, tmp_path / "flat.mp4")
    ffmpeg("-display_rotation", turn, "-i", tmp_path / "flat.mp4", "-c", "copy", tmp_path / "r.mp4")
    item = probe(str(tmp_path / "r.mp4"))
    assert (item.width, item.height) == (90, 160)
    image = render(VideoReader(item.path, item.rate).read(0), 90, 160)
    assert image[20, 45, 0] > 200 and image[20, 45, 2] < 60
    assert image[140, 45, 2] > 200 and image[140, 45, 0] < 60
    small = thumbnail(item, tmp_path / "cache")
    assert (small.width(), small.height()) == (60, 108)
    assert QColor(small.pixel(30, 10)).red() > 200 and QColor(small.pixel(30, 98)).blue() > 200


def test_non_square_pixels_and_letterbox(tmp_path, render):
    ffmpeg("-f", "lavfi", "-i", "color=white:s=720x576:r=25:d=0.2", "-vf", "setsar=64/45", "-c:v", "libx264",
           tmp_path / "dv.mp4")
    item = probe(str(tmp_path / "dv.mp4"))
    assert (item.width, item.height) == (1024, 576)
    image = render(VideoReader(item.path, item.rate).read(0), 1024, 776)
    assert image[50].max() == 0 and image[388, 5].min() > 240 and image[388, 1018].min() > 240 and image[740].max() == 0


def test_odd_sizes_and_transparent_images(tmp_path, render):
    image = QImage(33, 17, QImage.Format.Format_ARGB32)
    image.fill(QColor(0, 255, 0, 128))
    image.save(str(tmp_path / "a.png"))
    item = probe(str(tmp_path / "a.png"))
    assert (item.kind, item.width, item.height) == ("image", 33, 17)
    assert close(render(image_picture(item.path), 33, 17)[8, 16], (0, 128, 0))
    ffmpeg("-i", tmp_path / "a.png", "-c:v", "qtrle", tmp_path / "a.mov")
    assert close(render(VideoReader(str(tmp_path / "a.mov"), Fraction(25)).read(0), 33, 17)[8, 16], (0, 128, 0))


def test_waveform_levels_cache_and_cancel(tmp_path):
    item = probe(make_numbered(tmp_path / "w.mp4", 90, Fraction(30), audio=True))
    cache = tmp_path / "cache"
    cancel = threading.Event()
    cancel.set()
    assert waveform(item, cache, cancel) is None and not list(cache.glob("*.npy"))
    peaks = waveform(item, cache, threading.Event())
    assert abs(len(peaks) - 300) <= 5
    assert all(peaks[s * 100 + 2] > 180 and peaks[s * 100 + 50] < 10 for s in range(3))
    assert np.array_equal(peaks, waveform(item, cache, cancel))  # second time comes from the cache
