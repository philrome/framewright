"""Timeline edits. Each takes a tuple of tracks and returns a new one, so previews and undo are just references.

Tracks are in screen order: video from the top layer down to V1, then audio from A1 down.
"""
from bisect import bisect_right
from dataclasses import replace
from fractions import Fraction
from math import floor

from . import steady as ST
from .animation import CLIP, evaluate, is_animated, source_at, speed_keys, stretch, value_at
from .animation import shift as shift_keys
from .project import Clip, Effect, MediaItem, Project, Sequence, Track, Transition, new_id

Tracks = tuple[Track, ...]
STILL_SECONDS = 5


# --- looking things up -----------------------------------------------------------------------------------------------

def clip_at(track: Track, frame: int) -> Clip | None:
    i = bisect_right(track.clips, frame, key=lambda c: c.start) - 1
    return track.clips[i] if i >= 0 and frame < track.clips[i].end else None


def end_of(tracks: Tracks) -> int:
    return max((t.clips[-1].end for t in tracks if t.clips), default=0)


def linked(tracks: Tracks, ids: set[str]) -> set[str]:
    """`ids` plus everything grouped with them."""
    groups = {c.link for t in tracks for c in t.clips if c.id in ids and c.link}
    return ids | {c.id for t in tracks for c in t.clips if c.link in groups}


def edit_points(tracks: Tracks, ignore: set[str] = frozenset()) -> list[int]:
    return sorted({p for t in tracks for c in t.clips if c.id not in ignore for p in (c.start, c.end)})


def media_length(item: MediaItem, rate: Fraction) -> int | None:
    """Available length in timeline frames. None means any length, as for images."""
    return None if item.kind == "image" else max(1, floor(Fraction(item.frames) / item.rate * rate))


def lengths(project: Project) -> dict[str, int | None]:
    """`media_length` of everything clips can use. Clips the app draws itself have no limit."""
    return {"": None, **{m.id: media_length(m, project.rate) for m in project.media},
            **{s.id: max(1, end_of(s.tracks)) for s in project.all_sequences()}}


def _fade_room(clip: Clip, other: Transition | None) -> int:
    """A transition may use the whole clip, or half if there is one at its other end too."""
    return (clip.length + 1) // 2 if other else clip.length


def intro_span(track: Track, i: int) -> tuple[int, int, bool] | None:
    """(first frame, frame after the last, whether the clip before takes part) of the transition into clip i."""
    clip = track.clips[i]
    if clip.intro is None:
        return None
    length, before = clip.intro.length, track.clips[i - 1] if i else None
    after = min(length, _fade_room(clip, clip.outro))
    if before is None or before.end != clip.start:
        return clip.start, clip.start + after, False
    return (clip.start - min(length // 2, _fade_room(before, before.intro)),
            clip.start + min(length - length // 2, after), True)


def outro_span(track: Track, i: int) -> tuple[int, int] | None:
    clip, after = track.clips[i], track.clips[i + 1] if i + 1 < len(track.clips) else None
    if clip.outro is None or after and after.start == clip.end and after.intro:
        return None
    return clip.end - min(clip.outro.length, _fade_room(clip, clip.intro)), clip.end


def showing(track: Track, frame: int) -> tuple[Clip | None, Clip | None, Transition | None, float]:
    """(outgoing clip, incoming clip, transition, progress 0 to 1). Outside transitions only the second is set."""
    i = bisect_right(track.clips, frame, key=lambda c: c.start) - 1
    for n in (i + 1, i):
        if 0 <= n < len(track.clips) and (span := intro_span(track, n)) and span[0] <= frame < span[1]:
            before = track.clips[n - 1] if span[2] else None
            return before, track.clips[n], track.clips[n].intro, (frame - span[0] + 0.5) / (span[1] - span[0])
    if i < 0 or frame >= track.clips[i].end:
        return None, None, None, 1.0
    if (span := outro_span(track, i)) and frame >= span[0]:
        return track.clips[i], None, track.clips[i].outro, (frame - span[0] + 0.5) / (span[1] - span[0])
    return None, track.clips[i], None, 1.0


def source_frame(clip: Clip, frame: int, length: int | None) -> int:
    """The media frame to show `frame` frames into the clip. Past either end of the media its last frame holds."""
    speed = value_at(clip.speed, frame)
    middle = min(max(speed / 200, -0.5), 0.5)  # sample inside the source frame, not on its edge
    found = floor(clip.source(frame) + middle + 1e-6)
    return max(0, found if length is None else min(found, length - 1))


def is_smooth(clip: Clip, frame: float) -> bool:
    """Whether new pictures are made between those of the media at this moment."""
    return bool(clip.smooth) and 0 < abs(value_at(clip.speed, frame)) < 100


def clip_values(clip: Clip, frame: int) -> dict:
    """Every setting of a clip at one moment, and under "steady" what takes the shaking away."""
    values = evaluate(clip.values, CLIP, frame)
    if clip.steady:
        values["steady"] = ST.correction(clip.steady, clip.source(frame) if is_smooth(clip, frame) else source_frame(clip, frame, None))
    return values


# --- building blocks -------------------------------------------------------------------------------------------------

def _from(clip: Clip, frame: int, **changes) -> Clip:
    """The part of `clip` from `frame` on."""
    return replace(_cut_start(clip, frame - clip.start), **{"start": frame, "intro": None, **changes})


def each_value(clip: Clip, change) -> Clip:
    """Apply `change` to every setting of the clip, its effects and its masks."""
    def fix(values):
        return {name: change(v) for name, v in values.items()}
    return replace(clip, values=fix(clip.values), effects=tuple(replace(e, values=fix(e.values)) for e in clip.effects),
                   masks=tuple(replace(m, values=fix(m.values)) for m in clip.masks),
                   trackers=tuple(replace(t, values=fix(t.values)) for t in clip.trackers),
                   text=clip.text and replace(clip.text, values=fix(clip.text.values)))


def _move_words(clip: Clip, change) -> Clip:
    """Apply `change` to the times words are said."""
    if not (clip.text and clip.text.words):
        return clip
    return replace(clip, text=replace(clip.text, words=tuple((change(a), change(b)) for a, b in clip.text.words)))


def _cut_start(clip: Clip, frames: int) -> Clip:
    """Begin `frames` later in the same footage (earlier if negative), leaving animation where it was in the picture."""
    if not frames:
        return clip
    clip = _move_words(clip, lambda t: t - frames)
    return replace(each_value(clip, lambda v: shift_keys(v, -frames)), length=clip.length - frames, offset=clip.source(frames))


def _without(clip: Clip, a: int, b: int) -> list[Clip]:
    if b <= clip.start or a >= clip.end:
        return [clip]
    parts = [replace(clip, length=a - clip.start, outro=None)] if clip.start < a else []
    if clip.end > b:
        parts.append(_from(clip, b, id=new_id() if parts else clip.id))
    return parts


def overwrite(track: Track, clips: list[Clip]) -> Track:
    """Put clips on a track, trimming away whatever they cover."""
    kept = list(track.clips)
    for new in clips:
        kept = [part for old in kept for part in _without(old, new.start, new.end)]
    return replace(track, clips=tuple(sorted([*kept, *clips], key=lambda c: c.start)))


def _open(tracks: Tracks, ids: set[str]) -> set[str]:
    """Leave out clips on locked tracks."""
    return {c.id for t in tracks if not t.locked for c in t.clips if c.id in ids}


def _relink(clips: list[Clip]) -> list[Clip]:
    """Copies with new ids whose groups are separate from the originals'."""
    groups = {}
    return [replace(c, id=new_id(), link=c.link and groups.setdefault(c.link, new_id())) for c in clips]


SLIM = 36  # height of a track that only has names to show


def add_track(tracks: Tracks, kind: str, height: int = 0) -> Tracks:
    """Video goes on top, audio at the bottom."""
    used = {t.name for t in tracks}
    number = next(n for n in range(1, len(tracks) + 2) if f"{kind[0].upper()}{n}" not in used)
    track = Track(kind, f"{kind[0].upper()}{number}")
    track = replace(track, height=height or track.height)
    return (track, *tracks) if kind == "video" else (*tracks, track)


# --- edits -----------------------------------------------------------------------------------------------------------

def set_track(tracks: Tracks, track_id: str, **changes) -> Tracks:
    return tuple(replace(t, **changes) if t.id == track_id else t for t in tracks)


def set_clips(tracks: Tracks, ids: set[str], **changes) -> Tracks:
    ids = _open(tracks, ids)
    return tuple(replace(t, clips=tuple(replace(c, **changes) if c.id in ids else c for c in t.clips)) for t in tracks)


def change_clips(tracks: Tracks, ids: set[str], change) -> Tracks:
    """Replace each clip with `change(clip)`."""
    ids = _open(tracks, ids)
    return tuple(replace(t, clips=tuple(change(c) if c.id in ids else c for c in t.clips))
                 if any(c.id in ids for c in t.clips) else t for t in tracks)


def _owner(clip: Clip, owner: str | None):
    """(field, item) that holds some settings: None for the clip itself, "intro", "outro", "text", an effect, mask or tracker
    id, or "kind:" and the name of an effect for the first of that kind."""
    if owner in ("intro", "outro", "text"):
        return owner, getattr(clip, owner)
    if owner.startswith("kind:"):
        return "effects", next((e for e in clip.effects if e.kind == owner[5:]), None)
    return next(((name, item) for name in ("effects", "masks", "trackers") for item in getattr(clip, name) if item.id == owner), ("", None))


def settings(clip: Clip, owner: str | None) -> dict:
    if owner is None:
        return clip.values
    item = _owner(clip, owner)[1]
    return item.values if item else {}


def with_setting(clip: Clip, owner: str | None, name: str, value) -> Clip:
    if owner is None:
        return replace(clip, values={**clip.values, name: value})
    field, item = _owner(clip, owner)
    if item is None and owner.startswith("kind:"):  # its first setting adds the effect
        return replace(clip, effects=(*clip.effects, Effect(owner[5:], {name: value})))
    if item is None:
        return clip
    new = replace(item, values={**item.values, name: value})
    if field == owner:
        return replace(clip, **{field: new})
    return replace(clip, **{field: tuple(new if i is item else i for i in getattr(clip, field))})


def with_effect(clip: Clip, effect: Effect) -> Clip:
    """Add an effect after the others, except a key, which has to see the colours as they were filmed."""
    return replace(clip, effects=(effect, *clip.effects) if effect.kind == "chroma" else (*clip.effects, effect))


def insert(tracks: Tracks, item: MediaItem, frame: int, rate: Fraction, track_id: str = "") -> tuple[Tracks, set[str]]:
    """Place media at `frame`, on the given track where it fits. Sound goes to the matching audio track."""
    length = media_length(item, rate) or max(1, round(STILL_SECONDS * rate))
    kinds = (["video"] if item.kind != "audio" else []) + (["audio"] if item.has_audio else [])
    link = new_id() if len(kinds) == 2 else ""
    target = next((t for t in tracks if t.id == track_id and not t.locked), None)
    rank = 0  # 0 is V1 or A1
    if target:
        same = [t for t in tracks if t.kind == target.kind]
        rank = same.index(target) if target.kind == "audio" else len(same) - 1 - same.index(target)
    added = set()
    for kind in kinds:
        choices = [t for t in tracks if t.kind == kind]
        if kind == "video":
            choices.reverse()
        chosen = choices[rank] if rank < len(choices) and not choices[rank].locked else \
            next((t for t in choices if not t.locked), None)
        if chosen is None:
            tracks = add_track(tracks, kind)
            chosen = tracks[0] if kind == "video" else tracks[-1]
        clip = Clip(item.id, max(0, frame), length, link=link)
        added.add(clip.id)
        tracks = tuple(overwrite(t, [clip]) if t is chosen else t for t in tracks)
    return tracks, added


def place(tracks: Tracks, clip: Clip, track_id: str = "") -> Tracks:
    """Put a clip on the given track if it has room there, or on the lowest one above everything it would share the screen with."""
    def full(track):
        return track.locked or any(c.start < clip.end and clip.start < c.end for c in track.clips)
    row = next((t for t in tracks if t.id == track_id and t.kind == "video" and not full(t)), None)
    if row is None:
        free = None
        for track in (t for t in tracks if t.kind == "video"):
            if full(track):
                break
            free = track
        if free is None:
            tracks = add_track(tracks, "video", SLIM if clip.role in ("text", "sticker", "adjust") else 0)
            free = tracks[0]
        row = free
    return tuple(overwrite(t, [clip]) if t is row else t for t in tracks)


def place_sound(tracks: Tracks, clip: Clip) -> Tracks:
    """Put a clip on the first audio track that has room for it, or on a new one."""
    free = next((t for t in tracks if t.kind == "audio" and not t.locked and not any(c.start < clip.end and clip.start < c.end for c in t.clips)), None)
    if free is None:
        tracks = add_track(tracks, "audio")
        free = tracks[-1]
    return tuple(overwrite(t, [clip]) if t is free else t for t in tracks)


def nest(tracks: Tracks, ids: set[str], name: str) -> tuple[Tracks, Sequence | None, set[str]]:
    """Turn clips into one compound clip. Returns the tracks, the new sequence and the new clips' ids."""
    ids = _open(tracks, ids)
    rows = [replace(t, clips=tuple(c for c in t.clips if c.id in ids), muted=False, solo=False, locked=False) for t in tracks]
    chosen = [c for t in rows for c in t.clips]
    if not chosen:
        return tracks, None, set()
    start, end = min(c.start for c in chosen), max(c.end for c in chosen)
    inside = tuple(replace(t, id=new_id(), clips=tuple(replace(c, start=c.start - start) for c in t.clips)) for t in rows if t.clips)
    sequence = Sequence(name, inside)
    result, link, new = delete(tracks, ids), new_id(), set()
    for kind in dict.fromkeys(t.kind for t in inside):
        clip = Clip(sequence.id, start, end - start, role="sequence", link=link)
        new.add(clip.id)
        # The lowest row the clips came from, if its other clips leave room.
        used = [t.id for t in rows if t.kind == kind and t.clips]
        wanted = next((t for t in result if t.id == (used[-1] if kind == "video" else used[0])))
        if any(c.start < end and start < c.end for c in wanted.clips):
            result = add_track(result, kind)
            wanted = result[0] if kind == "video" else result[-1]
        result = tuple(overwrite(t, [clip]) if t is wanted else t for t in result)
    emptied = {t.id for t in rows if t.clips}
    return tuple(t for t in result if t.clips or t.id not in emptied), sequence, new


def split(tracks: Tracks, frame: int, ids: set[str] | None = None) -> Tracks:
    """Cut at `frame`: the given clips, or every clip there."""
    groups = {}

    def cut(clip):
        if not clip.start < frame < clip.end or (ids is not None and clip.id not in ids):
            return (clip,)
        link = clip.link and groups.setdefault(clip.link, new_id())
        return replace(clip, length=frame - clip.start, outro=None), _from(clip, frame, id=new_id(), link=link)
    return tuple(t if t.locked else replace(t, clips=tuple(p for c in t.clips for p in cut(c))) for t in tracks)


def delete(tracks: Tracks, ids: set[str], ripple: bool = False) -> Tracks:
    """Remove clips. With `ripple`, later clips on those tracks move up to close the gaps."""
    ids = _open(tracks, ids)
    result = []
    for track in tracks:
        kept, shift = [], 0
        for clip in track.clips:
            if clip.id in ids:
                shift += clip.length if ripple else 0
            else:
                kept.append(replace(clip, start=clip.start - shift) if shift else clip)
        result.append(replace(track, clips=tuple(kept)))
    return tuple(result)


def move(tracks: Tracks, ids: set[str], delta: int, shift: int = 0, kind: str = "") -> Tracks:
    """Move clips by `delta` frames. Those of `kind` also move `shift` rows down the screen.

    Going above the top video track or below the last audio track makes a new one.
    """
    ids = _open(tracks, ids)
    moving = [(i, c) for i, t in enumerate(tracks) for c in t.clips if c.id in ids]
    if not moving:
        return tracks
    delta = max(delta, -min(c.start for _, c in moving))
    rows = [i for i, t in enumerate(tracks) if t.kind == kind]
    used = [i for i, _ in moving if i in rows]
    if not used:
        shift = 0
    if shift:
        low, high = rows[0] - min(used), rows[-1] - max(used)
        shift = min(max(shift, low - (kind == "video")), high + (kind == "audio"))
        if shift < low:
            tracks, moving = add_track(tracks, "video"), [(i + 1, c) for i, c in moving]
            rows = [i + 1 for i in rows]
        elif shift > high:
            tracks = add_track(tracks, "audio")
        if any(tracks[i + shift].locked for i, _ in moving if i in rows):
            shift = 0
    landed = {}
    for i, clip in moving:
        landed.setdefault(i + shift if i in rows else i, []).append(replace(clip, start=clip.start + delta))
    return tuple(overwrite(replace(t, clips=tuple(c for c in t.clips if c.id not in ids)), landed.get(i, []))
                 for i, t in enumerate(tracks))


def trim(tracks: Tracks, ids: set[str], edge: str, delta: int, lengths: dict[str, int | None],
         ripple: bool = False) -> Tracks:
    """Move the "start" or "end" edge of clips. `lengths` gives each media id's `media_length`.

    The edge stops at the end of the source, and at the neighbouring clip unless `ripple` pushes it along.
    """
    ids = _open(tracks, ids)
    low, high = [], []
    for track in tracks:
        for i, c in enumerate(track.clips):
            if c.id not in ids:
                continue
            room_before, room_after = _room(c, lengths[c.media])
            if edge == "start":
                high.append(c.length - 1)
                if room_before is not None:
                    low.append(-room_before)
                if not ripple:
                    low.append((track.clips[i - 1].end if i else 0) - c.start)
            else:
                low.append(1 - c.length)
                if room_after is not None:
                    high.append(room_after)
                if not ripple and i + 1 < len(track.clips):
                    high.append(track.clips[i + 1].start - c.end)
    if low:
        delta = max(delta, max(low))
    if high:
        delta = min(delta, min(high))

    result = []
    for track in tracks:
        clips, moved = [], 0
        for c in track.clips:
            start = c.start + moved
            if c.id in ids:
                change = -delta if edge == "start" else delta
                if edge == "start" and not ripple:
                    start += delta
                if edge == "end":
                    c = replace(c, length=c.length + delta)
                elif lengths[c.media] is None:
                    c = replace(_cut_start(c, delta), offset=c.offset)
                else:
                    c = _cut_start(c, delta)
                moved += change if ripple else 0
            clips.append(replace(c, start=start) if start != c.start else c)
        result.append(replace(track, clips=tuple(clips)))
    return tuple(result)


def _room(clip: Clip, available: int | None) -> tuple[int | None, int | None]:
    """How many frames the start and the end can still be pulled outwards. None means any number."""
    speed = clip.speed
    if available is None or is_animated(speed) or speed == 0:  # a ramp holds the last frame when footage runs out
        return None, None
    def frames(distance):
        return max(0, floor(distance / abs(speed) * 100 + 1e-6))
    end = clip.source(clip.length)
    before, after = (clip.offset, available - end) if speed > 0 else (available - clip.offset, end)
    return frames(before), frames(after)


def set_speed(tracks: Tracks, ids: set[str], percent: float | tuple, ripple: bool = False) -> Tracks:
    """Play the same footage at a constant speed, backwards if negative, which changes how long the clip is.
    Or along a curve, as in animation.SPEED_CURVES.

    Later clips move along with `ripple`. Otherwise the clip stops where the next one starts.
    """
    ids, result, curve = _open(tracks, ids), [], percent if isinstance(percent, tuple) else ()
    if curve:  # work with its average
        percent = source_at(0, speed_keys(curve, 1000), 1000) / 10
    for track in tracks:
        clips, moved = [], 0
        for i, c in enumerate(track.clips):
            start = c.start + moved
            if c.id in ids and c.speed != percent:
                a, b = sorted((c.source(0), c.source(c.length)))
                length = max(1, round((b - a) / abs(percent) * 100)) if percent and b > a else c.length
                longer = length - c.length
                if not ripple and i + 1 < len(track.clips):
                    length = min(length, track.clips[i + 1].start - c.start)
                factor = Fraction(c.length + longer, c.length)
                c = each_value(c, lambda v: stretch(v, factor))
                c = replace(c, length=length, offset=b if percent < 0 else a, values={**c.values, "speed": speed_keys(curve, max(2, length)) if curve else percent})
                moved += longer if ripple else 0
            clips.append(replace(c, start=start) if start != c.start else c)
        result.append(replace(track, clips=tuple(clips)))
    return tuple(result)


def freeze(tracks: Tracks, frame: int, ids: set[str], length: int) -> Tracks:
    """Hold the picture at `frame` for `length` frames. Those tracks move along, with silence in the sound."""
    ids = _open(tracks, ids)
    chosen = {c.id for t in tracks for c in t.clips if c.id in ids and c.start <= frame < c.end}
    touched = [t.id for t in tracks if any(c.id in chosen for c in t.clips)]
    still = {t.id: next(c for c in t.clips if c.id in chosen) for t in tracks if t.id in touched and t.kind == "video"}
    if not still:
        return tracks
    result = []
    for track in split(tracks, frame, chosen):
        if track.id in touched:
            later = [replace(c, start=c.start + length) if c.start >= frame else c for c in track.clips]
            if track.id in still:
                source, at = still[track.id], frame - still[track.id].start
                hold = each_value(source, lambda v: value_at(v, at))  # animation stands still as well
                later.append(replace(hold, start=frame, length=length, offset=source_frame(source, at, None), id=new_id(),
                                     link="", intro=None, outro=None, values={**hold.values, "speed": 0.0}))
            track = replace(track, clips=tuple(sorted(later, key=lambda c: c.start)))
        result.append(track)
    return tuple(result)


def group(tracks: Tracks, ids: set[str], together: bool) -> Tracks:
    return set_clips(tracks, ids, link=new_id() if together else "")


def copy(tracks: Tracks, ids: set[str]) -> list[tuple[str, int, Clip]]:
    """(kind, rank, clip) for each clip, where rank 0 is V1 or A1."""
    result = []
    for kind in ("video", "audio"):
        rows = [t for t in tracks if t.kind == kind]
        for rank, track in enumerate(reversed(rows) if kind == "video" else rows):
            result += [(kind, rank, c) for c in track.clips if c.id in ids]
    return result


def paste(tracks: Tracks, copied: list[tuple[str, int, Clip]], frame: int) -> tuple[Tracks, set[str]]:
    """Place copies so the earliest starts at `frame`, each on the track it came from."""
    delta = frame - min(c.start for _, _, c in copied)
    clips = _relink([replace(c, start=c.start + delta) for _, _, c in copied])
    landed = {}
    for (kind, rank, _), clip in zip(copied, clips):
        while len(rows := [t for t in tracks if t.kind == kind]) <= rank:
            tracks = add_track(tracks, kind)
        row = rows[len(rows) - 1 - rank] if kind == "video" else rows[rank]
        if not row.locked:
            landed.setdefault(row.id, []).append(clip)
    return (tuple(overwrite(t, landed[t.id]) if t.id in landed else t for t in tracks),
            {c.id for clips in landed.values() for c in clips})


def rescale(tracks: Tracks, factor: Fraction) -> Tracks:
    """Keep clips at the same time when the project frame rate changes."""
    def fit(track):
        clips, last = [], 0
        for c in track.clips:
            start = max(last, round(c.start * factor))
            last = max(start + 1, round(c.end * factor))
            offset = floor(c.offset * factor) if c.speed == 100 else float(c.offset * factor)
            fades = {end: t and replace(t, length=max(1, round(t.length * factor)))
                     for end, t in (("intro", c.intro), ("outro", c.outro))}
            c = _move_words(c, lambda t: float(t * factor))
            clips.append(replace(each_value(c, lambda v: stretch(v, factor)), start=start, length=last - start,
                                 offset=offset, steady=c.steady and ST.rescaled(c.steady, float(factor)), **fades))
        return replace(track, clips=tuple(clips))
    return tuple(fit(t) for t in tracks)


# --- undo ------------------------------------------------------------------------------------------------------------

class History:
    """Snapshots of the project. They are cheap because tracks and clips never change in place."""
    LIMIT = 500
    FIELDS = ("name", "width", "height", "rate", "media", "tracks", "markers", "open", "open_name", "sequences", "fonts")

    def __init__(self):
        self._undo, self._redo = [], []  # (label, key, snapshot)

    def _snapshot(self, project: Project) -> dict:
        return {f: getattr(project, f) for f in self.FIELDS} | {"media": list(project.media)}

    def record(self, project: Project, label: str, key=None):
        """Call before a change. Consecutive changes with the same `key` undo as one."""
        if not (key and self._undo and self._undo[-1][1] == key):
            self._undo.append((label, key, self._snapshot(project)))
            del self._undo[:-self.LIMIT]
        self._redo.clear()

    @property
    def undo_label(self) -> str:
        return self._undo[-1][0] if self._undo else ""

    @property
    def redo_label(self) -> str:
        return self._redo[-1][0] if self._redo else ""

    def undo(self, project: Project):
        self._step(project, self._undo, self._redo)

    def redo(self, project: Project):
        self._step(project, self._redo, self._undo)

    def _step(self, project, source, target):
        if source:
            label, _, state = source.pop()
            target.append((label, None, self._snapshot(project)))
            for name, value in state.items():
                setattr(project, name, value)
