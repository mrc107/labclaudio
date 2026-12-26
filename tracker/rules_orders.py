"""Python port of the PURE rules of trackClaudio/orders.js (O.planOrders, O.parseSubject, O.releaseKey).

Same behaviour as the JavaScript, quirks included (see tests/fixtures/README.md of trackClaudio); proven equal by
tracker/tests/test_rules_fixtures.py, which replays the shared JSON fixtures. Standard library only.

Known quirk, copied on purpose: plan_orders (like the JS) writes 'ordered' into the `values` list of an existing row it
matched, in memory, so that a second mail for the same release in one run sees the new status. The caller's list changes.

JavaScript vs Python, handled here (so the next reader does not have to rediscover it):
  - \\s, \\S, trim(): JS whitespace is not Python's (JS has U+FEFF, Python has U+001C-1F): _WS / js_trim below.
  - \\w \\d \\b and /i are ASCII-only in JS (no /u flag): every pattern is compiled with re.ASCII.
  - `$` and `^` (no /m) mean "end / start of the whole string": \\Z here. `/^...$/gm` has \\r, U+2028, U+2029 as line ends.
  - `.length` and {0,150} count UTF-16 units: _u16 / js_len where it matters.
  - truthiness: [] and {} are truthy in JS, falsy in Python: js_truthy. `undefined` (absent in JSON) is the UNDEF sentinel.
  - String(x): js_str (None -> 'null', UNDEF -> 'undefined'). Plain-object lookups hit Object.prototype names (_lookup).
"""
import re
import urllib.parse

__all__ = ["FUNCS", "COLS", "releaseKey", "parseSubject", "planOrders"]


# ============================ JavaScript semantics helpers ============================

class _Undef(object):
    """JavaScript `undefined`: an absent key / missing argument. Never appears in the (JSON) result: see clean()."""
    _inst = None

    def __new__(cls):
        if cls._inst is None:
            cls._inst = super(_Undef, cls).__new__(cls)
        return cls._inst

    def __repr__(self):
        return "UNDEF"

    def __bool__(self):
        return False


UNDEF = _Undef()

# JS \s / trim(): TAB VT FF SP NBSP ZWNBSP + category Zs + LF CR LS PS
_WS_CLASS = "\\t\\n\\v\\f\\r \\u00a0\\u1680\\u2000-\\u200a\\u2028\\u2029\\u202f\\u205f\\u3000\\ufeff"
_WS_CHARS = "\t\n\v\f\r \u00a0\u1680" + "".join(chr(c) for c in range(0x2000, 0x200B)) + "\u2028\u2029\u202f\u205f\u3000\ufeff"
S = "[" + _WS_CLASS + "]"        # JS \s
NS = "[^" + _WS_CLASS + "]"      # JS \S
_FLAGS = re.ASCII
_FLAGS_I = re.ASCII | re.IGNORECASE


def rx(pattern, ci=False):
    return re.compile(pattern, _FLAGS_I if ci else _FLAGS)


# the property names every plain JS object answers to (seen[name], processed[name] are truthy without being set)
_OBJ_PROTO = frozenset(["constructor", "__proto__", "hasOwnProperty", "isPrototypeOf", "propertyIsEnumerable", "toString",
                        "toLocaleString", "valueOf", "__defineGetter__", "__defineSetter__", "__lookupGetter__",
                        "__lookupSetter__"])


def js_truthy(v):
    if v is None or v is UNDEF or v is False:
        return False
    if v is True:
        return True
    if isinstance(v, (int, float)):
        return v == v and v != 0
    if isinstance(v, str):
        return v != ""
    return True            # lists and dicts, even empty ones


def js_str(v):
    """String(v)."""
    if v is UNDEF:
        return "undefined"
    if v is None:
        return "null"
    if v is True:
        return "true"
    if v is False:
        return "false"
    if isinstance(v, str):
        return v
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        if v != v:
            return "NaN"
        if v in (float("inf"), float("-inf")):
            return "Infinity" if v > 0 else "-Infinity"
        if v == int(v) and abs(v) < 1e21:
            return str(int(v))
        return repr(v)
    if isinstance(v, list):
        return ",".join("" if (x is None or x is UNDEF) else js_str(x) for x in v)
    return "[object Object]"


def js_str_or_empty(v):
    """String(v || '')."""
    return js_str(v) if js_truthy(v) else ""


def js_trim(s):
    return s.strip(_WS_CHARS)


def js_lower(s):
    return s.lower()


def u16(s):
    """Python str -> str in which every astral character is two surrogate 'characters', like a JS string."""
    return re.sub("[\U00010000-\U0010ffff]", lambda m: "".join(chr(c) for c in _pair(ord(m.group()))), s)


def _pair(cp):
    cp -= 0x10000
    return 0xD800 + (cp >> 10), 0xDC00 + (cp & 0x3FF)


def from_u16(s):
    return s.encode("utf-16-le", "surrogatepass").decode("utf-16-le", "surrogatepass")


def js_len(s):
    """String.prototype.length (UTF-16 code units)."""
    return len(s.encode("utf-16-le", "surrogatepass")) // 2


def lookup(d, key):
    """d[key] on a plain JS object: the value, or a truthy stand-in for an Object.prototype name, or undefined."""
    k = js_str(key)
    if isinstance(d, dict) and k in d:
        return d[k]
    return True if k in _OBJ_PROTO else UNDEF


def at(lst, i):
    """lst[i] on a JS array: undefined when out of range."""
    return lst[i] if 0 <= i < len(lst) else UNDEF


def clean(v):
    """Make a result what JSON.stringify would give: undefined keys vanish, undefined array items and NaN become null."""
    if isinstance(v, dict):
        return dict((k, clean(x)) for k, x in v.items() if x is not UNDEF)
    if isinstance(v, list):
        return [None if x is UNDEF else clean(x) for x in v]
    if isinstance(v, float) and (v != v or v in (float("inf"), float("-inf"))):
        return None                      # JSON.stringify(NaN) and (Infinity) give null
    return v


# ============================ Parse.js helpers: one copy, in parse.py ============================
# These names are kept because rules_backfill.py and the tests import them from here. The behaviour is checked against
# trackClaudio's tests/fixtures/parse by test_parse_fixtures.py (parse.py itself) and test_rules_parse_helpers.py (these names).
from tracker import parse as _parse

ownText = _parse.own_text
cleanUrl = _parse.clean_url
hostOf = _parse.host_of
extractUrls = _parse.extract_urls
normUrl = _parse.norm_url
linkId = _parse.link_id
kindOf = _parse.kind_of
stripMarkup = _parse.strip_markup
contextFor = _parse.context_for
guessCatno = _parse.guess_catno
isOrderText = _parse.is_order_text
shopFor = _parse.shop_for
keepThread = _parse.keep_thread

_WS_RUN = rx(S + "+")                    # used by the orders code below


# The owner's Gmail label scheme (a folder-like prefix such as "shop/") is a SETTING, never source code: this tool ships to other people.
# Empty prefix = the label rules are off (no genre labels, no staging label). configure() is called with the saved setting.
PREFIX = ""


def configure(prefix=""):
    global PREFIX
    PREFIX = prefix or ""


def genresFromLabels(names, nonGenre):
    seen, out = set(), []
    for n in names:
        if not PREFIX or not n.startswith(PREFIX) or n in nonGenre:
            continue
        g = js_lower(js_trim(re.sub(r"^\.", "", re.sub("^" + re.escape(PREFIX) + r"(z_general/)?", "", n, count=1), count=1)))
        # `seen[g]` on a plain object: "constructor" / "__proto__" are already "seen" (truthy), so such a genre is dropped
        if g and g not in seen and g not in _OBJ_PROTO:
            seen.add(g)
            out.append(g)
    return out


# ============================ orders.js ============================

COLS = ["key", "status", "artist", "title", "format", "label", "catno", "genres", "price", "release_date", "expected_arrival",
        "edition", "highlight", "priority", "bandcamp", "soundcloud", "youtube", "clone", "other_links", "discogs", "short_key",
        "promo_date", "promo_link", "order_date", "order_link", "arrived_date", "price_charged", "notes"]
ORDER = ["promo", "wishlist", "ordered", "shipped", "arrived", "paid", "collected"]
_NOT_RELEASE = rx(r"\btotale?\b|\bordin[ei]\b|\bspedizione\b", True)


def ci(name):
    return COLS.index(name)


_COMBINING = re.compile("[\u0300-\u036f]")
_FORMAT_INCH = rx(r"\b(12|7|10)" + S + "*(\"|\u201d|inch)")
_NONALNUM = rx(r"[^a-z0-9]+")
_FORMAT_WORDS = rx(r"\b(lp|ep|vinyl|ltd|2xlp)\b")


def _norm(s):
    import unicodedata
    s = js_lower(js_str_or_empty(s))
    s = unicodedata.normalize("NFD", s)
    s = _COMBINING.sub("", s).replace("\u00f8", "o").replace("\u00e5", "a")
    s = _FORMAT_INCH.sub(" ", s)
    s = _NONALNUM.sub(" ", s)
    s = _FORMAT_WORDS.sub(" ", s)
    return js_trim(_WS_RUN.sub(" ", s))


def releaseKey(artist=UNDEF, title=UNDEF):
    return _norm(artist) + "|" + _norm(title)


_SUBJ_PREFIX = rx("^" + S + r"*((re|fwd?|r|i)" + S + "*:" + S + "*)+", True)
_WHO = rx(r"^([A-Za-z]+)" + S + r"*\[([^\]]*)\]" + S + r"*-" + S + r"*\[([^\]]*)\]")
_SUBJ_SPLIT = rx(S + "+[-\u2013\u2014|]" + S + "+")
_SHOP_SUFFIX = rx(r"^[\w.-]+\.(nl|com|de|co\.uk|uk|fr|it|net)\Z|^bandcamp\Z", True)


def parseSubject(subject=UNDEF):
    """"Artist - Title", "Label - Artist - Title", "... - CLONE.NL", "Fwd: ANNA[Artist]-[Title]", "Re: SW37"."""
    s = _SUBJ_PREFIX.sub("", js_str_or_empty(subject), count=1)
    s = js_trim(_WS_RUN.sub(" ", s))
    tail, c = {}, re.match(r"^(.*?)\s*\|\|\s*([^|]*)\Z", s)         # our own order subject: "Artist - Title // Label || Cat#"
    if c:
        s = js_trim(c.group(1))
        if js_trim(c.group(2)):
            tail["catno"] = js_trim(c.group(2))
    lab = rx("^(.*?)" + S + "+//" + S + "+(.+)\\Z").match(s)             # "OUT NOW // Artist - Title" is a shop's, not ours
    dash = rx(" [-\u2013\u2014] ")
    if lab and (c or (dash.search(lab.group(1)) and not dash.search(lab.group(2)))):
        s, tail["label"] = js_trim(lab.group(1)), js_trim(lab.group(2))
    who = _WHO.match(s)
    if who:
        return {"artist": js_trim(who.group(2)), "title": js_trim(who.group(3)), "forWhom": who.group(1).upper(), **tail}
    parts = [p for p in (js_trim(x) for x in _SUBJ_SPLIT.split(s)) if p]
    if len(parts) > 1 and _SHOP_SUFFIX.search(parts[-1]):
        parts.pop()
    if len(parts) >= 2:
        return {"artist": parts[-2], "title": parts[-1], "forWhom": "", **tail}
    return {"artist": "", "title": parts[0] if parts else "", "forWhom": "", **tail}


def _link_column(u):
    h = hostOf(u)
    if re.search(r"bandcamp\.com\Z", h):
        return "bandcamp"
    if re.search(r"soundcloud\.com\Z", h):
        return "soundcloud"
    if re.search(r"(youtube\.com|youtu\.be)\Z", h):
        return "youtube"
    if re.search(r"clone\.nl\Z", h):
        return "clone"
    if re.search(r"discogs\.com\Z", h) and "/release/" in u:
        return "discogs"
    return "other_links"


_AS_TEXT = rx(r"^(\d+|[=+\-@][^\n\r\u2028\u2029]*)\Z")


def _as_text(v):
    v = js_str_or_empty(v)
    return "'" + v if _AS_TEXT.search(v) else v         # "004", "+44": not a number/formula


def _discogs_search(catno, artist, title):
    q = catno if js_truthy(catno) else js_trim(artist + " " + title)
    return ("https://www.discogs.com/search/?type=release&q="
            + urllib.parse.quote(q, safe="-_.!~*'()").replace("%20", "+"))   # encodeURIComponent


def _new_row(m, sub, own):
    r = ["" for _ in COLS]
    urls = extractUrls(own)
    subject = m.get("subject", UNDEF)
    r[ci("key")] = releaseKey(sub["artist"], sub["title"])
    r[ci("status")] = "ordered"
    r[ci("artist")] = _as_text(sub["artist"])
    r[ci("title")] = _as_text(sub["title"])
    r[ci("catno")] = _as_text(sub["catno"]) if sub.get("catno") else guessCatno([sub["title"], subject] + urls)
    if sub.get("label"):
        r[ci("label")] = _as_text(sub["label"])
    for u in urls:
        c = ci(_link_column(u))
        r[c] = r[c] + " " + u if r[c] else u
    if not r[ci("discogs")]:
        r[ci("discogs")] = _discogs_search(r[ci("catno")], sub["artist"], sub["title"])
    r[ci("short_key")] = " ".join(_WS_RUN.split(js_str(sub["title"] or sub["artist"]).upper())[:2])
    r[ci("order_date")] = m.get("date", UNDEF)
    r[ci("order_link")] = "https://mail.google.com/mail/u/0/#all/" + js_str(m.get("id", UNDEF))
    r[ci("notes")] = ('added automatically from your email (subject: "' + js_trim(js_str(subject)) + '"); '
                      + ("check artist/title" if sub["artist"]
                         else 'no "Artist - Title" in the subject: fill them in from the promo or link')
                      + ("; for " + sub["forWhom"] if sub["forWhom"] else ""))
    return r


def planOrders(existing, mails, processed):
    """existing: [{row, values}] (Releases rows, sheet row numbers); mails: [{id, subject, body, date}] oldest first;
    processed: {messageId: 1}. -> {appends: [row values], updates: [{row, col, value}], processed: [ids to log],
    kind: {id: 'order'|'skip'}}. Writes 'ordered' into the `values` of matched existing rows (see module doc)."""
    out = {"appends": [], "updates": [], "processed": [], "kind": {}}
    by_key, by_title = {}, {}
    for e in existing:
        k = js_str_or_empty(at(e["values"], 0))
        by_key[k] = e
        parts = k.split("|")
        t = parts[1] if len(parts) > 1 else ""
        if js_len(t) >= 5:
            by_title.setdefault(t, []).append(e)
    for m in mails:
        mid = m.get("id", UNDEF)
        if js_truthy(lookup(processed, mid)):
            continue
        own = ownText(m.get("body", UNDEF))
        if not isOrderText(own):
            out["processed"].append(mid)
            out["kind"][js_str(mid)] = "skip"
            continue
        subject = m.get("subject", UNDEF)
        sub = parseSubject(subject)
        # Not a release subject (a totale/ordini thread, empty): leave it unlogged for the daily cloud run / skill.
        if not sub["title"] or _NOT_RELEASE.search(sub["artist"] + " " + sub["title"] if sub.get("label") or sub.get("catno") else js_str(subject)):
            continue
        key = releaseKey(sub["artist"], sub["title"])
        t = key.split("|")[1]
        hit = by_key.get(key)
        if hit is None:
            same_title = by_title.get(t)
            hit = same_title[0] if same_title is not None and len(same_title) == 1 else None
        if hit is None:
            out["processed"].append(mid)
            out["kind"][js_str(mid)] = "order"
            r = _new_row(m, sub, own)
            out["appends"].append(r)
            by_key[key] = {"row": None, "values": r}            # a second mail for the same release this run: no 2nd row
            continue
        v = hit["values"]
        now = js_trim(js_lower(js_str_or_empty(at(v, 1))))
        idx = ORDER.index(now) if now in ORDER else -1
        if idx < 0 and now:
            continue                                            # "removed" or unknown: unlogged, a human/skill decides
        out["processed"].append(mid)
        out["kind"][js_str(mid)] = "order"
        row = hit.get("row", UNDEF)
        if row is None or idx >= ORDER.index("ordered"):
            continue
        out["updates"].append({"row": row, "col": 2, "value": "ordered"})
        if not js_truthy(at(v, ci("order_date"))):
            out["updates"].append({"row": row, "col": ci("order_date") + 1, "value": m.get("date", UNDEF)})
        if not js_truthy(at(v, ci("order_link"))):
            out["updates"].append({"row": row, "col": ci("order_link") + 1,
                                   "value": "https://mail.google.com/mail/u/0/#all/" + js_str(mid)})
        while len(v) < 2:
            v.append(None)                                      # a JS array grows (holes) when v[1] is set
        v[1] = "ordered"
    return clean(out)


FUNCS = {
    "releaseKey": lambda *a: clean(releaseKey(*a)),
    "parseSubject": lambda *a: clean(parseSubject(*a)),
    "planOrders": planOrders,
}
