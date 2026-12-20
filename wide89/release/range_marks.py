#!/usr/bin/env python3
"""The BPM range marks on the info label's circle scale (89 x 36 mm).

Per release, under the circles: a line for standard speed +-8 % (also for a single BPM), and, for sides at 45 rpm, a thinner line below it
for the BPM range reachable at 33 1/3 rpm (BPM x 0.7407, +-8 %) with a vertical line in the circle of each slowed BPM. The numbers at the
ends of every range and at every 0 % BPM are weighted thin to thick: 33 rpm range ends < 33 rpm 0 % < standard range ends < standard 0 %.
A number within 3 BPM of another is left out; where two numbers in the hundreds would touch, the 1 becomes an apostrophe (124 -> '24).
Which sides are 45 comes from the tracks' speed (rpm_sides.py).

make_labels_info89 calls install() when it is imported: it wraps its plan_overview / draw_overview, nothing else changes.
"""
import os
import sys

from reportlab.lib.units import mm

M = V = B = None
_plan = _draw = None
PITCH = 0.08                         # +-8 % pitch fader
R33 = (100 / 3) / 45                 # a 45 rpm record played at 33 1/3: speed x 0.7407
STYLE = {"name": "marks"}
# text weight per kind of number, thin to thick: range ends at 33 rpm < 0 % at 33 rpm < range ends at standard speed < 0 % at standard speed
WT_END33, WT_ZERO33, WT_END45, WT_ZERO45 = "reg", "med", "semi", "bold"
# line weights follow the stems of the numbers (capital I at 6 pt: regular 0.56 pt, bold 0.96 pt); the lines sit under the circles
LW_PITCH, LW_SLOW = 0.96, 0.56
LINE_GAP, LINE_STEP = 0.2 * mm, 0.45 * mm


def span(values, factor=1.0):
    """BPM range reachable from these BPMs at `factor` x speed with +-8 % pitch -> (lo, hi) BPM, rounded."""
    return int(min(values) * factor * (1 - PITCH) + 0.5), int(max(values) * factor * (1 + PITCH) + 0.5)


def extension(tracks):
    """-> dict(pitch=(lo, hi) or None, slow=(lo, hi) or None), in BPM.
    pitch (solid bar): standard speed +-8 %, only when more than one track has a BPM.
    slow (dots): a 45 rpm record played at 33 1/3 (x 0.7407) +-8 %, always for a 45 (not for one already marked slow-it)."""
    import rpm_sides
    ts = [t for part in B.discs(tracks or []) for t in part]
    vals = [v for v in map(B.heard_bpm, ts) if v is not None]
    vals45 = [v for t, v in zip(ts, map(B.heard_bpm, ts)) if v is not None and rpm_sides.speed(t) == "45"]   # per side, see rpm_sides.py
    slowit = any(t.get("slowit") == "yes" for t in tracks or [])
    out = dict(pitch=None, slow=None, vals=sorted(set(vals)), vals45=sorted(set(vals45)))
    if vals:                                                # +-8 % at standard speed, even for a single BPM
        out["pitch"] = span(vals)
    if vals45 and not slowit:
        out["slow"] = span(vals45, R33)
    return out


def circles(rng):
    """(first, last) circle of a BPM range, clipped to the scale."""
    return max(0, M.circle_idx(rng[0])), min(M.N_CIRC - 1, M.circle_idx(rng[1]))


CONFLICTS = []


class _Bold:
    """While the original code plans/draws the scale numbers, 'med' means the 0 % weight (V is shared, so restore on exit).
    Numbers below the circles (y < cy) move down by `shift` to make room for the +-8 % lines."""
    def __init__(self, cy=None, shift=0.0):
        self.cy, self.shift = cy, shift

    def __enter__(self):
        self.tw, self.dt = V.tw, V.draw_text
        V.tw = lambda t, wt, sz: self.tw(t, WT_ZERO45 if wt == "med" else wt, sz)
        V.draw_text = lambda c, x, y, t, wt, sz: self.dt(c, x, y - (self.shift if self.cy is not None and y < self.cy else 0), t, WT_ZERO45 if wt == "med" else wt, sz)
    def __exit__(self, *a):
        V.tw, V.draw_text = self.tw, self.dt


def plan(tracks):
    with _Bold():
        ov = _plan(tracks)
    ov["ext"] = extension(tracks)
    return ov


def hundreds(t):
    return (t.isdigit() and len(t) == 3) or t.startswith("'")


def thin(ov, wants):
    """wants = [(x, text, lane, away, vals, prio)]. Drop a label whose BPM is within 3 of a number already on the scale or of a label
    already kept (range ends win over the 0 % labels, standard speed over 33 rpm), and every label of a range narrower than 4 BPM."""
    seen = [int(t) for _, t, _ in ov["place"] if t.isdigit()]
    kept = []
    for w in sorted(wants, key=lambda w: -w[5]):
        if all(abs(u - v) >= 4 for u in w[4] for v in seen):
            kept.append(w)
            seen += list(w[4])
    return [w[:4] + (w[6],) for w in kept]


def place_labels(ov, wants):
    """wants = [(x, text, preferred lane, away)] -> [(x, text, lane)] avoiding the numbers already on the scale and each other.
    Order of attempts: the label as it is in its lane; then, if what it touches is in the hundreds too, with the 1 turned into an
    apostrophe (124 -> '24); then sliding outward in 0.4 mm steps up to 2.4 mm; then the other lane. Never drops a label."""
    size = ov["size"]
    taken = [(x - V.tw(t, WT_ZERO45, size) / 2, x + V.tw(t, WT_ZERO45, size) / 2, lane, t) for x, t, lane in ov["place"]]
    out = []

    def fits(cx, text, ln, apostrophe=False, wt="med"):
        w = V.tw(text, wt, size)
        box = (cx - w / 2 - 0.25 * mm, cx + w / 2 + 0.25 * mm)
        hit = [t for t0, t1, tl, t in taken if tl == ln and box[0] < t1 and t0 < box[1]]
        return not hit if not apostrophe else bool(hit) and all(hundreds(t) for t in hit) and not [
            1 for t0, t1, tl, t in taken if tl == ln and box[0] < t1 and t0 < box[1] and False]

    for x, text, lane, away, wt in wants:
        done = None
        short = "'" + text[1:] if text.isdigit() and len(text) == 3 and text[0] == "1" else None
        tries = [(text, lane, 0)]
        if short:
            tries.append((short, lane, 0))
        other = "down" if lane == "up" else "up"
        tries += [(text, ln, st) for ln in (lane, other) for st in range(1, 7)] + [(text, other, 0)]
        for t, ln, st in tries:
            w = V.tw(t, wt, size)
            cx = min(max(x + away * st * 0.4 * mm, w / 2), M.W - w / 2)
            ok = fits(cx, t, ln, wt=wt)
            if not ok and t == short:                      # the apostrophe form is only for a neighbour that is in the hundreds
                box = (cx - w / 2 - 0.25 * mm, cx + w / 2 + 0.25 * mm)
                hit = [tt for t0, t1, tl, tt in taken if tl == ln and box[0] < t1 and t0 < box[1]]
                ok = False
            if t == short:
                # try the apostrophe only where the full label would have collided with hundreds
                w_full = V.tw(text, wt, size)
                fb = (x - w_full / 2 - 0.25 * mm, x + w_full / 2 + 0.25 * mm)
                hit = [tt for t0, t1, tl, tt in taken if tl == lane and fb[0] < t1 and t0 < fb[1]]
                ok = bool(hit) and all(hundreds(tt) for tt in hit) and fits(cx, t, ln, wt=wt)
            if ok:
                done = (cx, t, ln)
                break
        if not done:
            done = (x, text, lane)
            CONFLICTS.append(text)
        w = V.tw(done[1], wt, size)
        taken.append((done[0] - w / 2, done[0] + w / 2, done[2], done[1]))
        out.append(done + (wt,))
    return out


def draw(c, ov):
    ext, x0, pitch = ov["ext"], ov["x0"], ov["pitch"]
    cy = M.H - (M.OV_HEAD_H + M.OV_R)
    R, size = M.OV_R, ov["size"]
    nlines = (1 if ext["pitch"] else 0) + (1 if ext["slow"] else 0)
    shift = 0.0 if not nlines else LINE_GAP + LINE_STEP * nlines - 0.1 * mm       # room taken under the circles
    with _Bold(cy, shift):
        _draw(c, ov)
    if not nlines:
        return
    wants, slot = [], 0
    if ext["pitch"]:                                        # a line under the circles: standard speed +-8 %
        a, b = circles(ext["pitch"])
        c.setLineWidth(LW_PITCH)
        y = cy - R - LINE_GAP - LINE_STEP * slot - LW_PITCH / 2
        c.line(x0 + a * pitch - R, y, x0 + b * pitch + R, y)
        slot += 1
        lo, hi = ext["pitch"]
        if hi - lo >= 4:
            wants += [(x0 + a * pitch, str(lo), "up", -1, (lo,), 2, WT_END45), (x0 + b * pitch, str(hi), "up", 1, (hi,), 2, WT_END45)]
    if ext["slow"]:                                         # a thinner line below it for 33 rpm, a vertical line at each slowed BPM
        a, b = circles(ext["slow"])
        zero = {}
        for v in ext["vals45"]:
            zero.setdefault(circles((v * R33, v * R33))[0], int(v * R33 + 0.5))
        c.setLineWidth(0.4)
        for i in zero:
            if i not in ov["filled"]:
                c.line(x0 + i * pitch, cy - R, x0 + i * pitch, cy + R)
        c.setLineWidth(LW_SLOW)
        y = cy - R - LINE_GAP - LINE_STEP * slot - LW_SLOW / 2
        c.line(x0 + a * pitch - R, y, x0 + b * pitch + R, y)
        lo, hi = ext["slow"]
        if hi - lo >= 4:
            wants += [(x0 + a * pitch, str(lo), "down", -1, (lo,), 1, WT_END33), (x0 + b * pitch, str(hi), "down", 1, (hi,), 1, WT_END33)]
        wants += [(x0 + i * pitch, str(n), "down", 1, (n,), 0, WT_ZERO33) for i, n in zero.items()]
    wants = thin(ov, wants)
    for x, text, lane, wt in place_labels(ov, wants):
        y = cy + R + 0.45 * mm if lane == "up" else cy - R - 0.3 * mm - size * 0.72 - shift
        V.draw_text(c, x - V.tw(text, wt, size) / 2, y, text, wt, size)


def install(mod):
    """Wrap mod.plan_overview / mod.draw_overview (make_labels_info89) with the range marks. Idempotent."""
    global M, V, B, _plan, _draw
    if getattr(mod, "_range_marks", False):
        return
    M, V, B = mod, mod.V, mod.B
    _plan, _draw = mod.plan_overview, mod.draw_overview
    mod.plan_overview, mod.draw_overview = plan, draw
    mod._range_marks = True
