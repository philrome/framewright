"""More ready-made text styles for text.py. Only fonts that come with Windows 10 and 11 are used."""
from ..core.project import Text


def _c(code: str) -> tuple[float, float, float]:
    return tuple(round(int(code[i:i + 2], 16) / 255, 3) for i in (0, 2, 4))


def _neon(code: str, size=120.0, **more) -> dict:
    return {"size": size, "color": _c("ffffff"), "stroke": 3.0, "stroke_color": _c(code), "shadow": 100.0, "shadow_color": _c(code),
            "shadow_distance": 0.0, "shadow_blur": 34.0, **more}


def _solid(front: str, back: str, size=120.0, distance=9.0, **more) -> dict:
    """A hard shadow, as in print."""
    return {"size": size, "color": _c(front), "shadow": 100.0, "shadow_color": _c(back), "shadow_distance": distance, "shadow_blur": 0.0, **more}


def _fade(top: str, bottom: str, size=130.0, **more) -> dict:
    return {"size": size, "gradient": 1.0, "color": _c(top), "color2": _c(bottom), **more}


def _box(back: str, front="ffffff", size=70.0, **more) -> dict:
    return {"size": size, "color": _c(front), "box": 100.0, "box_color": _c(back), "box_margin": 24.0, **more}


# name -> (label, group, Text, position as fractions of the frame). Sizes are for a frame 1080 pixels on its short side.
MORE_PRESETS = {
    # --- titles
    "minimal": ("Minimal", "Titles", Text("minimal title", "Segoe UI Light", False, arrive="fade", leave="fade", by="all", values={
        "size": 96.0, "spacing": 10.0}), {}),
    "wide": ("Wide cinema", "Titles", Text("A  FILM  BY  YOU", "Bahnschrift Light", False, arrive="fade", leave="fade", by="letter", values={
        "size": 64.0, "spacing": 26.0, "arrive_time": 1.4}), {}),
    "poster": ("Poster", "Titles", Text("POSTER\nTITLE", "Impact", False, arrive="zoom", by="line", values={
        "size": 190.0, "line": 82.0, "color": _c("f4e9cd")}), {}),
    "news": ("Breaking news", "Titles", Text("BREAKING NEWS", "Arial Black", False, arrive="slide", leave="fade", by="all", values=_box(
        "c4161c", size=76.0, box_radius=0.0)), {"y": 0.3}),
    "chapter": ("Chapter", "Titles", Text("Chapter one\nThe beginning", "Constantia", False, arrive="fade", leave="fade", by="line", values={
        "size": 92.0, "line": 112.0, "color": _c("f1e4c8")}), {}),
    "end": ("The end", "Titles", Text("The End", "Palatino Linotype", False, True, arrive="fade", leave="fade", by="all", values={
        "size": 170.0, "arrive_time": 1.5, "leave_time": 1.2}), {}),
    "countdown": ("Big number", "Titles", Text("3", "Bahnschrift", arrive="zoom", leave="fade", by="all", values={
        "size": 420.0, "arrive_time": 0.3, "leave_time": 0.3}), {}),
    "subtitle_big": ("Title with a line below", "Titles", Text("Main title\nsmall words below", "Segoe UI Semibold", False, arrive="rise",
                                                           leave="fade", by="line", values={"size": 88.0, "line": 96.0}), {}),
    # --- bold
    "pop_yellow": ("Yellow pop", "Bold", Text("WOW!", "Arial Black", False, arrive="pop", by="letter", values={
        "size": 180.0, "color": _c("ffe11a"), "stroke": 14.0}), {}),
    "comic": ("Comic", "Bold", Text("KAPOW!", "Impact", False, True, arrive="pop", by="all", values=_fade(
        "fff04a", "ff5a1f", 190.0, stroke=12.0, shadow=100.0, shadow_blur=0.0, shadow_distance=14.0)), {}),
    "block": ("Red block", "Bold", Text("LOUD TITLE", "Arial Black", False, arrive="drop", by="word", values=_box("ff2f3d", size=110.0, box_radius=0.0)), {}),
    "retro_print": ("Retro print", "Bold", Text("Retro print", "Arial Black", False, arrive="rise", by="word", values=_solid("ffd9a0", "d1495b", 120.0)), {}),
    "blue_print": ("Blue shadow", "Bold", Text("Cool blue", "Arial Black", False, arrive="pop", by="word", values=_solid("ffffff", "2463eb", 130.0, 10.0)), {}),
    "gold": ("Gold", "Bold", Text("GOLDEN", "Georgia", True, arrive="fade", by="letter", values=_fade(
        "fff3b0", "b8791f", 160.0, shadow=70.0, shadow_blur=10.0)), {}),
    "silver": ("Silver", "Bold", Text("SILVER", "Georgia", True, arrive="fade", by="letter", values=_fade(
        "ffffff", "7f8a99", 160.0, shadow=70.0, shadow_blur=10.0)), {}),
    "fire": ("Fire", "Bold", Text("ON FIRE", "Impact", False, arrive="rise", by="letter", values=_fade(
        "fff16b", "f0300f", 180.0, shadow=90.0, shadow_color=_c("ff5a00"), shadow_distance=0.0, shadow_blur=30.0)), {}),
    "ice": ("Ice", "Bold", Text("ICE COLD", "Arial Black", False, arrive="fade", by="letter", values=_fade(
        "ffffff", "4fc3f7", 140.0, stroke=6.0, stroke_color=_c("0b3c5d"))), {}),
    "sunset": ("Sunset", "Bold", Text("Sunset", "Segoe UI Black", False, arrive="rise", by="letter", values=_fade("ff8a5c", "8b3dff", 170.0)), {}),
    "candy": ("Candy", "Bold", Text("Candy", "Segoe UI Black", False, arrive="bounce", by="letter", values=_fade(
        "ff8fd2", "ff3d8b", 170.0, stroke=12.0, stroke_color=_c("ffffff"))), {}),
    "lime": ("Lime sticker", "Bold", Text("Fresh!", "Segoe UI Black", False, True, arrive="pop", by="all", values={
        "size": 150.0, "color": _c("c6ff3d"), "stroke": 16.0, "stroke_color": _c("1c3d12")}), {}),
    "hollow": ("Thick outline", "Bold", Text("OUTLINE", "Arial Black", False, arrive="fade", by="letter", values={
        "size": 150.0, "color": _c("111111"), "stroke": 7.0, "stroke_color": _c("ffffff")}), {}),
    # --- neon and glow
    "neon_pink": ("Pink neon", "Neon and glow", Text("neon lights", "Segoe Script", True, arrive="flicker", by="word", values=_neon("ff2d95")), {}),
    "neon_blue": ("Blue neon", "Neon and glow", Text("OPEN 24/7", "Bahnschrift", True, arrive="flicker", by="word", values=_neon("1e90ff", 140.0)), {}),
    "neon_green": ("Green neon", "Neon and glow", Text("GAME ON", "Bahnschrift", True, arrive="flicker", by="letter", values=_neon("26f07a", 140.0)), {}),
    "neon_orange": ("Orange neon", "Neon and glow", Text("Late night", "Segoe Print", True, arrive="flicker", by="word", values=_neon("ff7a1a")), {}),
    "glow": ("Soft glow", "Neon and glow", Text("Soft glow", "Segoe UI Semibold", False, arrive="fade", by="letter", values={
        "size": 130.0, "shadow": 100.0, "shadow_color": _c("ffffff"), "shadow_distance": 0.0, "shadow_blur": 40.0}), {}),
    "arcade": ("Arcade", "Neon and glow", Text("PLAYER ONE", "Consolas", True, arrive="type", by="letter", values=_fade(
        "00f0ff", "ff2bd6", 110.0, shadow=90.0, shadow_color=_c("7a1cff"), shadow_distance=0.0, shadow_blur=26.0)), {}),
    # --- elegant
    "wedding": ("Invitation", "Elegant", Text("Anna & Tom", "Gabriola", False, arrive="fade", leave="fade", by="letter", values={
        "size": 190.0, "color": _c("fff4e0"), "arrive_time": 1.5}), {}),
    "serif": ("Magazine", "Elegant", Text("MAGAZINE", "Georgia", False, arrive="rise", by="letter", values={"size": 150.0, "spacing": 12.0}), {}),
    "fine": ("Fine italics", "Elegant", Text("a quiet moment", "Georgia", False, True, arrive="fade", leave="fade", by="word", values={"size": 96.0}), {}),
    "champagne": ("Champagne", "Elegant", Text("Champagne", "Palatino Linotype", False, True, arrive="fade", by="letter", values=_fade("fff6dd", "d8b26a", 150.0)), {}),
    "recipe": ("Recipe", "Elegant", Text("Lemon cake\nserves eight", "Candara", False, arrive="rise", by="line", values=_box(
        "fbf3e4", "4a3526", 70.0, box_margin=34.0, box_radius=6.0)), {}),
    # --- handwritten
    "marker": ("Marker", "Handwritten", Text("written by hand", "Segoe Print", True, arrive="type", by="letter", values={"size": 100.0, "arrive_time": 1.2}), {}),
    "ink": ("Ink", "Handwritten", Text("Dear diary", "Ink Free", True, arrive="type", by="letter", values={
        "size": 150.0, "color": _c("fdfdfd"), "arrive_time": 1.0}), {}),
    "note": ("Sticky note", "Handwritten", Text("don't forget!", "Ink Free", True, arrive="swing", by="all", values=_box(
        "ffe66d", "3b3320", 96.0, box_margin=40.0, box_radius=3.0)), {}),
    "chalk": ("Chalk", "Handwritten", Text("Lesson one", "Segoe Print", False, arrive="type", by="letter", values={
        "size": 110.0, "color": _c("eaf2ea"), "shadow": 40.0, "shadow_color": _c("ffffff"), "shadow_distance": 0.0, "shadow_blur": 6.0}), {}),
    "kids": ("Playful", "Handwritten", Text("Yay, holidays!", "Comic Sans MS", True, arrive="bounce", by="letter", values=_solid(
        "ffffff", "ff6f61", 110.0, 7.0)), {}),
    # --- social
    "follow": ("Follow button", "Social", Text("Follow for more", "Segoe UI Semibold", False, arrive="pop", leave="fade", by="all", values=_box(
        "fe2c55", size=58.0, box_margin=28.0, box_radius=60.0)), {"y": 0.3}),
    "subscribe": ("Subscribe button", "Social", Text("SUBSCRIBE", "Segoe UI Black", False, arrive="pop", leave="fade", by="all", values=_box(
        "e50914", size=62.0, box_margin=28.0, box_radius=12.0)), {"y": 0.3}),
    "question": ("Question", "Social", Text("Did you know?", "Segoe UI Black", False, arrive="pop", leave="fade", by="word", values=_box(
        "ffffff", "111111", 78.0, box_margin=30.0, box_radius=30.0)), {"y": -0.28}),
    "reply": ("Comment reply", "Social", Text("Reply to a comment:\nhow did you do that?", "Segoe UI Semibold", False, align="left", arrive="pop",
                                              leave="fade", by="all", values=_box("ffffff", "161823", 46.0, box_margin=30.0, box_radius=26.0)),
              {"x": -0.42, "y": -0.3}),
    "price": ("Price tag", "Social", Text("ONLY 19.99", "Arial Black", False, arrive="bounce", leave="fade", by="all", values=_box(
        "ffd60a", "101010", 80.0, box_radius=14.0)), {"y": 0.28}),
    "sale": ("Sale", "Social", Text("SALE -50%", "Impact", False, arrive="zoom", by="word", values={
        "size": 190.0, "color": _c("ffffff"), "stroke": 12.0, "stroke_color": _c("e11d48")}), {}),
    "hashtag": ("Hashtag", "Social", Text("#throwback", "Segoe UI Semibold", False, arrive="slide", leave="fade", by="letter", values={
        "size": 76.0, "color": _c("6ee7ff"), "shadow": 70.0}), {"y": 0.34}),
    # --- names and places
    "name_clean": ("Clean name", "Names and places", Text("Full name\nJob, company", "Segoe UI Semibold", False, align="left", arrive="slide",
                                                           leave="fade", by="line", values={"size": 52.0, "shadow": 80.0, "shadow_blur": 14.0}),
                   {"x": -0.45, "y": 0.33}),
    "name_bar": ("Yellow name bar", "Names and places", Text("Full name", "Arial Black", False, align="left", arrive="slide", leave="fade", by="all",
                                                             values=_box("ffc400", "101010", 54.0, box_radius=0.0)), {"x": -0.45, "y": 0.35}),
    "location": ("Place", "Names and places", Text("Lisbon, Portugal", "Bahnschrift", False, align="left", arrive="fade", leave="fade", by="letter", values={
        "size": 60.0, "spacing": 5.0, "shadow": 80.0}), {"x": -0.45, "y": -0.36}),
    "date": ("Date and time", "Names and places", Text("12 JUN 2026  18:42", "Consolas", True, align="left", arrive="type", by="letter", values={
        "size": 48.0, "color": _c("ffb347"), "shadow": 70.0, "shadow_color": _c("ff6a00"), "shadow_distance": 0.0, "shadow_blur": 8.0}),
             {"x": -0.45, "y": 0.4}),
    "credits": ("Credits", "Names and places", Text("Directed by\nYour Name\n\nMusic by\nSomeone Else", "Segoe UI", False, arrive="rise", leave="fade", by="line",
                                                    values={"size": 58.0, "line": 112.0, "arrive_time": 1.6}), {}),
    # --- captions
    "caption_bold": ("Bold yellow", "Captions", Text("A caption for speech", "Arial Black", False, values={
        "size": 64.0, "color": _c("ffe11a"), "stroke": 7.0, "wrap": 75.0}), {"y": 0.3}),
    "caption_glow": ("Glowing", "Captions", Text("A caption for speech", "Segoe UI Black", False, values={
        "size": 62.0, "shadow": 100.0, "shadow_color": _c("3b82f6"), "shadow_distance": 0.0, "shadow_blur": 22.0, "wrap": 75.0}), {"y": 0.3}),
    "caption_white": ("White box", "Captions", Text("A caption for speech", "Segoe UI Semibold", False, values=_box(
        "ffffff", "111111", 50.0, box_margin=16.0, box_radius=10.0)), {"y": 0.36}),
    "caption_pop": ("Spoken word in green", "Captions", Text("Each word lights up", "Segoe UI Black", False, spoken="color", values={
        "size": 74.0, "stroke": 8.0, "wrap": 70.0, "word_color": _c("39ff6a")}), {"y": 0.25}),
    "caption_pink": ("Spoken word on pink", "Captions", Text("Each word gets a box", "Segoe UI Black", False, spoken="box", values={
        "size": 68.0, "wrap": 70.0, "word_color": _c("ff2f7e"), "shadow": 80.0}), {"y": 0.25}),
    "caption_lower": ("Quiet", "Captions", Text("a caption for speech", "Segoe UI", False, values={
        "size": 44.0, "shadow": 90.0, "shadow_blur": 6.0, "shadow_distance": 2.0}), {"y": 0.4}),
}
