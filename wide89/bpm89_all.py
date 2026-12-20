#!/usr/bin/env python3
"""All BPM labels (one page per physical disc) at LABEL_W x H mm -> one PDF, shelf order. Container, cwd = labels root.
   LABEL_W=89 python3 wide89/bpm89_all.py 36 records_v9.csv wide89/out_bpm_all"""
import csv, os, sys
H_MM, REC, OUT = sys.argv[1:4]
sys.argv = ["x", "", "", "", "", H_MM]
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "release"))
import fit_labels as F
import bpm_label89 as L
from reportlab.pdfgen import canvas
V = L.V
os.makedirs(OUT, exist_ok=True)
recs = V.load_records(REC)
order = []
if os.path.exists("shelf/shelf_plan.csv"):
    plan = sorted(csv.DictReader(open("shelf/shelf_plan.csv", newline="", encoding="utf-8")), key=lambda r: int(r["print_order"]))
    order = [r["discogs_id"] for r in plan if r["discogs_id"] in recs]
order += [i for i in recs if i not in set(order)]
empty = os.path.join(OUT, "_no_collection.csv")
open(empty, "w").write("release_id,Label,Catalog#\n")
sheet_p = os.environ.get("LABELS_SHEET", "sandbox/labels_sheet.xlsx")   # optional hand-edited names, same default as [labels] sheet
sheet = V.load_sheet(sheet_p) if os.path.exists(sheet_p) else {}
coll = F.load_collection(empty)
pdf = os.path.join(OUT, f"labels_{os.environ.get('LABEL_W','51')}x{H_MM}_bpm_all.pdf")
tmp = pdf + ".tmp"
c = canvas.Canvas(tmp, pagesize=(L.W, L.H))
pages, bad, none = 0, [], 0
for rid in order:
    try:
        n = L.render(c, rid, V.texts_for(rid, recs[rid]["row"], sheet, coll), recs[rid]["tracks"])
    except Exception as e:
        bad.append((rid, repr(e))); continue
    if n:
        c.showPage(); pages += n
    else:
        none += 1
c.save(); os.replace(tmp, pdf)
print(f"{pages} BPM pages from {len(order) - none} releases ({none} without an A1 track) -> {pdf}; errors: {len(bad)}")
for b in bad[:10]: print("  ", b)
