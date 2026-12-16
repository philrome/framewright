"""Things found by listening to the timeline: when someone speaks, where the beats are, and what is said."""
from fractions import Fraction
from importlib.util import find_spec

import cv2
import numpy as np

from ..core.animation import Key
from ..core.subtitles import Cue
from ..media.decode import AUDIO_RATE
from ..render.scene import Scene, SceneAudio

SPEECH_RATE = 16000


def listen(scene: Scene, first: int, last: int, cancel, rate: int = AUDIO_RATE, progress=lambda done: None) -> np.ndarray:
    """The sound of the scene between two frames, in mono."""
    audio, step = SceneAudio(scene), AUDIO_RATE
    start, end, parts = scene.sample(first), scene.sample(last), []
    factor = AUDIO_RATE // rate
    try:
        for at in range(start, end, step):
            if cancel.is_set():
                break
            data = audio.read(at, step).mean(axis=1)
            parts.append(data if factor == 1 else cv2.resize(data[None], (step // factor, 1), interpolation=cv2.INTER_AREA)[0])
            progress((at - start) / (end - start))
        if audio.problem:
            raise OSError(audio.problem)
    finally:
        audio.close()
    return np.concatenate(parts)[:(end - start) // factor] if parts else np.zeros(0, np.float32)


# --- turning music down under speech ---------------------------------------------------------------------------------

def speech(sound: np.ndarray, frames: int) -> list[tuple[int, int]]:
    """(first, after last) frame of each stretch that is clearly louder than the pauses."""
    edges = np.linspace(0, len(sound), frames + 1).astype(int)
    level = np.array([10 * np.log10((sound[a:b] ** 2).mean() + 1e-10) if b > a else -100 for a, b in zip(edges, edges[1:])])
    on = level > max(-50.0, np.percentile(level, 95) - 22)
    changes = np.flatnonzero(np.diff(np.concatenate(([0], on.astype(int), [0]))))
    return [(int(a), int(b)) for a, b in zip(changes[::2], changes[1::2])]


def duck(spoken: list[tuple[int, int]], rate: Fraction, base: float, amount: float) -> tuple[Key, ...] | float:
    """Volume that goes down by `amount` dB during speech, staying down in short pauses."""
    down, up, pause = (max(1, round(s * rate)) for s in (0.2, 0.5, 0.7))
    joined = []
    for a, b in spoken:
        if b - a < 0.1 * rate:
            continue  # a click or a cough
        if joined and a - joined[-1][1] < pause + up:
            joined[-1][1] = b
        else:
            joined.append([a, b])
    keys = [Key(n, v) for a, b in joined for n, v in ((a - down, base), (a, base - amount), (b, base - amount), (b + up, base))]
    return tuple(keys) or base


# --- beats -----------------------------------------------------------------------------------------------------------

def beats(sound: np.ndarray) -> list[float]:
    """Seconds at which the beats fall, for music with a steady pulse. Empty if there is none."""
    hop, size = 480, 2048
    if len(sound) < AUDIO_RATE * 3:
        return []
    padded = np.pad(sound, (size // 2, size))
    count = len(sound) // hop
    window, last, rises = np.hanning(size), None, np.zeros(count)
    for i in range(count):
        loud = np.log1p(100 * np.abs(np.fft.rfft(padded[i * hop:i * hop + size] * window)[:400]))
        if last is not None:
            rises[i] = np.maximum(0, loud - last).sum()
        last = loud
    rises[-size // hop - 1:] = 0  # the sound being cut off is not a beat
    rises -= np.convolve(rises, np.ones(51) / 51, "same")  # only what stands out from its surroundings
    rises = np.convolve(np.maximum(0, rises), np.hanning(7), "same")
    if rises.std() < 1e-6:
        return []
    rises /= rises.std()
    per_second = AUDIO_RATE / hop
    again = np.correlate(rises, rises, "full")[count - 1:]
    lags = np.arange(round(per_second * 60 / 190), min(count - 1, round(per_second * 60 / 55)))
    usual = np.exp(-0.5 * (np.log2(lags / (per_second * 0.5))) ** 2)  # between lookalikes, the one nearest 120 a minute
    best = int(lags[np.argmax(again[lags] * usual)])
    if again[best] < 0.1 * again[0]:
        return []
    # The path of beats, each about `best` after the one before, that lands on the strongest rises (Ellis, 2007).
    score, before = rises.copy(), np.full(count, -1)
    for i in range(best // 2, count):
        back = np.arange(max(0, i - 2 * best), i - best // 2)
        if len(back):
            worth = score[back] - 100 * np.log((i - back) / best) ** 2
            j = int(np.argmax(worth))
            if worth[j] > 0:
                score[i], before[i] = rises[i] + worth[j], back[j]
    found, i = [], int(np.argmax(score[-best:])) + count - best
    while i >= 0:
        found.append(i)
        i = before[i]
    # Leave out beats that run on through silence at either end.
    heard = [i for i in found[::-1] if rises[max(0, i - 5):i + 6].max() > 0.3]
    return [i / per_second for i in found[::-1] if heard and heard[0] <= i <= heard[-1]]


# --- speech to text --------------------------------------------------------------------------------------------------

def can_transcribe() -> bool:
    """Whether faster-whisper is installed. It always is in the installed app."""
    return find_spec("faster_whisper") is not None


def transcribe(sound: np.ndarray, model: str, language: str, cancel, progress=lambda done: None) -> list[Cue]:
    """What is said in 16 kHz mono sound, with a time for every word. `model` is the folder of one.
    """
    from faster_whisper import WhisperModel
    segments, _ = WhisperModel(model, device="cpu", compute_type="int8").transcribe(  # a graphics card needs NVIDIA's own files, which are not here
        np.ascontiguousarray(sound, np.float32), language=language or None, word_timestamps=True, vad_filter=True)  # or it hears words in silence
    cues = []
    for s in segments:  # each is worked out as the loop asks for it
        if cancel.is_set():
            break
        words = [(w.word.strip(), float(w.start), float(w.end)) for w in s.words or () if w.word.strip()]
        text = " ".join(w for w, _, _ in words) or s.text.strip()
        if text:
            cues.append(Cue(float(s.start), float(s.end), text, tuple((a, b) for w, a, b in words for _ in w.split())))
        progress(min(1.0, s.end * SPEECH_RATE / max(1, len(sound))))
    return cues
