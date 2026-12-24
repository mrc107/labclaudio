"""Per-style tempo guide learned from your own BPMs. Standard library only; pure functions plus a small cache.

Teaches it (2026-12-19): BPMs you tapped, typed or confirmed (tap / manual / checked), each counted WEIGHT_YOURS times, and
Rekordbox analysis (counted once). Shop numbers, MusicBrainz and old field entries do not teach it.

A style gets one or more typical tempos ("guides"): every group in its BPM spread that holds at least MIN_SHARE of the style's
weight and at least MIN_TRACKS tracks. Groups at half / double of each other are kept both (Dub ~70 and ~140). A style with too
little data has no guides; then the built-in rule (merge.centre_for) is used, and with no rule at all nothing is flagged.

    p = build(rows, overrides)          rows: records_vN.csv dicts; overrides: arrivals.load_overrides()
    guides(p, styles) -> [70.2, 140.1]  check(bpm, styles, p) -> {"ok", "kind": half|double|unusual, ...}   fold(b, styles, p)
"""
import math
import os
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))   # merge.py lives at the repo root
import merge as MG  # noqa: E402

YOURS = {"tap", "manual", "checked"}
TEACHERS = YOURS | {"rekordbox"}
WEIGHT_YOURS = 5
MIN_WEIGHT = 5             # a group needs this much weight (5 Rekordbox tracks, or 1 of yours) from at least 2 tracks ...
MIN_SHARE = 0.20           # ... and this share of the style's weight
MIN_STYLE = 8              # tracks a style needs before anything is learned
BIN = 0.01                 # log2 bin width (about 0.7 %)
SMOOTH = 4                 # +- bins of the triangular smoothing (about 3 %)
MERGE = 0.08              # tops closer than 8 % are one group
NEAR = 0.10                # within 10 % of a guide: fine
OCTAVE = 0.08              # within 8 % of half / double a guide: "you tapped half / double"
LO, HI = 40.0, 300.0
HALF_TIME = {"drum n bass", "jungle", "dubstep"}   # counted at full or half speed (174 or 87): both are right
HALF_LO, HALF_HI = 60.0, 200.0                     # ... within this range: a Dubstep 280 or a Drum n Bass 43 is still a mistake


def _styles(r):
    return [x.strip() for x in (r.get("styles") or "").split(";") if x.strip()]


def _values(rows, overrides):
    """(styles, bpm, weight) for every track that teaches: the more trusted of records row and override, like the label."""
    rank = {"checked": 3, "tap": 2, "manual": 2, "rekordbox": 1}
    seen = set()
    for r in rows:
        key = (str(r.get("discogs_id", "")).strip(), str(r.get("pos", "")).strip())
        if key in seen or not r.get("track"):
            continue
        seen.add(key)
        best = None
        if r.get("bpm") and r.get("bpm_source") in TEACHERS:
            best = (float(r["bpm"]), r["bpm_source"])
        o = overrides.get(key)
        if o and o[1] in TEACHERS and (best is None or rank[o[1]] >= rank[best[1]]):
            best = (float(o[0]), o[1])
        if best and LO <= best[0] <= HI:
            yield _styles(r), best[0], (WEIGHT_YOURS if best[1] in YOURS else 1)


def _peaks(vals):
    """vals: [(bpm, weight)] -> sorted guide BPMs (weighted mean of each qualifying group)."""
    lo = math.log2(LO)
    n = int((math.log2(HI) - lo) / BIN) + 1
    w, c, bw = [0.0] * n, [0] * n, [0.0] * n
    for b, wt in vals:
        i = int((math.log2(b) - lo) / BIN)
        w[i] += wt
        c[i] += 1
        bw[i] += b * wt
    sm = [sum(w[j] * (SMOOTH + 1 - abs(j - i)) for j in range(max(0, i - SMOOTH), min(n, i + SMOOTH + 1))) for i in range(n)]
    total = sum(w)
    out = []
    for i in range(n):
        if sm[i] <= 0 or any(sm[j] > sm[i] or (sm[j] == sm[i] and j < i) for j in range(max(0, i - 2 * SMOOTH), min(n, i + 2 * SMOOTH + 1)) if j != i):
            continue                                   # not the top of its neighbourhood
        span = range(max(0, i - 2 * SMOOTH), min(n, i + 2 * SMOOTH + 1))
        mass, count = sum(w[j] for j in span), sum(c[j] for j in span)
        if mass >= MIN_SHARE * total and mass >= MIN_WEIGHT and count >= 2:
            out.append((sum(bw[j] for j in span) / mass, mass))
    merged = []                                        # two tops less than MERGE apart are one group (they both pass anyway)
    for b, m in sorted(out):
        if merged and b / merged[-1][0] < 1 + MERGE:
            pb, pm = merged[-1]
            merged[-1] = ((pb * pm + b * m) / (pm + m), pm + m)
        else:
            merged.append((b, m))
    return [round(b, 1) for b, _ in merged]


def build(rows, overrides):
    """{style: {"guides": [...], "tracks": n}} for every style with enough data."""
    by = defaultdict(list)
    for styles, b, wt in _values(rows, overrides):
        for s in styles:
            by[s].append((b, wt))
    out = {}
    for s, vals in by.items():
        if len(vals) >= MIN_STYLE:
            g = _peaks(vals)
            if g:
                out[s] = {"guides": g, "tracks": len(vals)}
    return out


def guides(p, styles):
    """Learned guides of the track's styles, [] if none were learned. A style with less than MIN_SHARE of the release's tracks
    (counted over its styles) is left out, so a small secondary style cannot steer the release."""
    have = [s for s in dict.fromkeys(styles) if (p.get(s) or {}).get("guides")]
    total = sum(p[s].get("tracks", 0) for s in have) or 1
    out = []                                           # tempos of different styles less than MERGE apart are one tempo
    for g in sorted({g for s in have if p[s].get("tracks", 0) / total >= MIN_SHARE for g in p[s]["guides"]}):
        if out and g / out[-1][-1] < 1 + MERGE:
            out[-1].append(g)
        else:
            out.append([g])
    return [round(sum(c) / len(c), 1) for c in out]


def main_style(p, styles):
    """The track's style with the most learned tracks ("" if none was learned): the name used in hints and warnings."""
    have = [s for s in styles if s in p]
    return max(have, key=lambda s: p[s].get("tracks", 0)) if have else ""


def _merge(gs):
    """Sorted guides with tops closer than MERGE averaged into one."""
    out = []
    for g in sorted(gs):
        if out and g / out[-1][-1] < 1 + MERGE:
            out[-1].append(g)
        else:
            out.append([g])
    return [round(sum(c) / len(c), 1) for c in out]


def _learned(p, styles):
    """The track's styles that have their own learned guides, most tracks first (every one counts, however small its share)."""
    have = [s for s in dict.fromkeys(styles) if (p.get(s) or {}).get("guides")]
    return sorted(have, key=lambda s: -p[s].get("tracks", 0))


def per_style(p, styles):
    """[{"style", "guides"}] for the track's learned styles, most tracks first: a mixed record shows each style's own range."""
    return [{"style": s, "guides": _merge(p[s]["guides"])} for s in _learned(p, styles)]


def any_guides(p, styles):
    """Every learned guide of every learned style of the track (used to decide that a value is plausible)."""
    return [g for s in _learned(p, styles) for g in p[s]["guides"]]


def plausible(p, styles):
    """Tempos that need no question: the learned guides, their half and double for HALF_TIME styles, and the built-in tempo of
    each style (a learned guide can be off: Hip Hop learned 122.6). For questions only; fold() keeps to any_guides()."""
    out = any_guides(p, styles)
    for s in styles:                                 # also with nothing learned yet: a new user has only the built-in tempo
        if s.lower() in HALF_TIME:
            c = MG.centre_for([s, "Electronic"])
            out += [g * f for g in [*(p.get(s) or {}).get("guides", []), *([float(c)] if c else [])] for f in (0.5, 1, 2) if HALF_LO <= g * f <= HALF_HI]
    return out + [float(c) for c in (MG.centre_for([s]) for s in styles) if c]


def check(bpm, styles, p):
    """Before saving a tapped / typed BPM. -> {"ok": True} or {"ok": False, "kind", "guides", "style", "suggestion"?}.
    A value passes when it is near a plausible() tempo of ANY learned style of the track; a warning names the style whose guide is nearest."""
    have = _learned(p, styles)
    if have:
        dist = lambda g: abs(math.log(bpm / g))
        style = min(have, key=lambda s: min(dist(g) for g in p[s]["guides"]))
        gs = _merge(p[style]["guides"])                 # the reply lists only the nearest style's guides
        every = any_guides(p, styles)
    else:
        c = MG.centre_for(styles)
        gs = every = [float(c)] if c else []
        style = next((s for s in styles if s.lower() != "electronic"), styles[0] if styles else "")
    if not every or any(abs(bpm / g - 1) <= NEAR for g in every + plausible(p, styles)):
        return {"ok": True, "guides": gs, "style": style}
    near = lambda f: next((g for g in every if abs(bpm / (g * f) - 1) <= OCTAVE), None)
    if near(2):
        return {"ok": False, "kind": "double", "guides": gs, "style": style, "suggestion": round(bpm / 2, 1)}
    if near(0.5):
        return {"ok": False, "kind": "half", "guides": gs, "style": style, "suggestion": round(bpm * 2, 1)}
    return {"ok": False, "kind": "unusual", "guides": gs, "style": style}


def fold(b, styles, p):
    """Machine estimates only. The learned guides can only STOP a fold, never start one: b stays as it is when it sits within
    NEAR of a learned tempo of any of the styles; otherwise the built-in rule (merge.fold) decides, exactly as before.
    (A learned fold that could also double / halve was tried on 2026-12-19: it changed 391 printed BPMs, many of them Rekordbox
    values like Dub 64 -> 128, so it was dropped.)"""
    if b is None:
        return None
    if any(abs(b / g - 1) <= NEAR for g in any_guides(p, styles)):
        return round(b, 1)
    return MG.fold(b, styles)


_CACHE = {}


def current(records_path, overrides_path, load_rows, load_overrides):
    """The profile of the newest records file + overrides, rebuilt only when either file changes."""
    key = tuple((str(f), os.path.getmtime(f)) if f and os.path.exists(f) else (str(f), 0) for f in (records_path, overrides_path))
    if _CACHE.get("key") != key:
        _CACHE.update(key=key, p=build(load_rows(), load_overrides()))
    return _CACHE["p"]
