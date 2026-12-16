"""Build the installer for the system it runs on: an .msi for Windows, a .dmg for macOS, a .deb and a .tar.gz for Linux.

    .venv\\Scripts\\python.exe installer\\build.py

Linux: see linux/Dockerfile. macOS: see mac.sh.
"""
import os
import plistlib
import shutil
import subprocess
import sys
import tarfile
from importlib.metadata import distribution
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

from cx_Freeze import Executable, setup
from PySide6.QtGui import QGuiApplication, QImage, QPainter

import ffmpeg
from framewright import APP_NAME, VERSION
from framewright.core.project import EXTENSION
from framewright.system import MAC, WINDOWS
from framewright.ui import theme

UPGRADE = "{6B0F7C52-3E0B-4B0E-9C55-2F1B7A4D8E31}"  # never change it, or a new version will not replace the old one
SHIPPED = ("PySide6_Essentials", "shiboken6", "av", "numpy", "moderngl", "glcontext", "opencv-python-headless", "sounddevice", "cffi", "cx_Freeze",
           "faster-whisper", "huggingface_hub", "tqdm",
           *(("onnxruntime-directml", "winrt-runtime", "winrt-Windows.Foundation", "winrt-Windows.Foundation.Collections", "winrt-Windows.Media.SpeechSynthesis",
              "winrt-Windows.Storage.Streams") if WINDOWS else ("onnxruntime",)))
UNUSED = ["httpx2", "httpcore2", "anyio", "h11", "hf_xet", "fsspec", "click", "idna", "truststore", "filelock", "yaml", "sympy", "google", "flatbuffers",  # for downloading
          "readline",  # GPL, and only for typing in a terminal
          "onnxruntime.tools", "onnxruntime.transformers", "onnxruntime.quantization"]
BUILD = ROOT / "build"
QT = {"Core", "Gui", "Widgets", "Svg", "OpenGL", "OpenGLWidgets"}  # the parts of Qt the app uses
PLUGINS = {"iconengines", "imageformats", "platforms", "styles"}


def icon() -> Path:
    app = QGuiApplication.instance() or QGuiApplication([])  # noqa: F841 (Qt needs it while drawing)
    file, size = (BUILD / "app.ico", 256) if WINDOWS else (BUILD / "app.png", 1024 if MAC else 256)
    image = QImage(size, size, QImage.Format.Format_ARGB32)
    image.fill(0)
    painter = QPainter(image)
    painter.drawPixmap(0, 0, theme.pixmap("app", size, theme.MARK, 1.0))
    painter.end()
    if not image.save(str(file)):
        raise SystemExit("The icon could not be written.")
    if not MAC:
        return file
    several = BUILD / "app.iconset"
    several.mkdir()
    for side in (16, 32, 128, 256, 512):
        for times, end in ((1, ""), (2, "@2x")):
            subprocess.run(["sips", "-z", str(side * times), str(side * times), str(file), "--out", str(several / f"icon_{side}x{side}{end}.png")], check=True, capture_output=True)
    subprocess.run(["iconutil", "-c", "icns", str(several)], check=True)
    return BUILD / "app.icns"


def licences() -> Path:
    """The notices of everything in the package, taken from what is installed here."""
    folder = BUILD / "licences"
    shutil.copytree(HERE / "licences", folder)
    for name in SHIPPED:
        found = distribution(name)
        files = [f for f in found.files or () if (".dist-info" in str(f) or name.startswith("onnxruntime") and f.parent.name == "onnxruntime") and any(w in f.name.upper() for w in ("LICEN", "COPYING", "NOTICE"))]
        for n, f in enumerate(files):
            shutil.copy(found.locate_file(f), folder / f"{name}-{n or ''}{f.name}.txt".replace(".txt.txt", ".txt").replace("-" + f.name, " " + f.name))
    if of_linux():
        for name in ("libportaudio2", "libxcb1", "libxcb-cursor0", "libxkbcommon0"):
            shutil.copy(f"/usr/share/doc/{name}/copyright", folder / f"{name} LICENSE.txt")
    if not WINDOWS:
        shutil.copy(ROOT / "framewright/fonts/OFL.txt", folder / "Fonts LICENSE.txt")
    shutil.copy(ROOT / "LICENSE", folder / "Framewright LICENSE.txt")
    python = next(f for f in (Path(sys.base_prefix) / "LICENSE.txt", Path(os.__file__).with_name("LICENSE.txt"), Path("/usr/share/doc/python3.12/copyright")) if f.is_file())
    shutil.copy(python, folder / "Python LICENSE.txt")
    return folder


def trim(lib: Path):
    """Remove what came along but is never used, which is most of Qt."""
    if WINDOWS:
        qt = lib / "PySide6"
        for file in qt.glob("Qt*.*"):
            if file.stem.removeprefix("Qt6").removeprefix("Qt") not in QT:
                file.unlink()
        for folder in [qt / "qml", qt / "translations", *(p for p in (qt / "plugins").iterdir() if p.name not in PLUGINS)]:
            shutil.rmtree(folder, ignore_errors=True)
        shutil.rmtree(lib / "framewright/fonts")  # they stand in for fonts that Windows has
    for file in (lib / "cv2").glob("opencv_videoio_ffmpeg*"):  # the app reads video with PyAV
        file.unlink()
    for file in lib.rglob("libportaudio*asio.dll"):  # never loaded, and ASIO has terms of its own
        file.unlink()
    for file in lib.rglob("cudnn*.dll"):  # for NVIDIA cards, which captions do not use
        file.unlink()


def of_linux() -> list[tuple[str, str]]:
    """Small libraries that many Linux computers lack: PortAudio, see start.py, and what Qt needs to open a window. All are MIT."""
    if WINDOWS or MAC:
        return []
    system = Path("/usr/lib/x86_64-linux-gnu")
    xcb = [f"libxcb-{n}" for n in ("cursor.so.0", "icccm.so.4", "util.so.1", "image.so.0", "keysyms.so.1", "render-util.so.0", "render.so.0", "shape.so.0", "xkb.so.1")]
    return [(str(Path("/opt/portaudio/lib/libportaudio.so.2").resolve()), "lib/sound/libportaudio.so.2"),  # made in linux/Dockerfile
            *((str((system / n).resolve()), f"lib/PySide6/Qt/lib/{n}") for n in (*xcb, "libxkbcommon-x11.so.0", "libxkbcommon.so.0"))]


def keep_empty_folders(app: Path):
    """Installers leave out empty folders, but PyAV cannot be imported without some of its own."""
    for folder in [p for p in app.rglob("*") if p.is_dir() and not any(p.iterdir())]:
        (folder / "keep.txt").write_text("This folder has to exist.\n")


def start_menu(menu: Path, types: Path, icons: Path, program: str):
    """What makes Linux show the app in its menu and open projects with it."""
    for folder in (menu, types, icons):
        folder.mkdir(parents=True, exist_ok=True)
    (menu / "framewright.desktop").write_text(f"[Desktop Entry]\nType=Application\nName={APP_NAME}\nComment=Video editor\nExec={program} %f\nIcon=framewright\nTerminal=false\n"
                                              f"Categories=AudioVideo;AudioVideoEditing;\nMimeType=application/x-framewright;\nStartupWMClass={APP_NAME}\n")
    (types / "framewright.xml").write_text('<?xml version="1.0" encoding="UTF-8"?>\n<mime-info xmlns="http://www.freedesktop.org/standards/shared-mime-info">\n'
                                           f'  <mime-type type="application/x-framewright">\n    <comment>{APP_NAME} project</comment>\n    <glob pattern="*{EXTENSION}"/>\n'
                                           "  </mime-type>\n</mime-info>\n")
    shutil.copy(BUILD / "app.png", icons / "framewright.png")


def for_linux(app: Path):
    """A .deb for Ubuntu, Debian and Mint, and a .tar.gz with install.sh for the others."""
    (ROOT / "dist").mkdir(exist_ok=True)
    tree = BUILD / "deb"
    shutil.copytree(app, tree / "opt/framewright", symlinks=True)
    start_menu(tree / "usr/share/applications", tree / "usr/share/mime/packages", tree / "usr/share/icons/hicolor/256x256/apps", f"/opt/framewright/{APP_NAME}")
    (tree / "usr/bin").mkdir()
    (tree / "usr/bin/framewright").symlink_to(f"/opt/framewright/{APP_NAME}")
    size = sum(f.stat().st_size for f in tree.rglob("*") if f.is_file() and not f.is_symlink()) // 1024
    (tree / "DEBIAN").mkdir()
    (tree / "DEBIAN/control").write_text(
        f"Package: framewright\nVersion: {VERSION}\nSection: video\nPriority: optional\nArchitecture: amd64\nInstalled-Size: {size}\nMaintainer: {APP_NAME} <noreply@example.com>\n"
        "Depends: libc6 (>= 2.39), libstdc++6, libgl1, libegl1, libopengl0, libfontconfig1, libdbus-1-3, libglib2.0-0t64 | libglib2.0-0, libx11-xcb1, libxcb1, libasound2t64 | libasound2\nRecommends: espeak-ng, xdg-utils\n"
        "Description: Video editor\n Edit videos with effects, text, captions, tracking and sound. Free, without an account.\n")
    subprocess.run(["dpkg-deb", "--root-owner-group", "-Zxz", "--build", str(tree), str(ROOT / f"dist/framewright_{VERSION}_amd64.deb")], check=True)
    start_menu(BUILD / "desktop", BUILD / "desktop", BUILD / "desktop", "@PROGRAM@")
    with tarfile.open(ROOT / f"dist/{APP_NAME}-{VERSION}-linux-x64.tar.gz", "w:gz") as tar:
        tar.add(app, f"{APP_NAME}-{VERSION}/app")
        tar.add(BUILD / "desktop", f"{APP_NAME}-{VERSION}/desktop")
        tar.add(HERE / "linux/install.sh", f"{APP_NAME}-{VERSION}/install.sh", filter=lambda f: f.replace(mode=0o755, deep=False))


def for_mac(app: Path):
    """Adds what macOS wants to know about the app, signs it for this kind of computer, and puts it into a .dmg to drag it out of.

    shortcut: not signed by a known developer, which costs 99 dollars a year at Apple, so people have to allow it once. See guide.md.
    """
    about = app / "Contents/Info.plist"
    info = plistlib.loads(about.read_bytes())
    info.update(CFBundleIdentifier="app.framewright.editor", CFBundleShortVersionString=VERSION, CFBundleVersion=VERSION, LSMinimumSystemVersion="15.0", NSHighResolutionCapable=True,
                LSApplicationCategoryType="public.app-category.video", NSMicrophoneUsageDescription="To record your voice for a video.",
                CFBundleDocumentTypes=[{"CFBundleTypeName": f"{APP_NAME} project", "CFBundleTypeRole": "Editor", "LSHandlerRank": "Owner", "LSItemContentTypes": ["app.framewright.project"]}],
                UTExportedTypeDeclarations=[{"UTTypeIdentifier": "app.framewright.project", "UTTypeDescription": f"{APP_NAME} project", "UTTypeConformsTo": ["public.data"],
                                             "UTTypeTagSpecification": {"public.filename-extension": [EXTENSION[1:]]}}])
    about.write_bytes(plistlib.dumps(info))
    subprocess.run(["codesign", "--force", "--deep", "--sign", "-", str(app)], check=True)
    subprocess.run(["codesign", "--verify", "--deep", "--strict", str(app)], check=True)
    disk = BUILD / "disk"
    disk.mkdir()
    shutil.copytree(app, disk / app.name, symlinks=True)
    (disk / "Applications").symlink_to("/Applications")
    (ROOT / "dist").mkdir(exist_ok=True)
    subprocess.run(["hdiutil", "create", "-volname", APP_NAME, "-srcfolder", str(disk), "-format", "UDZO", "-ov", str(ROOT / f"dist/{APP_NAME}-{VERSION}-mac-apple-chip.dmg")], check=True)


if wrong := ffmpeg.problem():
    raise SystemExit(wrong)
shutil.rmtree(BUILD, ignore_errors=True)
BUILD.mkdir()
picture, notices = icon(), licences()
make = dict(
    name=APP_NAME, version=VERSION, description=f"{APP_NAME} project", author=APP_NAME,
    executables=[Executable(str(HERE / "start.py"), base="gui", target_name=f"{APP_NAME}.exe" if WINDOWS else APP_NAME, icon=str(picture),
                            shortcut_name=APP_NAME, shortcut_dir="ProgramMenuFolder")],
    options={
        "build_exe": {
            "packages": ["framewright", *(["winrt"] if WINDOWS else []), "faster_whisper", "ctranslate2", "onnxruntime", "tokenizers"], "excludes": [*UNUSED, "tkinter", "unittest", "pytest", "setuptools", "pip", "PySide6.QtQml", "PySide6.QtQuick"],
            "include_files": [(str(notices), "licences")], "include_msvcr": WINDOWS, "build_exe": str(BUILD / "app"),
        },
        "bdist_mac": {"bundle_name": APP_NAME, "iconfile": str(picture)},
        "bdist_msi": {
            "upgrade_code": UPGRADE, "all_users": False, "initial_target_dir": rf"[LocalAppDataFolder]Programs\{APP_NAME}",
            "install_icon": str(picture), "launch_on_finish": True, "output_name": f"{APP_NAME}-{VERSION}-win64.msi",
            "extensions": [{"extension": EXTENSION[1:], "verb": "open", "executable": f"{APP_NAME}.exe", "argument": '"%1"', "context": "Open"}],
        },
    })
app = BUILD / "app"
setup(script_args=["bdist_mac" if MAC else "build_exe"], **make)
if MAC:
    bundle = next(ROOT.glob("build/**/*.app"))
    app = bundle / "Contents/Resources"
if WINDOWS and not list((app / "lib/av.libs").glob("avcodec*.dll")):
    raise SystemExit("FFmpeg is missing from the package. Run installer\\ffmpeg.py again.")
trim(app / "lib")
for file, to in of_linux():  # cx_Freeze leaves out what comes from the system
    (app / to).parent.mkdir(exist_ok=True)
    shutil.copy(file, app / to)
    subprocess.run(["patchelf", "--set-rpath", "$ORIGIN", str(app / to)], check=True)
if found := [f.name for f in app.rglob("*") if any(n in f.name.lower() for n in (*ffmpeg.GPL, "readline")) and f.suffix != ".txt"]:
    raise SystemExit(f"These are GPL, so the package could not be shared freely: {found}")
keep_empty_folders(app)
if WINDOWS:
    setup(script_args=["bdist_msi", "--skip-build"], **make)
elif MAC:
    for_mac(bundle)
else:
    for_linux(app)
shutil.rmtree(ROOT / f"{APP_NAME}.egg-info", ignore_errors=True)  # setuptools leaves it behind
