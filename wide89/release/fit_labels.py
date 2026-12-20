"""Add label-ready text columns to the Discogs collection export.

Deterministic: same input -> same output. Font metrics = Liberation Sans Narrow
(metric-compatible with Arial Narrow, which ships with macOS).
Usage: python3 -I fit_labels.py <in.xlsx> <out.xlsx> [discogs_collection_export.csv]

Label/CatNo: taken from the Discogs collection export (Catalog# + Label of the
item in the collection, matched on release_id); if the release isn't in the
export, falls back to the first label/catno of the Collection View.
Hand edits: any text cell that differs from what the script generated last time
(hidden "auto:" columns) is kept as manual and only measured, never overwritten.
"""
import re
import sys

import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment
from PIL import ImageFont

FONT_DIR = "/usr/share/fonts/truetype/liberation/"
REG = ImageFont.truetype(FONT_DIR + "LiberationSansNarrow-Regular.ttf", 1000)
BOLD = ImageFont.truetype(FONT_DIR + "LiberationSansNarrow-Bold.ttf", 1000)

import os as _os
USABLE_MM = float(_os.environ.get("LABEL_W", "51")) - 4.0                      # 51 mm label minus DYMO margins + safety
WIDTH_PT = USABLE_MM / 25.4 * 72      # ~133 pt
ARTIST_SIZES = [9, 8.5, 8, 7.5, 7]    # bold, shrink down to 7 pt floor
TITLE_PT = 8                          # regular, max 2 lines
LABEL_SIZES = [8, 7.5, 7]
INFO_PT = 7
ELL = "…"


def width(text, pt, bold=False):
    return (BOLD if bold else REG).getlength(text) * pt / 1000


def fits(text, pt, bold=False):
    return width(text, pt, bold) <= WIDTH_PT


# ---------- cleaning rules (always applied) ----------
def clean_common(s, amp=True):
    s = str(s or "").strip()
    s = re.sub(r"\s\(\d+\)", "", s)                       # Discogs "(2)" suffix
    s = re.sub(r"\b(Featuring|Feat\.?|Ft\.?)(?=\s)", "ft.", s, flags=re.I)
    s = re.sub(r"\bPresents?\b\.?", "pres.", s, flags=re.I)
    if amp:
        s = re.sub(r"\band\b", "&", s, flags=re.I)
    s = re.sub(r"\s{2,}", " ", s)
    return s.strip()


def clean_artist(s):
    s = clean_common(s)
    return "V/A" if s.lower() == "various" else s


def clean_title(s, amp=True):
    s = str(s or "").strip()
    s = re.sub(r"[(\[]?\s*Original\s+(Motion\s+Picture\s+)?Soundtrack\s*[)\]]?",
               "OST", s, flags=re.I)
    return clean_common(s, amp)


def drop_subtitles(s):
    """Remove bracketed groups, e.g. '(21 Year Anniversary Part 1)'."""
    out = re.sub(r"\s*[(\[][^()\[\]]*[)\]]", "", s).strip()
    return out if out else s


# ---------- fitting helpers ----------
def cut(text, pt, bold=False, budget=None):
    """Longest word-boundary prefix + '…' that fits; char cut if one long word."""
    budget = WIDTH_PT if budget is None else budget
    if width(text, pt, bold) <= budget:
        return text
    words = text.split(" ")
    for n in range(len(words) - 1, 0, -1):
        cand = " ".join(words[:n]).rstrip(" ,/&-:·") + ELL
        if width(cand, pt, bold) <= budget:
            return cand
    for n in range(len(text), 0, -1):
        cand = text[:n].rstrip() + ELL
        if width(cand, pt, bold) <= budget:
            return cand
    return ELL


def wrap(text, pt, bold=False):
    lines, cur = [], ""
    for w in text.split(" "):
        cand = (cur + " " + w).strip()
        if fits(cand, pt, bold) or not cur:
            cur = cand
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def fit_artist(raw):
    a = clean_artist(raw)
    for pt in ARTIST_SIZES:
        if fits(a, pt, True):
            return a, pt, "fits" if pt == ARTIST_SIZES[0] else "shrunk"
    pt = ARTIST_SIZES[-1]
    return cut(a, pt, True), pt, "cut"


def fit_title(raw):
    """1 line -> 2 lines -> drop bracketed subtitle -> cut line 2.
    'and' -> '&' only when the plain version doesn't fit at that stage."""
    plain, amp = clean_title(raw, amp=False), clean_title(raw, amp=True)
    ok = lambda ls, n: len(ls) <= n and all(fits(l, TITLE_PT) for l in ls)
    for n, label in ((1, "1 line"), (2, "2 lines")):
        for t in dict.fromkeys((plain, amp)):
            ls = wrap(t, TITLE_PT)
            if ok(ls, n):
                return ls, label
    t = amp
    short = drop_subtitles(amp)
    if short != amp:
        for cand in dict.fromkeys((drop_subtitles(plain), short)):
            ls = wrap(cand, TITLE_PT)
            if ok(ls, 2):
                return ls, "subtitle dropped"
        t = short
    lines = wrap(t, TITLE_PT)
    l1 = cut(lines[0], TITLE_PT)          # only changes if one word is too wide
    l2 = cut(" ".join(lines[1:]), TITLE_PT) if len(lines) > 1 else ""
    return [l1, l2] if l2 else [l1], "cut"


def first(s):
    return str(s or "").split(",")[0].strip()


LABEL_SUFFIX = re.compile(r"\s+(Records|Recordings|Rec\.|Music|Label)$", re.I)


def fit_label_line(labels, catnos, take_first=True):
    """Self-released -> 8 pt -> shrink to 7 -> drop 'Records' etc. -> cut label."""
    lab = clean_common(first(labels) if take_first else str(labels or "").strip())
    if re.match(r"not on label", lab, re.I):
        lab = "Self-released"
    cat = first(catnos) if take_first else str(catnos or "").strip()
    sep = " · "
    join = lambda l: f"{l.upper()}{sep}{cat}" if cat else l.upper()
    for pt in LABEL_SIZES:
        if fits(join(lab), pt):
            return join(lab), pt, "fits" if pt == LABEL_SIZES[0] else "shrunk"
    pt = LABEL_SIZES[-1]
    short = LABEL_SUFFIX.sub("", lab)
    if short != lab and fits(join(short), pt):
        return join(short), pt, "suffix dropped"
    budget = WIDTH_PT - width(sep + cat, pt) if cat else WIDTH_PT
    return f"{cut(short.upper(), pt, budget=budget)}{sep + cat if cat else ''}", pt, "cut"


def fit_info_line(year, cc, styles):
    head = " · ".join(str(x) for x in (year, cc) if x not in (None, "", 0))
    sty = [s.strip() for s in str(styles or "").split(",") if s.strip()]
    while sty:
        line = head + (" · " if head else "") + ", ".join(sty)
        if fits(line, INFO_PT):
            return line
        sty.pop()                       # drop trailing styles first
    return cut(head, INFO_PT)


# ---------- manual-edit checks ----------
def best_pt(text, sizes, bold=False):
    for pt in sizes:
        if fits(text, pt, bold):
            return pt
    return None


def check_manual_artist(text):
    pt = best_pt(text, ARTIST_SIZES, True)
    return (pt, "manual ✓") if pt else (ARTIST_SIZES[-1], "manual: too long")


def check_manual_title(l1, l2):
    ok = all(fits(l, TITLE_PT) for l in (l1, l2) if l)
    return "manual ✓" if ok else "manual: too long"


def check_manual_label(text):
    pt = best_pt(text, LABEL_SIZES)
    return (pt, "manual ✓") if pt else (LABEL_SIZES[-1], "manual: too long")


def style_notes(label_line):
    notes = []
    if "·" not in label_line:
        notes.append("no ' · ' separator")
    elif not re.search(r"\S · \S", label_line):
        notes.append("spacing around '·'")
    return notes


# ---------- Discogs collection export ----------
def load_collection(path):
    import csv
    out = {}
    if not path:
        return out
    with open(path, newline="", encoding="utf-8-sig") as f:
        sample = f.read(4096)
        f.seek(0)
        delim = ";" if sample.count(";") > sample.count(",") else ","
        for row in csv.DictReader(f, delimiter=delim):
            rid = str(row.get("release_id", "")).strip()
            if rid and rid not in out:
                out[rid] = (row.get("Label", "").strip(), row.get("Catalog#", "").strip())
    return out


# ---------- workbook ----------
NEW_COLS = ["Label Artist", "Artist pt", "Artist fit",
            "Title L1", "Title L2", "Title fit",
            "Label · CatNo", "Label pt", "Label fit",
            "Info line (7pt)", "Needs short name", "Why", "CatNo source"]
AUTO_COLS = ["auto: artist", "auto: title L1", "auto: title L2", "auto: label"]
START = 22  # column V, U left empty as separator


def main(src, dst, coll_csv=None):
    import importlib.util
    coll = load_collection(coll_csv)
    vals = openpyxl.load_workbook(src, data_only=True).worksheets[0]
    wb = openpyxl.load_workbook(src)
    ws = wb.worksheets[0]
    hdr = {c.value: c.column for c in vals[1] if c.value}
    have_auto = "auto: artist" in hdr
    if not have_auto and "Label Artist" in hdr:
        # bootstrap: previous file was made by v1 -> regenerate v1 output to diff against
        spec = importlib.util.spec_from_file_location("v1", __file__.replace("fit_labels.py", "fit_labels_v1.py"))
        v1 = importlib.util.module_from_spec(spec); spec.loader.exec_module(v1)
    auto_start = START + len(NEW_COLS) + 1
    yellow = PatternFill("solid", fgColor="FFF2CC")
    green = PatternFill("solid", fgColor="E2EFDA")
    none = PatternFill(fill_type=None)
    for i, name in enumerate(NEW_COLS):
        ws.cell(row=1, column=START + i, value=name).font = Font(bold=True)
    for i, name in enumerate(AUTO_COLS):
        ws.cell(row=1, column=auto_start + i, value=name).font = Font(bold=True, color="999999")
    stats = dict(rows=0, flag=0, manual=0, manual_ok=0, from_export=0, fallback=0, catno_changed=0)
    report = []
    for r in range(2, vals.max_row + 1):
        g = lambda h: vals.cell(row=r, column=hdr[h]).value if h in hdr else None
        if not g("Artists") and not g("Title"):
            continue
        stats["rows"] += 1
        rid = str(g("Release ID") or "").strip()
        a, apt, afit = fit_artist(g("Artists"))
        tl, tfit = fit_title(g("Title"))
        tl = tl + [""] * (2 - len(tl))
        if rid in coll:
            ll, lpt, lfit = fit_label_line(*coll[rid], take_first=False)
            src_ = "collection export"; stats["from_export"] += 1
        else:
            ll, lpt, lfit = fit_label_line(g("Labels"), g("CatNos"))
            src_ = "fallback: 1st catno"; stats["fallback"] += 1
        info = fit_info_line(g("Year"), g("Country Code"), g("Styles"))
        gen = {"artist": a, "t1": tl[0], "t2": tl[1], "label": ll}

        # previous auto values (what the script wrote last time)
        if have_auto:
            prev = {k: (g(c) or "") for k, c in zip(gen, AUTO_COLS)}
        elif "Label Artist" in hdr:
            pa = v1.fit_artist(g("Artists"))[0]
            pt_ = v1.fit_title(g("Title"))[0] + ["", ""]
            pl = v1.fit_label_line(g("Labels"), g("CatNos"))[0]
            prev = {"artist": pa, "t1": pt_[0], "t2": pt_[1], "label": pl}
        else:
            prev = None
        cur = {"artist": g("Label Artist"), "t1": g("Title L1"), "t2": g("Title L2"), "label": g("Label · CatNo")}
        cur = {k: ("" if v is None else str(v)) for k, v in cur.items()}
        manual = set()
        if prev is not None:
            for k in gen:
                if cur[k] != str(prev[k] or "") and (cur[k] or prev[k]):
                    manual.add("title" if k in ("t1", "t2") else k)
        why, notes = [], []
        if "artist" in manual:
            a = cur["artist"]; apt, afit = check_manual_artist(a)
        if "title" in manual:
            tl = [cur["t1"], cur["t2"]]; tfit = check_manual_title(*tl)
        if "label" in manual:
            ll = cur["label"]; lpt, lfit = check_manual_label(ll)
            notes += style_notes(ll)
            if src_ == "collection export":
                exp_cat = coll[rid][1]
                if exp_cat and exp_cat.lower() not in ll.lower():
                    notes.append(f"collection catno is {exp_cat}")
        elif prev is not None and ll != prev["label"]:
            stats["catno_changed"] += 1
        for name, fit in (("artist", afit), ("title", tfit), ("label", lfit)):
            if fit in ("cut", "manual: too long"):
                why.append(name + (" (manual)" if name in manual else ""))
        if manual:
            stats["manual"] += 1
            status = True if why else "manual ✓"
            stats["manual_ok"] += status == "manual ✓"
            report.append((r, sorted(manual), status, why, notes, a, tl, ll))
        else:
            status = bool(why)
        stats["flag"] += status is True
        row = [a, apt, afit, tl[0], tl[1], tfit, ll, lpt, lfit, info, status,
               ", ".join(why + notes), src_]
        fill = yellow if (status is True or notes) else green if manual else none
        for i, v in enumerate(row):
            c = ws.cell(row=r, column=START + i, value=v)
            c.fill = fill
        for i, k in enumerate(gen):
            ws.cell(row=r, column=auto_start + i, value=gen[k])
    widths = [34, 9, 14, 34, 34, 15, 34, 9, 14, 40, 14, 30, 18]
    for i, w in enumerate(widths):
        ws.column_dimensions[openpyxl.utils.get_column_letter(START + i)].width = w
    for i in range(len(AUTO_COLS)):
        ws.column_dimensions[openpyxl.utils.get_column_letter(auto_start + i)].hidden = True
    ws.auto_filter.ref = f"A1:{openpyxl.utils.get_column_letter(START + len(NEW_COLS) - 1)}{vals.max_row}"
    ws.freeze_panes = "B2"
    wb.save(dst)
    print(stats)
    for x in report:
        print(x)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else None)
