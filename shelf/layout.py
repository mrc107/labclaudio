#!/usr/bin/env python3
"""The shape of your shelves: shelf_layout.json in <data folder>/shelf/. Standard library only.

    {"version": 1,
     "capacity": 60,                               records per cube (20..120)
     "units": [{"name": "A", "cols": 5, "rows": 2, "order": "columns"}, ...],   1..10 units, 1..8 columns and rows
     "new_arrivals": {"cube": "C1.1"},             optional: park the newest records in this cube ("count", default 50)
     "multi": {"Minimal": 2},                      optional: a section gets at least this many cubes
     "preset": "owner"}                            optional: the original hand-made plan (build.py LAYOUT), see owner_layout()

A cube is named <unit><column>.<row>, e.g. "B2.3" (the code the Shelves page shows). Reading order: units in the order listed;
inside a unit "columns" = top to bottom, then the next column to the right; "rows" = left to right, then the next row down.
"""
import datetime as dt
import json
import os
import re
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

FILE = "shelf_layout.json"
DEFAULT_CAPACITY = 60
NEW_COUNT = 50                      # build.py NEW_CUBE
NAME_OK = re.compile(r"[A-Za-z0-9]{0,3}[A-Za-z]")     # never ends in a digit: "B2.3" must read as unit B
ORDERS = ("columns", "rows")


def path(data=None):
    return Path(data if data is not None else _data()) / "shelf" / FILE


def _data():
    sys.path.insert(0, str(HERE.parent))
    import labclaudio_config as C   # only when no folder is given: the CLI and tests pass one
    return C.DATA


def _int(v, lo, hi, what):
    if not isinstance(v, int) or isinstance(v, bool) or not lo <= v <= hi:
        raise ValueError(f"{what} must be a whole number from {lo} to {hi}")
    return v


def positions(layout):
    """Every cube of a (validated) layout as (unit, column, row), in reading order."""
    out = []
    for u in layout["units"]:
        cols, rows = range(1, u["cols"] + 1), range(1, u["rows"] + 1)
        if u["order"] == "columns":
            out += [(u["name"], c, r) for c in cols for r in rows]
        else:
            out += [(u["name"], c, r) for r in rows for c in cols]
    return out


def codes(layout):
    """Every cube code of a (validated) layout, in reading order."""
    return [f"{u}{c}.{r}" for u, c, r in positions(layout)]


def owner_layout():
    """The layout build.py hard-codes (units A 5x2, B 4x4, C 1x4, read by columns, new arrivals in C1.1). With preset "owner"
    the planner uses build.py's own cube-by-cube LAYOUT, so the plan comes out exactly as build.py makes it."""
    from plan import MULTI
    return {"version": 1, "capacity": DEFAULT_CAPACITY, "preset": "owner",
            "units": [{"name": "A", "cols": 5, "rows": 2, "order": "columns"},
                      {"name": "B", "cols": 4, "rows": 4, "order": "columns"},
                      {"name": "C", "cols": 1, "rows": 4, "order": "columns"}],
            "new_arrivals": {"cube": "C1.1", "count": NEW_COUNT},
            "multi": dict(MULTI)}


def validate(d):
    """A clean copy of the layout with defaults filled in, or ValueError with a message a person can act on."""
    if not isinstance(d, dict):
        raise ValueError("the layout must be a JSON object")
    if d.get("version", 1) != 1:
        raise ValueError("unknown layout version (this app reads version 1)")
    out = {"version": 1, "capacity": _int(d.get("capacity", DEFAULT_CAPACITY), 20, 120, "capacity")}
    units = d.get("units")
    if not isinstance(units, list) or not 1 <= len(units) <= 10:
        raise ValueError("a layout has 1 to 10 units")
    out["units"], seen = [], set()
    for i, u in enumerate(units, 1):
        if not isinstance(u, dict):
            raise ValueError(f"unit {i} must be an object")
        name = u.get("name")
        if not isinstance(name, str) or not NAME_OK.fullmatch(name):
            raise ValueError(f"unit {i}: name must be 1 to 4 letters or digits, ending in a letter")
        if name in seen:
            raise ValueError(f"unit name {name} is used twice")
        seen.add(name)
        order = u.get("order", "columns")
        if order not in ORDERS:
            raise ValueError(f"unit {name}: order must be 'columns' or 'rows'")
        out["units"].append({"name": name, "cols": _int(u.get("cols"), 1, 8, f"unit {name} columns"),
                             "rows": _int(u.get("rows"), 1, 8, f"unit {name} rows"), "order": order})
    all_codes = codes(out)
    na = d.get("new_arrivals")
    if na is not None:
        if len(all_codes) < 2:
            raise ValueError("a new arrivals cube needs at least two cubes in the layout")
        if not isinstance(na, dict) or na.get("cube") not in all_codes:
            raise ValueError("new_arrivals.cube must be one of the layout's cubes, e.g. " + all_codes[0])
        out["new_arrivals"] = {"cube": na["cube"], "count": _int(na.get("count", min(NEW_COUNT, out["capacity"])), 0, 120,
                                                                 "new_arrivals.count")}
    multi = d.get("multi")
    if multi is not None:
        if not isinstance(multi, dict) or not all(isinstance(k, str) and k for k in multi):
            raise ValueError("multi must map section names to a number of cubes")
        out["multi"] = {k: _int(v, 1, len(all_codes), f"multi[{k}]") for k, v in multi.items()}
    preset = d.get("preset")
    if preset is not None:
        if preset != "owner":
            raise ValueError("unknown preset")
        if out["units"] != owner_layout()["units"] or out.get("new_arrivals", {}).get("cube") != "C1.1":
            raise ValueError("the owner preset only works with its own units (A 5x2, B 4x4, C 1x4, new arrivals in C1.1)")
        out["preset"] = "owner"
    return out


def load(data=None):
    """The saved layout (validated), or None when there is none yet."""
    p = path(data)
    try:
        raw = p.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    return validate(json.loads(raw))


def backup(p):
    """Copy p to p.bak_<YYYYmmdd_HHMMSS> (a second backup in the same second gets _2, _3 ...). Returns the copy or None."""
    p = Path(p)
    if not p.exists():
        return None
    base = f"{p}.bak_{dt.datetime.now():%Y%m%d_%H%M%S}"
    dst, n = Path(base), 1
    while dst.exists():
        n += 1
        dst = Path(f"{base}_{n}")
    shutil.copy2(p, dst)
    return dst


def atomic_write(p, data):
    """Write text or bytes to p through p.tmp + os.replace: a crash never leaves half a file."""
    p = Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    with open(tmp, "wb") as f:
        f.write(data.encode("utf-8") if isinstance(data, str) else data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, p)


def save(layout, data=None):
    """Validate, back up the current file, write atomically. Returns the clean layout."""
    clean = validate(layout)
    p = path(data)
    backup(p)
    atomic_write(p, json.dumps(clean, ensure_ascii=False, indent=1) + "\n")
    return clean
