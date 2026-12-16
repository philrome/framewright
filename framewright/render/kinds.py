"""What an effect, filter, transition or sound effect is made of."""
from dataclasses import dataclass, field

from ..core.animation import Param


@dataclass(frozen=True)
class Kind:
    label: str
    group: str
    code: str
    params: dict[str, Param] = field(default_factory=dict)
    blur: str = ""  # setting that gives a blur radius: the code then also has `soft`, the blurred picture
    margin: tuple[str, ...] = ()  # settings that add up to how far it reaches outside the picture
    threshold: str = ""  # only brightness above this setting goes into `soft`
    curves: tuple[str, ...] = ()  # settings that are curves: what they do to each level is in the texture `curves`
    file: str = ""  # kind of file it needs. A "lut" is in the 3D texture `lut`, which has `lut_size` steps


def amount(label="Amount", default=50.0, low=0, high=100, unit=" %", step=1.0) -> Param:
    return Param(label, default, low, high, unit, step)


def pixels(label, default, high=500) -> Param:
    return Param(label, default, 0, high, " px")


def angle(label="Angle", default=0.0) -> Param:
    return Param(label, default, -36000, 36000, "°")


def color(label, *default) -> Param:
    return Param(label, tuple(map(float, default)), 0, 1, kind="color")
