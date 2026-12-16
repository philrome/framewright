"""Test media is encoded here, so every expected value is known exactly."""
import os
import subprocess
import tempfile
from fractions import Fraction

os.environ.setdefault("FRAMEWRIGHT_DATA", tempfile.mkdtemp(prefix="framewright-test-"))

import av
import moderngl
import numpy as np
import pytest
from PySide6.QtGui import QSurfaceFormat
from PySide6.QtWidgets import QApplication

from framewright import system
from framewright.core import animation as A
from framewright.render.renderer import Renderer
from framewright.render.scene import Frame, Layer

BITS = 10


@pytest.fixture(scope="session")
def app():
    surface = QSurfaceFormat()  # as in __main__.py; a Mac gives OpenGL 2.1 to who does not ask
    surface.setVersion(3, 3)
    surface.setProfile(QSurfaceFormat.OpenGLContextProfile.CoreProfile)
    QSurfaceFormat.setDefaultFormat(surface)
    made = QApplication.instance() or QApplication([])
    system.load_fonts()
    return made


def numbered_frame(index, width=320, height=180):
    """A frame that carries its own number as black and white bars."""
    grey = np.zeros((height, width), np.uint8)
    bar = width // BITS
    for bit in range(BITS):
        grey[:, bit * bar:(bit + 1) * bar] = 235 if index >> bit & 1 else 16
    return grey


def read_number(luma, width):
    row = luma[luma.shape[0] // 2]
    bar = width / BITS
    return sum(1 << bit for bit in range(BITS) if row[int((bit + 0.5) * bar)] > 125)


def picture_number(picture):
    picture = getattr(picture, "picture", picture)  # also takes a Layer
    w, h, _, data = picture.planes[0]
    return read_number(np.frombuffer(data, np.uint8).reshape(h, w), w)


def make_numbered(path, frames, rate, codec="libx264", options=None, audio=False):
    """The app's own FFmpeg cannot write these kinds, so the ffmpeg on the PATH turns a lossless file into them."""
    plain = f"{path}.nut"
    with av.open(plain, "w") as out:
        stream = out.add_stream("ffv1", rate=rate)
        stream.cctx.width, stream.cctx.height, stream.cctx.pix_fmt = 320, 180, "yuv420p"
        sound = out.add_stream("pcm_s16le", rate=48000) if audio else None
        if sound:
            sound.cctx.layout = "mono"
        for i in range(frames):
            frame = av.VideoFrame(320, 180, "yuv420p")
            for plane, value in zip(frame.planes, (numbered_frame(i), None, None)):
                data = np.full((plane.height, plane.line_size), 128, np.uint8)
                if value is not None:
                    data[:, :320] = value
                plane.update(data.tobytes())
            frame.pts, frame.time_base = i, 1 / Fraction(rate)
            out.mux(stream.encode(frame))
        out.mux(stream.encode())
        if sound:
            count = round(frames / Fraction(rate) * 48000)
            t = np.arange(count) / 48000
            tone = np.where(t % 1 < 0.05, 0.8 * np.sin(2 * np.pi * 1000 * t), 0)  # a beep each second
            for start in range(0, count, 1024):
                frame = av.AudioFrame.from_ndarray((tone[None, start:start + 1024] * 32767).astype(np.int16), "s16", "mono")
                frame.sample_rate, frame.pts, frame.time_base = 48000, start, Fraction(1, 48000)
                out.mux(sound.encode(frame))
            out.mux(sound.encode())
    ffmpeg("-i", plain, "-c:v", codec, *(x for k, v in (options or {}).items() for x in (f"-{k}", v)), "-c:a", "aac", path)
    os.remove(plain)
    return str(path)


def ffmpeg(*args):
    subprocess.run(["ffmpeg", "-v", "error", "-y", *map(str, args)], check=True)


@pytest.fixture(scope="module")
def render():
    ctx = moderngl.create_standalone_context()
    renderer = Renderer(ctx)

    def go(picture, width, height):
        target = ctx.framebuffer([ctx.texture((width, height), 4)])
        w, h = (picture.height, picture.width) if picture.rotation % 180 else (picture.width, picture.height)
        renderer.upload(Frame(w, h, [Layer(picture, A.evaluate({}, A.CLIP, 0))]))
        renderer.draw(target, width, height)
        return np.frombuffer(target.read(components=3, alignment=1), np.uint8).reshape(height, width, 3)[::-1]
    return go


def close(pixel, color, tolerance=4):
    return np.abs(pixel.astype(int) - color).max() <= tolerance
