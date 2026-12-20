#!/usr/bin/env python3
"""Render the BPM-label PDF for a batch, in the same order as the info labels (render.py).

Twin of render.py, but with bpm_label.render, same record order, one page per disc.
Usage (inside the labels-render container, cwd = labels root):
    python3 arrivals/render_bpm.py tracks.csv sheet.xlsx collection.csv order.txt out_bpm.pdf
"""
import importlib
import os
import sys

REC, SHEET, COLL, ORDER, OUT = sys.argv[1:6]
sys.argv = ["x", "", "", "", "", "29"]           # make_labels_v4 reads argv[5] as the height
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "release"))
import fit_labels as F  # noqa: E402
from reportlab.pdfgen import canvas  # noqa: E402

B = importlib.import_module("bpm_label")
V = B.V

order = [x.strip() for x in open(ORDER) if x.strip()]
sheet = V.load_sheet(SHEET) if os.path.exists(SHEET) else {}
coll = F.load_collection(COLL)
recs = V.load_records(REC)
missing = [r for r in order if r not in recs]
if missing:
    sys.exit(f"no track data for {missing}")
c = canvas.Canvas(OUT, pagesize=(B.W, B.H))
for rid in order:
    rec = recs[rid]
    B.render(c, rid, V.texts_for(rid, rec["row"], sheet, coll), rec["tracks"])
    c.showPage()
c.save()
print(f"BPM labels for {len(order)} record(s) -> {OUT}")
