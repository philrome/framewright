"""Renders a scene to a video file, and runs queued exports one at a time."""
import io
import logging
import os
import queue
import threading
from collections import deque
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

import av
import numpy as np
from av.bitstream import BitStreamFilterContext
from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QOffscreenSurface, QOpenGLContext

from ..media.decode import AUDIO_RATE
from ..render.renderer import Renderer, wrap_current_context
from ..render.scene import Scene, SceneAudio, SceneVideo

log = logging.getLogger(__name__)
# Graphics card encoders first (NVIDIA, AMD, Intel, Apple), then the software one. None is GPL, so that the app can be shared freely.
ENCODERS = {
    "H.264": ("h264_nvenc", "h264_amf", "h264_qsv", "h264_videotoolbox", "libopenh264"),
    "H.265": ("hevc_nvenc", "hevc_amf", "hevc_qsv", "hevc_videotoolbox", "libkvazaar"),
    "AV1": ("av1_nvenc", "av1_amf", "av1_qsv", "libsvtav1"),
}
_AMF = {"usage": "high_quality", "quality": "quality", "rc": "vbr_peak"}
# NVIDIA and Intel encoders run with their own defaults.
OPTIONS = {"h264_amf": _AMF, "hevc_amf": _AMF, "av1_amf": _AMF,
           "libkvazaar": {"kvazaar-params": "preset=ultrafast"},  # the next one up takes half as long again
           "libsvtav1": {"preset": "8"}}
AUDIO_BLOCK = 1024  # AAC frame size
# File ending -> (encoder, sample format) for sound-only export.
SOUND_FILES = {".m4a": ("aac", "fltp"), ".mp3": ("libmp3lame", "fltp"), ".flac": ("flac", "s16"), ".wav": ("pcm_s16le", "s16")}


@dataclass
class ExportSettings:
    path: Path  # .mp4 or .mov, or one of SOUND_FILES
    width: int
    height: int
    rate: Fraction
    codec: str = "H.264"  # empty for sound only
    video_mbps: float = 12.0
    audio_kbps: int = 192
    hardware: bool = True


class Cancelled(Exception):
    pass


def suggested_mbps(width: int, height: int, rate: Fraction, codec: str) -> float:
    """About what YouTube asks for, less for the codecs that need less."""
    bits = width * height * float(rate) ** 0.75 * 0.45 * {"H.264": 1, "H.265": 0.65, "AV1": 0.55}[codec]
    return max(1.0, round(bits / 1e6, 1))


def _coded(settings: ExportSettings, name: str) -> tuple[int, int]:
    """The frame size the encoder works with. Kvazaar only takes multiples of 8, so what is added is cropped away when the file is played."""
    step = 8 if name == "libkvazaar" else 1
    return -(-settings.width // step) * step, -(-settings.height // step) * step


def _configure(context, settings: ExportSettings, name: str):
    (context.width, context.height), context.pix_fmt = _coded(settings, name), "yuv420p"
    context.framerate, context.time_base = settings.rate, 1 / settings.rate
    context.bit_rate = round(settings.video_mbps * 1e6)
    context.gop_size = max(1, round(settings.rate * 2))  # a keyframe every two seconds keeps players responsive
    context.colorspace = context.color_primaries = context.color_trc = 1  # BT.709
    context.color_range = 1  # limited
    context.options = OPTIONS.get(name, {})


def pick_encoder(settings: ExportSettings) -> str:
    """The first encoder that really opens with these settings on this computer."""
    names = ENCODERS[settings.codec]
    for name in names if settings.hardware else names[-1:]:
        try:
            context = av.CodecContext.create(name, "w")
            _configure(context, settings, name)
            context.open()
            return name
        except (av.error.FFmpegError, ValueError) as e:
            log.info("Encoder %s is not available: %s", name, e)
    raise RuntimeError(f"No {settings.codec} encoder accepts {settings.width} × {settings.height}.")


def export(scene: Scene, settings: ExportSettings, surface: QOffscreenSurface, progress=lambda done: None,
           cancelled=lambda: False) -> str:
    """Write the file and return the encoder used. Runs on any one thread. `surface` must come from the UI thread."""
    encoder = pick_encoder(settings) if settings.codec else SOUND_FILES[settings.path.suffix.lower()][0]
    part = settings.path.with_name(f"{settings.path.stem}.part{settings.path.suffix}")
    if not settings.codec:
        audio = SceneAudio(scene)
        try:
            with av.open(str(part), "w") as out:
                _write_sound(out, encoder, scene, settings, audio, progress, cancelled)
            os.replace(part, settings.path)
            return encoder
        except BaseException:
            part.unlink(missing_ok=True)
            raise
        finally:
            audio.close()
    gl = QOpenGLContext()
    if not gl.create() or not gl.makeCurrent(surface):
        raise RuntimeError("The graphics driver could not start.")
    video, audio = SceneVideo(scene), SceneAudio(scene)
    try:
        renderer = Renderer(wrap_current_context())
        # Faststart puts the index first, so the file plays while it is still downloading.
        with av.open(str(part), "w", options={"movflags": "+faststart"}) as out:
            count = max(1, round(scene.frames / scene.rate * settings.rate))
            # The timeline frame showing mid-way through each frame of the file.
            pictures = _Ahead(video, (int((n + Fraction(1, 2)) / settings.rate * scene.rate) for n in range(count)))
            try:
                _write(out, encoder, count, settings, renderer, pictures, audio, progress, cancelled)
            finally:
                pictures.close()
        os.replace(part, settings.path)
        return encoder
    except BaseException:
        part.unlink(missing_ok=True)
        raise
    finally:
        video.close()
        audio.close()
        gl.doneCurrent()


def _write_sound(out, encoder, scene, settings, audio, progress, cancelled):
    layout = SOUND_FILES[settings.path.suffix.lower()][1]
    stream = out.add_stream(encoder, rate=AUDIO_RATE)
    stream.cctx.layout, stream.cctx.format = "stereo", layout
    if encoder in ("aac", "libmp3lame"):
        stream.cctx.bit_rate = settings.audio_kbps * 1000
    samples, at = scene.sample(scene.frames), 0
    stream.cctx.open()
    size = stream.cctx.frame_size or AUDIO_BLOCK
    while at < samples:
        if cancelled():
            raise Cancelled
        data = np.clip(audio.read(at, min(size, samples - at)), -1, 1)
        if layout == "s16":
            data = np.round(data * 32767).astype(np.int16).reshape(1, -1)
        else:
            data = np.ascontiguousarray(data.T)
        block = av.AudioFrame.from_ndarray(data, format=layout, layout="stereo")
        block.sample_rate, block.pts, block.time_base = AUDIO_RATE, at, Fraction(1, AUDIO_RATE)
        out.mux(stream.encode(block))
        at += block.samples
        progress(at / samples)
    out.mux(stream.encode())


class _Ahead:
    """Reads pictures on a thread of its own, so decoding goes on while others are drawn and encoded."""
    DEPTH = 3  # shortcut: fixed, so three 4K layers hold about 150 MB here. Make it depend on size for 8K

    def __init__(self, video: SceneVideo, frames):
        self._waiting = queue.Queue(self.DEPTH)
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, args=(video, frames), daemon=True)
        self._thread.start()

    def _run(self, video, frames):
        try:
            for n in frames:
                if self._stop.is_set():
                    return
                self._waiting.put((video.read(n, ahead=True), None))
        except Exception as e:
            self._waiting.put((None, e))

    def next(self):
        picture, error = self._waiting.get()
        if error:
            raise error
        return picture

    def close(self):
        self._stop.set()
        while self._thread.is_alive():
            try:
                self._waiting.get(timeout=0.05)  # makes room if it is waiting to add one
            except queue.Empty:
                pass


def _write(out, encoder, count, settings, renderer, pictures, audio, progress, cancelled):
    size, crop = _coded(settings, encoder), None
    picture_stream = out.add_stream(encoder, rate=settings.rate)
    coder = picture_stream.cctx
    _configure(coder, settings, encoder)
    if size != (settings.width, settings.height):
        # The stream in the file takes the size to show from a model of it, and can then not encode at the other one. So another encoder does.
        coder.open()
        with av.open(io.BytesIO(), "w", format="mp4") as other:
            model = other.add_mux_stream("hevc", settings.rate, width=settings.width, height=settings.height)
            crop = BitStreamFilterContext(f"hevc_metadata=crop_right={size[0] - settings.width}:crop_bottom={size[1] - settings.height}", model, picture_stream)
        coder = av.CodecContext.create(encoder, "w")
        _configure(coder, settings, encoder)
    if settings.codec == "H.265":
        picture_stream.cctx.codec_tag = "hvc1"  # Apple players refuse the default tag
    sound_stream = out.add_stream("aac", rate=AUDIO_RATE)
    sound_stream.cctx.layout = "stereo"
    sound_stream.cctx.bit_rate = settings.audio_kbps * 1000

    samples = round(count / settings.rate * AUDIO_RATE)
    written = 0

    def write_picture(frame):
        packets = coder.encode(frame)
        if crop:
            packets = [p for packet in packets for p in crop.filter(packet)] + (crop.filter(None) if frame is None else [])
        for packet in packets:
            if crop:  # or the last picture has no length
                packet.duration = round(1 / settings.rate / packet.time_base)
            packet.stream = picture_stream
            out.mux(packet)

    def write_sound(until: int):
        nonlocal written
        while written < min(until, samples):
            length = min(AUDIO_BLOCK, samples - written)
            data = np.clip(audio.read(written, length), -1, 1)
            block = av.AudioFrame.from_ndarray(np.ascontiguousarray(data.T), format="fltp", layout="stereo")
            block.sample_rate, block.pts, block.time_base = AUDIO_RATE, written, Fraction(1, AUDIO_RATE)
            out.mux(sound_stream.encode(block))
            written += length

    for n in range(count):
        if cancelled():
            raise Cancelled
        frame = av.VideoFrame(*size, "yuv420p")
        for plane, data in zip(frame.planes, renderer.planes(pictures.next(), settings.width,
                                                             settings.height)):
            if len(data) != plane.height * plane.line_size:
                part = 1 if plane.width == size[0] else 2  # colour has half the size
                width, height = settings.width // part, settings.height // part
                data = np.pad(np.frombuffer(data, np.uint8).reshape(height, width), ((0, plane.height - height), (0, plane.line_size - width)), "edge").tobytes()
            plane.update(data)
        if renderer.problem:  # only a message in the preview, but a finished file must not lack an effect
            raise RuntimeError(renderer.problem)
        frame.pts, frame.time_base = n, 1 / settings.rate
        write_picture(frame)
        write_sound(round((n + 1) / settings.rate * AUDIO_RATE))
        progress((n + 1) / count)
    write_picture(None)
    out.mux(sound_stream.encode())


class ExportQueue(QObject):
    started = Signal(object)  # ExportSettings
    progress = Signal(float)
    finished = Signal(object, str)  # ExportSettings, problem or ""
    _done = Signal(object, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.waiting = deque()
        self.current = None
        self._thread = None
        self._cancel = threading.Event()
        self._surface = QOffscreenSurface()
        self._surface.create()
        self._done.connect(self._next)

    def add(self, scene: Scene, settings: ExportSettings):
        self.waiting.append((scene, settings))
        if self.current is None:
            self._begin()

    def _begin(self):
        scene, self.current = self.waiting.popleft()
        self._cancel.clear()
        self._thread = threading.Thread(target=self._run, args=(scene, self.current), daemon=True)
        self.started.emit(self.current)
        self._thread.start()

    def _run(self, scene, settings):
        shown = 0.0

        def report(done):
            nonlocal shown
            if done - shown > 0.002:
                shown = done
                self.progress.emit(done)
        problem = ""
        try:
            encoder = export(scene, settings, self._surface, report, self._cancel.is_set)
            log.info("Exported %s with %s", settings.path, encoder)
        except Cancelled:
            problem = "Cancelled"
        except Exception as e:
            log.exception("Export failed")
            problem = getattr(e, "strerror", None) or str(e) or type(e).__name__
        self._done.emit(settings, problem)

    def _next(self, settings, problem):
        self._thread.join()
        self.current = None
        self.finished.emit(settings, problem)
        if self.waiting and self.current is None:
            self._begin()

    def cancel(self):
        """Stop the running export. Waiting ones carry on."""
        self._cancel.set()

    def close(self):
        self.waiting.clear()
        self.cancel()
        if self._thread:
            self._thread.join(30)
