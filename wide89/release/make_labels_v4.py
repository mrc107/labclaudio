#!/usr/bin/env python3
"""Labels v2 layout: as large as each label allows.

records.csv + labels v3.xlsx (+ Discogs collection export) ->
  <prefix>_all-bpm.pdf, _partial-bpm.pdf, _no-bpm.pdf   (51 x 39 mm, no margins)

Per label, one scale factor is searched (largest that fits): every line has a
target size = base x scale. Lines:
  artist (bold, up to 2 lines) / title (up to 2 lines) / LABEL · CATNO /
  year · country · RPM / genres+styles (always its own line) / rule /
  track grid (pos + BPM)            QR to the Discogs release, bottom-right.
Text: hand-edited cells from the sheet are used as written; everything else
uses the full cleaned text (fit_labels rules) and is only cut if it can't fit.
Usage: python3 -I make_labels_v4.py records.csv labels_v3.xlsx collection.csv out_prefix [height_mm]
"""
import csv
import os
import sys
from collections import OrderedDict

import openpyxl
from reportlab.graphics import renderPDF
from reportlab.graphics.barcode.qr import QrCodeWidget
from reportlab.graphics.shapes import Drawing
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

HERE = __file__.rsplit("/", 1)[0]
sys.path.insert(0, HERE)
import fit_labels as F  # noqa: E402

W = float(os.environ.get("LABEL_W", "51")) * mm
H = float(sys.argv[5]) * mm if len(sys.argv) > 5 else 39 * mm
WF = W - 0.4 * mm   # fit width: text may start at the edge but never end exactly on it

# ---------- fonts: Fira Sans Condensed, per-character fallback ----------
FIRA = HERE + "/fonts/FiraSansCondensed-{}-{}.ttf"
LD = "/usr/share/fonts/truetype/liberation/"
DJ = "/usr/share/fonts/truetype/dejavu/"
REG_FONTS = {
    "F4": FIRA.format("Regular", "latin"), "F4x": FIRA.format("Regular", "latin-ext"),
    "F5": FIRA.format("Medium", "latin"), "F5x": FIRA.format("Medium", "latin-ext"),
    "F6": FIRA.format("SemiBold", "latin"), "F6x": FIRA.format("SemiBold", "latin-ext"),
    "F7": FIRA.format("Bold", "latin"), "F7x": FIRA.format("Bold", "latin-ext"),
    "LR": LD + "LiberationSansNarrow-Regular.ttf", "LB": LD + "LiberationSansNarrow-Bold.ttf",
    "DR": DJ + "DejaVuSansCondensed.ttf", "DB": DJ + "DejaVuSansCondensed-Bold.ttf",
    "FS": "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
    "JP": "/usr/share/fonts/opentype/ipafont-gothic/ipagp.ttf",
}
for n, p in REG_FONTS.items():
    pdfmetrics.registerFont(TTFont(n, p))
CMAPS = {n: set(pdfmetrics.getFont(n).face.charToGlyph) for n in REG_FONTS}
# weight -> chain
CHAIN = {
    "reg": ["F4", "F4x", "LR", "DR", "FS", "JP"],
    "med": ["F5", "F5x", "LR", "DR", "FS", "JP"],
    "semi": ["F6", "F6x", "LB", "DB", "FS", "JP"],
    "bold": ["F7", "F7x", "LB", "DB", "FS", "JP"],
}
# weight per role and max scale: overridable by later layouts
WT = dict(artist="bold", label="semi", genres="med", pos="semi")
KMAX = 1.7
# --- how high the glyphs of a line actually reach above the baseline --------
# Needed because the first line sits at the very top edge: a plain cap fits in
# 0.80 em, but "Â", "JÄK" or "(" reach higher and the printer would shave them.
try:
    from fontTools.pens.boundsPen import BoundsPen
    from fontTools.ttLib import TTFont as _TTF
except ImportError:                       # no fontTools: stay safe, lose a little space
    BoundsPen = None
_TOPS, _FACES = {}, {}
TOP_FALLBACK = 1.0                        # em above baseline, covers accented capitals


def glyph_top(font, ch):
    """Top of one glyph in em units, or None when it has no ink."""
    key = (font, ch)
    if key in _TOPS:
        return _TOPS[key]
    if BoundsPen is None:
        return TOP_FALLBACK
    if font not in _FACES:
        f = _TTF(REG_FONTS[font])
        _FACES[font] = (f.getGlyphSet(), f["cmap"].getBestCmap(), f["head"].unitsPerEm)
    gs, cmap, upm = _FACES[font]
    name = cmap.get(ord(ch))
    top = None
    if name and name in gs:
        pen = BoundsPen(gs)
        gs[name].draw(pen)
        if pen.bounds:
            top = pen.bounds[3] / upm
    _TOPS[key] = top
    return top


def ink_top(text, wt, size):
    """Points above the baseline that this string really inks."""
    tops = [glyph_top(f, ch) for f, chunk in runs(text, wt) for ch in chunk]
    tops = [t for t in tops if t is not None]
    return (max(tops) if tops else 0.0) * size


ZW = dict.fromkeys(map(ord, "​‌‍﻿"), None)
ELL = "…"


def runs(text, wt):
    out = []
    for ch in text.translate(ZW):
        f = next((f for f in CHAIN[wt] if ord(ch) in CMAPS[f]), CHAIN[wt][0])
        if out and out[-1][0] == f:
            out[-1][1] += ch
        else:
            out.append([f, ch])
    return out


def tw(text, wt, size):
    return sum(pdfmetrics.stringWidth(t, f, size) for f, t in runs(text, wt))


def draw_text(c, x, y, text, wt, size):
    for f, t in runs(text, wt):
        c.setFont(f, size)
        c.drawString(x, y, t)
        x += pdfmetrics.stringWidth(t, f, size)
    return x


def cut(text, wt, size, maxw):
    if tw(text, wt, size) <= maxw:
        return text
    words = text.split(" ")
    for n in range(len(words) - 1, 0, -1):
        cand = " ".join(words[:n]).rstrip(" ,/&-:·") + ELL
        if tw(cand, wt, size) <= maxw:
            return cand
    while text and tw(text + ELL, wt, size) > maxw:
        text = text[:-1]
    return text + ELL


def wrap(text, wt, size, maxw):
    lines, cur = [], ""
    for w in text.split(" "):
        cand = (cur + " " + w).strip()
        if not cur or tw(cand, wt, size) <= maxw:
            cur = cand
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def block(text, wt, target, minsize, maxlines, maxw=None):
    """-> (lines, size). Prefer 1 line down to 85% of target, then wrap, then cut."""
    maxw = WF if maxw is None else maxw
    target = max(target, minsize)
    text = " ".join(str(text).split())
    if not text:
        return [], target
    sizes = []
    s = target
    while s >= minsize - 1e-6:
        sizes.append(round(s, 2))
        s -= 0.25
    for s in sizes:
        if s < max(minsize, target * 0.85):
            break
        if tw(text, wt, s) <= maxw:
            return [text], s
    for s in sizes:
        ls = wrap(text, wt, s, maxw)
        if len(ls) <= maxlines and all(tw(l, wt, s) <= maxw for l in ls):
            return ls, s
    s = sizes[-1] if sizes else minsize
    ls = wrap(text, wt, s, maxw)
    ls = ls[:maxlines]
    rest = " ".join(wrap(text, wt, s, maxw)[maxlines - 1:])
    ls[-1] = cut(rest, wt, s, maxw)
    ls = [cut(l, wt, s, maxw) for l in ls]
    return ls, s


# ---------- data ----------
def load_sheet(path):
    ws = openpyxl.load_workbook(path, data_only=True).worksheets[0]
    hdr = {c.value: c.column for c in ws[1] if c.value}
    out = {}
    for r in range(2, ws.max_row + 1):
        g = lambda h: ws.cell(row=r, column=hdr[h]).value if h in hdr else None
        rid = str(g("Release ID") or "").strip()
        if not rid:
            continue
        man = lambda col: str(g(col) or "").startswith("manual")
        out[rid] = dict(
            artist=str(g("Label Artist") or "") if man("Artist fit") else None,
            title=" ".join(x for x in (str(g("Title L1") or ""), str(g("Title L2") or "")) if x)
            if man("Title fit") else None,
            label=str(g("Label · CatNo") or "") if man("Label fit") else None,
        )
    return out


def load_records(path):
    recs = OrderedDict()
    for row in csv.DictReader(open(path, newline="", encoding="utf-8")):
        r = recs.setdefault(row["discogs_id"], dict(row=row, tracks=[]))
        if row["pos"] or row["track"]:
            r["tracks"].append(row)
    import rpm_sides                              # side -> speed for "33/45" releases (rpm_sides.csv next to the records file)
    rpm_sides.apply(recs, path)
    return recs


def fmt_bpm(v, src):
    if not v:
        return ""
    b = float(v)
    s = f"{b:.0f}" if abs(b - round(b)) < 0.05 else f"{b:.1f}"
    return ("~" + s) if src == "musicbrainz" else s


def bpm_group(tracks):
    has = [bool(t["bpm"]) for t in tracks]
    if has and all(has):
        return "all"
    return "partial" if any(has) else "none"


def texts_for(rid, row, sheet, coll):
    man = sheet.get(rid, {})
    artist = man.get("artist") or F.clean_artist(row["artist"])
    title = man.get("title") or F.clean_title(row["release"])
    if man.get("label"):
        label = (man["label"], None)             # manual: printed as written
    else:
        lab, cat = coll.get(rid, (row["label"], row["catno"]))
        lab = F.clean_common(lab)
        if lab.lower().startswith("not on label"):
            lab = "Self-released"
        label = (lab.upper(), cat)
    rpm = row.get("rpm") or ""
    if row.get("slowit") == "yes" and rpm == "45":
        rpm += " ▸33"
    meta = " · ".join(x for x in (row.get("year"), row.get("country_code"),
                                   f"{rpm} RPM" if rpm else "") if x)
    genres = [g.strip() for g in (row.get("genres") or "").split(";") if g.strip()]
    styles = [s.strip() for s in (row.get("styles") or "").split(";") if s.strip()]
    gs = styles + [g for g in genres if g not in styles] if styles else genres
    return artist, title, label, meta, gs


# ---------- layout ----------
BASE = dict(artist=10, title=8.5, label=7.5, meta=7, genres=7, grid=7.5)
FLOOR = dict(artist=7, title=6.5, label=6, meta=6, genres=5.5, grid=5)
LH = 1.13          # line pitch / size
QR = 12 * mm
QR_GAP = 1.5 * mm
GAP_CELL = 2.2 * mm


def label_line(lab, cat, target, minsize):
    target = max(target, minsize)
    if cat is None:  # manual text
        ls, s = block(lab, WT["label"], target, minsize, 1)
        return (ls[0] if ls else ""), s
    sep = " · "
    full = f"{lab}{sep}{cat}" if cat else lab
    s = target
    while s >= minsize - 1e-6:
        if tw(full, WT["label"], s) <= WF:
            return full, s
        s -= 0.25
    s = minsize
    budget = WF - (tw(sep + cat, WT["label"], s) if cat else 0)
    return cut(lab, WT["label"], s, budget) + (sep + cat if cat else ""), s


def genres_line(gs, target, minsize):
    target = max(target, minsize)
    gs = list(gs)
    while gs:
        line = ", ".join(gs)
        s = target
        while s >= minsize - 1e-6:
            if tw(line, WT["genres"], s) <= WF:
                return line, s
            s -= 0.25
        gs.pop()  # drop the last style, retry
    return "", target


def grid_layout(cells, sz, y_top):
    """Rows of cells; rows whose bottom dips into the QR band use the narrow width."""
    rows, cur, x, y = [], [], 0, y_top
    pitch = sz * 1.18
    def maxw_for(y):  # y = top of row, measured from page top
        return WF - QR - QR_GAP if (H - (y + pitch)) < QR else WF
    mw = maxw_for(y)
    for p, v in cells:
        w = tw(p, WT["pos"], sz) + tw(" " + v, "reg", sz)
        if cur and x + w > mw:
            rows.append(cur); y += pitch; mw = maxw_for(y); cur, x = [], 0
        cur.append((p, v, w)); x += w + GAP_CELL
    if cur:
        rows.append(cur); y += pitch
    return rows, y, pitch


def plan(texts, cells, k):
    artist, title, (lab, cat), meta, gs = texts
    t = {r: BASE[r] * k for r in BASE}
    items = []  # (kind, lines, size, weight)
    a_ls, a_s = block(artist, WT["artist"], t["artist"], FLOOR["artist"], 2)
    items.append(("text", a_ls, a_s, WT["artist"]))
    if title:
        t_ls, t_s = block(title, "reg", t["title"], FLOOR["title"], 2)
        items.append(("text", t_ls, t_s, "reg"))
    l_txt, l_s = label_line(lab, cat, t["label"], FLOOR["label"])
    items.append(("text", [l_txt], l_s, WT["label"]))
    if meta:
        m_ls, m_s = block(meta, "reg", t["meta"], FLOOR["meta"], 1)
        items.append(("text", m_ls, m_s, "reg"))
    g_txt, g_s = genres_line(gs, t["genres"], FLOOR["genres"])
    if g_txt:
        items.append(("text", [g_txt], g_s, WT["genres"]))
    y = 0
    for _, ls, s, _ in items:
        y += len(ls) * s * LH
    y += 0.9 * mm  # rule + gaps
    gsz = t["grid"]
    rows, y_end, pitch = grid_layout(cells, gsz, y + 0.6 * mm) if cells else ([], y, 0)
    return items, gsz, rows, y_end, pitch, y


def best_plan(texts, cells):
    k = KMAX
    while k >= 0.7:
        p = plan(texts, cells, k)
        if p[3] <= H:
            return p, k, False
        k = round(k - 0.02, 2)
    # last resort: shrink grid further at the smallest header
    p = plan(texts, cells, 0.7)
    items, _, _, _, _, y_head = p
    g = BASE["grid"] * 0.7
    while g > FLOOR["grid"]:
        g -= 0.25
        rows, y_end, pitch = grid_layout(cells, g, y_head + 0.6 * mm)
        if y_end <= H:
            return (items, g, rows, y_end, pitch, y_head), 0.7, False
    return p, 0.7, True


def draw_qr(c, rid):
    w = QrCodeWidget(f"https://www.discogs.com/release/{rid}", barLevel="M", barBorder=0)
    x0, y0, x1, y1 = w.getBounds()
    d = Drawing(QR, QR, transform=[QR / (x1 - x0), 0, 0, QR / (y1 - y0), 0, 0])
    d.add(w)
    renderPDF.draw(d, c, W - QR, 0)


def render(c, rid, texts, cells):
    (items, gsz, rows, y_end, pitch, y_head), k, over = best_plan(texts, cells)
    y = 0
    for _, ls, s, wt in items:
        for line in ls:
            draw_text(c, 0, H - (y + s * 0.80), line, wt, s)
            y += s * LH
    yr = y_head - 0.45 * mm
    c.setLineWidth(0.4)
    c.line(0, H - yr, W, H - yr)
    y = y_head + 0.6 * mm
    for rw in rows:
        x = 0
        base = H - (y + gsz * 0.82)
        for p, v, w in rw:
            xe = draw_text(c, x, base, p, WT["pos"], gsz)
            draw_text(c, xe, base, " " + v, "reg", gsz)
            x += w + GAP_CELL
        y += pitch
    draw_qr(c, rid)
    return k, gsz, over


def cells_for(tracks):
    out = []
    for t in tracks:
        b = fmt_bpm(t["bpm"], t["bpm_source"]) or "—"
        b33 = fmt_bpm(t["bpm_at_33"], t["bpm_source"])
        out.append((t["pos"] or "•", b + (f"/{b33}" if b33 else "")))
    return out


def main(rec_csv, sheet_xlsx, coll_csv, out_prefix):
    sheet = load_sheet(sheet_xlsx)
    coll = F.load_collection(coll_csv)
    recs = load_records(rec_csv)
    names = {"all": "all-bpm", "partial": "partial-bpm", "none": "no-bpm"}
    canv = {g: canvas.Canvas(f"{out_prefix}_{n}.pdf", pagesize=(W, H)) for g, n in names.items()}
    counts = {g: 0 for g in names}
    ks, over_list, cut_list = [], [], []
    for rid, r in recs.items():
        g = bpm_group(r["tracks"])
        texts = texts_for(rid, r["row"], sheet, coll)
        k, gsz, over = render(canv[g], rid, texts, cells_for(r["tracks"]))
        canv[g].showPage()
        counts[g] += 1
        ks.append(k)
        if over:
            over_list.append(texts[0])
    for c in canv.values():
        c.save()
    ks.sort()
    print(counts, "scale min/median/max:", ks[0], ks[len(ks) // 2], ks[-1])
    print("grid pt median:", round(BASE["grid"] * ks[len(ks) // 2], 1), "artist pt median:", round(BASE["artist"] * ks[len(ks) // 2], 1))
    print("overflow:", over_list)


if __name__ == "__main__":
    main(*sys.argv[1:5])
