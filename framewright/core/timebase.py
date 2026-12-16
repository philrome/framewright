"""Frame arithmetic. Positions are integer frames; rates are exact fractions."""
from fractions import Fraction
from math import floor

RATES = {
    "23.976": Fraction(24000, 1001), "24": Fraction(24), "25": Fraction(25),
    "29.97": Fraction(30000, 1001), "30": Fraction(30), "50": Fraction(50),
    "59.94": Fraction(60000, 1001), "60": Fraction(60),
}


def rate_label(rate: Fraction) -> str:
    return next((k for k, v in RATES.items() if v == rate), f"{float(rate):.3f}".rstrip("0").rstrip("."))


def snap_rate(rate: Fraction) -> Fraction:
    """Containers often store 29.97 or 2997/100; return the standard rate they mean."""
    return next((v for v in RATES.values() if abs(v - rate) < Fraction(1, 500)), rate)


def seconds_to_frame(seconds: float, rate: Fraction) -> int:
    return floor(seconds * float(rate) + 1e-6)


def timecode(frame: int, rate: Fraction) -> str:
    """Non-drop-frame HH:MM:SS:FF."""
    s, f = divmod(frame, max(1, round(rate)))
    return f"{s // 3600:02}:{s // 60 % 60:02}:{s % 60:02}:{f:02}"
