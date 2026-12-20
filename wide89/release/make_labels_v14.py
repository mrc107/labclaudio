#!/usr/bin/env python3
"""Labels v15: one full-width BPM scale along the bottom edge of every label.

Header (artist, title, label · cat#, year/country/RPM, styles) as before, with the
QR always in the top-right corner. Below it, instead of one row per track group:
  - ONE scale line, 80..165 BPM, from the left edge to the right edge, at the
    same height on every label (same length, same proportion everywhere);
    reference ticks at 100/120/140;
  - every track group sits on that line, drawn as before: a stroke for a single
    BPM, a block as wide as the group's range, an arrowhead at the end of the
    scale when the track is off it; grouping unchanged (<= 4 BPM per group);
  - the track positions ("A1", "B1 B2") are printed just above their mark. When
    two marks are too close for their labels, the later label goes up a level;
  - tracks with no BPM are listed as "A3 —" at the right end, above the line.
The header gets whatever height the scale band leaves, at the largest text size
that fits.
Usage: python3 make_labels_v14.py records.csv labels_v3.xlsx collection.csv out_prefix [height_mm]
"""
import os
import sys

from reportlab.lib.units import mm
from reportlab.pdfgen import canvas

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fit_labels as F  # noqa: E402
import make_labels_v12 as M  # noqa: E402

Q, V, G, P = M.Q, M.V, M.G, M.P
W, H, WF = M.W, M.H, V.WF

# ---- the scale band (all distances from the bottom edge) ----
EDGE = 0.25 * mm            # scale starts/ends this far inside the label edges
X0, X1 = EDGE, W - EDGE     # same on every label
LO, HI = G.LO, G.HI
LINE_Y = 1.15 * mm          # scale line height above the bottom edge
HALF = 0.85 * mm            # half-height of a track mark
TICK = 0.35 * mm            # half-height of the reference ticks
LBL_SZ = 5.6                # pt, track position labels
LBL_WT = V.WT["pos"]
LBL_GAP = 0.30 * mm         # mark top -> label baseline
LBL_PITCH = LBL_SZ * 1.05   # level spacing
LBL_PAD = 0.9 * mm          # min horizontal space between labels on a level
HEAD_GAP = 0.6 * mm         # header bottom -> top of the highest label
QR_Y = 0.0


def sx(v):
    return X0 + min(max((v - LO) / (HI - LO), 0.0), 1.0) * (X1 - X0)


def _idxs(r, tracks):
    return [i for i, t in enumerate(tracks)
            if t["bpm"] and r["lo"] <= int(float(t["bpm"]) + 0.5) <= r["hi"]]


def marks_for(tracks):
    """Track groups (from G.row_parts) -> marks with x range, and the no-BPM list.
    Groups off the scale all land on the same end, so the ones at each end are
    merged into one mark with one label (positions in record order)."""
    rows = G.row_parts(tracks)
    marks, low, high = [], [], []
    for r in rows:
        if r["bpm"] is None:
            continue
        (low if r["bpm"] < LO else high if r["bpm"] > HI else marks).append(r)
    for side, v in ((low, LO - 1), (high, HI + 1)):
        if side:
            idxs = sorted(i for r in side for i in _idxs(r, tracks))
            marks.append(dict(first=idxs[0], pos=G.pos_label(idxs, tracks), bpm=v, lo=v, hi=v,
                              est=False, txt="", off=True, idxs=idxs,
                              vals=sorted(int(float(tracks[i]["bpm"]) + 0.5) for i in idxs)))
    for r in marks:
        r.setdefault("idxs", _idxs(r, tracks))
        r["x0"], r["x1"] = sx(r["lo"]), sx(r["hi"])
        r["cx"] = (r["x0"] + r["x1"]) / 2
    missing = [r["pos"] for r in rows if r["bpm"] is None]
    return rows, marks, missing


def place_labels(marks, missing):
    """Labels centred over their mark, clamped to the label, left to right, each
    on the lowest level where it touches no other label. The no-BPM list goes
    last, on the lowest level with room at the right end (else the left end).
    -> list of (x, level, text, kind)."""
    levels = []                                       # per level: [(x0, x1)]
    out = []

    def free(lvl, x, w):
        return lvl >= len(levels) or not any(
            x < b + LBL_PAD and x + w > a - LBL_PAD for a, b in levels[lvl])

    def put(lvl, x, w, text, kind):
        while lvl >= len(levels):
            levels.append([])
        levels[lvl].append((x, x + w))
        out.append((x, lvl, text, kind))

    for cx, text in sorted(((r["cx"], r["pos"]) for r in marks)):
        w = V.tw(text, LBL_WT, LBL_SZ)
        x = min(max(cx - w / 2, 0.0), WF - w)
        lvl = 0
        while not free(lvl, x, w):
            lvl += 1
        put(lvl, x, w, text, "mark")
    if missing:
        text = " ".join(missing) + " —"
        w = V.tw(text, LBL_WT, LBL_SZ)
        lvl = 0
        while True:
            spot = next((x for x in (WF - w, 0.0) if free(lvl, x, w)), None)
            if spot is not None:
                put(lvl, spot, w, text, "none")
                break
            lvl += 1
    return out


def band_top(labels):
    """Height of the scale band, from the bottom edge, including its labels."""
    nlev = 1 + max((lv for _, lv, _, _ in labels), default=-1)
    if nlev == 0:
        return LINE_Y + HALF
    return LINE_Y + HALF + LBL_GAP + (nlev - 1) * LBL_PITCH + LBL_SZ * 0.75


def fits(texts, k, avail):
    items, y_head, qual = Q.header(texts, k, Q.band_at(QR_Y))
    return (items, y_head - 0.9 * mm, qual) if y_head - 0.9 * mm <= avail else None


def best_k(texts, avail, kmax):
    ks = [round(0.5 + 0.02 * i, 2) for i in range(int(round((kmax - 0.5) / 0.02)) + 1)]
    lo, hi, best = 0, len(ks) - 1, None
    while lo <= hi:
        mid = (lo + hi) // 2
        r = fits(texts, ks[mid], avail)
        if r:
            best, lo = (ks[mid], r), mid + 1
        else:
            hi = mid - 1
    return best


def plan_label(texts, tracks):
    rows, marks, missing = marks_for(tracks)
    labels = place_labels(marks, missing)
    avail = H - band_top(labels) - HEAD_GAP
    base = best_k(texts, avail, V.KMAX)
    k, (items, used, qual) = base
    big = best_k(texts, avail, P.KMAX_TOP)            # bigger only if nothing gets worse
    if big and big[0] > k:
        it2, _, q2 = big[1]
        same = len(it2) == len(items) and all(len(a[0]) == len(b[0]) and a[1] >= b[1] - 1e-6
                                              for a, b in zip(it2, items))
        if same and q2 <= qual:
            k, (items, used, qual) = big
    # air: spread leftover height over line spacing (moving lines down never
    # puts a wide line beside the QR), and drop the block for tall accents
    l0, s0, w0 = items[0]
    shift = max(0.0, max((V.ink_top(l, w0, s0) for l in l0), default=0) - s0 * 0.80)
    sp = 1.0
    if used > 0:
        sp = max(1.0, min(P.SP_MAX, (avail - shift) / used))
    if shift and used * sp + shift > avail:
        shift = max(0.0, avail - used * sp)
    return dict(items=items, k=k, qual=qual, sp=sp, shift=shift, used=used, avail=avail,
                labels=labels, marks=marks, missing=missing, rows=rows, qr_y=QR_Y,
                mode="scale"), rows


def draw_scale(c, p):
    ly = LINE_Y
    c.setLineWidth(0.35)
    c.line(X0, ly, X1, ly)
    for v in (100, 120, 140):
        c.line(sx(v), ly - TICK, sx(v), ly + TICK)
    for r in p["marks"]:
        x0, x1 = r["x0"], r["x1"]
        if x1 - x0 < 1.2:
            c.setLineWidth(1.2)
            m = (x0 + x1) / 2
            c.line(m, ly - HALF, m, ly + HALF)
        else:
            c.rect(x0, ly - HALF, x1 - x0, 2 * HALF, stroke=0, fill=1)
        v = r["bpm"]
        if v > HI or v < LO:
            c.setLineWidth(0.5)
            tip, base = (X1, X1 - 1.1 * mm) if v > HI else (X0, X0 + 1.1 * mm)
            c.line(base, ly + HALF * 0.6, tip, ly)
            c.line(tip, ly, base, ly - HALF * 0.6)
    c.setLineWidth(0.35)
    base0 = ly + HALF + LBL_GAP
    for x, lvl, text, kind in p["labels"]:
        V.draw_text(c, x, base0 + lvl * LBL_PITCH, text, LBL_WT, LBL_SZ)


def render(c, rid, texts, tracks):
    p, rows = plan_label(texts, tracks)
    y = p["shift"]
    for lines, s, wt in p["items"]:
        for line in lines:
            V.draw_text(c, 0, H - (y + s * 0.80), line, wt, s)
            y += s * V.LH * p["sp"]
    draw_scale(c, p)
    img, s = Q.qr_image(rid)
    c.drawImage(img, Q.snap(W - s), Q.snap(H - QR_Y - s), s, s)
    return p


def main(rec_csv, sheet_xlsx, coll_csv, out_prefix):
    sheet = V.load_sheet(sheet_xlsx)
    coll = F.load_collection(coll_csv)
    recs = V.load_records(rec_csv)
    names = {"all": "all-bpm", "partial": "partial-bpm", "none": "no-bpm"}
    canv = {g: canvas.Canvas(f"{out_prefix}_{n}.pdf", pagesize=(W, H)) for g, n in names.items()}
    counts = {g: 0 for g in names}
    lv = {}
    for rid, r in recs.items():
        g = V.bpm_group(r["tracks"])
        p = render(canv[g], rid, V.texts_for(rid, r["row"], sheet, coll), r["tracks"])
        canv[g].showPage()
        counts[g] += 1
        n = 1 + max((l for _, l, _, _ in p["labels"]), default=-1)
        lv[n] = lv.get(n, 0) + 1
    for c in canv.values():
        c.save()
    print(counts, "label levels:", dict(sorted(lv.items())))


if __name__ == "__main__":
    main(*sys.argv[1:5])
