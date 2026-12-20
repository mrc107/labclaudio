#!/usr/bin/env python3
"""BPM-only label v17 (51 x 29 mm), to stick at the top edge of the sleeve.

One label per physical disc (sides A/B = disc 1, C/D = disc 2). Top to bottom:
  - range line for the WHOLE release (same on every disc of a set): thick over
    every run of circles that holds a track, arrowheads for tracks off the ruler;
  - header numbers over every 4th circle (counted from 125);
  - one row per track: position, BPM, a ruler of 22 circles with the track's
    circle filled. Circle k is centred on 125 * 1.04**k BPM (k = -13..8), so the
    same distance is the same pitch change anywhere. Tracks are grouped only
    when a disc has more than 11;
  - bottom line: artist — title · catalogue number · disc n/N.
No BPM prints nothing (an infinity sign on Ambient releases). Off-ruler tracks
keep their number and get an arrowhead. "slowit" 45s print the BPM you hear.
Usage: python3 bpm_label.py records.csv labels_v3.xlsx collection.csv out.pdf id1,id2,...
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
sys.argv = ["x", "", "", "", "", "29"]      # make_labels_v4 reads argv[5] as the height
import make_labels_v14 as S  # noqa: E402

V, G, F = S.V, S.G, S.F
W, H, WF = S.W, S.H, V.WF

BASE_BPM, STEP = 125.0, 1.04
K_MIN, K_MAX = -13, 8
N_CIRCLES = K_MAX - K_MIN + 1
HEADER_K = (-12, -8, -4, 0, 4, 8)
MAX_ROWS = 11

MARGIN = 0.6 * mm
CX0, CX1 = 15.4 * mm, W - 2.2 * mm        # centres of the first and last circle
CPITCH = (CX1 - CX0) / (N_CIRCLES - 1)
R_MAX = 0.68 * mm
RANGE_Y = 0.8 * mm                         # from the top edge
RANGE_LW = 1.3
HEAD_BASE = 2.9 * mm                       # header baseline, from the top edge
HEAD_SZ = 4.5
ROWS_TOP = 3.6 * mm
ID_SZ = 5.6
ID_BASE = 0.8 * mm
RULE_Y = ID_BASE + ID_SZ * 0.95
ROWS_BOTTOM = H - (RULE_Y + 0.3 * mm)
BPM_RIGHT = 12.6 * mm                      # BPM numbers are right-aligned here
SMAX, SMIN = 8.0, 4.2


def circle_index(bpm):
    """0..21 for a BPM on the ruler, -1 below it, 22 above it."""
    k = round(math.log(bpm / BASE_BPM) / math.log(STEP))
    return max(-1, min(N_CIRCLES, k - K_MIN))


def circle_x(i):
    return CX0 + i * CPITCH


def heard_bpm(t):
    v = t.get("bpm_at_33") if t.get("slowit") == "yes" and t.get("bpm_at_33") else t.get("bpm")
    return int(float(v) + 0.5) if v else None


def disc_of(pos):
    """Disc number from a position: A/B -> 1, C/D -> 2; AA and numbers -> 1."""
    m = re.match(r"\s*([A-Za-z]+)", pos or "")
    side = m.group(1).upper() if m else ""
    return (ord(side) - ord("A")) // 2 + 1 if len(side) == 1 else 1


def discs(tracks):
    """-> [track list per disc], digital and bonus tracks left out."""
    out = {}
    for t in tracks:
        if not re.search(r"digital|bonus", t.get("pos") or "", re.I):
            out.setdefault(disc_of(t.get("pos")), []).append(t)
    return [out[d] for d in sorted(out)] or [[]]


def rows_for(tracks):
    """One row per track. Over MAX_ROWS: merge adjacent no-BPM tracks first, then
    tracks in the same circle with the closest BPMs, never more than 4 apart."""
    groups = [[i] for i in range(len(tracks))]
    vals = lambda g: [b for b in (heard_bpm(tracks[i]) for i in g) if b is not None]

    def merge(a, b):
        groups[a] = sorted(groups[a] + groups[b])
        del groups[b]

    while len(groups) > MAX_ROWS:
        empty = next((i for i in range(len(groups) - 1)
                      if not vals(groups[i]) and not vals(groups[i + 1])), None)
        if empty is not None:
            merge(empty, empty + 1)
            continue
        best = None
        for i in range(len(groups)):
            for j in range(i + 1, len(groups)):
                a, b = vals(groups[i]), vals(groups[j])
                if not a or not b or len({circle_index(x) for x in a + b}) != 1:
                    continue
                spread = max(a + b) - min(a + b)
                if spread <= 4 and (best is None or spread < best[0]):
                    best = (spread, i, j)
        if best is None:
            break                              # nothing left to merge: rows get smaller
        merge(best[1], best[2])

    rows = []
    for g in groups:
        v = vals(g)
        num = "" if not v else str(v[0]) if min(v) == max(v) else f"{min(v)}–{max(v)}"
        pos = G.pos_label(g, tracks) if tracks[g[0]].get("pos") else "•"
        rows.append(dict(pos=pos, num=num, hits={circle_index(x) for x in v}, idxs=g))
    return rows


def arrow(c, tip, y, direction):
    """Small solid triangle pointing left (-1) or right (+1)."""
    p = c.beginPath()
    p.moveTo(tip, y)
    p.lineTo(tip - direction * 0.8 * mm, y + 0.45 * mm)
    p.lineTo(tip - direction * 0.8 * mm, y - 0.45 * mm)
    p.close()
    c.drawPath(p, stroke=0, fill=1)


def range_hits(parts):
    return {circle_index(b) for part in parts for b in map(heard_bpm, part) if b is not None}


def draw_range(c, hits):
    y = H - RANGE_Y
    runs = []
    for i in sorted(i for i in hits if 0 <= i < N_CIRCLES):
        if runs and i == runs[-1][1] + 1:
            runs[-1][1] = i
        else:
            runs.append([i, i])
    c.setLineWidth(RANGE_LW)
    for a, b in runs:
        c.line(circle_x(a) - R_MAX, y, circle_x(b) + R_MAX, y)
    if -1 in hits:
        arrow(c, CX0 - 2.0 * mm, y, -1)
    if N_CIRCLES in hits:
        arrow(c, W - MARGIN, y, 1)


def draw_disc(c, texts, tracks, hits, disc, ndiscs, ambient):
    rows = rows_for(tracks)
    draw_range(c, hits)
    for k in HEADER_K:
        label = str(int(BASE_BPM * STEP ** k + 0.5))
        w = V.tw(label, "reg", HEAD_SZ)
        x = min(circle_x(k - K_MIN) - w / 2, W - MARGIN - w)
        V.draw_text(c, x, H - HEAD_BASE, label, "reg", HEAD_SZ)

    pitch = (ROWS_BOTTOM - ROWS_TOP) / max(len(rows), 4)
    size = max(SMIN, min(SMAX, pitch / 1.12))
    r = min(R_MAX, pitch * 0.40)
    tick = max(0.0, min(0.4 * mm, pitch / 2 - r))
    for j, row in enumerate(rows):
        mid = H - ROWS_TOP - (j + 0.5) * pitch
        base = mid - size * 0.34
        num = row["num"] or ("∞" if ambient else "")
        nw = V.tw(num, "reg", size) if num else 0
        if num:
            V.draw_text(c, BPM_RIGHT - nw, base, num, "reg", size)
        room = BPM_RIGHT - MARGIN - max(nw, V.tw("000", "reg", size)) - 0.6 * mm
        ps = size
        while V.tw(row["pos"], V.WT["pos"], ps) > room and ps > 3.5:
            ps -= 0.25
        V.draw_text(c, MARGIN, base, V.cut(row["pos"], V.WT["pos"], ps, room), V.WT["pos"], ps)
        if -1 in row["hits"]:
            arrow(c, CX0 - r - 1.1 * mm, mid, -1)
        if N_CIRCLES in row["hits"]:
            arrow(c, W - MARGIN, mid, 1)
        c.setLineWidth(0.35)
        for i in range(N_CIRCLES):
            x = circle_x(i)
            c.circle(x, mid, r, stroke=1, fill=1 if i in row["hits"] else 0)
            if i + K_MIN in HEADER_K and tick:
                c.line(x, mid + r, x, mid + r + tick)
                c.line(x, mid - r, x, mid - r - tick)

    artist, title, (lab, cat), meta, gs = texts
    who = " — ".join(x for x in (artist, title) if x)
    tail = (f" · {cat}" if cat else "") + (f" · {disc}/{ndiscs}" if ndiscs > 1 else "")
    width = W - 2 * MARGIN
    c.setLineWidth(0.3)
    c.line(MARGIN, RULE_Y, W - MARGIN, RULE_Y)
    V.draw_text(c, MARGIN, ID_BASE, V.cut(who, "reg", ID_SZ, width - V.tw(tail, "reg", ID_SZ)) + tail,
                "reg", ID_SZ)


def render(c, rid, texts, tracks):
    """Draw the release's labels, one page per disc. Pages are separated by
    showPage(); the caller ends the last one. Returns the number of pages."""
    ambient = "Ambient" in texts[4]
    parts = discs(tracks)
    hits = range_hits(parts)
    for n, part in enumerate(parts, 1):
        if n > 1:
            c.showPage()
        draw_disc(c, texts, part, hits, n, len(parts), ambient)
    return len(parts)


def main(rec_csv, sheet_xlsx, coll_csv, out_pdf, ids):
    sheet = V.load_sheet(sheet_xlsx)
    coll = F.load_collection(coll_csv)
    recs = V.load_records(rec_csv)
    c = canvas.Canvas(out_pdf, pagesize=(W, H))
    for rid in ids.split(","):
        r = recs[rid]
        render(c, rid, V.texts_for(rid, r["row"], sheet, coll), r["tracks"])
        c.showPage()
    c.save()


if __name__ == "__main__":
    main(*ARGS[:5])
