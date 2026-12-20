#!/usr/bin/env python3
"""All releases -> one info-label PDF at LABEL_W x H mm, in shelf order (then the rest). Container, cwd = labels root.
   LABEL_W=89 INFO_MOD=make_labels_info89 python3 wide89/make_all.py 36 records_v9.csv wide89/out_all"""
import csv, importlib, os, sys
H_MM, REC, OUT = sys.argv[1:4]
sys.argv = ["x", "", "", "", "", H_MM]
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "release"))
import fit_labels as F
M = importlib.import_module(os.environ.get("INFO_MOD", "make_labels_info89"))
from reportlab.pdfgen import canvas
V = M.V
os.makedirs(OUT, exist_ok=True)
recs = V.load_records(REC)
order = []
if os.path.exists("shelf/shelf_plan.csv"):
    plan = sorted(csv.DictReader(open("shelf/shelf_plan.csv", newline="", encoding="utf-8")), key=lambda r: int(r["print_order"]))
    order = [r["discogs_id"] for r in plan if r["discogs_id"] in recs]
order += [i for i in recs if i not in set(order)]
empty = os.path.join(OUT, "_no_collection.csv")
open(empty, "w").write("release_id,Label,Catalog#\n")          # fall back to each record's own label / catno
sheet_p = os.environ.get("LABELS_SHEET", "sandbox/labels_sheet.xlsx")   # optional hand-edited names, same default as [labels] sheet
sheet = V.load_sheet(sheet_p) if os.path.exists(sheet_p) else {}
coll = F.load_collection(empty)
pdf = os.path.join(OUT, f"labels_{os.environ.get('LABEL_W','51')}x{H_MM}_info_all.pdf")
tmp = pdf + ".tmp"
c = canvas.Canvas(tmp, pagesize=(M.W, M.H))
bad = []
for n, rid in enumerate(order, 1):
    try:
        M.render(c, rid, V.texts_for(rid, recs[rid]["row"], sheet, coll), recs[rid]["tracks"])
    except Exception as e:
        bad.append((rid, repr(e)))
    c.showPage()
c.save(); os.replace(tmp, pdf)
with open(os.path.join(OUT, "index.csv"), "w", newline="", encoding="utf-8") as f:
    w = csv.writer(f); w.writerow(["page", "discogs_id", "artist", "release"])
    for n, rid in enumerate(order, 1): w.writerow([n, rid, recs[rid]["row"]["artist"], recs[rid]["row"]["release"]])
print(f"{len(order)} labels -> {pdf}; errors: {len(bad)}")
for b in bad[:10]: print("  ", b)
