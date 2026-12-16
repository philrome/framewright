"""Subtitle files (SRT) and turning timed speech into captions."""
import html
import re
from dataclasses import dataclass
from fractions import Fraction

from .project import Clip

_TIME = r"(\d+):(\d\d?):(\d\d?)[,.](\d{1,3})"
_TIMES = re.compile(_TIME + r"\s*-->\s*" + _TIME)
_TAGS = re.compile(r"</?(?:i|b|u|s|font|c)(?:[ .][^>]*)?>|\{\\[^}]*\}", re.IGNORECASE)


@dataclass(frozen=True)
class Cue:
    start: float  # seconds
    end: float
    text: str
    words: tuple[tuple[float, float], ...] = ()  # when each word is said


def decode(data: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-16") if data[:2] in (b"\xff\xfe", b"\xfe\xff") else ("utf-8-sig",):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            pass
    return data.decode("cp1252", errors="replace")  # what older Windows programs wrote


def read_srt(text: str) -> list[Cue]:
    """Every cue that can be understood, in order. Styling tags are dropped."""
    cues, times, lines = [], None, []

    def finish():
        content = html.unescape(_TAGS.sub("", "\n".join(lines))).strip()
        if times and content and times[1] > times[0]:
            cues.append(Cue(*times, content))
    for line in text.splitlines():
        if match := _TIMES.search(line):
            if lines and lines[-1].strip().isdigit():  # the number of this cue, when no empty line came before it
                lines.pop()
            finish()
            n = match.groups()
            times, lines = tuple(int(h) * 3600 + int(m) * 60 + int(s) + int(ms.ljust(3, "0")) / 1000
                                 for h, m, s, ms in (n[:4], n[4:])), []
        elif line.strip():
            lines.append(line)
        else:
            finish()
            times, lines = None, []
    finish()
    return sorted(cues, key=lambda c: c.start)


def write_srt(cues: list[Cue]) -> str:
    def stamp(seconds):
        ms = round(seconds * 1000)
        return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02},{ms % 1000:03}"
    return "\n".join(f"{i}\n{stamp(c.start)} --> {stamp(c.end)}\n{c.text}\n" for i, c in enumerate(cues, 1))


def of_clips(clips: list[Clip], rate: Fraction) -> list[Cue]:
    return [Cue(float(c.start / rate), float(c.end / rate), "\n".join(line for line in c.text.content.split("\n") if line.strip()))
            for c in sorted(clips, key=lambda c: c.start) if c.role == "text" and c.text.content.strip()]


def pieces(cue: Cue, most: int = 40) -> list[Cue]:
    """Cut a long stretch of timed speech into captions of about `most` characters."""
    words = cue.text.split()
    if len(words) != len(cue.words) or len(cue.text) <= most:
        return [cue]
    result, first, used = [], 0, 0
    for i, word in enumerate(words):
        used += len(word) + 1
        last = i + 1 == len(words)
        if last or used + len(words[i + 1]) > most or used > most / 2 and word[-1] in ".,!?;:" or cue.words[i + 1][0] - cue.words[i][1] > 0.7:
            result.append(Cue(cue.words[first][0], cue.words[i][1], " ".join(words[first:i + 1]), cue.words[first:i + 1]))
            first, used = i + 1, 0
    return result


def to_rows(cues: list[Cue], rate: Fraction, make) -> list[list[Clip]]:
    """Captions made by `make(start, length, cue)`. Those on screen at the same time are in separate rows."""
    rows = []
    for cue in cues:
        start = round(cue.start * rate)
        length = max(1, round(cue.end * rate) - start)
        row = next((r for r in rows if r[-1].end <= start), None)
        if row is None:
            rows.append(row := [])
        row.append(make(start, length, cue))
    return rows
