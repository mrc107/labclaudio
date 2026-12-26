"""Python port of the PURE functions of trackClaudio/Parse.js (the `P` object).

Goal: the same output as the JavaScript for the same input. The shared fixtures
(trackClaudio/tests/fixtures/parse/*.json) are replayed by tests/test_parse_fixtures.py.
Quirks of the JS are copied on purpose (see the fixtures README); fixing one means fixing both sides together.

Python stdlib only; written for 3.12 and kept 3.9-compatible.

Where JavaScript and Python differ, and what this file does about it:
  * `\\s`: JS = WhiteSpace + LineTerminator (includes U+FEFF, not U+001C..1F or U+0085); Python's differs.
    -> every `\\s` is written out as the explicit JS set (_W below). `.trim()` -> _trim().
  * `\\d`, `\\w`, `\\b`, ignore-case: ASCII only in JS (no `u` flag) -> every pattern uses re.ASCII.
    Non-ASCII letters in a pattern (a-umlaut etc.) are therefore written as explicit upper/lower alternatives.
  * `$`: JS (no `m` flag) matches only at the very end, Python also before a final "\\n" -> `\\Z`.
  * `^` with the `m` flag: JS also matches after "\\r", U+2028, U+2029 -> _LINE_START lookbehind.
  * `str.replace(re)` without `g` replaces the FIRST match only -> count=1.
  * `.length`, `.slice`, `{0,150}`, `charCodeAt`: JS counts UTF-16 code units, Python code points
    -> _to16()/_from16() where a length matters (ownText, isOrderConfirmation, contextFor, linkId).
  * `String(x || '')` / `String(x)`: see _s() / _jsstr().
  * `toLowerCase()` / `toUpperCase()` -> str.lower() / str.upper() (same Unicode default mapping; only the
    Unicode version could differ for very exotic characters).
  * `a.split(sep)` with a string separator (contextFor): empty separator splits into characters.

Out of scope (need network / Google / not fixtured yet): cartUrl (injected getText), parseBandcamp, ogMeta, findMp3s,
storeSnippets, labeledCatno, parseDeejaySearch, pageInfo, validateSettings, parseShops, mentionsRelease, rankSources,
guessRelease, bandcampMatch, overlap, simplifyQ, sureRelease, parseDate, toEur, orderBody, snippetTitle, slugTitle,
cleanTitle, genresFromLabels, youtubeId/youtubePlaylist, soundcloudWidget, deejaySearchUrl, decodeEntities, escapeHtml.
(Only stripMarkup and cleanUrl, which the fixtured functions need, are ported besides the 13 fixtured ones.)
"""
import re
import struct

# ---------------------------------------------------------------- JS compatibility helpers

# JS \s = WhiteSpace + LineTerminator. As regex class content (usable inside [...] too):
_W = r"\t\n\v\f\r \u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000\ufeff"
_WS = "[" + _W + "]"          # \s
_NWS = "[^" + _W + "]"        # \S
# the same characters as a plain string for str.strip()  (JS String.prototype.trim)
_WCHARS = "\t\n\x0b\x0c\r \u00a0\u1680" + "".join(chr(c) for c in range(0x2000, 0x200B)) + "\u2028\u2029\u202f\u205f\u3000\ufeff"
# JS `^` under the m flag: start of input, or right after \n \r U+2028 U+2029
_LINE_START = "(?<![^\\n\\r\\u2028\\u2029])"

_F = re.ASCII | re.IGNORECASE   # JS /.../i  (no u flag)
_A = re.ASCII                   # JS /.../


def _trim(s):
    return s.strip(_WCHARS)


def _jsstr(v):
    """JavaScript String(v) for the JSON types."""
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
        return str(int(v)) if v == int(v) else repr(v)
    if isinstance(v, (list, tuple)):
        return ",".join("" if x is None else _jsstr(x) for x in v)
    return "[object Object]"


def _truthy(v):
    """JavaScript truthiness (an empty list/dict is truthy in JS)."""
    if v is None or v is False:
        return False
    if isinstance(v, str):
        return v != ""
    if isinstance(v, (int, float)):
        return v == v and v != 0
    return True


def _s(v):
    """JavaScript String(v || '')."""
    return _jsstr(v) if _truthy(v) else ""


def _to16(s):
    """Split astral characters into surrogate pairs so lengths and indexes count UTF-16 units like JS."""
    if all(ord(c) < 0x10000 for c in s):
        return s
    out = []
    for c in s:
        o = ord(c)
        if o >= 0x10000:
            o -= 0x10000
            out.append(chr(0xD800 + (o >> 10)))
            out.append(chr(0xDC00 + (o & 0x3FF)))
        else:
            out.append(c)
    return "".join(out)


def _from16(s):
    """Join surrogate pairs again (lone surrogates are kept as they are)."""
    if not any(0xD800 <= ord(c) <= 0xDFFF for c in s):
        return s
    return s.encode("utf-16-le", "surrogatepass").decode("utf-16-le", "surrogatepass")


def _jslen(s):
    return len(_to16(s))


# ---------------------------------------------------------------- patterns

_IGNORE_HOSTS = re.compile(
    r"(?:^|\.)(?:google\.com|googleusercontent\.com|gstatic\.com|facebook\.com|instagram\.com|twitter\.com|x\.com"
    r"|mailchimp\.com|list-manage\.com|w3\.org)\Z", _F)

_OWN_CUT = re.compile(
    r"(?:^|\n)" + _WS + r"*(?:Il" + _WS + r"+[0-9][\s\S]{0,150}?ha scritto:|On" + _WS + r"+[\s\S]{0,150}?wrote:"
    r"|-{2,}" + _WS + r"*(?:Original|Forwarded) (?:Message|message))", _F)
_QUOTED_LINE = re.compile(_WS + r"*>", _A)
_HTTP = re.compile(r"https?://", _F)
_QUOTE_PREFIX = re.compile(_LINE_START + _WS + r"*>" + _WS + r"?", _A)

_TRAIL_PUNCT = re.compile(r"""[.,;:!?*_)\]'">]+\Z""", _A)
_TRACKING = re.compile(r"([?&])(utm_[a-z]+|fbclid|mc_cid|mc_eid)=[^&#]*", _F)
_TAIL_Q = re.compile(r"[?&]+(#|\Z)", _A)

_HOST = re.compile(r"^https?://([^/?#:]+)", _F)
_GLUED = re.compile("([^" + _W + r"""("'<])(https?://)""", _F)
_URL_IN_TEXT = re.compile("https?://[^" + _W + r"""<>"'\]\)]+""", _F)
_IMAGE_URL = re.compile(r"\.(?:png|jpe?g|gif|webp|svg)(?:\?|\Z)", _F)

_BAD_CAT = re.compile(
    r"^(?:UNTITLED|HYBRID|TR|FROM|ALBUM|TRACK|SIDE|VOL|PART|YEAR|ON|IN|AT|MK|CDJ|RMX|REMIX|TAKE|NO|EGORY|ITEM|TOP|BEST)"
    r"[- ]?[0-9]|^[0-9]*180G\Z|^(?:19|20)[0-9][0-9]\Z", _F)
_CAT_STOP = re.compile(
    r"^(?:LP|EP|MP3|WAV|VINYL|ITEM[0-9]+|LANG|HTTPS?|COM|NL|DE|UK|MK2|SL1200|12|2X12|3X12|2026|2027)\Z", _F)
_CAT_RE = re.compile(r"\b([A-Z]{2,8}[- ]?[0-9]{2,4}[A-Z]?|[0-9][A-Z]{2,6}[0-9]{2,4})\b", _F)
_CAT_URL_HEAD = re.compile(r"https?://[^/]+/", _A)       # no i flag in the JS either

_ORDER_TEXT = re.compile(
    r"\bordin(?:o|ami|o anche)\b|\bprendimene\b|\bne voglio\b|\btienimi\b|\b(?:due|tre|2|3) copie\b", _F)

_ORDER_CONF = re.compile(
    r"order{s}+(?:confirmation|confirmed|received|#{s}*[0-9])"
    r"|confirmation{s}+of{s}+your{s}+order"
    r"|thank(?:s| you){s}+for{s}+(?:your|ordering|shopping)"
    r"|we(?:'ve| have){s}+received{s}+your{s}+order"
    r"|conferma{s}+(?:del(?:l')?{s}*|d')?ordine"
    r"|ordine{s}+(?:confermato|ricevuto|n[\u00b0.\u00ba]?{s}*[0-9])"
    r"|grazie{s}+per{s}+(?:il{s}+tuo{s}+)?(?:ordine|acquisto)"
    r"|bestellbest(?:\u00e4|\u00c4|a)tigung"
    r"|vielen{s}+dank{s}+f(?:\u00fc|\u00dc|u)r{s}+(?:ihre|deine){s}+bestellung"
    r"|confirmation{s}+de{s}+(?:votre{s}+)?commande"
    r"|merci{s}+pour{s}+votre{s}+commande"
    r"|confirmaci(?:\u00f3|\u00d3|o)n{s}+de{s}+(?:tu{s}+)?pedido"
    r"|gracias{s}+por{s}+tu{s}+pedido".replace("{s}", _WS), _F)

_ORDERED_QUOTE = re.compile(_LINE_START + _WS + r"*>+" + _WS + r"?", _A)
_ORDERED_ANGLE = re.compile(r"<(https?:[^>]+)>", _A)
_ORDERED_RE = re.compile(r"^(?:re|fwd?):" + _WS + r"*", _F)
_NON_ALNUM = re.compile(r"[^a-z0-9]+", _A)
_WORD_STOP = re.compile(r"^(?:vinyl|records?|ltd|edition|bandcamp|album|https?)\Z", _A)

_STRIP_STAR = re.compile(r"[*_]+", _A)
_STRIP_SLASH = re.compile(r"(^|" + _WS + r")/+|/+(?=" + _WS + r"|\Z)", _A)
_STRIP_WS = re.compile(_WS + "+", _A)
_IMG_LINE = re.compile(r"(\b\w+ image)\1|image\Z", _F)
_SAME_LINE_URL = re.compile(r"https?://" + _NWS + "+", _A)
_NEWLINE = re.compile(r"\r?\n", _A)


# ---------------------------------------------------------------- the functions

def own_text(body):
    """Text written in this message, without the quoted thread."""
    s = _to16(_s(body))                      # {0,150} counts UTF-16 units in JS
    m = _OWN_CUT.search(s)
    cut = m.start() if m else -1
    if cut >= 0:
        s = s[:cut]
    own = _trim("\n".join(l for l in _NEWLINE.split(s) if not _QUOTED_LINE.match(l)))
    # a whole promo pasted as quoted lines: use it if nothing else is left
    if not _HTTP.search(own) and cut < 0:
        own = _trim(_QUOTE_PREFIX.sub("", s))
    return _from16(own)


def clean_url(u):
    u = _jsstr(u).replace("&amp;", "&")
    u = _TRAIL_PUNCT.sub("", u, count=1)
    # drop tracking params, keep the rest (the stray "?&" this leaves is a recorded quirk)
    u = _TRACKING.sub(r"\1", u)
    u = _TAIL_Q.sub(r"\1", u, count=1)
    u = u.replace("?&", "?", 1)
    return u


def host_of(u):
    m = _HOST.match(_jsstr(u))
    if not m:
        return ""
    h = m.group(1).lower()
    return h[4:] if h.startswith("www.") else h


def extract_urls(text):
    out, seen = [], set()
    # links glued together ("...002.jpghttps://clone.nl/item85789.html"): split them first
    t = _GLUED.sub(r"\1 \2", _s(text))
    for raw in _URL_IN_TEXT.findall(t):
        u = clean_url(raw)
        h = host_of(u)
        if not h or _IGNORE_HOSTS.search(h):
            continue
        if _IMAGE_URL.search(u):
            continue
        k = norm_url(u)
        if k not in seen:
            seen.add(k)
            out.append(u)
    return out


def norm_url(u):
    """Canonical form used for dedupe across mailings."""
    s = clean_url(u).lower()
    s = re.sub(r"^http:", "https:", s, count=1, flags=_A)
    s = s.replace("//www.", "//", 1)
    s = re.sub(r"/lang_[a-z]{2}\Z", "", s, count=1, flags=_A)
    s = re.sub(r"[?&]si=[^&]*", "", s, count=1, flags=_A)
    s = re.sub(r"/+\Z", "", s, count=1, flags=_A)
    return s


def link_id(u):
    """Short stable id for a URL (djb2 over UTF-16 code units, hex)."""
    s = norm_url(u)
    data = s.encode("utf-16-le", "surrogatepass")
    h = 5381
    for (c,) in struct.iter_unpack("<H", data):
        h = (h * 33 + c) & 0xFFFFFFFF       # ((h << 5) + h + c) | 0, then >>> 0
    return "L" + format(h, "x")


def kind_of(u):
    h = host_of(u)
    if re.search(r"bandcamp\.com\Z", h):
        return "bandcamp"
    if re.search(r"soundcloud\.com\Z", h):
        return "soundcloud"
    if re.search(r"(?:youtube\.com|youtu\.be)\Z", h):
        return "youtube"
    if re.search(r"deejay\.de\Z", h):
        return "deejay"
    if re.search(r"samply\.app\Z", h):
        return "samply"
    if re.search(r"drive\.google\.com\Z", h):
        return "drive"
    return "store"


def strip_markup(s):
    # * and _ are always emphasis; "/" only when it hugs a space or the ends
    s = _STRIP_STAR.sub(" ", _s(s))
    s = _STRIP_SLASH.sub(lambda m: m.group(1) or "", s)
    return _trim(_STRIP_WS.sub(" ", s))


def _split_on(line, sep):
    """JS line.split(sep) for a string separator ('' splits into UTF-16 units)."""
    return list(_to16(line)) if sep == "" else line.split(sep)


def context_for(text, url):
    """Line of text just above a URL (Claudio puts "*Artist Title Label*" there)."""
    lines = _NEWLINE.split(_s(text))
    url = _jsstr(url)
    amp = url.replace("&", "&amp;")
    idx = -1
    for i, line in enumerate(lines):
        if url in line or amp in line:
            idx = i
            break
    if idx < 0:
        return ""
    # text on the same line after the URL ("... huge tip", "fine febbraio 2027")
    parts = _split_on(lines[idx], url)
    if not parts:
        raise TypeError("Cannot read properties of undefined (reading 'replace')")   # what JS does for ''.split('').pop()
    same = _trim(_SAME_LINE_URL.sub("", parts[-1]))
    j = idx - 1
    while j >= 0 and j >= idx - 4:
        if re.search(r"https?://", lines[j], _A):        # previous link: no own context (case-sensitive, as in JS)
            break
        l = strip_markup(lines[j])
        if l:
            if not _IMG_LINE.search(l):                  # "Short Span imageShort Span image"
                if _jslen(l) > 140:                      # a description paragraph, not a title line
                    break
                return l + " \u00b7 " + strip_markup(same) if same else l
        j -= 1
    return strip_markup(same)


def guess_catno(texts):
    """Catalog-number guess: "DKMNTL109", "eya034", "SO007", "7VFA001", "PARYA010", "SUM001"."""
    for t in texts:
        s = _CAT_URL_HEAD.sub(" ", _s(t), count=1)
        s = re.sub(r"[_/]", " ", s)
        for m in _CAT_RE.finditer(s):
            c = re.sub(_WS + "+", "", m.group(1), count=1)
            if (not _CAT_STOP.search(c) and not _BAD_CAT.search(c) and re.search(r"[A-Za-z]", c)
                    and re.search(r"[0-9]", c) and not re.fullmatch(r"[0-9]+", c)):
                return c.upper()
    return ""


def is_order_text(own):
    """The user's own text is an order: "ordino", "ordinami", "prendimene", "ne voglio", "tienimi", "due copie"."""
    return bool(_ORDER_TEXT.search(_s(own)))


def ordered_urls(subject, body):
    """Links an order email refers to (quoted promo included). Several links: keep those matching the subject."""
    b = _ORDERED_QUOTE.sub("", _s(body))
    b = _ORDERED_ANGLE.sub(r" \1 ", b)
    urls = extract_urls(b)
    if len(urls) <= 1:
        return urls
    subj = _ORDERED_RE.sub("", _s(subject).lower(), count=1)
    words = [w for w in _NON_ALNUM.split(subj) if len(w) >= 4 and not _WORD_STOP.search(w)]
    return [u for u in urls if any(w in u.lower() for w in words)]


def order_subject(title, catno="", label=""):
    """Subject of an order mail: "Artist - Title // Label || Cat#". A part nobody knows is left out (P.orderSubject)."""
    def one(v):
        return re.sub(r"\s+", " ", str(v or "")).strip()
    cat, lab, t = one(catno), one(label), one(title)
    if cat:
        t = one(t.replace(f"[{cat}]", "").replace(f"({cat})", ""))
    t = re.sub(r" [\u2013\u2014] ", " - ", t, count=1)
    tail = (f" // {lab}" if lab else "") + (f" || {cat}" if cat else "")
    return t[:max(0, 200 - len(tail))].strip() + tail


def is_order_confirmation(subject, body):
    """Is this mail a shop's order confirmation (not a promo)? Needs a confirmation phrase, not just "your order"."""
    t = _s(subject) + "\n" + _to16(_s(body))[:600]       # slice(0, 600) counts UTF-16 units
    return bool(_ORDER_CONF.search(t))


def shop_for(shops, from_):
    """The shop a "From:" header belongs to (the address may sit inside "Name <a@b.c>"), or None."""
    from_ = _s(from_).lower()
    for shop in shops:
        email = _jsstr(shop["email"]) if "email" in shop else "undefined"
        if email in from_:
            return shop
    return None


def keep_thread(taste_labels, personal_word, labels, subject):
    """Should a mail thread land in the inbox? (see Parse.js keepThread)"""
    personal = _truthy(personal_word) and _jsstr(personal_word).lower() in _s(subject).lower()
    if not _truthy(taste_labels) or len(taste_labels) == 0:
        return {"keep": True, "personal": personal}
    taste = any(n in taste_labels for n in (labels if _truthy(labels) else []))
    return {"keep": personal or taste, "personal": personal}


# JS name -> Python function, so a replay test can call by the fixture's `fn`.
FUNCS = {
    "ownText": own_text,
    "extractUrls": extract_urls,
    "normUrl": norm_url,
    "linkId": link_id,
    "hostOf": host_of,
    "kindOf": kind_of,
    "contextFor": context_for,
    "guessCatno": guess_catno,
    "isOrderText": is_order_text,
    "orderedUrls": ordered_urls,
    "isOrderConfirmation": is_order_confirmation,
    "keepThread": keep_thread,
    "shopFor": shop_for,
    # helpers that other ported functions need; also useful in a differential test
    "cleanUrl": clean_url,
    "stripMarkup": strip_markup,
}
