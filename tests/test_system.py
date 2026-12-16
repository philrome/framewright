"""What differs between Windows, macOS and Linux has to work on the one the tests run on."""
import subprocess
import sys

from PySide6.QtGui import QFontDatabase, QFontInfo, QFontMetricsF

from framewright import system
from framewright.media import voices
from framewright.render.text import PRESETS


def test_every_font_of_the_text_styles_is_there_or_replaced(app):
    here = set(QFontDatabase.families())
    for family in {text.font for _, _, text, *_ in PRESETS.values()} | set(system.FONTS):
        font = system.font(family)
        assert family in system.FONTS
        assert font.family() in here and QFontInfo(font).family() == font.family(), family
    widths = [QFontMetricsF(system.font(f)).horizontalAdvance("Handgloves") for f in ("Segoe UI Light", "Segoe UI", "Segoe UI Semibold", "Segoe UI Black")]
    assert widths == sorted(set(widths))  # each heavier one is really another one
    assert system.font("Segoe UI", bold=True) != system.font("Segoe UI")


def test_memory_and_folder():
    assert system.memory() > 1 << 30
    assert system.data_folder().is_absolute()


def test_a_voice_speaks_at_the_speed_asked_for():
    found = voices.voices()
    if not found:
        return  # nothing to speak with on this computer
    voice = next((v for v in found if v.language.lower().startswith("en")), found[0])
    text = "One two three four five six seven eight nine ten."
    normal, slow, high = (voices.seconds(voices.speak(text, voice.id, *how)) for how in ((1, 1), (0.6, 1), (1, 1.6)))
    assert 1 < normal < 12 and slow > normal * 1.2 and abs(high - normal) < normal * 0.25


def test_the_window_is_dark_on_a_light_computer(app):
    """In a process of its own, because it changes the colours of everything."""
    code = ("from PySide6.QtCore import Qt; from PySide6.QtWidgets import QApplication, QTabBar; from framewright.ui import theme; "
            "app = QApplication([]); app.styleHints().setColorScheme(Qt.ColorScheme.Light); theme.dress(app); "
            "tabs = QTabBar(); tabs.addTab('One'); tabs.addTab('Two'); tabs.resize(tabs.sizeHint()); shown = tabs.grab().toImage(); "
            "print(max(shown.pixelColor(5, y).lightness() for y in range(4, shown.height() - 4)))")
    said = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout
    assert int(said) < 120
