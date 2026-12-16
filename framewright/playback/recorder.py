"""Records a microphone to a WAV file."""
import logging
import queue
import threading
import time
import wave
from pathlib import Path

import numpy as np
import sounddevice as sd

from ..media.decode import AUDIO_RATE
from ..system import NAME

log = logging.getLogger(__name__)


class RecordError(Exception):
    pass


def microphones() -> list[tuple[int | None, str]]:
    """(number, name) of each input, the usual one first."""
    try:
        api = sd.query_hostapis(sd.default.hostapi)
        found = [(i, sd.query_devices(i)["name"]) for i in api["devices"] if sd.query_devices(i)["max_input_channels"] > 0]
    except sd.PortAudioError as e:
        log.warning("The microphones could not be listed: %s", e)
        return []
    return [(None, f"The one {NAME} uses"), *found] if found else []


class Recorder:
    """The file is written while recording, so it does not depend on how much memory there is."""

    def __init__(self):
        self.stream = self._writer = None
        self.level = 0.0  # loudest sample lately, from 0 to 1
        self.began = None  # perf_counter at the first sample
        self.samples, self.problem, self.lost = 0, "", False
        self._saving = False

    def listen(self, device: int | None = None):
        """Open the microphone, at first only to show how loud it is."""
        self.close()
        self.level, self._saving = 0.0, False
        try:
            channels = min(2, sd.query_devices(device, "input")["max_input_channels"])
            self.channels = max(1, channels)
            self.stream = sd.InputStream(samplerate=AUDIO_RATE, channels=self.channels, dtype="int16", device=device, callback=self._callback)
            self.stream.start()
        except (sd.PortAudioError, ValueError) as e:
            self.close()
            raise RecordError("The microphone could not be opened. Check that it is plugged in, and that {NAME} lets apps use it: "
                              "Settings > Privacy > Microphone, \"Allow desktop apps to access your microphone\".") from e

    def record(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        file = wave.open(str(path), "wb")
        file.setnchannels(self.channels)
        file.setsampwidth(2)
        file.setframerate(AUDIO_RATE)
        self.samples, self.began, self.problem, self.lost = 0, None, "", False
        self._queue = queue.SimpleQueue()
        self._writer = threading.Thread(target=self._write, args=(file,), name="record")
        self._writer.start()
        self._saving = True

    def stop(self):
        """Finish the file. The microphone stays open."""
        self._saving = False
        if self._writer:
            self._queue.put(None)
            self._writer.join()
            self._writer = None

    def close(self):
        self.stop()
        if self.stream:
            stream, self.stream = self.stream, None
            try:
                stream.abort()
                stream.close()
            except sd.PortAudioError as e:
                log.warning("Closing the microphone failed: %s", e)

    def _callback(self, data, count, when, status):
        self.level = max(self.level * 0.8, float(np.abs(data.astype(np.int32)).max(initial=0)) / 32768)
        if self._saving:
            if self.began is None:
                self.began = time.perf_counter() - count / AUDIO_RATE - self.stream.latency
            elif status.input_overflow:
                self.lost = True
            self._queue.put(data.tobytes())

    def _write(self, file):
        try:
            while (data := self._queue.get()) is not None:
                if not self.problem:
                    try:
                        file.writeframesraw(data)
                        self.samples += len(data) // (2 * self.channels)
                    except OSError as e:
                        self.problem = e.strerror or str(e)
        finally:
            try:
                file.close()
            except OSError as e:
                self.problem = self.problem or e.strerror or str(e)
