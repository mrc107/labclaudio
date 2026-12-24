#!/usr/bin/env python3
"""New records -> Discogs collection -> track data + BPM -> shelf labels, in one flow.

    arrivals.py find "Artist - Title" [--catno X] [--barcode N]   suggest Discogs releases (changes nothing)
    arrivals.py add RELEASE_ID ... [--yes]                       add to the Discogs collection (dry run without --yes)
    arrivals.py run [--since YYYY-MM-DD]                          new records in the collection -> batch folder:
                                                                  tracks + BPM, records_vN+1.csv, shelf plan, labels PDF

Discogs token: env DISCOGS_TOKEN, else `discogs_token:` in the token_file of labclaudio.toml (older: ~/.discodos/config.yaml).
BPM per track, the most precise method wins (bpm_store.RANK): Rekordbox analysis (master.db, read-only) > Beatport
> tap tempo = deejay.de numbers > microphone = typed by hand (bpm_overrides.csv) > your Discogs "BPM" collection field
> MusicBrainz + AcousticBrainz (marked "~" on the label; only tried when nothing else exists).
A track that already has a BPM is only searched with methods ranked above the one it has (a Rekordbox BPM is never searched again),
and a better BPM is written back to the records file and to the Discogs field.
Nothing already written is changed: records_vN.csv stays, a new records_vN+1.csv is written next to it,
the shelf plan is backed up before the new rows go in, and every file is written .tmp -> rename.
"""
import argparse
import csv
import datetime as dt
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent                                   # ~/Documents/labels
sys.path[:0] = [str(HERE), str(ROOT), str(ROOT / "shelf"), str(ROOT / "wide89" / "release")]   # release/: rpm_sides (stdlib only)
import bpm_store as BS                               # noqa: E402  BPM source ranking
import merge as MG                                   # noqa: E402  norm/toks/rb_lookup/fold/rpm_of/album_match
import tempo_profile as TP                          # noqa: E402  learned tempo guide per style
import labclaudio_config as C                        # noqa: E402  per-person / per-machine settings (labclaudio.toml)
import demo  # noqa: E402  the demo copy: Discogs is answered from the files that came with it

USER = os.environ.get("DISCOGS_USER") or C.get("discogs", "user")
UA = C.get("discogs", "user_agent")
API = "https://api.discogs.com"
DATA = C.DATA                                       # your data (= ROOT unless LABCLAUDIO_DATA / [paths] data say otherwise)
BATCHES = DATA / "arrivals" / "batches"
STATE = DATA / "arrivals" / "state.json"
OVERRIDES = DATA / "arrivals" / "bpm_overrides.csv"
FIELD_LOG = DATA / "arrivals" / "bpm_field_log.csv"      # every Discogs BPM-field text we replaced: time, release, instance, old, new
SHELF_PLAN = DATA / "shelf" / "shelf_plan.csv"
SHEET = C.data_path("paths", "sheet")   # optional; relative = in the data folder, else (older setups) in the program folder
if not SHEET.exists() and (C.path("paths", "sheet")).exists():
    SHEET = C.path("paths", "sheet")
RPM_SIDES = DATA / "rpm_sides.csv"      # side speeds of "33/45" releases (rpm_sides.FILE)
try:
    for _d in ("arrivals", "shelf"):                   # a fresh data folder: overrides/state/caches and the shelf plan go here
        (DATA / _d).mkdir(parents=True, exist_ok=True)
except OSError:
    pass
NEW_SECTION = C.get("labels", "new_section")
OLD_SECTION = C.get("labels", "old_section")      # older collection releases labelled from the Collection page
COLS = ["discogs_id", "artist", "release", "label", "catno", "genres", "styles", "country",
        "country_code", "year", "rpm", "slowit", "pos", "track_artist", "track", "bpm",
        "bpm_at_33", "bpm_source"]


# ---------- small helpers ----------
def atomic_write_csv(path, header, rows):
    tmp = Path(str(path) + ".tmp")
    with open(tmp, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)
    os.replace(tmp, path)


def backup(path):
    dst = Path(f"{path}.bak_{dt.datetime.now():%Y%m%d_%H%M%S}")
    shutil.copy2(path, dst)
    return dst


newest_records = C.newest_records                      # one shared helper (doctor.py uses it too)


def clean_name(s):
    """Discogs disambiguation: 'Void Control (2)' -> 'Void Control'."""
    return re.sub(r"\s*\(\d+\)$", "", (s or "").strip())


def join_artists(arts):
    out = ""
    for a in arts or []:
        out += clean_name(a.get("anv") or a.get("name"))
        j = (a.get("join") or "").strip()
        out += f" {j} " if j and j != "," else (", " if j == "," else "")
    return re.sub(r"\s+", " ", out).strip(" ,")


# ---------- Discogs ----------
def token():
    if os.environ.get("DISCOGS_TOKEN"):
        return os.environ["DISCOGS_TOKEN"]
    cfg = C.path("discogs", "token_file")
    for f in (cfg, Path("~/.discodos/config.yaml").expanduser()):       # the DiscoDOS file is an older place, still read
        if f.exists():
            m = re.search(r"^\s*discogs_token:\s*['\"]?([A-Za-z0-9]+)", f.read_text(), re.M)
            if m:
                return m.group(1)
    sys.exit(f"No Discogs token: set DISCOGS_TOKEN or add discogs_token to {cfg}")


def _ssl_context():
    """TLS context for Discogs/MusicBrainz. The python.org Python on an old Mac has no root certificates until you run its
    'Install Certificates' step; certifi (in legacy/requirements.txt) makes that unnecessary. None = the default."""
    try:
        import certifi
        import ssl
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return None


CTX = _ssl_context()
_last = [0.0]


def discogs(path, method="GET", params=None, body=None):
    """One Discogs API call, paced to stay under 60 requests/minute. The demo copy is answered from its own files instead."""
    if demo.ON:
        return demo.discogs(path, method, DATA)
    wait = 1.1 - (time.time() - _last[0])
    if wait > 0:
        time.sleep(wait)
    url = API + path + ("?" + urllib.parse.urlencode(params) if params else "")
    headers = {"User-Agent": UA, "Authorization": f"Discogs token={token()}"}
    if body is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, method=method, headers=headers,
                                 data=json.dumps(body).encode() if body is not None else None)
    with urllib.request.urlopen(req, timeout=30, context=CTX) as r:
        _last[0] = time.time()
        body = r.read()
    return json.loads(body) if body else {}


def collection_since(since):
    if not USER:
        sys.exit("No Discogs username: set discogs.user in labclaudio.toml (see labclaudio.example.toml) or DISCOGS_USER")
    """Collection items added on/after `since` (YYYY-MM-DD), newest first."""
    out, page = [], 1
    while True:
        d = discogs(f"/users/{USER}/collection/folders/0/releases",
                    params={"sort": "added", "sort_order": "desc", "per_page": 100, "page": page})
        for it in d["releases"]:
            if it["date_added"][:10] < since:
                return out
            out.append(it)
        if page >= d["pagination"]["pages"]:
            return out
        page += 1


def collection_page(page=1, per_page=100):
    """One page of the whole collection, newest additions first, with the BPM state of each release from the newest records file.
    -> {"items": [...], "page", "pages", "total"}. Read-only."""
    d = discogs(f"/users/{USER}/collection/folders/0/releases",
                params={"sort": "added", "sort_order": "desc", "per_page": per_page, "page": page})
    rec = newest_records()
    info = BS.summary(csv.DictReader(open(rec, newline="", encoding="utf-8"))) if rec else {}
    items = []
    for it in d.get("releases", []):
        bi = it["basic_information"]
        lab = (bi.get("labels") or [{}])[0]
        st = info.get(str(it["id"]))
        items.append({"id": str(it["id"]), "added": it["date_added"][:10], "artist": join_artists(bi.get("artists")),
                      "title": bi.get("title", ""), "label": clean_name(lab.get("name")), "catno": lab.get("catno", ""),
                      "year": bi.get("year") or "", "recorded": st is not None,
                      "tracks": st["n"] if st else 0, "with_bpm": st["have"] if st else 0,
                      "worst": st["worst"] if st else None,
                      "lo": st["lo"] if st else None, "hi": st["hi"] if st else None, "rpm": st["rpm"] if st else "", "best": bool(st) and BS.rank(st["worst"]) >= BS.BEST})
    pg = d.get("pagination", {})
    return {"items": items, "page": pg.get("page", page), "pages": pg.get("pages", 1), "total": pg.get("items", len(items))}


def instances_of(rid):
    """Collection items of one release looked up by id (same shape as collection_since's), however long ago it was added."""
    return discogs(f"/users/{USER}/collection/releases/{rid}").get("releases", [])


def instances_for(rid):
    """Collection copies of a release; for a release NOT in the collection, one stand-in copy built from the release data
    (standalone=True: no notes, so no Discogs BPM field; it is added to Discogs only if the user confirms at the end, see collect()). [] when Discogs does not know the id.
    Only a 404 means "unknown": a timeout, 429 or 5xx is raised, so an owned record never silently becomes a stand-in."""
    def gone(e):
        return isinstance(e, urllib.error.HTTPError) and e.code == 404
    try:
        have = instances_of(rid)
    except Exception as e:
        if not gone(e):
            raise
        have = []
    if have:
        return have
    try:
        rel = discogs(f"/releases/{rid}")
    except Exception as e:
        if not gone(e):
            raise
        return []
    return [{"id": rel["id"], "standalone": True, "instance_id": None, "folder_id": None, "notes": [],
             "date_added": dt.datetime.now().isoformat(timespec="seconds"),
             "basic_information": {"labels": rel.get("labels") or [], "artists": rel.get("artists") or []}}]


_FID = {}


def bpm_field_id():
    if "id" not in _FID:                              # one lookup per run
        _FID["id"] = next((f["id"] for f in discogs(f"/users/{USER}/collection/fields").get("fields", [])
                           if f["name"].strip().lower() == "bpm"), None)
    return _FID["id"]


# ---------- release -> rows ----------
_CC = None


def country_code(country):
    global _CC
    if _CC is None:
        _CC = {}
        rec = newest_records()
        if rec:                                    # learn from the existing data first (UK->GB, Europe->EU ...)
            for r in csv.DictReader(open(rec, newline="", encoding="utf-8")):
                if r["country"] and r["country_code"]:
                    _CC.setdefault(r["country"], r["country_code"])
        iso = ROOT / "ISO_Country_Codes.csv"
        if iso.exists():
            for row in list(csv.reader(open(iso, encoding="utf-8")))[1:]:
                if len(row) >= 2:
                    _CC.setdefault(row[0].strip(), row[1].strip())
        for name, code in DISCOGS_REGIONS.items():  # Discogs names not in the ISO list (fresh installs have no records)
            _CC.setdefault(name, code)
    return _CC.get(country or "", "")


DISCOGS_REGIONS = {
    "UK": "GB", "US": "US", "Europe": "EU", "Worldwide": "WW", "Scandinavia": "SCAN",
    "UK & Europe": "EU", "USA & Canada": "USA", "USA & Europe": "USA", "UK, Europe & US": "EU",
    "UK & Ireland": "UK", "UK & France": "UK", "Hong Kong": "HK", "Kosovo": "KOS", "Macedonia": "MAC",
}


def flat_tracks(tracklist):
    out = []
    for t in tracklist:
        if t.get("type_") == "index" and t.get("sub_tracks"):
            out += flat_tracks(t["sub_tracks"])
        elif t.get("type_", "track") == "track":
            out.append(t)
    return out


def release_rows(rel, inst):
    """Records-CSV rows (bpm empty) for one release; label/catno from the collection instance."""
    bi = inst["basic_information"]
    artist = join_artists(rel.get("artists")) or join_artists(bi.get("artists"))
    lab = (bi.get("labels") or rel.get("labels") or [{}])[0]
    fmt = " ".join([f.get("name", "") + " " + " ".join(f.get("descriptions", []))
                    for f in rel.get("formats", [])])
    head = dict(discogs_id=str(rel["id"]), artist=artist, release=rel.get("title", ""),
                label=clean_name(lab.get("name")), catno=lab.get("catno", ""),
                genres="; ".join(rel.get("genres", [])), styles="; ".join(rel.get("styles", [])),
                country=rel.get("country", ""), country_code=country_code(rel.get("country")),
                year=str(rel.get("year") or ""), rpm=MG.rpm_of(fmt), slowit="")
    rows = []
    for t in flat_tracks(rel.get("tracklist", [])):
        ta = join_artists(t.get("artists"))
        rows.append(dict(head, pos=t.get("position", ""), track=t.get("title", ""),
                         track_artist=ta if ta and ta != artist else "", bpm="", bpm_at_33="",
                         bpm_source="none"))
    return rows or [dict(head, pos="", track="", track_artist="", bpm="", bpm_at_33="", bpm_source="none")]


# ---------- BPM sources ----------
RB_DB = C.path("paths", "rekordbox_db")


_RB = []


def rekordbox_index():
    """merge.py's lookup tables, filled from master.db (read-only). None if unavailable. Built once per run."""
    if not _RB:
        _RB.append(_rekordbox_index())
    return _RB[0]


def _rekordbox_index():
    """Read master.db in a CHILD process: sqlcipher3 is compiled code, and on some Macs it crashes the whole Python
    (a tester's service died on every BPM-editor request, no reply, nothing in the log). A crash or hang there now only
    skips Rekordbox as a BPM source."""
    if subprocess.run(["pgrep", "-x", "rekordbox"], capture_output=True, text=True).stdout.strip():
        print("! Rekordbox is open: skipping it as a BPM source (close it and re-run for those BPMs)")
        return None
    if not RB_DB.exists():
        return None
    try:
        p = subprocess.run([sys.executable, "-X", "faulthandler", str(Path(__file__).resolve()), "rb-index", "--db", str(RB_DB)],
                           capture_output=True, text=True, timeout=RB_TIMEOUT)
    except subprocess.TimeoutExpired:
        print(f"! Rekordbox database took over {RB_TIMEOUT} s to read: skipping Rekordbox", flush=True)
        return None
    if p.returncode != 0 or not p.stdout.strip():
        why = f"signal {-p.returncode}" if p.returncode < 0 else f"exit {p.returncode}"
        print(f"! Rekordbox database could not be read ({why}): skipping Rekordbox. {p.stderr.strip()[-1500:]}", flush=True)
        return None
    try:
        idx = rb_index_from_json(p.stdout)
    except (ValueError, KeyError, TypeError) as e:
        print(f"! Rekordbox reader gave an unreadable answer ({e.__class__.__name__}): skipping Rekordbox", flush=True)
        return None
    if idx is None:                                    # the child's own "!" lines (Rekordbox open, pyrekordbox missing, ...)
        for line in p.stderr.splitlines():
            if line.startswith("!"):
                print(line, flush=True)
    return idx


RB_TIMEOUT = 60


def rb_index_to_json(idx):
    """The index (tuple keys, tuples) + merge.ALBUMS as JSON for the parent process."""
    if idx is None:
        return json.dumps(None)
    full, by_title, by_base = idx
    return json.dumps({"full": [[a, n, b] for (a, n), b in full.items()], "by_title": by_title, "by_base": by_base,
                       "albums": MG.ALBUMS})


def rb_index_from_json(text):
    d = json.loads(text)
    if d is None:
        return None
    MG.ALBUMS.clear()
    MG.ALBUMS.update(d["albums"])
    return ({(a, n): b for a, n, b in d["full"]},
            {k: [tuple(x) for x in v] for k, v in d["by_title"].items()},
            {k: [tuple(x) for x in v] for k, v in d["by_base"].items()})


def _rekordbox_index_here():
    """The actual read (runs in the child: `arrivals.py rb-index`)."""
    try:
        import sqlcipher3
        from pyrekordbox.masterdb.database import BLOB
        from pyrekordbox.utils import deobfuscate
    except ImportError:
        print("! pyrekordbox not installed in this Python: skipping Rekordbox")
        return None
    con = sqlcipher3.connect(f"file:{RB_DB}?mode=ro&immutable=1", uri=True)
    con.execute(f"PRAGMA key='{deobfuscate(BLOB)}'")
    sql = """select c.Title, a.Name, c.BPM/100.0, al.Name, l.Name, c.TrackNo from djmdContent c
             left join djmdArtist a on a.ID=c.ArtistID left join djmdAlbum al on al.ID=c.AlbumID
             left join djmdLabel l on l.ID=c.LabelID where c.rb_local_deleted=0 and c.BPM>0"""
    full, by_title, by_base = {}, {}, {}
    MG.ALBUMS.clear()
    for name, art, bpm, alb, lab, tn in con.execute(sql):
        if not name:
            continue
        b, a = round(float(bpm), 1), art or ""
        full.setdefault((MG.norm(a), MG.norm(name)), b)
        by_title.setdefault(MG.norm(name), []).append((a, b))
        by_base.setdefault(MG.base(name), []).append((a, b, MG.norm(name)))
        if alb:
            MG.ALBUMS.setdefault(MG.base(alb), []).append(
                {"a": a, "n": MG.norm(name), "b": b, "lab": MG.norm(lab), "tn": int(tn or 0), "alb": MG.norm(alb)})
    return full, by_title, by_base


def load_overrides(path=None):
    path = path or OVERRIDES                          # looked up at call time so tests can point it elsewhere
    out = {}
    if path.exists():
        for r in csv.DictReader(open(path, newline="", encoding="utf-8")):
            if r.get("bpm"):
                out[(r["discogs_id"].strip(), r["pos"].strip())] = (float(r["bpm"]), r.get("source") or "manual")
    return out


def field_bpms(inst, fid, rows):
    """Your Discogs 'BPM' collection field, per position: {pos: bpm}."""
    return {p: b for p, (b, _) in field_entries(inst, fid, rows).items()}


def field_entries(inst, fid, rows):
    """Your Discogs 'BPM' collection field, per position, using merge.py's parsing rules: {pos: (bpm, source)}.
    A line is `A1 120` or `A1 120 rekordbox` (the method); without a method the source is "field" (origin unknown)."""
    if not fid:
        return {}
    val = next((n["value"] for n in inst.get("notes") or [] if n["field_id"] == fid), "")
    if not val:
        return {}
    out = {}
    for line in val.split("\n"):                     # "A2 110" lines
        m = BS.LINE.match(line)
        if m:
            out[m.group(1)] = (float(m.group(2)), m.group(3) or "field")
    if not out:
        for r, b in zip(rows, MG.field_bpms(val, len(rows))):
            if b:
                out[r["pos"]] = (b, "field")
    return out


def musicbrainz_bpm(artist, title):
    """Best-effort: MusicBrainz recording -> AcousticBrainz rhythm.bpm. Archive data (pre-2022) only."""
    q = f'recording:"{title}" AND artist:"{artist}"'
    try:
        time.sleep(1.1)
        url = "https://musicbrainz.org/ws/2/recording?" + urllib.parse.urlencode({"query": q, "fmt": "json", "limit": 5})
        d = json.load(urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=20, context=CTX))
        ids = [r["id"] for r in d.get("recordings", []) if r.get("score", 0) >= 95
               and MG.toks(artist) & MG.toks(" ".join(c.get("name", "") for c in r.get("artist-credit", [])))]
        if not ids:
            return None
        url = "https://acousticbrainz.org/api/v1/low-level?" + urllib.parse.urlencode(
            {"recording_ids": ";".join(ids[:5]), "features": "rhythm.bpm"})
        d = json.load(urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=20, context=CTX))
        for mbid in ids:
            b = (d.get(mbid) or {}).get("0", {}).get("rhythm", {}).get("bpm")
            if b:
                return round(float(b), 1)
    except Exception as e:                              # offline / rate-limited: just no BPM
        print(f"  musicbrainz: {e.__class__.__name__} for {artist} - {title}")
    return None


USER_SET = {"checked", "tap", "manual"}      # BPMs the user tapped, typed or confirmed: kept exactly as entered


def as_entered(b, src, styles):
    """A machine estimate (mic, MusicBrainz, old field...) is folded to half / double towards the style's usual tempo;
    a BPM the user entered never is (bug 2026-12-19: a tapped 125 became 62.5 for a Dub release).
    Machine values fold towards the learned guide of the styles (tempo_profile), else the built-in rule."""
    return b if (src or "").lower() in USER_SET else TP.fold(b, styles, profile())


def profile():
    """The learned tempo guide (rebuilt only when the records file or bpm_overrides.csv changes). {} if it cannot be built."""
    def rows():
        rec = newest_records()
        return list(csv.DictReader(open(rec, newline="", encoding="utf-8"))) if rec else []
    try:
        return TP.current(newest_records(), OVERRIDES, rows, load_overrides)
    except Exception:
        return {}


def styles_of(r):
    return [x.strip() for x in (r["styles"] + ";" + r["genres"]).split(";") if x.strip()]


def rekordbox_bpms(rows, rb):
    """{row index: BPM folded to the styles} for the tracks of ONE release that Rekordbox knows."""
    if not rb:
        return {}
    styles = styles_of(rows[0])
    alb = MG.album_match({"title": rows[0]["release"], "artist": rows[0]["artist"], "label": rows[0]["label"],
                          "tracks": [(r["pos"], r["track"], r["track_artist"]) for r in rows]})
    out = {}
    for i, r in enumerate(rows):
        if not r["track"]:
            continue
        art = r["track_artist"] or r["artist"]
        b = MG.rb_lookup(rb, art, r["track"]) or (r["track_artist"] and MG.rb_lookup(rb, r["artist"], r["track"])) or alb.get(i)
        if b:
            out[i] = MG.fold(b, styles)
    return out


def fill_bpm(rows, inst, fid, rb, overrides, use_mb=True):
    """BPM of a release seen for the first time: every source is asked, the most precise answer wins (ties: field, Rekordbox,
    overrides, in that order). MusicBrainz, the least precise, is only asked when nothing else answered."""
    styles = styles_of(rows[0])
    field = field_entries(inst, fid, rows)
    from_rb = rekordbox_bpms(rows, rb)
    for i, r in enumerate(rows):
        if not r["track"]:
            continue
        cands = []
        if field.get(r["pos"]):
            cands.append(field[r["pos"]])             # (bpm, the method recorded in the field, or "field")
        if i in from_rb:
            cands.append((from_rb[i], "rekordbox"))
        if (r["discogs_id"], r["pos"]) in overrides:
            b, src = overrides[(r["discogs_id"], r["pos"])]
            cands.append((as_entered(b, src, styles), src))
        bpm, src = max(cands, key=lambda c: BS.rank(c[1])) if cands else (None, "none")
        if not bpm and use_mb:
            b = musicbrainz_bpm(r["track_artist"] or r["artist"], r["track"])
            bpm, src = (MG.fold(b, styles), "musicbrainz") if b else (None, "none")
        r["bpm"], r["bpm_source"] = (f"{bpm:g}", src) if bpm else ("", "none")
    return rows


def upgrade_rows(rows, rb):
    """Recorded rows: ask Rekordbox, the only automatic method above the others, for every track not yet at the best level.
    Rows are updated in place; returns {(discogs_id, pos): (bpm, "rekordbox")}. No Rekordbox -> nothing happens."""
    if not rb:
        return {}
    by = {}
    for r in rows:
        by.setdefault(r["discogs_id"], []).append(r)
    changes = {}
    for did, rs in by.items():
        if all(BS.rank(r["bpm_source"] if r["bpm"] else "none") >= BS.BEST for r in rs if r["track"]):
            continue                                      # nothing to improve here: no lookup at all
        for i, b in rekordbox_bpms(rs, rb).items():
            r = rs[i]
            if BS.is_better("rekordbox", r["bpm_source"] if r["bpm"] else "none"):
                r["bpm"], r["bpm_source"] = f"{b:g}", "rekordbox"
                changes[(did, r["pos"])] = (f"{b:g}", "rekordbox")
    return changes


def needs_search(rows):
    """True if any track could still get a more precise BPM (so opening Rekordbox is worth it)."""
    return any(r["track"] and BS.rank(r["bpm_source"] if r["bpm"] else "none") < BS.BEST for r in rows)


def write_field(rid, updates, rows):
    """Write {pos: (bpm, source)} into the Discogs 'BPM' field of every copy of the release (merged with what is there; the old text is kept
    in bpm_field_log.csv). Returns a short status text; never raises."""
    try:
        updates = {p: b for p, b in updates.items() if BS.POS_OK.fullmatch(p)}
        if not updates:
            return "nothing to write (positions the field cannot hold)"
        fid = bpm_field_id()
        if not fid:
            return "your Discogs collection has no BPM field"
        insts = discogs(f"/users/{USER}/collection/releases/{rid}").get("releases", [])
        if not insts:
            return "not in your Discogs collection"
        done = 0
        for inst in insts:
            cur = field_bpms(inst, fid, rows)
            old = next((n["value"] for n in inst.get("notes") or [] if n["field_id"] == fid), "")
            text = BS.merge_field_text(old, cur, {p: (float(b), src) for p, (b, src) in updates.items()})
            if text.strip() == old.strip():
                continue
            with open(FIELD_LOG, "a", newline="", encoding="utf-8") as fh:
                csv.writer(fh).writerow([dt.datetime.now().isoformat(timespec="seconds"), rid, inst.get("instance_id"), old, text])
            discogs(f"/users/{USER}/collection/folders/{inst['folder_id']}/releases/{rid}/instances/{inst['instance_id']}/fields/{fid}",
                    method="POST", body={"value": text})
            done += 1
        return f"written to {done} copy(ies)" if done else "already up to date"
    except Exception as e:
        return f"not written ({e.__class__.__name__}: {e})"


def push_discogs(changes, rows):
    """changes {(id, pos): (bpm, source)} -> Discogs field, for the sources precise enough (BS.PUSH_MIN). {id: status}."""
    by = {}
    for (did, pos), (bpm, src) in changes.items():
        if BS.rank(src) >= BS.PUSH_MIN:
            by.setdefault(did, {})[pos] = (bpm, src)
    return {did: write_field(did, ups, [r for r in rows if r["discogs_id"] == did]) for did, ups in by.items()}


def record_bpm(did, pos, bpm, source="mic", discogs_write=True):
    """One BPM from the user (microphone / typed): override file, records file and Discogs field. Never replaces a more precise
    BPM already recorded. Returns {"changed", "records", "discogs"}; the Discogs write failing does not undo the local save."""
    bpm = float(bpm)
    rec = newest_records()
    rows = [r for r in csv.DictReader(open(rec, newline="", encoding="utf-8")) if r["discogs_id"] == str(did)] if rec else []
    pos = str(pos).strip()
    cur = next((r for r in rows if r["pos"].strip() == pos), None)
    if cur and cur["bpm"] and not BS.can_replace(source, cur["bpm_source"]):
        return {"changed": False, "records": f"kept {cur['bpm']} ({cur['bpm_source']} is more precise)", "discogs": "not touched"}
    changed = set_override(did, pos, bpm, source)
    folded = as_entered(bpm, source, styles_of(rows[0])) if rows else bpm   # tapped / typed / confirmed values are never halved or doubled
    out = {"changed": changed, "records": "release not in the records file yet" if not cur else "not changed", "discogs": "off"}
    if cur:
        n = BS.update_records(rec, {(str(did), str(pos)): (folded, source)})
        out["records"] = f"{rec.name} updated" if n else "already up to date"
    if discogs_write:
        out["discogs"] = write_field(str(did), {str(pos): (folded, source)}, rows)
    return out


# ---------- shelf plan ----------
def home_section(row):
    import classify as C
    import plan as PL
    return PL.split(C.classify(row)[0], row)


def add_to_shelf_plan(new, plan_path=SHELF_PLAN, added=None, section=None):
    """Insert records into a cube (default: the New arrivals one), sorted like build.py (home section, artist). A cube that does not
    exist yet (e.g. Latest labels) is created right after New arrivals, with that cube's position fields copied as a placeholder."""
    section = section or NEW_SECTION
    rows = list(csv.DictReader(open(plan_path, newline="", encoding="utf-8")))
    have = {r["discogs_id"] for r in rows}
    todo = [r for r in new if r["discogs_id"] not in have]
    if not todo:
        return []
    proto = next((r for r in rows if r["section"] == section), None)
    if proto is None:
        news = [r for r in rows if r["section"] == NEW_SECTION]
        proto = dict(news[0], section=section, pos_in_cube="", print_order=str(max(int(r["print_order"]) for r in news) + 1))
    for r in todo:
        rows.append(dict(proto, home_section=home_section(r), artist=r["artist"], release=r["release"],
                         label=r["label"], catno=r["catno"], year=r["year"], country=r["country_code"],
                         styles=r["styles"], date_added=(added or {}).get(r["discogs_id"], ""),
                         discogs_id=r["discogs_id"]))
    cube = [r for r in rows if r["section"] == section]
    cube.sort(key=lambda r: (r["home_section"], MG.norm(r["artist"]), MG.norm(r["release"])))
    for i, r in enumerate(cube, 1):
        r["pos_in_cube"] = str(i)
    first = min(int(r["print_order"]) for r in rows if r["section"] == section)
    before = [r for r in rows if r["section"] != section and int(r["print_order"] or 10**9) < first]
    after = [r for r in rows if r["section"] != section and r not in before]
    out = before + cube + after
    for i, r in enumerate(out, 1):
        r["print_order"] = str(i)
    backup(plan_path)
    hdr = list(rows[0].keys())
    atomic_write_csv(plan_path, hdr, [[r[h] for h in hdr] for r in out])
    return todo


# ---------- labels (rendered in Docker: the generator expects its Linux fonts) ----------
PDF_NAME = f"labels_{C.label_format()['name']}.pdf"            # e.g. labels_89x36.pdf


def _under(p, folder):
    try:
        Path(p).resolve().relative_to(Path(folder).resolve())
        return True
    except ValueError:
        return False


def render_arg(p, docker=False):
    """A file path for the renderer: relative to the program folder when inside it (its cwd / the /labels mount),
    else /data/... inside the container or the absolute path for the native renderer."""
    p = Path(p)
    if _under(p, ROOT):
        return str(p.resolve().relative_to(ROOT.resolve()))
    if docker and _under(p, DATA):
        return "/data/" + str(p.resolve().relative_to(Path(DATA).resolve()))
    return str(p)


def docker_mounts():
    """-v arguments: the program folder at /labels, plus the data folder at /data when it lives elsewhere."""
    v = ["-v", f"{ROOT}:/labels"]
    if not _under(DATA, ROOT):
        v += ["-v", f"{DATA}:/data"]
    return v


def render_labels(batch, generator, order="order.txt", out=PDF_NAME):
    """Draw the labels listed in batch/<order> into batch/<out>; an `out` ending in "/" = one PDF per release inside that folder."""
    if C.get("labels", "renderer") == "native":       # no Docker: this Python, fonts from legacy/fonts (fontmap.py)
        fmt = C.label_format()
        rel = render_arg(batch)
        env = dict(os.environ, LABEL_W=str(fmt["width"]), LABEL_H=str(fmt["height"]), LABELS_RELEASE=fmt["release_dir"])
        subprocess.run([sys.executable, "arrivals/render.py", generator, f"{rel}/tracks.csv", render_arg(SHEET),
                        f"{rel}/collection.csv", f"{rel}/{order}", f"{rel}/{out}"], cwd=ROOT, env=env, check=True)
        return batch / out
    img = C.get("labels", "docker_image")
    if subprocess.run(["docker", "image", "inspect", img], capture_output=True).returncode:
        subprocess.run(["docker", "build", "-q", "-t", img, str(HERE / "docker")], check=True)
    rel = render_arg(batch, docker=True)
    fmt = C.label_format()
    cmd = ["docker", "run", "--rm", *docker_mounts(), "-w", "/labels",
           "-e", f"LABEL_W={fmt['width']}", "-e", f"LABEL_H={fmt['height']}", "-e", f"LABELS_RELEASE={fmt['release_dir']}", img,
           "python3", "arrivals/render.py", generator, f"{rel}/tracks.csv", render_arg(SHEET, docker=True),
           f"{rel}/collection.csv", f"{rel}/{order}", f"{rel}/{out}"]
    subprocess.run(cmd, check=True)
    return batch / out


def labels_from_store(sel, order_ids, generator):
    """The labels of order_ids as one PDF (batch/<PDF_NAME>), shelf order: stored labels are reused, only the missing or changed
    ones are drawn (label_store.py). The fingerprints are taken from batch/tracks.csv, the very file the renderer reads, so a stored
    label can never belong to other data than the one it was drawn from. Returns the PDF path and (reused, drawn)."""
    import label_store as LS
    fmt = C.label_format()
    store = LS.Store(DATA, fmt["name"])
    ctx = LS.context(ROOT, fmt, SHEET, rpm_file=RPM_SIDES)
    by = {}
    with open(sel / "tracks.csv", newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            by.setdefault(r["discogs_id"], []).append(r)
    fps = {rid: LS.fingerprint(rid, by[rid], ctx) for rid in order_ids}
    todo = [rid for rid in order_ids if not store.has(rid, fps[rid])]
    if todo:
        (sel / "order_new.txt").write_text("\n".join(todo) + "\n")
        parts = f"_parts_{int(time.time() * 1000)}"     # a new name every run: the renderer container must never meet a folder the host deleted
        render_labels(sel, generator, order="order_new.txt", out=parts + "/")
        for rid in todo:
            part = sel / parts / f"{rid}.pdf"
            if not part.exists():
                raise RuntimeError(f"the renderer made no label for {rid}")
            store.put(rid, part, fps[rid])
        shutil.rmtree(sel / parts, ignore_errors=True)
    out = sel / PDF_NAME
    LS.assemble(store, order_ids, out)
    return out, (len(order_ids) - len(todo), len(todo))


# ---------- commands ----------
def cmd_find(a):
    params = {"type": "release", "per_page": 8}
    if a.barcode:
        params["barcode"] = a.barcode
    else:
        params["q"] = a.query
        if a.catno:
            params["catno"] = a.catno
    res = discogs("/database/search", params=params).get("results", [])
    if not res:
        print("no candidates: try fewer words, or the catalogue number alone")
    for r in res:
        print(f'{r["id"]:>10}  {r.get("catno", ""):<14} {r.get("year", ""):<5} {r.get("country", ""):<10} '
              f'{"/".join(r.get("format", []))[:28]:<28} {r["title"]}')
        print(f'{"":>10}  https://www.discogs.com/release/{r["id"]}')


def cmd_add(a):
    for rid in a.ids:
        have = discogs(f"/users/{USER}/collection/releases/{rid}").get("releases", [])
        rel = discogs(f"/releases/{rid}")
        name = f'{join_artists(rel.get("artists"))} - {rel.get("title")} [{(rel.get("labels") or [{}])[0].get("catno", "")}]'
        if have and not a.again:
            print(f"= {rid} {name}: already in the collection ({len(have)}x), skipped (use --again for a 2nd copy)")
        elif not a.yes:
            print(f"? {rid} {name}: would add (dry run; add --yes to do it)")
        else:
            discogs(f"/users/{USER}/collection/folders/1/releases/{rid}", method="POST")
            print(f"+ {rid} {name}: added")


def collect(rid, dry_run=False):
    """Add one release to the Discogs collection (folder 1, Uncategorized) unless a copy is already there, then write the BPMs
    saved on this Mac into its Discogs BPM field. Called only after the user confirms on the page. Never adds a second copy.
    -> {"id", "collection": added|already|would add, "discogs": field status}"""
    rid = str(rid).strip()
    if dry_run:                                       # still asks Discogs (read-only) so the preview is true
        return {"id": rid, "collection": "already" if instances_of(rid) else "would add", "discogs": "dry run"}
    if instances_of(rid):
        status = "already"
    else:
        discogs(f"/users/{USER}/collection/folders/1/releases/{rid}", method="POST")
        status = "added"
    rec = newest_records()
    rows = [r for r in csv.DictReader(open(rec, newline="", encoding="utf-8")) if r["discogs_id"] == rid] if rec else []
    ups = {}
    styles = styles_of(rows[0]) if rows else []        # an override goes out as the label prints it (no fold without styles)
    for (did, pos), (b, src) in load_overrides().items():
        if did == rid and BS.rank(src) >= BS.PUSH_MIN:
            ups[pos] = (float(as_entered(float(b), src, styles)) if styles else float(b), src)
    for r in rows:                                    # the records file wins when it is at least as precise
        pos = r["pos"].strip()
        if r["bpm"] and BS.rank(r["bpm_source"]) >= BS.PUSH_MIN and (pos not in ups or BS.rank(r["bpm_source"]) >= BS.rank(ups[pos][1])):
            ups[pos] = (float(r["bpm"]), r["bpm_source"])
    if not ups:
        return {"id": rid, "collection": status, "discogs": "no BPM to write"}
    msg = write_field(rid, ups, rows)
    if status == "added":                             # Discogs may need a moment before the new copy shows up
        for _ in range(3):
            if not msg.startswith("not in your Discogs collection"):
                break
            time.sleep(2)
            msg = write_field(rid, ups, rows)
        if msg.startswith("not in your Discogs collection"):
            msg = "warning: " + msg
    return {"id": rid, "collection": status, "discogs": msg}


def cmd_collect(a):
    out = []
    for x in a.ids.split(","):
        if not x.strip():
            continue
        try:
            out.append(collect(x, dry_run=a.dry_run))
        except Exception as e:                        # one bad release must not stop the others
            out.append({"id": x.strip(), "collection": "failed", "discogs": f"{e.__class__.__name__}: {e}"})
        print(json.dumps({"result": out[-1]}, ensure_ascii=False), flush=True)   # progress: one line per release
    print(json.dumps({"results": out}, ensure_ascii=False), flush=True)         # final line, as before


def print_selection(want, generator, dry_run, no_discogs=False):
    """Labels for exactly the ticked releases, new or already recorded. Reads records, writes only batches/<day>/selection."""
    rec_path = newest_records()
    with open(rec_path, newline="", encoding="utf-8") as fh:
        rows = [r for r in csv.DictReader(fh) if r["discogs_id"] in want]
    found = {r["discogs_id"] for r in rows}
    for rid in sorted(want - found):
        print(f"  {rid}: not in {rec_path.name}, no label")
    print(f"selection: {len(found)} release(s) to label")
    if dry_run or not found:
        return
    ov = load_overrides()
    for r in rows:
        key = (r["discogs_id"].strip(), r["pos"].strip())
        if key in ov:
            b, src = ov[key]
            if BS.is_better(src, r["bpm_source"] if r["bpm"] else "none"):
                r["bpm"], r["bpm_source"] = f"{as_entered(b, src, styles_of(r)):g}", src
    if needs_search(rows):                            # a short look for a more precise BPM than the one on record, never a less precise one
        changes = upgrade_rows(rows, rekordbox_index())
        if changes:
            print(f"  {len(changes)} track(s) now have a more precise BPM (Rekordbox)")
            BS.update_records(rec_path, changes)
            if not no_discogs:
                for did, st in push_discogs(changes, rows).items():
                    print(f"  Discogs {did}: {st}")
    sel = BATCHES / dt.date.today().isoformat() / "selection"
    sel.mkdir(parents=True, exist_ok=True)
    atomic_write_csv(sel / "tracks.csv", COLS, [[r.get(c, "") for c in COLS] for r in rows])
    if RPM_SIDES.exists():             # side speeds of "33/45" releases travel with the batch (the generator reads it next to tracks.csv)
        shutil.copy2(RPM_SIDES, sel / "rpm_sides.csv")
    atomic_write_csv(sel / "collection.csv", ["release_id", "Label", "Catalog#"],
                     sorted({(r["discogs_id"], r["label"], r["catno"]) for r in rows}))
    with open(SHELF_PLAN, newline="", encoding="utf-8") as fh:
        order = {r["discogs_id"]: int(r["print_order"] or 0) for r in csv.DictReader(fh)}
    ids = sorted(found, key=lambda i: order.get(i, 10**9))
    (sel / "order.txt").write_text("\n".join(ids) + "\n")
    try:                                              # stored labels first; anything unexpected -> draw everything, as before
        pdf, (kept, drawn) = labels_from_store(sel, ids, generator)
        print(f"  label store: {kept} label(s) reused, {drawn} drawn")
    except Exception as e:
        print(f"  label store not used ({e.__class__.__name__}: {e}); drawing all labels")
        pdf = render_labels(sel, generator)
    print(f"-> {pdf}  ({len(found)} labels, shelf order)")


def gaps_for_rows(rows, overrides):
    """Tracks (with a title) that have no BPM and no override. Pure: no I/O. Partial releases count: one gap is enough."""
    out = []
    for r in rows:
        key = (str(r["discogs_id"]).strip(), str(r["pos"]).strip())
        if r.get("track") and not r.get("bpm") and key not in overrides:
            out.append({"discogs_id": key[0], "pos": key[1], "artist": r["artist"], "release": r["release"],
                        "track": r["track"], "rpm": r.get("rpm", ""), "catno": r.get("catno", ""),
                        "styles": styles_of({"styles": r.get("styles", ""), "genres": r.get("genres", "")})})
    return out


R33 = (100 / 3) / 45                      # a 45 rpm record played at 33 1/3
ODD = 0.15                                # this far from BOTH the other tracks and the style's usual tempo = ask the user


def effective_tracks(rows, overrides):
    """Every track (with a title) and the BPM the label would print: the more precise of the records row and bpm_overrides.csv
    (the same rule as print_selection). Pure. -> [{discogs_id, pos, artist, release, track, rpm, catno, styles, bpm|None, source}]"""
    out = []
    for r in rows:
        if not r.get("track"):
            continue
        key = (str(r["discogs_id"]).strip(), str(r["pos"]).strip())
        bpm, src = (float(r["bpm"]), r.get("bpm_source") or "none") if r.get("bpm") else (None, "none")
        if key in overrides and (bpm is None or BS.is_better(overrides[key][1], src)):
            b, src = overrides[key]
            bpm = float(as_entered(b, src, styles_of(r)))
        out.append({"discogs_id": key[0], "pos": key[1], "artist": r.get("artist", ""), "release": r.get("release", ""),
                    "track": r["track"], "rpm": r.get("rpm", ""), "catno": r.get("catno", ""),
                    "styles": ", ".join(x.strip() for x in r.get("styles", "").split(";") if x.strip()), "bpm": bpm, "source": src})
    return out


def suspects_for_rows(rows, overrides, prof=None):
    """Tracks whose BPM is probably wrong: far from the rest of the release and from the usual tempo of its styles (usually
    read at the wrong speed, or half / double). Values you already confirmed ("checked") are not asked again. Pure: no I/O."""
    by = {}
    for r in rows:
        key = (str(r["discogs_id"]).strip(), str(r["pos"]).strip())
        if not r.get("track"):
            continue
        bpm, src = (float(r["bpm"]), r.get("bpm_source") or "none") if r.get("bpm") else (None, "none")
        if key in overrides and (bpm is None or BS.is_better(overrides[key][1], src)):
            bpm, src = overrides[key]
        if bpm:
            by.setdefault(key[0], []).append((key, r, bpm, src))
    out = []
    prof = profile() if prof is None else prof
    for did, got in by.items():
        styles = styles_of(got[0][1])
        usual = MG.centre_for(styles)
        learned = TP.any_guides(prof, styles)           # near a guide of any of its styles passes
        fine = TP.plausible(prof, styles)
        if not (learned or usual) or len(got) < 2:
            continue
        for i, (key, r, bpm, src) in enumerate(got):
            others = statistics.median(b for j, (_, _, b, _) in enumerate(got) if j != i)
            if src in USER_SET or abs(bpm / others - 1) <= ODD or (
                    any(abs(bpm / g - 1) <= TP.NEAR for g in fine) or (not learned and abs(bpm / usual - 1) <= ODD)):   # you entered it: not asked again
                continue
            tries = [(bpm * R33, "played at 45 instead of 33"), (bpm / R33, "played at 33 instead of 45"),
                     (bpm / 2, "counted double"), (bpm * 2, "counted half")]
            out.append({"discogs_id": key[0], "pos": key[1], "artist": r["artist"], "release": r["release"], "track": r["track"],
                        "rpm": r.get("rpm", ""), "catno": r.get("catno", ""), "bpm": round(bpm, 1), "source": src,
                        "others": round(others, 1), "styles": ", ".join(x for x in r["styles"].split(";") if x.strip()),
                        "suggestions": [{"bpm": round(v, 1), "why": why} for v, why in tries if abs(v / others - 1) <= 0.12]})
    return out


def set_override(did, pos, bpm, source="mic", path=None):
    """Write one measured BPM into bpm_overrides.csv. Idempotent (same value -> no write); replaces an older row for the
    same track. First change of the day keeps a timestamped backup of the file as it was; the write is atomic."""
    path = path or OVERRIDES                          # looked up at call time so tests can point it elsewhere
    bpm = float(bpm)
    if not 40 <= bpm <= 300:
        raise ValueError(f"BPM {bpm:g} outside 40-300")
    header = ["discogs_id", "pos", "bpm", "source"]
    rows = list(csv.DictReader(open(path, newline="", encoding="utf-8"))) if path.exists() else []
    new = {"discogs_id": str(did).strip(), "pos": str(pos).strip(), "bpm": f"{bpm:g}", "source": source}
    for i, r in enumerate(rows):
        if (r["discogs_id"].strip(), r["pos"].strip()) == (new["discogs_id"], new["pos"]):
            if r["bpm"] == new["bpm"] and (r.get("source") or "") == source:
                return False
            rows[i] = new
            break
    else:
        rows.append(new)
    if path.exists() and not list(path.parent.glob(f"{path.name}.bak_{dt.date.today():%Y%m%d}_*")):
        backup(path)
    atomic_write_csv(path, header, [[r.get(c, "") for c in header] for r in rows])
    return True


def rows_for_ids(want, no_mb=True):
    """Track rows of the wanted releases: from the newest records file when recorded, else looked up like `run` does
    (Discogs + Rekordbox + overrides; MusicBrainz only if no_mb is False). Read-only."""
    rec = newest_records()                    # None on a fresh install: no run yet, look everything up
    recs = []
    if rec:
        with open(rec, newline="", encoding="utf-8") as fh:
            recs = list(csv.DictReader(fh))
    known = {r["discogs_id"] for r in recs}
    rows = [r for r in recs if r["discogs_id"] in want]
    todo = set(want) - known
    if todo:
        since = (dt.date.today() - dt.timedelta(days=60)).isoformat()
        seen, items = set(), []
        for i in collection_since(since):
            if str(i["id"]) in todo and i["id"] not in seen:
                seen.add(i["id"]); items.append(i)
        for rid in sorted(todo - {str(i["id"]) for i in items}):      # added long ago, or not in the collection at all
            items += instances_for(rid)[:1]
        if not items:                         # nothing to look up (e.g. not in the collection): no Discogs/Rekordbox calls
            return rows
        fid, rb, ov = bpm_field_id(), rekordbox_index(), load_overrides()
        for inst in items:
            rows += fill_bpm(release_rows(discogs(f"/releases/{inst['id']}"), inst), inst, fid, rb, ov, use_mb=not no_mb)
    return rows


def speeds_to_ask(rows, have):
    """Releases listed as 33/45 whose side speeds are not all known yet. Pure.
    -> [{discogs_id, artist, release, sides: ["A", "B"], current: {"A": "45"}}]; `have` is rpm_sides.read()."""
    import rpm_sides
    by = {}
    for r in rows:
        by.setdefault(str(r["discogs_id"]).strip(), []).append(r)
    out = []
    for did, rs in by.items():
        if rs[0].get("rpm") != "33/45":
            continue
        sides = sorted({rpm_sides.side_of(r.get("pos")) for r in rs} - {""})
        cur = have.get(did, {})
        if sides and (any(s not in cur for s in sides) and "*" not in cur):
            out.append({"discogs_id": did, "artist": rs[0]["artist"], "release": rs[0]["release"], "sides": sides, "current": cur})
    return out


def cmd_gaps(a):
    import rpm_sides
    want = {x.strip() for x in a.ids.split(",") if x.strip()}
    rows = rows_for_ids(want, no_mb=a.no_mb)
    if needs_search(rows):
        upgrade_rows(rows, rekordbox_index())           # in memory only: tracks Rekordbox can fill are not asked from the user
    found = {r["discogs_id"] for r in rows}
    ov = load_overrides()
    missing = gaps_for_rows(rows, ov)
    gap = {(t["discogs_id"], t["pos"]) for t in missing}
    partial = sorted({t["discogs_id"] for t in missing} & {str(r["discogs_id"]).strip() for r in rows
                     if r.get("track") and (str(r["discogs_id"]).strip(), str(r["pos"]).strip()) not in gap})
    print(json.dumps({"missing": missing, "partial": partial, "suspects": suspects_for_rows(rows, ov), "unknown": sorted(want - found),
                      "speeds": speeds_to_ask(rows, rpm_sides.read(str(RPM_SIDES)))}, ensure_ascii=False))


def cmd_set_bpm(a):
    print(json.dumps({"ok": True, **record_bpm(a.id, a.pos, a.bpm, a.source, discogs_write=not a.no_discogs)}))


def cmd_push_bpm(a):
    """Write the BPM saved for one track into the Discogs field (slow: 3 Discogs calls). Takes it from the records file, or from
    bpm_overrides.csv when the release has no records row yet (as record_bpm did before the write moved to the background)."""
    rec = newest_records()
    rows = [r for r in csv.DictReader(open(rec, newline="", encoding="utf-8")) if r["discogs_id"] == str(a.id)] if rec else []
    pos = a.pos.strip()
    cur = next((r for r in rows if r["pos"].strip() == pos), None)
    if cur and cur["bpm"]:
        value = (float(cur["bpm"]), cur["bpm_source"])
    else:
        value = load_overrides().get((str(a.id).strip(), pos))   # read at call time: OVERRIDES may be repointed
        if value and rows:                                       # same value as record_bpm and the label
            value = (as_entered(value[0], value[1], styles_of(rows[0])), value[1])
    if not value:
        print(json.dumps({"ok": True, "discogs": "nothing to write (no BPM saved for this track)"})); return
    print(json.dumps({"ok": True, "discogs": write_field(str(a.id), {pos: value}, rows)}))


def cmd_run(a):
    state = json.loads(STATE.read_text()) if STATE.exists() else {}
    today = dt.date.today().isoformat()
    redo = state.get("batches", {}).get(today)       # same-day re-run: rebuild today's batch from the same base
    rec_path = DATA / redo["base"] if redo else newest_records()
    known = {r["discogs_id"] for r in csv.DictReader(open(rec_path, newline="", encoding="utf-8"))}
    since = a.since or (redo or {}).get("since") or state.get("last_run") or \
        (dt.date.today() - dt.timedelta(days=14)).isoformat()
    items = [i for i in collection_since(since) if str(i["id"]) not in known]
    want = {x.strip() for x in (a.ids or "").split(",") if x.strip()}
    old_ids = set()                                   # releases added to the collection long ago: they go to the OLD_SECTION cube
    if want:                                          # only the records confirmed in the dashboard
        keep = set(want)
        if redo and (DATA / redo["out"]).exists():    # keep what earlier runs added today
            with open(DATA / redo["out"], newline="", encoding="utf-8") as fh:
                keep |= {r["discogs_id"] for r in csv.DictReader(fh)} - known
        items = [i for i in items if str(i["id"]) in keep]
        for rid in sorted(keep - known - {str(i["id"]) for i in items}):   # older than the window, not in the collection, or kept from today's earlier run
            got = instances_for(rid)
            items += got
            if got and not got[0].get("standalone"):  # in the collection long ago -> OLD_SECTION; not in it -> a new arrival
                old_ids.add(rid)
    copies = {}
    for i in items:
        copies[str(i["id"])] = copies.get(str(i["id"]), 0) + 1
    seen, new = set(), []
    for i in items:                                   # track data once per release ...
        if i["id"] not in seen:
            seen.add(i["id"]); new.append(i)
    if a.latest:                                      # ticked in the Collection list: already in the collection, just never labelled
        old_ids |= {str(i["id"]) for i in new}
    outside = sum(1 for i in new if i.get("standalone"))
    print(f"{len(new) - outside} new release(s) in the collection since {since} (records file: {rec_path.name})"
          + (f"; {outside} release(s) not in your Discogs collection (added only if you confirm at the end)" if outside else ""))
    if not new:
        if want:
            print_selection(want, a.generator, a.dry_run, a.no_discogs)
        return
    batch = BATCHES / dt.date.today().isoformat()
    batch.mkdir(parents=True, exist_ok=True)
    fid = bpm_field_id()
    rb = rekordbox_index()
    ov = load_overrides()
    rows, added = [], {}
    for inst in new:
        rel = discogs(f"/releases/{inst['id']}")
        rr = fill_bpm(release_rows(rel, inst), inst, fid, rb, ov, use_mb=not a.no_mb)
        added[str(inst["id"])] = inst["date_added"][:10]
        rows += rr
        n = sum(1 for r in rr if r["bpm"])
        print(f"  {inst['id']:>10}  {rr[0]['artist']} - {rr[0]['release']} [{rr[0]['catno']}]  BPM {n}/{len(rr)}")
    atomic_write_csv(batch / "tracks.csv", COLS, [[r[c] for c in COLS] for r in rows])
    atomic_write_csv(batch / "collection.csv", ["release_id", "Label", "Catalog#"],
                     sorted({(r["discogs_id"], r["label"], r["catno"]) for r in rows}))
    if a.dry_run:
        if want:
            print_selection(want, a.generator, True, a.no_discogs)
        print(f"dry run: wrote only {batch}/tracks.csv; records, shelf plan and labels untouched")
        return
    # records_vN+1 = records_vN + new rows (the old file is never touched)
    if redo:
        out = DATA / redo["out"]
    else:
        n = int(re.search(r"v(\d+)", rec_path.name).group(1)) + 1
        out = DATA / f"records_v{n}.csv"
        if out.exists():
            sys.exit(f"{out.name} already exists and is not from today's batch: not overwriting it")
    old = list(csv.reader(open(rec_path, newline="", encoding="utf-8")))
    atomic_write_csv(out, old[0], old[1:] + [[r.get(c, "") for c in old[0]] for r in rows])
    print(f"-> {out.name} ({len(new)} releases added)")
    if not a.no_discogs:
        pushed = {(r["discogs_id"], r["pos"]): (r["bpm"], r["bpm_source"]) for r in rows if r["bpm"] and BS.rank(r["bpm_source"]) > BS.rank("field")}
        for did, st in push_discogs(pushed, rows).items():
            print(f"  Discogs BPM field {did}: {st}")
    heads = list({r["discogs_id"]: r for r in rows}.values())
    placed = add_to_shelf_plan([h for h in heads if h["discogs_id"] not in old_ids], added=added)
    print(f"-> shelf plan: {len(placed)} record(s) into the {NEW_SECTION} cube")
    old = add_to_shelf_plan([h for h in heads if h["discogs_id"] in old_ids], added=added, section=OLD_SECTION)
    if old:
        print(f"-> shelf plan: {len(old)} older record(s) into the {OLD_SECTION} cube")
    # print order = shelf order inside the New arrivals cube
    plan = [r for r in csv.DictReader(open(SHELF_PLAN, newline="", encoding="utf-8"))
            if r["discogs_id"] in added]
    plan.sort(key=lambda r: int(r["print_order"]))
    ids = [r["discogs_id"] for r in plan for _ in range(copies.get(r["discogs_id"], 1))]   # ... a label per copy
    (batch / "order.txt").write_text("\n".join(ids) + "\n")
    pdf = render_labels(batch, a.generator)
    gaps = [f'{r["artist"]} - {r["release"]} {r["pos"]}' for r in rows if r["track"] and not r["bpm"]]
    (batch / "missing_bpm.txt").write_text("\n".join(gaps) + "\n")
    state["last_run"] = today
    state.setdefault("batches", {})[today] = {"base": rec_path.name, "out": out.name, "since": since}
    STATE.write_text(json.dumps(state, indent=1))
    print(f"-> {pdf}  ({len(ids)} labels, shelf order)")
    if want:
        print_selection(want, a.generator, False, a.no_discogs)
    if gaps:
        print(f"   {len(gaps)} track(s) without BPM: see {batch}/missing_bpm.txt; add them to "
              f"{OVERRIDES.name} and re-run with --since {since} to reprint")


def cmd_rb_index(a):
    """Child side of _rekordbox_index: messages go to stderr, the JSON alone to stdout."""
    import contextlib
    global RB_DB
    if a.db:
        RB_DB = Path(a.db)
    with contextlib.redirect_stdout(sys.stderr):
        idx = _rekordbox_index_here()
    sys.stdout.write(rb_index_to_json(idx))


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("find"); f.add_argument("query", nargs="?", default="")
    f.add_argument("--catno"); f.add_argument("--barcode")
    ad = sub.add_parser("add"); ad.add_argument("ids", nargs="+")
    ad.add_argument("--yes", action="store_true"); ad.add_argument("--again", action="store_true")
    r = sub.add_parser("run"); r.add_argument("--since"); r.add_argument("--ids", help="comma-separated release ids"); r.add_argument("--dry-run", action="store_true")
    r.add_argument("--no-mb", action="store_true", help="skip the slow MusicBrainz lookups")
    r.add_argument("--no-discogs", action="store_true", help="do not write BPMs into the Discogs field")
    r.add_argument("--latest", action="store_true", help="the ids are releases you already own that were never labelled: shelf-plan cube Latest labels, not New arrivals")
    r.add_argument("--generator", default=os.environ.get("LABELS_GENERATOR") or C.label_format()["generator"])
    g = sub.add_parser("gaps", help="JSON: tracks of these releases with no BPM (read-only)")
    g.add_argument("--ids", required=True, help="comma-separated release ids")
    g.add_argument("--no-mb", action="store_true", help="skip the slow MusicBrainz lookups")
    pb = sub.add_parser("push-bpm", help="write one stored BPM into the Discogs BPM field")
    pb.add_argument("--id", required=True)
    pb.add_argument("--pos", required=True)
    sb = sub.add_parser("set-bpm", help="save one measured BPM into bpm_overrides.csv")
    sb.add_argument("--id", required=True); sb.add_argument("--pos", required=True)
    sb.add_argument("--bpm", required=True, type=float); sb.add_argument("--source", default="mic", choices=["mic", "manual", "checked", "tap"])
    sb.add_argument("--no-discogs", action="store_true", help="do not write the BPM into the Discogs field")
    rbi = sub.add_parser("rb-index", help="internal: print the Rekordbox BPM index as JSON (run in a child process)")
    rbi.add_argument("--db", help="master.db to read (default: [paths] rekordbox_db)")
    cl = sub.add_parser("collect", help="add releases to the Discogs collection (unless already there) and write their saved BPMs")
    cl.add_argument("--ids", required=True); cl.add_argument("--dry-run", action="store_true")
    a = p.parse_args(argv)
    {"find": cmd_find, "add": cmd_add, "run": cmd_run, "gaps": cmd_gaps, "set-bpm": cmd_set_bpm, "push-bpm": cmd_push_bpm,
     "collect": cmd_collect, "rb-index": cmd_rb_index}[a.cmd](a)


if __name__ == "__main__":
    main()
