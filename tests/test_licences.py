"""The app may be shared freely only while nothing in it is GPL."""
import importlib.util
import subprocess
from pathlib import Path

import av
import pytest

from framewright.export.exporter import ENCODERS, ExportSettings, export, pick_encoder
from framewright.media.probe import probe
from test_export import R, edit, long, surface  # noqa: F401

spec = importlib.util.spec_from_file_location("free_ffmpeg", Path(__file__).parents[1] / "installer/ffmpeg.py")
ffmpeg = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ffmpeg)


def test_ffmpeg_has_no_gpl_parts():
    assert ffmpeg.problem() == ""
    assert not {name for names in ENCODERS.values() for name in names} & {"libx264", "libx265"}


@pytest.mark.parametrize("codec,encoder,reads_as", [("H.264", "libopenh264", "h264"), ("H.265", "libkvazaar", "hevc"), ("AV1", "libsvtav1", "av1")])
def test_every_codec_without_a_graphics_card(long, surface, tmp_path, codec, encoder, reads_as):  # noqa: F811
    settings = ExportSettings(tmp_path / "x.mp4", 320, 180, R, codec, hardware=False)
    assert pick_encoder(settings) == encoder == export(edit(long), settings, surface)
    item = probe(str(settings.path))
    assert (item.width, item.height, item.rate, item.frames) == (320, 180, R, 110)
    with av.open(item.path) as file:
        c = file.streams.video[0].codec_context
        assert reads_as in c.name or "av1" in c.name or "dav1d" in c.name
        assert codec != "H.265" or c.codec_tag == "hvc1"
        assert (c.colorspace, c.color_primaries, c.color_trc, c.color_range) == (1, 1, 1, 1)


def test_the_portrait_size_is_exact_without_a_graphics_card(long, surface, tmp_path):  # noqa: F811
    """1350 is not a multiple of 8, which the H.265 encoder asks for."""
    settings = ExportSettings(tmp_path / "x.mov", 1080, 1350, R, "H.265", hardware=False)
    export(edit(long), settings, surface)
    item = probe(str(settings.path))
    assert (item.width, item.height, item.frames) == (1080, 1350, 110)
    shown = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v", "-show_entries", "stream=width,height,codec_tag_string", "-of", "csv=p=0",
                            str(settings.path)], capture_output=True, text=True).stdout.strip()
    assert shown == "hvc1,1080,1350"
    data = settings.path.read_bytes()
    at = data.index(b"tkhd") + 4 + 76  # what players that do not look into the video go by
    assert [int.from_bytes(data[at + i:at + i + 2]) for i in (0, 4)] == [1080, 1350]
