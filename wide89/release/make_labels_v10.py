#!/usr/bin/env python3
"""Labels v11: QR as a 300 dpi bitmap, placed as high as possible on the right.

Same content/look as v10 (make_labels_v9): grouped BPM rows, cursor width = range,
centre number, scale line filling the free width. New:
  - QR drawn as a 1-bit image at 300 dpi, QR_DOTS printer dots per module.
  - QR position: right edge, as high as the text allows. Every QR height is
    tried; for each the largest text scale that fits is found; the position
    giving the largest text wins, ties go to the highest position. Lines and
    rows beside the QR are narrowed; 1.2 mm white space around it.
Usage: python3 make_labels_v10.py records.csv labels_v3.xlsx collection.csv out_prefix [height_mm]
"""
import io
import math
import sys

import segno
from PIL import Image
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

HERE = __file__.rsplit("/", 1)[0]
sys.path.insert(0, HERE)
import fit_labels as F  # noqa: E402
import make_labels_v9 as G  # noqa: E402  (sets weights, rounding, styles-only, grouping)

V = G.V
W, H, WF = V.W, V.H, V.WF
QR_DOTS = 4                       # printer dots per QR module (300 dpi)
QR_MODULES = 29                   # version 3 for https://www.discogs.com/release/<id>
QS = QR_MODULES * QR_DOTS / 300 * 72   # QR side in points (~9.8 mm)
DOT = 72 / 300                         # one printer dot, in points


def snap(v):
    """Largest whole 300 dpi dot offset not past v.

    Rounding would be closer to the ideal position but can push the code half a
    dot off the label, clipping a finder pattern; flooring always stays inside.
    """
    return math.floor(v / DOT + 1e-9) * DOT
QGAP = 1.2 * mm                   # white space between QR and text
STEP = 0.5 * mm                   # QR position search step
ELL = V.ELL


# ---------- QR bitmap ----------
def qr_image(rid):
    q = segno.make(f"https://www.discogs.com/release/{rid}", error="m", boost_error=False)
    m = q.matrix
    n = len(m)
    d = QR_DOTS
    img = Image.new("1", (n * d, n * d), 1)
    px = img.load()
    for y in range(n):
        row = m[y]
        for x in range(n):
            if row[x]:
                for dy in range(d):
                    for dx in range(d):
                        px[x * d + dx, y * d + dy] = 0
    b = io.BytesIO()
    img.save(b, "PNG", dpi=(300, 300))
    b.seek(0)
    return ImageReader(b), n * d / 300 * 72


# ---------- width-aware header pieces ----------
def label_line(lab, cat, target, minsize, maxw):
    wt = V.WT["label"]
    target = max(target, minsize)
    if cat is None:
        ls, s = V.block(lab, wt, target, minsize, 1, maxw)
        return (ls[0] if ls else ""), s
    sep = " · "
    full = f"{lab}{sep}{cat}" if cat else lab
    s = target
    while s >= minsize - 1e-6:
        if V.tw(full, wt, s) <= maxw:
            return full, s
        s -= 0.25
    s = minsize
    budget = maxw - (V.tw(sep + cat, wt, s) if cat else 0)
    return V.cut(lab, wt, s, budget) + (sep + cat if cat else ""), s


def genres_line(gs, target, minsize, maxw):
    """-> (text, size, n_dropped)."""
    wt = V.WT["genres"]
    target = max(target, minsize)
    gs = list(gs)
    dropped = 0
    while gs:
        line = ", ".join(gs)
        s = target
        while s >= minsize - 1e-6:
            if V.tw(line, wt, s) <= maxw:
                return line, s, dropped
            s -= 0.25
        gs.pop()
        dropped += 1
    return "", target, dropped


def overlaps(y0, y1, band):
    return band is not None and y1 > band[0] and y0 < band[1]


def header(texts, k, band):
    """Lay out header lines top-down; lines beside the QR band get the narrow width.
    -> (items [(lines, size, weight)], y_head, quality) ; quality = (cuts, dropped styles)."""
    artist, title, (lab, cat), meta, gs = texts
    t = {r: V.BASE[r] * k for r in V.BASE}
    narrow = WF - QS - QGAP
    items, y, cuts, dropped = [], 0.0, 0, 0

    def place(make):
        nonlocal y
        maxw = WF
        for _ in range(3):  # settle: width depends on height, height on width
            lines, s, extra = make(maxw)
            h = len(lines) * s * V.LH
            want = narrow if overlaps(y, y + h, band) else WF
            if want == maxw:
                break
            maxw = want
        y += h
        return lines, s, extra

    ls, s, _ = place(lambda mw: (*V.block(artist, V.WT["artist"], t["artist"], V.FLOOR["artist"], 2, mw), 0))
    items.append((ls, s, V.WT["artist"]))
    if title:
        ls, s, _ = place(lambda mw: (*V.block(title, "reg", t["title"], V.FLOOR["title"], 2, mw), 0))
        items.append((ls, s, "reg"))
    ls, s, _ = place(lambda mw: ([label_line(lab, cat, t["label"], V.FLOOR["label"], mw)[0]],
                                 label_line(lab, cat, t["label"], V.FLOOR["label"], mw)[1], 0))
    items.append((ls, s, V.WT["label"]))
    if meta:
        ls, s, _ = place(lambda mw: (*V.block(meta, "reg", t["meta"], V.FLOOR["meta"], 1, mw), 0))
        items.append((ls, s, "reg"))

    def g(mw):
        txt, s, dr = genres_line(gs, t["genres"], V.FLOOR["genres"], mw)
        return ([txt] if txt else []), s, dr
    ls, s, dr = place(g)
    if ls:
        items.append((ls, s, V.WT["genres"]))
    dropped += dr
    cuts = sum(l.endswith(ELL) for lines, _, _ in items for l in lines)
    y += 0.9 * mm
    return items, y, (cuts, dropped)


# ---------- track section ----------
def bars(rows, sz, y0, band, allow2):
    pitch = sz * 1.28
    posw, numw, _ = G.bar_metrics(rows, sz)
    start = posw + G.POSGAP + numw + G.PAD2
    n = len(rows)
    if y0 + n * pitch <= H:
        rights = [(WF - QS - QGAP) if overlaps(y0 + i * pitch, y0 + (i + 1) * pitch, band) else WF
                  for i in range(n)]
        L = min(rights) - start
        if L >= G.MINBAR:
            return dict(pos=[(0, y0 + i * pitch) for i in range(n)], pitch=pitch,
                        posw=posw, numw=numw, start=start, L=L, ncols=1)
    if not allow2:
        return None
    colw = (WF - G.COL_GAP) / 2
    L = colw - start
    if L < G.MINBAR:
        return None
    slots_l = [y0 + i * pitch for i in range(int((H - y0) // pitch))]
    slots_r = [y for y in slots_l if not overlaps(y, y + pitch, band)]
    if len(slots_l) + len(slots_r) < n:
        return None
    left = min(len(slots_l), max((n + 1) // 2, n - len(slots_r)))
    pos = [(0, y) for y in slots_l[:left]] + [(colw + G.COL_GAP, y) for y in slots_r[:n - left]]
    return dict(pos=pos, pitch=pitch, posw=posw, numw=numw, start=start, L=L, ncols=2)


def grid(cells, sz, y0, band):
    pitch = sz * 1.18
    out, cur, x, y = [], [], 0, y0

    def mw(y):
        return (WF - QS - QGAP) if overlaps(y, y + pitch, band) else WF
    m = mw(y)
    for p, v in cells:
        w = V.tw(p, V.WT["pos"], sz) + V.tw(" " + v, "reg", sz)
        if cur and x + w > m:
            out.append((y, cur)); y += pitch; m = mw(y); cur, x = [], 0
        cur.append((p, v, w)); x += w + V.GAP_CELL
    if cur:
        out.append((y, cur)); y += pitch
    return (out, pitch) if y <= H else None


def try_at(texts, rows, cells, mode, k, band, allow2=True):
    items, y_head, qual = header(texts, k, band)
    if y_head > H:
        return None
    gsz = V.BASE["grid"] * k
    y0 = y_head + 0.7 * mm
    if mode == "bars":
        lay = bars(rows, gsz, y0, band, allow2)
    else:
        lay = grid(cells, gsz, y0, band) if cells else ([], 0)
    if lay is None:
        return None
    return dict(items=items, y_head=y_head, qual=qual, gsz=gsz, lay=lay, mode=mode, k=k, band=band)


def search_k(texts, rows, cells, mode, band, allow2, kmax=None, kmin=0.7):
    k = V.KMAX if kmax is None else kmax
    while k >= kmin - 1e-9:
        p = try_at(texts, rows, cells, mode, k, band, allow2)
        if p:
            return p
        k = round(k - 0.02, 2)
    return None


def band_at(y):
    return (max(0.0, y - QGAP), y + QS + QGAP)


def max_k(texts, rows, cells, mode, band, allow2):
    """Largest scale (0.02 grid) that fits; binary search. -> plan or None."""
    ks = [round(0.7 + 0.02 * i, 2) for i in range(int(round((V.KMAX - 0.7) / 0.02)) + 1)]
    best = None
    lo, hi = 0, len(ks) - 1
    p = try_at(texts, rows, cells, mode, ks[hi], band, allow2)
    if p:
        return p
    while lo <= hi:
        mid = (lo + hi) // 2
        p = try_at(texts, rows, cells, mode, ks[mid], band, allow2)
        if p:
            best, lo = p, mid + 1
        else:
            hi = mid - 1
    return best


def best_position(texts, rows, cells, mode, allow2):
    """Try every QR height; largest text wins (no line shrunk), ties -> highest QR."""
    best = None
    y = 0.0
    while y <= H - QS + 1e-6:
        p = max_k(texts, rows, cells, mode, band_at(y), allow2)
        if p:
            # largest scale, then no line shrunk beside the QR, then highest QR
            p["score"] = (round(p["k"], 2), round(sum(sz for _, sz, _ in p["items"]), 2))
            if best is None or p["score"] > best["score"]:
                p["qr_y"] = y
                best = p
        y += STEP
    return best


def plan_label(texts, tracks):
    rows = G.row_parts(tracks)
    cells = V.cells_for(tracks)
    mode = "bars" if rows and any(r["bpm"] for r in rows) else "grid"
    p = None
    if mode == "bars":
        p1 = best_position(texts, rows, cells, "bars", False)
        p2 = best_position(texts, rows, cells, "bars", True)
        p = p1 if p1 and (not p2 or p1["k"] >= p2["k"] - 0.25) else p2
    if p is None:
        p = best_position(texts, rows, cells, "grid", True)
    if p is None:  # extreme case: smallest size, QR at the bottom
        p = try_at(texts, rows, cells, "grid", 0.7, band_at(H - QS), True)
        p["qr_y"] = H - QS
    return p, rows


# ---------- drawing ----------
def render(c, rid, texts, tracks):
    p, rows = plan_label(texts, tracks)
    band = p["band"]
    y = 0.0
    for lines, s, wt in p["items"]:
        for line in lines:
            V.draw_text(c, 0, H - (y + s * 0.80), line, wt, s)
            y += s * V.LH
    yr = p["y_head"] - 0.45 * mm
    c.setLineWidth(0.4)
    rule_end = (W - QS - QGAP) if overlaps(yr - 0.2 * mm, yr + 0.2 * mm, band) else W
    c.line(0, H - yr, rule_end, H - yr)
    gsz, lay = p["gsz"], p["lay"]
    if p["mode"] == "bars":
        G.BAR = lay["L"]
        for (x, yt), r in zip(lay["pos"], rows):
            base = H - (yt + gsz * 0.80)
            V.draw_text(c, x, base, r["pos"], V.WT["pos"], gsz)
            nx = x + lay["posw"] + G.POSGAP + lay["numw"] - V.tw(r["txt"], "reg", gsz)
            V.draw_text(c, nx, base, r["txt"], "reg", gsz)
            G.draw_bar(c, x + lay["start"], yt, gsz, r)
    else:
        out, pitch = lay
        for yt, cells in out:
            x = 0
            base = H - (yt + gsz * 0.82)
            for pp, v, w in cells:
                xe = V.draw_text(c, x, base, pp, V.WT["pos"], gsz)
                V.draw_text(c, xe, base, " " + v, "reg", gsz)
                x += w + V.GAP_CELL
    img, s = qr_image(rid)
    c.drawImage(img, snap(W - s), snap(H - p["qr_y"] - s), s, s)
    return p["mode"], p["qr_y"]


def main(rec_csv, sheet_xlsx, coll_csv, out_prefix):
    sheet = V.load_sheet(sheet_xlsx)
    coll = F.load_collection(coll_csv)
    recs = V.load_records(rec_csv)
    names = {"all": "all-bpm", "partial": "partial-bpm", "none": "no-bpm"}
    canv = {g: canvas.Canvas(f"{out_prefix}_{n}.pdf", pagesize=(W, H)) for g, n in names.items()}
    counts = {g: 0 for g in names}
    modes, ys = {}, []
    for rid, r in recs.items():
        g = V.bpm_group(r["tracks"])
        texts = V.texts_for(rid, r["row"], sheet, coll)
        m, qy = render(canv[g], rid, texts, r["tracks"])
        canv[g].showPage()
        counts[g] += 1
        modes[m] = modes.get(m, 0) + 1
        ys.append(qy / mm)
    for c in canv.values():
        c.save()
    ys.sort()
    top = sum(y < 1 for y in ys)
    print(counts, modes, f"QR at very top: {top}, median top {ys[len(ys)//2]:.1f} mm")


if __name__ == "__main__":
    main(*sys.argv[1:5])
