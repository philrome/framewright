"""Free music, sound effects and photos from Openverse, a search service for openly licensed work run by WordPress.org, and more photos
and videos from Wikimedia Commons.

Only work that may be used in any video, also a paid one, and changed are asked for: public domain, CC0, and CC BY,
which asks for the maker to be named. Nothing about the user is sent besides the words searched for.
"""
import html
import json
import os
import re
import urllib.error
import time
import urllib.parse
import urllib.request
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

API = "https://api.openverse.org/v1/audio/"
PHOTOS = "https://api.openverse.org/v1/images/"
COMMONS = "https://commons.wikimedia.org/w/api.php"
LICENCES = {"cc0": "Free to use", "pdm": "Free to use", "by": "Free to use, name the maker"}
KINDS = {"music": {"category": "music"}, "sound": {"source": "freesound"}, "photo": {"source": "wordpress", "size": "large"}}
# Most other photos that Openverse knows are offered there as small copies, or without a preview. So the rest is asked from Wikimedia itself.
COMMONS_KINDS = {"photos": "bitmap", "video": "video"}
SCHEMES = ("https",)
EXTENSIONS = {"mp3", "ogg", "oga", "wav", "flac", "m4a", "opus", "aac", "aiff"}
PICTURES = {"jpg", "jpeg", "png"}
VIDEOS = {"webm", "mp4", "mov", "mpg", "mpeg"}
PAGE = 20
TIMEOUT = 20  # seconds
WAIT = 3  # seconds before asking again
MOST = 300_000_000  # bytes
BLOCK = 1 << 16


class OnlineError(Exception):
    pass


@dataclass(frozen=True)
class Found:
    id: str
    title: str
    creator: str
    url: str
    seconds: float
    licence: str  # a key of LICENCES
    credit: str  # what to write to name the maker
    extension: str = "mp3"
    thumb: str = ""  # address of a small picture
    width: int = 0
    height: int = 0


class _Redirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _check(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _check(url: str):
    if urllib.parse.urlsplit(url).scheme not in SCHEMES:
        raise OnlineError("the address is not a safe one")


def open_address(url: str):
    _check(url)
    request = urllib.request.Request(url, headers={"User-Agent": "Framewright (video editor)"})
    try:
        return urllib.request.build_opener(_Redirects).open(request, timeout=TIMEOUT)
    except urllib.error.HTTPError as e:
        raise OnlineError("there were too many searches. Wait a minute, then try again" if e.code == 429 else
                          "it is no longer there" if e.code in (404, 410) else f"the server answered with error {e.code}") from e
    except OSError as e:  # URLError is one as well
        raise OnlineError("there is no connection. Check the internet and try again") from e


def _text(value, most: int) -> str:
    """Text from outside, on one line."""
    return " ".join(str(value or "").split())[:most]


def _found(r: dict, photo: bool) -> Found | None:
    url, licence = r.get("url"), r.get("license")
    if not isinstance(url, str) or urllib.parse.urlsplit(url).scheme not in SCHEMES or licence not in LICENCES:
        return None
    kind = str(r.get("filetype") or "").lower()
    if photo:
        kind = urllib.parse.urlsplit(url).path.rpartition(".")[2].lower()
        if kind not in PICTURES:
            return None
    credit = _text(r.get("attribution"), 500)
    if page := _text(r.get("foreign_landing_url"), 300):
        credit = f"{credit} Found at {page}"
    return Found(_text(r.get("id"), 60), _text(r.get("title"), 200).removeprefix("File:") or "Untitled", _text(r.get("creator"), 100) or "Unknown", url,
                 float(r.get("duration") or 0) / 1000, licence, credit, kind if kind in EXTENSIONS | PICTURES else "mp3",
                 str(r.get("thumbnail") or ""), int(r.get("width") or 0), int(r.get("height") or 0))


def _licence(name: str) -> str | None:
    """A key of LICENCES for what Wikimedia calls it. Those that ask for the whole video to be shared alike are left out."""
    name = name.lower()
    return "cc0" if name.startswith("cc0") else "pdm" if name == "public domain" or name.startswith("pd") else \
        "by" if re.fullmatch(r"cc by \d\.\d( [a-z]{2,3})?", name) else None


def _found_on_commons(page: dict, kind: str) -> Found | None:
    v = page["videoinfo"][0]
    about = {n: html.unescape(re.sub("<[^>]*>", " ", str(x.get("value", "")))) for n, x in v["extmetadata"].items()}
    licence = _licence(about.get("LicenseShortName", "").strip())
    name, _, extension = page["title"].removeprefix("File:").rpartition(".")
    url, width, height, seconds = v["url"], int(v["width"]), int(v["height"]), float(v.get("duration") or 0)
    size, extension, video = int(v["size"]), extension.lower(), kind == "video"
    if not video and extension not in PICTURES:
        return None
    if video and (min(width, height) > 1080 or size > 60_000_000 or extension not in VIDEOS):  # they keep lighter copies
        copies = [c for c in v.get("derivatives", ()) if str(c.get("transcodekey", "")).startswith(("1080p", "720p")) and c["transcodekey"].endswith(".webm")]
        if not copies:
            return None
        best = max(copies, key=lambda c: c["height"])
        url, extension, size = best["src"], "webm", int(best.get("bandwidth") or 0) * seconds / 8
        width, height = int(best["width"]), int(best["height"])
    if max(width, height) < (640 if video else 1200):  # it would look blurred
        return None
    if licence is None or video and seconds <= 0 or size > (MOST if video else 60_000_000):
        return None
    url, thumb = (urllib.parse.urlsplit(a)._replace(query="").geturl() for a in (url, str(v.get("thumburl") or "")))
    title, maker, source = _text(name, 200) or "Untitled", _text(about.get("Artist"), 100) or "Unknown", _text(v.get("descriptionurl"), 300)
    terms = "is in the public domain." if licence == "pdm" else \
        f"is licensed under {_text(about['LicenseShortName'], 30)}. {_text(about.get('LicenseUrl'), 200)}"
    return Found(str(page["pageid"]), title, maker, url, seconds, licence, f'"{title}" by {maker} {terms.strip()} Found at {source}', extension,
                 thumb, width, height)


def _search_commons(words: str, kind: str, page: int) -> tuple[list[Found], bool]:
    query = {
        "action": "query", "format": "json", "formatversion": 2, "generator": "search", "gsrnamespace": 6, "gsrlimit": PAGE, "gsroffset": (page - 1) * PAGE,
        "gsrsearch": f"filetype:{COMMONS_KINDS[kind]} haslicense:attribution|unrestricted {words}", "prop": "videoinfo",
        "viprop": "url|size|extmetadata|derivatives", "viurlwidth": 320, "viextmetadatafilter": "LicenseShortName|LicenseUrl|Artist"}
    data = _ask(COMMONS, query)
    if "busy" in str(data.get("error")):  # it often is, for a moment
        time.sleep(WAIT)
        data = _ask(COMMONS, query)
    if "error" in data:
        raise OnlineError("Wikimedia Commons is too busy. Try again in a minute" if "busy" in str(data["error"]) else
                          "Wikimedia Commons could not answer. Try other words")
    with _understood():
        pages = sorted(data.get("query", {}).get("pages", ()), key=lambda p: p["index"])
        found = [_found_on_commons(p, kind) for p in pages if "videoinfo" in p]
        return [f for f in found if f and urllib.parse.urlsplit(f.url).scheme in SCHEMES], "continue" in data


@contextmanager
def _understood():
    try:
        yield
    except (ValueError, KeyError, TypeError, AttributeError, IndexError) as e:
        raise OnlineError("the answer could not be understood. Try again later") from e


def _ask(address: str, query: dict) -> dict:
    with open_address(f"{address}?{urllib.parse.urlencode(query)}") as answer, _understood():
        try:
            return json.loads(answer.read(8_000_000))
        except OSError as e:
            raise OnlineError("the connection was lost. Try again") from e


def small_picture(url: str) -> bytes:
    """The thumbnail of something found."""
    with open_address(url) as answer:
        return answer.read(3_000_000)

def search(words: str, kind: str, page: int = 1) -> tuple[list[Found], bool]:
    """What was found, and whether there is another page of it. `kind` is a key of KINDS or COMMONS_KINDS."""
    if kind in COMMONS_KINDS:
        return _search_commons(words.strip()[:200], kind, page)
    query = {"license": ",".join(LICENCES), "page_size": PAGE, "page": page, **KINDS[kind]}
    if words.strip():
        query["q"] = words.strip()[:200]
    data = _ask(PHOTOS if kind == "photo" else API, query)
    with _understood():
        return [f for r in data["results"] if (f := _found(r, kind == "photo"))], page < data["page_count"]


class Stream:
    """A sound to be decoded while it arrives. It has only `read`, so a decoder does not try to jump to its end."""

    def __init__(self, url: str):
        self.answer = open_address(url)

    def read(self, count: int = -1) -> bytes:
        return self.answer.read(count)

    def close(self):
        self.answer.close()


def file_name(found: Found) -> str:
    """One that every Windows folder takes, and always the same for the same sound."""
    def clean(text, most):
        return " ".join(re.sub(r'[\\/:*?"<>|\x00-\x1f]', " ", text).split())[:most].strip(" .")
    name = " - ".join(filter(None, (clean(found.title, 80), clean(found.creator, 40)))) or "Found online"
    return f"{name} ({re.sub('[^0-9a-zA-Z]', '', found.id)[:8]}).{found.extension}"


def download(found: Found, folder: Path, cancelled=lambda: False, progress=lambda share: None) -> Path | None:
    """Save a sound, or find it where it was saved before. None if cancelled."""
    target = folder / file_name(found)
    if target.is_file() and target.stat().st_size:
        return target
    part = target.with_name(target.name + ".part")
    try:
        folder.mkdir(parents=True, exist_ok=True)
        with open_address(found.url) as answer, open(part, "wb") as file:
            size, done = int(answer.headers.get("Content-Length") or 0), 0
            while data := answer.read(BLOCK):
                done += len(data)
                if cancelled():
                    return None
                if max(size, done) > MOST:
                    raise OnlineError("it is too large")
                file.write(data)
                progress(done / size if size else 0.0)
            if not done or size and done != size:
                raise OnlineError("the connection was lost. Try again")
        os.replace(part, target)
        return target
    except OSError as e:
        raise OnlineError(f"it could not be saved in {folder}: {e.strerror or 'the connection was lost'}") from e
    finally:
        part.unlink(missing_ok=True)
