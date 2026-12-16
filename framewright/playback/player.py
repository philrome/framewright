"""Plays a scene. Decoding and mixing run on worker threads; everything else stays on the UI thread."""
import logging
import threading
from collections import deque

import numpy as np
from PySide6.QtCore import QObject, Qt, QTimer, Signal

from ..core.timebase import seconds_to_frame
from ..media.decode import AUDIO_RATE
from ..media.framecache import FrameCache, share_of_memory
from ..render.scene import Scene, SceneAudio, SceneVideo
from .audio_output import AudioOutput

log = logging.getLogger(__name__)


class _Worker(threading.Thread):
    """Base for the worker threads. `generation` discards work that a seek has made out of date."""

    def __init__(self, scene: Scene):
        super().__init__(daemon=True)
        self.scene = scene
        self.cond = threading.Condition()
        self.error = None  # set when the thread has stopped because of a fault
        self.source = None
        self.stopping = False
        self.playing = False
        self.generation = 0
        self.pending = None  # seek target, or None
        self.reset()

    def request(self, target: int | None, playing: bool, scene: Scene | None = None):
        with self.cond:
            self.generation += 1
            if playing or self.playing or scene:  # while scrubbing, keep a finished picture about to be shown
                self.reset()
            self.scene = scene or self.scene
            self.pending, self.playing = target, playing
            self.cond.notify()

    def stop(self):
        with self.cond:
            self.stopping = True
            self.cond.notify()

    def run(self):
        try:
            self.source = self.make_source(self.scene)
            try:
                self.loop()
            finally:
                self.source.close()
        except Exception as e:  # shown to the user by Player
            log.exception("Playback failed")
            self.error = str(e)

    def use(self, scene: Scene):
        if self.source.scene is not scene:
            self.source.update(scene)


class _Video(_Worker):
    AHEAD = 6

    def __init__(self, scene, divisor: int, cache: FrameCache):
        self.divisor, self.cache = divisor, cache
        self.due = 0  # frame the clock has reached
        self.skipped = 0  # frames left out to keep up, since playback started
        super().__init__(scene)

    def make_source(self, scene):
        return SceneVideo(scene, self.cache)

    def reset(self):
        self.queue = deque()  # (frame number, Frame)

    def loop(self):
        at = 0
        while True:
            with self.cond:
                self.cond.wait_for(lambda: self.stopping or self.pending is not None or (
                    self.playing and len(self.queue) < self.AHEAD and max(at, self.due) < self.scene.frames))
                if self.stopping:
                    return
                if self.pending is not None:
                    at, self.pending = self.pending, None
                else:
                    self.skipped += max(0, self.due - at)
                    at = max(at, self.due)  # behind the clock: skip frames, do not drift
                generation, divisor, playing, scene = self.generation, self.divisor, self.playing, self.scene
            self.use(scene)
            frame = self.source.read(at, divisor, ahead=playing)
            with self.cond:
                # While scrubbing, slightly late pictures still show so the preview follows the mouse.
                scrubbing = not playing and not self.playing and scene is self.scene
                if generation == self.generation or scrubbing:
                    self.queue.append((at, frame))
            at += 1

    def take(self, due: int):
        """The newest (frame number, Frame) that should be showing, dropping older ones."""
        with self.cond:
            found, self.due = None, due
            while self.queue and (self.queue[0][0] <= due or not self.playing):
                found = self.queue.popleft()
            self.cond.notify()
            return found


class _Audio(_Worker):
    BLOCK = AUDIO_RATE // 20
    make_source = SceneAudio

    def reset(self):
        self.chunks = deque()
        self.levels = deque()  # (first sample, loudness of each track) of the blocks mixed so far
        self.buffered = 0

    def loop(self):
        at = 0
        while True:
            with self.cond:
                self.cond.wait_for(lambda: self.stopping or self.pending is not None or (
                    self.playing and self.buffered < AUDIO_RATE // 2))
                if self.stopping:
                    return
                if self.pending is not None:
                    at, self.pending = self.pending, None
                generation, scene = self.generation, self.scene
            self.use(scene)
            data = self.source.read(at, self.BLOCK)
            levels = at, {**self.source.levels, "": tuple(np.abs(data).max(axis=0))}
            at += self.BLOCK
            with self.cond:
                if generation == self.generation:
                    self.levels.append(levels)
                    self.chunks.append(data)
                    self.buffered += len(data)

    def loudness(self, sample: int) -> dict:
        """Peaks of each track, and of everything as "", when `sample` is heard."""
        with self.cond:
            while len(self.levels) > 1 and self.levels[1][0] <= sample:
                self.levels.popleft()
            return self.levels[0][1] if self.levels else {}

    def pull(self, count: int) -> np.ndarray:
        parts, need = [np.zeros((0, 2), np.float32)], count
        with self.cond:
            while need and self.chunks:
                chunk = self.chunks.popleft()
                if len(chunk) > need:
                    self.chunks.appendleft(chunk[need:])
                    chunk = chunk[:need]
                parts.append(chunk)
                need -= len(chunk)
            self.buffered -= count - need
            self.cond.notify()
        if self.error:
            parts.append(np.zeros((need, 2), np.float32))  # carry on without sound
        return np.concatenate(parts)


class Player(QObject):
    picture = Signal(object)  # Frame
    position_changed = Signal(int)
    playing_changed = Signal(bool)
    failed = Signal(str)  # playback stopped
    problem = Signal(str)  # something could not be read, but playback carries on
    struggling = Signal()  # the computer cannot keep up. Once for each time it is played

    def __init__(self, parent=None):
        super().__init__(parent)
        self.scene = None
        self.past_end = False  # whether the position may rest just after the last frame
        self.position = 0
        self.playing = False
        self.divisor = 1
        self.cache = FrameCache(share_of_memory())
        self.video = self.audio = None
        self._warned = False
        self.output = AudioOutput(self._pull)
        self._primed = False
        self._timer = QTimer(self, interval=4, timerType=Qt.TimerType.PreciseTimer)
        self._timer.timeout.connect(self._tick)

    @property
    def last(self) -> int:
        """The furthest position allowed."""
        return max(0, self.scene.frames - (0 if self.past_end else 1)) if self.scene else 0

    def open(self, scene: Scene | None, position: int = 0, past_end: bool = False):
        self.close()
        self.scene, self.past_end = scene, past_end
        self.position = 0
        if scene is None:
            return
        self.video = _Video(scene, self.divisor, self.cache)
        self.audio = _Audio(scene)
        for worker in self._workers():
            worker.start()
        self.seek(position)

    def update(self, scene: Scene):
        """Swap in an edited version of the open scene without losing the place."""
        self.scene = scene
        position = min(self.position, self.last)
        if self.playing and position < scene.frames:
            self.position = position
            self._start(scene)
        else:
            self.pause()
            self._show(position, scene)

    def close(self):
        self.pause()
        self._timer.stop()
        workers = self._workers()
        for worker in workers:
            worker.stop()
        for worker in workers:
            worker.join(5)  # so files are released before we return
        self.video = self.audio = self.scene = None

    def _workers(self):
        return [w for w in (self.video, self.audio) if w]

    def play(self):
        if self.scene is None or self.scene.frames < 2 or self.playing:
            return
        if self.position >= self.scene.frames - 1:
            self.position = 0
        self.playing, self._warned = True, False
        if self.video:
            self.video.skipped = 0
        self._start()
        self.playing_changed.emit(True)

    def _start(self, scene: Scene | None = None):
        sample = self.scene.sample(self.position)
        self.output.stop()
        self._primed = self.video is None
        if self.video:
            self.video.due = self.position
            self.video.request(self.position, True, scene)
        if self.audio:
            self.audio.request(sample, True, scene)
        self.output.start(sample)
        self._timer.start()

    def pause(self):
        if not self.playing:
            return
        self.playing = False
        self.output.stop()
        if self.audio:
            self.audio.request(None, False)
        if self.video:  # decoding may have been behind, so fetch exactly the frame we stopped on
            self.video.request(self.position, False)
        self.playing_changed.emit(False)

    def levels(self) -> dict:
        """How loud each track is at this moment. Empty while paused."""
        return self.audio.loudness(round(self.output.seconds() * AUDIO_RATE)) if self.playing and self.audio else {}

    def toggle(self):
        self.pause() if self.playing else self.play()

    def seek(self, frame: int):
        if self.scene is None:
            return
        frame = min(max(0, frame), self.last)
        if self.playing and frame < self.scene.frames:
            self.position = frame
            self.position_changed.emit(frame)
            self._start()
        else:
            self.pause()
            self._show(frame)

    def _show(self, frame: int, scene: Scene | None = None):
        self.position = frame
        self.position_changed.emit(frame)
        if self.video:
            self.video.request(frame, False, scene)
            if not self._timer.isActive():  # restarting it on every mouse move would keep it from ever firing
                self._timer.start()
        if self.audio and scene:
            self.audio.request(None, False, scene)

    def set_divisor(self, divisor: int):
        self.divisor = divisor
        if self.video:
            self.video.divisor = divisor
            if not self.playing:
                self.seek(self.position)

    def _pull(self, count: int) -> np.ndarray:
        """Runs on the audio thread. Holds the clock until the first picture is ready."""
        if not self._primed:
            return np.zeros((0, 2), np.float32)
        return self.audio.pull(count) if self.audio else np.zeros((count, 2), np.float32)

    def _report(self) -> bool:
        """Pass on errors. True if playback had to stop."""
        for worker in self._workers():
            if worker.error:
                stopped = worker is self.video
                if stopped:
                    self.pause()
                    self._timer.stop()
                    self.video = None
                else:
                    self.audio = None  # carry on without sound
                (self.failed if stopped else self.problem).emit(worker.error)
                return stopped
            if worker.source and worker.source.problem:
                message, worker.source.problem = worker.source.problem, ""
                self.problem.emit(message)
        return False

    def _tick(self):
        if self._report():
            return
        if not self.playing:
            if self.video and (found := self.video.take(self.position)):
                self.picture.emit(found[1])
                if found[0] == self.position:
                    self._timer.stop()
            return
        self._primed = self._primed or self.video is None or bool(self.video.queue)
        clock = seconds_to_frame(self.output.seconds(), self.scene.rate)
        now = min(max(clock, self.position), self.last)
        if self.video and (found := self.video.take(now)):
            self.picture.emit(found[1])
        if now != self.position:
            self.position = now
            self.position_changed.emit(now)
        if self.video and not self._warned and self.video.skipped > self.scene.rate:  # a second's worth
            self._warned = True
            self.struggling.emit()
        if clock >= self.scene.frames:
            self.pause()
