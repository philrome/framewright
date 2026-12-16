"""Pictures kept in memory, so stepping and replaying do not decode them again."""
import threading
from collections import OrderedDict

from ..system import memory


def share_of_memory(share=1 / 16, least=256 << 20, most=2 << 30) -> int:
    """Bytes the preview may use for pictures on this computer."""
    return int(min(most, max(least, memory() * share)))


class FrameCache:
    """Forgets the pictures not used for longest once they take more than `limit` bytes. Any thread may use it."""

    def __init__(self, limit: int):
        self.limit, self.size = limit, 0
        self._pictures = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key):
        with self._lock:
            if key in self._pictures:
                self._pictures.move_to_end(key)
            return self._pictures.get(key)

    def put(self, key, picture):
        with self._lock:
            if old := self._pictures.pop(key, None):
                self.size -= old.bytes
            self._pictures[key] = picture
            self.size += picture.bytes
            while self.size > self.limit and len(self._pictures) > 1:
                self.size -= self._pictures.popitem(last=False)[1].bytes

    def clear(self):
        with self._lock:
            self._pictures.clear()
            self.size = 0
