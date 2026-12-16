"""Plays a sound from the internet while it arrives, to hear it before it is downloaded."""
import logging
import threading
from collections import deque

import numpy as np

from ..media.decode import AUDIO_RATE, AudioReader
from ..media.online import Stream
from .audio_output import AudioOutput

log = logging.getLogger(__name__)
AHEAD = AUDIO_RATE * 15  # samples kept ready


class Listener:
    """`state` is "", "waiting", "playing", "ended" or "failed". Everything but the decoding runs on the UI thread."""

    def __init__(self, open_stream=Stream):
        self.output, self.state = AudioOutput(self._pull), ""
        self._open, self._lock, self._turn = open_stream, threading.Condition(), 0
        self._ready, self._count, self._complete, self._failed = deque(), 0, False, False

    def start(self, url: str, volume: float):
        self.stop()
        self.state, self.output.volume = "waiting", volume
        with self._lock:
            self._ready.clear()
            self._count, self._complete, self._failed = 0, False, False
            turn = self._turn
        threading.Thread(target=self._decode, args=(url, turn), name="listen", daemon=True).start()

    def stop(self):
        with self._lock:
            self._turn += 1  # tells the decoding to end
            self._lock.notify_all()
        self.output.stop()
        self.state = ""

    def poll(self) -> tuple[str, float]:
        """(state, seconds heard). Call it several times a second while something plays."""
        with self._lock:
            count, complete, failed = self._count, self._complete, self._failed
        if self.state == "waiting" and (count > AUDIO_RATE // 2 or complete and count):
            self.output.start(0)
            self.state = "playing"
        elif self.state == "waiting" and complete:
            self.state = "failed"
        heard = self.output.seconds() if self.state == "playing" else 0.0
        if self.state == "playing" and complete and not count:
            self.output.stop()
            self.state = "failed" if failed else "ended"
        return self.state, heard

    def _decode(self, url: str, turn: int):
        stream = None
        try:
            stream = self._open(url)
            reader = AudioReader(stream)
            while (data := reader.read()) is not None:
                with self._lock:
                    self._lock.wait_for(lambda: self._count < AHEAD or turn != self._turn)
                    if turn != self._turn:
                        return
                    self._ready.append(data)
                    self._count += len(data)
        except Exception as e:  # whatever a server or a damaged file can cause
            log.info("Could not listen to %s: %s", url, e)
            with self._lock:
                if turn == self._turn:
                    self._failed = True
        finally:
            if stream:
                stream.close()
            with self._lock:
                if turn == self._turn:
                    self._complete = True

    def _pull(self, count: int) -> np.ndarray:
        parts, need = [], count
        with self._lock:
            while need and self._ready:
                data = self._ready.popleft()
                if len(data) > need:
                    self._ready.appendleft(data[need:])
                    data = data[:need]
                parts.append(data)
                need -= len(data)
            self._count -= count - need
            self._lock.notify_all()
        return np.concatenate(parts) if parts else np.zeros((0, 2), np.float32)
