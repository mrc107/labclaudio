"""YouTube videos for a record that has no Bandcamp album and no videos on Discogs. Standard library only.

Uses the official search (YouTube Data API v3, 100 searches a day, one per record) with the user's own free key, kept in the macOS Keychain.
A video is taken only when its title names the record: the catalogue number, or the artist together with the record's or a track's title.
The key goes in a header, never in an address, so it cannot end up in a log or an error text.
"""
import html, json, os, re, sys, time, unicodedata, urllib.error, urllib.parse, urllib.request
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent.parent))
import demo  # noqa: E402  the demo copy (LABCLAUDIO_DEMO=1) has no key

API = "https://www.googleapis.com/youtube/v3/"
SERVICE, ACCOUNT = "soundClaudio-youtube", "api-key"
KEY_OK = re.compile(r"[A-Za-z0-9_-]{30,100}")
MOST = 12                                     # videos kept per record
NOBODY = {"unknown artist", "various", "various artists", "no artist", "unknown"}


class YouTubeError(Exception):
    """Plain words, never the key. The search did not happen, so "nothing found" must not be remembered."""


def _keychain():
    root = str(Path(__file__).resolve().parents[1])
    if root not in sys.path:
        sys.path.append(root)
    from tracker import keychain
    return keychain.Keychain()


_KEY = {}


def key(chain=None):
    if demo.ON:                             # the demo copy never opens this Mac's Keychain
        return ""
    if "v" in _KEY:
        return _KEY["v"]
    if "PYTEST_CURRENT_TEST" in os.environ or "pytest" in sys.modules:   # tests never use the owner's real key
        return ""
    if time.time() < _KEY.get("retry", 0):   # a locked Keychain or a waiting dialog: not asked again for five minutes
        return ""
    try:
        _KEY["v"] = (chain or _keychain()).get(SERVICE, ACCOUNT) or ""
    except Exception as e:  # noqa: BLE001  a locked Keychain is "no key" for now
        print(f"youtube: key not read ({type(e).__name__})", flush=True)
        _KEY["retry"] = time.time() + 300
        return ""
    return _KEY["v"]


def save_key(k, chain=None):
    (chain or _keychain()).set(SERVICE, ACCOUNT, k)
    _KEY["v"] = k


def _get(what, params, k, opener=None):
    req = urllib.request.Request(API + what + "?" + urllib.parse.urlencode(params), headers={"X-Goog-Api-Key": k, "Accept": "application/json"})
    try:
        if opener is None:
            import arrivals as A
            opener = lambda r: urllib.request.urlopen(r, timeout=20, context=A.CTX)
        with opener(req) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            why = str(json.loads(e.read().decode("utf-8"))["error"]["errors"][0]["reason"])
        except Exception:  # noqa: BLE001
            why = ""
        if e.code == 429 or "quota" in why.lower() or "limit" in why.lower():
            raise YouTubeError("YouTube's daily search limit is used up. It starts again tomorrow.") from None
        if e.code in (400, 401, 403):
            raise YouTubeError("YouTube did not accept the key. Check that YouTube Data API v3 is enabled for it.") from None
        raise YouTubeError(f"YouTube is having trouble (error {e.code}). Try again later.") from None
    except (OSError, ValueError) as e:
        raise YouTubeError(f"YouTube could not be reached ({type(e).__name__}).") from None


def check(k, opener=None):
    """Raises YouTubeError when the key does not work. Does not use up a search."""
    _get("videos", {"part": "id", "id": "jNQXAC9IVRw"}, k, opener)


def words(t):
    t = re.sub(r"\(\d+\)\s*$", "", str(t or "").strip())                    # Discogs' "Redshift (32)"
    t = "".join(c for c in unicodedata.normalize("NFKD", t) if not unicodedata.combining(c)).lower().replace("&", " and ")
    return re.sub(r"[\W_]+", " ", re.sub(r"['’‘`´]", "", t)).strip()


def _facts(d):
    artists = [w for a in d.get("artists") or [] if (w := words(a.get("name"))) and w not in NOBODY]
    cats = []
    for l in d.get("labels") or []:
        c = words(l.get("catno")).replace(" ", "")
        if len(c) >= 5 and re.search(r"[a-z]", c) and re.search(r"\d", c) and c not in cats:
            cats.append(c)
    tracks = [(str(t.get("title") or ""), [w for a in t.get("artists") or [] if (w := words(a.get("name"))) and w not in NOBODY])
              for t in d.get("tracklist") or [] if t.get("type_", "track") == "track"]
    return artists, cats, tracks


def query(d):
    artists, cats, _ = _facts(d)
    names = " ".join(re.sub(r"\s*\(\d+\)$", "", str(a.get("name") or "")) for a in (d.get("artists") or [])[:2] if words(a.get("name")) not in NOBODY)
    title = str(d.get("title") or "")
    cat = str((d.get("labels") or [{}])[0].get("catno") or "") if cats and words(title).replace(" ", "") not in cats else ""
    return " ".join(x for x in (names or (str((d.get("labels") or [{}])[0].get("name") or "") if not artists else ""), title, cat) if x)[:200]


def pick(d, items):
    """The videos that name this record, in track order: [{"id", "title", "duration"}]."""
    artists, cats, tracks = _facts(d)
    has = lambda text, w: bool(w) and f" {w} " in f" {text} "
    title, found = words(d.get("title")), []
    for rank, it in enumerate(items):
        t = words(it["title"])
        cat = any(re.search(r"(?<![a-z0-9])" + " ?".join(c) + r"(?![0-9])", t) for c in cats)      # "KNWN 7.5" is KNWN7.5
        track = next((i for i, (n, _) in enumerate(tracks) if len(words(n)) >= 3 and words(n) != "untitled" and has(t, words(n))), None)
        named = any(has(t, a) for a in artists) or (track is not None and any(has(t, a) for a in tracks[track][1]))
        rest = t
        for a in artists:
            rest = f" {rest} ".replace(f" {a} ", " ", 1).strip()              # a self-titled record needs its name twice
        if cat or (named and (track is not None and has(rest, words(tracks[track][0])) or len(title) >= 3 and has(rest, title))):
            found.append((track if track is not None else len(tracks), rank, {"id": it["id"], "title": it["title"], "duration": 0}))
    return [v for _, _, v in sorted(found, key=lambda x: x[:2])][:MOST]


def find(d, k, opener=None):
    q = query(d)
    if len(words(q)) < 4:
        return []
    got = _get("search", {"part": "snippet", "type": "video", "videoEmbeddable": "true", "maxResults": 25, "q": q}, k, opener)
    if not isinstance(got, dict):
        raise YouTubeError("YouTube answered in a way soundClaudio does not know.")
    items = [{"id": str((i.get("id") or {}).get("videoId") or ""), "title": html.unescape(str((i.get("snippet") or {}).get("title") or ""))} for i in got.get("items") or [] if isinstance(i, dict)]
    return pick(d, [i for i in items if re.fullmatch(r"[\w-]{11}", i["id"])])
