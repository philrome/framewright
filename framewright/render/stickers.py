"""Stickers: shapes drawn here, still and moving, and the colour emoji that come with Windows. No artwork is shipped.

To add a shape, add a line to SHAPES. It is SVG in a square of 100, filled with the sticker's colour. A white edge is put around it.
To add a moving one, add a line to MOVING: a function gives the SVG at a moment.
"""
import math
from functools import partial
import unicodedata

from PySide6.QtCore import QByteArray, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFontMetricsF, QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

from .. import system
from ..core.project import Clip
from ..media.decode import Picture
from .kinds import Kind
from .motions import LOOPS

SHARE = 0.32  # of the shorter side of the frame, at 100% scale
RED, YELLOW, BLUE, GREEN, PINK, ORANGE, PURPLE, WHITE, TEAL = (
    "#ff3b4e", "#ffd02e", "#2f8cff", "#2fc46b", "#ff5fa8", "#ff8a1f", "#8b5cf6", "#ffffff", "#19c3c3")
INK = "#1d1d24"


def _burst(points: int, inner: float, outer: float = 44) -> str:
    """A star or a jagged seal."""
    at = ((50 + r * math.sin(i * math.pi / points), 50 - r * math.cos(i * math.pi / points))
          for i in range(2 * points) for r in [inner if i % 2 else outer])
    return '<path d="M{}Z"/>'.format("L".join(f"{x:.2f} {y:.2f}" for x, y in at))


def _line(d: str, width: float) -> str:
    """Something drawn with a thick pen."""
    return f'<path d="{d}" fill="none" stroke="COLOR" stroke-width="{width}" stroke-linecap="round" stroke-linejoin="round"/>'


def _word(text: str, size: float, y: float = 50, color: str = "#fff", turn: float = 0) -> str:
    return (f'<text x="50" y="{y + size * 0.36:.1f}" font-family="Arial Black" font-size="{size}" text-anchor="middle" fill="{color}" '
            f'stroke="none" transform="rotate({turn} 50 {y})">{text}</text>')


HEART = '<path d="M50 88C20 64 8 48 8 32 8 18 19 9 31 9c8 0 15 4 19 11 4-7 11-11 19-11 12 0 23 9 23 23 0 16-12 32-42 56z"/>'
BUBBLE = '<path d="M18 14h64a10 10 0 0110 10v34a10 10 0 01-10 10H46L26 88l3-20H18A10 10 0 018 58V24a10 10 0 0110-10z"/>'
PILL = '<rect x="6" y="30" width="88" height="40" rx="20"/>'
SQUARE = '<rect x="6" y="26" width="88" height="48" rx="9"/>'
SEAL = _burst(14, 37)
DOTS = "".join(f'<circle cx="{x}" cy="41" r="6" fill="{INK}"/>' for x in (30, 50, 70))
# name: label, group, colour, what gets the colour and the white edge, what is drawn on top
SHAPES = {
    "arrow": ("Arrow", "Arrows and marks", RED, '<path d="M8 40h46V20l38 30-38 30V60H8z"/>', ""),
    "arrow_bend": ("Curved arrow", "Arrows and marks", RED, _line("M14 24C20 62 48 74 80 66M62 46l20 20-24 16", 11), ""),
    "arrow_loop": ("Arrow with a loop", "Arrows and marks", YELLOW, _line("M8 66C34 78 64 62 58 38 54 20 32 26 36 46c4 22 32 26 52 12M72 46l17 11-11 18", 9), ""),
    "arrows": ("Three arrows", "Arrows and marks", YELLOW, _line("M14 26l20 24-20 24M42 26l20 24-20 24M70 26l20 24-20 24", 11), ""),
    "ring": ("Hand-drawn circle", "Arrows and marks", RED, _line("M62 16C30 8 8 28 10 52c2 24 26 36 50 32 22-4 34-20 32-38C90 26 66 12 38 20", 6), ""),
    "underline": ("Underline", "Arrows and marks", YELLOW, _line("M8 46C36 40 66 40 92 44 66 46 40 50 24 60c18-4 36-4 50-2", 7), ""),
    "marker": ("Highlighter", "Arrows and marks", YELLOW, '<path d="M6 40l86-6 2 26-86 8z" opacity=".75"/>', ""),
    "check": ("Tick", "Arrows and marks", GREEN, _line("M14 54l24 24 48-54", 15), ""),
    "cross": ("Cross", "Arrows and marks", RED, _line("M22 22l56 56M78 22L22 78", 15), ""),
    "question": ("Question mark", "Arrows and marks", BLUE, _line("M30 32c0-26 42-26 42 0 0 18-22 16-22 34M50 86v.1", 14), ""),
    "exclaim": ("Exclamation mark", "Arrows and marks", RED, '<path d="M38 8h24l-5 52H43z"/><circle cx="50" cy="80" r="11"/>', ""),
    "frame": ("Focus frame", "Arrows and marks", YELLOW, _line("M10 32V10h22M68 10h22v22M90 68v22H68M32 90H10V68", 7), ""),
    "speech": ("Speech bubble", "Bubbles", WHITE, BUBBLE, ""),
    "speech_dots": ("Typing", "Bubbles", WHITE, BUBBLE, DOTS),
    "thought": ("Thought bubble", "Bubbles", WHITE,
                '<path d="M28 66a18 18 0 01-8-34A18 18 0 0144 16a20 20 0 0134 10 18 18 0 014 36 18 18 0 01-30 8 18 18 0 01-24-4z"/>'
                '<circle cx="26" cy="80" r="7"/><circle cx="13" cy="91" r="4"/>', ""),
    "shout": ("Shout", "Bubbles", YELLOW, _burst(11, 29, 46), ""),
    "new": ("New", "Words", RED, SEAL, _word("NEW", 25, turn=-10)),
    "sale": ("Sale", "Words", RED, SEAL, _word("SALE", 22, turn=-10)),
    "free": ("Free", "Words", GREEN, SEAL, _word("FREE", 22, turn=-10)),
    "hot": ("Hot", "Words", ORANGE, SEAL, _word("HOT", 25, turn=-10)),
    "wow": ("Wow", "Words", YELLOW, _burst(11, 33, 47), _word("WOW", 23, color=INK, turn=-8)),
    "omg": ("OMG", "Words", PINK, _burst(11, 33, 47), _word("OMG", 23, turn=8)),
    "boom": ("Boom", "Words", ORANGE, _burst(9, 34, 48), _word("BOOM", 20, color=INK, turn=-8)),
    "lol": ("LOL", "Words", PURPLE, BUBBLE, _word("LOL", 32, 41)),
    "yes": ("Yes", "Words", GREEN, BUBBLE, _word("YES", 31, 41)),
    "no": ("No", "Words", RED, BUBBLE, _word("NO", 36, 41)),
    "like": ("Like", "Words", BLUE, PILL, _word("LIKE", 26)),
    "follow": ("Follow", "Words", PINK, PILL, _word("FOLLOW", 18)),
    "subscribe": ("Subscribe", "Words", RED, SQUARE, _word("SUBSCRIBE", 13.5)),
    "share": ("Share", "Words", TEAL, PILL, _word("SHARE", 21)),
    "live": ("Live", "Words", RED, SQUARE, '<circle cx="21" cy="50" r="6" fill="#fff"/>' + _word("LIVE", 22).replace('x="50"', 'x="61"')),
    "part1": ("Part 1", "Words", INK, SQUARE, _word("PART 1", 19)),
    "part2": ("Part 2", "Words", INK, SQUARE, _word("PART 2", 19)),
    "tbc": ("To be continued", "Words", YELLOW, '<path d="M4 50l20-24h72v48H24z"/>',
            _word("TO BE", 12, 43, INK).replace('x="50"', 'x="57"') + _word("CONTINUED", 10, 59, INK).replace('x="50"', 'x="57"')),
    "star": ("Star", "Decoration", YELLOW, _burst(5, 20, 45), ""),
    "heart": ("Heart", "Decoration", RED, HEART, '<path d="M24 24c-5 3-7 8-6 13" fill="none" stroke="#fff" stroke-width="5" stroke-linecap="round"/>'),
    "hearts": ("Hearts", "Decoration", PINK, f'<g transform="translate(2 30) scale(.62)">{HEART}</g><g transform="translate(56 4) scale(.4)">{HEART}</g>', ""),
    "sparkle": ("Sparkles", "Decoration", YELLOW, '<path d="M40 14c3 24 10 31 34 34-24 3-31 10-34 34-3-24-10-31-34-34 24-3 31-10 34-34z"/>'
                '<path d="M80 8c1 9 4 12 13 13-9 1-12 4-13 13-1-9-4-12-13-13 9-1 12-4 13-13zM80 68c1 8 3 10 11 11-8 1-10 3-11 11-1-8-3-10-11-11 8-1 10-3 11-11z"/>', ""),
    "lightning": ("Lightning", "Decoration", YELLOW, '<path d="M58 5L18 56h26l-6 39 44-54H54z"/>', ""),
    "crown": ("Crown", "Decoration", YELLOW, '<path d="M12 78L6 28l24 18L50 16l20 30 24-18-6 50z"/>',
              f'<circle cx="50" cy="62" r="5" fill="{RED}"/><circle cx="30" cy="64" r="4" fill="{BLUE}"/><circle cx="70" cy="64" r="4" fill="{BLUE}"/>'),
    "flower": ("Flower", "Decoration", PINK, "".join(
        f'<circle cx="{50 + 25 * math.sin(i * math.tau / 6):.1f}" cy="{50 - 25 * math.cos(i * math.tau / 6):.1f}" r="17"/>' for i in range(6)),
        f'<circle cx="50" cy="50" r="14" fill="{YELLOW}"/>'),
    "sun": ("Sun", "Decoration", ORANGE, _burst(12, 32, 46), f'<circle cx="50" cy="50" r="24" fill="{YELLOW}"/>'),
    "cloud": ("Cloud", "Decoration", WHITE, '<path d="M26 76a18 18 0 01-2-36 24 24 0 0146-6 21 21 0 014 42z"/>', ""),
    "pin": ("Map pin", "Decoration", RED, '<path d="M50 94C28 64 20 52 20 38a30 30 0 0160 0c0 14-8 26-30 56z"/>', '<circle cx="50" cy="38" r="12" fill="#fff"/>'),
    "play": ("Play button", "Decoration", RED, '<circle cx="50" cy="50" r="42"/>', '<path d="M40 30l32 20-32 20z" fill="#fff"/>'),
    "bell": ("Bell", "Decoration", YELLOW, '<path d="M50 8a7 7 0 017 7c14 4 20 15 20 30 0 16 5 20 11 27H12c6-7 11-11 11-27 0-15 6-26 20-30a7 7 0 017-7zM38 78h24a12 12 0 01-24 0z"/>', ""),
}
EMOJI = {
    "Faces": "😀😃😄😁😆😅🤣😂🙂😉😊😇🥰😍🤩😘😋😛😜🤪🤑🤗🤭🤫🤔😐😏🙄😬😌😔😴😷🤒🤢🤮🥵🥶😵🤯🤠🥳😎🤓🧐😕😮😲😳🥺😨😰😢😭😱😖😩😤😡🤬😈💀💩🤡👻👽🤖",
    "Hands and people": "👋✋🖖👌✌🤞🤟🤘🤙👈👉👆👇👍👎✊👊👏🙌🤝🙏💪👀👂👄🧠💃🕺🏃🚶🤷🤦👶👑",
    "Hearts": "❤🧡💛💚💙💜🖤💔💕💖💘💝💋💯",
    "Animals and nature": "🐶🐱🐭🐹🐰🦊🐻🐼🐨🐯🦁🐮🐷🐸🐵🙈🙉🙊🐔🐧🐦🦄🐝🦋🐢🐍🐙🐬🐳🦈🌵🎄🌴🍀🌹🌻🌸🌍🌙⭐🌈☀⛅🌧⛄❄🔥💧🌊⚡",
    "Food": "🍎🍌🍉🍇🍓🍒🍑🥑🌽🥕🍔🍟🍕🌭🌮🍣🍜🍦🍩🍪🎂🍫🍿☕🍺🍷🥂",
    "Things to do": "⚽🏀🏈🎾🏆🥇🎮🎯🎲🎨🎬🎤🎧🎸🎹🎉🎊🎁🎈🚀✈🚗🚲🚢🏠🏖🗺📷📱💻💡📚💰💸⏰📌✏🔒🔑🔔📢",
    "Symbols": "✅❌❗❓⚠🚫💤💢💥💦💨💬💭🎵🎶🔴🟢🔵⏳♻➡⬅⬆⬇🆕🆓🔝",
}


def _emoji_label(char: str) -> str:
    return unicodedata.name(char, "Emoji").replace("SIGN", "").replace("SYMBOL", "").strip().capitalize()




# --- moving ----------------------------------------------------------------------------------------------------------

def _edged(shape: str, color: str, edge: bool = True) -> str:
    """A shape with its white edge, which is the same shape with a thicker pen."""
    line = f' stroke="{INK}" stroke-width="2.5" stroke-linejoin="round"' if color.lower() == WHITE else ""  # or white on white is nothing
    inside = f'<g fill="{color}"{line}>{shape.replace("COLOR", color)}</g>'
    if not edge:
        return inside
    if 'fill="none"' in shape:  # lines already have a pen of their own
        pen = float(shape.split('stroke-width="')[1].split('"')[0])
        return shape.replace("COLOR", "#fff").replace(f'stroke-width="{pen:g}"', f'stroke-width="{pen + 7:g}"') + inside
    return f'<g fill="#fff" stroke="#fff" stroke-width="7" stroke-linejoin="round">{shape}</g>{inside}'


def _put(what: str, x=0.0, y=0.0, scale=1.0, turn=0.0, wide=1.0, about=(50, 50)) -> str:
    """Moved, then turned and sized about a point."""
    a, b = about
    return (f'<g transform="translate({a + x:.2f} {b + y:.2f}) rotate({turn:.2f}) scale({max(scale * wide, 0.001):.4f} {max(scale, 0.001):.4f}) '
            f'translate({-a} {-b})">{what}</g>')


def _wave(t: float, times=1, at=0.0) -> float:
    return math.sin((t * times + at) * math.tau)


def _ease(t: float, a=0.0, b=1.0) -> float:
    """From 0 to 1 between two moments, gently."""
    t = min(max((t - a) / (b - a), 0.0), 1.0)
    return t * t * (3 - 2 * t)


def _pop(t: float, a: float, b: float) -> float:
    """From 0 to 1, a little too far and back."""
    t = min(max((t - a) / (b - a), 0.0), 1.0)
    return 1 + 2.7 * (t - 1) ** 3 + 1.7 * (t - 1) ** 2


def _curve(*p, steps=24) -> list[tuple[float, float]]:
    """Points along a cubic Bezier."""
    return [tuple((1 - t) ** 3 * a + 3 * t * (1 - t) ** 2 * b + 3 * t * t * (1 - t) * c + t ** 3 * d for a, b, c, d in zip(*p))
            for t in (i / steps for i in range(steps + 1))]


def _pen(points, share: float, width: float, color: str) -> str:
    """The first part of a line, as if it is being drawn."""
    points = [p for i, p in enumerate(points) if not i or p != points[i - 1]]  # where two curves meet
    lengths = [math.dist(a, b) for a, b in zip(points, points[1:])]
    left, shown = share * sum(lengths), [points[0]]
    if left <= 0:
        return ""
    for (a, b), (c, d), length in zip(points, points[1:], lengths):
        part = min(1.0, left / length)
        shown.append((a + (c - a) * part, b + (d - b) * part))
        left -= length
        if left <= 0:
            break
    return _edged(_line("M" + "L".join(f"{x:.2f} {y:.2f}" for x, y in shown), width), color)


RING = [(50 + (37 + 3 * a) * math.cos(a * math.tau * 1.06 - 1.9), 50 + (33 - 2 * a) * math.sin(a * math.tau * 1.06 - 1.9)) for a in (i / 60 for i in range(61))]
UNDER = [*_curve((8, 46), (36, 40), (66, 40), (92, 44)), *_curve((92, 44), (66, 46), (40, 50), (24, 60)), *_curve((24, 60), (42, 56), (60, 56), (76, 58))]
BEND = _curve((14, 22), (18, 56), (44, 76), (80, 68))
FLAME = '<path d="M50 6c4 18 30 30 30 56a30 30 0 01-60 0c0-12 6-20 12-26 0 10 4 14 8 14 6-12 2-28 10-44z"/>'
NOTE = '<path d="M34 14l48-8v62a13 11 0 11-8-10V28l-32 6v44a13 11 0 11-8-10z"/>'
BALLOON = '<path d="M50 6c18 0 30 14 30 32S62 74 50 74 20 56 20 38 32 6 50 6z"/><path d="M50 72l6 9H44z"/>'
CLOUD = '<path d="M26 56a16 16 0 01-2-32 22 22 0 0142-4 18 18 0 014 36z"/>'
CURSOR = '<path d="M0 0l0 26 6-6 5 11 6-3-5-10h9z" fill="#fff" stroke="#1d1d24" stroke-width="2.5" stroke-linejoin="round"/>'


def _rising(t, color):
    result = ""
    for i, (x, size) in enumerate(((24, 0.34), (70, 0.28), (46, 0.4), (80, 0.22), (14, 0.24))):
        u = (t + i * 0.2) % 1
        result += _put(_edged(HEART, color), x - 50 + 5 * _wave(u, 2), 38 - 76 * u, size * min(1, 5 * u, 5 * (1 - u)))
    return result


def _twinkle(t, color):
    one = '<path d="M50 6c4 30 14 40 44 44-30 4-40 14-44 44-4-30-14-40-44-44 30-4 40-14 44-44z"/>'
    return "".join(_put(_edged(one, color), x - 50, y - 50, size * (0.25 + 0.75 * max(0.0, _wave(t, 1, i / 4)) ** 0.7), 12 * _wave(t, 1, i / 4))
                   for i, (x, y, size) in enumerate(((36, 42, 0.62), (80, 22, 0.36), (76, 78, 0.42), (20, 82, 0.28))))


def _running(t, color):
    result = ""
    for i in range(3):
        u = max(0.0, _wave(t, 1, -i / 6))
        result += _put(_edged(_line("M42 26l20 24-20 24", 11), color), (i - 1) * 27 + 3 * u, 0, 0.8 + 0.25 * u)
    return result


def _drawn_arrow(t, color):
    head = _ease(t, 0.6, 1.0)
    return _pen(BEND, _ease(t, 0, 0.7), 10, color) + (_pen([(80, 68), (80 - 20 * head, 68 - 20 * head)], 1, 10, color)
                                                     + _pen([(80, 68), (80 - 24 * head, 68 + 14 * head)], 1, 10, color) if head else "") + (
        _edged(_line("M14 22C18 56 44 76 80 68", 10), color, False) if t >= 0.7 else "")


def _typing(t, color):
    return _edged(BUBBLE, color) + "".join(f'<circle cx="{x}" cy="{41 - 9 * max(0.0, _wave(t, 1, -i * 0.14)):.2f}" r="6" fill="{INK}"/>'
                                           for i, x in enumerate((30, 50, 70)))


def _blinking(word, size, t, color, dot="#fff"):
    r = 6.5 if t < 0.6 else 4.0
    return (_edged(SQUARE, color) + f'<circle cx="21" cy="50" r="{r}" fill="{dot}" fill-opacity="{1 if t < 0.6 else 0.35}"/>'
            + _word(word, size).replace('x="50"', 'x="60"'))


def _ringing(t, color):
    swing = 16 * _wave(t, 4) * (1 - _ease(t, 0.1, 0.75))
    return _put(_edged(SHAPES["bell"][3], color), scale=0.88, turn=swing, about=(50, 12))


def _subscribed(t, color):
    done, press = t > 0.5, _ease(t, 0.42, 0.5) - _ease(t, 0.5, 0.58)
    button = _edged(SQUARE, "#6b6f78" if done else color) + (_word("SUBSCRIBED", 11.5) if done else _word("SUBSCRIBE", 13.5))
    come = 1 - _ease(t, 0.12, 0.4) + _ease(t, 0.72, 0.95)
    return _put(button, scale=1 - 0.08 * press) + (_put(CURSOR, 62 + 16 * come, 58 + 16 * come, (0.95 - 0.15 * press) * min(1, 4 * (1 - come)), about=(0, 0)) if come < 1 else "")


def _liked(t, color):
    ring = _ease(t, 0.1, 0.5)
    spray = "".join(f'<circle cx="{50 + (28 + 18 * ring) * math.cos(i * math.tau / 8):.1f}" cy="{50 + (28 + 18 * ring) * math.sin(i * math.tau / 8):.1f}" '
                    f'r="{6 * (1 - ring) ** 0.6 + 0.01:.2f}" fill="{YELLOW if i % 2 else color}"/>' for i in range(8)) if 0 < ring < 1 else ""
    return spray + _put(_edged(HEART, color), scale=0.72 * _pop(t, 0.05, 0.4) * (1 - _ease(t, 0.9, 1.0)))


def _seal(word, size, t, color):
    return _put(_edged(SEAL, color), turn=t * 360 / 14) + _put(_word(word, size, turn=-10), scale=1 + 0.07 * _wave(t, 2))


def _shaking(name, t, color):
    _, _, _, shape, top = SHAPES[name]
    return _put(_edged(shape, color) + top, 1.6 * _wave(t, 5), 1.6 * _wave(t, 4, 0.2), 0.9 + 0.05 * _wave(t), 4 * _wave(t, 3))


def _burning(t, color):
    inner = _put(f'<g fill="{YELLOW}">{FLAME}</g>', 0, 15, 0.5 + 0.06 * _wave(t, 3, 0.3), 4 * _wave(t, 2), about=(50, 60))
    return _put(_edged(FLAME, color) + inner, 0, 0, 0.94 + 0.04 * _wave(t, 2), 3 * _wave(t), 1 + 0.05 * _wave(t, 3), (50, 92))


def _falling(drop, count, t, color):
    parts = ""
    for i in range(count):
        u = (t + i * 0.37) % 1
        parts += _put(drop, -30 + i * 60 / (count - 1), 12 + 30 * u, min(1, 6 * u, 4 * (1 - u)))
    return parts + _edged(CLOUD, color)


def _notes(t, color):
    return "".join(_put(_edged(NOTE, color if i else BLUE), x, y - 7 * abs(_wave(t, 1, i * 0.25)), size, 9 * _wave(t, 1, i * 0.25))
                   for i, (x, y, size) in enumerate(((-24, 14, 0.46), (20, -8, 0.58))))


def _bars(t, color):
    bars = ""
    for i in range(5):
        h = 34 + 26 * _wave(t, 1 + i % 3, i * 0.23) + 12 * _wave(t, 3, i * 0.41)
        bars += f'<rect x="{10 + i * 17}" y="{88 - h:.2f}" width="12" height="{h:.2f}" rx="4"/>'
    return _edged(bars, color)


def _confetti(t, color):
    out, parts = 1 - (1 - t) ** 3, ""
    for i in range(26):
        a, far = i * 2.39996, 8 + 38 * ((i * i * 0.377 + i * 0.21) % 1)
        x, y = far * out * math.cos(a), far * out * math.sin(a) + 14 * t * t - 6
        fill = (color, YELLOW, BLUE, GREEN, PINK)[i % 5]
        parts += _put(f'<rect x="46" y="47.500" width="8" height="5" rx="1" fill="{fill}"/>', x, y, min(1, 8 * t) * (1 - _ease(t, 0.7, 1.0)), i * 40 + 360 * t,
                      0.3 + 0.7 * abs(_wave(t, 2, i / 7)))
    return parts


def _spinner(t, color):
    return "".join(f'<circle cx="{50 + 34 * math.sin(i * math.tau / 10):.2f}" cy="{50 - 34 * math.cos(i * math.tau / 10):.2f}" '
                   f'r="{3 + 6 * ((i / 10 - t) % 1):.2f}" fill="{color}" stroke="#fff" stroke-width="2"/>' for i in range(10))


def _counting(t, color):
    n, u = 3 - min(2, int(t * 3)), min(t * 3, 2.999) % 1
    turn = math.tau * max(0.001, 1 - u)
    x, y = 50 + 37 * math.sin(turn), 50 - 37 * math.cos(turn)
    around = _line(f"M50 13A37 37 0 {int(turn > math.pi)} 1 {x:.2f} {y:.2f}", 8)
    return f'<circle cx="50" cy="50" r="42" fill="{INK}"/>' + _edged(around, color, False) + _put(_word(str(n), 48), scale=0.55 + 0.45 * _pop(u, 0, 0.3))


def _loading(t, color):
    done = _ease(t, 0.05, 0.9)
    return (_edged('<rect x="4" y="24" width="92" height="52" rx="14"/>', INK) + '<rect x="12" y="56" width="76" height="11" rx="5.500" fill="#4a4a55"/>'
            + f'<rect x="12" y="56" width="{11 + 65 * done:.2f}" height="11" rx="5.500" fill="{color}"/>' + _word(f"{round(100 * done)}%", 18, 41))


def _flashing(t, color):
    on = t < 0.12 or 0.2 < t < 0.32 or t > 0.5
    return _put(_edged(SHAPES["lightning"][3], color if on else "#8a7a3a"), scale=1.0 if on else 0.94)


def _clock(t, color):
    face = _edged('<circle cx="50" cy="50" r="41"/>', color) + '<circle cx="50" cy="50" r="32" fill="#fff"/>'
    ticks = "".join(_put(f'<rect x="48.500" y="20" width="3" height="6" fill="{INK}"/>', turn=i * 30) for i in range(12))
    hand = '<rect x="{}" y="{}" width="{}" height="{}" rx="2" fill="{}"/>'
    return face + ticks + _put(hand.format(47.5, 34, 5, 19, INK), turn=60) + _put(hand.format(48.2, 24, 3.6, 29, RED), turn=t * 360)


def _dropping(t, color):
    fall = _ease(t, 0, 0.3) ** 2
    bounce = abs(_wave(min(max((t - 0.3) / 0.35, 0), 1), 1)) * (1 - _ease(t, 0.3, 0.65))
    shadow = f'<ellipse cx="50" cy="93" rx="{6 + 12 * fall:.2f}" ry="3" fill="{INK}" fill-opacity=".35"/>'
    return shadow + _put(_edged(SHAPES["pin"][3], color) + SHAPES["pin"][4], 0, -60 * (1 - fall) - 14 * bounce, 0.94 * (0.4 + 0.6 * fall) * _ease(t, 0, 0.08) * (1 - _ease(t, 0.92, 1)), about=(50, 94))


def _tapping(t, color):
    rings = "".join(f'<circle cx="50" cy="50" r="{8 + 34 * u:.2f}" fill="none" stroke="{color}" stroke-width="{5 * (1 - u) + 0.01:.2f}"/>'
                    for u in (t, (t + 0.5) % 1))
    return rings + _edged('<circle cx="50" cy="50" r="10"/>', color)


def _floating(t, color):
    string = f'<path d="M50 80C{44 + 6 * _wave(t):.2f} 86 {56 - 6 * _wave(t):.2f} 92 50 99" fill="none" stroke="#fff" stroke-width="2.5"/>'
    shine = '<path d="M34 24c-4 5-5 10-4 16" fill="none" stroke="#fff" stroke-width="5" stroke-linecap="round"/>'
    return _put(string + _edged(BALLOON, color) + shine, 3 * _wave(t), 3 * _wave(t, 1, 0.25), 0.88, 5 * _wave(t, 1, 0.1))


def _eyes(t, color):
    shut = max(0.06, 1 - _ease(t, 0.8, 0.86) + _ease(t, 0.9, 0.96))
    look = 8 * (_ease(t, 0.1, 0.2) - 2 * _ease(t, 0.4, 0.5) + _ease(t, 0.65, 0.75))
    eye = f'<ellipse cx="50" cy="50" rx="21" ry="30" fill="#fff" stroke="{INK}" stroke-width="4"/><circle cx="{50 + look:.2f}" cy="52" r="10.500" fill="{color}"/>'
    return "".join(f'<g transform="translate({x} {50 - 50 * shut:.2f}) scale(1 {shut:.3f})">{eye}</g>' for x in (-23, 23))


_DROP = f'<path d="M50 40c5 8 8 12 8 16a8 8 0 01-16 0c0-4 3-8 8-16z" fill="{BLUE}"/>'
_FLAKE = '<path d="M50 42v16M43 46l14 8M57 46l-14 8" stroke="#fff" stroke-width="3.500" stroke-linecap="round"/>'


def _shape(name: str, color: str) -> str:
    return _edged(SHAPES[name][3], color) + SHAPES[name][4]


# name: label, colour, seconds, whether it starts again, and what it looks like from 0 to 1 of that time
MOVING = {
    "m_heart": ("Beating heart", RED, 1.0, True, lambda t, c: _put(_shape("heart", c), scale=0.86 + 0.14 * max(0.0, _wave(t, 2)) * (t < 0.5 or 0.6))),
    "m_hearts": ("Rising hearts", PINK, 2.4, True, _rising),
    "m_like": ("Like", RED, 1.6, True, _liked),
    "m_subscribe": ("Subscribe, clicked", RED, 3.0, True, _subscribed),
    "m_bell": ("Ringing bell", YELLOW, 1.6, True, _ringing),
    "m_live": ("Live, blinking", RED, 1.2, True, partial(_blinking, "LIVE", 22)),
    "m_rec": ("Recording", INK, 1.2, True, partial(_blinking, "REC", 25, dot=RED)),
    "m_typing": ("Typing", WHITE, 1.2, True, _typing),
    "m_ring": ("Draw a circle", RED, 0.8, False, lambda t, c: _pen(RING, _ease(t), 6, c)),
    "m_underline": ("Draw a line", YELLOW, 0.8, False, lambda t, c: _pen(UNDER, _ease(t), 7, c)),
    "m_arrow_drawn": ("Draw an arrow", RED, 0.9, False, _drawn_arrow),
    "m_check": ("Draw a tick", GREEN, 0.6, False, lambda t, c: _pen([(14, 54), (38, 78), (86, 24)], _ease(t), 15, c)),
    "m_cross": ("Draw a cross", RED, 0.7, False, lambda t, c: _pen([(22, 22), (78, 78)], _ease(t, 0, 0.45), 15, c) + _pen([(78, 22), (22, 78)], _ease(t, 0.5, 1), 15, c)),
    "m_arrow": ("Pointing arrow", RED, 0.9, True, lambda t, c: _put(_shape("arrow", c), 7 * _wave(t), scale=0.82)),
    "m_arrow_down": ("Bouncing arrow", RED, 0.8, True, lambda t, c: _put(_shape("arrow", c), 0, 9 - 18 * abs(_wave(t / 2)), 0.8, 90)),
    "m_arrows": ("Running arrows", YELLOW, 0.9, True, _running),
    "m_frame": ("Focus frame", YELLOW, 1.4, True, lambda t, c: _put(_shape("frame", c), scale=0.86 + 0.1 * _wave(t))),
    "m_tap": ("Tap here", WHITE, 1.6, True, _tapping),
    "m_pin": ("Dropping pin", RED, 2.0, True, _dropping),
    "m_new": ("New", RED, 1.4, True, partial(_seal, "NEW", 25)),
    "m_sale": ("Sale", RED, 1.4, True, partial(_seal, "SALE", 22)),
    "m_wow": ("Wow", YELLOW, 1.0, True, partial(_shaking, "wow")),
    "m_omg": ("OMG", PINK, 1.0, True, partial(_shaking, "omg")),
    "m_boom": ("Boom", ORANGE, 1.0, True, partial(_shaking, "boom")),
    "m_count": ("Countdown", YELLOW, 3.0, False, _counting),
    "m_loading": ("Loading bar", GREEN, 3.0, False, _loading),
    "m_spinner": ("Waiting", BLUE, 1.0, True, _spinner),
    "m_clock": ("Running clock", RED, 2.0, True, _clock),
    "m_star": ("Turning star", YELLOW, 1.6, True, lambda t, c: _put(_shape("star", c), wide=max(0.08, abs(math.cos(t * math.pi))))),
    "m_sparkle": ("Twinkling", YELLOW, 1.6, True, _twinkle),
    "m_sun": ("Turning sun", ORANGE, 3.0, True, lambda t, c: _put(_edged(_burst(12, 32, 46), c), turn=30 * t) + SHAPES["sun"][4]),
    "m_rain": ("Rain cloud", WHITE, 1.0, True, partial(_falling, _DROP, 4)),
    "m_snow": ("Snow cloud", WHITE, 2.4, True, partial(_falling, _FLAKE, 5)),
    "m_fire": ("Fire", ORANGE, 1.0, True, _burning),
    "m_lightning": ("Flashing lightning", YELLOW, 1.4, True, _flashing),
    "m_notes": ("Dancing notes", PINK, 1.2, True, _notes),
    "m_bars": ("Sound bars", TEAL, 1.6, True, _bars),
    "m_confetti": ("Confetti", RED, 2.2, True, _confetti),
    "m_balloon": ("Balloon", RED, 2.6, True, _floating),
    "m_eyes": ("Looking eyes", INK, 3.0, True, _eyes),
}


def moment(name: str, seconds: float) -> float:
    """How far a moving sticker is, from 0 to 1. Those that do not start again stay at their end."""
    _, _, length, again, _ = MOVING[name]
    return seconds / length % 1 if again else min(1.0, seconds / length)


# As tiles in the library.
STICKERS = {name: Kind(label, "Moving", "") for name, (label, *_) in MOVING.items()}
STICKERS |= {name: Kind(label, group, "") for name, (label, group, *_) in SHAPES.items()}
STICKERS |= {f"emoji_{ord(c):x}": Kind(_emoji_label(c), group, "") for group, chars in EMOJI.items() for c in chars}


def sticker_clip(name: str, start: int, length: int) -> Clip:
    own = MOVING[name][1] if name in MOVING else SHAPES[name][2] if name in SHAPES else ""
    values = {"color": QColor(own).getRgbF()[:3]} if own else {}
    return Clip("", start, length, role="sticker", sticker=name, values=values)


def _svg(name: str, color: str, t: float = 0.0) -> bytes:
    if name in MOVING:
        body = MOVING[name][4](t, color)
    elif name in SHAPES:
        body = _edged(SHAPES[name][3], color, name != "marker") + SHAPES[name][4]
    else:  # from a newer version
        body = ""
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="-4 -4 108 108">{body}</svg>'.encode()


def _draw(name: str, color: str, pixels: int, t: float = 0.0) -> QImage:
    image = QImage(pixels, pixels, QImage.Format.Format_RGBA8888_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    p = QPainter(image)
    p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing | QPainter.RenderHint.SmoothPixmapTransform)
    if name.startswith("emoji_"):
        font = system.font("Segoe UI Emoji")
        font.setPixelSize(max(1, round(pixels * 0.72)))
        p.setFont(font)
        text, metrics = chr(int(name[6:], 16)) + "️", QFontMetricsF(font)
        box = metrics.tightBoundingRect(text)
        p.setPen(QColor("white"))  # those that Windows draws in one colour
        p.drawText(QPointF(pixels / 2 - box.center().x(), pixels / 2 - box.center().y()), text)
    else:
        QSvgRenderer(QByteArray(_svg(name, color, t))).render(p, QRectF(0, 0, pixels, pixels))
    p.end()
    return image


def sticker_size(width: int, height: int) -> tuple[float, float]:
    return (min(width, height) * SHARE,) * 2


def draw_sticker(clip: Clip, values: dict, seconds: float, width: int, height: int, unit: float, cached: tuple | None = None):
    """((key, Picture), size, bleed), as draw_text gives. `seconds` is the time in the clip and `unit` is picture pixels per project pixel."""
    size = sticker_size(width, height)
    bleed = size[0] * 0.5 if any(e.on and e.kind in LOOPS for e in clip.effects) else 0.0  # room to move in
    color = QColor.fromRgbF(*(min(max(c, 0.0), 1.0) for c in values["color"])).name()
    pixels = min(4096, max(2, math.ceil(size[0] * unit)))
    t = moment(clip.sticker, seconds) if clip.sticker in MOVING else 0.0
    key = clip.sticker, color, pixels, bleed, round(t, 4)
    if cached and cached[0] == key:
        return cached, size, bleed
    image = _draw(clip.sticker, color, pixels, t)
    if bleed:
        room = round(bleed * pixels / size[0])
        image = image.copy(-room, -room, pixels + 2 * room, pixels + 2 * room)
    plain = image.convertToFormat(QImage.Format.Format_RGBA8888)
    return (key, Picture([(plain.width(), plain.height(), 4, plain.constBits().tobytes())], plain.width(), plain.height())), size, bleed
