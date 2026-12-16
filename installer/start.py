"""What the installed app starts."""
import sys

if sys.platform == "linux":  # sounddevice asks the system for PortAudio, which many computers lack, so it then gets the one in the package
    import ctypes.util
    from pathlib import Path
    own, find = Path(sys.executable).resolve().parent / "lib/sound/libportaudio.so.2", ctypes.util.find_library
    ctypes.util.find_library = lambda name: find(name) or (str(own) if name == "portaudio" else None)

from framewright.__main__ import main

sys.exit(main())
