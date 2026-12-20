#!/usr/bin/env python3
"""Render one label PDF for a batch, in the given order, with the current label generator.

Same calls as shelf/make_shelf_pdf.py, so the layout is whatever release/<generator>.py draws.
Usage (inside the labels-render container, cwd = labels root):
    python3 arrivals/render.py make_labels_v14 tracks.csv sheet.xlsx collection.csv order.txt out.pdf
"""
import importlib
import os
import sys

GEN, REC, SHEET, COLL, ORDER, OUT = sys.argv[1:7]
sys.argv = ["x", "", "", "", "", "29"]           # make_labels_v4 reads argv[5] as the height
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "release"))
import fit_labels as F  # noqa: E402
from reportlab.pdfgen import canvas  # noqa: E402

M = importlib.import_module(GEN)
V = M.V

order = [x.strip() for x in open(ORDER) if x.strip()]
sheet = V.load_sheet(SHEET) if os.path.exists(SHEET) else {}
coll = F.load_collection(COLL)
recs = V.load_records(REC)
missing = [r for r in order if r not in recs]
if missing:
    sys.exit(f"no track data for {missing}")
c = canvas.Canvas(OUT, pagesize=(M.W, M.H))
for rid in order:
    rec = recs[rid]
    M.render(c, rid, V.texts_for(rid, rec["row"], sheet, coll), rec["tracks"])
    c.showPage()
c.save()
print(f"{len(order)} labels -> {OUT}")
