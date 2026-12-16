"""Cropping and straightening: what is drawn, and the crop window."""
import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtTest import QTest
from test_render import H, W
from test_tools import clip, clip_open, editor, key, media, window  # noqa: F401

from framewright.core import animation as A
from framewright.core import project as P
from framewright.render.layout import crop_box, placement, straightened
from framewright.ui import main_window as MW
from framewright.ui.crop import CropView, cropped

SIZE, CANVAS = (float(W), float(H)), (W, H)


def seen(values):
    """The corners on the canvas of what is left."""
    v = A.evaluate(values, A.CLIP, 0)
    t = straightened(v, SIZE).inverted()[0] * placement(v, SIZE, *CANVAS)
    box = crop_box(v, SIZE)
    return [t.map(p) for p in (box.topLeft(), box.bottomRight())]


def test_a_cropped_clip_fills_the_frame_again():
    half = {"left": 50.0, "right": 0.0, "top": 25.0, "bottom": 25.0, "tilt": 0.0}
    c = cropped(P.Clip("", 0, 10), 0, SIZE, CANVAS, half)
    a, b = seen(c.values)
    assert (round(a.x()), round(a.y()), round(b.x()), round(b.y())) == (0, 0, W, H)
    back = cropped(c, 0, SIZE, CANVAS, {n: 0.0 for n in half})
    assert back.values == {}
    moved = P.Clip("", 0, 10, values={"x": (A.Key(0, 0.0), A.Key(9, 40.0)), "scale": 50.0, "rotation": 30.0})
    c = cropped(moved, 0, SIZE, CANVAS, half)
    a, b = seen(c.values)
    assert abs((a.x() + b.x()) / 2 - W / 2) < 0.1 and abs((a.y() + b.y()) / 2 - H / 2) < 0.1  # still around the same place
    assert "scale" not in c.values and c.values["x"][1].value - c.values["x"][0].value == 40.0
    animated = P.Clip("", 0, 10, values={"left": (A.Key(0, 0.0), A.Key(9, 50.0))})
    c = cropped(animated, 4, SIZE, CANVAS, half)
    assert A.value_at(c.values["left"], 4) == 50.0 and len(c.values["left"]) == 3 and "scale" not in c.values


@pytest.mark.parametrize("tilt", (0.0, 7.0, -33.0, 45.0))
def test_the_box_never_leaves_the_picture(app, tilt):
    view = CropView()
    view.resize(700, 500)
    view.full = 1920.0, 1080.0
    view.set_all(QPointF(960, 540), (1920.0, 1080.0), 0.0)
    view.set_tilt(tilt)
    view.set_ratio(1.0)
    assert abs(view.size_[0] / view.size_[1] - 1) < 1e-3
    for x, y in ((3000, 0), (0, 3000), (-9000, -200)):
        box = view.box()
        view._towards(box, box.translated(x, y))
        assert view._fits(view.box())
        assert min(view.sides()[n] for n in ("left", "right", "top", "bottom")) >= 0
    big = view.size_[0]
    view.set_tilt(0.0)
    assert view.size_[0] >= big - 1


def test_crop_window(clip_open, monkeypatch):  # noqa: F811
    w = clip_open
    seen_ = {}

    def use(dialog):
        dialog.show()
        view = dialog.view
        assert not view.image.isNull()
        before = view.image.copy()
        dialog.place.setValue(dialog.place.maximum())
        assert view.image != before  # another moment of the clip
        box = view._view().mapRect(view.box())
        QTest.mousePress(view, Qt.MouseButton.LeftButton, pos=box.bottomRight().toPoint())
        QTest.mouseMove(view, box.center().toPoint())
        QTest.mouseRelease(view, Qt.MouseButton.LeftButton, pos=box.center().toPoint())
        seen_["free"] = view.sides()
        dialog.ratio.setCurrentIndex(dialog.ratio.findText("1:1", Qt.MatchFlag.MatchStartsWith))
        seen_["square"] = view.size_
        dialog.tilt.setValue(100)
        assert dialog.degrees.value() == 10.0 and view.size_[0] < seen_["square"][0]
        dialog.tilt.setValue(0)
        dialog.grab()
        return seen_.get("answer", 1)
    monkeypatch.setattr(MW.CropDialog, "exec", use)
    key(w, Qt.Key.Key_C)
    assert 40 < seen_["free"]["right"] < 60 and 40 < seen_["free"]["bottom"] < 60 and seen_["free"]["left"] == 0
    assert abs(seen_["square"][0] - seen_["square"][1]) < 0.01
    values = clip(w).values
    assert abs(values["left"] - values["right"]) < 0.1 and values["left"] > 20 and "top" not in values
    seen_["answer"] = 0
    w.crop()
    assert clip(w).values == values
    w._step_history(w.history.undo)
    assert clip(w).values == {}
    w.timeline.select(set())
    w.crop()  # takes the clip at the playhead by itself
    assert w.timeline.selection
