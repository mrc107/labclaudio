#!/usr/bin/env python3
"""Labels v12: where the QR sits at the very top, bigger text and more line spacing.

Same as v11 (make_labels_v10). Extra step for labels whose QR ended up at the
top-right corner:
  1. the text-size cap is raised from KMAX (1.3) to KMAX_TOP (1.45), keeping the
     QR at the top and the same no-shrink rules;
  2. leftover height is spread over line spacing: every vertical offset (header
     lines, rule, track rows) is stretched by up to SP_MAX (+25%), never past
     the bottom edge. Text sizes are unchanged by this step.
Labels with the QR lower down are left as in v11 (stretching could push a wide
line into the QR band).
Usage: python3 make_labels_v11.py records.csv labels_v3.xlsx collection.csv out_prefix [height_mm]
"""
import sys

from reportlab.lib.units import mm
from reportlab.pdfgen import canvas

HERE = __file__.rsplit("/", 1)[0]
sys.path.insert(0, HERE)
import fit_labels as F  # noqa: E402
import make_labels_v10 as Q  # noqa: E402

V, G = Q.V, Q.G
W, H = Q.W, Q.H
KMAX_TOP = 1.45
SP_MAX = 1.25
TOP_EPS = 0.5 * mm
BOTTOM_SLACK = 0.3 * mm


def used_height(p):
    """Bottom of the last thing on the label (from the top), QR excluded."""
    lay, gsz = p["lay"], p["gsz"]
    if p["mode"] == "bars":
        ys = [yt for _, yt in lay["pos"]]
        return (max(ys) + lay["pitch"]) if ys else p["y_head"]
    out, pitch = lay
    return (out[-1][0] + pitch) if out else p["y_head"]


def plan_label(texts, tracks):
    p, rows = Q.plan_label(texts, tracks)
    p["sp"] = 1.0
    if p["qr_y"] > TOP_EPS:
        return p, rows
    # 1. bigger text, QR still in the corner
    allow2 = not (p["mode"] == "bars" and p["lay"]["ncols"] == 1)
    cells = V.cells_for(tracks)
    old = V.KMAX
    V.KMAX = KMAX_TOP
    try:
        p2 = Q.max_k(texts, rows, cells, p["mode"], Q.band_at(0.0), allow2)
    finally:
        V.KMAX = old
    grew = p2 and len(p2["items"]) == len(p["items"]) and all(
        len(a[0]) == len(b[0]) and a[1] >= b[1] - 1e-6 for a, b in zip(p2["items"], p["items"]))
    if p2 and p2["k"] > p["k"] and p2["qual"] <= p["qual"] and grew:
        p2["qr_y"], p2["sp"] = 0.0, 1.0
        p = p2
    # 2. spread leftover height over spacing
    u = used_height(p)
    if u > 0:
        p["sp"] = max(1.0, min(SP_MAX, (H - BOTTOM_SLACK) / u))
    return p, rows


def render(c, rid, texts, tracks):
    p, rows = plan_label(texts, tracks)
    sp = p["sp"]
    band = p["band"]
    y = 0.0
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
    c.drawImage(img, Q.snap(W - s), Q.snap(H - p["qr_y"] - s), s, s)
    return p


def main(rec_csv, sheet_xlsx, coll_csv, out_prefix):
    sheet = V.load_sheet(sheet_xlsx)
    coll = F.load_collection(coll_csv)
    recs = V.load_records(rec_csv)
    names = {"all": "all-bpm", "partial": "partial-bpm", "none": "no-bpm"}
    canv = {g: canvas.Canvas(f"{out_prefix}_{n}.pdf", pagesize=(W, H)) for g, n in names.items()}
    counts = {g: 0 for g in names}
    top = bigger = spaced = 0
    for rid, r in recs.items():
        g = V.bpm_group(r["tracks"])
        texts = V.texts_for(rid, r["row"], sheet, coll)
        p = render(canv[g], rid, texts, r["tracks"])
        canv[g].showPage()
        counts[g] += 1
        if p["qr_y"] <= TOP_EPS:
            top += 1
            bigger += p["k"] > V.KMAX
            spaced += p["sp"] > 1.01
    for c in canv.values():
        c.save()
    print(counts, f"QR top: {top}, bigger text: {bigger}, more spacing: {spaced}")


if __name__ == "__main__":
    main(*sys.argv[1:5])
