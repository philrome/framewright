"""Background work whose results come back on the UI thread."""
import logging
import threading

from PySide6.QtCore import QObject, QThreadPool, Signal, Slot

log = logging.getLogger(__name__)


class Jobs(QObject):
    _finished = Signal(int, object, object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.cancel = threading.Event()  # long jobs check this
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(3)  # leave cores free for playback
        self._callbacks = {}
        self._count = 0
        self._finished.connect(self._deliver)

    def run(self, work, done):
        """Run `work()` in the background, then call `done(result, error)`."""
        self._count += 1
        key = self._count
        self._callbacks[key] = done

        def task():
            result = error = None
            try:
                if not self.cancel.is_set():
                    result = work()
            except Exception as e:
                log.info("Background job failed", exc_info=True)
                error = e
            self._finished.emit(key, result, error)
        self._pool.start(task)

    @Slot(int, object, object)
    def _deliver(self, key, result, error):
        done = self._callbacks.pop(key)
        if not self.cancel.is_set():
            done(result, error)

    def close(self):
        self.cancel.set()
        self._pool.clear()
        self._pool.waitForDone(10_000)
