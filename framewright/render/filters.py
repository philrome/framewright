"""Filters: ready-made looks with one setting, their strength. To add one, add a line to LOOKS."""
from .kinds import Kind, amount

# name: label, group, contrast, colour, warmth, magenta, faded blacks, colour of the dark parts, colour of the bright parts.
# Contrast, warmth and magenta are 0 for no change, colour is 1. The last two are added, in red, green and blue.
NONE = 0, 0, 0
LOOKS = {
    "clear": ("Clear", "Portrait", .08, 1.06, -.03, 0, 0, NONE, (.02, .02, .03)),
    "soft_skin": ("Soft skin", "Portrait", -.08, .94, .05, .02, .04, (.02, 0, .01), (.04, .02, .01)),
    "peach": ("Peach", "Portrait", -.04, 1.02, .08, .05, .03, (.03, 0, .01), (.05, .01, 0)),
    "porcelain": ("Porcelain", "Portrait", -.05, .82, -.05, .01, .05, (0, .01, .03), (.05, .05, .06)),
    "rose": ("Rose", "Portrait", .02, .98, .03, .1, .03, (.04, 0, .03), (.03, 0, .02)),
    "healthy": ("Healthy glow", "Portrait", .06, 1.1, .1, .02, 0, (.02, .01, 0), (.03, .02, 0)),
    "teal_orange": ("Teal and orange", "Cinema", .15, 1.08, .02, 0, .01, (-.05, .02, .07), (.08, .02, -.07)),
    "blockbuster": ("Blockbuster", "Cinema", .28, .92, -.04, 0, 0, (-.05, .01, .06), (.05, .02, -.04)),
    "moonlit": ("Moonlit", "Cinema", .12, .62, -.2, 0, .01, (-.03, 0, .08), (-.02, 0, .03)),
    "sci_fi": ("Science fiction", "Cinema", .18, .85, -.08, -.1, .01, (-.04, .04, .05), (-.02, .03, .02)),
    "desert": ("Desert", "Cinema", .16, .88, .26, -.02, .02, (.04, .01, -.03), (.06, .03, -.06)),
    "bleach": ("Bleached", "Cinema", .38, .42, 0, 0, 0, NONE, NONE),
    "drama": ("Drama", "Cinema", .34, .78, .03, 0, 0, (0, -.01, .02), NONE),
    "gold_film": ("Gold film", "Film", .06, 1.04, .14, .01, .06, (.03, .02, 0), (.04, .02, -.04)),
    "green_film": ("Green film", "Film", .04, .9, -.02, -.09, .06, (-.01, .04, .02), (.02, .03, -.01)),
    "faded": ("Faded", "Film", -.16, .78, .02, 0, .12, (.01, .01, .03), (.01, 0, -.02)),
    "cool_film": ("Cool film", "Film", .02, .88, -.12, .02, .07, (-.01, .02, .06), (0, .01, .02)),
    "cross": ("Cross process", "Film", .25, 1.2, .02, -.06, .01, (-.04, .02, .1), (.08, .06, -.1)),
    "slide": ("Slide film", "Film", .26, 1.3, .03, 0, 0, (0, 0, .02), NONE),
    "portrait_film": ("Portrait film", "Film", -.06, .93, .07, .02, .05, (.01, .02, .03), (.03, .01, -.02)),
    "seventies": ("The seventies", "Retro", -.06, .86, .24, .02, .09, (.06, .02, -.01), (.05, .02, -.08)),
    "eighties": ("The eighties", "Retro", .12, 1.22, -.02, .14, .03, (.05, -.02, .1), (.04, -.01, .03)),
    "sepia": ("Sepia", "Retro", .02, 0, 0, 0, .05, (.07, .02, -.05), (.07, .02, -.09)),
    "postcard": ("Postcard", "Retro", -.1, 1.12, .12, -.03, .08, (.02, .03, .03), (.05, .03, -.04)),
    "cyanotype": ("Blueprint", "Retro", .05, 0, 0, 0, .04, (-.12, .04, .42), (-.3, -.02, .12)),
    "lush": ("Lush green", "Landscape", .14, 1.28, .02, -.05, 0, (0, .02, .01), NONE),
    "blue_sky": ("Blue sky", "Landscape", .1, 1.22, -.1, 0, 0, (0, 0, .02), (-.02, .01, .04)),
    "golden_hour": ("Golden hour", "Landscape", .06, 1.14, .28, .03, .01, (.03, 0, -.01), (.07, .03, -.06)),
    "autumn": ("Autumn", "Landscape", .1, 1.12, .2, .05, .02, (.02, 0, 0), (.06, .01, -.05)),
    "winter": ("Winter", "Landscape", .04, .74, -.2, .01, .04, (-.01, .01, .05), (.01, .02, .05)),
    "sea": ("Seaside", "Landscape", .05, 1.12, -.08, -.04, .02, (-.02, .03, .05), (.03, .02, -.01)),
    "vivid": ("Vivid", "Landscape", .16, 1.42, 0, 0, 0, NONE, NONE),
    "fresh": ("Fresh", "Food", .06, 1.24, -.03, -.02, 0, NONE, (.03, .03, .03)),
    "tasty": ("Tasty", "Food", .12, 1.26, .13, .02, 0, (.02, 0, 0), (.04, .02, 0)),
    "cafe": ("Café", "Food", -.02, .9, .18, .02, .05, (.04, .02, 0), (.03, .01, -.04)),
    "neon_city": ("Neon city", "Night", .2, 1.3, -.1, .16, 0, (.03, -.03, .12), (.04, -.02, .04)),
    "midnight": ("Midnight", "Night", .14, .8, -.18, .03, .01, (-.02, 0, .09), (0, 0, .02)),
    "lamplight": ("Lamplight", "Night", .16, 1.05, .26, 0, 0, (.02, 0, .03), (.08, .03, -.08)),
    "mono": ("Black and white", "Black and white", .08, 0, 0, 0, 0, NONE, NONE),
    "mono_strong": ("Strong contrast", "Black and white", .5, 0, 0, 0, 0, NONE, NONE),
    "mono_soft": ("Soft grey", "Black and white", -.16, 0, 0, 0, .1, NONE, NONE),
    "mono_cold": ("Cold grey", "Black and white", .12, 0, 0, 0, .02, (-.01, .01, .05), (-.01, .01, .03)),
    "mono_warm": ("Warm grey", "Black and white", .1, 0, 0, 0, .03, (.03, .01, -.01), (.03, .015, -.02)),
}


def _kind(label: str, group: str, *numbers) -> Kind:
    def text(v):
        return f"vec3({', '.join(f'{float(n):.3f}' for n in v)})" if isinstance(v, tuple) else f"{float(v):.3f}"
    code = f"vec4 c = at(uv); return with(c, mix(plain(c), look(plain(c), {', '.join(map(text, numbers))}), amount / 100.0));"
    return Kind(label, group, code, {"amount": amount("Strength", 100)})


FILTERS = {f"look_{name}": _kind(*line) for name, line in LOOKS.items()}
