#!/usr/bin/env python3
"""Labels v13: bigger text and spacing on every label, wherever the QR sits.

Same as v12 (make_labels_v11) but the two finishing steps now also run on
labels whose QR is lower down:
  1. text cap raised to KMAX_TOP when no line shrinks, wraps or gets cut;
  2. the block drops by up to one accent's height so a tall first line ("Âsan",
     "JÄK-87", "B(if)tek") is not shaved by the top edge;
  3. leftover height spread over line spacing (up to SP_MAX). The QR moves
     down with the lines around it; a spacing is accepted only if every line
     or track row that ends up beside the QR still fits in the narrow width
     and the QR stays on the label. Otherwise the spacing is stepped back.
Usage: python3 make_labels_v12.py records.csv labels_v3.xlsx collection.csv out_prefix [height_mm]
"""
import sys

from reportlab.lib.units import mm
from reportlab.pdfgen import canvas

HERE = __file__.rsplit("/", 1)[0]
sys.path.insert(0, HERE)
import fit_labels as F  # noqa: E402
import make_labels_v11 as P  # noqa: E402

Q, V, G = P.Q, P.V, P.G
W, H = Q.W, Q.H
NARROW = Q.WF - Q.QS - Q.QGAP


def top_shift(p):
    """How far the whole block must drop so the first line's tallest glyph fits."""
    lines, s, wt = p["items"][0]
    need = max((V.ink_top(l, wt, s) for l in lines), default=0.0) - s * 0.80
    return max(0.0, need)


def geometry(p, sp, shift=0.0):
    """Stretched layout: header line boxes, track row boxes (+ widths), QR top, bottom."""
    boxes = []                       # (y0, y1, needed_width)
    y = shift
    for lines, s, wt in p["items"]:
        for line in lines:
            h = s * V.LH
            boxes.append((y, y + h * sp, V.tw(line, wt, s)))
            y += h * sp
    y_head = y + 0.9 * mm * sp
    y0_old = p["y_head"] + 0.7 * mm
    y0_new = y_head + 0.7 * mm * sp
    remap = lambda yt: y0_new + (yt - y0_old) * sp
    lay, gsz = p["lay"], p["gsz"]
    bottom = y_head
    if p["mode"] == "bars":
        for x, yt in lay["pos"]:
            yt = remap(yt)
            boxes.append((yt, yt + lay["pitch"], x + lay["start"] + lay["L"]))
            bottom = max(bottom, yt + lay["pitch"])
    else:
        out, pitch = lay
        for yt, cells in out:
            yt = remap(yt)
            w = sum(c[2] for c in cells) + V.GAP_CELL * (len(cells) - 1)
            boxes.append((yt, yt + pitch, w))
            bottom = max(bottom, yt + pitch)
    qr_y = p["qr_y"] * sp
    return boxes, qr_y, bottom


def spacing_ok(p, sp, shift=0.0, slack=None):
    slack = P.BOTTOM_SLACK if slack is None else slack
    boxes, qr_y, bottom = geometry(p, sp, shift)
    if bottom > H - slack or qr_y + Q.QS > H + 1e-6:
        return None
    band = Q.band_at(qr_y)
    for y0, y1, w in boxes:
        if Q.overlaps(y0, y1, band) and w > NARROW + 0.05:
            return None
    return qr_y


def _plan_once(texts, tracks, kmax_top=None):
    p, rows = Q.plan_label(texts, tracks)
    # 1. bigger text, QR at the same height, nothing shrinks
    allow2 = not (p["mode"] == "bars" and p["lay"]["ncols"] == 1)
    cells = V.cells_for(tracks)
    old = V.KMAX
    V.KMAX = P.KMAX_TOP if kmax_top is None else kmax_top
    try:
        p2 = Q.max_k(texts, rows, cells, p["mode"], Q.band_at(p["qr_y"]), allow2)
    finally:
        V.KMAX = old
    grew = p2 and len(p2["items"]) == len(p["items"]) and all(
        len(a[0]) == len(b[0]) and a[1] >= b[1] - 1e-6 for a, b in zip(p2["items"], p["items"]))
    if p2 and p2["k"] > p["k"] and p2["qual"] <= p["qual"] and grew:
        p2["qr_y"] = p["qr_y"]
        p = p2
    # 2. largest spacing that keeps the QR clear of every line, with the top
    #    shift applied when there is room for it (a clipped accent is worse
    #    than slightly tighter spacing, so the shift is tried first).
    need = top_shift(p)
    p["sp"], p["qr_draw_y"], p["shift"] = 1.0, p["qr_y"], 0.0
    # Preference order: keep the accent (shift) > keep the bottom reserve >
    # wider spacing. The last combination always holds, so this terminates.
    for shift in ([need, 0.0] if need > 0 else [0.0]):
        for slack in (P.BOTTOM_SLACK, 0.0):
            sp = P.SP_MAX
            while sp >= 1.0 - 1e-9:
                qy = spacing_ok(p, sp, shift, slack)
                if qy is not None:
                    p["sp"], p["qr_draw_y"], p["shift"] = sp, qy, shift
                    return p, rows
                sp = round(sp - 0.01, 2)
    return p, rows


def plan_label(texts, tracks):
    """Plan, then step the text down a size while a tall first line would be
    shaved by the top edge. Slightly smaller beats a cut-off accent."""
    base = V.KMAX
    p, rows = _plan_once(texts, tracks)
    for _ in range(4):
        if p["shift"] >= top_shift(p) - 1e-6:
            break
        cap = round(p["k"] - 0.02, 2)
        if cap < 0.7:
            break
        V.KMAX = cap
        try:
            p, rows = _plan_once(texts, tracks, kmax_top=cap)   # never raise past the cap
        finally:
            V.KMAX = base
    return p, rows


def render(c, rid, texts, tracks):
    p, rows = plan_label(texts, tracks)
    sp = p["sp"]
    band = Q.band_at(p["qr_draw_y"])
    y = p["shift"]
    for lines, s, wt in p["items"]:
        for line in lines:
            V.draw_text(c, 0, H - (y + s * 0.80), line, wt, s)
            y += s * V.LH * sp
    y_head = y + 0.9 * mm * sp
    yr = y_head - 0.45 * mm * sp
    c.setLineWidth(0.4)
    rule_end = (W - Q.QS - Q.QGAP) if Q.overlaps(yr - 0.2 * mm, yr + 0.2 * mm, band) else W
    c.line(0, H - yr, rule_end, H - yr)
    y0_old = p["y_head"] + 0.7 * mm
    y0_new = y_head + 0.7 * mm * sp
    remap = lambda yt: y0_new + (yt - y0_old) * sp
    gsz, lay = p["gsz"], p["lay"]
    if p["mode"] == "bars":
        G.BAR = lay["L"]
        for (x, yt), r in zip(lay["pos"], rows):
            yt = remap(yt)
            base = H - (yt + gsz * 0.80)
            V.draw_text(c, x, base, r["pos"], V.WT["pos"], gsz)
            nx = x + lay["posw"] + G.POSGAP + lay["numw"] - V.tw(r["txt"], "reg", gsz)
            V.draw_text(c, nx, base, r["txt"], "reg", gsz)
            G.draw_bar(c, x + lay["start"], yt, gsz, r)
    else:
        out, pitch = lay
        for yt, cells in out:
            yt = remap(yt)
            x = 0
            base = H - (yt + gsz * 0.82)
            for pp, v, w in cells:
                xe = V.draw_text(c, x, base, pp, V.WT["pos"], gsz)
                V.draw_text(c, xe, base, " " + v, "reg", gsz)
                x += w + V.GAP_CELL
    img, s = Q.qr_image(rid)
    c.drawImage(img, Q.snap(W - s), Q.snap(H - p["qr_draw_y"] - s), s, s)
    return p


def main(rec_csv, sheet_xlsx, coll_csv, out_prefix):
    sheet = V.load_sheet(sheet_xlsx)
    coll = F.load_collection(coll_csv)
    recs = V.load_records(rec_csv)
    names = {"all": "all-bpm", "partial": "partial-bpm", "none": "no-bpm"}
    canv = {g: canvas.Canvas(f"{out_prefix}_{n}.pdf", pagesize=(W, H)) for g, n in names.items()}
    counts = {g: 0 for g in names}
    top = mid = bigger = spaced = 0
    for rid, r in recs.items():
        g = V.bpm_group(r["tracks"])
        texts = V.texts_for(rid, r["row"], sheet, coll)
        p = render(canv[g], rid, texts, r["tracks"])
        canv[g].showPage()
        counts[g] += 1
        if p["qr_y"] <= P.TOP_EPS:
            top += 1
        else:
            mid += 1
        bigger += p["k"] > V.KMAX
        spaced += p["sp"] > 1.01
    for c in canv.values():
        c.save()
    print(counts, f"QR top {top}, lower {mid}; bigger text {bigger}; more spacing {spaced}")


if __name__ == "__main__":
    main(*sys.argv[1:5])
