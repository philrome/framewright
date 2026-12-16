"""Transforms, masks, effects and transitions, checked by the pixels they produce."""
import math

import moderngl
import numpy as np
import pytest

from framewright.core import animation as A
from framewright.core import project as P
from framewright.media.decode import Picture
from framewright.render import effects as E
from framewright.render.motions import MOTIONS, MOVES
from framewright.render.renderer import Renderer
from framewright.render.scene import Frame, Layer, Passage

W, H = 320, 180
RED, GREEN, BLUE = (200, 0, 0), (0, 200, 0), (0, 0, 200)


@pytest.fixture(scope="module")
def ctx():
    return moderngl.create_standalone_context()


@pytest.fixture(scope="module")
def draw(ctx):
    renderer = Renderer(ctx)

    def go(*layers, width=W, height=H, flip=True, **more):
        target = ctx.framebuffer([ctx.texture((width, height), 4)])
        renderer.upload(Frame(W, H, list(layers)))
        renderer.draw(target, width, height, flip=flip, **more)
        assert renderer.problem == "" and ctx.error == "GL_NO_ERROR"
        pixels = np.frombuffer(target.read(components=3, alignment=1), np.uint8).reshape(height, width, 3)
        return (pixels[::-1] if flip else pixels).astype(int)
    return go


def flat(color, w=W, h=H):
    return Picture([(w, h, 4, bytes([*color, 255][:4]) * (w * h) if len(color) == 3 else bytes(color) * (w * h))], w, h)


def corners():
    """Red, green, blue and white quarters, clockwise from the top left."""
    a = np.zeros((H, W, 4), np.uint8)
    a[..., 3] = 255
    a[:90, :160, 0] = a[:90, 160:, 1] = a[90:, 160:, 2] = 200
    a[90:, :160, :3] = 200
    return Picture([(W, H, 4, a.tobytes())], W, H)


def layer(picture, effects=(), masks=(), blend="normal", n=0, passage=None, coming=True, **values):
    result = Layer.of_clip(P.Clip("m", 0, 100, values=values, effects=tuple(effects), masks=tuple(masks), blend=blend), n,
                           passage, coming)
    result.picture = picture
    return result


def box(left, top, right, bottom, **values):
    """A rectangular mask with corners in pixels."""
    path = tuple(v for px, py in ((left, top), (right, top), (right, bottom), (left, bottom)) for v in (px / W, py / H, 0, 0, 0, 0))
    return {"path": path, **values}


def bounds(image, channel=0):
    ys, xs = np.nonzero(image[..., channel] > 100)
    return xs.min(), ys.min(), xs.max() + 1, ys.max() + 1


@pytest.mark.parametrize("extra", [(), (P.Effect("color"),)])  # the direct way, and through the effect textures
def test_position_scale_rotation_crop(draw, extra):
    red = flat(RED)
    assert bounds(draw(layer(red, extra, scale=50.0))) == (80, 45, 240, 135)
    assert bounds(draw(layer(red, extra, scale=50.0, x=20.0, y=-10.0))) == (100, 35, 260, 125)
    assert bounds(draw(layer(red, extra, scale=50.0, width=50.0, height=200.0))) == (120, 0, 200, 180)
    assert bounds(draw(layer(red, extra, scale=50.0, rotation=90.0))) == (115, 10, 205, 170)
    assert bounds(draw(layer(red, extra, scale=50.0, anchor_x=-160.0, anchor_y=-90.0))) == (0, 0, 160, 90)
    assert bounds(draw(layer(red, extra, left=25.0, top=10.0, right=50.0, bottom=20.0))) == (80, 18, 160, 144)
    turned = draw(layer(corners(), extra, rotation=90.0, scale=50.0))  # clockwise, so red goes to the top right
    assert [turned[y, x].argmax() for x, y in ((190, 40), (190, 140))] == [0, 1] and turned[140, 130].argmax() == 2
    assert tuple(turned[40, 130]) == (200, 200, 200)
    assert np.array_equal(draw(layer(corners(), extra), flip=False), draw(layer(corners(), extra)))


def test_edges_are_smooth_and_full_frames_are_exact(draw):
    assert (draw(layer(flat(RED))) == RED).all()
    tilted = draw(layer(flat((255, 255, 255)), scale=50.0, rotation=10.0))[..., 0]
    assert ((tilted > 20) & (tilted < 235)).sum() > 150  # partly covered pixels along the edges


def test_rotated_phone_footage_keeps_its_orientation(draw):
    p = corners()
    for rotation, at_top_left in ((90, 1), (180, 2), (270, None)):  # counter-clockwise, still to be applied
        p.rotation = rotation
        image = draw(layer(p))
        x, y = (60, 40) if rotation == 180 else (130, 40)
        assert tuple(image[y, x]) == (200, 200, 200) if at_top_left is None else image[y, x].argmax() == at_top_left


def test_opacity_and_blend_modes(draw):
    below, above = layer(flat((100, 100, 100))), flat((200, 50, 0))
    half = layer(above, opacity=50.0)
    for blend, expected in (("normal", (200, 50, 0)), ("add", (255, 150, 100)), ("multiply", (78, 20, 0)),
                            ("screen", (222, 130, 100))):
        got = draw(below, layer(above, blend=blend))[90, 160]
        assert np.abs(got - expected).max() <= 1, (blend, got)
    assert np.abs(draw(below, half)[90, 160] - (150, 75, 50)).max() <= 1


def test_mask_shapes_combine(draw):
    red = flat(RED)

    def seen(*masks):
        return draw(layer(red, masks=masks))[..., 0] > 100
    left, middle = P.Mask(box(40, 40, 160, 140)), P.Mask(box(100, 20, 220, 100))
    a, b = np.zeros((H, W), bool), np.zeros((H, W), bool)
    a[40:140, 40:160] = b[20:100, 100:220] = True
    from dataclasses import replace
    assert np.array_equal(seen(left), a) and np.array_equal(seen(replace(left, invert=True)), ~a)
    assert np.array_equal(seen(left, middle), a | b)
    assert np.array_equal(seen(left, replace(middle, mode="subtract")), a & ~b)
    assert np.array_equal(seen(left, replace(middle, mode="intersect")), a & b)
    assert np.array_equal(seen(replace(left, mode="subtract")), ~a)
    assert np.array_equal(seen(replace(left, on=False)), np.ones((H, W), bool))
    faint = draw(layer(red, masks=[P.Mask(box(40, 40, 160, 140, opacity=50.0))]))
    assert abs(faint[90, 100, 0] - 100) <= 1 and faint[90, 200, 0] == 0


def test_mask_feather_expansion_and_movement(draw):
    red = flat(RED)

    def row(**values):
        return draw(layer(red, masks=[P.Mask(box(80, 40, 240, 140, **values))]))[90, :, 0]
    soft = row(feather=20.0)
    assert abs(soft[80] - 100) < 8 and soft[40] == 0 and soft[130] >= 199 and (np.diff(soft[40:160]) >= 0).all()
    assert 20 < np.count_nonzero((soft[:160] > 10) & (soft[:160] < 190)) < 40
    tall = P.Mask(box(80, -400, 900, 600, feather=80.0))  # wide enough to be blurred on a reduced copy
    wide = draw(layer(red, masks=[tall]))[90, :, 0]
    assert abs(wide[80] - 100) < 5 and (np.diff(wide) >= -1).all()
    assert np.flatnonzero(row(expansion=10.0) > 100)[[0, -1]].tolist() == [70, 249]
    assert np.flatnonzero(row(expansion=-10.0) > 100)[[0, -1]].tolist() == [90, 229]
    assert np.flatnonzero(row(x=15.0, scale=50.0) > 100)[[0, -1]].tolist() == [135, 214]
    assert np.flatnonzero(row(rotation=90.0) > 100)[[0, -1]].tolist() == [110, 209]


def test_curves_and_animated_points(draw):
    k = 0.5523 / 2
    circle = (0.5, 0.0, -k, 0, k, 0, 1.0, 0.5, 0, -k, 0, k, 0.5, 1.0, k, 0, -k, 0, 0.0, 0.5, 0, k, 0, -k)
    area = (draw(layer(flat(RED), masks=[P.Mask({"path": circle})]))[..., 0] > 100).sum()
    assert abs(area - np.pi * 160 * 90) < 200
    path = (A.Key(0, box(0, 0, 100, 180)["path"]), A.Key(10, box(0, 0, 300, 180)["path"]))
    widths = [bounds(draw(layer(flat(RED), masks=[P.Mask({"path": path})], n=n)))[2] for n in (0, 5, 10)]
    assert widths == [100, 200, 300]


def test_mask_follows_the_clip_and_stays_with_its_effect(draw):
    half = P.Mask(box(0, 0, 160, 180))
    assert bounds(draw(layer(flat(RED), masks=[half], scale=50.0, x=40.0))) == (120, 45, 200, 135)
    invert = P.Effect("invert", id="e")
    only = P.Mask(box(0, 0, 160, 180), target="e")
    image = draw(layer(flat(RED), [invert], [only]))
    assert tuple(image[90, 80]) == (55, 255, 255) and tuple(image[90, 240]) == RED
    # Blurring a face: nothing outside the mask may change.
    blur = P.Effect("gaussian_blur", {"radius": 40.0}, id="e")
    plain, blurred = draw(layer(corners())), draw(layer(corners(), [blur], [P.Mask(box(120, 60, 200, 120), target="e")]))
    changed = np.abs(plain - blurred).max(axis=2) > 1
    assert bounds(changed[..., None] * 255) == (120, 60, 200, 120)


def test_preview_size_does_not_change_the_look(draw):
    effects = [P.Effect("gaussian_blur", {"radius": 30.0}), P.Effect("shadow", {"distance_": 20.0})]
    mask = P.Mask(box(60, 40, 250, 150, feather=15.0))
    big = draw(layer(corners(), effects, [mask], scale=70.0), width=W * 4, height=H * 4)
    small = draw(layer(corners(), effects, [mask], scale=70.0))
    reduced = big.reshape(H, 4, W, 4, 3).mean(axis=(1, 3))
    assert np.abs(reduced - small).mean() < 1.5 and np.abs(reduced - small).max() < 25


def test_shadow_and_glow_reach_outside_the_cut_out(draw):
    below = layer(flat((255, 255, 255)))
    cut = P.Mask(box(100, 50, 200, 120))
    shadow = P.Effect("shadow", {"distance_": 20.0, "angle": 0.0, "radius": 0.0, "opacity": 100.0})
    image = draw(below, layer(flat(RED), [shadow], [cut]))
    assert tuple(image[80, 150]) == RED and tuple(image[80, 210]) == (0, 0, 0) and tuple(image[80, 225]) == (255, 255, 255)
    small = draw(below, layer(flat(RED), [shadow], scale=50.0))  # beyond the edge of the picture as well
    assert tuple(small[90, 245]) == (0, 0, 0)
    glow = draw(layer(flat((255, 255, 255)), [P.Effect("glow", {"amount": 200.0})], [cut]))
    assert glow[80, 205, 0] > 60 and glow[10, 10, 0] < 20


def busy():
    """Detail everywhere, for effects that would not show on flat colours."""
    blocks = np.random.default_rng(2).integers(0, 255, (H // 6, W // 8, 4), np.uint8).repeat(6, 0).repeat(8, 1)
    blocks[..., 3] = 255
    return Picture([(W, H, 4, blocks.tobytes())], W, H)


@pytest.mark.parametrize("name", E.EFFECTS)
def test_every_effect_runs_and_does_something(draw, name, tmp_path):
    kind = E.EFFECTS[name]
    strong = {n: p.high if p.kind == "switch" else p.default for n, p in kind.params.items()}
    strong.update({"color": {"contrast": 50.0}, "sharpen": {"amount": 300.0}, "mirror": {}, "glow": {"threshold": 0.0},
                   "lens": {"amount": 90.0}, "motion_blur": {"turn": 40.0}, "shadow": {"tint": (1.0, 1.0, 1.0)},
                   "grade": {"exposure": 1.0}, "wheels": {"lift": (1.0, 0.0)}, "curves": {"main": (0.0, 0.5, 1.0, 1.0)}}.get(name, {}))
    if name == "mirror":
        strong["half_"] = 0.0
    if name == "chroma":
        strong["view"] = 0.0
    picture = busy()
    if name == "smooth_skin":  # it leaves everything but uneven skin alone
        picture = flat((200, 140, 110))
        rough = np.full((H, W, 4), 255, np.uint8)
        rough[..., :3] = np.clip(np.array((200, 140, 110)) + np.random.default_rng(1).normal(0, 9, (H, W, 1)), 0, 255)
        picture = Picture([(W, H, 4, rough.tobytes())], W, H)
    file = str(tmp_path / "flip.cube")
    (tmp_path / "flip.cube").write_text("LUT_1D_SIZE 2\n1 1 1\n0 0 0\n")
    plain, changed = draw(layer(picture, n=7, scale=80.0)), draw(layer(picture, [P.Effect(name, strong, file=file)], n=7, scale=80.0))
    assert np.abs(plain - changed).mean() > 0.3, name
    if any(p.default == 0 for n, p in kind.params.items() if n == "amount"):
        assert np.abs(plain - draw(layer(picture, [P.Effect(name)]))).max() <= 1


def test_effects_stack_in_order(draw):
    grey, invert = P.Effect("tint", {"tint": (1.0, 0.0, 0.0)}), P.Effect("invert")
    first, second = draw(layer(flat(GREEN), [grey, invert]))[0, 0], draw(layer(flat(GREEN), [invert, grey]))[0, 0]
    assert first[1] == 255 and second[1] == 0
    off = P.Effect("invert", on=False)
    assert tuple(draw(layer(flat(GREEN), [off]))[0, 0]) == GREEN


def test_chroma_key(draw):
    a = np.full((H, W, 4), (20, 190, 60, 255), np.uint8)  # an uneven green screen
    a[:, 200:, 1] = 160
    subjects = {20: (190, 40, 30), 70: (230, 190, 160), 120: (220, 200, 40), 170: (40, 60, 180), 250: (240, 240, 240),
                290: (20, 20, 20)}
    for x, color in subjects.items():
        a[60:120, x:x + 20, :3] = color
    screen = Picture([(W, H, 4, a.tobytes())], W, H)
    key = P.Effect("chroma", {"screen": (20 / 255, 190 / 255, 60 / 255)})
    image = draw(layer(flat((255, 0, 255))), layer(screen, [key]))
    assert (np.abs(image[:50] - (255, 0, 255)).max(axis=2) <= 3).all()
    for x, color in subjects.items():
        assert np.abs(image[90, x + 10] - color).max() <= 12, (color, image[90, x + 10])


@pytest.mark.parametrize("name", E.TRANSITIONS)
def test_every_transition_goes_from_one_to_the_other(draw, name):
    values = {n: p.default for n, p in E.TRANSITIONS[name].params.items()}
    a, b = corners(), flat((90, 90, 90))

    def at(t, sides=(True, True)):
        passage = Passage(name, t, 5, values)
        return draw(*(layer(p, passage=passage, coming=c) for p, c, on in zip((a, b), (False, True), sides) if on))
    before, after = draw(layer(a)), draw(layer(b))
    assert np.abs(at(0.0001) - before).mean() < 2 and np.abs(at(0.9999) - after).mean() < 2
    middle = at(0.5)
    assert np.abs(middle - before).mean() > 5 and (name in ("spin", "pop", "shake") or np.abs(middle - after).mean() > 3)
    assert np.abs(at(0.0001, (False, True))).mean() < 2  # with nothing before it: a fade in
    assert np.abs(at(0.9999, (True, False))).mean() < 2


@pytest.mark.parametrize("name, label, still_there", (("right", "To the right", (90, 250)), ("left", "To the left", (90, 70)), ("below", "To the bottom", (140, 160)),
                                                      ("above", "To the top", (40, 160))))
def test_a_leaving_clip_goes_where_its_animation_says(draw, name, label, still_there):
    assert MOTIONS[f"out_{name}"].label == label
    _, kind, values = MOVES[f"out_{name}"]
    image = draw(layer(flat(RED), passage=Passage(kind, 0.5, 5, values), coming=False))
    opposite = H - still_there[0], W - still_there[1]
    assert tuple(image[still_there]) == RED and not image[opposite].any()


def test_transition_sits_on_the_layers_below(draw):
    below = layer(flat(BLUE))
    passage = Passage("dissolve", 0.5, 0, {})
    image = draw(below, layer(flat(RED), passage=passage, scale=50.0))
    assert np.abs(image[90, 160] - (100, 0, 100)).max() <= 1 and tuple(image[5, 5]) == BLUE


def test_zoomed_view(draw):
    image = draw(layer(corners()), zoom=4.0, pan=(W * 1.5, H * 1.5))  # the top left corner at four times the size
    assert (image == RED).all()
    far = draw(layer(corners()), zoom=0.5, surround=(1.0, 1.0, 1.0))
    assert tuple(far[10, 10]) == (255, 255, 255) and tuple(far[60, 100]) == RED


def test_straightening_turns_the_picture_but_not_the_crop(draw):
    values = {"left": 25.0, "right": 25.0, "top": 25.0, "bottom": 25.0, "tilt": 20.0}
    for effects in ((), (P.Effect("invert"), P.Effect("invert"))):  # the two ways a clip is drawn
        image = draw(layer(flat((255, 255, 255)), effects, **values))
        assert (image[47:133, 82:238] > 250).all() and image[:43].max() == 0 and image[:, :78].max() == 0 and image[:, 242:].max() == 0
    plain, turned = draw(layer(corners())), draw(layer(corners(), **{**values, "tilt": 10.0}))
    a = math.radians(10)
    for x, y in ((-60, -30), (50, 35), (-70, 20)):
        at = round(H / 2 + x * math.sin(a) + y * math.cos(a)), round(W / 2 + x * math.cos(a) - y * math.sin(a))
        if abs(at[0] - H / 2) < 42 and abs(at[1] - W / 2) < 77:
            assert np.abs(turned[at].astype(int) - plain[H // 2 + y, W // 2 + x]).max() < 8
