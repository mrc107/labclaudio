"""Previews that need a look at the web. Pure helpers: the caller passes the page text or a Discogs function in, nothing here opens a connection.

1. shop_clips(): several small shops (kma60.com, smallblackdots.net, ...) run the same software. Its page lists the tracks as data and the
   clip of a track is https://<shop>/_audio/<release number>/<position>. The browser plays it; a plain download is refused, so nothing is probed here.
2. discogs_link() / best_match(): the record a Discogs link names, or the one a shop title most probably means (a guess, shown as such).
"""
import json
import re
import unicodedata
from urllib.parse import quote, urlsplit

MAX_TRACKS = 40
_RELEASE_PATH = re.compile(r"/release/(\d{8,12})(?:/|$)")
_PUSH = re.compile(r'self\.__next_f\.push\(\[1,("(?:[^"\\]|\\.)*")\]\)')
_DISCOGS_PATH = re.compile(r"^/(?:[a-z]{2}(?:-[a-z]{2})?/)?(?:[^/]+/)?(release|master)/(\d{1,12})(?:\D|$)", re.I)
_FILLER = {"edit", "edits", "ep", "lp", "vol", "volume", "the", "and", "a", "12", "7"}


def shop_release(url):
    """(origin, release number) when the address looks like that shop software, else None."""
    u = urlsplit(url)
    m = _RELEASE_PATH.match(u.path)
    return (f"https://{u.hostname}", m.group(1)) if m and u.scheme == "https" and u.hostname else None


def shop_clips(html, origin, rid):
    """[{"title", "mp3"}] of the release `rid`, in track order; [] when the page has another shape."""
    try:
        text = "".join(json.loads(x) for x in _PUSH.findall(html or ""))
    except ValueError:
        return []
    at = re.search(r'"release":\{(?:"_id":"[^"]*",)?"id":"' + re.escape(rid) + '"', text)
    if not at:
        return []
    dec, tracks = json.JSONDecoder(), []
    first = text.rfind('"track":{', 0, at.start())              # the first row's own track: the list below only refers to it
    lst = text.find('"tracklist":[', at.start())
    try:
        one = dec.raw_decode(text, first + len('"track":'))[0] if first >= 0 else None
        for t in dec.raw_decode(text, lst + len('"tracklist":'))[0] if lst >= 0 else []:
            tracks.append(t if isinstance(t, dict) else one)
    except ValueError:
        return []
    out, seen = [], set()
    for t in [x for x in tracks if isinstance(x, dict)]:
        pos = str(t.get("position") or "").strip()
        if not t.get("hasSnippet") or not pos or pos in seen:
            continue
        seen.add(pos)
        out.append({"title": f"{pos} {str(t.get('title') or '').strip()}".strip(), "mp3": f"{origin}/_audio/{rid}/{quote(pos, safe='')}"})
    return out[:MAX_TRACKS]


def discogs_link(url):
    """("release" | "master", id) for an address on discogs.com, else None."""
    u = urlsplit(url)
    if not re.fullmatch(r"(?:www\.)?discogs\.com", u.hostname or "", re.I):
        return None
    m = _DISCOGS_PATH.match(u.path)
    return (m.group(1).lower(), m.group(2)) if m else None


def _words(s):
    s = unicodedata.normalize("NFD", str(s or "")).lower()
    s = "".join(c for c in s if not unicodedata.combining(c))
    return [w for w in re.sub(r"[^a-z0-9]+", " ", s).split() if w not in _FILLER]


def split_title(title):
    """(artist, title) of a shop's page title, repeated and filler words left out; artist is "" when there is no " - ": "ARTIST - Title EP - LABEL at Some Shop" or "Artist - Title | Label (CAT)" -> ("ARTIST", "Title")."""
    t = re.split(r"\s+\|\s+", str(title or ""))[0]
    shop = re.search(r"\s+at\s+[^-]*\bRecords$", t)
    parts = re.split(r"\s+-\s+", t[:shop.start()] if shop else t)
    if shop and len(parts) >= 3:
        parts = parts[:-1]                                      # that shop ends its titles with the label
    return (_query(parts[0]), _query(" ".join(parts[1:]))) if len(parts) > 1 else ("", _query(parts[0]))


def _query(text):
    out, seen = [], set()
    for w in text.split():
        k = re.sub(r"[^a-z0-9]", "", w.lower())
        if k and k not in _FILLER and k not in seen:
            seen.add(k)
            out.append(w)
    return " ".join(out)


def best_match(artist, title, catno, results):
    """The one Discogs search result that fits, or None. Vinyl only. Several pressings of the same record count as one; two different
    records mean "not sure", and then nothing is shown."""
    vinyl = [r for r in results or [] if isinstance(r, dict) and "Vinyl" in (r.get("format") or [])]
    cat = re.sub(r"[^a-z0-9]", "", str(catno or "").lower())
    hits = [r for r in vinyl if cat and re.sub(r"[^a-z0-9]", "", str(r.get("catno") or "").lower()) == cat]
    if len(hits) != 1:
        a, t = set(_words(artist)), set(_words(title))
        want = a | t
        if len(want) < 2:
            return None
        have = [(r, set(_words(r.get("title")))) for r in vinyl]
        hits = [r for r, w in have if len(want & w) / len(want) >= 0.75]
        if not hits and len(t) >= 2:                            # names are written in many ways: the whole title and part of the artist will do
            hits = [r for r, w in have if t <= w and a & w]
    return hits[0] if hits and len({tuple(_words(r.get("title"))) for r in hits}) == 1 else None


def playlist(ids):
    """One YouTube player for up to 10 videos, or ""."""
    ids = list(dict.fromkeys(i for i in ids if re.fullmatch(r"[\w-]{11}", str(i or ""))))[:10]
    return "https://www.youtube.com/embed/" + ids[0] + ("?playlist=" + ",".join(ids[1:]) if len(ids) > 1 else "") if ids else ""


def _count(n):
    return n if isinstance(n, int) and 0 < n <= 60 else 0


def sources(clips, guess=None):
    """Bandcamp and YouTube players from {"bandcamp": embed address, "videos": [{"id"}]}; `guess` marks them as not certain."""
    maybe = " (maybe)" if guess else ""
    out, bc = [], str((clips or {}).get("bandcamp") or "")
    yt = playlist([v.get("id") for v in (clips or {}).get("videos") or [] if isinstance(v, dict)])
    if yt:    # YouTube first, Bandcamp beside it. A video found by YouTube search is named as such: its title was matched, not taken from Discogs
        out.append({"src": ("youtube, found by search" if clips.get("found") == "youtube" else "youtube via Discogs") + maybe, "embed": yt})
    if bc.startswith("https://bandcamp.com/EmbeddedPlayer/"):
        out.append(dict({"src": "Bandcamp" + maybe, "embed": bc}, **({"ntracks": _count(clips.get("tracks"))} if _count(clips.get("tracks")) else {})))   # as tall as the tracklist
    return [dict(s, **guess) for s in out] if guess else out
