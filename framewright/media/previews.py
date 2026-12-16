"""Cached thumbnails and waveform peaks."""
import hashlib
import os
import threading
from pathlib import Path

import numpy as np
from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QImage, QTransform

from ..core.project import MediaItem
from .decode import AUDIO_RATE, AudioReader, VideoReader
from .hdr import TRANSFERS, to_sdr
from .probe import load_image

THUMB = QSize(192, 108)
PEAKS_PER_SECOND = 100


def cache_file(cache: Path, item: MediaItem, suffix: str) -> Path:
    stat = os.stat(item.path)
    key = f"{os.path.normcase(item.path)}|{stat.st_size}|{stat.st_mtime_ns}"
    cache.mkdir(parents=True, exist_ok=True)
    return cache / (hashlib.sha1(key.encode()).hexdigest() + suffix)


def _video_image(item: MediaItem) -> QImage:
    reader = VideoReader(item.path, item.rate)
    try:
        frame = reader.frame(item.frames // 10)  # the first frame is often black
        rgb = frame.reformat(width=384, height=384, format="rgb24").to_ndarray()
        if transfer := TRANSFERS.get(int(frame.color_trc)):
            rgb = np.round(to_sdr(rgb / 255, transfer) * 255).astype(np.uint8)
        image = QImage(rgb.tobytes(), 384, 384, 384 * 3, QImage.Format.Format_RGB888)
        return image.transformed(QTransform().rotate(-frame.rotation))  # Qt turns clockwise; this also copies
    finally:
        reader.close()


def thumbnail(item: MediaItem, cache: Path) -> QImage | None:
    if item.kind == "audio":
        return None
    file = cache_file(cache, item, ".png")
    image = QImage(str(file))
    if image.isNull():
        source = load_image(item.path) if item.kind == "image" else _video_image(item)
        size = QSize(item.width, item.height).scaled(THUMB, Qt.AspectRatioMode.KeepAspectRatio).expandedTo(QSize(1, 1))
        image = source.scaled(size, mode=Qt.TransformationMode.SmoothTransformation)
        image.save(str(file))
    return image


def waveform(item: MediaItem, cache: Path, cancel: threading.Event) -> np.ndarray | None:
    """Peak level, 0 to 255, for each 1/PEAKS_PER_SECOND of a second. None if cancelled."""
    file = cache_file(cache, item, ".npy")
    try:
        return np.load(file)
    except (OSError, ValueError, EOFError):
        pass
    step = AUDIO_RATE // PEAKS_PER_SECOND
    peaks, rest = [], np.zeros(0, np.float32)
    reader = AudioReader(item.path)
    try:
        while (data := reader.read()) is not None:
            if cancel.is_set():
                return None
            rest = np.concatenate((rest, np.abs(data).max(axis=1)))
            whole = len(rest) // step * step
            peaks.append(rest[:whole].reshape(-1, step).max(axis=1))
            rest = rest[whole:]
    finally:
        reader.close()
    if len(rest):
        peaks.append(rest.max(keepdims=True))
    result = (np.clip(np.concatenate(peaks or [rest]), 0, 1) * 255).astype(np.uint8)
    np.save(file, result)
    return result
