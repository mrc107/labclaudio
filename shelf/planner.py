#!/usr/bin/env python3
"""Shelf planner for ANY shelf layout (shelf_layout.json, see layout.py). Standard library only.

    python3 shelf/planner.py --dry-run        cubes, sections and what would move vs the current shelf_plan.csv (writes nothing)
    python3 shelf/planner.py --apply          same, then writes shelf_plan.csv (old one kept as shelf_plan.csv.bak_<time>)
    python3 shelf/planner.py --init-owner     save the original hand-made layout (build.py) as shelf_layout.json
    options: --data DIR (default: the app's data folder), --records FILE (default: newest records_vN.csv),
             --collection FILE (Discogs export, ';'-separated; default: arrivals/collection_cache.json)

How a plan is made (the same pieces build.py uses: classify -> split -> sort_key):
1. Every release gets its home section (classify.classify + plan.split).
2. If the layout has a new-arrivals cube, the newest releases are parked there (same pick as build.py).
3. Sections are put in build.py's scene order (its FAMILY list: techno, house, electro, rave, bass, listening, roots,
   rock/pop). A section that is not in that list sits after the one it starts with ("European house — north" after
   "European house"), anything else at the end, alphabetically.
4. Each section gets ceil(records / capacity) cubes, and at least multi[section] when given. Cubes are filled in the
   layout's reading order, the new-arrivals cube skipped; spare cubes at the end stay empty.
5. More sections than cubes: the two neighbouring sections with the fewest records together share a cube, again and
   again, until it fits (first pair wins a tie). Then every section or group has one cube.
6. More records than cubes can hold: every section keeps one cube, the spare cubes go one by one to the fullest
   section. Nothing is left out; summary() lists the cubes that are over capacity.
7. Inside a section: alphabetical by build.sort_key, split evenly across its cubes (build.py's split).
8. pins.json {discogs_id: cube} = moves you made by hand. They win over the computed cube and survive every re-plan.
The owner preset (layout.owner_layout) uses build.py's cube-by-cube LAYOUT instead of steps 3-6: the plan comes out
byte for byte as build.py writes it.
"""
import argparse
import collections
import csv
import io
import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
import build  # noqa: E402  LAYOUT, FAMILY, NEW_CUBE, sort_key
import layout as LY  # noqa: E402
from classify import classify  # noqa: E402
from plan import split  # noqa: E402

NEW = "New arrivals"
HEADER = ["print_order", "cube", "unit", "col", "row", "section", "home_section", "pos_in_cube", "artist", "release", "label",
          "catno", "year", "country", "styles", "date_added", "discogs_id"]          # build.py's shelf_plan.csv, same order
SCENE_ORDER = [s for s in build.FAMILY if s != NEW]


def home(r):
    return split(classify(r)[0], r)


def section_rank(sec):
    if sec in SCENE_ORDER:
        return (SCENE_ORDER.index(sec), 0, sec)
    base = sec.split(" — ")[0]
    if base in SCENE_ORDER:
        return (SCENE_ORDER.index(base), 1, sec)
    return (len(SCENE_ORDER), 0, sec)


# ---------------------------------------------------------------- input
def records_from_rows(rows, added=None):
    """records_vN.csv rows (one per track) -> one record per release (first row wins, as in build.py) with "added"."""
    out, seen = [], set()
    for r in rows:
        rid = r["discogs_id"]
        if rid in seen:
            continue
        seen.add(rid)
        out.append(dict(r, added=(added or {}).get(rid, "")))
    return out


def _added_from(data, collection_csv):
    """discogs_id -> date added. Releases already in the current shelf_plan.csv keep that plan's own value (full
    "YYYY-MM-DD HH:MM:SS"), so a re-plan does not rewrite dates; the collection export / cache only fills in the rest."""
    found = {}
    if collection_csv:
        with open(collection_csv, newline="", encoding="utf-8") as f:
            found = {r["release_id"]: r.get("Date Added", "") for r in csv.DictReader(f, delimiter=";")}
    else:
        try:
            items = json.loads((Path(data) / "arrivals" / "collection_cache.json").read_text(encoding="utf-8")).get("items", [])
            found = {str(i["id"]): i.get("added", "") for i in items}
        except (OSError, ValueError, KeyError, TypeError):
            pass
    for r in read_plan(plan_path(data)):
        if r.get("date_added"):
            found[r["discogs_id"]] = r["date_added"]
    return found


def load_records(records_csv=None, collection_csv=None, data=None):
    """The collection, one dict per release: the newest records_vN.csv in the data folder unless a file is given."""
    data = Path(data) if data is not None else LY._data()
    if records_csv is None:
        import labclaudio_config as C
        records_csv = C.newest_records(data)
        if records_csv is None:
            raise FileNotFoundError(f"no records_vN.csv in {data}")
    with open(records_csv, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    return records_from_rows(rows, _added_from(data, collection_csv))


def plan_path(data=None):
    return Path(data if data is not None else LY._data()) / "shelf" / "shelf_plan.csv"


def pins_path(data=None):
    return Path(data if data is not None else LY._data()) / "shelf" / "pins.json"


def read_plan(p):
    try:
        with open(p, newline="", encoding="utf-8") as f:
            return list(csv.DictReader(f))
    except FileNotFoundError:
        return []


def load_pins(data=None):
    try:
        d = json.loads(pins_path(data).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    d = d.get("pins", d) if isinstance(d, dict) else {}
    return {str(k): str(v) for k, v in d.items()}


def save_pins(pins, data=None):
    """Atomic; the previous pins.json is backed up. Returns the backup path (None when there was no file)."""
    p = pins_path(data)
    bak = LY.backup(p)
    LY.atomic_write(p, json.dumps({"version": 1, "pins": dict(sorted(pins.items()))}, ensure_ascii=False, indent=1) + "\n")
    return bak


# ---------------------------------------------------------------- the plan
def pick_new(recs, n):
    """build.py's new-arrivals pick: releases missing from the collection export first (highest id first), then the most
    recently added."""
    newest = sorted((r for r in recs if not r["added"]), key=lambda r: -int(r["rid"]))[:n]
    if len(newest) < n:
        rest = sorted((r for r in recs if r["added"] and r not in newest), key=lambda r: r["added"], reverse=True)
        newest += rest[:n - len(newest)]
    return newest


def _split_even(items, total, part):
    return items[(part - 1) * len(items) // total: part * len(items) // total]


def _positions(lay, fixed):
    if fixed:
        return [(u, c, r) for u, c, r, _, _ in fixed]
    return LY.positions(lay)


def _allocate(groups, sizes, lay, n_cubes):
    cap, multi = lay["capacity"], lay.get("multi", {})
    need = [max(math.ceil(n / cap), multi.get(g[0], 1) if len(g) == 1 else 1, 1) for g, n in zip(groups, sizes)]
    if sum(need) <= n_cubes:
        return need
    alloc = [1] * len(groups)
    for _ in range(n_cubes - len(groups)):                     # spare cubes to the fullest section, one at a time
        i = max(range(len(groups)), key=lambda k: (sizes[k] / alloc[k], -k))
        alloc[i] += 1
    return alloc


def plan(records, layout, pins=None, fixed=None):
    """records (dicts with discogs_id, artist, release, label, catno, genres, styles, country_code, year, added) -> rows with
    the shelf_plan.csv columns (HEADER), in print order. fixed = build.LAYOUT reproduces build.py exactly."""
    lay = LY.validate(layout)
    if fixed is None and lay.get("preset") == "owner":
        fixed = build.LAYOUT
    recs, seen = [], set()
    for r in records:
        if r["discogs_id"] not in seen:
            seen.add(r["discogs_id"])
            recs.append(dict(r, rid=r["discogs_id"], home=home(r)))

    na = lay.get("new_arrivals")
    newest = pick_new(recs, na["count"]) if na else []
    new_ids = {r["rid"] for r in newest}
    by_sec = collections.defaultdict(list)
    for r in recs:
        r["section"] = NEW if r["rid"] in new_ids else r["home"]
        by_sec[r["section"]].append(r)
    for k in by_sec:
        by_sec[k].sort(key=(lambda r: (r["home"], build.sort_key(r))) if k == NEW else build.sort_key)

    pos = _positions(lay, fixed)
    cubes = [{"n": i, "unit": u, "col": c, "row": rw, "code": f"{u}{c}.{rw}", "items": []} for i, (u, c, rw) in enumerate(pos, 1)]
    if fixed:                                                  # build.py, cube by cube
        multi = lay.get("multi", {})
        for cube, (_, _, _, sec, part) in zip(cubes, fixed):
            total = multi.get(sec, 1)
            label = f"{sec}{'' if total == 1 else f' {part}/{total}'}"
            cube["items"] = [(label, r) for r in _split_even(by_sec.get(sec, []), total, part)]
    else:
        na_cube = next((c for c in cubes if na and c["code"] == na["cube"]), None)
        if na_cube:
            na_cube["items"] = [(NEW, r) for r in by_sec.get(NEW, [])]
        avail = [c for c in cubes if c is not na_cube]
        groups = [[s] for s in sorted((s for s in by_sec if s != NEW), key=section_rank)]
        sizes = [len(by_sec[g[0]]) for g in groups]
        while len(groups) > len(avail):                        # share a cube: the smallest neighbouring pair
            i = min(range(len(groups) - 1), key=lambda k: (sizes[k] + sizes[k + 1], k))
            groups[i:i + 2] = [groups[i] + groups[i + 1]]
            sizes[i:i + 2] = [sizes[i] + sizes[i + 1]]
        at = 0
        for g, n_c in zip(groups, _allocate(groups, sizes, lay, len(avail))):
            if len(g) > 1:
                avail[at]["items"] = [(s, r) for s in g for r in by_sec[s]]
            else:
                for part in range(1, n_c + 1):
                    label = g[0] if n_c == 1 else f"{g[0]} {part}/{n_c}"
                    avail[at + part - 1]["items"] = [(label, r) for r in _split_even(by_sec[g[0]], n_c, part)]
            at += n_c

    _apply_pins(cubes, recs, pins or {})
    rows, order = [], 0
    for c in cubes:
        for i, (label, r) in enumerate(c["items"], 1):
            order += 1
            rows.append(dict(zip(HEADER, [order, c["n"], c["unit"], c["col"], c["row"], label, r["home"], i, r["artist"],
                                          r["release"], r["label"], r["catno"], r["year"], r["country_code"], r["styles"],
                                          r["added"], r["rid"]])))
    return rows


def _apply_pins(cubes, recs, pins):
    by_code = {c["code"]: c for c in cubes}
    by_id = {r["rid"]: r for r in recs}
    live = {rid: code for rid, code in sorted(pins.items())
            if rid in by_id and code in by_code}                # skip releases no longer in the collection / cubes that are gone
    if not live:
        return
    for c in cubes:                                            # one pass: take the pinned releases out of their computed cube
        c["items"] = [it for it in c["items"] if it[1]["rid"] not in live]
    touched = []
    for rid, code in live.items():
        r, target = by_id[rid], by_code[code]
        label = next((lb for lb, x in target["items"] if x["home"] == r["home"]), r["home"])
        target["items"].append((label, r))
        if target not in touched:
            touched.append(target)
    for c in touched:                                          # keep each section's block together, alphabetical inside it
        first = {}
        for lb, _ in c["items"]:
            first.setdefault(lb, len(first))
        c["items"].sort(key=lambda it: (first[it[0]], (it[1]["home"],) + build.sort_key(it[1]) if it[0] == NEW
                                        else build.sort_key(it[1])))


# ---------------------------------------------------------------- reading a plan
def code(row):
    return f'{row["unit"]}{row["col"]}.{row["row"]}'


def diff(old, new):
    """How many releases change cube between two plans (rows from plan() or read_plan())."""
    a = {r["discogs_id"]: code(r) for r in old}
    b = {r["discogs_id"]: code(r) for r in new}
    moved = sorted((i for i in b if i in a and a[i] != b[i]), key=lambda i: (len(i), i))
    return {"moved": len(moved), "new": sum(1 for i in b if i not in a), "gone": sum(1 for i in a if i not in b),
            "moved_ids": moved}


def summary(rows, layout):
    """Every cube of the layout (empty ones too) with its sections, plus sections with their cubes."""
    lay = LY.validate(layout)
    cubes = {c: {"code": c, "count": 0, "sections": {}} for c in LY.codes(lay)}
    secs = {}
    for r in rows:
        c = cubes.setdefault(code(r), {"code": code(r), "count": 0, "sections": {}})
        c["count"] += 1
        c["sections"][r["section"]] = c["sections"].get(r["section"], 0) + 1
        s = secs.setdefault(r["home_section"], {"name": r["home_section"], "count": 0, "cubes": []})
        s["count"] += 1
        if code(r) not in s["cubes"]:
            s["cubes"].append(code(r))
    out = []
    for c in cubes.values():
        c["sections"] = [{"name": k, "count": v} for k, v in c["sections"].items()]
        out.append(c)
    return {"cubes": out, "sections": sorted(secs.values(), key=lambda s: section_rank(s["name"])),
            "releases": len(rows), "empty_cubes": sum(1 for c in out if not c["count"]),
            "over_capacity": [c["code"] for c in out if c["count"] > lay["capacity"]]}


def unplaced(rows, records):
    have = {r["discogs_id"] for r in rows}
    return sorted({r["discogs_id"] for r in records} - have)


def stale_pins(pins, records, layout):
    ids, codes = {r["discogs_id"] for r in records}, set(LY.codes(LY.validate(layout)))
    return {k: v for k, v in pins.items() if k not in ids or v not in codes}


def render(rows):
    buf = io.StringIO()
    w = csv.writer(buf)                                        # \r\n line ends, like build.py
    w.writerow(HEADER)
    w.writerows([[r[h] for h in HEADER] for r in rows])
    return buf.getvalue().encode("utf-8")


def write_plan(p, rows):
    """Atomic write; an existing, different plan is first copied to .bak_<time>. Same bytes = nothing written.
    Returns {"written": bool, "backup": path or None}."""
    p, data = Path(p), render(rows)
    if p.exists() and p.read_bytes() == data:
        return {"written": False, "backup": None}
    bak = LY.backup(p)
    LY.atomic_write(p, data)
    return {"written": True, "backup": str(bak) if bak else None}


def preview(data, layout=None, pins=None, records=None):
    """What a re-plan would do, writing nothing: (rows, report)."""
    lay = layout if layout is not None else LY.load(data)
    if lay is None:
        raise LookupError("no shelf layout yet")
    recs = records if records is not None else load_records(data=data)
    pins = load_pins(data) if pins is None else pins
    rows = plan(recs, lay, pins)
    d = diff(read_plan(plan_path(data)), rows)
    rep = dict(summary(rows, lay), moved_from_current=d["moved"], new_in_plan=d["new"], gone_from_plan=d["gone"],
               moved_ids=d["moved_ids"][:500], unplaced=unplaced(rows, recs), stale_pins=stale_pins(pins, recs, lay))
    return rows, rep


# ---------------------------------------------------------------- command line
def main(argv=None):
    ap = argparse.ArgumentParser(description="Plan the shelves for any layout (shelf_layout.json).")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--dry-run", action="store_true", help="show the plan and what would move; write nothing")
    g.add_argument("--apply", action="store_true", help="write shelf_plan.csv (backup of the old one first)")
    g.add_argument("--init-owner", action="store_true", help="save the original build.py layout as shelf_layout.json")
    ap.add_argument("--data", help="data folder (default: the app's)")
    ap.add_argument("--records", help="records CSV (default: newest records_vN.csv in the data folder)")
    ap.add_argument("--collection", help="Discogs collection export (';'-separated) for the date added")
    a = ap.parse_args(argv)
    data = Path(a.data).expanduser() if a.data else LY._data()

    if a.init_owner:
        if LY.path(data).exists():
            print(f"{LY.path(data)} already exists: nothing changed", file=sys.stderr)
            return 2
        LY.save(LY.owner_layout(), data)
        print(f"saved the owner layout to {LY.path(data)}")
        return 0
    lay = LY.load(data)
    if lay is None:
        print(f"no {LY.path(data)} yet: set up your shelves on the Shelves page, or run --init-owner for the original layout",
              file=sys.stderr)
        return 2
    recs = load_records(a.records, a.collection, data)
    rows, rep = preview(data, lay, records=recs)
    print(f"{rep['releases']} releases over {len(rep['cubes'])} cubes ({rep['empty_cubes']} empty)")
    for c in rep["cubes"]:
        secs = ", ".join(f'{s["name"]} ({s["count"]})' for s in c["sections"]) or "-"
        flag = "  OVER CAPACITY" if c["code"] in rep["over_capacity"] else ""
        print(f"  {c['code']:7s} {c['count']:4d}  {secs}{flag}")
    print(f"vs the current shelf_plan.csv: would move {rep['moved_from_current']}, add {rep['new_in_plan']}, "
          f"drop {rep['gone_from_plan']}")
    if rep["unplaced"]:
        print(f"{len(rep['unplaced'])} releases have no cube in this layout: {', '.join(rep['unplaced'][:20])}")
    if rep["stale_pins"]:
        print(f"{len(rep['stale_pins'])} pins point at a release or cube that is gone (ignored)")
    if a.apply:
        res = write_plan(plan_path(data), rows)
        print("unchanged: nothing written" if not res["written"] else
              f"written {plan_path(data)}" + (f" (previous: {res['backup']})" if res["backup"] else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
