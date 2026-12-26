"""The tracker's web API for the labClaudio Mac app: the Python twin of trackClaudio/Api.js.

The website calls  POST /tracker/api  {"fn": "api_list", "args": [...]}  and reads  {"ok": true, "result": ...}  or
{"ok": false, "error": "<plain message>"}.  `Api.call(fn, args)` is that door: it never raises and never leaks a traceback.
`FUNCS` is the allow-list (the 21 names of Api.js apiAllow_ plus two Python-only ones for the totale paste step); anything else
is "unknown function".

What runs here: everything that only needs the SQLite store (tracker/store.py). What needs Google, Gmail, Discogs or
a store's web page does NOT run here:
  - Gmail changes (archive a thread, move the staging label, create or delete a draft) are not done. They are
    returned as `mail_actions` in the answer and appended to the settings key `pending_mail_actions` (a JSON list) for the
    sync engine to execute later. Nothing is lost if the engine is not there yet.
  - "Load one more month" (preview/step) needs a mail client: `Api(store, mail=client)`. Without one the answer is
    {"ok": false, "error": "Email access is not set up yet"} and nothing is changed. The hook contract is in
    _MailHooks below.
  - Page titles, deejay.de, Bandcamp/Discogs lookups, price reading and "Add to Discogs" answer "... not available yet".

Rules kept here (the store enforces the first one by itself):
  - Releases.status only moves forward; a removed row is never moved by the page.
  - SEND_ORDERS is false unless api_setSend(true) was called by the user. Saving settings can never switch it on.
  - One call = one transaction; an error inside rolls the whole call back.
Standard library only.
"""
import calendar
import inspect
import json
import logging
import math
import re
import secrets
import sqlite3
import threading
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import quote, unquote

from . import parse as _parse
from . import previews as _pv
from . import store as _store
from . import totali as _totali

log = logging.getLogger("tracker.api")

FUNCS = (
    "api_list", "api_sources", "api_act", "api_setSend",
    "api_tracker", "api_setReleaseStatus", "api_refreshRelease",
    "arr_box", "arr_reset", "arr_save", "arr_search", "arr_add", "arr_digital", "arr_prices", "tot_data",
    "api_getSettings", "api_saveSettings",
    "api_backfillState", "api_backfillStep", "api_backfillPreview",
    "api_mailStatus", "api_setMailPassword", "api_testMail", "api_connectMail", "api_syncPreview", "api_syncApply", "api_syncStatus",   # Python only: the Gmail app password box
    "api_getLabelPrefix", "api_setLabelPrefix",      # Python only: the Gmail label prefix (empty = no label scheme)
    "api_totalePreview", "api_totaleApply",          # Python only: paste the weekly "nuovo totale" mail (the Apps Script copy has no such call)
)

NO_MAIL = "Email access is not set up yet"

ORDER = ["promo", "wishlist", "ordered", "shipped", "arrived", "paid", "collected"]
OPEN = "open"
DONE = ["ordered", "skipped"]            # a link counts as done for archiving
DECIDED = ["skipped", "ordered", "wishlist"]   # ... and for the z_general label rule
GUESS = ["shipped", "arrived", "paid"]
PENDING = ["ordered"]

# A clean install knows nothing about anyone: no shops, no labels, no names. The owner's own values arrive through the
# Settings page and the importer, never from source code (tests/test_api.py scans this folder for leaks).
NEUTRAL_DEFAULTS = {"shops": [], "tasteLabels": [], "personalWord": "", "discogsUser": ""}

LOOKBACK_DAYS = 21
BF_PAGE = 50
BF_BUDGET_S = 60
BF_OVERLAP = 10
_BF_LOCK = threading.Lock()                # one "Load one more month" step at a time (the Apps Script lock)

TR_COLS = ["key", "status", "artist", "title", "format", "label", "catno", "genres", "price", "release_date",
           "expected_arrival", "edition", "highlight", "priority", "bandcamp", "soundcloud", "youtube", "clone",
           "other_links", "discogs", "short_key", "promo_date", "promo_link", "order_date", "order_link",
           "arrived_date", "price_charged", "notes", "best_price", "best_shop"]
TR_TOTALI = ["date", "total_stated", "special_total", "diff_vs_tot", "unmatched", "link"]
SRC_BLOCKED = re.compile(r"(^|\.)(juno\.co\.uk|wordandsound\.net)$")
AUDIO_EXT = r"(?:mp3|m4a|ogg|opus|wav)"
AUDIO_URL = re.compile(r"\." + AUDIO_EXT + r"(\?|$)|bcbits\.com/stream|clone\.nl/platen/mp3/", re.I)
_AUDIO_IN_HTML = re.compile(r"https://[^\"'\s<>()\\]+?\." + AUDIO_EXT + r"(?:\?[^\"'\s<>()\\]*)?", re.I)
_SHORTLINK = re.compile(r"""<link[^>]+rel=['"]shortlink['"][^>]*href=['"][^'"]*[?&]p=([^'"&]*)['"]""", re.I)
YY_HOST = "yydistribution.fr"
YY_MAX_TRACKS = 20
YT_MAX = 10
FOUND_IN_BROWSER = re.compile(r"(^|\.)(juno\.co\.uk|vinylfuture\.com)$")     # the page finds these shops' clips by itself


def find_audio_urls(html):
    """Every https audio URL (mp3, m4a, ogg, opus, wav) in a page, in order, without repeats. http:// links are ignored."""
    seen, out = set(), []
    for m in _AUDIO_IN_HTML.finditer(_s(html).replace("\\/", "/")):
        if m.group(0) not in seen:
            seen.add(m.group(0))
            out.append(m.group(0))
    return out


import urllib.error as _uerr
import urllib.parse as _uparse
import urllib.request as _ureq


class _SameHostHttpsRedirect(_ureq.HTTPRedirectHandler):
    """A redirect is followed only to https on the SAME host: a page that sends us to http:// or to another address (a local one
    included) is refused, so this fetch can never be steered at something inside the user's network."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        old, new = _uparse.urlsplit(req.full_url), _uparse.urlsplit(newurl)
        if new.scheme != "https" or (new.hostname or "").lower() != (old.hostname or "").lower():
            raise _uerr.HTTPError(newurl, code, "redirect refused (not https on the same host)", headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _http_get(url, limit=2_000_000, timeout=10):
    """The default page fetch (https only, same-host redirects only, bounded). Tests inject their own."""
    if not url.startswith("https://"):
        raise OSError("https only")
    req = _ureq.Request(url, headers={"User-Agent": "traClaudio/1 (+previews)"})
    with _ureq.build_opener(_SameHostHttpsRedirect).open(req, timeout=timeout) as r:
        return r.read(limit).decode("utf-8", "replace")


class ApiError(Exception):
    """A message that is safe and meant for the page. Everything else is turned into a generic message."""


class MailError(ApiError):
    """Raise this from a mail hook when the failure has a message fit for the page."""


class _MailHooks:
    """Documentation of the optional `mail` object (nothing here calls Gmail; this is the contract for later).

    mail.backfill_preview(window, settings) -> dict with any of promoThreads, newCards, alreadyOrdered, ordersToLog,
        ordersUpdates (ints) and capped (bool). Must not write anything.
    mail.backfill_page(phase, window, start, size, extra, settings) -> dict {"threads": new positions read,
        "added": n, "logged": n, "skipped": n}; phase is "promos" or "orders"; window = {"from", "to"} (ISO days).
    """


# ---------------------------------------------------------------- small pure helpers

def _text(name, v):
    if not isinstance(v, str):
        raise ApiError(f"{name} must be text")
    return v


def _s(v):
    return "" if v is None else str(v)


def _lines(v):
    return [x.strip() for x in _s(v).split("\n") if x.strip()]


def _parse_dt(v):
    """A stored date text -> aware UTC datetime, or None. Naive times are taken as UTC."""
    v = _s(v).strip()
    if not v:
        return None
    try:
        d = datetime.fromisoformat(v)
    except ValueError:
        return None
    return d.replace(tzinfo=timezone.utc) if d.tzinfo is None else d.astimezone(timezone.utc)


def _iso(d):
    """Like JavaScript's toISOString(): 2026-12-01T10:00:00.000Z."""
    d = d.astimezone(timezone.utc)
    return d.strftime("%Y-%m-%dT%H:%M:%S.") + f"{d.microsecond // 1000:03d}Z"


def _iso_or_empty(v):
    d = _parse_dt(v)
    return _iso(d) if d else ""


def _epoch(v):
    d = _parse_dt(v)
    return d.timestamp() if d else 0.0


def _round2(x):
    return math.floor(x * 100 + 0.5) / 100        # JavaScript's Math.round (halves go up)


_FLOAT = re.compile(r"^\s*[+-]?(?:\d+\.?\d*|\.\d+)")


def _parse_float(v):
    """JavaScript parseFloat: the number at the start of the text, else NaN."""
    m = _FLOAT.match(_s(v))
    return float(m.group(0)) if m else float("nan")


def _to_eur(price, cur):
    p = _parse_float(price)
    if not p > 0:
        return float("nan")
    rate = {"EUR": 1, "GBP": 1.15, "USD": 0.92, "CHF": 1.05}.get(_s(cur or "EUR").upper())
    return p * rate if rate else float("nan")


def _enc(s):
    """JavaScript encodeURIComponent."""
    return quote(s, safe="-_.!~*'()")


def _trim500(s):
    return _s(s)[:500]


def _track_name(u, i):
    f = unquote(_s(u).split("/")[-1].split("?")[0])
    f = re.sub(r"\." + AUDIO_EXT + "$", "", f, flags=re.I)
    m = re.search(r"([a-d]\d?)$", f, re.I)
    return m.group(1).upper() if m else f"Track {i + 1}"


def _snippet_title(u, i):
    f = re.split(r"[?#]", _s(u))[0].split("/")[-1]
    f = unquote(f)
    f = re.sub(r"\." + AUDIO_EXT + "$", "", f, flags=re.I).strip()
    return f"Track {i + 1}" if not f or re.fullmatch(r"\d+[a-h]?", f, re.I) else f


def _youtube_id(u):
    m = re.search(r"(?:youtu\.be/|v=|embed/|shorts/)([\w-]{11})", _s(u))
    return m.group(1) if m else ""


def _soundcloud_widget(u):
    return "https://w.soundcloud.com/player/?url=" + _enc(u) + "&auto_play=false&visual=false&show_comments=false"


def _rank_sources(rec):
    out = []
    if rec["deejay"]:
        out.append({"src": "deejay.de", "tracks": rec["deejay"]})
    if rec["kind"] == "bandcamp":
        out.append({"src": "bandcamp", "live": True})
    elif rec["mp3s"]:
        out.append({"src": rec["host"], "tracks": [{"title": _snippet_title(u, i), "mp3": u} for i, u in enumerate(rec["mp3s"])]})
    if rec["kind"] == "soundcloud":
        out.append({"src": "soundcloud", "embed": _soundcloud_widget(rec["url"])})
    if rec["kind"] == "youtube" and _youtube_id(rec["url"]):
        out.append({"src": "youtube", "embed": "https://www.youtube.com/embed/" + _youtube_id(rec["url"])})
    return out


def _parse_shops(rows):
    out, seen = [], set()
    for r in rows or []:
        email = _s(r[0]).strip().lower()
        if not email or "@" not in email or re.search(r"\s", email) or email in seen:
            continue
        seen.add(email)
        order = "web" if _s(r[2]).strip().lower() == "web" else "mail"
        out.append({"email": email, "name": _s(r[1]).strip() or email.split("@")[1], "order": order, "cart": _s(r[3]).strip()})
    return out


def _shop_for(shops, frm):
    frm = _s(frm).lower()
    for s in shops:
        if s["email"] in frm:
            return s
    return None


def _cart_url(shop, rec_url, rec, get_text=None):
    """Where the Order button sends the browser for a web shop (port of P.cartUrl; no network here)."""
    url, cart = _s(rec_url), _s((shop or {}).get("cart")).strip()
    if not cart:
        return url
    if cart.lower() == "shopify":
        m = re.match(r"^(https?://[^/]+)/(?:[^?#]*/)?products/([^/?#]+)", url, re.I)
        if not m or get_text is None:
            return url               # no page reader: the release page always works
        try:
            j = json.loads(get_text(f"{m.group(1)}/products/{m.group(2)}.js") or "null")
            variants = (j or {}).get("variants") or []
            v = next((x for x in variants if x.get("available")), variants[0] if variants else None)
            if v and v.get("id"):
                return f"{m.group(1)}/cart/{v['id']}:1"
        except (ValueError, AttributeError):
            pass
        return url
    out = (cart.replace("{url}", _enc(url)).replace("{rawurl}", url)
           .replace("{catno}", _enc(_s(rec.get("catno")))).replace("{title}", _enc(_s(rec.get("title")))))
    return out if re.fullmatch(r"https?://\S+", out, re.I) else url


def validate_settings(inp):
    """Port of P.validateSettings. Returns (settings, errors); any error means "do not save"."""
    errors, seen, shops = [], set(), []
    if inp is None:
        inp = {}
    if not isinstance(inp, dict):
        return None, ["settings must be an object"]

    def st(v, mx):
        if v is None:
            return ""
        if isinstance(v, bool):
            v = "true" if v else "false"
        elif not isinstance(v, (str, int, float)):
            raise ApiError("settings contain a value of the wrong type")
        return str(v).strip()[:mx]

    for key in ("shops", "tasteLabels"):
        if inp.get(key) is not None and not isinstance(inp[key], list):
            errors.append(f"{key} must be a list")
    if errors:
        return None, errors
    for i, s in enumerate((inp.get("shops") or [])[:50]):
        n = f"Shop {i + 1}"
        if s is None:
            continue
        if not isinstance(s, dict):
            errors.append(n + ": must be an object")
            continue
        email = st(s.get("email"), 120).lower()
        if not email and not st(s.get("name"), 80):
            continue                                     # an untouched empty row
        if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
            errors.append(f'{n}: "{email}" is not an email address')
            continue
        if email in seen:
            errors.append(f"{n}: {email} is listed twice")
            continue
        seen.add(email)
        order = st(s.get("order"), 10).lower()
        if order not in ("mail", "web"):
            errors.append(n + ": order must be mail or web")
            continue
        cart = st(s.get("cart"), 500) if order == "web" else ""
        if cart and cart.lower() != "shopify" and not re.fullmatch(r"https://\S+", cart, re.I):
            errors.append(n + ': cart must be empty, "shopify", or a https:// address')
            continue
        shops.append({"email": email, "name": st(s.get("name"), 80) or email.split("@")[1], "order": order,
                      "cart": "shopify" if cart.lower() == "shopify" else cart})
    labels = [x for x in (st(l, 200) for l in (inp.get("tasteLabels") or [])) if x][:100]
    user = st(inp.get("discogsUser"), 60)
    if user and not re.fullmatch(r"[A-Za-z0-9._-]+", user):
        errors.append("Discogs user may only contain letters, digits, dot, dash and underscore")
    return {"shops": shops, "tasteLabels": labels, "personalWord": st(inp.get("personalWord"), 40), "discogsUser": user}, errors


# ---- "Load one more month": the pure rules of backfill.js (B.*)

_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_PHASES = ["promos", "orders", "jobs"]
_MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def _day(iso):
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", _s(iso))
    if not m:
        raise ValueError(f"bad ISO date: {iso}")
    return int(m.group(1)), int(m.group(2)), int(m.group(3))


def _fmt_day(d):
    return d.strftime("%Y-%m-%d")


def _add_days(iso, n):
    y, m, d = _day(iso)
    return _fmt_day(datetime(y, m, d) + timedelta(days=n))


def _initial_loaded_back(today, lookback=LOOKBACK_DAYS):
    return _add_days(today, -lookback)


def _month_window(loaded_back):
    y, m, d = _day(loaded_back)
    py, pm = (y - 1, 12) if m == 1 else (y, m - 1)
    return {"from": f"{py:04d}-{pm:02d}-{min(d, calendar.monthrange(py, pm)[1]):02d}", "to": f"{y:04d}-{m:02d}-{d:02d}"}


def _bf_start(state, today):
    if state["job"]:
        return state
    w = _month_window(state["loadedBack"] or _initial_loaded_back(today))
    return {"loadedBack": state["loadedBack"], "job": {"from": w["from"], "to": w["to"], "phase": "promos", "offset": 0}}


def _bf_advance(state, event):
    job = state["job"]
    if not job or not event:
        return state
    s = {"loadedBack": state["loadedBack"], "job": dict(job)}
    j = s["job"]
    if event["type"] == "page" and j["phase"] in ("promos", "orders"):
        j["offset"] += event["count"]
        if event["count"] < event["pageSize"]:
            j["phase"] = _PHASES[_PHASES.index(j["phase"]) + 1]
            j["offset"] = 0
        return s
    if event["type"] == "jobAdded" and j["phase"] == "jobs":
        s["loadedBack"] = j["from"]
        s["job"] = None
        return s
    return state


def _bf_short(iso):
    _, m, d = _day(iso)
    return f"{d} {_MONTHS[m - 1]}"


def _bf_range(job):
    return f"{_bf_short(job['from'])}-{_bf_short(job['to'])}"


# ---------------------------------------------------------------- the API

class Api:
    """Api(store, mail=None, clock=None, defaults=None, monotonic=None, zg_label=None).

    clock() returns an aware datetime (default: now, UTC). defaults = settings shown until Settings is saved once
    (default NEUTRAL_DEFAULTS: empty, so the page says "not set up yet").
    zg_label = name of the Gmail staging label whose removal/restore is queued per thread (default: the settings key
    ZG_LABEL; when neither is set the label rule is off and only archive actions are queued)."""

    def __init__(self, store, mail=None, clock=None, defaults=None, monotonic=None, zg_label=None, keychain=None, imap_factory=None, fetch=None):
        self.store = store
        self.fetch = fetch or _http_get      # fetch(url) -> text; raises on failure (injected in tests)
        self.bandcamp_player = None          # set by the labels app: bandcamp_player(page url) -> {"embed", "tracks"} or None; raises when Bandcamp did not answer
        self.found = {}                      # set by the labels app in the demo copy: link id -> players found before the copy was made
        self.discogs = self.clips = None     # set by the labels app: discogs(path, params) -> dict, clips(release id) -> Bandcamp + videos
        self._guessed = {}                   # link id -> sources, so a card is looked up on Discogs once
        self.mail = mail
        self.keychain = keychain            # None = the password calls refuse (tests never reach the real Keychain)
        self.imap_factory = imap_factory    # None = the real IMAP over SSL
        self._sync_guard = threading.Lock()                      # one mail check at a time
        self._sync = {"state": "idle", "kind": None, "result": None}
        self._sync_token = self._sync_token_at = self._sync_thread = self._engine = None
        self._mail_lock = threading.RLock()  # one change of the mail client / password at a time (re-entrant: connect -> set -> test)
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.defaults = defaults if defaults is not None else NEUTRAL_DEFAULTS
        self.zg_label = zg_label
        self._mono = monotonic or time.monotonic

    # -- the door
    def call(self, fn, args=None):
        """{"ok": True, "result": ...} or {"ok": False, "error": "<plain message>"}. Never raises."""
        try:
            if not isinstance(fn, str) or fn not in FUNCS:
                return {"ok": False, "error": "unknown function"}
            if args is None:
                args = []
            if not isinstance(args, (list, tuple)):
                return {"ok": False, "error": "args must be a list"}
            method = getattr(self, fn)
            try:
                inspect.signature(method).bind(*args)
            except TypeError:
                return {"ok": False, "error": f"wrong number of arguments for {fn}"}
            result = method(*args)
            json.dumps(result)                       # a result the page cannot receive is an error, not a crash
            return {"ok": True, "result": result}
        except ApiError as e:
            return {"ok": False, "error": str(e)}
        except (sqlite3.Error, _store.SchemaError, _store.StorageLocationError, OSError) as e:
            log.exception("tracker api %s: store problem", fn)
            return {"ok": False, "error": "The tracker database had a problem and the change was not saved. Try again in a moment."}
        except Exception as e:  # noqa: BLE001  the page must never see a traceback
            log.exception("tracker api %s failed", fn)
            return {"ok": False, "error": f"Something went wrong inside the tracker ({type(e).__name__})."}

    def handle(self, payload):
        """For POST /tracker/api: payload is the decoded JSON body {"fn", "args"}."""
        if not isinstance(payload, dict):
            return {"ok": False, "error": "bad request"}
        return self.call(payload.get("fn"), payload.get("args"))

    # -- helpers on the store
    def _view(self):
        return self.store._reader()

    def _now_iso(self):
        return _iso(self.clock())

    def _settings(self, tx):
        raw = tx.get_setting("SETTINGS")
        saved = None
        try:
            saved = json.loads(raw) if raw else None
        except ValueError:
            saved = None
        if isinstance(saved, dict):
            shops = [x for x in (saved.get("shops") or []) if isinstance(x, dict)]
            return {"saved": True, "shops": _parse_shops([[x.get("email"), x.get("name"), x.get("order"), x.get("cart")] for x in shops]),
                    "tasteLabels": saved.get("tasteLabels") or [], "personalWord": saved.get("personalWord") or "",
                    "discogsUser": saved.get("discogsUser") or ""}
        d = self.defaults
        return {"saved": False, "shops": _parse_shops(d.get("shops")), "tasteLabels": list(d.get("tasteLabels") or []),
                "personalWord": d.get("personalWord") or "", "discogsUser": d.get("discogsUser") or ""}

    @staticmethod
    def _send_orders(tx):
        return tx.get_setting("SEND_ORDERS") == "true"

    @staticmethod
    def _queue(tx, actions):
        """Append actions to the settings key pending_mail_actions; an identical action already waiting is not added twice."""
        if not actions:
            return
        try:
            cur = json.loads(tx.get_setting("pending_mail_actions") or "[]")
        except ValueError:
            cur = []
        if not isinstance(cur, list):
            cur = []
        fresh = [a for a in actions if a not in cur]
        if fresh:
            tx.set_setting("pending_mail_actions", json.dumps(cur + fresh))

    def _releases(self, tx):
        """Every Releases row like trReleases_: fixed 30 column names, 'row' = sheet-style row number (position + 2)."""
        out = []
        for i, r in enumerate(tx.rows("Releases")):
            o = {"row": i + 2}
            for c in TR_COLS:
                v = _s(r.get(c))
                o[c] = "" if v == c else v               # a cell that repeats its own column name is a stray header
            o["status"] = o["status"].lower().strip()
            if o["key"] or o["title"]:
                out.append(o)
        return out

    @staticmethod
    def _row_number(row):
        try:
            if isinstance(row, bool) or not isinstance(row, (int, float, str)):
                raise ValueError
            f = float(row)
            if f != int(f):
                raise ValueError
            return int(f)
        except (ValueError, OverflowError):
            raise ApiError(f"bad row {row}") from None

    def _release_at(self, tx, row, key):
        row = self._row_number(row)
        rows = tx.rows("Releases")
        if not (2 <= row <= len(rows) + 1):
            raise ApiError(f"bad row {row}")
        cur = rows[row - 2]
        if _s(cur.get("key")) != _s(key):
            raise ApiError("the sheet changed: reload the page")
        return cur

    # ------------------------------------------------------------ Inbox
    def api_list(self):
        with self._view() as tx:
            cfg = self._settings(tx)
            rows = [r for r in tx.rows("Links") if r["status"] != "superseded"]
            send = self._send_orders(tx)
        by_email = {s["email"]: s for s in cfg["shops"]}
        live = [r for r in rows if r["status"] in (OPEN, "wishlist")]
        done = sorted((r for r in rows if r["status"] in DONE), key=lambda r: -_epoch(r["decided_at"]))[:50]

        def card(r):
            shop = by_email.get(r["shop"])
            return {"id": _s(r["id"]), "status": _s(r["status"]), "url": _s(r["url"]), "host": _s(r["host"]), "kind": _s(r["kind"]),
                    "title": _s(r["title"] or r["context"] or r["url"]), "context": _s(r["context"]), "catno": _s(r["catno"]),
                    "genres": _s(r["genres"]), "personal": r["personal"] == "yes", "priority": r["priority"] == "yes",
                    "image": _s(r["image"]), "deejay_url": _s(r["deejay_url"]), "received": _iso_or_empty(r["received"]),
                    "subject": _s(r["subject"]), "msg_id": _s(r["msg_id"]), "hasDeejay": bool(r["deejay_mp3s"]), "notes": _s(r["notes"]),
                    "webOrder": _iso_or_empty(r["web_order"]), "shop": shop["name"] if shop else "",
                    "orderVia": "web" if shop and shop["order"] == "web" else "mail",
                    # Links.price / currency / price_src exist only once the store schema has them: "" before that
                    "price": _s(r.get("price")), "currency": _s(r.get("currency")), "price_src": _s(r.get("price_src"))}
        return {"setup": not cfg["saved"], "sendOrders": send, "mail": self.mail is not None, "cards": [card(r) for r in live + done]}

    def api_sources(self, id):
        id = _text("id", id)
        with self._view() as tx:
            r = tx.get("Links", id)
        if r is None:
            raise ApiError(f"unknown link {id}")
        if id in self.found:
            return json.loads(json.dumps(self.found[id]))
        rec = {"kind": _s(r["kind"]), "host": _s(r["host"]), "url": _s(r["url"]), "mp3s": _lines(r["mp3s"]),
               "deejay": [{"title": _track_name(u, i), "mp3": u} for i, u in enumerate(_lines(r["deejay_mp3s"]))]}
        if (not rec["mp3s"] and not rec["deejay"] and rec["kind"] != "bandcamp"
                and re.sub(r"^www\.", "", rec["host"]).lower() == YY_HOST):
            rec["mp3s"] = self._yy_previews(rec["url"])
        if rec["kind"] == "bandcamp":
            web = [] if rec["mp3s"] or rec["deejay"] else self._bandcamp_sources(r, rec)
        else:
            web = [] if rec["mp3s"] or rec["deejay"] or rec["kind"] in ("youtube", "soundcloud") else self._web_sources(r, rec)
        lst = _rank_sources(rec) + web
        if rec["kind"] == "youtube":
            lst += self._more_youtube(r, rec)
        for s in lst:
            if s.get("live"):
                s["tracks"] = []          # Bandcamp's own stream list needs the web: not available here, so it is left out below
        if SRC_BLOCKED.search(re.sub(r"^www\.", "", rec["host"])):
            lst = [s for s in lst if s["src"] != rec["host"]]    # (the "maybe" Discogs videos need the web: not added)
        return [s for s in lst if s.get("embed") or s.get("tracks")]

    def _bandcamp_sources(self, r, rec):
        """A Bandcamp card: the player of its own page, else the Discogs guess, else nothing. A page that did not answer is not remembered."""
        if self.bandcamp_player is None:
            return self._web_sources(r, rec)
        if r["id"] in self._guessed:
            return [dict(s) for s in self._guessed[r["id"]]]
        try:
            got = self.bandcamp_player(rec["url"])
            if got and got.get("embed"):
                found = _pv.sources({"bandcamp": got["embed"], "tracks": got.get("tracks")})
                self._guessed[r["id"]] = found
                return [dict(s) for s in found]
            sure = got is None                          # the page answered and has no player: Discogs may still know one
        except Exception as e:  # noqa: BLE001  robot check, timeout, rate limit: not "no album", so asked again next time
            log.info("previews: Bandcamp page not read (%s)", type(e).__name__)
            sure = False
        out = self._web_sources(r, rec)
        if not sure:
            self._guessed.pop(r["id"], None)            # Bandcamp did not answer: show the Discogs guess now, ask Bandcamp again next time
        return out

    def _web_sources(self, r, rec):
        """For a card with nothing to play: the shop's own clips, else what Discogs has for the record. Never raises: no preview is fine."""
        try:
            shop = _pv.shop_release(rec["url"])
            tracks = _pv.shop_clips(self.fetch(rec["url"]), *shop) if shop else []
            if tracks:
                return [{"src": rec["host"], "tracks": tracks}]
        except Exception as e:  # noqa: BLE001  also a cut-off answer or a link with a space in it
            log.info("previews: shop page not read (%s)", type(e).__name__)
        if self.discogs is None or self.clips is None or FOUND_IN_BROWSER.search(rec["host"].lower()):
            return []
        if r["id"] not in self._guessed:
            try:
                found, sure = self._discogs_sources(r, rec["url"])
                if not sure:                                     # Bandcamp did not answer: show the videos now, ask again next time
                    return found
                self._guessed[r["id"]] = found
            except Exception as e:  # noqa: BLE001  Discogs down or no token: not remembered, the next click asks again
                log.info("previews: Discogs lookup failed (%s)", type(e).__name__)
                return []
        return [dict(s) for s in self._guessed[r["id"]]]

    def _discogs_sources(self, r, url):
        """(players, sure): sure is False when Bandcamp did not answer, so the list may be incomplete."""
        named = _pv.discogs_link(url)
        if named and named[0] == "release":
            c = self.clips(named[1])
            return _pv.sources(c), c.get("sure", True)
        if named:
            videos = self.discogs(f"/masters/{named[1]}").get("videos") or []
            return _pv.sources({"videos": [{"id": _youtube_id(v.get("uri"))} for v in videos if isinstance(v, dict)]}), True
        artist, title = _pv.split_title(r["title"])
        cat, hit = _s(r["catno"]), None
        asks = [{"q": f"{artist} {title}".strip()}] + ([{"q": title}] if artist and len(title.split()) > 1 else []) + ([{"catno": cat}] if cat else [])
        for ask in asks if len(asks[0]["q"]) >= 5 else []:
            found = self.discogs("/database/search", dict(ask, type="release", per_page=15)).get("results")
            hit = _pv.best_match(artist, title, cat, found)
            if hit:
                break
        if hit is None:
            return [], True
        rid = re.sub(r"\D", "", _s(hit.get("id")))
        c = self.clips(rid)
        return _pv.sources(c, {"guess": True, "matched": _s(hit.get("title")), "discogs": "https://www.discogs.com/release/" + rid}), c.get("sure", True)

    def _yy_previews(self, page_url):
        """yydistribution.fr loads its clips by JavaScript from a WordPress REST route keyed by the post id in the page's shortlink."""
        try:
            if not page_url.startswith("https://"):
                return []
            html = self.fetch(page_url)
            found = find_audio_urls(html)
            if found:
                return found[:YY_MAX_TRACKS]
            m = _SHORTLINK.search(_s(html))
            if not m or not re.fullmatch(r"[0-9]{1,12}", m.group(1)):
                return []
            data = json.loads(self.fetch(f"https://{YY_HOST}/wp-json/fwap/v1/track/{m.group(1)}"))
            items = data.get("data") if isinstance(data, dict) else None
            urls = [t.get("mp3") for t in items if isinstance(t, dict)] if isinstance(items, list) else []
            return [u for u in urls if isinstance(u, str) and u.startswith("https://") and AUDIO_URL.search(u)][:YY_MAX_TRACKS]
        except (OSError, ValueError, TypeError):
            return []

    def _more_youtube(self, r, rec):
        """The other YouTube links of the same mail, as more embeds (own video first, no repeats, at most YT_MAX in all)."""
        msg_id = _s(r["msg_id"])
        if not msg_id:
            return []
        with self._view() as tx:
            rows = [x for x in tx.rows("Links") if _s(x["msg_id"]) == msg_id and x["kind"] == "youtube"
                    and x["status"] != "superseded" and x["id"] != r["id"]]
        seen, out = {_youtube_id(rec["url"])}, []
        for x in sorted(rows, key=lambda x: _s(x["id"])):
            vid = _youtube_id(x["url"])
            if vid and vid not in seen and len(seen) < YT_MAX:
                seen.add(vid)
                out.append({"src": "youtube", "embed": "https://www.youtube.com/embed/" + vid})
        return out

    def api_getLabelPrefix(self):
        from .sync import PREFIX_KEY
        with self._view() as tx:
            return {"prefix": tx.get_setting(PREFIX_KEY) or ""}

    def api_setLabelPrefix(self, prefix):
        from .settings_import import SettingsRefused, ZG_KEY, _check_prefix
        from .sync import PREFIX_KEY
        if not isinstance(prefix, str):
            raise ApiError("The label prefix must be text")
        try:
            prefix = _check_prefix(prefix.strip())
        except SettingsRefused as e:
            raise ApiError(str(e)) from None
        with self.store.transaction() as tx:
            old = tx.get_setting(PREFIX_KEY) or ""
            tx.set_setting(PREFIX_KEY, prefix)
            # The staging label follows the prefix, but saving the SAME prefix again must not undo a custom one.
            if prefix != old or not tx.get_setting(ZG_KEY):
                tx.set_setting(ZG_KEY, prefix + "z_general" if prefix else "")
        return {"prefix": prefix}

    def api_act(self, id, action, draftOnly=None):
        """draftOnly (the phone page sets it): an order only ever makes a draft, never sends, even with SEND_ORDERS on.
        It is a convenience flag the browser supplies, not a security control."""
        id, action = _text("id", id), _text("action", action)
        if draftOnly is not None and not isinstance(draftOnly, bool):
            raise ApiError("draftOnly must be true or false")
        with self.store.transaction() as tx:
            r = tx.get("Links", id)
            if r is None:
                raise ApiError(f"unknown link {id}")
            if action not in ("order", "skip", "wishlist", "reopen"):
                raise ApiError(f"unknown action {action}")
            cfg = self._settings(tx)
            out = {"id": id, "archived": [], "unarchived": []}
            actions, ch = [], {}
            if action == "order":
                shop = _shop_for(cfg["shops"], r["shop"]) if r["shop"] else None
                if shop and shop["order"] == "web":
                    # nothing is mailed: the browser goes to the shop; it becomes ordered when the shop's mail is found
                    out["web"] = _cart_url(shop, r["url"], r)
                    out["shop"] = shop["name"]
                    ch["web_order"] = self._now_iso()
                    ch["notes"] = _trim500((r["notes"] + " | " if r["notes"] else "") + f"opened {shop['name']}, waiting for its confirmation mail")
                else:
                    ch["status"] = "ordered"
                    cat = _s(r["catno"]).upper()                   # the label is one a tracked release with this cat# already has
                    label = next((_s(x["label"]) for x in tx.rows("Releases") if cat and _s(x["catno"]).strip().upper() == cat.strip() and x["label"]), "")
                    actions.append({"type": "create_order_draft", "link_id": id, "msg_id": _s(r["msg_id"]), "subject": _parse.order_subject(r["title"] or r["context"] or r["url"], r["catno"], label),
                                    "url": _s(r["url"]), "send": self._send_orders(tx) and not draftOnly})
                    out["queued"] = True
            elif action == "skip":
                ch.update(status="skipped", web_order="")
            elif action == "wishlist":
                ch["status"] = "wishlist"
            else:                                                          # reopen
                if r["draft_id"]:
                    actions.append({"type": "delete_draft", "link_id": id, "draft_id": r["draft_id"]})
                    ch["draft_id"] = ""
                ch.update(status=OPEN, web_order="")
            ch["decided_at"] = "" if action == "reopen" or "web" in out else self._now_iso()
            tx.upsert("Links", {"id": id, **ch}, clear_empty=True)
            actions += self._thread_actions(tx, tx.get("Links", id), action == "reopen")
            self._queue(tx, actions)
            out["mail_actions"] = actions
            return out

    def _thread_actions(self, tx, r, reopened):
        """Archive / un-archive threads and the z_general label rule, as pending actions plus the zg_removed flags.

        Every thread's action is decided FIRST, then the flags change (a link in two threads carries ONE flag)."""
        tids = _lines(_s(r["thread_ids"]).replace(",", "\n"))
        if not tids:
            return []
        every = tx.rows("Links")
        zg = self.zg_label if self.zg_label is not None else (tx.get_setting("ZG_LABEL") or "")
        plan = []
        for tid in tids:
            sib = [x for x in every if tid in _s(x["thread_ids"]).split(",")]
            all_done = all(x["status"] in DONE for x in sib)
            all_decided = all(x["status"] in DECIDED for x in sib)
            label = None
            if zg:
                label = "remove" if all_decided else ("add" if any(x["zg_removed"] == "yes" for x in sib) else None)
            plan.append((tid, sib, all_done, label))
        actions = []
        for tid, sib, all_done, label in plan:
            if all_done:
                actions.append({"type": "archive_thread", "thread_id": tid, "link_id": r["id"], "if": "in_inbox"})
            elif reopened:
                actions.append({"type": "unarchive_thread", "thread_id": tid, "link_id": r["id"], "if": "not_in_inbox"})
            if label == "remove":
                actions.append({"type": "remove_label", "thread_id": tid, "label": zg, "if": "has_label"})
                for x in sib:
                    tx.upsert("Links", {"id": x["id"], "zg_removed": "yes"})
            elif label == "add":
                actions.append({"type": "add_label", "thread_id": tid, "label": zg, "if": "no_label_and_flag_yes"})
                for x in sib:
                    if x["zg_removed"]:
                        tx.upsert("Links", {"id": x["id"], "zg_removed": ""}, clear_empty=True)
        return actions

    def api_setSend(self, on):
        if not isinstance(on, bool):
            raise ApiError("on must be true or false")
        self.store.set_setting("SEND_ORDERS", "true" if on else "false")
        return on

    # ------------------------------------------------------------ Tracker
    def api_tracker(self):
        with self._view() as tx:
            releases = self._releases(tx)
            totali = []
            for r in tx.rows("Totali"):
                o = {c: ("" if _s(r.get(c)) == c else _s(r.get(c))) for c in TR_TOTALI}
                if o["date"]:
                    totali.append(o)
        totali.sort(key=lambda o: o["date"], reverse=True)
        return {"releases": releases, "totali": totali}

    def api_setReleaseStatus(self, row, key, next):
        key, nxt = _text("key", key), _text("next", next)
        if nxt not in ORDER:
            raise ApiError(f"unknown status {nxt}")
        with self.store.transaction() as tx:
            cur = self._release_at(tx, row, key)
            now = _s(cur["status"])
            if now == "removed":
                raise ApiError("this release was removed: it cannot be moved")
            if now not in ORDER:
                raise ApiError(f'this release has a status the tracker does not know ("{now}"): it cannot be moved')
            if ORDER.index(nxt) <= ORDER.index(now):
                raise ApiError(f"status only moves forward ({now} → {nxt})")
            if str(tx.set_status(key, nxt)) != "updated":
                raise ApiError(f"status only moves forward ({now} → {nxt})")
        return True

    def api_refreshRelease(self, row, key):
        key = _text("key", key)
        with self._view() as tx:
            self._release_at(tx, row, key)
        raise ApiError("Reading prices and release dates from the shop pages is not available yet")

    # ------------------------------------------------------------ Arrivi
    def arr_box(self):
        with self._view() as tx:
            saved = tx.get_setting("ARRIVI_BOX")
            if saved:
                try:
                    return json.loads(saved)
                except ValueError:
                    pass
            return self._box_from_releases(tx)

    def arr_reset(self):
        with self.store.transaction() as tx:
            tx.set_setting("ARRIVI_BOX", "")
            return self._box_from_releases(tx)

    def arr_save(self, rows):
        if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
            raise ApiError("rows must be a list of records")
        if len(rows) > 5000:
            raise ApiError("too many rows")
        self.store.set_setting("ARRIVI_BOX", json.dumps(rows))
        return True

    def _box_from_releases(self, tx):
        out = []
        for r in tx.rows("Releases"):
            status = _s(r["status"]).lower().strip()
            if not (r["key"] or r["title"]) or status not in GUESS + PENDING:
                continue
            m = re.search(r"(\d+)\s*cop", _s(r["notes"]), re.I)
            guess = status in GUESS
            out.append({"key": _s(r["key"]), "artist": _s(r["artist"]), "title": _s(r["title"]), "label": _s(r["label"]),
                        "catno": _s(r["catno"]), "status": status, "source": "shipment guess" if guess else "pending order",
                        "include": guess, "copies": int(m.group(1)) if m else 1, "discogs_id": "", "discogs_title": "",
                        "note": _s(r["notes"]), "result": "", "date": _s(r["arrived_date"] or r["order_date"])})
        out.sort(key=lambda o: o["date"], reverse=True)     # newest first ...
        out.sort(key=lambda o: not o["include"])             # ... ticked ones on top (both sorts are stable)
        return out

    def arr_search(self, catno, q):
        _text("catno", catno)
        _text("q", q)
        raise ApiError("Searching Discogs is not available yet")

    def arr_add(self, rows):
        if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
            raise ApiError("rows must be a list of records")
        if any(r.get("include") and r.get("discogs_id") for r in rows):
            raise ApiError("Adding to Discogs is not available yet. Nothing was changed.")
        self.arr_save(rows)                       # nothing to add (no ticked row has a release): same answer as Apps Script
        return {"rows": rows, "n": 0}

    def arr_digital(self, row):
        if not isinstance(row, dict):
            raise ApiError("row must be a record")
        artist = _s(row.get("artist"))
        title = re.sub(r"\b(ep|lp|vol\.?)\b", " ", _s(row.get("title")), flags=re.I)
        out = {"bandcamp": [], "stores": []}
        if row.get("key"):
            with self._view() as tx:
                rel = tx.get("Releases", _s(row["key"]))
            if rel and "bandcamp.com" in _s(rel["bandcamp"]):
                out["bandcamp"].append({"url": _s(rel["bandcamp"]).split()[0], "name": "link from the tracker", "match": "tracker"})
        # (Bandcamp's own search needs the web: not done here, only the tracker's own link is listed)
        q = _enc(re.sub(r"\s+", " ", f"{artist} {title}").strip())
        out["stores"] = [
            {"name": "Beatport", "url": "https://www.beatport.com/search/releases?q=" + q},
            {"name": "Traxsource", "url": "https://www.traxsource.com/search?term=" + q},
            {"name": "Bleep", "url": "https://bleep.com/search?q=" + q},
            {"name": "Juno Download", "url": "https://www.junodownload.com/search/?q%5Ball%5D%5B%5D=" + q},
        ]
        return out

    # ------------------------------------------------------------ prices and totals
    @staticmethod
    def _paid(s):
        m = re.findall(r"\d+(?:[.,]\d+)?", _s(s))
        if not m:
            return None
        return {"sum": _round2(sum(float(x.replace(",", ".")) for x in m)), "n": len(m)}

    @staticmethod
    def _expected(rel):
        m = re.match(r"^([\d.]+)\s*([A-Z]{3})?", _s(rel["price"]))
        if not m:
            return None
        cur = m.group(2) or "EUR"
        eur = _to_eur(m.group(1), cur)
        return None if math.isnan(eur) else {"eur": _round2(eur), "approx": cur != "EUR"}

    def arr_prices(self):
        with self._view() as tx:
            rels = self._releases(tx)
        out = {}
        for r in rels:
            paid, exp = self._paid(r["price_charged"]), self._expected(r)
            if not r["key"] or not paid:
                continue
            o = {"paid": paid["sum"], "copies": paid["n"], "expected": None, "diff": None, "approx": False}
            if exp:
                o["expected"] = _round2(exp["eur"] * paid["n"])
                o["diff"] = _round2(paid["sum"] - o["expected"])
                o["approx"] = exp["approx"]
            out[r["key"]] = o
        return out

    # ------------------------------------------------------------ "nuovo totale": paste the shop's weekly mail
    @staticmethod
    def _totale_extract(text):
        """-> validated extraction of the pasted text (quoted older mail already cut). Plain errors only."""
        if not isinstance(text, str):
            raise ApiError("text must be text")
        if not text.strip():
            raise ApiError("Paste the mail text first.")
        if len(text) > _totali.MAX_RAW_LEN:
            raise ApiError(f"The pasted text is too long (the limit is {_totali.MAX_RAW_LEN} characters).")
        try:
            ext = _totali.extract_validated(_totali.RegexExtractor(), text)
        except _totali.ExtractionError as e:
            raise ApiError(str(e)) from None
        if not ext["items"]:
            raise ApiError("That text has no records with a price. Paste the shop's weekly mail (lines like NAME 19,99+NAME 20,99 TOT 100).")
        return ext

    def api_totalePreview(self, text):
        """Read the pasted weekly totale and show what applying it WOULD do. Writes nothing.

        The server does all the reading; the page only displays it. `preselected` = the item indexes the page may tick for the
        user (high/medium matches). Shipping is shown, never stored: the final amount with shipping lives in the stored raw text."""
        ext = self._totale_extract(text)
        mid = _totali.message_id_for_text(ext["raw"])
        with self._view() as tx:
            plan = _totali.reconcile(tx, ext, message_id=mid)
            recorded = bool(tx.processed(mid) or tx.rows("Totali", {"message_id": mid}))
            open_rel = [{"key": r["key"], "release": _totali._label(r)} for r in tx.rows("Releases")
                        if str(r["status"] or "").strip().lower() == "ordered"][:500]
        plan.pop("raw", None)
        base = ext["special_total"] if ext["special_total"] is not None else ext["total_stated"]
        final = None if base is None or ext["shipping"] is None else round(base + ext["shipping"], 2)
        return {"message_id": mid, "already_recorded": recorded,
                "quote_cut": any(n.startswith("quoted earlier mail ignored") for n in ext["notes"]),
                "items": [{"index": i, "name": it["name"], "price": it["price"]} for i, it in enumerate(ext["items"])],
                "numbers": {"items": plan["sum_items"], "tot": ext["total_stated"], "special": ext["special_total"],
                            "shipping": ext["shipping"], "final_with_shipping": final},
                "notes": list(ext["notes"]),
                "open_releases": open_rel,
                "preselected": [m["index"] for m in plan["matches"] if m["release_key"] and m["confidence"] in ("high", "medium")],
                "plan": plan}

    def api_totaleApply(self, text, picks=None, dryRun=True):
        """Write what the user confirmed. `picks` = {"<item index>": null | "<release key>"}: null accepts the suggested match
        (high/medium only), a key is the explicit pick (the only way to apply a low or unmatched line). dryRun (default true) only
        reports. The server re-reads the pasted text itself, so a client can never send its own plan, prices or indexes.
        A real run makes a backup and writes in ONE transaction; pasting the same mail again writes nothing."""
        if not isinstance(dryRun, bool):
            raise ApiError("dryRun must be true or false")
        if picks is None:
            picks = {}
        if not isinstance(picks, dict):
            raise ApiError("These picks do not belong to this mail: picks must be an object like {\"0\": null}.")
        confirmed = {}
        for k, v in picks.items():
            if not isinstance(k, str) or not re.fullmatch(r"\d{1,4}", k) or not (v is None or (isinstance(v, str) and v.strip())):
                raise ApiError("These picks do not belong to this mail.")
            confirmed[int(k)] = v
        ext = self._totale_extract(text)
        mid = _totali.message_id_for_text(ext["raw"])
        with self._view() as tx:
            plan = _totali.reconcile(tx, ext, message_id=mid)
        try:
            out = _totali.apply_plan(self.store, plan, confirmed, dry_run=dryRun)
        except ValueError:
            raise ApiError("These picks do not belong to this mail.") from None
        return out

    def tot_data(self):
        with self._view() as tx:
            rels = {r["key"]: r for r in self._releases(tx) if r["key"]}
            arrivals, totali = tx.rows("Arrivals"), tx.rows("Totali")
        items = {}
        for a in arrivals:
            link, key = _s(a["totale_link"]), _s(a["matched_key"])
            paid = _parse_float(a["price"])
            if not link or math.isnan(paid):
                continue
            rel = rels.get(key) if key else None
            exp = self._expected(rel) if rel else None
            items.setdefault(link, []).append({
                "as_written": _s(a["as_written"]), "paid": paid, "key": key, "row": rel["row"] if rel else 0,
                "status": rel["status"] if rel else "",
                "release": " – ".join(x for x in (rel["artist"], rel["title"]) if x) if rel else "",
                "expected": exp["eur"] if exp else None, "approx": exp["approx"] if exp else False,
                "diff": _round2(paid - exp["eur"]) if exp else None, "hasStore": bool(rel)})
        weeks = []
        for t in totali:
            date = _s(t["date"])
            if not date or date == "date":
                continue
            link = _s(t["link"])
            its = items.get(link, [])
            cmp = [x for x in its if x["diff"] is not None]
            weeks.append({"date": date[:10], "total_stated": _s(t["total_stated"]), "special_total": _s(t["special_total"]),
                          "sum_items": _s(t["sum_items"]), "link": link, "items": its, "n": len(its), "compared": len(cmp),
                          "diff": _round2(sum(x["diff"] for x in cmp))})
        weeks.sort(key=lambda w: w["date"], reverse=True)
        every = [x for w in weeks for x in w["items"]]
        cmp_all = [x for x in every if x["diff"] is not None]
        return {"weeks": weeks, "diff": _round2(sum(x["diff"] for x in cmp_all)), "compared": len(cmp_all), "n": len(every)}

    # ------------------------------------------------------------ settings
    def api_getSettings(self):
        with self._view() as tx:
            return self._settings(tx)

    def api_saveSettings(self, input):
        settings, errors = validate_settings(input)
        if errors:
            raise ApiError("\n".join(errors))
        with self.store.transaction() as tx:          # only these four fields are ever stored (SEND_ORDERS is not one of them)
            tx.set_setting("SETTINGS", json.dumps(settings))
            return self._settings(tx)

    # ------------------------------------------------------------ "Load one more month"
    def _today(self):
        try:
            from zoneinfo import ZoneInfo
            return self.clock().astimezone(ZoneInfo("Europe/Rome")).strftime("%Y-%m-%d")
        except Exception:  # noqa: BLE001  no tz database: UTC day
            return self.clock().astimezone(timezone.utc).strftime("%Y-%m-%d")

    @staticmethod
    def _json_setting(tx, key, fallback=None):
        try:
            raw = tx.get_setting(key)
            return json.loads(raw) if raw else fallback
        except ValueError:
            return fallback

    def _bf_state(self, tx):
        s = self._json_setting(tx, "BACKFILL_STATE", None)
        s = s if isinstance(s, dict) else {}
        job = s.get("job")
        ok = (isinstance(job, dict) and _DAY.match(_s(job.get("from"))) and _DAY.match(_s(job.get("to")))
              and job.get("phase") in _PHASES and isinstance(job.get("offset"), int) and not isinstance(job.get("offset"), bool)
              and job["offset"] >= 0)
        lb = s.get("loadedBack")
        return {"loadedBack": lb if isinstance(lb, str) and _DAY.match(lb) else _initial_loaded_back(self._today()),
                "job": {"from": job["from"], "to": job["to"], "phase": job["phase"], "offset": job["offset"]} if ok else None}

    @staticmethod
    def _bf_save(tx, state):
        tx.set_setting("BACKFILL_STATE", json.dumps({"loadedBack": state["loadedBack"], "job": state["job"]}))

    def _bf_view(self, tx, state):
        return {"loadedBack": state["loadedBack"], "job": state["job"], "last": self._json_setting(tx, "BACKFILL_LAST", None)}

    def api_backfillState(self):
        with self._view() as tx:
            return self._bf_view(tx, self._bf_state(tx))

    def _need_mail(self):
        if self.mail is None:
            raise ApiError(NO_MAIL)

    # ------------------------------------------------------------ Gmail app password (Keychain), never in settings/logs/answers
    _ADDR = re.compile(r"^[A-Za-z0-9._%+'-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+$")

    def _need_keychain(self):
        if self.keychain is None:
            raise ApiError("The macOS Keychain is not available here, so the password cannot be stored.")
        return self.keychain

    def _addr(self, address):
        a = address.strip() if isinstance(address, str) else ""
        if not self._ADDR.match(a) or len(a) > 254:
            raise ApiError("Type your full Gmail address (your name, the @ sign, then the mail domain).")
        return a

    def _make_mail(self, address):
        from . import imap_client as _imap, keychain as _kc
        kw = {"ssl_factory": self._ssl_factory} if self.imap_factory else {}
        return _imap.MailClient(user=address, password_getter=_kc.password_getter(address, self._need_keychain()), **kw)

    def _ssl_factory(self, host, port, timeout):
        return self.imap_factory(host, port, timeout)

    def restore_mail(self):
        """At start: if an address was saved, build the client (it reads the Keychain only when it connects)."""
        with self._view() as tx:
            addr = tx.get_setting("MAIL_ADDRESS")
        if addr and self.keychain is not None and self.mail is None:
            try:
                self.mail = self._make_mail(self._addr(addr))
            except ApiError:
                pass

    def api_mailStatus(self):
        with self._view() as tx:
            addr = tx.get_setting("MAIL_ADDRESS") or ""
        return {"address": addr if self.mail is not None or addr else "", "active": self.mail is not None}

    def api_setMailPassword(self, address, password):
        from . import keychain as _kc
        kc = self._need_keychain()
        addr = self._addr(address)
        pw = "".join(password.split()) if isinstance(password, str) else ""     # Google shows it as "abcd efgh ijkl mnop"
        if not pw:
            raise ApiError("Type the app password Google gave you.")
        if len(pw) > 128:
            raise ApiError("That password is too long to be a Gmail app password.")
        try:
            kc.set(_kc.SERVICE, addr, pw)
        except _kc.KeychainError:
            raise ApiError("macOS did not let soundClaudio use your Keychain, so the password was not saved. "
                           "Your password is probably fine. Unlock the Mac's login keychain (or restart the Mac) and try again.") from None
        if kc.get(_kc.SERVICE, addr) != pw:
            raise ApiError("The Keychain did not keep the password. Nothing was saved.")
        with self._mail_lock:
            with self.store.transaction() as tx:
                tx.set_setting("MAIL_ADDRESS", addr)
            self._swap_mail(self._make_mail(addr))
        return {"saved": True}

    def _swap_mail(self, new):
        """Put a new mail client in place and close the old session (it reconnects by itself if it is ever reused)."""
        old, self.mail = self.mail, new
        if old is not None and old is not new:
            try:
                old.close()
            except Exception:  # noqa: BLE001
                pass

    def api_testMail(self, address):
        from . import imap_client as _imap, keychain as _kc
        addr = self._addr(address)
        kc = self._need_keychain()
        try:
            stored = kc.get(_kc.SERVICE, addr)
        except _kc.KeychainError as e:
            raise ApiError(str(e)) from None
        if not stored:
            raise ApiError("No Gmail app password is saved for this address yet. Type it and press Save password first.")
        client = None
        try:
            client = self._make_mail(addr)
            client.connect()
            client.noop()
        except (_imap.MailError, _kc.KeychainError) as e:       # their texts are scrubbed of the secret by design
            raise ApiError(str(e)) from None
        except OSError:
            raise ApiError("Could not reach Gmail. Check the internet connection and try again.") from None
        finally:
            if client is not None:
                try:
                    client.close()
                except Exception:  # noqa: BLE001
                    pass
        return {"connected": True}

    def api_connectMail(self, address, password):
        """The one button: save the password, log in to Gmail with it, and undo everything if anything goes wrong.
        A refused password never replaces a working one, and never leaves mail half switched on."""
        from . import keychain as _kc
        kc = self._need_keychain()
        addr = self._addr(address)
        with self._mail_lock:
            try:
                prev_pw = kc.get(_kc.SERVICE, addr)                 # None = nothing stored yet
            except _kc.KeychainError:
                raise ApiError("macOS did not let the tracker read the Keychain (allow access when it asks, then try again). "
                               "Nothing was changed.") from None
            with self._view() as tx:
                prev_addr = tx.get_setting("MAIL_ADDRESS") or ""
            prev_mail = self.mail
            try:
                self.api_setMailPassword(addr, password)
                self.api_testMail(addr)
            except BaseException as e:                              # includes surprises: the old state comes back whatever failed
                self._restore_mail(kc, addr, prev_pw, prev_addr, prev_mail)
                if isinstance(e, ApiError):
                    raise ApiError(f"{e} Nothing was changed.") from None
                if isinstance(e, Exception):
                    log.exception("tracker api api_connectMail failed")
                    raise ApiError(f"Gmail could not be checked ({type(e).__name__}). Nothing was changed.") from None
                raise
            return {"connected": True, "address": addr}

    def _restore_mail(self, kc, addr, prev_pw, prev_addr, prev_mail):
        from . import keychain as _kc
        try:
            if prev_pw is not None:
                kc.set(_kc.SERVICE, addr, prev_pw)
            else:
                kc.delete(_kc.SERVICE, addr)
        except _kc.KeychainError:
            pass
        try:
            with self.store.transaction() as tx:
                tx.set_setting("MAIL_ADDRESS", prev_addr)
        except Exception:  # noqa: BLE001
            log.exception("tracker api: could not restore MAIL_ADDRESS")
        new, self.mail = self.mail, prev_mail
        if new is not None and new is not prev_mail:
            try:
                new.close()
            except Exception:  # noqa: BLE001
                pass

    # ------------------------------------------------------------ check mail: preview first, then apply (Gmail is only ever READ)
    SYNC_TOKEN_MINUTES = 30

    def _sync_engine(self):
        from .sync import SyncEngine
        if self._engine is None or self._engine.mail is not self.mail:
            self._engine = SyncEngine(self.store, self.mail, clock=self.clock)
        return self._engine

    def _backfill(self):
        """Who loads a month of history: the sync engine around the real mail client (tests may pass a mail that does it itself)."""
        return self.mail if hasattr(self.mail, "backfill_page") else self._sync_engine()

    def _hang_up(self):
        """Close the Gmail connection after a run: Gmail drops idle ones, and the next run opens a new one."""
        close = getattr(self.mail, "close", None)
        if close:
            close()

    @staticmethod
    def _sync_summary(r):
        cards = []
        for a in ((r.get("planned") or {}).get("links_add") or [])[:20]:
            cards.append({"title": str(a.get("context") or a.get("subject") or "")[:90], "host": str(a.get("host") or "")})
        msg = str(r.get("message") or "")
        if msg.startswith("AuthError"):
            msg = "Gmail does not accept the saved app password. Open Shop settings, press New password and paste a new one."
        return {"status": str(r.get("status") or "error"), "message": msg,
                "counts": dict(r.get("counts") or {}), "cards": cards}

    def _start_sync(self, kind):
        self._need_mail()
        with self._sync_guard:
            if self._sync["state"] == "running":
                raise ApiError("A mail check is already running. Wait for it to finish.")
            self._sync = {"state": "running", "kind": kind, "result": None}
            if kind == "preview":
                self._sync_token = self._sync_token_at = None
        engine, dry = self._sync_engine(), kind == "preview"

        def run():
            try:
                res = self._sync_summary(engine.sync_incremental(dry_run=dry))
            except Exception as e:  # noqa: BLE001  never show mail text from an exception
                log.exception("tracker sync (%s) failed", kind)
                res = {"status": "error", "message": f"The mail check failed ({type(e).__name__}). Nothing was changed.", "counts": {}, "cards": []}
            self._hang_up()
            with self._sync_guard:
                if kind == "preview" and res["status"] == "ok":
                    self._sync_token, self._sync_token_at = secrets.token_hex(8), self.clock()
                if kind == "apply" and res["status"] == "ok":
                    from .sync import LAST_RUN_KEY
                    self.store.set_setting(LAST_RUN_KEY, self._now_iso())
                self._sync = {"state": "done", "kind": kind, "result": res}

        self._sync_thread = threading.Thread(target=run, name="tracker-sync", daemon=True)
        self._sync_thread.start()
        return {"started": True}

    def api_syncPreview(self):
        return self._start_sync("preview")

    def api_syncApply(self, token):
        self._need_mail()
        with self._sync_guard:
            good = (isinstance(token, str) and self._sync_token is not None and secrets.compare_digest(token, self._sync_token))
            if not good:
                raise ApiError("Check for new mail first and look at what it would do, then confirm.")
            if self.clock() - self._sync_token_at > timedelta(minutes=self.SYNC_TOKEN_MINUTES):
                self._sync_token = self._sync_token_at = None
                raise ApiError("That check is out of date. Check for new mail again.")
            self._sync_token = self._sync_token_at = None             # one apply per preview
        return self._start_sync("apply")

    def api_syncStatus(self):
        from .sync import LAST_RUN_KEY
        with self._sync_guard:
            st = dict(self._sync)
            token = self._sync_token if st["state"] == "done" and st["kind"] == "preview" else None
        return {"state": st["state"], "kind": st["kind"], "result": st["result"], "token": token,
                "lastRun": self.store.get_setting(LAST_RUN_KEY) or None}

    def api_backfillPreview(self):
        self._need_mail()
        with self._view() as tx:
            cfg = self._settings(tx)
            state = _bf_start(self._bf_state(tx), self._today())      # nothing is saved here
        win = {"from": state["job"]["from"], "to": state["job"]["to"]}
        out = {"from": win["from"], "to": win["to"], "promoThreads": 0, "newCards": 0, "alreadyOrdered": 0,
               "ordersToLog": 0, "ordersUpdates": 0, "capped": False}
        got = self._backfill().backfill_preview(win, cfg)
        if not isinstance(got, dict):
            raise ApiError("Email access gave an answer the tracker cannot read")
        for k in ("promoThreads", "newCards", "alreadyOrdered", "ordersToLog", "ordersUpdates"):
            if isinstance(got.get(k), int) and not isinstance(got.get(k), bool):
                out[k] = got[k]
        out["capped"] = bool(got.get("capped"))
        return out

    def api_backfillStep(self):
        self._need_mail()
        if not _BF_LOCK.acquire(timeout=10):
            raise ApiError("The tracker is busy (a sync or another load is running). Try again in a minute.")
        try:
            return self._bf_step()
        finally:
            _BF_LOCK.release()

    def _bf_step(self):
        t0, max_page, message, new_run = self._mono(), 0.0, "", False
        with self._view() as tx:
            cfg = self._settings(tx)
            state = _bf_start(self._bf_state(tx), self._today())
            run = self._json_setting(tx, "BACKFILL_RUN", None)
        if not isinstance(run, dict) or run.get("from") != state["job"]["from"] or run.get("to") != state["job"]["to"]:
            run = {"from": state["job"]["from"], "to": state["job"]["to"], "threads": 0, "added": 0, "orders": 0,
                   "skippedThreads": 0, "ordersSkipped": False, "backup": ""}
            new_run = True
            run["backup"] = self.store.backup()["path"]           # a copy of the whole database before the month's first write
        with self.store.transaction() as tx:
            tx.set_setting("BACKFILL_RUN", json.dumps(run))
            self._bf_save(tx, state)                              # a run is open from here on, even if the first page fails
        while state["job"]:
            t1, job = self._mono(), state["job"]
            win = {"from": job["from"], "to": job["to"]}
            start = max(0, job["offset"] - BF_OVERLAP)
            extra = job["offset"] - start
            if job["phase"] in ("promos", "orders"):
                got = self._backfill().backfill_page(job["phase"], win, start, BF_PAGE + extra, extra, cfg)
                if not isinstance(got, dict) or not isinstance(got.get("threads"), int):
                    raise ApiError("Email access gave an answer the tracker cannot read")
                n = max(0, got["threads"])
                event = {"type": "page", "count": n, "pageSize": BF_PAGE}
                if job["phase"] == "promos":
                    run["threads"] += n
                    run["added"] += int(got.get("added") or 0)
                    run["skippedThreads"] += int(got.get("skipped") or 0)
                    text = (f"Promos {_bf_range(win)}: {run['threads']} threads read, {run['added']} new cards"
                            + (f", {run['skippedThreads']} threads skipped (could not be read)" if run["skippedThreads"] else ""))
                else:
                    run["orders"] += int(got.get("logged") or 0)
                    text = f"Orders {_bf_range(win)}: {run['orders']} logged into Releases"
                nxt = _bf_advance(state, event)
                with self.store.transaction() as tx:
                    self._bf_save(tx, nxt)
                    tx.set_setting("BACKFILL_RUN", json.dumps(run))
            else:
                nxt = _bf_advance(state, {"type": "jobAdded"})
                with self.store.transaction() as tx:               # job row + new position together
                    tx.add_job(f"totali-{win['from']}-{win['to']}", "totali", win["from"], win["to"])
                    self._bf_save(tx, nxt)
                    tx.set_setting("BACKFILL_RUN", json.dumps(run))
                text = f"Totali {_bf_range(win)}: job queued for the cloud task"
            state, message = nxt, text
            max_page = max(max_page, self._mono() - t1)
            if self._mono() - t0 + max_page * 1.3 > BF_BUDGET_S:
                break
        finished = not state["job"]
        with self.store.transaction() as tx:
            if finished:
                message = (f"Loaded {_bf_range(run)}: {run['threads']} promo threads read, {run['added']} new cards, "
                           f"{run['orders']} orders logged, totali job queued"
                           + (f"; {run['skippedThreads']} threads skipped (could not be read)" if run["skippedThreads"] else "")
                           + (f"; backup: {run['backup']}" if run["backup"] else ""))
                tx.set_setting("BACKFILL_LAST", json.dumps({"at": self._now_iso(), "added": run["added"], "orders": run["orders"],
                                                           "ordersSkipped": False, "skippedThreads": run["skippedThreads"],
                                                           "backup": run["backup"], "message": message}))
                tx.set_setting("BACKFILL_RUN", "")
            elif new_run and run["backup"]:
                message += f" (backup: {run['backup']})"
            view = self._bf_view(tx, state)
        return {"state": view, "finished": finished, "message": message}
