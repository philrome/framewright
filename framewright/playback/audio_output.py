"""Sound card output, which is also the playback clock."""
import logging
import time

import numpy as np
import sounddevice as sd

from ..media.decode import AUDIO_RATE

log = logging.getLogger(__name__)


class AudioOutput:
    """`pull(count)` returns up to `count` stereo samples. Returning fewer makes the clock wait."""

    def __init__(self, pull):
        self.pull = pull
        self.volume = 1.0
        self.stream = None

    def start(self, sample: int):
        self.stop()
        self.first = self.position = sample  # position counts samples handed to the device
        self._anchor = None  # (device time, sample) of the latest block
        self._wall = None  # (perf_counter, sample) when running without a device
        self._last_callback = time.perf_counter()
        try:
            self.stream = sd.OutputStream(samplerate=AUDIO_RATE, channels=2, dtype="float32", latency=0.1,
                                          callback=self._callback)
            self.stream.start()
        except sd.PortAudioError as e:
            log.warning("No audio device, playing silently: %s", e)
            self.stream = None

    def stop(self):
        if self.stream:
            stream, self.stream = self.stream, None
            try:
                stream.abort()
                stream.close()
            except sd.PortAudioError as e:
                log.warning("Closing the audio device failed: %s", e)

    def _callback(self, out, count, when, status):
        data = self.pull(count)
        np.clip(data * self.volume, -1, 1, out=out[:len(data)])
        out[len(data):] = 0
        if len(data):
            self._anchor = (when.outputBufferDacTime, self.position)
            self.position += len(data)
        self._last_callback = time.perf_counter()

    def seconds(self) -> float:
        """What is being heard right now."""
        now = time.perf_counter()
        if self.stream is None or self._wall or now - self._last_callback > 0.5:  # no device, or unplugged
            return self._silent_clock(now)
        if self._anchor is None:
            return self.first / AUDIO_RATE
        when, sample = self._anchor
        heard = sample + (self.stream.time - when) * AUDIO_RATE
        return min(max(heard, self.first), self.position) / AUDIO_RATE

    def _silent_clock(self, now: float) -> float:
        if self._wall is None:
            if len(self.pull(1)):
                self._wall = (now, self.position)
            return self.position / AUDIO_RATE
        sample = int(self._wall[1] + (now - self._wall[0]) * AUDIO_RATE)
        self.pull(max(0, sample - self.position))  # keep the source moving
        self.position = max(self.position, sample)
        return self.position / AUDIO_RATE
