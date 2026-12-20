#!/usr/bin/env python3
"""BPM label 89 x 36 mm: one scale of circles per track.

Same scale as the info label (43 circles, circle k centred on 125 * 1.02**k BPM, about 75..172 BPM) and the same range logic,
but each track gets its own row:
  - the circle of the track's BPM is filled;
  - a solid bar through the centres of the circles = the standard speed +-8 % pitch range of that track;
  - dots in the empty circles = where a 45 rpm record lands at 33 1/3 rpm (x 0.7407, +-8 %), only for 45 rpm records;
  - the range ends are always printed above the row (standard speed above its bar, 33 rpm above its dots).
One page per physical disc (sides A/B = disc 1, C/D = disc 2). Bottom line: artist - title . catalogue number . disc n/N.
Rows beyond MAX_ROWS are merged (tracks in the same circle with the closest BPMs first).
Usage (container, cwd = labels root): LABEL_W=89 python3 wide89/release/bpm_label89.py records.csv sheet.xlsx collection.csv out.pdf id1,id2
"""
import math
import os
import re
import sys

from reportlab.lib.units import mm
from reportlab.pdfgen import canvas

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
ARGS = sys.argv[1:]
sys.argv = ["x", "", "", "", "", os.environ.get("LABEL_H", "36")]
import rpm_sides  # noqa: E402  (per-side speed of "33/45" releases)
import make_labels_info89 as I  # noqa: E402  (shares the scale, V, S and the page size)

S, V, B = I.S, I.V, I.B
W, H = S.W, S.H
MARGIN_L, MARGIN_R, MARGIN_T, MARGIN_B = I.MARGIN_L, I.MARGIN_R, I.MARGIN_T, I.MARGIN_B    # printable area, as on the info label

PITCH = 0.08                               # +-8 % pitch fader
R33 = (100 / 3) / 45                       # a 45 rpm record played at 33 1/3
MAX_ROWS = 4                               # tracks per label; a disc with more gets a second label
# text weight per kind of number, thin to thick: range ends at 33 rpm < 0 % at 33 rpm < range ends at standard speed < 0 % at standard speed
WT_END33, WT_ZERO33, WT_END45, WT_ZERO45 = "reg", "med", "semi", "bold"
# line weights follow the stems of the numbers (capital I at 6 pt: regular 0.56 pt, bold 0.96 pt)
LW_PITCH, LW_SLOW = 0.96, 0.56
LINE_GAP, LINE_STEP = 0.2 * mm, 0.45 * mm        # first line under the circles / distance between the two lines
SZ = 11.0                                  # pt: position and BPM numbers
FOOT_SZ = 8.0                              # pt: the artist / title line
R = 0.62 * mm                              # circle radius: the pitch is 1.64 mm, so circles do not touch
CX0 = 7.5 * mm                             # first circle; further right only if a merged position such as "A1 B1" needs it
HEAD_H = 0.0                               # no generic scale numbers: each row prints the ends of its own ranges
FOOT_H = FOOT_SZ * 0.72 + 1.3 * mm              # rule + artist line
LABEL_LANE = SZ * 0.72 + 0.3 * mm          # range ends sit this high above a circle row
ROW_MIN, ROW_MAX = R * 2 + LABEL_LANE + 0.3 * mm + LINE_GAP + 2 * LINE_STEP, 7.4 * mm


def rng(vals, factor=1.0):
    return int(min(vals) * factor * (1 - PITCH) + 0.5), int(max(vals) * factor * (1 + PITCH) + 0.5)


def label_tracks(tracks):
    """The tracks the BPM label lists, each with its position written as <side letter><number> (A1, B2, AA1).
    A1/AA1 stay; 'A.01' becomes A1; a side given as a bare letter ('A') becomes A1 (A1, A2 … if the letter repeats);
    tracks listed only by number ('1', '2', '1.01') or without a position are left off (the CSV is not touched)."""
    out, bare = [], {}
    for t in tracks:
        p = str(t.get("pos") or "").strip().upper()
        m = re.fullmatch(r"([A-Z]{1,2})(\d+)", p) or re.fullmatch(r"([A-Z]{1,2})\.0*(\d+)", p)
        if m:
            out.append(dict(t, pos=f"{m.group(1)}{int(m.group(2))}"))
        elif re.fullmatch(r"[A-Z]{1,2}", p):
            bare[p] = bare.get(p, 0) + 1
            out.append(dict(t, pos=f"{p}{bare[p]}"))
    return out


def rows_for(tracks):
    """One row per track; above MAX_ROWS merge adjacent no-BPM tracks, then tracks in one circle with BPMs <= 4 apart."""
    vals = lambda g: [b for b in (B.heard_bpm(tracks[i]) for i in g) if b is not None]
    groups, seen = [], {}
    for i in range(len(tracks)):                 # tracks with the same BPM and the same 45-or-not share one row: no number is printed twice
        v = B.heard_bpm(tracks[i])
        key = (v, rpm_sides.speed(tracks[i]) == "45")
        if v is not None and key in seen:
            groups[seen[key]].append(i)
        else:
            groups.append([i])
            if v is not None:
                seen[key] = len(groups) - 1

    def merge(a, b):
        groups[a] = sorted(groups[a] + groups[b])
        del groups[b]

    while len(groups) > MAX_ROWS:
        empty = next((i for i in range(len(groups) - 1) if not vals(groups[i]) and not vals(groups[i + 1])), None)
        if empty is not None:
            merge(empty, empty + 1)
            continue
        best = None
        for i in range(len(groups)):
            for j in range(i + 1, len(groups)):
                a, b = vals(groups[i]), vals(groups[j])
                if not a or not b or len({I.circle_idx(x) for x in a + b}) != 1:
                    continue
                spread = max(a + b) - min(a + b)
                if spread <= 4 and (best is None or spread < best[0]):
                    best = (spread, i, j)
        if best is None:
            break
        merge(best[1], best[2])
    rows = []
    for g in groups:
        v = vals(g)
        v45 = sorted({x for x in (B.heard_bpm(tracks[i]) for i in g if rpm_sides.speed(tracks[i]) == "45") if x is not None})   # per side
        slow_it = any(tracks[i].get("slowit") == "yes" for i in g)
        rows.append(dict(
            pos=S.G.pos_label(g, tracks) if tracks[g[0]].get("pos") else "•",
            num="" if not v else str(v[0]) if min(v) == max(v) else f"{min(v)}–{max(v)}",
            hits={I.circle_idx(x) for x in v}, vals=sorted(set(v)), vals45=v45,
            pitch=rng(v) if v else None,
            slow=rng(v45, R33) if v45 and not slow_it else None))
    return rows


def clip(r):
    """BPM range -> (first, last) circle, clipped to the scale."""
    lim = lambda i: max(0, min(I.N_CIRC - 1, i))          # a range wholly beyond one end of the scale lands on that end circle
    return lim(I.circle_idx(r[0])), lim(I.circle_idx(r[1]))


def ends_of(r, a, b, X, prio, wt):
    """Labels (x, text, values, priority) for one BPM range (lo, hi) whose end circles are a and b: a single 'lo–hi' when both ends
    land on the same circle. A range narrower than 4 BPM is not labelled."""
    if r[1] - r[0] < 4:
        return []
    if a == b:
        return [(X(a), f"{r[0]}–{r[1]}", (r[0], r[1]), prio, wt)]
    return [(X(a), str(r[0]), (r[0],), prio, wt), (X(b), str(r[1]), (r[1],), prio, wt)]


def thin(items):
    """Drop a label whose BPM is within 3 of a label already kept (range ends win over the 0 % labels, standard speed over 33 rpm);
    so the same number is never printed twice and nothing says '98' next to '100'."""
    kept = []
    for it in sorted(items, key=lambda i: (-i[3], i[0])):
        if all(abs(u - v) >= 4 for k in kept for u in it[2] for v in k[2]):
            kept.append(it)
    return sorted(kept)


def place(items, w, lo=0):
    """[(x, text, ...)] sorted by x -> [(left edge, text)] that never overlap. Where two labels would touch and both are in the hundreds,
    the 1 of the later one becomes an apostrophe (124 -> '24); only if they still touch does a label slide sideways."""
    gap = 0.4 * mm
    xs, ts, ws = [i[0] for i in items], [i[1] for i in items], [i[4] for i in items]
    full = lambda t: t.isdigit() and len(t) == 3 and t[0] == "1"
    hundreds = lambda t: full(t) or t.startswith("'")
    left = lambda i: min(max(xs[i] - V.tw(ts[i], ws[i], SZ) / 2, lo), w - V.tw(ts[i], ws[i], SZ))
    changed = True
    while changed:
        changed = False
        for i in range(1, len(ts)):
            if left(i) < left(i - 1) + V.tw(ts[i - 1], ws[i - 1], SZ) + gap and hundreds(ts[i - 1]) and hundreds(ts[i]):
                k = i if full(ts[i]) else i - 1 if full(ts[i - 1]) else None
                if k is not None:
                    ts[k] = "'" + ts[k][1:]
                    changed = True
    out, last = [], -1e9
    for i in range(len(ts)):
        lx = max(left(i), last + gap)
        out.append((lx, ts[i], ws[i]))
        last = lx + V.tw(ts[i], ws[i], SZ)
    limit = w                                              # sliding right may push the last labels past the edge: pull them back
    for n in range(len(out) - 1, -1, -1):
        lx, t, wt = out[n]
        tw = V.tw(t, wt, SZ)
        if lx + tw > limit:
            lx = limit - tw
            out[n] = (lx, t, wt)
        limit = lx - gap
    return out


def row_extent(row):
    """(above, below): points that the ink of one row reaches above / below its circle centre (a little conservative)."""
    above = max(R, 0.42 * SZ) + 0.3                          # circles / the position text beside them
    if row["vals"] or row["pitch"] or row["slow"]:
        above = R + 0.3 * mm + SZ * 0.72 + 0.3               # numbers sit 0.3 mm above the circles, digits are about 0.72 em high
    below, slot = R + 0.3, 0
    if row["pitch"]:
        below, slot = R + LINE_GAP + LW_PITCH + 0.2, 1
    if row["slow"]:
        below = R + LINE_GAP + LINE_STEP * slot + LW_SLOW + 0.2
    return above, below


def plan_mids(rows, top, rp):
    """Vertical centre (inner canvas, y up) of every row. Normally top - j * rp, as always. The printer's dead dots leave two white lines
    (I.DEAD, measured from the label's top edge); a horizontal range bar inside one would vanish, so when a row's ink would touch a band
    the row moves up (tighter, never below the old minimum pitch) or down until it clears it, and the rows after it follow.
    If the stack no longer fits above the footer, the pitch shrinks; if even that fails the old layout is kept (a few crowded discs)."""
    n = len(rows)
    to_t = lambda y: H - MARGIN_B - y                          # inner y (up) -> distance from the label's top edge
    to_y = lambda t: H - MARGIN_B - t
    nominal = [top - j * rp - (LABEL_LANE + R) - 0.2 * mm for j in range(n)]
    ext = [row_extent(r) for r in rows]
    t_nom = [to_t(m) for m in nominal]
    touches = lambda t, e: any(t - e[0] < b and t + e[1] > a for a, b in I.DEAD)
    if not any(touches(t, e) for t, e in zip(t_nom, ext)):
        return nominal
    limit = max(to_t(FOOT_H - 0.45 * mm) - 0.1 * mm, max(t + e[1] for t, e in zip(t_nom, ext)))   # footer rule; never worse than before
    pmin = ROW_MIN * 0.9
    for bands in (I.DEAD, I.DEAD[:1]):                       # first clear both lines; on a crowded disc only the thick one
        touch = lambda t, e: any(t - e[0] < b and t + e[1] > a for a, b in bands)
        p = rp
        while p >= pmin - 1e-6:
            ts = [t_nom[0]]
            for j in range(1, n):
                t = ts[-1] + p
                for _ in range(4):
                    band = next(((a, b) for a, b in bands if t - ext[j][0] < b and t + ext[j][1] > a), None)
                    if band is None:
                        break
                    up, down = band[0] - ext[j][1], band[1] + ext[j][0]
                    t = up if up >= ts[-1] + pmin else down
                ts.append(t)
            if ts[-1] + ext[-1][1] <= limit + 1e-6 and not any(touch(t, e) for t, e in zip(ts, ext)):
                return [to_y(t) for t in ts]
            p -= 0.05 * mm
    return nominal


def labels_for(tracks):
    """Track groups, one per label: one per disc, and a disc with more than MAX_ROWS tracks is split (by side when each side fits)."""
    out = []
    for part in B.discs(tracks):
        if len(part) <= MAX_ROWS:
            out.append(part)
            continue
        sides = {}
        for t in part:
            sides.setdefault(t["pos"].rstrip("0123456789"), []).append(t)
        groups = list(sides.values()) if all(len(g) <= MAX_ROWS for g in sides.values()) else [part]
        out += [g[i:i + MAX_ROWS] for g in groups for i in range(0, len(g), MAX_ROWS)]
    return out


def draw_disc(c, texts, tracks, disc, ndiscs, ambient):
    w, h = W - MARGIN_L - MARGIN_R, H - MARGIN_T - MARGIN_B
    rows = rows_for(tracks)
    c.saveState()
    c.translate(MARGIN_L, MARGIN_B)
    need = HEAD_H + FOOT_H + len(rows) * ROW_MIN * 0.9                # a crowded disc does not fit at the minimum row pitch:
    fit = min(1.0, h / need)                                          # shrink that disc only, so nothing leaves the printable area
    if fit < 1:
        c.scale(fit, fit)
        w, h = w / fit, need
    widest = max(V.tw(r["pos"], V.WT["pos"], SZ) for r in rows)          # the circles start right after the track positions
    cx0, cx1 = max(CX0, widest + R + 1.0 * mm), w - 1.6 * mm
    pitch = (cx1 - cx0) / (I.N_CIRC - 1)
    num_right = cx0 - R - 0.8 * mm
    X = lambda i: cx0 + i * pitch
    # footer
    artist, title, (lab, cat), meta, gs = texts
    who = " — ".join(x for x in (artist, title) if x)
    tail = (f" · {cat}" if cat else "") + (f" · {disc}/{ndiscs}" if ndiscs > 1 else "")
    c.setLineWidth(0.3)
    c.line(0, FOOT_H - 0.45 * mm, w, FOOT_H - 0.45 * mm)
    V.draw_text(c, 0, 0.15 * mm, V.cut(who, "reg", FOOT_SZ, w - V.tw(tail, "reg", FOOT_SZ)) + tail, "reg", FOOT_SZ)
    # rows
    top, bottom = h - HEAD_H, FOOT_H
    rp = max(ROW_MIN * 0.9, min(ROW_MAX, (top - bottom) / max(len(rows), 4)))
    mids = plan_mids(rows, top, rp) if fit == 1 else [top - j * rp - (LABEL_LANE + R) - 0.2 * mm for j in range(len(rows))]
    for j, row in enumerate(rows):
        mid = mids[j]
        base = mid - SZ * 0.34
        num = "∞" if ambient and not row["vals"] else ""
        if num:
            V.draw_text(c, num_right - V.tw(num, "reg", SZ), base, num, "reg", SZ)
        pos_room = cx0 - R - 0.9 * mm
        V.draw_text(c, 0, base, V.cut(row["pos"], V.WT["pos"], SZ, pos_room), V.WT["pos"], SZ)
        c.setLineWidth(0.35)
        for i in range(I.N_CIRC):
            c.circle(X(i), mid, R, stroke=1, fill=1 if i in row["hits"] else 0)
        if -1 in row["hits"]:
            B.arrow(c, cx0 - R - 0.5 * mm, mid, -1)
        if I.N_CIRC in row["hits"]:
            B.arrow(c, w - 0.2 * mm, mid, 1)
        ends = []
        slot = 0                                              # the +-8 % lines sit under the circles: standard speed first, 33 rpm below it
        if row["pitch"]:
            a, b = clip(row["pitch"])
            c.setLineWidth(LW_PITCH)                           # reportlab line widths are in points
            y = mid - R - LINE_GAP - LINE_STEP * slot - LW_PITCH / 2
            c.line(X(a) - R, y, X(b) + R, y)
            slot += 1
            ends += ends_of(row["pitch"], a, b, X, 2, WT_END45)
        if row["slow"]:                                       # 33 rpm: a vertical line = the slowed BPM at 0 %, a thin line = the reachable range
            a, b = clip(row["slow"])
            zero = {}                                         # circle -> slowed BPM at 0 % (45 rpm BPM x 0.7407)
            for v in row["vals45"]:
                zero.setdefault(clip((v * R33, v * R33))[0], int(v * R33 + 0.5))
            c.setLineWidth(0.4)
            for i in zero:
                if i not in row["hits"]:
                    c.line(X(i), mid - R, X(i), mid + R)
            c.setLineWidth(LW_SLOW)
            y = mid - R - LINE_GAP - LINE_STEP * slot - LW_SLOW / 2
            c.line(X(a) - R, y, X(b) + R, y)
            ends += ends_of(row["slow"], a, b, X, 1, WT_END33)
            ends += [(X(i), str(n), (n,), 0, WT_ZERO33) for i, n in zero.items()]
        for v in row["vals"]:                                 # the BPM at 0 %, standard speed, above its filled circle
            ends.append((X(clip((v, v))[0]), str(v), (v,), 0, WT_ZERO45))
        for lx, t, wt in place(thin(ends), w, cx0 - R):
            V.draw_text(c, lx, mid + R + 0.3 * mm, t, wt, SZ)
    c.restoreState()


def render(c, rid, texts, tracks):
    """One page per disc; showPage() between them, the caller ends the last one. Returns the number of pages."""
    ambient = "Ambient" in texts[4]
    tracks = label_tracks(tracks)
    if not tracks:                                   # nothing positioned as A1: no BPM label for this release
        return 0
    parts = labels_for(tracks)
    keep = [(n, p) for n, p in enumerate(parts, 1) if any(B.heard_bpm(t) is not None for t in p)]   # no BPM = no label
    for i, (n, part) in enumerate(keep):
        if i:
            c.showPage()
        draw_disc(c, texts, part, n, len(parts), ambient)
    return len(keep)


def main(rec_csv, sheet_xlsx, coll_csv, out_pdf, ids):
    sheet = V.load_sheet(sheet_xlsx)
    coll = S.F.load_collection(coll_csv)
    recs = V.load_records(rec_csv)
    c = canvas.Canvas(out_pdf, pagesize=(W, H))
    for rid in ids.split(","):
        r = recs[rid]
        render(c, rid, V.texts_for(rid, r["row"], sheet, coll), r["tracks"])
        c.showPage()
    c.save()


if __name__ == "__main__":
    main(*ARGS[:5])
