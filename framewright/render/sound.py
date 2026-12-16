"""Sound effects. Every one works out its result from where it is in the clip, so seeking, preview and export sound alike.

To add one, write a class with `read(a, b)` that gives samples a to b of the clip, and add it to SOUNDS with its settings.
"""
from functools import lru_cache

import numpy as np

from ..core import animation as A
from ..core.animation import Param
from ..core.project import Effect as Made
from ..media.decode import AUDIO_RATE as RATE
from .effects import Kind, amount

BLOCK = 64  # samples that share one volume in the compressor and limiter


def decibels(x):
    return 20 * np.log10(np.maximum(x, 1e-7))


def factor(db):
    return 10 ** (np.asarray(db) / 20)


class Window:
    """Reads ahead and behind from something that is cheapest to read in order."""

    def __init__(self, upstream):
        self.upstream, self.start, self.data = upstream, 0, np.zeros((0, 2), np.float32)

    def get(self, a: int, b: int) -> np.ndarray:
        end = self.start + len(self.data)
        if not self.start <= a <= end:
            self.start, self.data = a, self.upstream.read(a, b)
        elif b > end:
            self.data = np.concatenate((self.data[a - self.start:], self.upstream.read(end, b)))
            self.start = a
        return self.data[a - self.start:b - self.start]


class Effect:
    def __init__(self, upstream, effect, params: dict[str, Param], frames_per_sample: float):
        self.upstream, self.input = upstream, Window(upstream)
        self.effect, self.params, self.per = effect, params, frames_per_sample
        self.moving = any(A.is_animated(v) for v in effect.values.values())
        self.fixed = None if self.moving else A.evaluate(effect.values, params, 0)

    def values(self, sample: float) -> dict:
        return self.fixed or A.evaluate(self.effect.values, self.params, sample * self.per)

    def along(self, name: str, a: int, b: int):
        """A setting for each sample from a to b, or one number if it does not move."""
        if not A.is_animated(self.effect.values.get(name)):
            return np.float32(self.effect.values.get(name, self.params[name].default))
        at = np.arange(a // 512, b // 512 + 2) * 512
        return np.interp(np.arange(a, b), at, [A.value_at(self.effect.values[name], t * self.per) for t in at])[:, None]


class Spectral(Effect):
    """Base for effects that change the loudness of each pitch. `change(spectra, ks)` gets [piece, bin, side]."""
    SIZE, HOP = 4096, 1024

    def __init__(self, *args):
        super().__init__(*args)
        self.window = np.sqrt(0.5 - 0.5 * np.cos(2 * np.pi * np.arange(self.SIZE) / self.SIZE))[:, None].astype(np.float32)
        self.pitches = np.fft.rfftfreq(self.SIZE, 1 / RATE)

    def spectra(self, data: np.ndarray, count: int) -> np.ndarray:
        return np.stack([np.fft.rfft(data[i * self.HOP:i * self.HOP + self.SIZE] * self.window, axis=0) for i in range(count)])

    def read(self, a: int, b: int) -> np.ndarray:
        size, hop = self.SIZE, self.HOP
        first, last = (a - size) // hop + 1, (b - 1) // hop  # pieces start at multiples of `hop`
        data = self.input.get(first * hop, last * hop + size)
        changed = self.change(self.spectra(data, last - first + 1), np.arange(first, last + 1))
        result = np.zeros((last * hop + size - first * hop, 2), np.float32)
        for i, piece in enumerate(np.fft.irfft(changed, size, axis=1)):
            result[i * hop:i * hop + size] += piece * self.window
        a -= first * hop
        return result[a:a + b - first * hop - a] * (2 * hop / size)


class Equalizer(Spectral):
    BANDS = (("bass", 100, "low"), ("low_mid", 300, ""), ("mid", 1000, ""), ("high_mid", 3500, ""), ("treble", 10000, "high"))

    def curve(self, values) -> np.ndarray:
        f, db = np.maximum(self.pitches, 1), np.zeros(len(self.pitches))
        for name, centre, shelf in self.BANDS:
            away = np.log2(f / centre)
            db += values[name] * (1 / (1 + np.exp((away if shelf == "low" else -away) * 4)) if shelf else np.exp(-0.5 * (away / 0.7) ** 2))
        gain = factor(db)
        if values["low_cut"] > 20:
            gain = gain / np.sqrt(1 + (values["low_cut"] / f) ** 8)
        if values["high_cut"] < 20000:
            gain = gain / np.sqrt(1 + (f / values["high_cut"]) ** 8)
        return gain[:, None].astype(np.float32)

    def change(self, spectra, pieces):
        if not self.moving:
            self.still = getattr(self, "still", None)
            self.still = self.curve(self.fixed) if self.still is None else self.still
            return spectra * self.still
        return spectra * np.stack([self.curve(self.values(k * self.HOP + self.SIZE / 2)) for k in pieces])


class Denoise(Spectral):
    """Learns the steady noise from the quietest moments of the clip and turns down whatever is no louder than it."""
    SIZE, HOP = 2048, 512
    noise = None

    def learn(self):
        length = max(self.SIZE, int(self.upstream.length))
        loud = []
        for start in np.linspace(0, max(0, length - 24000), min(24, 1 + length // 24000)).astype(int):  # half seconds, spread out
            data = self.upstream.sample(start, start + 24000)
            loud.append(np.abs(self.spectra(data, (24000 - self.SIZE) // self.HOP + 1)).max(axis=2))
        loud = np.concatenate(loud)
        power = loud.sum(axis=1)
        loud = loud[power > power.max() * 1e-5]  # leave out digital silence
        quiet = loud[np.argsort(loud.sum(axis=1))[:max(1, len(loud) // 8)]]  # the quietest eighth
        self.noise = np.convolve(quiet.mean(axis=0), np.ones(5) / 5, "same")

    def change(self, spectra, pieces):
        if self.noise is None:
            self.learn()
        values = self.values((pieces[0] + pieces[-1]) / 2 * self.HOP)
        loud = np.abs(spectra).max(axis=2)
        over = 1.5 + values["sensitivity"] / 100 * 4
        gain = np.clip((loud - self.noise * over) / np.maximum(loud, 1e-9) * 1.6, factor(-values["amount"]), 1)
        padded = np.pad(gain, ((0, 0), (2, 2)), "edge")  # smoother across pitch, so it does not tinkle
        gain = sum(padded[:, i:i + gain.shape[1]] for i in range(5)) / 5
        return spectra * gain[:, :, None]


class Voice(Spectral):
    """Splits what is in the middle of the stereo picture, as voices usually are, from the rest."""

    def change(self, spectra, pieces):
        values = self.values((pieces[0] + pieces[-1]) / 2 * self.HOP)
        left, right = spectra[..., 0], spectra[..., 1]
        power = np.abs(left) ** 2 + np.abs(right) ** 2
        alike = np.clip(2 * (left * right.conj()).real / np.maximum(power, 1e-12), 0, 1) ** 6
        centre = ((left + right) / 2 * alike * ((self.pitches > 120) & (self.pitches < 14000)))[..., None]
        strength = values["amount"] / 100
        return spectra * (1 - strength) + centre * strength if values["keep"] > 0.5 else spectra - centre * strength


class Compressor(Effect):
    WARM = RATE // 2  # how long before a jump to start listening

    def __init__(self, *args):
        super().__init__(*args)
        self.first, self.gains, self.level = 0, [], -100.0

    def read(self, a: int, b: int) -> np.ndarray:
        start, end = a // BLOCK - 1, b // BLOCK + 2
        if not self.first <= start <= self.first + len(self.gains):
            self.first, self.gains, self.level = start - self.WARM // BLOCK, [], -100.0
        new = self.first + len(self.gains)
        if new < end:
            data = np.abs(self.input.get(min(new * BLOCK, a), max(end * BLOCK, b))).max(axis=1)
            data = data[max(0, new * BLOCK - a):][:(end - new) * BLOCK]
            for i, level in enumerate(decibels(data.reshape(-1, BLOCK).max(axis=1))):
                v = self.values((new + i) * BLOCK)
                slow = v["attack"] if level > self.level else v["release"]
                self.level = level + (self.level - level) * np.exp(-BLOCK / RATE * 1000 / max(slow, 0.1))
                over = self.level - v["threshold"]
                knee = 0 if over <= -3 else (over + 3) ** 2 / 12 if over < 3 else over
                self.gains.append(v["makeup"] - knee * (1 - 1 / v["ratio"]))
        extra = start - self.first
        if extra > 4096:
            del self.gains[:extra]
            self.first = start
        at = (np.arange(self.first, self.first + len(self.gains)) + 0.5) * BLOCK
        gain = np.interp(np.arange(a, b), at, self.gains)
        return self.input.get(a, b) * factor(gain)[:, None].astype(np.float32)


class Limiter(Effect):
    SPREAD = 24  # blocks

    def read(self, a: int, b: int) -> np.ndarray:
        s = self.SPREAD
        start, end = a // BLOCK - 1, b // BLOCK + 2
        data = self.input.get((start - 2 * s - 1) * BLOCK, (end + 2 * s + 1) * BLOCK)
        values = self.values((a + b) / 2)
        push, top = factor(values["push"]), factor(values["ceiling"])
        peaks = np.abs(data).max(axis=1).reshape(-1, BLOCK).max(axis=1) * push
        needed = np.minimum(1, top / np.maximum(peaks, 1e-9))
        # The lowest volume needed nearby, then its average: smooth, and never above what any sample needs.
        low = np.lib.stride_tricks.sliding_window_view(needed, 2 * s + 3).min(axis=1)
        smooth = np.convolve(low, np.ones(2 * s - 1) / (2 * s - 1), "valid")
        gain = np.interp(np.arange(a, b), (np.arange(len(smooth)) + start - 2 * s - 1 + (2 * s + 2) // 2 + s - 1 + 0.5) * BLOCK, smooth)
        place = (start - 2 * s - 1) * BLOCK
        return np.clip(data[a - place:b - place] * (gain * push)[:, None], -top, top).astype(np.float32)


class Echo(Effect):
    def read(self, a: int, b: int) -> np.ndarray:
        values = self.values((a + b) / 2)
        delay, again = max(1, round(values["delay"] / 1000 * RATE)), values["feedback"] / 100
        count = min(1 if again <= 0.01 else int(np.ceil(np.log(0.01) / np.log(min(again, 0.95)))), max(1, 8 * RATE // delay))
        data = self.input.get(a - count * delay, b)
        echoes = np.zeros((b - a, 2), np.float32)
        for i in range(1, count + 1):
            at = (count - i) * delay
            echoes += data[at:at + b - a] * np.float32(again ** (i - 1))
        return data[-(b - a):] + echoes * (self.along("mix", a, b) / 100).astype(np.float32)


@lru_cache(8)
def _room(seconds: float, damping: float, part: int) -> np.ndarray:
    """Spectra of a made-up room's answer to a click, cut into parts: [part, bin, side]."""
    length = int(seconds * RATE)
    noise = np.random.default_rng(7).standard_normal((length, 2))
    spectrum, pitches = np.fft.rfft(noise, axis=0), np.fft.rfftfreq(length, 1 / RATE)
    dull = np.fft.irfft(spectrum * (1 / (1 + (pitches / 2500) ** 2))[:, None], length, axis=0)
    t = np.arange(length)[:, None] / length
    answer = dull * 10 ** (-3 * t) + (noise - dull) * 10 ** (-3 * t / max(0.05, 1 - damping))  # high notes die away sooner
    answer[:int(0.004 * RATE)] *= np.linspace(0, 1, int(0.004 * RATE))[:, None]
    answer /= np.sqrt((answer ** 2).sum(axis=0))
    count = -(-length // part)
    answer = np.concatenate((answer, np.zeros((count * part - length, 2)))).reshape(count, part, 2)
    return np.fft.rfft(answer, 2 * part, axis=1).astype(np.complex64)


class Reverb(Effect):
    PART = 4096

    def __init__(self, *args):
        super().__init__(*args)
        self.seen, self.done = {}, {}  # part number -> spectrum of the input, and the finished sound

    def part(self, j: int, room: np.ndarray) -> np.ndarray:
        size = self.PART
        for i in range(j - len(room) + 1, j + 1):
            if i not in self.seen:
                self.seen[i] = np.fft.rfft(self.input.get((i - 1) * size, (i + 1) * size), axis=0).astype(np.complex64)
        total = sum(self.seen[j - m] * room[m] for m in range(len(room)))
        for i in [i for i in self.seen if i <= j - len(room) or i > j]:
            del self.seen[i]
        return np.fft.irfft(total, 2 * size, axis=0)[size:].astype(np.float32)

    def read(self, a: int, b: int) -> np.ndarray:
        values, size = self.values((a + b) / 2), self.PART
        early = round(values["delay"] / 1000 * RATE)
        room = _room(round(values["size"], 2), values["damping"] / 100, size)
        first, last = (a - early) // size, (b - early - 1) // size
        for j in range(first, last + 1):
            if j not in self.done or self.moving:
                self.done[j] = self.part(j, room)
        for j in [j for j in self.done if not first <= j <= last]:
            del self.done[j]
        wet = np.concatenate([self.done[j] for j in range(first, last + 1)])
        at = a - early - first * size
        mix = (self.along("mix", a, b) / 100).astype(np.float32)
        # Parts are read further ahead than this, and Window only moves forwards, so the dry sound has its own.
        self.dry = getattr(self, "dry", None) or Window(self.upstream)
        return self.dry.get(a, b) * (1 - mix / 2) + wet[at:at + b - a] * mix


class Channels(Effect):
    def read(self, a: int, b: int) -> np.ndarray:
        data, values = self.input.get(a, b), self.values((a + b) / 2)
        if values["left"] > 0.5 or values["right"] > 0.5:
            data = np.repeat(data[:, [0 if values["left"] > 0.5 else 1]], 2, axis=1)
        if values["swap"] > 0.5:
            data = data[:, ::-1]
        middle = data.mean(axis=1, keepdims=True)
        return balance(middle + (data - middle) * self.along("width", a, b) / 100, self.along("pan", a, b))


class Robot(Spectral):
    """Makes every piece of sound start again at the same moment, so the voice keeps one pitch."""
    SIZE, HOP = 2048, 512  # 94 pieces a second, which is the pitch

    def __init__(self, *args):
        super().__init__(*args)
        self.middle = (1 - 2 * (np.arange(len(self.pitches)) % 2))[:, None].astype(np.float32)  # puts the click halfway the piece

    def change(self, spectra, pieces):
        strength = self.values((pieces[0] + pieces[-1]) / 2 * self.HOP)["amount"] / 100
        return spectra * (1 - strength) + np.abs(spectra) * self.middle * strength


class Ring(Effect):
    def read(self, a: int, b: int) -> np.ndarray:
        values, t = self.values((a + b) / 2), np.arange(a, b) / RATE
        mix = (self.along("amount", a, b) / 100).astype(np.float32)
        return self.input.get(a, b) * (1 - mix + mix * np.sin(2 * np.pi * values["pitch"] * t)[:, None].astype(np.float32))


class Drive(Effect):
    def read(self, a: int, b: int) -> np.ndarray:
        push = 10 ** (self.along("amount", a, b) / 50).astype(np.float32)  # up to 40 dB
        return np.tanh(self.input.get(a, b) * push) / np.tanh(push * 0.5) * 0.5


class Wobble(Effect):
    """Reads from a delay that moves to and fro. Alone it bends the pitch; mixed with the original it sounds like several voices."""

    def read(self, a: int, b: int) -> np.ndarray:
        values, n = self.values((a + b) / 2), np.arange(a, b)
        deep = values["depth"] / 1000 * RATE
        reach = int(deep) + 2
        data = self.input.get(a - reach, b)
        at = n - a + reach - deep * (0.5 + 0.5 * np.sin(2 * np.pi * values["rate"] * n / RATE))
        i = at.astype(int)
        part = (at - i)[:, None].astype(np.float32)
        moved = data[i] * (1 - part) + data[np.minimum(i + 1, len(data) - 1)] * part
        mix = (self.along("mix", a, b) / 100).astype(np.float32)
        return data[reach:] * (1 - mix) + moved * mix


def balance(data: np.ndarray, pan) -> np.ndarray:
    """Shift stereo sound towards one side: -100 is left only and 100 right only."""
    side = np.asarray(pan, np.float32) / 100
    gains = np.concatenate(np.broadcast_arrays(np.minimum(1, 1 - side).reshape(-1, 1), np.minimum(1, 1 + side).reshape(-1, 1)), axis=1)
    return (data * gains).astype(np.float32)


def level(label, default=0.0, low=-24, high=24) -> Param:
    return Param(label, default, low, high, " dB", 0.5)


SOUNDS = {
    "eq": Kind("Equalizer", "Tone", "", {
        "bass": level("Bass, 100 Hz"), "low_mid": level("Low mids, 300 Hz"), "mid": level("Mids, 1 kHz"),
        "high_mid": level("High mids, 3.5 kHz"), "treble": level("Treble, 10 kHz"),
        "low_cut": Param("Cut below", 20.0, 20, 2000, " Hz", 10), "high_cut": Param("Cut above", 20000.0, 500, 20000, " Hz", 100)}),
    "denoise": Kind("Noise reduction", "Clean up", "", {
        "amount": Param("Reduce by", 18.0, 0, 48, " dB"), "sensitivity": amount("Sensitivity", 40)}),
    "voice": Kind("Remove or keep the centre voice", "Clean up", "", {
        "amount": amount(default=100), "keep": Param("Keep only the centre", 0.0, 0, 1, kind="switch")}),
    "compressor": Kind("Compressor", "Loudness", "", {
        "threshold": level("Threshold", -24, -60, 0), "ratio": Param("Ratio", 4.0, 1, 30, " : 1", 0.5),
        "attack": Param("Attack", 8.0, 0.1, 500, " ms"), "release": Param("Release", 150.0, 5, 3000, " ms", 10),
        "makeup": level("Make up", 4)}),
    "limiter": Kind("Limiter", "Loudness", "", {"push": level("Push", 0, 0, 24), "ceiling": level("Ceiling", -1, -24, 0)}),
    "reverb": Kind("Reverb", "Space", "", {
        "mix": amount("Mix", 30), "size": Param("Length", 1.8, 0.2, 6, " s", 0.1), "damping": amount("Damping", 50, high=95),
        "delay": Param("Delay before", 15.0, 0, 200, " ms")}),
    "echo": Kind("Echo", "Space", "", {
        "delay": Param("Delay", 350.0, 10, 2000, " ms", 10), "feedback": amount("Repeat", 35, high=90), "mix": amount("Mix", 40)}),
    "robot": Kind("Robot", "Voice", "", {"amount": amount(default=100)}),
    "ring": Kind("Metallic", "Voice", "", {"pitch": Param("Pitch", 60.0, 5, 2000, " Hz", 5), "amount": amount(default=60)}),
    "drive": Kind("Distortion", "Voice", "", {"amount": amount(default=35)}),
    "wobble": Kind("Vibrato and chorus", "Voice", "", {
        "rate": Param("Speed", 5.0, 0.1, 20, " per second", 0.1), "depth": Param("Depth", 3.0, 0, 30, " ms", 0.5), "mix": amount("Mix", 50)}),
    "channels": Kind("Pan and stereo", "Space", "", {
        "pan": amount("Pan, left to right", 0, -100), "width": amount("Stereo width", 100, 0, 200),
        "swap": Param("Swap left and right", 0.0, 0, 1, kind="switch"),
        "left": Param("Use the left side for both", 0.0, 0, 1, kind="switch"),
        "right": Param("Use the right side for both", 0.0, 0, 1, kind="switch")}),
}
CLASSES = {"eq": Equalizer, "denoise": Denoise, "voice": Voice, "compressor": Compressor, "limiter": Limiter,
           "reverb": Reverb, "echo": Echo, "channels": Channels,
           "robot": Robot, "ring": Ring, "drive": Drive, "wobble": Wobble}

# Changed voices: label, semitones up or down, and sound effects. These come before the clip's own.
VOICES = {
    "chipmunk": ("Chipmunk", 9, ()),
    "child": ("Child", 4.5, (("eq", {"bass": -5.0, "high_mid": 2.0}),)),
    "deep": ("Deep", -4, (("eq", {"bass": 2.0}),)),
    "giant": ("Giant", -8, (("eq", {"bass": 4.0, "treble": -4.0}), ("reverb", {"mix": 18.0, "size": 1.2}))),
    "monster": ("Monster", -9, (("drive", {"amount": 22.0}), ("wobble", {"rate": 7.0, "depth": 2.0, "mix": 45.0}))),
    "robot": ("Robot", 0, (("robot", {}), ("eq", {"low_cut": 120.0, "high_mid": 4.0}))),
    "android": ("Android", 0, (("robot", {"amount": 55.0}), ("wobble", {"rate": 0.6, "depth": 6.0, "mix": 50.0}))),
    "alien": ("Alien", 5, (("ring", {"pitch": 90.0, "amount": 55.0}), ("wobble", {"rate": 6.0, "depth": 4.0, "mix": 100.0}))),
    "telephone": ("Telephone", 0, (("eq", {"low_cut": 450.0, "high_cut": 3200.0, "mid": 5.0}), ("drive", {"amount": 15.0}))),
    "radio": ("Old radio", 0, (("eq", {"low_cut": 280.0, "high_cut": 4500.0, "mid": 4.0}), ("compressor", {"threshold": -30.0}), ("drive", {"amount": 28.0}))),
    "megaphone": ("Megaphone", 0, (("eq", {"low_cut": 500.0, "high_cut": 5000.0, "high_mid": 6.0}), ("drive", {"amount": 45.0}),
                                   ("echo", {"delay": 95.0, "feedback": 20.0, "mix": 22.0}))),
    "underwater": ("Underwater", 0, (("eq", {"high_cut": 600.0, "bass": 3.0, "low_mid": 4.0}), ("wobble", {"rate": 1.2, "depth": 7.0, "mix": 60.0}))),
    "bathroom": ("Bathroom", 0, (("reverb", {"mix": 45.0, "size": 0.7, "damping": 15.0, "delay": 5.0}),)),
    "hall": ("Concert hall", 0, (("reverb", {"mix": 42.0, "size": 2.8, "delay": 30.0}),)),
    "cave": ("Cave", -1, (("echo", {"delay": 260.0, "feedback": 40.0, "mix": 35.0}), ("reverb", {"mix": 55.0, "size": 4.0, "damping": 60.0}))),
    "stadium": ("Stadium", 0, (("echo", {"delay": 420.0, "feedback": 45.0, "mix": 40.0}), ("eq", {"low_cut": 150.0}))),
    "ghost": ("Ghost", -2, (("wobble", {"rate": 3.0, "depth": 8.0, "mix": 100.0}), ("reverb", {"mix": 70.0, "size": 4.5}), ("eq", {"low_cut": 250.0}))),
    "choir": ("Choir", 0, (("wobble", {"rate": 0.9, "depth": 18.0, "mix": 50.0}), ("wobble", {"rate": 1.7, "depth": 25.0, "mix": 40.0}),
                           ("reverb", {"mix": 30.0, "size": 2.2}))),
}


def voice_pitch(clip) -> float:
    return VOICES[clip.voice][1] if clip.voice in VOICES else 0


def heard_effects(clip) -> list:
    """Those of the changed voice, then the clip's own."""
    changed = VOICES[clip.voice][2] if clip.voice in VOICES else ()
    return [*(Made(kind, values) for kind, values in changed), *(e for e in clip.effects if e.on and e.kind in SOUNDS)]

class Chain:
    """The sound effects of one clip, each reading from the one before. Positions are samples from the clip's start."""

    def __init__(self, clip, read, sample, low: int, high: int, rate: float):
        """`read(a, b)` gives the clip's own sound. `sample` does too, for a look at one place out of order.

        Nothing is heard outside `low` to `high`, which is the clip with its transitions.
        """
        self.clip = clip
        self._read, self._sample, self.low, self.high = read, sample, low, high
        self.last = self
        for effect in heard_effects(clip):
            stage = CLASSES[effect.kind](self.last, effect, SOUNDS[effect.kind].params, rate / RATE)
            stage.length, before = self.length, self.last
            stage.sample = lambda a, b, before=before, stage=stage: CLASSES[stage.effect.kind](
                _Sampler(before), stage.effect, stage.params, stage.per).read(a, b)
            self.last = stage

    @property
    def length(self) -> int:
        return self.high

    def _inside(self, read, a: int, b: int) -> np.ndarray:
        x, y = max(a, self.low), min(b, self.high)
        data = np.zeros((b - a, 2), np.float32)
        if x < y and (found := read(x, y)) is not None:
            data[x - a:y - a] = found
        return data

    def read(self, a: int, b: int) -> np.ndarray:
        return self._inside(self._read, a, b)

    def sample(self, a: int, b: int) -> np.ndarray:
        return self._inside(self._sample, a, b)


class _Sampler:
    def __init__(self, stage):
        self.read, self.length, self.sample = stage.sample, stage.length, stage.sample


class Grains:
    """Plays sound at any speed without changing its pitch, or changes the pitch without changing the speed.

    Short overlapping pieces are taken from around the wanted place, each nudged to line up with the piece before.
    """
    SIZE, HOP, REACH = 2048, 1024, 512

    def __init__(self):
        self.window = (0.5 - 0.5 * np.cos(2 * np.pi * np.arange(self.SIZE) / self.SIZE))[:, None].astype(np.float32)
        self.made = {}  # piece number -> (sound, where in the source its middle was)

    @staticmethod
    def _take(fetch, at: np.ndarray) -> np.ndarray:
        low, high = int(np.floor(at.min())), int(np.ceil(at.max())) + 2
        data, x = fetch(low, high), at - low
        i = x.astype(int)
        part = (x - i)[:, None].astype(np.float32)
        return data[i] * (1 - part) + data[i + 1] * part

    def _piece(self, k: int, fetch, where, semitones):
        centre = k * self.HOP
        a, b = where(np.array([centre - 1.0, centre + 1.0]))
        rate = (1 if b >= a else -1) * 2 ** (semitones(centre) / 12)
        middle = (a + b) / 2
        if k - 1 in self.made and a != b:
            hop, reach = self.HOP, self.REACH
            follow = self._take(fetch, self.made[k - 1][1] + np.arange(hop) * rate).mean(axis=1)
            around = self._take(fetch, middle + np.arange(-hop - reach, reach) * rate).mean(axis=1)
            size = np.cumsum(np.concatenate(([0.0], around.astype(np.float64) ** 2)))
            fit = np.correlate(around, follow, "valid") / np.sqrt(size[hop:] - size[:-hop] + 1e-6)
            fit *= 1 - 0.2 * np.abs(np.arange(-reach, reach + 1)) / reach  # between equals, stay on time
            if fit.max() > 1e-3:  # after silence there is nothing to line up with
                middle += (int(np.argmax(fit)) - reach) * rate
        sound = self._take(fetch, middle + np.arange(-self.HOP, self.HOP) * rate) * self.window
        return sound if a != b else sound * 0, middle

    def read(self, a: int, b: int, fetch, where, semitones) -> np.ndarray:
        """Samples a to b. `fetch(a, b)` gives the source, and `where(samples)` which place in it belongs to each."""
        first, last = a // self.HOP, (b - 1) // self.HOP + 1
        result = np.zeros(((last - first + 2) * self.HOP, 2), np.float32)
        for k in range(first, last + 1):
            if k not in self.made:
                self.made[k] = self._piece(k, fetch, where, semitones)
            at = (k - first) * self.HOP
            result[at:at + self.SIZE] += self.made[k][0]
        self.made = {k: v for k, v in self.made.items() if k >= last - 1}
        at = a - (first - 1) * self.HOP
        return result[at:at + b - a]
