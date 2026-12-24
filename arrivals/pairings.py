"""Good pairings for "What next?": two tracks the DJ marked as mixing well, kept in <data>/pairings.json.
Format {"version":1,"pairs":[{"a":"<release id>|<pos>","b":"<release id>|<pos>","at":"YYYY-MM-DD"}]}.
A pairing works both ways: stored once with a < b (as strings). A missing file is no pairs; a damaged file is never overwritten."""
import datetime as dt
import json
import re
import shutil
import threading
from pathlib import Path

LOCK = threading.Lock()                       # one write at a time
KEY = re.compile(r"^(\d+)\|(.{1,12})$", re.S)  # release id (digits) | position (1 to 12 characters)


def path(data):
    return Path(data) / "pairings.json"


def _bad(p, why):
    return ValueError(f"pairings.json ({p}) cannot be read ({why}); it was left as it is. Fix or move it, then try again.")


def load(data):
    """The list of pairs. [] when the file is missing; ValueError in plain words when it is damaged."""
    p = path(data)
    if not p.exists():
        return []
    try:
        j = json.loads(p.read_text(encoding="utf-8"))
        pairs = j["pairs"]
        if not isinstance(pairs, list) or not all(isinstance(x, dict) and all(isinstance(x.get(k), str) and KEY.match(x[k] if k != "at" else "0|x") for k in ("a", "b")) for x in pairs):
            raise TypeError("wrong shape")
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise _bad(p, e.__class__.__name__) from None
    return [{"a": x["a"], "b": x["b"], "at": str(x.get("at", ""))} for x in pairs]


def clean_key(k):
    if not isinstance(k, str) or not KEY.match(k) or not k.split("|", 1)[0].isascii():
        raise ValueError("a track is written as <release id>|<position>: digits, a bar, then 1 to 12 characters")
    return k


def _backup_once_a_day(p, today):
    day = today.strftime("%Y%m%d")
    if p.exists() and not list(p.parent.glob(f"{p.name}.bak_{day}_*")):
        shutil.copy2(p, f"{p}.bak_{day}_{dt.datetime.now():%H%M%S}")


def mark(data, a, b, on, today=None):
    """Mark (on) or unmark a pairing; returns the new list. ValueError for a bad key, a == b or a damaged file."""
    a, b = clean_key(a), clean_key(b)
    if a == b:
        raise ValueError("a track cannot be paired with itself")
    a, b = sorted((a, b))
    today = today or dt.date.today()
    with LOCK:
        pairs = load(data)                    # raises before anything is written when the file is damaged
        has = any(x["a"] == a and x["b"] == b for x in pairs)
        if on and not has:
            pairs.append({"a": a, "b": b, "at": today.isoformat()})
        elif not on and has:
            pairs = [x for x in pairs if not (x["a"] == a and x["b"] == b)]
        else:
            return pairs
        p = path(data)
        p.parent.mkdir(parents=True, exist_ok=True)
        _backup_once_a_day(p, today)
        import layout as SL                   # shelf/layout.py: atomic_write (.tmp + os.replace), as /shelves/move does
        SL.atomic_write(p, json.dumps({"version": 1, "pairs": pairs}, ensure_ascii=False, indent=1) + "\n")
        return pairs
