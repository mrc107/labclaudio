"""Bandcamp album URLs for a batch of Discogs releases, with a cache file (DATA/shelf/bandcamp_cache.json).

    lookup(ids, find, path) -> {discogs_id: {"url": album page URL or None, "reason": str}}

`find(id)` may also raise Ambiguous (reason "ambiguous_title"). Each answer carries "album": the album slug of the URL, or None.
`find(id)` returns the album page URL, "" when the release is not on Bandcamp, or raises when the answer is not certain
(timeout, rate limit). reasons: "ok", "not_on_bandcamp", "release_not_found", "lookup_incomplete" (never cached).
Definite answers are cached: an album URL for good, a "no" for NEGATIVE_DAYS (a release can appear on Bandcamp later).
The cache is only a speed-up: deleting it is always safe. Writes are atomic (temp file + rename).
"""
import json
import os
import re
import tempfile
import threading
import time
from pathlib import Path

NEGATIVE_DAYS = 30
MAX_IDS = 40


class NotFound(Exception):
    """find() raises this when Discogs says the release does not exist (a definite answer)."""


class Ambiguous(Exception):
    """find() raises this when several Bandcamp albums fit the title and none is an exact match (a definite "do not guess")."""


NEGATIVE_REASONS = ("not_on_bandcamp", "release_not_found", "ambiguous_title")
LOCK = threading.Lock()                  # one batch at a time: lookups are slow and paced, and share one cache file
ALBUM_URL = re.compile(r"^https://[a-z0-9-]+\.bandcamp\.com/(album|track)/[a-z0-9_-]+$")


def valid_url(u):
    """Only plain Bandcamp album / track pages (no query, no other host) are ever handed to the cart helper."""
    return isinstance(u, str) and bool(ALBUM_URL.match(u))


def album_of(url):
    """The album slug of a Bandcamp page URL (shown to the user so they see which album goes into the cart), or None."""
    return url.rsplit("/", 1)[-1] if valid_url(url) else None


def load(path):
    try:
        d = json.loads(Path(path).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def save(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def clean_ids(ids):
    out = []
    for i in ids:
        i = re.sub(r"\D", "", str(i))
        if i and i not in out:
            out.append(i)
    return out[:MAX_IDS]


def lookup(ids, find, path, now=time.time):
    ids = clean_ids(ids)
    out = {}
    with LOCK:
        cache = load(path)
        dirty = False
        for rid in ids:
            c = cache.get(rid)
            if isinstance(c, dict):
                if valid_url(c.get("url")):
                    out[rid] = {"url": c["url"], "reason": "ok", "album": album_of(c["url"])}
                    continue
                if c.get("url") is None and now() - float(c.get("at") or 0) < NEGATIVE_DAYS * 86400 and c.get("reason") in NEGATIVE_REASONS:
                    out[rid] = {"url": None, "reason": c["reason"], "album": None}
                    continue
            try:
                url = find(rid)
            except NotFound:
                url, reason = None, "release_not_found"
            except Ambiguous:
                url, reason = None, "ambiguous_title"
            except Exception:
                out[rid] = {"url": None, "reason": "lookup_incomplete", "album": None}
                continue
            else:
                reason = "ok" if url else "not_on_bandcamp"
                if url and not valid_url(url):        # a page that is not a plain Bandcamp album: never offered
                    url, reason = None, "not_on_bandcamp"
            out[rid] = {"url": url or None, "reason": reason, "album": album_of(url) if url else None}
            cache[rid] = {"url": url or None, "reason": reason, "at": now()}
            dirty = True
        if dirty:
            save(path, cache)
    return out
