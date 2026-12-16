"""Identify a file and describe it as a MediaItem."""
import os
from fractions import Fraction
from pathlib import Path

import av
from av.stream import Disposition
from PySide6.QtGui import QImage, QImageReader

from ..core.project import MediaItem
from ..core.timebase import snap_rate

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".bmp", ".webp", ".tif", ".tiff", ".svg"}
VIDEO_EXT = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v", ".mpg", ".mpeg", ".mts", ".m2ts", ".ts", ".wmv", ".flv",
             ".3gp", ".mxf", ".ogv", ".gif"}
AUDIO_EXT = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".opus", ".wma", ".aif", ".aiff"}
MEDIA_EXT = IMAGE_EXT | VIDEO_EXT | AUDIO_EXT
MAX_IMAGE = 8192  # longest side kept in memory, within the texture limit of any card that runs OpenGL 3.3


class MediaError(Exception):
    """A message that is safe to show to the user."""


def load_image(path: str) -> QImage:
    reader = QImageReader(path)
    reader.setDecideFormatFromContent(True)
    reader.setAutoTransform(True)  # honour camera rotation
    reader.setAllocationLimit(2048)
    size = reader.size()
    longest = max(size.width(), size.height())
    if longest > MAX_IMAGE:
        reader.setScaledSize(size * (MAX_IMAGE / longest))
    image = reader.read()
    if image.isNull():
        raise MediaError(reader.errorString())
    return image


def video_stream(container):
    """The first real video stream. Cover art in music files does not count."""
    return next((s for s in container.streams.video if not s.disposition & Disposition.attached_pic), None)


def _measure_duration(path: str, index: int) -> float:
    """For files that do not state their length: read through the packets without decoding."""
    first, last = None, 0
    with av.open(path) as container:
        stream = container.streams[index]
        for packet in container.demux(stream):
            if packet.pts is not None:
                first = packet.pts if first is None else min(first, packet.pts)
                last = max(last, packet.pts + (packet.duration or 0))
        return float((last - (first or 0)) * stream.time_base)


def _describe_video(item: MediaItem, container, stream):
    item.video_codec = stream.cctx.name
    rates = [r for r in (stream.average_rate, stream.guessed_rate) if r and r <= 240]  # some report a clock rate
    item.rate = snap_rate(Fraction(rates[0])) if rates else Fraction(30)
    frame = next(container.decode(stream), None)
    if frame is None:
        raise MediaError("the video stream contains no readable frames")
    item.alpha = frame.format.name == "pal8" or any(c.is_alpha for c in frame.format.components)
    width = round(frame.width * (stream.sample_aspect_ratio or 1))
    turned = frame.rotation % 180 == 90
    item.width, item.height = (frame.height, width) if turned else (width, frame.height)


def probe(path: str) -> MediaItem:
    path = os.path.abspath(path)
    suffix = Path(path).suffix.lower()
    try:
        size = os.path.getsize(path)
        if suffix in IMAGE_EXT:
            image = load_image(path)
            return MediaItem(path, "image", width=image.width(), height=image.height(), file_size=size,
                             alpha=image.hasAlphaChannel(),
                             video_codec=suffix[1:])
        with av.open(path) as container:
            video = video_stream(container)
            audio = next(iter(container.streams.audio), None)
            main = video or audio
            if main is None:
                raise MediaError("no video or audio found in this file")
            if main.duration:
                duration = float(main.duration * main.time_base)
            elif container.duration:
                duration = container.duration / av.time_base
            else:
                duration = _measure_duration(path, main.index)
            item = MediaItem(path, "video" if video else "audio", duration=duration, file_size=size)
            if audio:
                item.has_audio = True
                item.audio_rate, item.channels = audio.cctx.sample_rate, audio.cctx.layout.nb_channels
                item.audio_codec = audio.cctx.name
            if video:
                _describe_video(item, container, video)
            item.frames = max(1, round(duration * item.rate))
            return item
    except av.error.InvalidDataError as e:
        raise MediaError("the file is damaged, incomplete, or not a video, sound or picture") from e
    except OSError as e:  # includes FFmpeg's errors
        raise MediaError(e.strerror or str(e)) from e
    except ValueError as e:
        raise MediaError(str(e)) from e
