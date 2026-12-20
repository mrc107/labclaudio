#!/usr/bin/env python3
"""Labels v10: like v9, but the scale line fills all the free width of the row.

Row = POS  NUMBER  [line 80..165 to the right edge, or to the QR]; one line
length per label (min 13 mm), so rows on the same label share the scale.

Based on the v4..v7 tick layout (make_labels_v6).

Same header as v2 (make_labels_v4). Tracks: one row per track
  POS  [bar]  BPM
A thin 13 mm line = 80..165 BPM (same on every label), small ticks at 100/120/140;
a vertical stroke crosses it at the track's BPM, same stroke for every source.
Rekordbox BPM; thin stroke = MusicBrainz estimate. Numbers rounded, no "~".
Lighter weights and a lower size cap than v2/v3 so sparse labels stay airy.
One column, or two when needed; records with too many tracks for two columns
fall back to the v2 number grid.
Usage: python3 make_labels_v5.py records.csv labels_v3.xlsx collection.csv out_prefix [height_mm]
"""
import sys

from reportlab.lib.units import mm
from reportlab.pdfgen import canvas

HERE = __file__.rsplit("/", 1)[0]
sys.path.insert(0, HERE)
import fit_labels as F  # noqa: E402
import make_labels_v4 as V  # noqa: E402

V.WT = dict(artist="semi", label="med", genres="reg", pos="med")
V.KMAX = 1.3


def _fmt_int(v, src=None):
    """BPM rounded to the nearest whole number, no '~' (estimate shown by the thin stroke)."""
    return str(int(float(v) + 0.5)) if v else ""


V.fmt_bpm = _fmt_int
_texts_v4 = V.texts_for


def _texts_styles_only(rid, row, sheet, coll):
    """Genre line = Discogs styles only; the broad genre only if a release has no styles."""
    artist, title, label, meta, _ = _texts_v4(rid, row, sheet, coll)
    styles = [x.strip() for x in (row.get("styles") or "").split(";") if x.strip()]
    genres = [x.strip() for x in (row.get("genres") or "").split(";") if x.strip()]
    return artist, title, label, meta, styles or genres


V.texts_for = _texts_styles_only

W, H, WF = V.W, V.H, V.WF
LO, HI = 80.0, 165.0
BAR = 13 * mm
REF = 120.0
COL_GAP = 2.0 * mm
PAD = 0.9 * mm       # space pos|scale
PAD2 = 1.5 * mm      # space scale|number (room for the off-scale chevron)


def bpm_num(t):
    return float(t["bpm"]) if t["bpm"] else None


GROUP_RANGE = 4  # max BPM spread inside one group (= +-2 around the centre)


def group_bpms(vals):
    """Split sorted (bpm, idx) pairs into the fewest groups with spread <= GROUP_RANGE;
    among those, the tightest (smallest total spread). Deterministic DP."""
    vals = sorted(vals)
    n = len(vals)
    best = [(0, 0)] + [None] * n          # (groups, total spread)
    prev = [0] * (n + 1)
    for i in range(1, n + 1):
        for j in range(i - 1, -1, -1):
            spread = vals[i - 1][0] - vals[j][0]
            if spread > GROUP_RANGE:
                break
            cand = (best[j][0] + 1, best[j][1] + spread)
            if best[i] is None or cand < best[i]:
                best[i], prev[i] = cand, j
    out, i = [], n
    while i > 0:
        out.append(vals[prev[i]:i])
        i = prev[i]
    return out[::-1]


def pos_label(idxs, tracks):
    """Track positions in record order; runs of 3+ adjacent tracks -> 'A1–A3'."""
    idxs = sorted(idxs)
    runs, cur = [], [idxs[0]]
    for k in idxs[1:]:
        if k == cur[-1] + 1:
            cur.append(k)
        else:
            runs.append(cur); cur = [k]
    runs.append(cur)
    name = lambda k: tracks[k]["pos"] or "•"
    parts = []
    for r in runs:
        if len(r) >= 3:
            parts.append(f"{name(r[0])}–{name(r[-1])}")
        else:
            parts += [name(k) for k in r]
    return " ".join(parts)


def row_parts(tracks):
    known = [(int(float(t["bpm"]) + 0.5), i) for i, t in enumerate(tracks) if t["bpm"]]
    missing = [i for i, t in enumerate(tracks) if not t["bpm"]]
    rows = []
    for g in group_bpms(known):
        lo, hi = g[0][0], g[-1][0]
        idxs = [i for _, i in g]
        rows.append(dict(first=min(idxs), pos=pos_label(idxs, tracks),
                         bpm=(lo + hi) / 2, lo=lo, hi=hi, est=False,
                         txt=str(int((lo + hi) / 2 + 0.5))))
    # tracks without BPM: one row per run of consecutive tracks, kept in record order
    run = []
    for i in missing + [None]:
        if run and (i is None or i != run[-1] + 1):
            rows.append(dict(first=run[0], pos=pos_label(run, tracks),
                             bpm=None, est=False, txt="—"))
            run = []
        if i is not None:
            run.append(i)
    rows.sort(key=lambda r: r["first"])   # always in record order (A before B)
    return rows


MINBAR = 13 * mm
POSGAP = 1.8 * mm   # space between positions and number


def bar_metrics(rows, sz):
    posw = max(V.tw(r["pos"], V.WT["pos"], sz) for r in rows)
    numw = max(V.tw(r["txt"], "reg", sz) for r in rows)
    return posw, numw, posw + POSGAP + numw + PAD2 + MINBAR


def bar_layout(rows, sz, y0, allow2=True):
    """-> list of (col_x, y_top) per row, or None if it doesn't fit."""
    pitch = sz * 1.28
    posw, numw, roww = bar_metrics(rows, sz)
    n = len(rows)
    # 1 column: rows in the QR band must clear the QR
    fits1 = roww <= WF - V.QR - V.QR_GAP or (y0 + n * pitch <= H - V.QR - 0.3 * mm and roww <= WF)
    if fits1 and y0 + n * pitch <= H:
        return [(0, y0 + i * pitch) for i in range(n)], pitch, (posw, numw), 1
    if not allow2:
        return None
    # 2 columns, right column stops above the QR
    colw = (WF - COL_GAP) / 2
    if roww > colw:
        return None
    nl = int((H - y0) // pitch)
    nr = int((H - V.QR - 0.3 * mm - y0) // pitch)
    if nl + max(nr, 0) < n:
        return None
    left = min(nl, (n + 1) // 2 if n - (n + 1) // 2 <= nr else n - max(nr, 0))
    pos = [(0, y0 + i * pitch) for i in range(left)]
    pos += [(colw + COL_GAP, y0 + i * pitch) for i in range(n - left)]
    return pos, pitch, (posw, numw), 2


def plan_header(texts, k):
    items, gsz, _, _, _, y_head = V.plan(texts, [], k)
    return items, gsz, y_head


def _search(texts, rows, allow2):
    k = V.KMAX
    while k >= 0.7 - 1e-9:
        items, gsz, y_head = plan_header(texts, k)
        if rows:
            lay = bar_layout(rows, gsz, y_head + 0.7 * mm, allow2)
            if lay:
                return k, ("bars", items, gsz, y_head, lay)
        elif y_head <= H:
            return k, ("bars", items, gsz, y_head, ([], 0, (0, 0), 1))
        k = round(k - 0.02, 2)
    return None, None


def best(texts, rows):
    """Prefer one column unless it forces text much smaller than two columns would."""
    k1, r1 = _search(texts, rows, False)
    k2, r2 = _search(texts, rows, True)
    if r1 and (not r2 or k1 >= k2 - 0.25):
        return r1
    return r2


def draw_bar(c, x, y_top, sz, r):
    """Scale line + vertical stroke at the BPM."""
    yb = H - y_top - sz * 0.80          # text baseline
    ly = yb + sz * 0.30                 # scale line at x-height middle
    c.setLineWidth(0.35)
    c.line(x, ly, x + BAR, ly)
    t = sz * 0.16
    for v in (100, 120, 140):                   # reference ticks
        tx = x + (v - LO) / (HI - LO) * BAR
        c.line(tx, ly - t, tx, ly + t)
    if r["bpm"] is None:
        return
    half = sz * 0.42
    sx = lambda v: x + min(max((v - LO) / (HI - LO), 0), 1) * BAR
    x0, x1 = sx(r.get("lo", r["bpm"])), sx(r.get("hi", r["bpm"]))
    stroke = 1.2  # pt: width of a single-BPM cursor
    if x1 - x0 < stroke:            # single value or tiny range: plain stroke
        c.setLineWidth(stroke)
        mx = (x0 + x1) / 2
        c.line(mx, ly - half, mx, ly + half)
    else:                           # range: a block as wide as lo..hi
        c.rect(x0, ly - half, x1 - x0, 2 * half, stroke=0, fill=1)
    v = r["bpm"]
    if v > HI or v < LO:
        # Off the scale: an arrowhead at that end, pointing outward. It is drawn
        # INSIDE the scale (tip exactly on the end) so the printer can't clip it.
        c.setLineWidth(0.5)
        if v > HI:
            tip, base = x + BAR, x + BAR - 1.1 * mm
        else:
            tip, base = x, x + 1.1 * mm
        c.line(base, ly + half * 0.6, tip, ly)
        c.line(tip, ly, base, ly - half * 0.6)
    c.setLineWidth(0.35)


def render(c, rid, texts, tracks):
    rows = row_parts(tracks)
    if rows and not any(r["bpm"] for r in rows):  # no BPM at all: bars add nothing
        V.render(c, rid, texts, V.cells_for(tracks))
        return "grid (no bpm)"
    res = best(texts, rows)
    if res is None:  # too many tracks: v2 number grid
        V.render(c, rid, texts, V.cells_for(tracks))
        return "grid"
    _, items, gsz, y_head, (pos, pitch, (posw, numw), ncols) = res
    y = 0
    for _, ls, s, wt in items:
        for line in ls:
            V.draw_text(c, 0, H - (y + s * 0.80), line, wt, s)
            y += s * V.LH
    yr = y_head - 0.45 * mm
    c.setLineWidth(0.4)
    c.line(0, H - yr, W, H - yr)
    global BAR
    start = posw + POSGAP + numw + PAD2            # line start, relative to column x
    if ncols == 1:
        in_qr = any(yt + pitch > H - V.QR for _, yt in pos)
        right = (WF - V.QR - V.QR_GAP) if in_qr else WF
        BAR = right - start
    else:
        colw = (WF - COL_GAP) / 2
        BAR = colw - start
    for (x, yt), r in zip(pos, rows):
        base = H - (yt + gsz * 0.80)
        V.draw_text(c, x, base, r["pos"], V.WT["pos"], gsz)
        nx = x + posw + POSGAP + numw - V.tw(r["txt"], "reg", gsz)   # right-aligned numbers
        V.draw_text(c, nx, base, r["txt"], "reg", gsz)
        draw_bar(c, x + start, yt, gsz, r)
    V.draw_qr(c, rid)
    return f"bars{ncols}"


def main(rec_csv, sheet_xlsx, coll_csv, out_prefix):
    sheet = V.load_sheet(sheet_xlsx)
    coll = F.load_collection(coll_csv)
    recs = V.load_records(rec_csv)
    names = {"all": "all-bpm", "partial": "partial-bpm", "none": "no-bpm"}
    canv = {g: canvas.Canvas(f"{out_prefix}_{n}.pdf", pagesize=(W, H)) for g, n in names.items()}
    counts = {g: 0 for g in names}
    modes = {}
    for rid, r in recs.items():
        g = V.bpm_group(r["tracks"])
        texts = V.texts_for(rid, r["row"], sheet, coll)
        m = render(canv[g], rid, texts, r["tracks"])
        modes[m] = modes.get(m, 0) + 1
        canv[g].showPage()
        counts[g] += 1
    for c in canv.values():
        c.save()
    print(counts, modes)


if __name__ == "__main__":
    main(*sys.argv[1:5])
