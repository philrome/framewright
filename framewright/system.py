"""Everything that differs between Windows, macOS and Linux."""
import ctypes
import os
import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import QStandardPaths, QUrl
from PySide6.QtGui import QDesktopServices, QFont, QFontDatabase

WINDOWS, MAC = sys.platform == "win32", sys.platform == "darwin"
NAME, FILES, DECODER = (("Windows", "File Explorer", "d3d11va") if WINDOWS else ("macOS", "Finder", "videotoolbox") if MAC else
                        ("Linux", "the file manager", "vaapi"))  # DECODER is FFmpeg's name for decoding on the graphics card
CTRL = "⌘" if MAC else "Ctrl"
NO_VOICE = {"Windows": "Windows has no voices on this computer. Add one under Settings > Time & Language > Speech.",
            "macOS": "macOS has no voices on this computer. Add one under System Settings > Accessibility > Spoken Content.",
            "Linux": "There are no voices on this computer. Install the package espeak-ng, and open this window again."}[NAME]
# Fonts of Windows -> the free ones in the folder "fonts" that take their place where they are missing, and how heavy.
FONTS = {"Segoe UI": ("Open Sans", 400), "Segoe UI Light": ("Open Sans", 300), "Segoe UI Semibold": ("Open Sans", 600), "Segoe UI Black": ("Open Sans", 800),
         "Arial Black": ("Archivo Black", 400), "Impact": ("Anton", 400), "Bahnschrift": ("Barlow", 400), "Bahnschrift Light": ("Barlow", 300),
         "Georgia": ("Gelasio", 400), "Palatino Linotype": ("Lora", 400), "Constantia": ("Lora", 400), "Candara": ("Cabin", 400), "Consolas": ("Roboto Mono", 400),
         "Comic Sans MS": ("Comic Neue", 400), "Segoe Print": ("Patrick Hand", 400), "Segoe Script": ("Dancing Script", 400), "Ink Free": ("Caveat", 400),
         "Gabriola": ("Tangerine", 400), "Segoe UI Emoji": ("Apple Color Emoji" if MAC else "Noto Color Emoji", 400)}
VARIABLE = {"Open Sans", "Gelasio", "Lora", "Cabin", "Roboto Mono", "Dancing Script", "Caveat"}
_missing = {}  # those of FONTS that this computer does not have


def prepare():
    """What has to be set before Qt starts."""
    if NAME == "Linux":
        os.environ.setdefault("QT_QPA_PLATFORM", "xcb;wayland")  # with Wayland, panels cannot be dragged out of the window and back


def load_fonts():
    """Needs a QGuiApplication. Does nothing on Windows, where all of them exist."""
    here = set(QFontDatabase.families())
    _missing.update((name, free) for name, free in FONTS.items() if name not in here)
    if _missing:
        for file in sorted((Path(__file__).parent / "fonts").glob("*.ttf")):
            QFontDatabase.addApplicationFont(str(file))
        for name, (free, _) in _missing.items():
            QFont.insertSubstitution(name, free)  # for style sheets


def font(family: str, bold=False) -> QFont:
    if family not in _missing:
        made = QFont(family)
        made.setBold(bold)
        return made
    free, weight = _missing[family]
    weight, made = max(weight, 700) if bold else weight, QFont(free)
    if free in VARIABLE:  # one file with every weight, of which Qt only finds the normal one by itself
        made.setVariableAxis(QFont.Tag("wght"), weight)
    else:
        made.setWeight(QFont.Weight(weight))
    return made


def data_folder() -> Path:
    """%LOCALAPPDATA%, ~/Library/Application Support or ~/.local/share."""
    return Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.GenericDataLocation))


def memory() -> int:
    """Bytes of memory in this computer, or 0 if that is unknown."""
    if not WINDOWS:
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")

    class Memory(ctypes.Structure):
        _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong),
                    *((name, ctypes.c_ulonglong) for name in ("total", "free", "pages", "free_pages", "address", "free_address", "more"))]
    found = Memory(ctypes.sizeof(Memory))
    return found.total if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(found)) else 0


def reveal(path):
    """Show a file in the file manager."""
    if WINDOWS:
        subprocess.Popen(f'explorer /select,"{os.path.normpath(path)}"')
    elif MAC:
        subprocess.Popen(["open", "-R", str(path)])
    else:  # there is no common way to select the file too
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(path).parent)))
