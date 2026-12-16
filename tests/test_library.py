"""The library pages beyond the first ones: filters, animations, speed curves and more text styles."""
import pytest
from PySide6.QtWidgets import QToolButton
from test_tools import clip, clip_open, editor, media, wait, window  # noqa: F401

from framewright.core import animation as A
from framewright.core import project as P
from framewright.core import timeline as T
from framewright.render import effects as E
from framewright.render.filters import FILTERS
from framewright.render.motions import ENDS, MOTIONS, MOVES
from framewright.render.text import ANIMATIONS, PRESETS


def test_names_point_at_things_that_exist():
    assert set(MOTIONS) == set(MOVES)
    for where, kind, values in MOVES.values():
        kinds = E.EFFECTS if where == "effect" else E.TRANSITIONS
        assert kind in kinds and set(values) <= set(kinds[kind].params)
    for name, (_, _, text, place) in PRESETS.items():
        assert {text.arrive, text.leave} <= {"", *ANIMATIONS} and set(text.values) <= set(A.TEXT) and set(place) <= {"x", "y"}, name
        for setting, value in text.values.items():
            param = A.TEXT[setting]
            assert all(param.low <= v <= param.high for v in (value if isinstance(value, tuple) else (value,))), (name, setting)
    for kind in (*E.EFFECTS.values(), *E.TRANSITIONS.values()):
        for label, p in kind.params.items():
            assert p.kind or p.low <= p.default <= p.high, (kind.label, label)
    labels = [k.label for k in FILTERS.values()]
    assert len(labels) == len(set(labels)) and len(ENDS) * 2 < len(MOTIONS)


@pytest.mark.parametrize("name", A.SPEED_CURVES)
def test_speed_curve_uses_the_same_footage(name):
    a, b = P.Clip("m", 0, 300, offset=40), P.Clip("m", 300, 50)
    for ripple in (True, False):
        tracks = (P.Track("video", "V1", (a, b)),)
        c, after = T.set_speed(tracks, {a.id}, A.SPEED_CURVES[name][1], ripple)[0].clips
        assert c.offset == 40 and c.end <= after.start
        if ripple:
            assert after.start == c.end and abs(c.source(c.length) - 340) < 5 and A.is_animated(c.speed)
            plain = T.set_speed((P.Track("video", "V1", (c, after)),), {c.id}, 100.0, True)[0].clips[0]
            assert abs(plain.length - 300) < 5 and plain.speed == 100


def test_filters_animations_and_curves_in_the_window(clip_open):  # noqa: F811
    w = clip_open
    for name in ("look_mono", "look_sepia"):
        w.filters.chosen.emit(f"effect {name}")
    w.effects.chosen.emit("effect vignette")
    assert [e.kind for e in clip(w).effects] == ["look_sepia", "vignette"]  # the second filter takes the place of the first
    w.motions.chosen.emit("motion in_left")
    w.motions.chosen.emit("motion out_pop")
    w.motions.chosen.emit("motion loop_shake")
    c = clip(w)
    assert (c.intro.kind, c.intro.values) == ("slide", {"angle": 180.0}) and c.outro.kind == "pop" and c.effects[-1].kind == "shake"
    sound = next(t.clips[0] for t in w.project.tracks if t.kind == "audio" and t.clips)
    assert not sound.effects and sound.intro is None
    before = c.length
    w.details.widget().open_tab("Speed")
    hero = next(b for b in w.details.widget().findChildren(QToolButton) if b.accessibleName() == "Speed curve Hero")
    hero.click()
    assert A.is_animated(clip(w).speed) and clip(w).length < before
    sound = next(t.clips[0] for t in w.project.tracks if t.kind == "audio" and t.clips)
    assert sound.length == clip(w).length
    w._command("speed", 100.0)
    assert abs(clip(w).length - before) <= 4
    for tab, panel in (("Filters", w.filters), ("Animations", w.motions)):
        w.library.tabs[tab].click()
        assert panel.isVisible() and panel.group.count() > 3
        wait(lambda panel=panel: not panel._waiting, 60)  # every tile is drawn, which is slow without a graphics card
        panel.search.setText("nothing like this")
        assert all(panel.list.item(i).isHidden() for i in range(panel.list.count()))
    assert w.viewer.preview.renderer.problem == ""
