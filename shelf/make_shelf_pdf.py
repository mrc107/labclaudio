#!/usr/bin/env python3
"""Two label PDFs in shelf order (cube 1 to 30, alphabetical inside each cube):
<out>_info.pdf (track-info label) and <out>_bpm.pdf (BPM label), page N of
both is not the same record: the BPM file has one page per disc. Page ranges per
cube, for both files, go to <out>_index.csv.
Usage: python3 make_shelf_pdf.py shelf_plan.csv records.csv sheet.xlsx collection.csv out.pdf [height_mm]
"""
import csv, sys, collections
ARGS = sys.argv[1:]
HEIGHT = ARGS[5] if len(ARGS) > 5 else "29"
sys.argv = ["x", "", "", "", "", HEIGHT]   # make_labels_v4 reads argv[5] as the height
sys.path.insert(0, __import__("os").path.join(__import__("os").path.dirname(__import__("os").path.abspath(__file__)), "..", "wide89", "release"))
import fit_labels as F
import make_labels_v15 as M
import bpm_label as B
from reportlab.pdfgen import canvas

V = M.V


def main(plan_csv, rec_csv, sheet_xlsx, coll_csv, out_pdf):
    order, cube_of = [], {}
    for row in csv.DictReader(open(plan_csv, newline="", encoding="utf-8")):
        order.append(row["discogs_id"])
        cube_of[row["discogs_id"]] = (int(row["cube"]), row["section"],
                                      f'{row["unit"]}{row["col"]}.{row["row"]}')
    sheet = V.load_sheet(sheet_xlsx)
    coll = F.load_collection(coll_csv)
    recs = V.load_records(rec_csv)
    missing = [r for r in order if r not in recs]
    extra = [r for r in recs if r not in cube_of]
    if missing or extra:
        sys.exit(f"plan and records disagree: {len(missing)} missing, {len(extra)} unplaced")

    stem = out_pdf.rsplit(".", 1)[0]
    ci = canvas.Canvas(stem + "_info.pdf", pagesize=(M.W, M.H))
    cb = canvas.Canvas(stem + "_bpm.pdf", pagesize=(M.W, M.H))
    pages = collections.defaultdict(list)
    bpm_pages = collections.defaultdict(list)
    bpm_page = 0
    for page, rid in enumerate(order, 1):
        rec = recs[rid]
        texts = V.texts_for(rid, rec["row"], sheet, coll)
        M.render(ci, rid, texts, rec["tracks"])
        ci.showPage()
        n = B.render(cb, rid, texts, rec["tracks"])
        cb.showPage()
        bpm_pages[cube_of[rid][0]] += range(bpm_page + 1, bpm_page + n + 1)
        bpm_page += n
        pages[cube_of[rid][0]].append(page)
    ci.save()
    cb.save()

    index = out_pdf.rsplit(".", 1)[0] + "_index.csv"
    with open(index, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["cube", "position", "section", "first_page", "last_page", "labels",
                    "bpm_first_page", "bpm_last_page", "bpm_labels"])
        for n in sorted(pages):
            p = pages[n]
            rid = order[p[0] - 1]
            w.writerow([n, cube_of[rid][2], cube_of[rid][1], p[0], p[-1], len(p),
                        bpm_pages[n][0], bpm_pages[n][-1], len(bpm_pages[n])])
    print(f"{len(order)} info labels, {bpm_page} BPM labels -> {stem}_info.pdf + {stem}_bpm.pdf")
    print(f"page ranges -> {index}")


if __name__ == "__main__":
    main(*ARGS[:5])
