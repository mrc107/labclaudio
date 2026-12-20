#!/usr/bin/env python3
"""Per-side record speed, for releases that list both 33 and 45 rpm ("33/45") where one side is a 45 and the other a 33.

The records CSV has one speed per release. A small file next to it, rpm_sides.csv (discogs_id,side,rpm), says which side runs at which
speed; `load_records` applies it by adding `rpm_side` to each track ("45" or "33"). The release-level "rpm" (printed in the label footer)
is left alone. A track with no `rpm_side` falls back to the release speed, so a "33/45" release without an entry shows no 33 rpm range.

   python3 rpm_sides.py list records_v9.csv                     # releases still to do
   python3 rpm_sides.py list records_v9.csv --all               # also the ones already filled in
   python3 rpm_sides.py set  records_v9.csv 33283554 A=33 C=45  # preview
   python3 rpm_sides.py set  records_v9.csv 33283554 A=33 C=45 --apply
   (side "*" sets every side that has no entry of its own)
"""
import csv
import os
import re
import shutil
import sys
import time
from collections import OrderedDict

FILE = "rpm_sides.csv"
SPEEDS = ("33", "45")


def side_of(pos):
    """'A1' -> 'A', 'B' -> 'B', '3' -> '' (a position without a side letter)."""
    m = re.match(r"\s*([A-Za-z])", pos or "")
    return m.group(1).upper() if m else ""


def speed(track):
    """The speed this track is played at: its side's speed if known, else the release speed ('33', '45', '33/45' or '')."""
    return (track.get("rpm_side") or str(track.get("rpm") or "")).strip()


def read(path):
    """-> {discogs_id: {side: rpm}}; a missing file is simply empty."""
    out = {}
    if os.path.exists(path):
        for r in csv.DictReader(open(path, newline="", encoding="utf-8")):
            if r.get("rpm") in SPEEDS and r.get("discogs_id"):
                out.setdefault(r["discogs_id"].strip(), {})[(r.get("side") or "*").strip().upper()] = r["rpm"]
    return out


def apply(recs, records_path):
    """Add `rpm_side` to the tracks of every release listed in rpm_sides.csv (next to the records file). -> number of releases touched."""
    sides = read(os.path.join(os.path.dirname(os.path.abspath(records_path)), FILE))
    n = 0
    for rid, per in sides.items():
        if rid not in recs:
            continue
        n += 1
        for t in recs[rid]["tracks"]:
            sp = per.get(side_of(t.get("pos"))) or per.get("*")
            if sp:
                t["rpm_side"] = sp
    return n


def write(path, data):
    """Atomic write (tmp file + rename) after a timestamped backup of the previous file."""
    if os.path.exists(path):
        shutil.copy2(path, f"{path}.bak_{time.strftime('%Y%m%d_%H%M%S')}")
    tmp = path + ".tmp"
    with open(tmp, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["discogs_id", "side", "rpm"])
        for rid, per in data.items():
            for side, rpm in sorted(per.items()):
                w.writerow([rid, side, rpm])
    os.replace(tmp, path)


def releases(records_path):
    recs = OrderedDict()
    for row in csv.DictReader(open(records_path, newline="", encoding="utf-8")):
        r = recs.setdefault(row["discogs_id"], dict(row=row, tracks=[]))
        r["tracks"].append(row)
    return recs


def main(argv):
    if len(argv) < 2 or argv[0] not in ("list", "set"):
        print(__doc__)
        return 2
    cmd, rec = argv[0], argv[1]
    sidecar = os.path.join(os.path.dirname(os.path.abspath(rec)), FILE)
    have = read(sidecar)
    recs = releases(rec)
    if cmd == "list":
        shown = 0
        for rid, r in recs.items():
            if r["row"]["rpm"] != "33/45":
                continue
            sides = sorted({side_of(t["pos"]) for t in r["tracks"] if side_of(t["pos"])})
            done = have.get(rid, {})
            missing = [s for s in sides if s not in done and "*" not in done]
            if missing or "--all" in argv:
                shown += 1
                print(f"{rid:>10}  {r['row']['artist'][:28]:<28} {r['row']['release'][:34]:<34} sides {' '.join(sides) or '?'}"
                      f"  set: {' '.join(f'{k}={v}' for k, v in sorted(done.items())) or '-'}")
        print(f"{shown} release(s) listed ({sum(r['row']['rpm'] == '33/45' for r in recs.values())} are 33/45 in total)")
        return 0
    rid, pairs = argv[2], [a for a in argv[3:] if not a.startswith("--")]
    if rid not in recs:
        sys.exit(f"{rid}: not in {rec}")
    new = {}
    for p in pairs:
        side, _, rpm = p.partition("=")
        if rpm not in SPEEDS or not re.fullmatch(r"[A-Za-z*]", side):
            sys.exit(f"bad entry {p!r}: use SIDE=33 or SIDE=45, e.g. A=45 B=33")
        new[side.upper()] = rpm
    data = read(sidecar)
    data.setdefault(rid, {}).update(new)
    print(f"{rid} {recs[rid]['row']['artist']} - {recs[rid]['row']['release']}: {data[rid]}  -> {sidecar}")
    if "--apply" in argv:
        write(sidecar, data)
        print("written (previous file backed up)")
    else:
        print("preview only; add --apply to write")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
