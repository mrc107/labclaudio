#!/usr/bin/env python3
"""Merge browser export (records.json) + Rekordbox XML into labels-ready JSON.
BPM priority per track: Discogs 'BPM' custom field > Rekordbox > MusicBrainz/AcousticBrainz."""
import json, re, sys, unicodedata
import xml.etree.ElementTree as ET

SLOW = (100 / 3) / 45

def norm(s):
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    s = re.sub(r"\((original|extended|album|vinyl|main)( mix| version)?\)", "", s)
    s = re.sub(r"\b(feat|ft|featuring)\b.*", "", s)
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return " ".join(s.split())

def base(s):  # title without any bracketed part
    return norm(re.sub(r"[\(\[].*?[\)\]]", "", s or ""))

def toks(a): return set(norm(a).replace(" and ", " ").split()) - {"the", "dj", "vs", "x"}

ALBUMS = {}
def load_rb(path):
    full, by_title, by_base = {}, {}, {}
    for t in ET.parse(path).getroot().iter("TRACK"):
        b = t.get("AverageBpm")
        if not (t.get("Name") and b and float(b) > 0): continue
        b = round(float(b), 1); a = t.get("Artist") or ""
        full.setdefault((norm(a), norm(t.get("Name"))), b)
        by_title.setdefault(norm(t.get("Name")), []).append((a, b))
        by_base.setdefault(base(t.get("Name")), []).append((a, b, norm(t.get("Name"))))
        if t.get("Album"):
            ALBUMS.setdefault(base(t.get("Album")), []).append({"a": a, "n": norm(t.get("Name")), "b": b,
                "lab": norm(t.get("Label")), "tn": int(t.get("TrackNumber") or 0), "alb": norm(t.get("Album"))})
    return full, by_title, by_base

def rb_lookup(rb, artist, title):
    full, by_title, by_base = rb
    if (norm(artist), norm(title)) in full: return full[(norm(artist), norm(title))]
    at = toks(artist)
    for a, b in by_title.get(norm(title), []):
        if at & toks(a): return b
    # same base title + artist overlap + near-identical mix wording (token Jaccard >= 0.75)
    stop = {"the", "mix", "remix", "rmx", "version", "vs", "and", "a", "re", "edit"}
    tt = set(norm(title).split()) - stop
    best = None
    for a, b, nt in by_base.get(base(title), []):
        if not (at & toks(a)): continue
        ct = set(nt.split()) - stop
        j = len(tt & ct) / max(1, len(tt | ct))
        if j >= 0.75 and (best is None or j > best[0]): best = (j, b)
    return best[1] if best else None

STOP = {"the", "mix", "remix", "rmx", "version", "vs", "and", "a", "re", "edit", "original", "feat", "ft"}
def album_match(r, albums=None):
    """Find the Rekordbox album for a Discogs release; return {track_index: bpm} (or whatever "b" holds in `albums`,
    default the BPM table ALBUMS; arrivals/digital.py passes its own table of files)."""
    cands = (ALBUMS if albums is None else albums).get(base(r["title"]), [])
    if not cands or len(base(r["title"])) < 2: return {}
    at, lt = toks(r["artist"]), set(norm(r["label"]).split()) - {"records", "recordings", "music"}
    # keep album groups that share artist or label tokens with the release
    groups = {}
    for c in cands:
        if (at & toks(c["a"])) or (lt and lt & set(c["lab"].split())) or norm(r["artist"]) in ("various", "various artists"):
            groups.setdefault(c["alb"], []).append(c)
    if not groups: return {}
    g = max(groups.values(), key=len)
    out, used = {}, set()
    for i, t in enumerate(r["tracks"]):
        tt = set(norm(t[1]).split()) - STOP
        best = None
        for j, c in enumerate(g):
            if j in used: continue
            ct = {w for w in c["n"].split() if not re.fullmatch(r"[a-h]\d{1,2}|\d{1,2}", w)} - STOP
            ct -= (toks(c["a"]) | at) - tt      # drop artist names embedded in the file's title
            jac = len(tt & ct) / max(1, len(tt | ct))
            if jac >= 0.8 and (best is None or jac > best[0]): best = (jac, j)
        if best: out[i] = g[best[1]]["b"]; used.add(best[1])
    # same number of tracks and nothing matched by title (e.g. "Untitled"): map by track order
    if not out and len(g) == len(r["tracks"]) and all(c["tn"] for c in g):
        for i, c in enumerate(sorted(g, key=lambda c: c["tn"])): out[i] = c["b"]
    return out

GENERIC_MIX = {"original mix", "extended mix", "original", "extended", "main mix", "album version", "original version", "vinyl mix", ""}
def bp_match(r, bp):
    """{track_index: bpm} from raw Beatport search rows [name, mix, artists, remixers, bpm, release, label]."""
    entry = bp.get(str(r["id"])) or {}
    if "t" not in entry:   # pre-matched in the browser: {track_index: [bpm, name, mix, artists]}
        return {int(k): float(v[0]) for k, v in entry.items() if v and v[0]}
    rows = entry.get("t") or []
    if not rows: return {}
    rel_at = toks(r["artist"]); lab = set(norm(r["label"]).split()) - {"records", "recordings", "music"}
    out = {}
    for i, t in enumerate(r["tracks"]):
        tart = t[2] if len(t) > 2 else ""
        at = toks(tart) | (rel_at if not re.fullmatch(r"various( artists)?", r["artist"].strip(), re.I) else set())
        tt = set(norm(t[1]).split()) - STOP
        if not tt: continue
        best = None
        for name, mix, arts, rmx, bpm, rel, blab in rows:
            if not bpm: continue
            if not (at & (toks(arts) | toks(rmx))) and not (lab and lab & set(norm(blab).split())): continue
            full = name if (mix or "").strip().lower() in GENERIC_MIX else f"{name} {mix}"
            ct = set(norm(full).split()) - STOP
            jac = len(tt & ct) / max(1, len(tt | ct))
            score = jac + (0.05 if base(rel) == base(r["title"]) else 0)
            if jac >= 0.8 and (best is None or score > best[0]): best = (score, bpm)
        if best: out[i] = float(best[1])
    return out

SLOWSTY = {"dub", "dubstep", "halftime", "ambient", "downtempo", "trip hop", "hip hop", "reggae", "dancehall",
        "drone", "abstract", "dub techno"}
FAST = {"jungle", "drum n bass", "hardcore", "breakcore", "footwork", "juke", "gabber", "speedcore"}
FOURFLOOR = {"house", "techno", "deep house", "tech house", "minimal", "minimal techno", "deep techno", "acid", "acid house",
             "trance", "progressive house", "electro", "tribal", "tribal house", "garage house", "disco", "italo house",
             "euro house", "uk garage", "speed garage", "progressive trance", "hard trance", "tech trance", "goa trance",
             "dub techno", "breaks", "breakbeat", "bleep", "ebm", "industrial", "nu-disco", "balearic", "beatdown", "freetekno"}

import math
# typical tempo centre per Discogs style (most specific first)
CENTRES = [
    ({"jungle", "drum n bass", "footwork", "juke"}, 170),
    ({"hardcore", "gabber", "speedcore", "breakcore"}, 175),
    ({"dubstep", "halftime", "grime"}, 70),
    ({"reggae", "dancehall"}, 75),
    ({"dub techno"}, 122),
    ({"trance", "progressive trance", "hard trance", "goa trance", "tech trance", "psy-trance"}, 138),
    ({"uk garage", "speed garage", "bassline"}, 132),
    ({"techno", "minimal techno", "deep techno", "acid", "industrial", "ebm", "freetekno", "hard techno"}, 132),
    ({"breakbeat", "breaks", "electro", "bleep"}, 130),
    ({"house", "deep house", "tech house", "minimal", "acid house", "garage house", "tribal", "tribal house",
      "progressive house", "italo house", "euro house", "ambient house"}, 124),
    ({"disco", "nu-disco", "italo-disco", "boogie", "balearic", "beatdown"}, 118),
    ({"downtempo", "trip hop", "hip hop", "abstract", "future jazz", "broken beat"}, 92),
]

NON_ELECTRONIC_OK = {"reggae", "dancehall", "hip hop", "trip hop", "downtempo", "disco", "boogie", "future jazz"}

def centre_for(styles):
    st = {x.lower() for x in styles}
    electronic = "electronic" in st
    if electronic and st & FAST and st & SLOWSTY:     # e.g. Brendon Moeller: d&b tagged, played half-time
        return 85
    for names, c in CENTRES:
        if st & names and (electronic or names & NON_ELECTRONIC_OK & st): return c
    return None

HALF_ARTISTS = {"brendon moeller"}   # artists the user plays at half-time

def fold(b, styles):
    """Return b, b/2 or 2b - whichever is closest to the typical tempo of the record's styles."""
    if b is None: return None
    if "__half__" in styles and b > 140: return round(b / 2, 1)
    c = centre_for(styles)
    if c is None:                      # ambient, jazz, rock...: only fix obvious extremes
        if b > 185: b /= 2
        elif b < 50: b *= 2
        return round(b, 1)
    if c / 1.4 <= b <= c * 1.3:      # already plausible for the style: leave it
        return round(b, 1)
    best = min((b / 2, b, b * 2), key=lambda x: abs(math.log(x / c)))
    return round(best, 1)

def rpm_of(fmt):
    if "45" in fmt and "33" in fmt: return "33/45"
    if "45 RPM" in fmt: return "45"
    if "33" in fmt: return "33"
    if "78 RPM" in fmt: return "78"
    if '7"' in fmt: return "45"
    if re.search(r"\bLP\b", fmt): return "33"
    return ""

def field_bpms(val, n):
    lines = [l.strip() for l in (val or "").split("\n")]
    while lines and not lines[-1]: lines.pop()
    nums = [re.search(r"(\d{2,3}(?:\.\d)?)", l) for l in lines]
    vals = [float(m.group(1)) if m else None for m in nums]
    nonempty = [v for v in vals if v]
    if len(nonempty) == n: return nonempty
    if len(vals) == n: return vals
    # "A2 110" style lines are handled by position later; fall back to in-order
    return (nonempty + [None] * n)[:n]

def main(records_path, rb_path, out_path, bp_path=None, dd_path=None, dj_path=None):
    recs = json.load(open(records_path))
    dd = json.load(open(dd_path)) if dd_path else {}
    dj = json.load(open(dj_path)) if dj_path else {}
    bp = json.load(open(bp_path)) if bp_path else {}
    rb = load_rb(rb_path)
    out, stats = [], {"field": 0, "rekordbox": 0, "beatport": 0, "deejay": 0, "discodos": 0, "musicbrainz": 0, "none": 0}
    for r in recs:
        notes = r.get("notes") or {}
        slow = any(re.search(r"slowit|45\s*to\s*33", str(v), re.I) for v in notes.values())
        rpm = rpm_of(r.get("fmt", ""))
        n = len(r["tracks"])
        fb = field_bpms(notes.get("BPM"), n) if notes.get("BPM") else [None] * n
        # position-tagged lines like "A2 110"
        for line in str(notes.get("BPM", "")).split("\n") + str(notes.get("notes", "")).split("\n"):
            m = re.match(r"\s*([A-H]\d*)\s+(\d{2,3}(?:\.\d)?)\s*$", line)
            if m:
                for i, t in enumerate(r["tracks"]):
                    if t[0] == m.group(1): fb[i] = float(m.group(2))
        mbb = (r.get("mb") or {}).get("bpm") or {}
        alb = album_match(r)
        STY = r.get("styles", []) + r.get("genres", []) + (["__half__"] if any(a in r["artist"].lower() for a in HALF_ARTISTS) else [])
        bpm_bp = bp_match(r, bp)
        ddr = dd.get(str(r["id"]), {})
        djr = dj.get(str(r["id"]), {})
        tracks = []
        for i, t in enumerate(r["tracks"]):
            pos, title, tart = t[0], t[1], (t[2] if len(t) > 2 else "")
            artist = tart or r["artist"]
            bpm, src = fb[i], "field"
            if not bpm:
                bpm, src = rb_lookup(rb, artist, title), "rekordbox"
                if not bpm and tart: bpm = rb_lookup(rb, r["artist"], title)
                if not bpm: bpm = alb.get(i)
            if bpm and src == "rekordbox": bpm = fold(bpm, STY)
            if not bpm and i in bpm_bp:
                bpm, src = fold(bpm_bp[i], STY), "beatport"
            djv = djr.get(str(i))
            if not bpm and djv:
                bpm, src = fold(float(djv), STY), "deejay"
            ddv = ddr.get(pos.strip()) if pos else None
            if not bpm and ddv:
                bpm, src = fold(ddv, STY), "discodos"
            if not bpm and str(i) in mbb:
                bpm, src = fold(mbb[str(i)], STY), "musicbrainz"
            if not bpm: src = "none"
            online = {"beatport": bpm_bp.get(i), "deejay": float(djv) if djv else None, "discodos": ddv, "musicbrainz": mbb.get(str(i))}
            confirmed = bool(bpm) and (src in ("field", "rekordbox") or any(
                v and k != src and abs(fold(v, STY) - bpm) <= 1 for k, v in online.items()))
            stats[src] += 1
            tracks.append({"pos": pos, "artist": tart if tart and tart != r["artist"] else "", "title": title,
                           "bpm": bpm, "src": src, "confirmed": bool(confirmed),
                           "bpm33": round(bpm * SLOW, 1) if bpm and slow and rpm in ("45", "33/45", "") else None})
        out.append({"id": r["id"], "artist": r["artist"], "title": r["title"], "label": r["label"], "catno": r["catno"],
                    "genres": r["genres"], "styles": r["styles"], "country": r["country"], "year": r["year"],
                    "rpm": rpm or ("45" if slow else ""), "slowit": slow, "tracks": tracks})
    json.dump(out, open(out_path, "w"), ensure_ascii=False, indent=1)
    tot = sum(stats.values())
    print(f"{len(out)} records, {tot} tracks:", {k: f"{v} ({v*100//tot}%)" for k, v in stats.items()})
    print("slowit records:", sum(r["slowit"] for r in out), "| no RPM on Discogs:", sum(not r["rpm"] for r in out))

if __name__ == "__main__":
    main(*sys.argv[1:7])
