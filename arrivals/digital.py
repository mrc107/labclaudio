#!/usr/bin/env python3
"""Digital collection: which collection tracks / releases are in the Rekordbox library, and in which quality.

    digital.py rb-files --db PATH     internal (run as a CHILD process): Rekordbox tracks as JSON, file name only

Quality, best -> worst: aiff > lossless (WAV, FLAC, ALAC) > mp3_320 (MP3 at 320 kbps or more) > mp3_low (MP3 below 320,
AAC and any other lossy file). A release is the quality of its WORST track when every track is on file, "partial" when only
some are, "missing" when none are, "excluded" when the user said digital is not needed for it (digital_exclude.json).

Rekordbox's master.db is only ever READ, in a child process (sqlcipher3 is compiled code that has crashed whole Pythons),
never while Rekordbox is open, opened `mode=ro&immutable=1`. The result is cached in <data>/shelf/digital_cache.json and
rebuilt only on request (refresh), never on page load. A failed refresh keeps the last good cache.

Matching reuses merge.py's BPM matching (norm / rb_lookup / album_match) with a table of files instead of BPMs; when the
same track is in Rekordbox more than once, the best copy counts.
"""
import argparse
import contextlib
import datetime as dt
import json
import subprocess
import sys
import threading
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
for _p in (str(ROOT), str(ROOT / "shelf")):
    if _p not in sys.path:
        sys.path.append(_p)
import merge as MG                                   # noqa: E402  norm / base / rb_lookup / album_match
import layout as SL                                  # noqa: E402  shelf/layout.py: atomic_write, backup

QUALITIES = ["aiff", "lossless", "mp3_320", "mp3_low"]          # best -> worst
RANK = {q: i for i, q in enumerate(QUALITIES)}
RB_TIMEOUT = 60
# pyrekordbox masterdb.models.FileType: 4 and 6 are both usually .m4a (AAC vs ALAC); 16 = video, 0 = unreadable
CODES = {1: "MP3", 3: "MP4", 4: "AAC", 5: "FLAC", 6: "ALAC", 11: "WAV", 12: "AIFF", 16: "VIDEO"}
EXTS = {".aif": "AIFF", ".aiff": "AIFF", ".wav": "WAV", ".flac": "FLAC", ".mp3": "MP3", ".m4a": "M4A", ".aac": "AAC",
        ".mp4": "MP4", ".alac": "ALAC"}
ALAC_KBPS = 500                                  # an .m4a above this is ALAC whatever its code says (AAC tops out near 320)
LOCK = threading.Lock()                          # one exclusion write at a time


def _int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def file_name(p):
    """The file name alone: no folder ever leaves the child process or reaches the page."""
    return str(p or "").replace("\\", "/").rsplit("/", 1)[-1]


def classify(file_type, kbps=None, name=""):
    """(quality, format) for one Rekordbox file; quality None for video and unknown files (not counted)."""
    ext = Path(file_name(name)).suffix.lower()
    fmt = CODES.get(_int(file_type) or 0) or EXTS.get(ext)
    kbps = _int(kbps)
    if fmt in ("AAC", "M4A") and ext in (".m4a", ".alac", ""):
        fmt = "ALAC" if kbps and kbps >= ALAC_KBPS else "AAC"
    if fmt is None or fmt == "VIDEO":
        return None, fmt or "?"
    if fmt == "AIFF":
        return "aiff", fmt
    if fmt in ("WAV", "FLAC", "ALAC"):
        return "lossless", fmt
    if fmt == "MP3":
        return ("mp3_320" if kbps and kbps >= 320 else "mp3_low"), fmt
    return "mp3_low", fmt                        # AAC, MP4 and other lossy files


# ---------------------------------------------------------------- matching
def build_index(rows):
    """merge.py's lookup tables, the value of each entry being the file's info (a dict, always truthy), best copies first."""
    files = []
    for r in rows:
        if not isinstance(r, dict) or not str(r.get("title") or "").strip():
            continue
        q, fmt = classify(r.get("file_type"), r.get("kbps"), r.get("file"))
        if q is None:
            continue
        files.append((RANK[q], {"quality": q, "format": fmt, "kbps": _int(r.get("kbps")), "path_hint": file_name(r.get("file")),
                                "sample_rate": _int(r.get("sample_rate")), "bit_depth": _int(r.get("bit_depth"))}, r))
    files.sort(key=lambda x: x[0])               # stable: the best copy of a track is found first by every lookup
    full, by_title, by_base, albums = {}, {}, {}, {}
    for _, info, r in files:
        name, a = str(r["title"]), str(r.get("artist") or "")
        n = MG.norm(name)
        full.setdefault((MG.norm(a), n), info)
        by_title.setdefault(n, []).append((a, info))
        by_base.setdefault(MG.base(name), []).append((a, info, n))
        if r.get("album"):
            albums.setdefault(MG.base(str(r["album"])), []).append(
                {"a": a, "n": n, "b": info, "lab": MG.norm(str(r.get("label") or "")), "tn": _int(r.get("track_no")) or 0,
                 "alb": MG.norm(str(r["album"]))})
    return (full, by_title, by_base), albums


def _status(found, total):
    if not found:
        return {"status": "missing", "best": None, "worst": None, "have": 0, "tracks": total}
    qs = sorted((f["quality"] for f in found), key=RANK.get)
    return {"status": qs[-1] if len(found) == total else "partial", "best": qs[0], "worst": qs[-1], "have": len(found), "tracks": total}


def match(records, rows):
    """records = records-CSV rows (discogs_id, artist, release, label, pos, track, track_artist) -> (releases, tracks)."""
    rb, albums = build_index(rows)
    by_rel = {}
    for r in records:
        by_rel.setdefault(str(r.get("discogs_id") or "").strip(), []).append(r)
    by_rel.pop("", None)
    releases, tracks = {}, {}
    for did, rs in by_rel.items():
        named = [r for r in rs if str(r.get("track") or "").strip()]
        head = rs[0]
        alb = MG.album_match({"title": head.get("release") or "", "artist": head.get("artist") or "", "label": head.get("label") or "",
                              "tracks": [(r.get("pos") or "", r["track"], r.get("track_artist") or "") for r in named]}, albums) if named else {}
        found = []
        for i, r in enumerate(named):
            ta, ra = r.get("track_artist") or "", r.get("artist") or ""
            hit = MG.rb_lookup(rb, ta or ra, r["track"]) or (ta and MG.rb_lookup(rb, ra, r["track"])) or alb.get(i)
            if not hit:
                continue
            key = f'{did}|{(r.get("pos") or "").strip() or "#%d" % (i + 1)}'
            if key in tracks:                    # two tracks with the same position: keep both
                key += f"#{i + 1}"
            tracks[key] = dict(hit)
            found.append(hit)
        releases[did] = _status(found, len(named))
    return releases, tracks


def build(records, rows, now=None):
    releases, tracks = match(records, rows)
    return {"ok": True, "built_at": now or dt.datetime.now().isoformat(timespec="seconds"), "source": "rekordbox", "error": None,
            "releases": releases, "tracks": tracks}


# ---------------------------------------------------------------- files: cache + exclusions
def cache_path(data):
    return Path(data) / "shelf" / "digital_cache.json"


def exclude_path(data):
    return Path(data) / "shelf" / "digital_exclude.json"


def empty(error):
    return {"ok": True, "built_at": None, "source": "none", "error": error, "releases": {}, "tracks": {}}


def load_cache(data):
    try:
        d = json.loads(cache_path(data).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) and isinstance(d.get("releases"), dict) and isinstance(d.get("tracks"), dict) else None
    except (OSError, ValueError):
        return None


def save_cache(data, d):
    SL.atomic_write(cache_path(data), json.dumps(d, ensure_ascii=False))     # derived data: rebuilt any time, no backup


def load_exclusions(data):
    try:
        ids = json.loads(exclude_path(data).read_text(encoding="utf-8")).get("ids", [])
        return [str(i) for i in ids if str(i).isdigit()] if isinstance(ids, list) else []
    except (OSError, ValueError, AttributeError):
        return []


def set_excluded(data, ids, exclude=True):
    """Add (exclude=True) or remove ids; backup + atomic write; nothing written when nothing changes. Returns the sorted list."""
    with LOCK:
        cur = set(load_exclusions(data))
        new = (cur | set(ids)) if exclude else (cur - set(ids))
        out = sorted(new, key=lambda s: (len(s), s))
        if new != cur:
            SL.backup(exclude_path(data))
            SL.atomic_write(exclude_path(data), json.dumps({"ids": out}, indent=1))
        return out


def view(data):
    """What GET /shelves/digital answers: the cache (or an empty answer saying why) with the exclusions applied."""
    d = load_cache(data) or empty("Digital collection not checked yet: press Refresh (Rekordbox must be closed).")
    rels = dict(d["releases"])
    for i in load_exclusions(data):
        rels[i] = dict(rels.get(i) or {"best": None, "worst": None, "have": 0, "tracks": 0}, status="excluded")
    return dict(d, ok=True, releases=rels)


def load_records(path):
    import csv
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def refresh(data, records_path, db, now=None):
    """Re-read Rekordbox (child process) and rebuild the cache. A failure keeps the last good cache (marked stale)."""
    if not records_path or not Path(records_path).exists():
        err, rows = "No records file yet: the digital check needs your collection's tracks first.", None
    else:
        rows, err = read_rekordbox(db)
    if rows is None:
        old = load_cache(data)
        if old is None:
            return dict(view(data), source="none", error=err, built_at=None)
        return dict(view(data), error=err, stale=True)
    save_cache(data, build(load_records(records_path), rows, now))
    return view(data)


# ---------------------------------------------------------------- the Rekordbox read (parent + child)
def rekordbox_running():
    try:
        return bool(subprocess.run(["pgrep", "-x", "rekordbox"], capture_output=True, text=True, timeout=10).stdout.strip())
    except (OSError, subprocess.TimeoutExpired):           # no pgrep: the read itself is still read-only (immutable)
        return False


def read_rekordbox(db, timeout=RB_TIMEOUT):
    """(rows, None) or (None, a reason the page can show). Never raises for a crash, hang or bad answer of the child."""
    if rekordbox_running():
        return None, "Rekordbox is open: close it, then refresh (its library is only read while it is closed)."
    if not db or not Path(db).exists():
        return None, f"Rekordbox database not found ({db or 'no [paths] rekordbox_db set'})."
    try:
        p = subprocess.run([sys.executable, "-X", "faulthandler", str(Path(__file__).resolve()), "rb-files", "--db", str(db)],
                           capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return None, f"The Rekordbox database took over {timeout} s to read."
    if p.returncode != 0 or not p.stdout.strip():
        why = f"signal {-p.returncode}" if p.returncode < 0 else f"exit {p.returncode}"
        return None, f"The Rekordbox database could not be read ({why}). {p.stderr.strip()[-500:]}".strip()
    try:
        d = json.loads(p.stdout)
        if d is not None and not isinstance(d.get("rows"), list):
            raise ValueError
    except (ValueError, AttributeError):
        return None, "The Rekordbox reader gave an unreadable answer."
    if d is None:
        msgs = [ln.lstrip("! ").strip() for ln in p.stderr.splitlines() if ln.startswith("!")]
        return None, " ".join(msgs) or "Rekordbox could not be read."
    return d["rows"], None


SQL = """select c.Title, a.Name, al.Name, l.Name, c.TrackNo, c.FileType, c.BitRate, c.SampleRate, c.BitDepth, c.FileNameL, c.FolderPath
         from djmdContent c left join djmdArtist a on a.ID=c.ArtistID left join djmdAlbum al on al.ID=c.AlbumID
         left join djmdLabel l on l.ID=c.LabelID where coalesce(c.rb_local_deleted, 0)=0"""


def rows_from_connection(con):
    out = []
    for title, art, alb, lab, tn, ft, br, sr, bd, fname, folder in con.execute(SQL):
        out.append({"title": title or "", "artist": art or "", "album": alb or "", "label": lab or "", "track_no": _int(tn) or 0,
                    "file_type": _int(ft), "kbps": _int(br), "sample_rate": _int(sr), "bit_depth": _int(bd),
                    "file": file_name(fname or folder)})
    return out


def rb_files_here(db):
    """The child's read (messages start with "!", go to stderr). None when Rekordbox cannot be read."""
    try:
        import sqlcipher3
        from pyrekordbox.masterdb.database import BLOB
        from pyrekordbox.utils import deobfuscate
    except ImportError:
        print("! pyrekordbox not installed in this Python: no digital collection check")
        return None
    try:
        con = sqlcipher3.connect(f"file:{db}?mode=ro&immutable=1", uri=True)
        con.execute(f"PRAGMA key='{deobfuscate(BLOB)}'")
        return rows_from_connection(con)
    except Exception as e:                       # a wrong key, a newer schema, a junk file: say so, never a traceback
        print(f"! The Rekordbox database could not be read ({e.__class__.__name__}: {e})")
        return None


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    rf = sub.add_parser("rb-files", help="internal: Rekordbox tracks + file type / bit rate as JSON (run in a child process)")
    rf.add_argument("--db", required=True, help="master.db to read (read-only)")
    a = p.parse_args(argv)
    with contextlib.redirect_stdout(sys.stderr):
        rows = rb_files_here(a.db)
    sys.stdout.write(json.dumps(None if rows is None else {"rows": rows}))


if __name__ == "__main__":
    main()
