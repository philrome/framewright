"""Turns a timeline into pictures and sound. Preview, clip viewing and export all read from here."""
import logging
import os
from bisect import bisect_right
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from fractions import Fraction
from functools import cached_property
from math import ceil

import numpy as np

from ..core import animation as A
from ..core.project import MAIN, Clip, Effect, Mask, MediaItem, Project, Sequence, Track, uses
from ..core.timeline import end_of, clip_values, intro_span, is_smooth, media_length, outro_span, showing, source_frame
from ..media.between import Between
from ..media.cutout import cut_out
from ..media.decode import AUDIO_RATE, AudioReader, Picture, StillReader, VideoReader
from ..media.framecache import FrameCache
from ..media.proxies import ProxyReader
from . import layout as L
from .effects import EFFECTS, TRANSITIONS
from .sound import Chain, Grains, balance, factor, heard_effects, voice_pitch
from .stickers import draw_sticker, sticker_size
from .text import draw_text, text_size

log = logging.getLogger(__name__)
OFFLINE = Picture([(1, 1, 4, b"\x5a\x1f\x1f\xff")], 16, 9)  # shown where media cannot be read


@dataclass(eq=False)
class Passage:
    """A transition at one moment. The layers on either side of it share one."""
    kind: str
    t: float
    time: int
    values: dict


@dataclass
class Layer:
    """One clip at one moment, with every setting worked out."""
    picture: object  # Picture, or a Frame for a nested sequence. None for an adjustment layer
    values: dict
    effects: list[Effect] = field(default_factory=list)
    masks: list[Mask] = field(default_factory=list)
    blend: str = "normal"
    time: int = 0  # frames into the clip
    passage: Passage | None = None
    coming: bool = True  # which side of the passage it is on
    clip: str = ""  # its id
    size: tuple[float, float] | None = None  # in project pixels. None fits the picture inside the canvas
    bleed: float = 0.0  # how far the picture reaches beyond its size, for the shadow and movement of text
    follow: tuple[float, ...] | None = None  # movement from a tracker, on the canvas
    adjust: bool = False  # its effects change everything below it

    @classmethod
    def of_clip(cls, clip: Clip, n: int, passage=None, coming=True):
        """Everything but the picture."""
        return cls(None, clip_values(clip, n),
                   [replace(e, values=A.evaluate(e.values, EFFECTS[e.kind].params, n))
                    for e in clip.effects if e.on and e.kind in EFFECTS],
                   [replace(m, values=A.evaluate(m.values, A.MASK, n)) for m in clip.masks if m.on],
                   clip.blend, n, passage, coming, clip.id)

    def hides_below(self, item: MediaItem | None, width: int, height: int) -> bool:
        return (item is not None and self.follow is None and not item.alpha and item.width * height == item.height * width and self.passage is None
                and not self.effects and not self.masks and self.blend == "normal" and "steady" not in self.values
                and all(self.values[name] == value for name, value in PLAIN.items()))


# What fills the frame behind a picture that does not: name, and how far it is blurred as a share of the shorter side.
BACKDROPS = {"soft": ("Slightly blurred", 0.02), "blur": ("Blurred", 0.05), "strong": ("Strongly blurred", 0.1)}
COLOURING = {"Colour", "Portrait", "Cinema", "Film", "Landscape", "Food", "Night", "Black and white"}  # groups of effects the background shares
PLAIN = {name: p.default for name, p in A.CLIP.items() if name not in ("speed", "gain", "pitch", "keep_pitch", "color")}


@dataclass
class Frame:
    """One composited moment: clips from bottom to top on a canvas."""
    width: int
    height: int
    layers: list[Layer]


def backed(layer: Layer, size: tuple[float, float], blur: float, width: int, height: int) -> Layer:
    """The layer before a large, blurred copy of itself, as one picture. So they fade, blend and change over together."""
    box = L.crop_box(layer.values, size)
    if box.width() <= 0 or box.height() <= 0:
        return layer
    radius = min(width, height) * blur
    cover = max((width + 4 * radius) / box.width(), (height + 4 * radius) / box.height())  # the blurred edge stays out of view
    middle = box.center()
    values = {**PLAIN, **{n: layer.values[n] for n in ("left", "top", "right", "bottom", "steady") if n in layer.values}, "scale": cover * 100,
              "x": (size[0] / 2 - middle.x()) * cover, "y": (size[1] / 2 - middle.y()) * cover}
    behind = replace(layer.picture, matte=None) if isinstance(layer.picture, Picture) and layer.picture.matte else layer.picture  # with what was cut away
    soft = replace(layer, picture=behind, values=values, masks=[], blend="normal", passage=None, follow=None, clip="",
                   effects=[*(e for e in layer.effects if EFFECTS[e.kind].group in COLOURING), Effect("gaussian_blur", {"radius": radius})])
    front = replace(layer, values={**layer.values, "opacity": 100.0}, blend="normal", passage=None)
    return replace(layer, picture=Frame(width, height, [soft, front]), values={**PLAIN, "opacity": layer.values["opacity"]}, effects=[], masks=[], follow=None)


@dataclass(frozen=True)
class Scene:
    """An unchanging view of a timeline that other threads can read safely."""
    tracks: tuple[Track, ...] = ()
    media: dict[str, MediaItem] = field(default_factory=dict)
    width: int = 16
    height: int = 9
    rate: Fraction = Fraction(30)
    strict: bool = False  # raise when media cannot be read, instead of showing OFFLINE
    sequences: dict[str, Sequence] = field(default_factory=dict)
    proxies: dict[str, str] = field(default_factory=dict)  # media id -> small copy to show instead. Never set for export

    @classmethod
    def of_project(cls, project: Project, strict=False):
        return cls(project.tracks, {m.id: m for m in project.media}, project.width, project.height, project.rate, strict,
                   {s.id: s for s in project.all_sequences()})

    @classmethod
    def of_main(cls, project: Project, strict=False):
        """The main timeline, whichever sequence is open."""
        scene = cls.of_project(project, strict)
        return replace(scene, tracks=scene.sequences[MAIN].tracks)

    @classmethod
    def of_media(cls, item: MediaItem):
        tracks = []
        if item.kind != "audio":
            tracks.append(Track("video", "V1", (Clip(item.id, 0, item.frames),)))
        if item.has_audio:
            tracks.append(Track("audio", "A1", (Clip(item.id, 0, item.frames),)))
        return cls(tuple(tracks), {item.id: item}, item.width or 16, item.height or 9, item.rate, True)

    @property
    def frames(self) -> int:
        return end_of(self.tracks)

    @cached_property
    def nested(self) -> dict[str, tuple["Scene", MediaItem]]:
        """Each sequence the timeline uses, as a scene and as an item that can be read like a file."""
        result = {}
        for key in {c.media for t in self.tracks for c in t.clips if c.role == "sequence"}:
            scene = replace(self, tracks=self.sequences[key].tracks)
            result[key] = scene, MediaItem(f"sequence:{key}", "sequence", key, self.width, self.height, self.rate,
                                           max(1, scene.frames), has_audio=True, alpha=True)
        return result

    def item(self, clip: Clip) -> MediaItem | None:
        """What a clip reads. None for those the app draws itself."""
        return self.nested[clip.media][1] if clip.role == "sequence" else None if clip.role else self.media[clip.media]

    @cached_property
    def _trackers(self) -> dict[str, list[Clip]]:
        result = {}
        for clip in (c for t in self.tracks for c in t.clips):
            for tracker in clip.trackers:
                result.setdefault(tracker.id, []).append(clip)
        return result

    def size(self, clip: Clip, n: int) -> tuple[float, float]:
        """Of the picture at 100%, in project pixels."""
        if clip.role == "text":
            return text_size(clip, n, self.width)
        if clip.role == "sticker":
            return sticker_size(self.width, self.height)
        if clip.role:
            return self.width, self.height
        item = self.media[clip.media]
        return L.fitted(item.width or 16, item.height or 9, self.width, self.height)

    def tracked(self, tracker_id: str, frame: int, depth=0) -> tuple[float, ...] | None:
        """The tracked corners on the canvas, as fractions of it."""
        clips = self._trackers.get(tracker_id)
        if not clips or depth > 8:  # trackers that follow each other in a circle
            return None
        clip = min(clips, key=lambda c: max(c.start - frame, frame - c.end + 1, 0))  # halves of a split share their trackers
        n = min(max(0, frame - clip.start), clip.length - 1)
        corners = A.value_at(next(t for t in clip.trackers if t.id == tracker_id).values["corners"], n)
        size = self.size(clip, n)
        place = L.placement(clip_values(clip, n), size, self.width, self.height)
        if move := self.follow(clip, clip.start + n, depth + 1):
            place = place * L.followed({"follow": move})
        return tuple(v for p in place.map(L.quad(corners, size)) for v in (p.x() / self.width, p.y() / self.height))

    def follow(self, clip: Clip, frame: int, depth=0) -> tuple[float, ...] | None:
        """How the tracker a clip follows has moved it on the canvas."""
        now = self.tracked(clip.follow.tracker, frame, depth) if clip.follow else None
        return now and L.follow(clip.follow.origin, now, (self.width, self.height), clip.follow.how)

    def layer(self, clip: Clip, n: int, passage=None, coming=True) -> Layer:
        """Everything about a clip at one moment but its picture."""
        layer = Layer.of_clip(clip, n, passage, coming)
        layer.adjust = clip.role == "adjust"
        layer.follow = self.follow(clip, clip.start + n)
        if any(m.follow for m in clip.masks):
            size, trackers = self.size(clip, n), {t.id: t for t in clip.trackers}
            for mask in layer.masks:
                if mask.follow and (tracker := trackers.get(mask.follow.tracker)):
                    mask.values["follow"] = L.follow(mask.follow.origin, A.value_at(tracker.values["corners"], n), size,
                                                     mask.follow.how)
        return layer

    def active(self, kind: str) -> list[Track]:
        """Tracks of one kind that are switched on. Soloed tracks silence the rest."""
        tracks = [t for t in self.tracks if t.kind == kind]
        return [t for t in tracks if t.solo and not t.muted] if any(t.solo for t in tracks) else \
            [t for t in tracks if not t.muted]

    def sample(self, frame: int) -> int:
        return round(frame / self.rate * AUDIO_RATE)


@dataclass(eq=False)
class _Slot:
    """An open file. Its future keeps two threads from using the reader at once."""
    item: MediaItem
    rate: Fraction
    index: int = -1  # source frame last asked for
    used: int = 0
    reserved: str = ""  # clip this was opened early for
    reader: object = None
    result: Future = None
    scene: Scene = None  # of a nested sequence
    proxy: str = ""  # file read instead of the item's own
    cache: FrameCache | None = None
    failed: bool = False  # the proxy could not be read
    near: dict = field(default_factory=dict)  # the last pictures read for slow motion, which needs each several times
    maker: Between = None
    last_cut: tuple = (None, None)  # a picture, and the same one with only the people

    @property
    def pixels(self) -> int:
        """What keeping it open costs, roughly."""
        return self.item.width * self.item.height if self.item.kind == "video" and (not self.proxy or self.failed) else 0

    def read(self, index, divisor):
        try:
            return self._read(index, divisor)
        except Exception as e:
            if not self.proxy or self.failed:
                raise
            log.warning("Proxy of %s not used: %s", self.item.path, e)
            self.failed = True
            if self.reader:
                self.reader.close()
                self.reader = None
            return self._read(index, divisor)

    def between(self, index, share, mode, divisor):
        """A picture `share` of the way from one frame to the next."""
        kept = {i: self.near.get((i, divisor)) or self.read(i, divisor) for i in (index, index + 1)}
        self.near = {(i, divisor): p for i, p in kept.items()}
        key = ("between", self.reader.path, self.rate, index, divisor, round(share, 4), mode)
        if self.cache and (found := self.cache.get(key)):
            return found
        self.maker = self.maker or Between()
        picture = self.maker.make(kept[index], kept[index + 1], share, mode)
        if self.cache:
            self.cache.put(key, picture)
        return picture

    def people(self, read, index, *how):
        """What `read` gives, with only the people in it."""
        picture = read(index, *how)
        if picture is self.last_cut[0]:  # a photo, or a repeated frame
            return self.last_cut[1]
        key = ("people", self.reader.path, self.rate, index, *how) if self.cache and self.item.kind == "video" else None
        done = key and self.cache.get(key)
        if not done:
            done = cut_out(picture)
            if key:
                self.cache.put(key, done)
        self.last_cut = picture, done
        return done

    def _read(self, index, divisor):
        if self.reader is None:
            if self.scene:
                self.reader = SceneVideo(self.scene, self.cache)
            elif self.item.kind == "image":
                self.reader = StillReader(self.item.path)
            elif self.proxy and not self.failed:
                self.reader = ProxyReader(self.proxy, self.rate, self.cache)
            else:
                self.reader = VideoReader(self.item.path, self.rate, self.cache)
        if self.scene and self.reader.scene is not self.scene:
            self.reader.update(self.scene)
        return self.reader.read(index, divisor)


class SceneVideo:
    """Reads frames of a scene, decoding layers in parallel. Belongs to one thread."""
    KEEP = 90  # reads before an unused file is closed
    MOST = 12  # open files before idle ones are closed early
    MOST_PIXELS = 4 * 3840 * 2160  # the same for the size of their pictures together, because decoders of 4K take 0.5 GB each

    def __init__(self, scene: Scene, cache: FrameCache | None = None):
        self.scene, self.cache = scene, cache
        self.problem = ""  # latest reason some media could not be read
        self._slots = []
        self._bad = set()  # paths that failed, so they are not retried on every frame
        self._count = 0
        self._texts = {}  # clip id -> the last picture made of its text, so it is only drawn again when it changes
        self._pool = ThreadPoolExecutor(max_workers=6, thread_name_prefix="decode")

    def update(self, scene: Scene):
        self.scene = scene
        self._bad.clear()

    def close(self):
        for slot in self._slots:
            self._close(slot)
        self._slots.clear()
        self._pool.shutdown()

    @staticmethod
    def _close(slot: _Slot):
        if slot.result:
            slot.result.exception()  # wait until it is idle
        if slot.reader:
            slot.reader.close()

    def read(self, frame: int, divisor: int = 1, ahead: bool = False) -> Frame:
        """`ahead` opens clips that are about to start, so cuts play without a pause."""
        self._count += 1
        scene, jobs, tracks = self.scene, [], self.scene.active("video")
        for track in tracks:
            going, coming, transition, t = showing(track, frame)
            passage = None
            if transition:
                params = TRANSITIONS[transition.kind].params if transition.kind in TRANSITIONS else {}
                passage = Passage(transition.kind, t, frame, A.evaluate(transition.values, params, 0))
            for clip in filter(None, (coming, going)):  # top first, like the tracks
                item, n = scene.item(clip), frame - clip.start
                layer = scene.layer(clip, n, passage, clip is coming)
                if item is None:
                    self._draw(clip, layer, n, divisor)
                    jobs.append((layer, None, None, None))
                    continue
                only = clip.cutout == "people" and item.kind != "sequence"
                hides = layer.hides_below(item, scene.width, scene.height) and not only
                back = None if hides or clip.backdrop not in BACKDROPS else (scene.size(clip, n), BACKDROPS[clip.backdrop][1], scene.width, scene.height)
                hides |= bool(back) and not item.alpha and passage is None and clip.blend == "normal" and layer.values["opacity"] == 100
                jobs.append((layer, item, self._request(item, self._wanted(clip, item, n), divisor, clip.id, only=only), back))
            if coming and item is not None and hides:
                break
        if ahead:
            for track in tracks:
                self._prepare(track, frame, divisor)
        layers = []
        for layer, item, slot, back in reversed(jobs):
            if item:
                layer = replace(layer, picture=self._result(item, slot))
            layers.append(backed(layer, *back) if back else layer)
        self._tidy()
        return Frame(scene.width, scene.height, layers)

    def _draw(self, clip: Clip, layer: Layer, n: int, divisor: int):
        """Make the picture of a clip that has no file."""
        if clip.role in ("text", "sticker"):
            fine, last = min(4.0, max(1.0, layer.values["scale"] / 100)) / divisor, self._texts.pop(clip.id, None)  # stays sharp when enlarged
            self._texts[clip.id], layer.size, layer.bleed = draw_text(clip, n, self.scene.width, float(self.scene.rate), fine, last) \
                if clip.role == "text" else draw_sticker(clip, layer.values, n / float(self.scene.rate), self.scene.width, self.scene.height, fine, last)
            layer.picture = self._texts[clip.id][1]
            if len(self._texts) > 50:
                self._texts.pop(next(iter(self._texts)))
        elif clip.role == "solid":
            color = bytes(round(255 * min(max(c, 0.0), 1.0)) for c in layer.values["color"])
            layer.picture, layer.size = Picture([(1, 1, 4, color + b"\xff")], 1, 1), (self.scene.width, self.scene.height)

    def _wanted(self, clip: Clip, item: MediaItem, n: int) -> tuple[int, float, str, Fraction]:
        """(frame of the media, how far on to the next one, how to get there, rate the frames are counted at)."""
        rate = self.scene.rate
        if item.kind != "video" or not is_smooth(clip, n):
            return source_frame(clip, n, media_length(item, rate)), 0.0, "", rate
        # Counted at the rate of the file itself, so that slowing down 120 frames per second shows each of them.
        at = min(max((clip.source(n) + 0.5) / float(rate) * float(item.rate) - 0.5, 0.0), item.frames - 1.0)
        index = min(int(at + 0.01), item.frames - 1)
        share, step = at - index, abs(A.value_at(clip.speed, n)) / 100 * float(item.rate / rate)
        if step > 0.99 and abs(step - round(step)) < 0.01:  # the file has a frame for each moment, so none has to be made
            share = 0.0
        return index, share if 0.01 < share and index + 1 < item.frames else 0.0, clip.smooth, item.rate

    def _request(self, item: MediaItem, wanted: tuple[int, float, str, Fraction], divisor: int, clip_id: str, early=False, only=False) -> _Slot | None:
        index, share, mode, rate = wanted
        if item.path in self._bad:
            return None
        proxy = self.scene.proxies.get(item.id, "")
        free = [s for s in self._slots if s.item.path == item.path and s.proxy == proxy and s.rate == rate
                and s.used != self._count and s.reserved in ("", clip_id)]
        # Best is a file already at this spot (also across a cut that continues), then one just behind it.
        slot = min(free, key=lambda s: (not 0 <= index - s.index <= 1, abs(index - s.index) > 60), default=None)
        if slot is None or (early and not 0 <= index - slot.index <= 1 and slot.used > self._count - 5):
            slot = _Slot(item, rate, proxy=proxy, cache=self.cache)
            self._slots.append(slot)
        if slot.result:
            slot.result.exception()
        if item.kind == "sequence":
            slot.item, slot.scene = item, self.scene.nested[item.id][0]
        slot.index, slot.used, slot.reserved = index, self._count, clip_id if early else ""
        work = (slot.between, index, share, mode, divisor) if share else (slot.read, index, divisor)
        slot.result = self._pool.submit(slot.people, *work) if only else self._pool.submit(*work)
        return slot

    def _prepare(self, track: Track, frame: int, divisor: int):
        _, soon, transition, _ = showing(track, frame + ceil(self.scene.rate))
        if soon is None or soon.role or any(s.reserved == soon.id for s in self._slots):
            return
        first = intro_span(track, track.clips.index(soon))[0] if soon.intro else soon.start
        if first <= frame:
            return
        now = None if soon.intro else showing(track, soon.start - 1)[1]
        if now and not now.role and now.media == soon.media and now.source(now.length) == soon.source(0):
            return  # the same footage simply carries on
        item = self.scene.media[soon.media]
        self._request(item, self._wanted(soon, item, first - soon.start), divisor, soon.id, early=True)

    def _result(self, item: MediaItem, slot: _Slot | None) -> Picture:
        if slot is None:
            return OFFLINE
        try:
            picture = slot.result.result()
            if slot.scene and slot.reader.problem:
                self.problem, slot.reader.problem = slot.reader.problem, ""
            return picture
        except Exception as e:
            if self.scene.strict:
                raise
            log.warning("%s cannot be shown: %s", item.path, e)
            self._bad.add(item.path)
            self.problem = unreadable(item, e)
            return OFFLINE

    def _tidy(self):
        idle = sorted((s for s in self._slots if s.used < self._count and not s.reserved), key=lambda s: s.used)
        pixels = sum(s.pixels for s in self._slots)
        for slot in idle:
            if len(self._slots) > self.MOST or pixels > self.MOST_PIXELS or slot.used < self._count - self.KEEP:
                self._close(slot)
                self._slots.remove(slot)
                pixels -= slot.pixels
        for slot in self._slots:
            if slot.reserved and slot.used < self._count - self.KEEP:
                slot.reserved = ""  # the clip it was opened for never came


class _Sound:
    """An open audio file that can be read from any position."""

    def __init__(self, path: str):
        self.reader = AudioReader(path)
        self.position = 0
        self.rest = np.zeros((0, 2), np.float32)
        self.used = 0

    def read(self, at: int, count: int) -> np.ndarray:
        if abs(at - self.position) > 2:  # cuts round to whole samples, so nearly equal means it carries on
            self.reader.seek(at)
            self.position, self.rest = at, self.rest[:0]
        parts, have = [self.rest], len(self.rest)
        while have < count:
            data = self.reader.read()
            if data is None:
                data = np.zeros((count - have, 2), np.float32)  # the file is shorter than its clip
            parts.append(data)
            have += len(data)
        data = np.concatenate(parts)
        self.rest = data[count:]
        self.position += count
        return data[:count]


class _Nested:
    """The sound of a sequence, read like a file."""

    def __init__(self, scene: Scene):
        self.reader = self.mix = SceneAudio(scene)
        self.position = self.used = 0

    def read(self, at: int, count: int) -> np.ndarray:
        self.position = at + count
        return self.mix.read(at, count)


class _Stretch:
    """An open audio file played at a changing speed, forwards or backwards. Pitch changes with it, like tape."""
    AHEAD = AUDIO_RATE  # read this much at a time when going backwards

    def __init__(self, sound):
        self.sound = sound
        self.reader = self.sound.reader
        self.start, self.data = 0, np.zeros((0, 2), np.float32)
        self.used = 0
        self.position = 0  # source sample it has reached

    def _window(self, a: int, b: int) -> np.ndarray:
        """Source samples a to b. Silence before the start and after the end of the file."""
        end = self.start + len(self.data)
        if self.start <= a <= end and b > end:
            self.data = np.concatenate((self.data[a - self.start:], self.sound.read(end, b - end)))
            self.start = a
        elif a < self.start or b > end:
            back = a < self.start and b >= self.start - self.AHEAD
            self.start = max(0, b - self.AHEAD) if back else a
            self.start = max(0, min(self.start, a))
            self.data = self.sound.read(self.start, b - self.start)
        return self.data[a - self.start:b - self.start]

    def fetch(self, low: int, high: int) -> np.ndarray:
        a, b = max(0, low), max(0, high)
        data = self._window(a, b) if b > a else np.zeros((0, 2), np.float32)
        if a > low:
            data = np.concatenate((np.zeros((high - low - len(data), 2), np.float32), data))
        return data

    def read(self, where: np.ndarray) -> np.ndarray:
        """The sound between each of the source positions `where` and the next, so one fewer than `where`."""
        self.position = where[-1]
        low, high = int(np.floor(where.min())), int(np.ceil(where.max())) + 2
        data = self.fetch(low, high)
        x = where - low
        step = np.diff(x)
        grid = np.arange(len(data) + 1)
        result = np.empty((len(step), 2), np.float32)
        slow = np.abs(step) < 1
        for side in range(2):
            result[:, side] = np.interp(x[:-1], grid[:-1], data[:, side])
            if not slow.all():  # going fast, average what is passed over so high notes do not turn into noise
                passed = np.interp(x, grid, np.concatenate(([0.0], np.cumsum(data[:, side], dtype=np.float64))))
                result[:, side] = np.where(slow, result[:, side], np.diff(passed) / np.where(slow, 1, step))
        result[step == 0] = 0
        return result


class SceneAudio:
    """Mixes the sound of a scene. Belongs to one thread."""

    def __init__(self, scene: Scene):
        self.scene = scene
        self.problem = ""
        self.levels = {}  # track id -> (left, right) peak in the last block
        self._chains = {}  # clip id -> Chain
        self._grains = {}  # clip id -> (clip, Grains)
        self._sounds = {}  # (path, whether its speed changes) -> [_Sound or _Stretch]
        self._bad = set()
        self._count = 0

    def update(self, scene: Scene):
        self.scene = scene
        self._bad.clear()
        self._chains.clear()  # what they have read ahead may have changed
        self._grains.clear()
        for key in [k for k in self._sounds if k[0].startswith("sequence:")]:
            for sound in self._sounds.pop(key):
                sound.reader.close()

    def close(self):
        for sounds in self._sounds.values():
            for sound in sounds:
                sound.reader.close()
        self._sounds.clear()

    def read(self, at: int, count: int) -> np.ndarray:
        """`count` stereo samples of the mix from sample `at`."""
        self._count += 1
        scene, mix = self.scene, np.zeros((count, 2), np.float32)
        first = int(at * float(scene.rate) / AUDIO_RATE) - 1  # a little early; exact limits are applied below
        last = first + ceil(count * float(scene.rate) / AUDIO_RATE) + 3
        self.levels = {}
        for track in scene.active("audio"):
            bus = np.zeros((count, 2), np.float32)
            # Transitions can start before a clip and end after it, so neighbours are looked at as well.
            begin = max(0, bisect_right(track.clips, first, key=lambda c: c.start) - 2)
            for i in range(begin, len(track.clips)):
                clip = track.clips[i]
                fade_in = intro_span(track, i)
                if (fade_in[0] if fade_in else clip.start) > last:
                    break
                following = intro_span(track, i + 1) if i + 1 < len(track.clips) else None
                fade_out = following[:2] if following and following[2] else outro_span(track, i)
                start = scene.sample(fade_in[0] if fade_in else clip.start)
                end = scene.sample(max(clip.end, fade_out[1]) if fade_out else clip.end)
                a, b = max(at, start), min(at + count, end)
                if a < b and (data := self._heard(scene, clip, a, b, start, end)) is not None:
                    for span, rising in ((fade_in, True), (fade_out, False)):
                        if span:  # equal power, so a crossfade keeps its loudness
                            x, y = scene.sample(span[0]), scene.sample(span[1])
                            t = np.clip((np.arange(a, b) - x) / (y - x), 0, 1) * (np.pi / 2)
                            data = data * (np.sin(t) if rising else np.cos(t))[:, None]
                    bus[a - at:b - at] += data * self._gain(scene, clip, a, b)
            if track.gain or track.pan:
                bus = balance(bus * np.float32(factor(track.gain)), track.pan)
            self.levels[track.id] = tuple(np.abs(bus).max(axis=0)) if count else (0.0, 0.0)
            mix += bus
        for path, sounds in self._sounds.items():
            for sound in [s for s in sounds if s.used < self._count - 100]:
                sound.reader.close()
                sounds.remove(sound)
        return mix

    @staticmethod
    def _gain(scene: Scene, clip: Clip, a: int, b: int):
        gain = clip.values.get("gain", 0.0)
        if not A.is_animated(gain):
            return np.float32(10 ** (gain / 20))
        frames = np.arange(a, b) * float(scene.rate) / AUDIO_RATE - clip.start
        whole = np.arange(int(np.floor(frames[0])), int(np.floor(frames[-1])) + 2)
        levels = [A.value_at(gain, int(n)) for n in whole]
        return (10 ** (np.interp(frames, whole, levels) / 20)).astype(np.float32)[:, None]

    def _heard(self, scene: Scene, clip: Clip, a: int, b: int, first: int, last: int):
        """What the clip sounds like between two timeline samples, before its volume. It is heard from `first` to `last`."""
        if not heard_effects(clip):
            return self._read(scene, clip, a, b)
        chain, start = self._chains.get(clip.id), scene.sample(clip.start)
        if chain is None or chain.clip is not clip:
            def sample(x, y):
                self._count += 1  # so that open files can be used again for each look
                return self._read(scene, clip, start + x, start + y)
            chain = self._chains[clip.id] = Chain(clip, lambda x, y: self._read(scene, clip, start + x, start + y), sample,
                                                  first - start, last - start, float(scene.rate))
            if len(self._chains) > 40:
                self._chains.pop(next(iter(self._chains)))
        return chain.last.read(a - start, b - start)

    def _read(self, scene: Scene, clip: Clip, a: int, b: int):
        """The clip's sound between two timeline samples, before its effects."""
        item, speed, start = scene.item(clip), clip.speed, scene.sample(clip.start)
        pitch = clip.values.get("pitch", 0.0)
        shifted = A.is_animated(pitch) or pitch != 0 or voice_pitch(clip) or (speed != 100 and A.value_at(clip.values.get("keep_pitch", 0.0), 0) > 0.5)
        if speed == 100 and not shifted:
            at = scene.sample(clip.offset) + a - start
            silent = min(b - a, max(0, -at))  # a crossfade can start before the beginning of the file
            if silent:
                rest = self._open(item, _Sound, at + silent, lambda s, p: s.read(p, b - a - silent)) if b - a > silent else None
                return np.concatenate((np.zeros((silent, 2), np.float32), rest)) if rest is not None else None
            return self._open(item, _Sound, at, lambda s, p: s.read(p, b - a))
        if speed == 0:
            return None
        per_frame = AUDIO_RATE / float(scene.rate)
        if shifted:
            return self._shifted(scene, clip, item, a - start, b - start, per_frame, pitch)
        edges = np.arange(a, b + 1) / per_frame - clip.start  # in frames, from the start of the clip
        if A.is_animated(speed):
            whole = np.arange(int(np.floor(edges[0])), int(np.ceil(edges[-1])) + 1)
            source = np.interp(edges, whole, [clip.source(int(n)) for n in whole])
        else:
            source = clip.offset + edges * speed / 100
        where = source * per_frame
        return self._open(item, _Stretch, where[0], lambda s, _: s.read(where))

    def _shifted(self, scene: Scene, clip: Clip, item: MediaItem, a: int, b: int, per_frame: float, pitch):
        """With its pitch changed, or kept although the speed changes."""
        kept = A.value_at(clip.values.get("keep_pitch", 0.0), 0) > 0.5

        def where(samples):
            return np.array([clip.source(s / per_frame) * per_frame for s in samples])

        def semitones(sample):
            moved = A.value_at(pitch, sample / per_frame) + voice_pitch(clip)
            speed = abs(A.value_at(clip.speed, sample / per_frame)) / 100
            return moved if kept or speed in (0, 1) else moved + 12 * np.log2(speed)
        if self._grains.get(clip.id, (None,))[0] is not clip:
            self._grains[clip.id] = clip, Grains()
            if len(self._grains) > 40:
                self._grains.pop(next(iter(self._grains)))
        grains = self._grains[clip.id][1]

        def read(sound, _):
            result = grains.read(a, b, sound.fetch, where, semitones)
            sound.position = where([b])[0]
            return result
        return self._open(item, _Stretch, where([a])[0], read)

    def _open(self, item: MediaItem, kind, at: float, read):
        if item.path in self._bad:
            return None
        try:
            sounds = self._sounds.setdefault((item.path, kind), [])
            # A file already at this spot can be used again, even within one block, when a cut simply carries on.
            free = [s for s in sounds if s.used != self._count or abs(s.position - at) <= 2]
            sound = min(free, key=lambda s: abs(s.position - at), default=None)
            if sound is None:
                sound = _Nested(self.scene.nested[item.id][0]) if item.kind == "sequence" else _Sound(item.path)
                sound = _Stretch(sound) if kind is _Stretch else sound
                sounds.append(sound)
            elif abs(sound.position - at) <= 2:
                at = sound.position
            sound.used = self._count
            return read(sound, at)
        except Exception as e:
            if self.scene.strict:
                raise
            log.warning("%s cannot be heard: %s", item.path, e)
            self._bad.add(item.path)
            self.problem = unreadable(item, e)
            return None


def unreadable(item: MediaItem, error: Exception) -> str:
    return f"{item.name} is missing. Right-click it in the media list and choose Locate file." if item.missing else f"{item.name}: {error}"


def offline_media(scene: Scene) -> list[str]:
    """Names of files the timeline uses that cannot be found."""
    used = {c.media for t in scene.tracks for c in t.clips}
    for key in used & scene.sequences.keys():
        used |= {c.media for s in uses(key, scene.sequences.values()) for t in scene.sequences[s].tracks for c in t.clips}
    return sorted({m.name for m in scene.media.values() if m.id in used and not os.path.isfile(m.path)})
