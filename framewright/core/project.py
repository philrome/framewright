"""The project document and its file format. No UI or codec code belongs here."""
import json
import os
import shutil
import uuid
from dataclasses import asdict, dataclass, field, fields
from fractions import Fraction
from math import isfinite
from pathlib import Path

from .animation import Key, Value, source_at

FORMAT = "framewright-project"
VERSION = 4
EXTENSION = ".fwproj"

# MIGRATIONS[n] upgrades a version n document (a plain dict, changed in place) to version n + 1.
def _add_timeline(doc: dict):
    doc["tracks"], doc["markers"] = [asdict(t) for t in default_tracks()], []
    for item in doc["media"]:
        item["alpha"] = True  # unknown, and this is the safe assumption


def _gain_to_values(doc: dict):
    for track in doc["tracks"]:
        for clip in track["clips"]:
            gain = clip.pop("gain", 0.0)
            clip["values"] = {"gain": gain} if gain else {}


MIGRATIONS = {1: _add_timeline, 2: _gain_to_values,
              3: lambda doc: None}  # version 4 only added fields, and their defaults are right for older projects


class ProjectError(Exception):
    """A message that is safe to show to the user."""


def new_id() -> str:
    return uuid.uuid4().hex


@dataclass
class MediaItem:
    path: str
    kind: str  # "video", "audio" or "image"
    id: str = field(default_factory=new_id)
    width: int = 0  # as displayed: after rotation and pixel aspect ratio
    height: int = 0
    rate: Fraction = Fraction(30)
    frames: int = 1
    duration: float = 0.0  # seconds
    has_audio: bool = False
    audio_rate: int = 0
    channels: int = 0
    video_codec: str = ""
    audio_codec: str = ""
    file_size: int = 0
    alpha: bool = False  # may be see-through
    folder: str = ""
    credit: str = ""  # how to name the maker, for sounds found online

    @property
    def name(self) -> str:
        return Path(self.path).name

    @property
    def missing(self) -> bool:
        return not os.path.isfile(self.path)


@dataclass(frozen=True)
class Effect:
    kind: str  # a name in render/effects.py
    values: dict[str, Value] = field(default_factory=dict)  # only those that differ from the default
    on: bool = True
    file: str = ""  # for effects that read one, such as a LUT
    id: str = field(default_factory=new_id)


@dataclass(frozen=True)
class Tracker:
    """Where something in the picture goes: four corners at each tracked frame. Frames where it was lost have no key."""
    name: str
    mode: str  # "point", "object" or "planar"
    values: dict[str, Value]  # "corners": x and y of each, clockwise from the top left, as fractions of the picture
    id: str = field(default_factory=new_id)


@dataclass(frozen=True)
class Follow:
    """Moves along with a tracker, by how far it has gone from `origin`.

    `origin` is in fractions of the picture for a mask, and of the canvas for a clip that follows another one.
    """
    tracker: str
    origin: tuple[float, ...]
    how: str = "all"  # or "move" for the position only, or "top" for that of the top edge


@dataclass(frozen=True)
class Text:
    content: str
    font: str = "Segoe UI"
    bold: bool = True
    italic: bool = False
    align: str = "center"  # "left", "center" or "right"
    arrive: str = ""  # a name in render/text.py ANIMATIONS
    leave: str = ""
    by: str = "word"  # what is animated one after the other: "letter", "word", "line" or "all"
    spoken: str = ""  # how the word being said stands out: "", "color", "box" or "reveal"
    words: tuple[tuple[float, float], ...] = ()  # when each word is said, in frames of the clip. Empty spreads them evenly
    values: dict[str, Value] = field(default_factory=dict)  # see animation.TEXT


@dataclass(frozen=True)
class Mask:
    """A closed Bezier shape. Each point is six numbers: x, y, and the offsets of its handles before and after it,
    all as fractions of the picture's width and height."""
    values: dict[str, Value]  # see animation.MASK; "path" is always there
    name: str = "Mask"
    mode: str = "add"  # "add", "subtract" or "intersect", with the masks above it in the list
    invert: bool = False
    on: bool = True
    target: str = ""  # the effect it limits, or empty to cut out the clip itself
    follow: Follow | None = None  # a tracker of the same clip
    id: str = field(default_factory=new_id)


@dataclass(frozen=True)
class Transition:
    kind: str  # a name in render/effects.py, or "fade" for sound
    length: int
    values: dict[str, Value] = field(default_factory=dict)


@dataclass(frozen=True)
class Steady:
    """How the camera shook, measured in the media itself, so it still fits after the clip is cut, reversed or slowed down."""
    first: int  # media frame, counted at the project's rate, that the path begins at
    path: tuple[tuple[float, ...], ...]  # for each frame: how far it has gone in widths and heights, turned in degrees, and grown as a logarithm
    per_second: float  # frames
    aspect: float  # width of the picture divided by its height
    level: str = "normal"  # see steady.LEVELS


@dataclass(frozen=True)
class Clip:
    """Part of a media item on a track. All positions are in timeline frames."""
    media: str  # MediaItem id, Sequence id, or empty for clips the app draws itself
    start: int
    length: int
    offset: float = 0  # where in the media it begins; a whole number at normal speed
    link: str = ""  # clips with the same link are selected and edited together
    values: dict[str, Value] = field(default_factory=dict)  # see animation.CLIP; only those changed
    effects: tuple[Effect, ...] = ()
    masks: tuple[Mask, ...] = ()
    blend: str = "normal"
    intro: Transition | None = None  # from the clip before if it touches this one, otherwise from nothing
    outro: Transition | None = None  # to nothing; ignored when the next clip has an intro from this one
    role: str = ""  # "" for media, or "text", "sticker", "solid", "adjust" (its effects change everything below) or "sequence"
    text: Text | None = None
    trackers: tuple[Tracker, ...] = ()
    follow: Follow | None = None  # a tracker of another clip
    steady: Steady | None = None  # takes the shaking of the camera away
    smooth: str = ""  # what slow motion shows between two frames, see between.MODES
    backdrop: str = ""  # what fills the frame behind a picture that does not, see scene.BACKDROPS
    cutout: str = ""  # "people" takes away what is behind them, see media/cutout.py
    voice: str = ""  # a changed voice, see sound.VOICES
    sticker: str = ""  # which one, for that role. See render/stickers.py
    id: str = field(default_factory=new_id)

    @property
    def end(self) -> int:
        return self.start + self.length

    @property
    def speed(self) -> Value:
        """Percent. Negative plays backwards and 0 freezes."""
        return self.values.get("speed", 100.0)

    def source(self, frame: float) -> float:
        """Position in the media, in timeline frames, `frame` frames into the clip."""
        return source_at(self.offset, self.speed, frame)


@dataclass(frozen=True)
class Track:
    kind: str  # "video" or "audio"
    name: str
    clips: tuple[Clip, ...] = ()  # in order, never overlapping
    muted: bool = False  # hidden, for video
    solo: bool = False
    locked: bool = False
    height: int = 58
    gain: float = 0.0  # dB
    pan: float = 0.0  # -100 left to 100 right
    id: str = field(default_factory=new_id)


def default_tracks() -> tuple[Track, ...]:
    return Track("video", "V2"), Track("video", "V1"), Track("audio", "A1"), Track("audio", "A2")


@dataclass(frozen=True)
class Sequence:
    """A timeline that can be used as a clip in another."""
    name: str
    tracks: tuple[Track, ...]
    markers: tuple[int, ...] = ()
    id: str = field(default_factory=new_id)


MAIN = "main"  # id of the sequence that is exported


@dataclass
class Project:
    name: str = "Untitled"
    width: int = 1920
    height: int = 1080
    rate: Fraction = Fraction(30)
    id: str = field(default_factory=new_id)
    media: list[MediaItem] = field(default_factory=list)
    tracks: tuple[Track, ...] = field(default_factory=default_tracks)  # screen order, see timeline.py
    markers: tuple[int, ...] = ()
    # `tracks` and `markers` belong to the sequence that is open. The others, including the main one then, are here.
    open: str = MAIN
    open_name: str = "Main timeline"
    sequences: tuple[Sequence, ...] = ()
    fonts: tuple[str, ...] = ()  # font files the user added

    def opened(self) -> Sequence:
        return Sequence(self.open_name, self.tracks, self.markers, self.open)

    def all_sequences(self) -> tuple[Sequence, ...]:
        return self.opened(), *self.sequences

    def entered(self, sequence_id: str) -> dict:
        """The fields to change to work on another sequence."""
        new = next(s for s in self.sequences if s.id == sequence_id)
        rest = tuple(self.opened() if s is new else s for s in self.sequences)
        return {"open": new.id, "open_name": new.name, "tracks": new.tracks, "markers": new.markers, "sequences": rest}

    def name_of(self, clip: Clip) -> str:
        if clip.role == "text":
            return " ".join(clip.text.content.split()) or "Text"
        if clip.role == "sequence":
            return next((s.name for s in self.all_sequences() if s.id == clip.media), "Unknown")
        return {"solid": "Solid colour", "adjust": "Adjustment layer", "sticker": "Sticker"}.get(clip.role) or next(
            (m.name for m in self.media if m.id == clip.media), "Unknown")


def uses(sequence_id: str, sequences) -> set[str]:
    """Ids of the sequences inside one, at any depth, including itself."""
    by_id, found, waiting = {s.id: s for s in sequences}, set(), [sequence_id]
    while waiting:
        now = waiting.pop()
        if now not in found and now in by_id:
            found.add(now)
            waiting += [c.media for t in by_id[now].tracks for c in t.clips if c.role == "sequence"]
    return found


def _relative(path: str, folder: Path) -> str:
    try:
        return Path(os.path.relpath(path, folder)).as_posix()
    except ValueError:
        return ""  # different drive: only the absolute path can work


def _files(doc: dict):
    """The (holder, key) of every path outside the media list."""
    for tracks in (doc["tracks"], *(s["tracks"] for s in doc.get("sequences", ()))):
        for effect in (e for t in tracks for c in t["clips"] for e in c.get("effects", ()) if e.get("file")):
            yield effect


def to_dict(project: Project, folder: Path | None = None) -> dict:
    doc = {"format": FORMAT, "version": VERSION, **asdict(project)}
    doc["rate"] = str(project.rate)
    for item in doc["media"]:
        item["rate"] = str(item["rate"])
        if folder:
            item["relative_path"] = _relative(item["path"], folder)
    if folder:
        for effect in _files(doc):
            effect["relative_file"] = _relative(effect["file"], folder)
        doc["relative_fonts"] = [_relative(f, folder) for f in project.fonts]
    return doc


def _build(cls, data: dict):
    known = {f.name for f in fields(cls)}
    values = {k: v for k, v in data.items() if k in known}
    if "rate" in known:
        values["rate"] = Fraction(values["rate"])
        if values["rate"] <= 0:
            raise ValueError("frame rate must be positive")
    return cls(**values)


def _numbers(data) -> tuple[float, ...]:
    if not all(isinstance(n, (int, float)) and isfinite(n) for n in data):
        raise ValueError("a setting is not a number")
    return tuple(data)


def _build_values(data: dict) -> dict[str, Value]:
    def single(v):
        return _numbers(v) if isinstance(v, list) else _numbers([v])[0]

    def value(v):
        if not (isinstance(v, list) and v and isinstance(v[0], dict)):
            return single(v)
        keys = tuple(Key(k["frame"], single(k["value"]), _numbers(k["curve"])) for k in v)
        if any(len(k.curve) not in (0, 4) for k in keys) or any(a.frame >= b.frame for a, b in zip(keys, keys[1:])):
            raise ValueError("invalid keyframes")
        return keys
    return {name: value(v) for name, v in data.items()}


def _build_clip(data: dict) -> Clip:
    def parts(cls, items):
        return tuple(_build(cls, {**i, "values": _build_values(i["values"])}) for i in items)
    def follow(item):
        if not item:
            return None
        if len(item["origin"]) != 8 or item["how"] not in ("all", "move", "top"):
            raise ValueError("invalid link to a tracker")
        return _build(Follow, {**item, "origin": _numbers(item["origin"])})
    data = {**data, "values": _build_values(data.get("values", {})), "effects": parts(Effect, data.get("effects", ())),
            "masks": parts(Mask, [{**m, "follow": follow(m.get("follow"))} for m in data.get("masks", ())]),
            "trackers": parts(Tracker, data.get("trackers", ())), "follow": follow(data.get("follow"))}
    if data.get("text"):
        data["text"] = parts(Text, [{**data["text"], "words": tuple(_numbers(w) for w in data["text"]["words"])}])[0]
        if any(len(w) != 2 for w in data["text"].words):
            raise ValueError("invalid word times")
    if data.get("role", "") not in ("", "text", "sticker", "solid", "adjust", "sequence") or (data.get("role") == "text") != bool(data.get("text")):
        raise ValueError("unknown kind of clip")
    if steady := data.get("steady"):
        path = tuple(_numbers(p) for p in steady["path"])
        if not path or any(len(p) != 4 for p in path) or min(_numbers([steady["per_second"], steady["aspect"]])) <= 0 or \
                steady["level"] not in ("normal", "little", "smooth"):
            raise ValueError("invalid stabilising")
        data["steady"] = _build(Steady, {**steady, "path": path})
    if data.get("smooth", "") not in ("", "blend", "flow"):
        raise ValueError("unknown kind of slow motion")
    if not all(isinstance(data.get(name, ""), str) for name in ("voice", "sticker", "blend", "backdrop", "cutout")):
        raise ValueError("a name is not text")
    for tracker in data["trackers"]:
        corners = tracker.values["corners"]
        if any(len(k.value) != 8 for k in corners if isinstance(k, Key)) or not corners or not isinstance(corners[0], Key):
            raise ValueError("invalid tracker")
    for end in ("intro", "outro"):
        data[end] = parts(Transition, [data[end]])[0] if data.get(end) else None
        if data[end] and data[end].length < 1:
            raise ValueError("invalid transition")
    for mask in data["masks"]:
        path = mask.values["path"]
        shapes = [k.value for k in path] if path and isinstance(path[0], Key) else [path]
        if mask.mode not in ("add", "subtract", "intersect") or any(len(s) < 12 or len(s) % 6 for s in shapes):
            raise ValueError("invalid mask")
    return _build(Clip, data)


def _build_track(data: dict, media: set[str], sequences: set[str]) -> Track:
    clips = tuple(_build_clip(c) for c in data["clips"])
    last = 0
    for c in clips:
        known = {"": media, "sequence": sequences}.get(c.role, {""})
        if c.media not in known or c.start < last or c.length < 1 or not isfinite(c.offset):
            raise ValueError(f"invalid clip on track {data['name']}")
        last = c.end
    if data["kind"] not in ("video", "audio"):
        raise ValueError("unknown track kind")
    return _build(Track, {**data, "clips": clips})


def _find(path: str, relative: str, folder: Path | None) -> str:
    """The path, or where the file is now if the whole folder was moved."""
    if folder and relative and not os.path.isfile(path) and (folder / relative).is_file():
        return str((folder / relative).resolve())
    return path


def from_dict(doc: dict, folder: Path | None = None) -> Project:
    try:
        if doc["format"] != FORMAT:
            raise ProjectError("This is not a Framewright project.")
        version = doc["version"]
        if version > VERSION:
            raise ProjectError("This project was made with a newer version of the app. Update the app to open it.")
        while version < VERSION:
            MIGRATIONS[version](doc)
            version += 1
        media = []
        for effect in _files(doc):
            effect["file"] = _find(effect["file"], effect.get("relative_file"), folder)
        fonts = doc.get("fonts", ())
        fonts = tuple(_find(f, r, folder) for f, r in zip(fonts, doc.get("relative_fonts") or [""] * len(fonts)))
        for data in doc["media"]:
            item = _build(MediaItem, data)
            relative = data.get("relative_path")
            if folder and relative and item.missing and (folder / relative).is_file():
                item.path = str((folder / relative).resolve())
            media.append(item)
        ids, nested = {m.id for m in media}, {s["id"] for s in doc.get("sequences", ())} | {doc.get("open", MAIN)}

        def tracks(data):
            return tuple(_build_track(t, ids, nested) for t in data)
        sequences = tuple(_build(Sequence, {**s, "tracks": tracks(s["tracks"]), "markers": tuple(s["markers"])})
                          for s in doc.get("sequences", ()))
        project = _build(Project, {**doc, "media": media, "tracks": tracks(doc["tracks"]), "markers": tuple(doc["markers"]),
                                   "sequences": sequences, "fonts": fonts})
        every = project.all_sequences()
        for s in every:
            if any(s.id in uses(c.media, every) for t in s.tracks for c in t.clips if c.role == "sequence"):
                raise ValueError(f"{s.name} contains itself")
        if MAIN not in {s.id for s in every}:
            raise ValueError("the main timeline is missing")
        return project
    except (KeyError, TypeError, ValueError, AttributeError, ZeroDivisionError) as e:
        raise ProjectError(f"The project file is damaged and cannot be read ({type(e).__name__}: {e}).") from e


def write_json(path: Path, doc: dict) -> None:
    """Write fully to disk, then swap into place, so a crash cannot leave half a file."""
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(doc, f, indent=1, ensure_ascii=False)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def read_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except OSError as e:
        raise ProjectError(f"The file could not be opened: {e.strerror or e}") from e
    except ValueError as e:
        raise ProjectError(f"The project file is damaged and cannot be read ({e}).") from e


def backup(path: Path) -> Path:
    """Where the version before the last save is kept."""
    return path.with_name(path.name + ".bak")


def save(project: Project, path: Path) -> None:
    if path.exists():
        shutil.copy2(path, backup(path))
    write_json(path, to_dict(project, path.parent))


def load(path: Path) -> Project:
    return from_dict(read_json(path), path.parent)


def relink(project: Project, item: MediaItem, found: MediaItem) -> None:
    """Point `item` at the file described by `found`, keeping its identity."""
    if found.kind != item.kind:
        raise ProjectError(f"{item.name} is {item.kind}, but the chosen file is {found.kind}.")
    found.id, found.folder = item.id, item.folder
    project.media[project.media.index(item)] = found
