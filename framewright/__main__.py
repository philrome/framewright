"""Start the app:  python -m framewright [project.fwproj]"""
import logging
import os
import subprocess
import sys
import threading
from logging.handlers import RotatingFileHandler
from pathlib import Path

from PySide6.QtCore import QEvent, QTimer
from PySide6.QtGui import QOffscreenSurface, QOpenGLContext, QSurfaceFormat
from PySide6.QtWidgets import QApplication, QMessageBox

from . import APP_NAME, VERSION
from . import system
from .ui import theme
from .ui.main_window import MainWindow

log = logging.getLogger(__name__)


def data_folder() -> Path:
    override = os.environ.get("FRAMEWRIGHT_DATA")  # used by tests
    return Path(override) if override else system.data_folder() / APP_NAME


def _start_logging(data: Path):
    data.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(data / "log.txt", maxBytes=1_000_000, backupCount=2, encoding="utf-8")
    logging.basicConfig(level=logging.INFO, handlers=[handler],
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    def unexpected(kind, error, trace):
        log.critical("Unexpected error", exc_info=(kind, error, trace))
        if QApplication.instance() and threading.current_thread() is threading.main_thread():
            QMessageBox.critical(None, "Something went wrong",
                                 f"{kind.__name__}: {error}\n\nSave your work. Details are in {data / 'log.txt'}.")
    sys.excepthook = unexpected
    threading.excepthook = lambda a: unexpected(a.exc_type, a.exc_value, a.exc_traceback)


def _gpu_works() -> bool:
    surface = QOffscreenSurface()
    surface.create()
    context = QOpenGLContext()
    if not context.create() or not context.makeCurrent(surface):
        return False
    version = context.format().version()
    context.doneCurrent()
    return tuple(version) >= (3, 3)


class App(QApplication):
    """A Mac sends an event for a project opened from the Finder. Other systems put its path into the command."""
    window = None
    asked = None  # for a project, before the window was there

    def event(self, event):
        if event.type() == QEvent.Type.FileOpen and event.file():
            if self.window:
                self.window.open_path(Path(event.file()))
            else:
                self.asked = event.file()
            return True
        return super().event(event)


def main() -> int:
    data = data_folder()
    _start_logging(data)
    log.info("%s %s starting", APP_NAME, VERSION)
    system.prepare()
    surface = QSurfaceFormat()
    surface.setVersion(3, 3)
    surface.setProfile(QSurfaceFormat.OpenGLContextProfile.CoreProfile)
    QSurfaceFormat.setDefaultFormat(surface)
    app = App(sys.argv)
    if os.environ.get("QT_OPENGL") != "software" and not _gpu_works():
        # Qt picks its OpenGL library once per process, so switching to the software one needs a restart.
        log.warning("No OpenGL 3.3 graphics driver, restarting with software rendering")
        # Mesa supports what we use but announces an older version unless told otherwise.
        software = {"QT_OPENGL": "software", "LIBGL_ALWAYS_SOFTWARE": "1", "MESA_GL_VERSION_OVERRIDE": "3.3", "MESA_GLSL_VERSION_OVERRIDE": "330"}
        start = [sys.executable] if getattr(sys, "frozen", False) else [sys.executable, "-m", "framewright"]  # installed, or from source
        return subprocess.call([*start, *sys.argv[1:]], env={**os.environ, **software})
    app.setApplicationName(APP_NAME)
    system.load_fonts()
    theme.dress(app)
    app.setWindowIcon(theme.icon("app", theme.MARK))
    window = MainWindow(data)
    window.show()

    def ready():
        window.offer_recovery()
        app.window = window
        if path := app.asked or next(iter(sys.argv[1:]), None):
            window.open_path(Path(path).resolve())
    QTimer.singleShot(0, ready)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
