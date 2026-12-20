#!/usr/bin/env python3
"""Labels v16: track-info label only (the BPM label is separate, bpm_label.py).

Artist, title, label · catalogue number, year/country/RPM and styles, with the
QR always in the top-right corner. No track rows and no BPM scale: the header
gets the whole label, at the largest text size that fits, then the leftover
height is spread over line spacing (same rules as v13–v15).
Usage: python3 make_labels_v15.py records.csv labels_v3.xlsx collection.csv out.pdf [height_mm]
"""
import os
import sys

from reportlab.pdfgen import canvas
from reportlab.lib.units import mm

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import make_labels_v14 as S  # noqa: E402

Q, V, G, P, F = S.Q, S.V, S.G, S.P, S.F
W, H = S.W, S.H
QR_Y = 0.0
BOTTOM = 0.4 * mm            # keep the last line's descenders this far off the edge
KMAX_INFO = 1.6              # cap: a short record shouldn't print as a poster
SP_INFO = 1.5               # line spacing may stretch further: there is nothing else to fill


def plan_label(texts, tracks=None):
    avail = H - BOTTOM
    k, (items, used, qual) = S.best_k(texts, avail, V.KMAX)
    big = S.best_k(texts, avail, KMAX_INFO)
    if big and big[0] > k:
        it2, _, q2 = big[1]
        same = len(it2) == len(items) and all(len(a[0]) == len(b[0]) and a[1] >= b[1] - 1e-6
                                              for a, b in zip(it2, items))
        if same and q2 <= qual:
            k, (items, used, qual) = big
    l0, s0, w0 = items[0]
    shift = max(0.0, max((V.ink_top(l, w0, s0) for l in l0), default=0) - s0 * 0.80)
    sp = max(1.0, min(SP_INFO, (avail - shift) / used)) if used > 0 else 1.0
    if used * sp + shift > avail:
        shift = max(0.0, avail - used * sp)
    return dict(items=items, k=k, qual=qual, sp=sp, shift=shift, used=used, avail=avail,
                qr_y=QR_Y, mode="info"), []


def render(c, rid, texts, tracks=None):
    p, _ = plan_label(texts, tracks)
    y = p["shift"]
    for lines, s, wt in p["items"]:
        for line in lines:
            V.draw_text(c, 0, H - (y + s * 0.80), line, wt, s)
            y += s * V.LH * p["sp"]
    img, s = Q.qr_image(rid)
    c.drawImage(img, Q.snap(W - s), Q.snap(H - QR_Y - s), s, s)
    return p


def main(rec_csv, sheet_xlsx, coll_csv, out_pdf):
    sheet = V.load_sheet(sheet_xlsx)
    coll = F.load_collection(coll_csv)
    recs = V.load_records(rec_csv)
    c = canvas.Canvas(out_pdf, pagesize=(W, H))
    for rid, r in recs.items():
        render(c, rid, V.texts_for(rid, r["row"], sheet, coll), r["tracks"])
        c.showPage()
    c.save()


if __name__ == "__main__":
    main(*sys.argv[1:5])
