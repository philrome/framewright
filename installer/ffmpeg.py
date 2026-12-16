"""Gives PyAV an FFmpeg without GPL parts, so that the app can be shared freely. Run it after installing requirements.txt:

    .venv\\Scripts\\python.exe installer\\ffmpeg.py        (on Linux, with patchelf installed:  .venv/bin/python installer/ffmpeg.py)

On a Mac, installer/mac.sh builds FFmpeg and PyAV instead, because nobody offers this FFmpeg for it.

PyAV's own copy contains x264 and x265, which are GPL. This one is the same version from the FFmpeg-Builds project, without them.
Undo with:  .venv\\Scripts\\python.exe -m pip install --force-reinstall --no-deps av==19.1.0
"""
import hashlib
import re
import shutil
import subprocess
import sys
import tarfile
import urllib.request
import zipfile
from importlib.metadata import distribution, version
from pathlib import Path

PYAV = "19.1.0"  # its modules were made for exactly this version of FFmpeg
WINDOWS = sys.platform == "win32"
BUILD = "ffmpeg-n9.1-36-g6a99270c64-" + ("win64-lgpl-shared-9.1.zip" if WINDOWS else "linux64-lgpl-shared-9.1.tar.xz")
ADDRESS = "https://github.com/FFmpeg-Builds/FFmpeg-Builds/releases/download/autobuild-2026-12-15-12-47/" + BUILD
CHECK = "4a4ab99b0c347f704b1fbe8da31b162f58c336dfd19e4b1a496f63496cad70a0" if WINDOWS else "04a742733862cb84b1fc72cd5ab6e14781ed9dfd01f171f4c9a89ee49d9047d9"
STORE = Path(__file__).resolve().parent / "vendor"  # kept, because old builds are taken offline
GPL = ("x264", "x265", "xvid", "xavs", "davs2", "vidstab", "rubberband", "frei0r", "dvdread", "dvdnav")


def problem() -> str:
    """Why the installed PyAV may not be shared, or nothing."""
    from av._core import library_meta
    for name, about in library_meta.items():
        said = about["configuration"].split()
        if not about["license"].startswith("LGPL") or "--enable-gpl" in said or "--enable-nonfree" in said or any(f"--enable-lib{n}" in said or f"--enable-{n}" in said for n in GPL):
            return f"{name} has parts that may not be shared freely. Run installer\\ffmpeg.py first."
    import av
    libs = Path(av.__file__).parents[1] / "av.libs"
    return next((f"{f.name} is GPL." for f in (libs.iterdir() if libs.is_dir() else ()) if any(n in f.name.lower() for n in GPL)), "")


def replace():
    if sys.platform == "darwin":
        raise SystemExit("On a Mac, use installer/mac.sh.")
    if version("av") != PYAV:
        raise SystemExit(f"This is for PyAV {PYAV}.")
    archive = STORE / BUILD
    if not archive.is_file():
        STORE.mkdir(exist_ok=True)
        urllib.request.urlretrieve(ADDRESS, archive)
    if hashlib.sha256(archive.read_bytes()).hexdigest() != CHECK:
        raise SystemExit(f"{archive} is not the expected file. Delete it and try again.")
    site = Path(distribution("av").locate_file(""))
    libs = site / "av.libs"
    files = _windows(archive, site, libs) if WINDOWS else _linux(archive, site, libs)
    record = next(site.glob(f"av-{PYAV}.dist-info")) / "RECORD"  # the installer takes the files listed here
    kept = [line for line in record.read_text("utf-8").splitlines() if not line.startswith("av.libs/")]
    record.write_text("\n".join([*kept, *(f"av.libs/{name},," for name in files)]) + "\n", "utf-8")


def _linux(archive, site, libs):
    """The libraries under the names that they ask for each other by, such as libavcodec.so.63."""
    shutil.rmtree(libs)
    libs.mkdir()
    with tarfile.open(archive) as tar:
        inside = {Path(m.name).name: m for m in tar.getmembers() if "/lib/lib" in m.name and ".so." in m.name}
        for name, member in inside.items():
            if member.issym() and name.count(".") == 2:
                (libs / name).write_bytes(tar.extractfile(inside[Path(member.linkname).name]).read())
                (libs / name).chmod(0o755)
                subprocess.run(["patchelf", "--set-rpath", "$ORIGIN", libs / name], check=True)
    files = sorted(f.name for f in libs.iterdir())
    if not {"libavcodec.so.63", "libavutil.so.61"} <= set(files):
        raise SystemExit("The archive does not have the expected files.")
    for module in (site / "av").rglob("*.so"):  # it asks for PyAV's copies by name, such as libavcodec-<8 digits>.so.63.1.100
        needed = subprocess.run(["patchelf", "--print-needed", module], capture_output=True, text=True, check=True).stdout.split()
        for old in needed:
            if found := re.match(r"(lib(?:av|sw)\w+)-[0-9a-f]+\.so\.(\d+)", old):
                subprocess.run(["patchelf", "--replace-needed", old, f"{found[1]}.so.{found[2]}", module], check=True)
    return files


def _windows(archive, site, libs):
    with zipfile.ZipFile(archive) as z:
        files = {Path(n).name: n for n in z.namelist() if n.endswith(".dll")}
        if not {"avcodec-63.dll", "avutil-61.dll"} <= files.keys():
            raise SystemExit("The archive does not have the expected files.")
        shutil.rmtree(libs)
        libs.mkdir()
        for name, inside in files.items():
            (libs / name).write_bytes(z.read(inside))
    for module in (site / "av").rglob("*.pyd"):  # it asks for PyAV's copies by name, such as avcodec-63-<32 digits>.dll
        data = module.read_bytes()
        new = re.sub(rb"((?:av|sw)\w+-\d+)-[0-9a-f]{32}\.dll\0", lambda m: (m[1] + b".dll").ljust(len(m[0]), b"\0"), data)
        if new != data:
            module.write_bytes(new)
    return files


if __name__ == "__main__":
    replace()
    print(problem() or "PyAV now uses an FFmpeg without GPL parts.")
