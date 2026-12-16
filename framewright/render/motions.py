"""Clip animations: how a clip comes in, goes out, or keeps moving. They are transitions at one end of a clip, and effects."""
from .effects import EFFECTS
from .kinds import Kind

# label, transition, its settings when coming in, and when going out
ENDS = {
    "fade": ("Fade", "dissolve", {}, {}), "soft": ("Blur", "blur", {}, {}),
    "right": ("From the right", "slide", {"angle": 0.0}, {"angle": 180.0}), "left": ("From the left", "slide", {"angle": 180.0}, {"angle": 0.0}),
    "below": ("From below", "slide", {"angle": 90.0}, {"angle": 270.0}), "above": ("From above", "slide", {"angle": 270.0}, {"angle": 90.0}),
    "zoom": ("Zoom", "pull", {}, {}), "big": ("From close up", "zoom", {"amount": 80.0}, {"amount": 80.0}), "pop": ("Pop", "pop", {}, {}),
    "spin": ("Spin", "spin_zoom", {}, {}), "flip": ("Flip", "flip", {}, {}), "bounce": ("Bounce", "bounce", {}, {}), "fall": ("Fall", "fall", {}, {}),
    "whip": ("Whip", "whip", {}, {}), "swirl": ("Swirl", "swirl", {}, {}), "wipe": ("Wipe", "wipe", {}, {}), "circle": ("Circle", "iris", {}, {}),
    "doors": ("Sliding doors", "doors", {}, {}), "heart": ("Heart", "heart", {}, {}), "tiles": ("Tiles", "tiles", {}, {}),
    "bars": ("Bars", "bars", {}, {}), "mosaic": ("Mosaic", "mosaic", {}, {}), "glitch": ("Glitch", "glitch", {}, {}),
    "shake": ("Shake", "shake", {}, {}), "tv": ("TV", "tv", {}, {}), "burn": ("Burn", "burn", {}, {}),
}
GOING = {"right": "To the right", "left": "To the left", "below": "To the bottom", "above": "To the top", "big": "Into close up"}
LOOPS = ("shake", "pulse", "breathe", "swing", "bounce", "turning", "roll", "jelly", "echo_frames", "heat", "flash", "cycle")

# name -> (where, kind, settings). Where is "intro", "outro" or "effect".
MOVES = {f"in_{n}": ("intro", kind, values) for n, (_, kind, values, _) in ENDS.items()}
MOVES |= {f"out_{n}": ("outro", kind, values) for n, (_, kind, _, values) in ENDS.items()}
MOVES |= {f"loop_{n}": ("effect", n, {}) for n in LOOPS}
MOTIONS = {f"in_{n}": Kind(line[0], "In", "") for n, line in ENDS.items()}
MOTIONS |= {f"out_{n}": Kind(GOING.get(n, line[0]), "Out", "") for n, line in ENDS.items()}
MOTIONS |= {f"loop_{n}": Kind(EFFECTS[n].label, "The whole time", "") for n in LOOPS}
