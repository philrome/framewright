# Framewright

A non-destructive video editor for Windows 10 and 11. Every feature is available to everyone.

**Status: version 0.16.0, for trying out.** All six phases of the plan in
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) are done, and the same document says what was and was not tested.

- **How to use it:** the [guide](framewright/guide.md), also in the app under Help.
- **Install it:** open `dist/Framewright-0.16.0-win64.msi`.

## Run from source

Double-click `Framewright.cmd`, or:

    .venv\Scripts\python.exe -m framewright [project.fwproj]

To set up the folder `.venv` again:

    .venv\Scripts\python.exe -m pip install -r requirements.txt
    .venv\Scripts\python.exe -m pip install --no-deps faster-whisper==1.2.1
    .venv\Scripts\python.exe installer\ffmpeg.py

The last one replaces the FFmpeg that comes with PyAV by one without GPL parts.

## Test

    .venv\Scripts\python.exe -m pytest

The tests encode their own media and need `ffmpeg` on the PATH. The app itself does not. Windows open briefly
while they run.

## Build the installer

    .venv\Scripts\python.exe installer\build.py

It writes `dist/Framewright-<version>-win64.msi`. Raise `VERSION` in `framewright/__init__.py` first, so that it replaces the
installed version. Installers are not signed, so Windows warns the people you
give one to. It may be shared freely: see "Licence".

## Licence

Framewright is free for everyone to use, share and change, under the [MIT licence](LICENSE). The parts made by others keep their own licences, which
are in the folder `licences` of the installed app and described in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).
