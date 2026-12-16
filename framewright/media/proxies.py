"""Proxies: small copies of large footage that are light to play. Only the preview uses them.

They keep the times of the original's frames, so the same position shows the same frame, and are all keyframes, so any
frame can be reached at once. The size and rotation of the original are in the comment tag.
"""
import os
from dataclasses import replace
from fractions import Fraction
from pathlib import Path

import av

from ..core.project import MediaItem
from .decode import Picture, VideoReader
from .previews import cache_file

LONGEST = 1280
LARGE = 2560 * 1440  # pixels from which a proxy is worth suggesting
CLOCK = 90_000


def possible(item: MediaItem) -> bool:
    return item.kind == "video" and not item.alpha and not item.missing and max(item.width, item.height) > LONGEST


def find(item: MediaItem, folder: Path) -> str:
    """The finished proxy of this exact file, or nothing."""
    if not possible(item):
        return ""
    file = cache_file(folder, item, ".mp4")
    return str(file) if file.exists() else ""


def make(item: MediaItem, folder: Path, cancelled=lambda: False, progress=lambda done: None) -> str:
    """Write the proxy and return its path, or nothing if it was cancelled."""
    file = cache_file(folder, item, ".mp4")
    part = file.with_suffix(".part.mp4")
    reader = VideoReader(item.path, item.rate)
    try:
        with av.open(str(part), "w") as out:
            stream, last, length = None, -1, float(item.frames / item.rate)
            for time, frame in reader.all():
                if cancelled():
                    break
                if stream is None:
                    shape = reader.shape(frame)
                    shrink = LONGEST / max(shape.width, shape.height)
                    size = [max(2, round(side * shrink / 2) * 2) for side in (shape.width, shape.height)]
                    stream = out.add_stream("libopenh264", rate=item.rate, options={"coder": "cavlc", "loopfilter": "0"})  # quick to decode
                    c = stream.cctx
                    (c.width, c.height), c.pix_fmt, c.gop_size, c.time_base = size, "yuv420p", 1, Fraction(1, CLOCK)
                    c.bit_rate = round(size[0] * size[1] * min(60, float(item.rate)))  # a bit for each pixel, about 27 Mbps
                    c.colorspace = {"bt601": 6, "bt709": 1, "bt2020": 9}[shape.matrix]
                    c.color_range, c.color_trc = 2 if shape.full_range else 1, int(frame.color_trc)
                    out.metadata["comment"] = f"{shape.width} {shape.height} {shape.rotation}"
                small = frame.reformat(*size, "yuv420p")
                small.pts = last = max(last + 1, round(time * CLOCK))
                small.time_base = Fraction(1, CLOCK)
                small.pict_type = 0
                out.mux(stream.encode(small))
                progress(min(1.0, time / length))
            if stream:
                out.mux(stream.encode())
        if cancelled() or stream is None:
            return ""
        os.replace(part, file)
        return str(file)
    finally:
        reader.close()
        part.unlink(missing_ok=True)


class ProxyReader(VideoReader):
    """Gives the pictures of a proxy the size and rotation of the original, so everything drawn with them stays in place."""

    def read(self, index: int, divisor: int = 1) -> Picture:
        return super().read(index, 1)  # it is small already

    def _convert(self, frame, divisor: int) -> Picture:
        width, height, rotation = self.container.metadata["comment"].split()
        return replace(super()._convert(frame, divisor), width=int(width), height=int(height), rotation=float(rotation))
