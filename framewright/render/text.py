"""Titles and captions: laying out, styling and animating text. Drawn by Qt on whichever thread reads the scene."""
import math
import unicodedata
from dataclasses import dataclass, replace
from functools import lru_cache

import cv2
import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QTransform

from .. import system
from ..core import animation as A
from ..core.project import Clip, Text
from ..media.decode import Picture
from .more_effects import MOTION
from .text_styles import MORE_PRESETS

# Name -> (label, state at progress p from 0 to 1): opacity, shift x and y in text sizes, scale, and turn in degrees.
ANIMATIONS = {
    "fade": ("Fade", lambda p: (p, 0, 0, 1, 0)),
    "rise": ("Rise", lambda p: (p, 0, 0.8 * (1 - p), 1, 0)),
    "drop": ("Drop", lambda p: (p, 0, -0.8 * (1 - p), 1, 0)),
    "slide": ("Slide", lambda p: (p, -1.2 * (1 - p), 0, 1, 0)),
    "type": ("Typewriter", lambda p: (float(p > 0.5), 0, 0, 1, 0)),
    "pop": ("Pop", lambda p: (min(1, p * 3), 0, 0, 1 + 2.7 * (p - 1) ** 3 + 1.7 * (p - 1) ** 2, 0)),
    "zoom": ("Zoom", lambda p: (p, 0, 0, 2.2 - 1.2 * p, 0)),
    "swing": ("Swing", lambda p: (p, 0, 0, 1, -70 * (1 - p))),
    "bounce": ("Bounce", lambda p: (min(1, p * 4), 0, -1.2 * (1 - p) * abs(math.cos(p * 11)), 1, 0)),
    "flicker": ("Flicker", lambda p: (0.15 if p < 0.9 and math.sin(p * 37) < 0 else min(1, p * 3), 0, 0, 1, 0)),
    "spin": ("Spin", lambda p: (p, 0, 0, p, -360 * (1 - p))),
    "grow": ("Grow", lambda p: (min(1, p * 4), 0, 0, p, 0)),
    "right": ("From the right", lambda p: (p, 1.2 * (1 - p), 0, 1, 0)),
    "roll": ("Roll in", lambda p: (p, -1.2 * (1 - p), 0, 1, -180 * (1 - p))),
    "wave": ("Wave", lambda p: (p, 0, 0.7 * (1 - p) * math.sin(p * 14), 1, 0)),
    "tremble": ("Tremble", lambda p: (min(1, p * 3), 0.2 * (1 - p) * math.sin(p * 61), 0.2 * (1 - p) * math.cos(p * 47), 1, 0)),
    "tumble": ("Tumble", lambda p: (p, 0.6 * (1 - p), -1.0 * (1 - p), 1, 120 * (1 - p))),
}
BY = {"letter": "Letter by letter", "word": "Word by word", "line": "Line by line", "all": "All at once"}
SPOKEN = {"": "No highlight", "color": "Colour the spoken word", "box": "Box behind the spoken word",
          "reveal": "Show words as they are said"}


@dataclass(frozen=True)
class _Part:
    """A piece of text that moves on its own."""
    path: QPainterPath
    centre: QPointF
    box: QRectF
    unit: int  # its place in the order of animation
    word: int


@dataclass(frozen=True)
class _Layout:
    parts: tuple[_Part, ...]
    box: QRectF
    units: int
    words: tuple[str, ...]


def _font(family: str, bold: bool, italic: bool, size: float, spacing: float) -> QFont:
    font = system.font(family, bold)
    font.setPixelSize(max(1, round(size)))
    font.setItalic(italic)
    font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, spacing)
    font.setHintingPreference(QFont.HintingPreference.PreferNoHinting)  # so it scales smoothly
    return font


def _wrapped(content: str, metrics: QFontMetricsF, width: float) -> list[list[str]]:
    """Lines of words. Words that are too long for a line are broken up."""
    lines, space = [], metrics.horizontalAdvance(" ")
    for paragraph in content.split("\n"):
        line, used = [], 0.0
        for word in paragraph.split():
            while word:
                part = word
                while len(part) > 1 and metrics.horizontalAdvance(part) > width:
                    part = part[:max(1, min(len(part) - 1, int(len(part) * width / metrics.horizontalAdvance(part))))]
                word = word[len(part):]
                wide = metrics.horizontalAdvance(part) + space
                if line and used + wide - space > width:
                    lines.append(line)
                    line, used = [], 0.0
                line.append(part)
                used += wide
        lines.append(line)
    return lines


@lru_cache(64)
def _layout(content: str, family: str, bold: bool, italic: bool, align: str, size: float, spacing: float, line_height: float,
            wrap: float, by: str) -> _Layout:
    font = _font(family, bold, italic, size, spacing)
    metrics = QFontMetricsF(font)
    lines = _wrapped(content, metrics, wrap)
    texts = [" ".join(words) for words in lines]
    widths = [metrics.horizontalAdvance(t) for t in texts]
    widest, step = max([*widths, 1.0]), metrics.height() * line_height
    parts, words, unit = [], [], 0
    for row, (line, text, width) in enumerate(zip(lines, texts, widths)):
        left = {"left": 0.0, "right": widest - width}.get(align, (widest - width) / 2)
        base = metrics.ascent() + row * step
        # shortcut: lines in Arabic, Hebrew and the like move as one piece, until shaped runs can be split
        whole = any(unicodedata.bidirectional(c) in ("R", "AL") for c in text)
        place = 0
        for word in ([text] if text else []) if whole else line:
            at = text.index(word, place)
            place = at + len(word)
            for i, piece in enumerate(word) if by == "letter" and not whole else ((0, word),):
                x = left + metrics.horizontalAdvance(text[:at + i])
                path = QPainterPath()
                path.addText(x, base, font, piece)
                box = QRectF(x, base - metrics.ascent(), metrics.horizontalAdvance(piece), metrics.height())
                parts.append(_Part(path, box.center(), box, {"line": row, "all": 0}.get(by, unit), len(words)))
                unit += by == "letter"
            unit += by == "word"
            words.append(word)
    box = QRectF(0, 0, widest, metrics.height() + step * (len(lines) - 1))
    return _Layout(tuple(parts), box, max((p.unit for p in parts), default=0) + 1, tuple(words))


def _laid_out(text: Text, values: dict, canvas_width: int) -> _Layout:
    return _layout(text.content, text.font, text.bold, text.italic, text.align, values["size"], values["spacing"],
                   values["line"] / 100, canvas_width * values["wrap"] / 100, text.by)


def text_values(clip: Clip, n: float) -> dict:
    return A.evaluate(clip.text.values, A.TEXT, n)


def text_words(clip: Clip, canvas_width: int) -> tuple[str, ...]:
    return _laid_out(clip.text, text_values(clip, 0), canvas_width).words


def _edge(values: dict) -> float:
    """Room around the letters that belongs to the clip."""
    return max(values["stroke"], values["box_margin"] if values["box"] else 0.0, values["size"] * 0.08)


def text_size(clip: Clip, n: float, canvas_width: int) -> tuple[float, float]:
    """Size of the text with its background, in project pixels."""
    values = text_values(clip, n)
    box, edge = _laid_out(clip.text, values, canvas_width).box, _edge(values)
    return box.width() + 2 * edge, box.height() + 2 * edge


def _progress(p: float, unit: int, units: int) -> float:
    """Progress of one unit when they start one after the other, eased out."""
    share = 1 / (1 + (units - 1) * 0.35)  # each starts when the one before is about a third of the way
    start = unit * (1 - share) / max(1, units - 1)
    x = min(max((p - start) / share, 0.0), 1.0)
    return 1 - (1 - x) ** 3


def spoken_word(text: Text, words: tuple[str, ...], n: float, length: int) -> int:
    """Index of the word being said at frame n, or of the last one before it. -1 before the first."""
    if len(text.words) == len(words):
        return sum(start <= n for start, _ in text.words) - 1
    ends = np.cumsum([0] + [len(w) + 1 for w in words])  # no times known: longer words take longer
    return int(np.searchsorted(ends, n / max(1, length) * ends[-1], side="right")) - 1


def draw_text(clip: Clip, n: int, canvas_width: int, rate: float, unit: float, cached: tuple | None = None):
    """((key, Picture), size, bleed). `unit` is picture pixels per project pixel. `bleed` is how far the picture reaches
    outside `size` on every side. `cached` is the first result for an earlier frame, returned again if nothing changed."""
    text, values = clip.text, text_values(clip, n)
    layout = _laid_out(text, values, canvas_width)
    edge = _edge(values)
    size = layout.box.width() + 2 * edge, layout.box.height() + 2 * edge
    arriving = min(1.0, (n + 1) / (values["arrive_time"] * rate)) if text.arrive in ANIMATIONS else 1.0
    leaving = min(1.0, (clip.length - n) / (values["leave_time"] * rate)) if text.leave in ANIMATIONS else 1.0
    word = spoken_word(text, layout.words, n, clip.length) if text.spoken else -1
    moving = any(e.kind in MOTION for e in clip.effects)  # so the edge of the picture does not come into view
    bleed = values["shadow_distance"] + values["shadow_blur"] * 2 if values["shadow"] else 0.0
    bleed += values["size"] * 1.5 if text.arrive or text.leave or text.spoken == "box" or moving else 0.0
    unit = min(unit, 4096 / max(size[0] + 2 * bleed, size[1] + 2 * bleed))
    key = (text.content, text.font, text.bold, text.italic, text.align, text.by, text.arrive, text.leave, text.spoken, word,
           arriving, leaving, round(unit, 3), canvas_width, *values.values())
    if cached and cached[0] == key:
        return cached, size, bleed

    width, height = math.ceil((size[0] + 2 * bleed) * unit), math.ceil((size[1] + 2 * bleed) * unit)
    image = QImage(max(1, width), max(1, height), QImage.Format.Format_RGBA8888_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    p = QPainter(image)
    p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
    p.setPen(Qt.PenStyle.NoPen)
    p.scale(unit, unit)
    p.translate(bleed + edge, bleed + edge)

    def colour(name, opacity=1.0):
        return QColor.fromRgbF(*(min(max(c, 0.0), 1.0) for c in values[name]), min(max(opacity, 0.0), 1.0))
    shown = []  # (part, path, opacity, movement)
    for part in layout.parts:
        if text.spoken == "reveal" and part.word > word:
            continue
        opacity, move = 1.0, QTransform()
        for name, done in ((text.arrive, arriving), (text.leave, leaving)):
            if done < 1:
                a, dx, dy, scale, turn = ANIMATIONS[name][1](_progress(done, part.unit, layout.units))
                opacity *= a
                step = QTransform()
                step.translate(part.centre.x() + dx * values["size"], part.centre.y() + dy * values["size"])
                step.rotate(turn)
                step.scale(scale, scale)
                step.translate(-part.centre.x(), -part.centre.y())
                move = move * step
        if opacity > 0:
            shown.append((part, move.map(part.path), opacity, move))
    if values["box"] and shown:
        m = values["box_margin"]
        p.setBrush(colour("box_color", values["box"] / 100 * max(o for _, _, o, _ in shown)))
        p.drawRoundedRect(layout.box.adjusted(-m, -m, m, m), values["box_radius"], values["box_radius"])
    if values["shadow"] and shown:
        p.drawImage(QRectF(-bleed - edge, -bleed - edge, size[0] + 2 * bleed, size[1] + 2 * bleed),
                    _shadow(shown, values, image.size(), unit, bleed + edge))
    if text.spoken == "box":
        m = values["size"] * 0.12
        for box, opacity in _joined((part, opacity, move) for part, _, opacity, move in shown if part.word == word):
            p.setBrush(colour("word_color", opacity))
            p.drawRoundedRect(box.adjusted(-m, -m / 3, m, m / 3), m, m)
    if values["stroke"]:
        for _, path, opacity, _ in shown:
            p.strokePath(path, _outline(colour("stroke_color", opacity), values))
    for part, path, opacity, _ in shown:
        if text.spoken == "color" and part.word == word:
            p.fillPath(path, colour("word_color", opacity))
        elif values["gradient"] > 0.5:
            box, a = layout.box, math.radians(values["gradient_angle"])
            reach = QPointF(math.cos(a) * box.width() / 2, math.sin(a) * box.height() / 2)
            fill = QLinearGradient(box.center() - reach, box.center() + reach)
            fill.setColorAt(0, colour("color", opacity))
            fill.setColorAt(1, colour("color2", opacity))
            p.fillPath(path, fill)
        else:
            p.fillPath(path, colour("color", opacity))
    p.end()
    plain = image.convertToFormat(QImage.Format.Format_RGBA8888)
    picture = Picture([(plain.width(), plain.height(), 4, plain.constBits().tobytes())], plain.width(), plain.height())
    return (key, picture), size, bleed


def _joined(parts) -> list[tuple[QRectF, float]]:
    """One box around all letters of a word."""
    box, opacity = QRectF(), 0.0
    for part, a, move in parts:
        box, opacity = box.united(move.mapRect(part.box)), max(opacity, a)
    return [(box, opacity)] if opacity else []


def _outline(color: QColor, values: dict) -> QPen:
    return QPen(color, values["stroke"] * 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)


def _shadow(shown, values: dict, size, unit: float, margin: float) -> QImage:
    image = QImage(size, QImage.Format.Format_Grayscale8)
    image.fill(0)
    p = QPainter(image)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(unit, unit)
    angle = math.radians(values["shadow_angle"])
    p.translate(margin + math.cos(angle) * values["shadow_distance"], margin + math.sin(angle) * values["shadow_distance"])
    for _, path, opacity, _ in shown:
        white = QColor.fromRgbF(1, 1, 1, min(1.0, opacity))
        p.fillPath(path, white)
        if values["stroke"]:
            p.strokePath(path, _outline(white, values))
    p.end()
    w, h = image.width(), image.height()
    soft = np.frombuffer(image.constBits(), np.uint8).reshape(h, image.bytesPerLine())[:, :w].copy()
    if sigma := values["shadow_blur"] * unit / 2:
        soft = cv2.GaussianBlur(soft, (0, 0), sigma)
    rgba = np.empty((h, w, 4), np.uint8)
    rgba[..., :3] = [round(255 * c) for c in values["shadow_color"]]
    rgba[..., 3] = soft * (values["shadow"] / 100)
    return QImage(rgba.tobytes(), w, h, w * 4, QImage.Format.Format_RGBA8888).copy()


# --- ready-made styles -----------------------------------------------------------------------------------------------

# name -> (label, group, Text, position as fractions of the frame). Sizes are for a frame 1080 pixels on its short side.
PRESETS = {
    "plain": ("Plain text", "Titles", Text("Your text"), {}),
    "title": ("Big title", "Titles", Text("Big title", "Bahnschrift", arrive="rise", leave="fade", by="letter",
                                         values={"size": 170.0, "spacing": 4.0}), {}),
    "outline": ("Outlined", "Titles", Text("Outlined", "Arial Black", False, values={"size": 120.0, "stroke": 9.0}), {}),
    "shadow": ("Soft shadow", "Titles", Text("Soft shadow", values={"size": 120.0, "shadow": 80.0, "shadow_blur": 18.0}), {}),
    "gradient": ("Gradient", "Titles", Text("Gradient", "Arial Black", False, arrive="pop", values={
        "size": 130.0, "gradient": 1.0, "color": (1.0, 0.9, 0.3), "color2": (1.0, 0.3, 0.35)}), {}),
    "typewriter": ("Typewriter", "Titles", Text("Typed letter by letter", "Consolas", arrive="type", by="letter",
                                                values={"size": 80.0, "arrive_time": 1.5}), {}),
    "lower": ("Name strip", "Titles", Text("Full name\nWhat they do", align="left", arrive="slide", leave="fade", by="line", values={
        "size": 54.0, "box": 85.0, "box_color": (0.08, 0.08, 0.1), "box_radius": 4.0}), {"x": -0.45, "y": 0.33}),
    "quote": ("Quote", "Titles", Text("“A quote worth\nshowing”", "Georgia", False, True, arrive="fade", by="line",
                                      values={"size": 84.0, "line": 110.0}), {}),
    "caption": ("Caption", "Captions", Text("A caption for speech", values={"size": 56.0, "stroke": 4.0}), {"y": 0.36}),
    "caption_box": ("Boxed caption", "Captions", Text("A caption for speech", "Segoe UI Semibold", False, values={
        "size": 50.0, "box": 70.0, "box_margin": 16.0, "box_radius": 8.0}), {"y": 0.36}),
    "caption_colour": ("Spoken word in colour", "Captions", Text("Each word lights up", "Arial Black", False, spoken="color", values={
        "size": 72.0, "stroke": 7.0, "wrap": 70.0}), {"y": 0.25}),
    "caption_marker": ("Spoken word in a box", "Captions", Text("Each word gets a box", "Arial Black", False, spoken="box", values={
        "size": 68.0, "stroke": 5.0, "wrap": 70.0, "word_color": (0.12, 0.42, 0.95)}), {"y": 0.25}),
    "caption_reveal": ("Word by word", "Captions", Text("Words as they are said", "Segoe UI Black", False, spoken="reveal", values={
        "size": 72.0, "shadow": 90.0, "wrap": 70.0}), {"y": 0.25}),
}
PRESETS.update(MORE_PRESETS)


def preset_clip(name: str, start: int, length: int, width: int, height: int, content: str = "") -> Clip:
    """A clip in one of the styles."""
    _, _, text, place = PRESETS[name]
    factor = min(width, height) / 1080
    values = dict(text.values)
    for setting, param in A.TEXT.items():  # sizes that stay at their defaults have to fit the frame as well
        if param.unit == " px" and (value := values.get(setting, param.default)):
            values[setting] = round(value * factor, 1)
    text = replace(text, content=content or text.content, values=values)
    clip = Clip("", start, length, role="text", text=text,
                values={n: round(v * (height if n == "y" else width), 1) for n, v in place.items()})
    if text.align == "left" and "x" in place:  # where the left edge goes
        clip.values["x"] = round(clip.values["x"] + text_size(clip, 0, width)[0] / 2, 1)
    return clip
