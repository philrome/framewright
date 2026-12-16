"""Reads text aloud with the voices of the computer: those of Windows or macOS, or espeak-ng on Linux. Nothing is sent anywhere."""
import asyncio
import io
import logging
import re
import shutil
import subprocess
import tempfile
import wave
from dataclasses import dataclass
from pathlib import Path

from ..system import MAC, WINDOWS

if WINDOWS:
    from winrt.windows.media.speechsynthesis import SpeechSynthesizer
    from winrt.windows.storage.streams import DataReader

log = logging.getLogger(__name__)
WORDS = 175  # a minute, the normal speed of `say` and espeak-ng


@dataclass(frozen=True)
class Voice:
    id: str
    name: str
    language: str  # such as "en-US"


def _of_windows() -> list[Voice]:
    return [Voice(v.id, v.display_name.removeprefix("Microsoft "), v.language) for v in SpeechSynthesizer.all_voices]


def _of_mac() -> list[Voice]:
    """From lines such as "Samantha            en_US    # Hello! My name is Samantha."."""
    said = subprocess.run(["say", "-v", "?"], capture_output=True, encoding="utf-8", check=True).stdout
    return [Voice(m[1], m[1], m[2].replace("_", "-")) for m in re.finditer(r"^(.+?)\s+([a-z]{2,3}_\w+)\s+#", said, re.MULTILINE)]


def _of_linux() -> list[Voice]:
    """From a table with the columns Pty, Language, Age/Gender, VoiceName, File and Other Languages."""
    if not shutil.which("espeak-ng"):
        return []
    said = subprocess.run(["espeak-ng", "--voices"], capture_output=True, encoding="utf-8", check=True).stdout
    rows = [line.split() for line in said.splitlines()[1:]]
    return [Voice(r[1], r[3].replace("_", " "), r[1]) for r in rows if len(r) > 4]


def voices() -> list[Voice]:
    try:
        found = (_of_windows if WINDOWS else _of_mac if MAC else _of_linux)()
    except (OSError, subprocess.CalledProcessError) as e:  # such as Windows without its speech parts
        log.warning("The voices could not be listed: %s", e)
        return []
    return sorted(found, key=lambda v: (v.language, v.name))


async def _with_windows(text: str, voice: str, speed: float, pitch: float) -> bytes:
    maker = SpeechSynthesizer()
    maker.voice = next(v for v in SpeechSynthesizer.all_voices if v.id == voice)
    maker.options.speaking_rate, maker.options.audio_pitch = speed, pitch
    stream = await maker.synthesize_text_to_stream_async(text)
    reader, data = DataReader(stream.get_input_stream_at(0)), bytearray(stream.size)
    await reader.load_async(len(data))
    reader.read_bytes(data)
    return bytes(data)


def _with_mac(text: str, voice: str, speed: float, pitch: float) -> bytes:
    higher = 2 ** ((pitch - 1) / 2)  # `say` has no setting for it, so it speaks slower and the sound is played faster, or the reverse
    with tempfile.TemporaryDirectory() as folder:
        file = Path(folder) / "voice.wav"
        subprocess.run(["say", "-v", voice, "-r", str(round(WORDS * speed / higher)), "--file-format=WAVE", "--data-format=LEI16@22050", "-o", str(file), "-f", "-"],
                       input=text.encode(), capture_output=True, check=True)
        with wave.open(str(file)) as said:
            sound, shape = said.readframes(said.getnframes()), said.getparams()
    out = io.BytesIO()
    with wave.open(out, "wb") as file:
        file.setparams(shape._replace(framerate=round(shape.framerate * higher), nframes=0))
        file.writeframes(sound)
    return out.getvalue()


def _with_linux(text: str, voice: str, speed: float, pitch: float) -> bytes:
    with tempfile.TemporaryDirectory() as folder:  # written to standard output, the length in the file would be wrong
        file = Path(folder) / "voice.wav"
        subprocess.run(["espeak-ng", "-v", voice, "-s", str(round(WORDS * speed)), "-p", str(min(99, round(50 * pitch))), "-w", str(file), "--stdin"],
                       input=text.encode(), capture_output=True, check=True)
        return file.read_bytes()


def speak(text: str, voice: str, speed: float = 1.0, pitch: float = 1.0) -> bytes:
    """A WAV file of the text being said. Speed goes from 0.5 to 6 and pitch from 0 to 2, where 1 is normal."""
    if WINDOWS:
        return asyncio.run(_with_windows(text, voice, speed, pitch))
    return (_with_mac if MAC else _with_linux)(text, voice, speed, pitch)


def seconds(sound: bytes) -> float:
    with wave.open(io.BytesIO(sound)) as file:
        return file.getnframes() / file.getframerate()


def free_name(folder: Path, name: str, extension: str = ".wav") -> Path:
    """A file that does not exist yet."""
    name = " ".join("".join(" " if c in '\\/:*?"<>|' or ord(c) < 32 else c for c in name).split())[:60].strip(" .") or "Sound"
    return next(p for n in range(1, 100_000) if not (p := folder / f"{name}{f' {n}' if n > 1 else ''}{extension}").exists())
