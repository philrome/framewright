"""Crash recovery. Each running app holds a lock; unsaved work whose lock is free was left by a crash."""
from pathlib import Path

from PySide6.QtCore import QLockFile

from .project import Project, from_dict, new_id, read_json, to_dict, write_json


def _lock(path: Path) -> QLockFile:
    lock = QLockFile(str(path))
    lock.setStaleLockTime(0)  # only a dead owner makes a lock stale, never its age
    return lock


class Recovery:
    def __init__(self, folder: Path):
        folder.mkdir(parents=True, exist_ok=True)
        self.folder = folder
        self.file = folder / f"{new_id()}.json"
        self.lock = _lock(self.file.with_suffix(".lock"))
        self.lock.tryLock(0)

    def write(self, project: Project, saved_path: Path | None) -> None:
        write_json(self.file, {"saved_path": str(saved_path) if saved_path else None, "project": to_dict(project)})

    def clear(self) -> None:
        self.file.unlink(missing_ok=True)

    def close(self) -> None:
        self.clear()
        self.lock.unlock()

    def orphans(self) -> list[Path]:
        """Work left behind by crashed sessions, newest first."""
        found = []
        for file in self.folder.glob("*.json"):
            if file != self.file:
                lock = _lock(file.with_suffix(".lock"))
                if lock.tryLock(0):
                    lock.unlock()
                    found.append(file)
        return sorted(found, key=lambda f: f.stat().st_mtime, reverse=True)

    @staticmethod
    def read(file: Path) -> tuple[Project, Path | None]:
        doc = read_json(file)
        saved = doc.get("saved_path")
        return from_dict(doc.get("project")), Path(saved) if saved else None
