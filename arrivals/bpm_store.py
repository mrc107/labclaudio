"""Where a BPM came from, and how precise that is. Standard library only.

Every track of records_vN.csv carries `bpm_source`. A better method may replace a worse one, never the other way round, and a
search for a new BPM is only worth doing with methods ranked above the one already there:

    checked     a value you corrected or confirmed after the app questioned it (beats everything)
    rekordbox   analysis of the audio file in Rekordbox (the best; nothing is searched once a track has it)
    beatport    numbers published by the shop
    tap / deejay        tapped along to the record (tap tempo, about +-1 BPM) / deejay.de numbers
    mic / manual        measured with the microphone (off by 5-16% in a test, 2026-12-18) / typed by hand
    field, discodos     your older Discogs field / DiscoDOS entries (origin unknown)
    musicbrainz an archive guess (printed with "~")
    none        no BPM

Change RANK here if you disagree with the order: no code hard-codes it (README.md and arrivals/README.md describe it; update them too).
"""
import csv
import datetime as dt
import os
import re
import shutil
from pathlib import Path

RANK = {"checked": 8, "rekordbox": 7, "beatport": 5, "tap": 4, "deejay": 4, "mic": 3, "manual": 3, "field": 2, "discodos": 2, "musicbrainz": 1, "none": 0}
BEST = RANK["rekordbox"]                  # nothing is searched from here up
PUSH_MIN = RANK["manual"]               # sources precise enough to be written back to the Discogs field (not musicbrainz / old field)
POS_OK = re.compile(r"[A-H]\d*")        # the only positions the Discogs field format ("A1 120") can read back


def rank(src):
    s = (src or "none").strip().lower()
    return RANK.get(s, RANK["field"])   # an unknown label counts like an old entry


def can_replace(new, old):
    """True if a BPM from `new` may overwrite one from `old` (same rank = a fresh measurement of the same kind)."""
    return rank(new) >= rank(old)


def is_better(new, old):
    return rank(new) > rank(old)


def _natural(pos):
    m = re.fullmatch(r"([A-Za-z]*)(\d*)(.*)", pos)
    return (m.group(1), int(m.group(2) or 0), m.group(3))


def _fmt(b):
    return f"{round(float(b), 1):g}"


def _line(pos, v):
    b, src = v if isinstance(v, (tuple, list)) else (v, None)
    return f"{pos} {_fmt(b)}" + (f" {src}" if src else "")


def field_text(bpms):
    """{pos: bpm or (bpm, source)} -> the Discogs field text: one 'A1 120 rekordbox' line per track (the source is the method the BPM
    came from), in track order. Only readable positions are kept."""
    return "\n".join(_line(p, v) for p, v in sorted(bpms.items(), key=lambda kv: _natural(kv[0])) if POS_OK.fullmatch(p))


LINE = re.compile(r"^\s*([A-H]\d*)\s+(\d{2,3}(?:\.\d)?)(?:\s+([a-z]+))?\s*$")   # one "A2 110" or "A2 110 mic" line of the field


def merge_field_text(old, cur, updates):
    """New text of the Discogs BPM field. `cur` = {pos: bpm} that could be read from `old`; `updates` = {pos: (bpm, source)} to set.
    Lines of the field are changed in place and anything else you wrote there (notes, free text) is kept. A field in the old
    positional style (numbers only, no positions) is rewritten as 'A1 120' lines; the caller logs the old text."""
    lines = old.split("\n") if old else []
    if old.strip() and cur and not any(LINE.match(l) for l in lines):
        return field_text({**cur, **updates})
    done = set()
    for i, l in enumerate(lines):
        m = LINE.match(l)
        if m and m.group(1) in updates:
            lines[i] = _line(m.group(1), updates[m.group(1)])
            done.add(m.group(1))
    while lines and not lines[-1].strip():
        lines.pop()
    add = field_text({p: b for p, b in updates.items() if p not in done})
    return "\n".join(lines + ([add] if add else []))


def update_records(path, changes, today=None):
    """changes {(discogs_id, pos): (bpm, source)} -> the rows of the records file are updated where `source` may replace the
    one there. Returns how many rows changed. The first change of the day keeps a timestamped backup; the write is atomic."""
    path = Path(path)
    raw = path.read_text(encoding="utf-8")
    eol = "\r\n" if "\r\n" in raw[:5000] else "\n"
    with open(path, newline="", encoding="utf-8") as fh:
        rd = csv.DictReader(fh)
        header, rows = rd.fieldnames, list(rd)
    n = 0
    for r in rows:
        got = changes.get((r["discogs_id"].strip(), r["pos"].strip()))
        if not got or not r.get("track"):
            continue
        bpm, src = f"{float(got[0]):g}", got[1]
        if (r["bpm"], r["bpm_source"]) != (bpm, src) and (not r["bpm"] or can_replace(src, r["bpm_source"])):
            r["bpm"], r["bpm_source"] = bpm, src
            n += 1
    if not n:
        return 0
    day = (today or dt.date.today()).strftime("%Y%m%d")
    if not list(path.parent.glob(f"{path.name}.bak_{day}_*")):
        shutil.copy2(path, f"{path}.bak_{day}_{dt.datetime.now():%H%M%S}")
    tmp = Path(str(path) + ".tmp")
    with open(tmp, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, header, lineterminator=eol)
        w.writeheader()
        w.writerows(rows)
    os.replace(tmp, path)
    return n


def summary(rows):
    """{discogs_id: {"n": tracks with a title, "have": tracks with a BPM, "worst": source of the least precise track,
    "lo"/"hi": lowest/highest track BPM (1 decimal, None without any), "rpm": the release's rpm text}} from records rows."""
    out = {}
    for r in rows:
        if not r.get("track"):
            continue
        s = out.setdefault(r["discogs_id"], {"n": 0, "have": 0, "worst": None, "lo": None, "hi": None, "rpm": ""})
        s["n"] += 1
        s["rpm"] = s["rpm"] or (r.get("rpm") or "")
        try:
            b = float(str(r.get("bpm") or "").replace(",", "."))
        except ValueError:
            b = 0
        if b > 0:
            s["lo"], s["hi"] = (b if s["lo"] is None else min(s["lo"], b)), (b if s["hi"] is None else max(s["hi"], b))
        src = r.get("bpm_source") if r.get("bpm") else "none"
        s["have"] += bool(r.get("bpm"))
        if s["worst"] is None or rank(src) < rank(s["worst"]):
            s["worst"] = src
    for s in out.values():
        s["lo"], s["hi"] = (None if s[k] is None else round(s[k], 1) for k in ("lo", "hi"))
    return out
