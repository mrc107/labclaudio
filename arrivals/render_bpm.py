#!/usr/bin/env python3
"""Render the BPM-label PDF for a batch, in the same order as the info labels (render.py).

Twin of render.py, but with the BPM-label module (env BPM_GEN: bpm_label for 51x29, bpm_label89 for 89x36), same record order, one page per disc.
A release with nothing to list (bpm_label89 lists only tracks positioned like A1) gets no page; with no page at all no PDF is written.
Usage (inside the labels-render container, cwd = labels root):
    python3 arrivals/render_bpm.py tracks.csv sheet.xlsx collection.csv order.txt out_bpm.pdf
"""
import importlib
import os
import sys

REC, SHEET, COLL, ORDER, OUT = sys.argv[1:6]
sys.argv = ["x", "", "", "", "", os.environ.get("LABEL_H", "29")]           # make_labels_v4 reads argv[5] as the height
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fontmap  # noqa: E402
fontmap.install()                                  # no Docker: Linux font paths -> the copies in legacy/fonts
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", os.environ.get("LABELS_RELEASE", "wide89/release")))
import fit_labels as F  # noqa: E402
from printpage import label_canvas  # noqa: E402

B = importlib.import_module(os.environ.get("BPM_GEN", "bpm_label"))
V = B.V

order = [x.strip() for x in open(ORDER) if x.strip()]
sheet = V.load_sheet(SHEET) if os.path.exists(SHEET) else {}
coll = F.load_collection(COLL)
recs = V.load_records(REC)
missing = [r for r in order if r not in recs]
if missing:
    sys.exit(f"no track data for {missing}")
c = label_canvas(OUT, B.W, B.H)
pages = 0
for rid in order:
    rec = recs[rid]
    n = B.render(c, rid, V.texts_for(rid, rec["row"], sheet, coll), rec["tracks"])
    if n != 0:                                         # 0 = nothing drawn for this release
        c.showPage()
        pages += n
if pages:
    c.save()
    print(f"BPM labels for {len(order)} record(s) ({pages} pages) -> {OUT}")
else:
    sys.exit("no BPM label to make: no track is positioned like A1")
