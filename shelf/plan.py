#!/usr/bin/env python3
"""Shelf plan: 30 Kallax cubes for the collection, scene first, then style, then country."""
import csv, collections, sys, re, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from classify import load, classify, L

NEW_CUBE = 50          # records parked in the new-arrivals cube

UK = {"GB"}; USA = {"US", "CA"}; DACH = {"DE", "AT", "CH"}
LOW = {"NL", "BE", "LU"}; NORDIC = {"DK", "SE", "NO", "FI", "IS"}

# Italian dream house presses in Italy, the Netherlands, Canada and the US alike,
# so the scene overrides the country the way the label map overrides it elsewhere.
ITALO_DREAM = L(r"safe trip", r"don carlos", r"sue.?o latino", r"nu guinea",
                r"early sounds", r"periodica", r"musica per bambini", r"slow motion",
                r"italian dream")

def split(name, r):
    """Second pass: break the big generic buckets into scenes worth a cube."""
    cc = r["country_code"] or "?"
    styles = {s.strip() for s in r["styles"].split(";")}
    try: year = int(r["year"])
    except Exception: year = 0

    if name == "Italian dream house":
        return "European house — Italy & south"
    if name in ("House", "Deep house"):
        if cc in UK: return "UK house & garage"
        if cc in USA: return "US house"
        if cc in DACH | LOW | NORDIC: return "European house — north"
        return "European house — Italy & south"
    if name == "Techno":
        if cc in DACH or cc in LOW: return "Techno — northern Europe"
        return "Techno — UK, US & elsewhere"
    if name == "Hard & industrial":
        return "Techno — northern Europe"
    if name in ("Tribal", "Tech house"):
        return "Tech house & tribal"
    if name == "Trance & prog":
        return "Progressive house" if "Progressive House" in styles else "Trance"
    if name == "Electro":
        return "Electro"
    if name == "Global":
        return "Dub, reggae & global"
    if name == "Dub & reggae":
        return "Dub, reggae & global"
    if name == "Italo & synth":
        return "Disco, soul & synth"
    if name == "Disco & soul":
        return "Disco, soul & synth"
    if name == "Unsorted":
        return "Rock, pop & soundtracks"
    return name

# sections that need more than one cube, and the key that orders them inside
MULTI = {"Dub techno": 2, "Minimal": 2, "Tech house & tribal": 2, "Electro": 2}

def sections(recs):
    out = collections.defaultdict(list)
    for rid, r in recs.items():
        out[split(classify(r)[0], r)].append(rid)
    return out

if __name__ == "__main__":
    recs, meta = load()
    secs = sections(recs)
    tot = sum(len(v) for v in secs.values())
    cubes = sum(MULTI.get(k, 1) for k in secs)
    print(f"{tot} releases, {len(secs)} sections, {cubes} cubes + 1 new arrivals = {cubes+1}\n")
    for k in sorted(secs, key=lambda k: -len(secs[k])):
        n = len(secs[k]); c = MULTI.get(k, 1)
        print(f"  {n:4d}  {k:34s} {c} cube{'s' if c>1 else ' '}  ({n/c:.0f} per cube)")
