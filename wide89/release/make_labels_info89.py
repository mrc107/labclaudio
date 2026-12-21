#!/usr/bin/env python3
"""Info label for wide stock (89 x 36 mm): same text as make_labels_v15, laid out for the wider face.

Top-down stack: artist (up to 2 lines), title (up to 2 lines), LABEL · CATNO, and one bottom row with
year · country · RPM on the left and the styles on the right. The QR (5 printer dots per module = 12.3 mm,
integer dots so it stays sharp at 300 dpi) sits top-right; only lines that overlap its band use the narrower
width, everything below it runs the full label width. Text scale is the largest that fits, then the spare
height is spread between the blocks.

Usage (container, cwd = labels root):  LABEL_W=89 python3 make_labels_info89.py ...   (see wide89/preview.py)
"""
import math
import os
import sys

from reportlab.lib.units import mm

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import make_labels_v14 as S  # noqa: E402  (sets up V, Q and the 51/89 mm width from LABEL_W)

import bpm_label as B  # noqa: E402  (same circle scale as the BPM label)

Q, V, F = S.Q, S.V, S.F
W, H = S.W, S.H
Q.QR_DOTS = 5                         # 29 modules x 5 dots / 300 dpi = 12.3 mm
QR_GAP = 1.4 * mm
BASE = dict(artist=15.0, title=10.5, label=8.6, row=8.0)
FLOOR = dict(artist=8.0, title=6.5, label=6.0, row=6.0)
GAP = 0.9 * mm                        # minimum space between blocks
GAP_MAX = 2.4 * mm
BOTTOM = 0.4 * mm                     # keep descenders off the bottom edge
LH = V.LH

# ---- printer dead dots: two white lines at a fixed distance from the label's TOP edge (measured 15 Dec 2026, 89 x 36 label) ----
# thick line 23.2-23.7 mm, thin line 24.7-24.85 mm; bands below add 0.2 mm each side (reading accuracy is one 0.25 mm tick).
# The thin band already falls in the gap between the title and the label slots; the title's descenders reach the thick band,
# so the title block moves up just enough to end above DEAD[0][0] (see _render). wide89/deadline_check.py counts the ink.
DEAD = ((23.0 * mm, 23.9 * mm), (24.5 * mm, 25.05 * mm))      # mm from the top edge of the label, as points


def ink_bottom(text, wt, size):
    """Points that the glyphs of a string reach BELOW the baseline (descenders); 0.25 em if fontTools is missing."""
    if V.BoundsPen is None:
        return 0.25 * size
    low = 0.0
    for f, chunk in V.runs(text, wt):
        V.glyph_top(f, "x")                          # makes sure V._FACES[f] is loaded
        gs, cmap, upm = V._FACES[f]
        for ch in set(chunk):
            name = cmap.get(ord(ch))
            if name and name in gs:
                pen = V.BoundsPen(gs)
                gs[name].draw(pen)
                if pen.bounds:
                    low = min(low, pen.bounds[1] / upm)
    return -low * size

def ink_top(text, wt, size):
    """Points that the tallest glyph of a string reaches ABOVE the baseline; 0.8 em when it cannot be measured."""
    tops = [V.glyph_top(f, ch) for f, chunk in V.runs(text, wt) for ch in set(chunk)]
    return max([t for t in tops if t], default=0.8) * size


# ---- BPM scale at the very top: circle k is centred on 125 * 1.02**k BPM (k = -26..16, about 75..172 BPM) ----
# 2 % per circle (the BPM label uses 4 %): the printed numbers carry the exact values, the circles the zone.
BASE_BPM, STEP = 125.0, 1.02
K_MIN, K_MAX = -26, 16
N_CIRC = K_MAX - K_MIN + 1
SCALE_K = (-24, -16, -8, 0, 8, 16)    # scale numbers shown when a release has no BPM (77 91 107 125 146 171)
OV_R = 0.8 * mm                       # circle radius
OV_HEAD_SZ = 6.0                      # pt, scale numbers when a release has no BPM
OV_NUM_SZ = 6.0                       # pt, the release's BPM values
OV_HEAD_H = OV_NUM_SZ * 0.75 + 0.45 * mm
OV_H = OV_HEAD_H + 2 * OV_R
OV_SIDE = 2.2 * mm                    # room left/right of the outer circle centres for the off-scale arrowheads


def circle_idx(bpm):
    """0..N_CIRC-1 on the scale, -1 below it, N_CIRC above it."""
    k = round(math.log(bpm / BASE_BPM) / math.log(STEP))
    return max(-1, min(N_CIRC, k - K_MIN))


# ---- fixed grid: every label has the same four text slots, and the baselines never move ----
# Each slot is as tall as its biggest possible text; the text shrinks inside the slot, the baseline stays put.
MAXS = dict(artist=20.0, title=15.0, label=10.5, row=9.5)    # was 23 / 15 / 9.5 / 7.5: sizes step down evenly, year/country/styles readable
SLOT = {k: v * LH for k, v in MAXS.items()}          # a slot holds one line at max size, or two at half of it
BASE["row"] = MAXS["row"]
TOP = OV_H + 0.35 * mm + OV_NUM_SZ * 0.72 + 1.0 * mm       # constant: the scale band always reserves its lower lane too


def fit_slot(text, wt, maxw, kind):
    """-> (lines, size): the largest text that fits the slot, one line or two (wrapped); cut as a last resort."""
    text = " ".join(str(text).split())
    if not text:
        return [], MAXS[kind]
    top, floor = MAXS[kind], FLOOR.get(kind, 5.5)
    one = next((s / 4 for s in range(int(top * 4), int(floor * 4) - 1, -1) if V.tw(text, wt, s / 4) <= maxw), None)
    two = None
    for q in range(int(min(top, SLOT[kind] / (2 * LH)) * 4), int(floor * 4) - 1, -1):
        ls = V.wrap(text, wt, q / 4, maxw)
        if len(ls) <= 2 and all(V.tw(l, wt, q / 4) <= maxw for l in ls):
            two = (ls, q / 4)
            break
    if one is not None and (two is None or one >= two[1]):
        return [text], one
    if two:
        return two
    ls, sz = V.block(text, wt, floor, floor, 2, maxw)
    return ls, sz


TRACK = 0.05                                   # em of extra letter-spacing on the all-caps label line


def tw_track(text, size):
    return V.tw(text, V.WT["label"], size) + len(text) * TRACK * size


def draw_track(c, x, y, text, wt, size):
    for f, t in V.runs(text, wt):
        tx = c.beginText(x, y)
        tx.setFont(f, size)
        tx.setCharSpace(TRACK * size)
        tx.textOut(t)
        tx.setCharSpace(0)                             # Tc persists in the PDF text state: reset it
        c.drawText(tx)
        x += V.pdfmetrics.stringWidth(t, f, size) + len(t) * TRACK * size


def label_slot(texts, maxw):
    lab, cat = texts[2]
    full = f"{lab} · {cat}" if cat else lab
    top, floor = MAXS["label"], FLOOR["label"]
    s = top
    while s > floor and tw_track(full, s) > maxw:
        s -= 0.25
    if tw_track(full, s) <= maxw:
        return full, s
    tail = f" · {cat}" if cat else ""
    return V.cut(lab, V.WT["label"], s, (maxw - tw_track(tail, s)) / (1 + len(lab) * TRACK * s / max(V.tw(lab, V.WT["label"], s), 1))) + tail, s


def _bottom_row(texts, k):
    """year · country · RPM left, styles right, one line, full width; styles are dropped from the end if needed."""
    meta, gs = texts[3], list(texts[4])
    s = max(BASE["row"] * k, FLOOR["row"])
    s = min(s, BASE["row"] * 1.3)
    while True:
        right = ", ".join(gs)
        need = V.tw(meta, "med", s) + (V.tw(right, "med", s) + 2.5 * mm if right else 0)
        if need <= V.WF or not gs:
            if need > V.WF:
                s2 = s
                while s2 > FLOOR["row"] and V.tw(meta, "med", s2) > V.WF:
                    s2 -= 0.25
                return meta, "", s2
            return meta, right, s
        if s - 0.25 >= FLOOR["row"] and V.tw(meta, "med", s - 0.25) + V.tw(right, "med", s - 0.25) + 2.5 * mm <= V.WF:
            s -= 0.25
        else:
            gs.pop()


def _circle_parts(members):
    """members = [(track order, bpm)] of one circle -> (number, delta). The most principal track (first in play order)
    gives the number; delta is +x (the others are higher), -x (lower) or ±x (both), x = the largest gap; '' if none."""
    members = sorted(members)
    p = members[0][1]
    d = [m[1] - p for m in members[1:]]
    up, down = max([x for x in d if x > 0], default=0), -min([x for x in d if x < 0], default=0)
    delta = f"±{max(up, down)}" if up and down else f"+{up}" if up else f"-{down}" if down else ""
    return str(p), delta


def _assign(groups, size, gap=0.45 * mm):
    """Two lanes, above and below the circles. A circle with several BPMs shows the principal one above and the others below when
    both fit, else all of them in one label (above, else below); only if not, it gets the principal BPM above and the delta (+x/-x/±x) below. When that number
    would touch the previous one above, number+delta go below instead; if the lane is still busy the label slides right.
    Finally both lanes are pushed back left from the right edge. -> [(x, text, 'up'|'down')] or None (no room)."""
    lanes = {"up": [], "down": []}                       # [x, width, text], left to right
    w = lambda t: V.tw(t, "med", size)
    clamp = lambda x, wd: min(max(x, wd / 2), W - wd / 2)
    free = lambda lane, x, wd: not lanes[lane] or x - wd / 2 >= lanes[lane][-1][0] + lanes[lane][-1][1] / 2 + gap
    for x, members in groups:
        n, dl = _circle_parts(members)
        if dl:                                           # different BPMs in one circle: write them all if there is room
            rest = "/".join(str(v) for v in sorted({m[1] for m in members} - {int(n)}))
            xs_u, xs_d = clamp(x, w(n)), clamp(x, w(rest))
            if free("up", xs_u, w(n)) and free("down", xs_d, w(rest)):      # the principal above, the others below
                lanes["up"].append([xs_u, w(n), n])
                lanes["down"].append([xs_d, w(rest), rest])
                continue
            full = "/".join(str(v) for v in sorted({m[1] for m in members}))
            xf = clamp(x, w(full))
            if free("up", xf, w(full)):
                lanes["up"].append([xf, w(full), full])
                continue
            if free("down", xf, w(full)):
                lanes["down"].append([xf, w(full), full])
                continue                                 # otherwise fall back to the principal BPM + delta
        xu, xd = clamp(x, w(n)), clamp(x, w(dl)) if dl else x
        if free("up", xu, w(n)) and (not dl or free("down", xd, w(dl))):
            lanes["up"].append([xu, w(n), n])
            if dl:
                lanes["down"].append([xd, w(dl), dl])
            continue
        both = n + dl
        xb = clamp(x, w(both))
        if lanes["down"]:
            last = lanes["down"][-1]
            xb = max(xb, last[0] + last[1] / 2 + gap + w(both) / 2)
        lanes["down"].append([xb, w(both), both])
    out = []
    for lane, items in lanes.items():
        for i in range(len(items) - 1, -1, -1):          # push back left from the right edge
            lim = W if i == len(items) - 1 else items[i + 1][0] - items[i + 1][1] / 2 - gap
            items[i][0] = min(items[i][0], lim - items[i][1] / 2)
        if items and items[0][0] - items[0][1] / 2 < 0:
            return None
        out += [(x, t, lane) for x, _, t in items]
    return out


def plan_overview(tracks):
    seq = [v for part in B.discs(tracks or []) for v in map(B.heard_bpm, part)]
    items = [(n, v, circle_idx(v)) for n, v in enumerate(seq) if v is not None]
    idxs = [i for _, _, i in items]
    ov = dict(idxs=idxs, filled={min(N_CIRC - 1, max(0, i)) for i in idxs}, items=items, place=[], size=OV_NUM_SZ,
              below=0.0)
    x0, x1 = OV_SIDE + OV_R, W - OV_SIDE - OV_R
    ov["x0"], ov["pitch"] = x0, (x1 - x0) / (N_CIRC - 1)
    if items:
        by = {}
        for n, v, i in items:
            by.setdefault(min(N_CIRC - 1, max(0, i)), []).append((n, v))
        groups = [[x0 + i * ov["pitch"], m] for i, m in sorted(by.items())]
        while True:                                        # biggest size that fits; else merge the two closest circles
            place = None
            for size in (OV_NUM_SZ,):                # never below 6 pt: crowded circles fall back to +x/-x, then merge
                place = _assign(groups, size)
                if place:
                    break
            if place or len(groups) < 2:
                break
            j = min(range(len(groups) - 1), key=lambda n: groups[n + 1][0] - groups[n][0])
            groups[j:j + 2] = [[(groups[j][0] + groups[j + 1][0]) / 2, groups[j][1] + groups[j + 1][1]]]
        ov["place"], ov["size"] = place or [], size
        if any(pl[2] == "down" for pl in ov["place"]):     # something sits below the circles: reserve a band for it
            ov["below"] = 0.35 * mm + size * 0.72
    ov["top"] = OV_H + ov["below"] + 1.0 * mm
    return ov


def draw_overview(c, ov):
    """The scale along the top edge: circles holding a track BPM are filled; BPM numbers above, deltas below."""
    x0, pitch = ov["x0"], ov["pitch"]
    cy = H - (OV_HEAD_H + OV_R)
    if not ov["items"]:                                    # no BPM known: just the scale numbers
        for k in SCALE_K:
            label = str(int(BASE_BPM * STEP ** k + 0.5))
            w = V.tw(label, "med", OV_HEAD_SZ)
            V.draw_text(c, x0 + (k - K_MIN) * pitch - w / 2, cy + OV_R + 0.45 * mm, label, "med", OV_HEAD_SZ)
    size = ov["size"]
    for x, text, lane in ov["place"]:
        y = cy + OV_R + 0.45 * mm if lane == "up" else cy - OV_R - 0.3 * mm - size * 0.72
        V.draw_text(c, x - V.tw(text, "med", size) / 2, y, text, "med", size)
    c.setLineWidth(0.3)
    for i in range(N_CIRC):
        c.circle(x0 + i * pitch, cy, OV_R, stroke=1, fill=1 if i in ov["filled"] else 0)
    if -1 in ov["idxs"]:
        B.arrow(c, x0 - OV_R - 0.5 * mm, cy, -1)
    if N_CIRC in ov["idxs"]:
        B.arrow(c, W - 0.3 * mm, cy, 1)


TITLE_REG_ABOVE = 11.0                 # pt: titles larger than this use Regular, smaller ones Medium


def draw_leaders(c, ov):
    """A short dash joins a BPM number to its circle when the number was slid sideways (> 0.6 mm) to make room."""
    cxs = [ov["x0"] + i * ov["pitch"] for i in sorted(ov["filled"])]
    if not cxs:
        return
    cy = H - (OV_HEAD_H + OV_R)
    c.setLineWidth(0.25)
    for x, text, lane in ov["place"]:
        cx = min(cxs, key=lambda q: abs(q - x))
        if abs(cx - x) < 0.6 * mm:
            continue
        hw = V.tw(text, "med", ov["size"]) / 2
        tx = min(max(cx, x - hw + 0.3 * mm), x + hw - 0.3 * mm)
        if lane == "up":
            c.line(cx, cy + OV_R, tx, cy + OV_R + 0.4 * mm)
        else:
            c.line(cx, cy - OV_R, tx, cy - OV_R - 0.25 * mm)


def _render(c, rid, texts, tracks=None):
    img, qr_s = Q.qr_image(rid)
    ov = plan_overview(tracks)
    draw_overview(c, ov)
    draw_leaders(c, ov)
    narrow = V.WF - qr_s - QR_GAP                       # artist and title always sit beside the QR
    artist, title = texts[0], texts[1]
    row_top = H - BOTTOM - SLOT["row"]                  # the bottom row's slot is the last one from the top
    gap = (row_top - TOP - sum(SLOT[k] for k in ("artist", "title", "label")) ) / 3
    y = TOP
    for kind, txt, wt in (("artist", artist, V.WT["artist"]), ("title", title, "med")):
        if txt:
            ls, sz = fit_slot(txt, wt, narrow, kind)
            if kind == "title" and sz > TITLE_REG_ABOVE:     # big titles in Regular so they do not compete with the label
                wt = "reg"
                ls, sz = fit_slot(txt, wt, narrow, kind)
            base = y + 0.80 * (MAXS[kind] if len(ls) == 1 else sz)
            if kind == "title" and ls:                       # dead-dot line: the last line's descenders must end above DEAD[0][0]
                low = base + (len(ls) - 1) * sz * LH + ink_bottom(ls[-1], wt, sz)
                base -= max(0.0, low - (DEAD[0][0] - MARGIN_T))        # inner canvas starts MARGIN_T below the label's top edge
            for n, line in enumerate(ls):
                V.draw_text(c, 0, H - (base + n * sz * LH), line, wt, sz)
        y += SLOT[kind] + gap
    line, sz = label_slot(texts, V.WF)
    base = y + 0.80 * MAXS["label"]
    top = MARGIN_T + base - ink_top(line, V.WT["label"], sz)          # distance from the label's top edge
    if top < DEAD[1][1] and MARGIN_T + base > DEAD[1][0]:             # dead-dot line: start the glyphs just below it
        base += DEAD[1][1] - top
    draw_track(c, 0, H - base, line, V.WT["label"], sz)
    meta, right, rs = _bottom_row(texts, 1.0)
    yb = BOTTOM + 0.22 * MAXS["row"]                   # fixed baseline just above the bottom edge
    V.draw_text(c, 0, yb, meta, "med", rs)
    if right:
        V.draw_text(c, V.WF - V.tw(right, "med", rs), yb, right, "med", rs)
    c.drawImage(img, Q.snap(W - qr_s), Q.snap(H - TOP - qr_s), qr_s, qr_s)
    return dict()


# Printable area of the DYMO LabelWriter 450 on the 89 x 36 label (measured on paper 15 Dec 2026): the head cannot reach about
# 5.7 mm at the left end, 1.0 mm at the top and 1.5 mm at the bottom. The right 3 mm are kept free (printer setup). Nothing is
# scaled: the label is laid out inside this area. arrivals/printpage.py turns the page for the driver.
# Printable area. L 7.0: Acrobat's paper (DYMO 99012/30321) cannot print the first ~6.1-6.3 mm, and at 6.0 a quarter
# of the "A" in "A1 A2" was cut (owner's test print, 20 Dec 2026). R 1.6: the right 3 mm gap is given back (owner: "reset to 0"),
# keeping only the ~1.5 mm the same paper cannot print at that end. T/B as measured on 15 Dec.
MARGIN_L, MARGIN_R, MARGIN_T, MARGIN_B = 7.0 * mm, 1.6 * mm, 1.4 * mm, 1.9 * mm


def render(c, rid, texts, tracks=None):
    """Draw the label inside the printable area: everything is laid out on a smaller canvas and shifted in."""
    global W, H
    page = (W, H, V.WF)
    c.saveState()
    c.translate(MARGIN_L, MARGIN_B)
    W, H, V.WF = W - MARGIN_L - MARGIN_R, H - MARGIN_T - MARGIN_B, V.WF - MARGIN_L - MARGIN_R
    try:
        return _render(c, rid, texts, tracks)
    finally:
        W, H, V.WF = page
        c.restoreState()


def main(rec_csv, sheet_xlsx, coll_csv, out_pdf):
    from reportlab.pdfgen import canvas
    sheet = V.load_sheet(sheet_xlsx)
    coll = F.load_collection(coll_csv)
    recs = V.load_records(rec_csv)
    c = canvas.Canvas(out_pdf, pagesize=(W, H))
    for rid, r in recs.items():
        render(c, rid, V.texts_for(rid, r["row"], sheet, coll), r["tracks"])
        c.showPage()
    c.save()


import range_marks  # noqa: E402  range lines, 0 % numbers and their weights on the scale (wraps plan_overview / draw_overview)
range_marks.install(sys.modules[__name__])


if __name__ == "__main__":
    main(*sys.argv[1:5])
