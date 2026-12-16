"""Finds the people in a picture, so that what is behind them can be taken away. With MODNet (Apache 2.0), which comes with the app."""
import logging
import threading
from dataclasses import replace
from functools import cache
from pathlib import Path

import cv2
import numpy as np

from .decode import Picture
from .hdr import to_sdr, yuv_to_rgb

log = logging.getLogger(__name__)
SCRAP = 0.08  # of the size of the largest person
SIDE, LONGEST, STEP = 512, 1152, 32  # the shorter side the model was made for, the most for the longer one, and what both are a multiple of


def small(picture: Picture) -> np.ndarray:
    """The picture upright in RGB from 0 to 1, at the size the model wants."""
    w, h = picture.width, picture.height
    fit = min(SIDE / min(w, h), LONGEST / max(w, h))
    size = tuple(max(STEP, round(n * fit / STEP) * STEP) for n in (w, h))
    parts = []
    for pw, ph, count, data in picture.planes:
        plane = np.frombuffer(data, np.uint16 if picture.deep else np.uint8).reshape(ph, pw, count)
        plane = cv2.resize(plane, size, interpolation=cv2.INTER_AREA if pw > size[0] else cv2.INTER_LINEAR).reshape(size[1], size[0], count)
        parts += cv2.split(plane)[:3]
    rgb = cv2.merge(parts[:3]).astype(np.float32) / np.float32(65535 if picture.deep else 255)
    if picture.matrix:
        m, offset = yuv_to_rgb(picture.matrix, picture.full_range)
        rgb = cv2.transform(rgb, np.float32(np.column_stack((m * picture.gain, -m @ offset))))
        rgb = np.clip(rgb, 0, 1, rgb)
        if picture.transfer:
            rgb = to_sdr(rgb, picture.transfer)
    return np.ascontiguousarray(np.rot90(rgb, round(picture.rotation / 90)), np.float32)


class _People:
    """The model, on the graphics card if that works. shortcut: one picture at a time, which is enough for a few clips at once."""

    def __init__(self):
        self.lock = threading.Lock()
        self._start(True)

    def _start(self, fast: bool):
        import onnxruntime as ort  # here, because loading it takes time and most projects do without
        ort.disable_telemetry_events()
        options = ort.SessionOptions()
        options.log_severity_level = 3
        self.fast = fast and "DmlExecutionProvider" in ort.get_available_providers()
        if self.fast:  # both are required by DirectML
            options.enable_mem_pattern = False
            options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        model = Path(__file__).with_name("people.onnx").read_bytes()
        try:
            self.session = ort.InferenceSession(model, options, providers=["DmlExecutionProvider" if self.fast else "CPUExecutionProvider"])
        except Exception:
            if not self.fast:
                raise
            log.warning("The graphics card cannot look for people", exc_info=True)
            self._start(False)

    def find(self, rgb: np.ndarray) -> np.ndarray:
        """How much each pixel belongs to a person, from 0 to 1."""
        given = {"input": (rgb * 2 - 1).transpose(2, 0, 1)[None]}
        with self.lock:
            try:
                return self.session.run(None, given)[0][0, 0]
            except Exception:
                if not self.fast:
                    raise
                log.warning("The graphics card stopped looking for people", exc_info=True)
                self._start(False)
                return self.session.run(None, given)[0][0, 0]


_making = threading.Lock()


@cache
def _people() -> _People:
    return _People()


def _without_scraps(found: np.ndarray) -> np.ndarray:
    """Takes away separate spots that are small next to the largest person, such as a bright patch of grass."""
    count, parts, facts, _ = cv2.connectedComponentsWithStats((found > 40).astype(np.uint8), connectivity=4)
    if count < 3:  # the rest of the picture is one as well
        return found
    sizes = facts[:, cv2.CC_STAT_AREA].copy()
    sizes[0] = 0
    scrap = sizes < sizes.max() * SCRAP
    scrap[0] = False
    gone = cv2.dilate(scrap[parts].astype(np.uint8), np.ones((9, 9), np.uint8)) & (found <= 40) | scrap[parts]  # with their soft edges
    return np.where(gone, 0, found).astype(np.uint8)


def cut_out(picture: Picture) -> Picture:
    """The same picture, with how much of each place is a person."""
    with _making:  # or several threads would load the model
        people = _people()
    found = _without_scraps(np.round(np.clip(people.find(small(picture)), 0, 1) * 255).astype(np.uint8))
    found = np.rot90(found, -round(picture.rotation / 90))
    h, w = found.shape
    return replace(picture, matte=(w, h, found.tobytes()))
