#!/usr/bin/env python3
"""Turn the sections into a physical plan: unit, cube, order, and a record-level sheet."""
import csv, json, collections, sys, os
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from classify import load, classify
from plan import split, MULTI

NEW_CUBE = 50

# family -> colour key, used by the map
FAMILY = {
 "Dub techno": "techno", "Hypnotic techno": "techno", "Techno — northern Europe": "techno",
 "Techno — UK, US & elsewhere": "techno", "Minimal": "techno", "Tech house & tribal": "techno",
 "New deep house": "house", "Detroit & Chicago": "house", "US house": "house",
 "UK house & garage": "house", "European house": "house",
 "Acid": "electro", "Electro": "electro",
 "Trance": "rave", "Progressive house": "rave", "Breakbeat": "rave",
 "Jungle & D&B": "bass", "UK bass": "bass",
 "Ambient": "listen", "Experimental & IDM": "listen", "Downtempo & beats": "listen",
 "Dub, reggae & global": "roots", "Disco, soul & synth": "roots",
 "Rock, pop & soundtracks": "home", "New arrivals": "new",
}

# physical layout: (unit, column, row) -> section, part
LAYOUT = [
 # Unit A — 5 x 2 below the console, read as five columns of two
 ("A", 1, 1, "Dub techno", 1), ("A", 1, 2, "Dub techno", 2),
 ("A", 2, 1, "Hypnotic techno", 1), ("A", 2, 2, "Techno — northern Europe", 1),
 ("A", 3, 1, "Minimal", 1), ("A", 3, 2, "Minimal", 2),
 ("A", 4, 1, "New deep house", 1), ("A", 4, 2, "Techno — UK, US & elsewhere", 1),
 ("A", 5, 1, "Tech house & tribal", 1), ("A", 5, 2, "Tech house & tribal", 2),
 # Unit B — 4 x 4, column 1 nearest the console
 ("B", 1, 1, "Detroit & Chicago", 1), ("B", 1, 2, "US house", 1),
 ("B", 1, 3, "UK house & garage", 1), ("B", 1, 4, "European house", 1),
 ("B", 2, 1, "European house", 2), ("B", 2, 2, "Acid", 1),
 ("B", 2, 3, "Electro", 1), ("B", 2, 4, "Electro", 2),
 ("B", 3, 1, "Trance", 1), ("B", 3, 2, "Progressive house", 1),
 ("B", 3, 3, "Breakbeat", 1), ("B", 3, 4, "Jungle & D&B", 1),
 ("B", 4, 1, "UK bass", 1), ("B", 4, 2, "Ambient", 1),
 ("B", 4, 3, "Experimental & IDM", 1), ("B", 4, 4, "Dub, reggae & global", 1),
 # Unit C — the 1 x 4 column
 ("C", 1, 1, "New arrivals", 1), ("C", 1, 2, "Downtempo & beats", 1),
 ("C", 1, 3, "Disco, soul & synth", 1), ("C", 1, 4, "Rock, pop & soundtracks", 1),
]

def sort_key(r):
    a = (r["artist"] or "").lower().replace("the ", "")
    return (a, r["year"] or "0", (r["release"] or "").lower())

def main():
    recs, meta = load()
    for rid, r in recs.items():
        r["rid"] = rid
        r["added"] = meta.get(rid, {}).get("Date Added", "")
        r["home"] = split(classify(r)[0], r)

    # new arrivals: the most recently catalogued, newest release ids first
    newest = sorted((r for r in recs.values() if not r["added"]),
                    key=lambda r: -int(r["rid"]))[:NEW_CUBE]
    if len(newest) < NEW_CUBE:
        rest = sorted((r for r in recs.values() if r["added"] and r not in newest),
                      key=lambda r: r["added"], reverse=True)
        newest += rest[:NEW_CUBE - len(newest)]
    new_ids = {r["rid"] for r in newest}
    for r in newest:
        r["section"] = "New arrivals"
    for r in recs.values():
        r.setdefault("section", r["home"])

    # split each section's records across its cubes, alphabetically
    by_sec = collections.defaultdict(list)
    for r in recs.values():
        by_sec[r["section"]].append(r)
    for k in by_sec:
        by_sec[k].sort(key=(lambda r: (r["home"], sort_key(r))) if k == "New arrivals" else sort_key)

    cubes, n = [], 0
    for unit, col, row, sec, part in LAYOUT:
        total = MULTI.get(sec, 1)
        items = by_sec.get(sec, [])
        lo = (part - 1) * len(items) // total
        hi = part * len(items) // total
        chunk = items[lo:hi]
        n += 1
        label = f"{sec}{'' if total == 1 else f' {part}/{total}'}"
        cubes.append(dict(n=n, unit=unit, col=col, row=row, section=sec, part=part,
                          parts=total, label=label, family=FAMILY[sec],
                          count=len(chunk), ids=[r["rid"] for r in chunk]))
        for i, r in enumerate(chunk, 1):
            r["cube"], r["pos"] = n, i

    with open(os.path.join(HERE, "shelf_plan.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["print_order", "cube", "unit", "col", "row", "section", "home_section",
                    "pos_in_cube", "artist", "release", "label", "catno", "year",
                    "country", "styles", "date_added", "discogs_id"])
        order = 0
        for c in cubes:
            for rid in c["ids"]:
                r = recs[rid]; order += 1
                w.writerow([order, c["n"], c["unit"], c["col"], c["row"], c["label"],
                            r["home"], r["pos"], r["artist"], r["release"], r["label"],
                            r["catno"], r["year"], r["country_code"], r["styles"],
                            r["added"], rid])
    json.dump({"cubes": cubes,
               "records": {r["rid"]: [r["artist"], r["release"], r["label"], r["catno"],
                                      r["year"], r["home"]] for r in recs.values()}},
              open(os.path.join(HERE, "shelf_plan.json"), "w"), ensure_ascii=False)

    print(f"{sum(c['count'] for c in cubes)} records over {len(cubes)} cubes")
    for c in cubes:
        print(f"  {c['unit']}{c['col']}.{c['row']}  cube {c['n']:2d}  {c['count']:3d}  {c['label']}")

if __name__ == "__main__":
    main()
