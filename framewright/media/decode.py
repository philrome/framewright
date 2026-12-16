"""Frame-accurate video and sample-accurate audio readers. Each reader belongs to one thread."""
import logging
import os
from dataclasses import dataclass
from fractions import Fraction

import av
import numpy as np
from av.codec.hwaccel import HWAccel
from PySide6.QtGui import QImage

from ..system import DECODER
from .framecache import FrameCache
from .hdr import TRANSFERS
from .probe import MediaError, load_image, video_stream

log = logging.getLogger(__name__)
AUDIO_RATE = 48000
# Formats the GPU takes as they are -> bits. Others are converted to 4:2:0 with 8 or 10 bits.
DIRECT = {"yuv420p": 8, "yuv422p": 8, "yuv444p": 8, "yuvj420p": 8, "yuvj422p": 8, "yuvj444p": 8, "nv12": 8, "p010le": 16,
          "yuv420p10le": 10, "yuv422p10le": 10, "yuv444p10le": 10, "yuv420p12le": 12, "yuv422p12le": 12, "yuv444p12le": 12}
# Decoding on the graphics card. It is faster for large pictures only, because they have to be copied back.
HARDWARE = {"device": DECODER}  # an empty name switches it off
HARDWARE_PIXELS = 2560 * 1440
HARDWARE_CODECS = {"h264", "hevc", "av1", "vp9"}
HARDWARE_THREADS = 4  # as fast as one for each core, with far less memory
MATRICES = {1: "bt709", 4: "bt601", 5: "bt601", 6: "bt601", 9: "bt2020", 10: "bt2020"}  # AVColorSpace values


@dataclass
class Picture:
    """Pixels ready for the GPU. `planes` holds (width, height, components, data), of 8 or 16 bits each."""
    planes: list
    width: int  # square pixels, before rotation and before any preview down-scaling
    height: int
    rotation: int = 0  # counter-clockwise degrees still to be applied
    matrix: str = ""  # "bt601", "bt709" or "bt2020"; empty for RGBA
    full_range: bool = False
    deep: bool = False  # 16 bits
    gain: float = 1.0  # brings 16-bit values to the scale of 8-bit ones
    transfer: str = ""  # "pq" or "hlg" for HDR
    matte: tuple[int, int, bytes] | None = None  # width, height and 8 bits for how much of each place shows, see cutout.py

    @property
    def bytes(self) -> int:
        return sum(len(p[3]) for p in self.planes) + (len(self.matte[2]) if self.matte else 0)


def _tight(buffer, stride: int, row: int, height: int) -> bytes:
    """Copy out of the decoder's memory, dropping row padding."""
    return np.frombuffer(buffer, np.uint8, stride * height).reshape(height, stride)[:, :row].tobytes()


class StillReader:
    """An image, with the same interface as VideoReader."""

    def __init__(self, path: str):
        self.picture = image_picture(path)

    def read(self, index: int, divisor: int = 1) -> Picture:
        return self.picture

    def close(self):
        pass


def image_picture(path: str) -> Picture:
    image = load_image(path).convertToFormat(QImage.Format.Format_RGBA8888)
    w, h = image.width(), image.height()
    return Picture([(w, h, 4, _tight(image.constBits(), image.bytesPerLine(), w * 4, h))], w, h)


def _frames(container, stream):
    """Decode, stepping over damaged packets instead of giving up on the file."""
    for packet in container.demux(stream):
        try:
            yield from packet.decode()
        except av.error.InvalidDataError:
            continue


def _zero(container) -> float:
    """The file time that counts as 0 for both picture and sound."""
    start = (container.start_time or 0) / av.time_base
    video = video_stream(container)
    if video and video.start_time is not None:
        first = float(video.start_time * video.time_base)
        if abs(first - start) < 0.1:  # sound often leads by a few ms of codec padding; keep frames on the grid
            return first
    return start


class _Reader:
    """Opening and reliable seeking. Subclasses give `_select`, `_restart` and `_first_time`."""

    hardware = ""  # the graphics device that decodes, if any

    def __init__(self, path: str):
        self.path = path
        self._open()

    def _open(self):
        self.container = av.open(self.path)
        self.stream = self._select(self.container)
        if self.stream is None:
            raise MediaError(f"no {self.kind} found in this file")
        self._accelerate()
        self.stream.cctx.thread_type = "AUTO"
        if self.hardware:
            self.stream.cctx.thread_count = HARDWARE_THREADS
        self.start = _zero(self.container)
        self._restart()

    def close(self):
        self.container.close()

    def _accelerate(self):
        pass

    def _seek(self, time: float):
        """Continue decoding from at or before `time`."""
        # Files without an index (.ts, .mts) can land late, so back off, and finally start over.
        # Sound codecs also need their lead-in packets, which a seek to the very start skips.
        for back in (0, 2, 10) if time > 0 else ():
            at = max(0.0, time - back)
            self.container.seek(round((at + self.start) / self.stream.time_base), stream=self.stream)
            self._restart()
            first = self._first_time()
            if first is not None and first <= time:
                return
            if at == 0.0:
                break
        self.close()
        self._open()


class VideoReader(_Reader):
    kind = "video"
    BEHIND_BYTES = 200_000_000
    _select = staticmethod(video_stream)

    def __init__(self, path: str, rate: Fraction, cache: FrameCache | None = None):
        """With a `cache`, every picture read is kept there for other readers of the same file."""
        self.rate = rate
        self.shared = cache is not None
        self.cache = cache if self.shared else FrameCache(self.BEHIND_BYTES)
        self._key = path, os.stat(path).st_mtime_ns, rate
        self._made = None  # (frame, divisor, Picture) of the last conversion
        self._last = 0  # index last asked for
        self.hardware = HARDWARE["device"]
        super().__init__(path)

    def _accelerate(self):
        """Open the file again for the graphics card, if it is worth it. FFmpeg itself falls back for unusual formats."""
        c = self.stream.cctx
        if not self.hardware or c.width * c.height < HARDWARE_PIXELS or c.name not in HARDWARE_CODECS:
            self.hardware = ""
            return
        try:
            container = av.open(self.path, hwaccel=HWAccel(self.hardware, allow_software_fallback=True))
        except (av.error.FFmpegError, RuntimeError, ValueError) as e:
            log.info("Decoding without the graphics card: %s", e)
            self.hardware = ""
            return
        self.container.close()
        self.container, self.stream = container, self._select(container)

    def _restart(self):
        self._source = _frames(self.container, self.stream)
        self._current = None  # (time, frame) on screen
        self._ahead = None  # (time, frame) decoded but not due yet

    def _peek(self):
        if self._ahead is None and (frame := next(self._source, None)) is not None:
            if frame.time is not None:
                time = frame.time - self.start
            else:
                time = self._current[0] + float(1 / self.rate) if self._current else 0.0
            self._ahead = (time, frame)
        return self._ahead

    def _first_time(self):
        first = self._peek()
        return first and first[0]

    def _keyframe_between(self, now: float, time: float) -> bool:
        """Whether jumping ahead saves work. Without one, a seek would decode the same stretch again."""
        index = self.stream.index_entries
        found = index.search_timestamp(round((time + self.start) / self.stream.time_base), backward=True)
        return found < 0 or float(index[found].timestamp * self.stream.time_base) - self.start > now

    def all(self):
        """Every frame from where the file is now, with its time."""
        while ahead := self._peek():
            self._current, self._ahead = ahead, None
            yield ahead

    def frame(self, index: int) -> av.VideoFrame:
        """The frame showing at position `index` of a constant `rate` grid."""
        try:
            return self._frame(index)
        except (av.error.FFmpegError, MediaError, RuntimeError) as e:
            if not self.hardware:
                raise
            log.info("The graphics card could not decode %s: %s", self.path, e)  # too many files at once, or a driver fault
            self.hardware = ""
            self.close()
            self._open()
            return self._frame(index)

    def _frame(self, index: int) -> av.VideoFrame:
        time = float((index + Fraction(1, 2)) / self.rate)  # mid-frame, so rounded timestamps cannot miss
        if self._current is None or time < self._current[0] or (
                time > self._current[0] + 2 and self._keyframe_between(self._current[0], time)):
            self._seek(time)
        while (ahead := self._peek()) and (ahead[0] <= time or self._current is None):
            self._current, self._ahead = ahead, None
        if self._current is None:
            raise MediaError("no frame could be decoded at this position")
        return self._current[1]

    def read(self, index: int, divisor: int = 1) -> Picture:
        """Like `frame`, converted for the GPU and reduced in size by `divisor`."""
        step, self._last = self._last - index, index
        if found := self.cache.get((*self._key, index, divisor)):
            return found
        backwards = 0 < step <= 12
        if not self.shared:
            self.cache.clear()
        if backwards:  # each step would decode from the last keyframe again, so do many at once
            size = self.stream.cctx.width * self.stream.cctx.height * 3 // 2 // divisor ** 2
            if self._made and self._made[1] == divisor:
                size = self._made[2].bytes  # exact, because 10-bit footage takes twice as much
            count = min(48, max(4, self.BEHIND_BYTES // size))
            for i in range(max(0, index - count + 1), index):
                self.cache.put((*self._key, i, divisor), self._convert_at(i, divisor))
        picture = self._convert_at(index, divisor)
        if self.shared or backwards:
            self.cache.put((*self._key, index, divisor), picture)
        return picture

    def _convert_at(self, index: int, divisor: int) -> Picture:
        frame = self.frame(index)
        if self._made is None or self._made[0] is not frame or self._made[1] != divisor:
            self._made = (frame, divisor, self._convert(frame, divisor))
        return self._made[2]

    def shape(self, frame) -> Picture:
        """Everything about a frame but its pixels."""
        width = round(frame.width * (self.stream.sample_aspect_ratio or 1))
        return Picture([], width, frame.height, frame.rotation,
                       MATRICES.get(int(frame.colorspace), "bt709" if frame.height >= 720 else "bt601"),
                       frame.format.name.startswith("yuvj") or int(frame.color_range) == 2, transfer=TRANSFERS.get(int(frame.color_trc), ""))

    def _convert(self, frame, divisor: int) -> Picture:
        result, name = self.shape(frame), frame.format.name
        rgba = frame.format.is_rgb or name == "pal8" or any(c.is_alpha for c in frame.format.components)
        deep = max(c.bits for c in frame.format.components) > 8
        small = "yuv420p10le" if deep else "yuv420p"
        target = "rgba" if rgba else name if name in DIRECT and divisor == 1 else small
        if rgba:
            result.matrix = result.transfer = ""
        else:
            bits = DIRECT[target]
            result.deep = bits > 8
            result.gain = 65535 / (255 << (bits - 8) if bits < 16 else 255 << 8) if result.deep else 1.0
        if divisor > 1 or target != name:
            w, h = frame.width, frame.height
            if divisor > 1:
                w, h = max(2, w // divisor // 2 * 2), max(2, h // divisor // 2 * 2)
            frame = frame.reformat(width=w, height=h, format=target)
        for i, p in enumerate(frame.planes):
            parts = 4 if rgba else 2 if i and len(frame.planes) == 2 else 1
            result.planes.append((p.width, p.height, parts, _tight(p, p.line_size, p.width * parts * (2 if result.deep else 1), p.height)))
        return result


class AudioReader(_Reader):
    """Stereo float samples at AUDIO_RATE, aligned to the same zero as VideoReader."""
    kind = "audio"

    @staticmethod
    def _select(container):
        return next(iter(container.streams.audio), None)

    def _restart(self):
        self._position = 0
        self._pending = None  # (sample, data) decoded but not returned yet
        self._aligned = False
        self._chunks = self._decode()

    def _first_time(self):
        self._pending = next(self._chunks, None)
        return self._pending and self._pending[0] / AUDIO_RATE

    def seek(self, sample: int):
        self._seek(max(0.0, sample / AUDIO_RATE - 0.1))  # slightly early so codecs can settle
        self._position = sample

    def _decode(self):
        # Mono is duplicated here because FFmpeg's own mono-to-stereo mix lowers it by 3 dB.
        mono = self.stream.cctx.layout.nb_channels == 1
        resampler = av.AudioResampler("flt", "mono" if mono else "stereo", AUDIO_RATE)
        end = 0
        for frame in _frames(self.container, self.stream):
            at = end if frame.time is None else round((frame.time - self.start) * AUDIO_RATE)
            for out in resampler.resample(frame):
                data = self._samples(out, mono)
                yield at, data
                at += len(data)
            end = at
        for out in resampler.resample(None):
            data = self._samples(out, mono)
            yield end, data
            end += len(data)

    @staticmethod
    def _samples(frame, mono: bool) -> np.ndarray:
        data = frame.to_ndarray().reshape(-1, 1 if mono else 2)
        return np.repeat(data, 2, axis=1) if mono else data

    def read(self) -> np.ndarray | None:
        """The next samples in order, or None at the end. Gaps in the file come back as silence."""
        while item := self._pending or next(self._chunks, None):
            self._pending = None
            at, data = item
            gap = at - self._position
            if self._aligned and abs(gap) < AUDIO_RATE // 20:  # timestamp rounding, not a real gap
                gap = 0
            if gap > 0:
                self._pending = item
                data = np.zeros((min(gap, AUDIO_RATE), 2), np.float32)
            elif -gap >= len(data):
                continue
            else:
                data = data[-gap:]
                self._aligned = True
            self._position += len(data)
            return data
        return None
