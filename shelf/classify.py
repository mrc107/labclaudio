#!/usr/bin/env python3
"""Assign every release to one shelf section: scene first, then style, then era.

First rule that matches wins, so the order of RULES is the editorial decision.
"""
import csv, re, collections, sys, os

# input files: set SHELF_RECORDS / SHELF_COLLECTION, or run from the folder that holds them
DATA = os.environ.get("SHELF_RECORDS", "records.csv")
COLL = os.environ.get("SHELF_COLLECTION", "discogs.csv")

def L(*words):      # label / artist matcher
    return re.compile("|".join(words), re.I)

# scene anchors: a label or artist here outranks whatever styles Discogs lists
SCENE = [
 ("Dub techno",        L(r"basic channel", r"\bmaurizio\b", r"chain reaction", r"echospace",
                         r"rhythm & sound", r"burial mix", r"deepchord", r"modern love", r"\bwax\b",
                         r"porter ricks", r"yagya", r"brendon moeller", r"scion versions", r"cv313")),
 ("Hypnotic techno",   L(r"spazio", r"semantica", r"mysticisms", r"blue hour", r"pattern repeat",
                         r"mike parker", r"donato dozzy", r"marco shuttle", r"\bsa pa\b", r"geophone",
                         r"northern electronics", r"edit select")),
 ("Minimal",           L(r"perlon", r"workshop", r"wah wah wino", r"cabinet", r"\bmule\b", r"villalobos",
                         r"akufen", r"baby ford", r"zip\b", r"sender", r"\bminibar\b")),
 ("New deep house",    L(r"kalahari", r"lobster theremin", r"aus music", r"shall not fade", r"mood hut",
                         r"limousine dream", r"pacific coast", r"slow life", r"pinguin society",
                         r"youandewan", r"huerta", r"loidis", r"priori", r"fantastic man", r"gene on earth",
                         r"o-wells", r"telephones", r"k-lone", r"wisdom teeth", r"church", r"natural sciences")),
 ("Italian dream house", L(r"safe trip", r"don carlos", r"sue.?o latino", r"nu guinea",
                         r"early sounds", r"periodica", r"musica per bambini", r"slow motion",
                         r"italian dream")),
 ("Detroit & Chicago", L(r"transmat", r"metroplex", r"underground resistance", r"planet e", r"\bkms\b",
                         r"trax records", r"relief", r"prescription", r"large records", r"peacefrog",
                         r"theo parrish", r"moodymann", r"kerri chandler", r"\bgemini\b", r"sound signature",
                         r"7 days", r"axis\b", r"\bdrexciya\b|dopplereffekt")),
 ("Jungle & D&B",      L(r"samurai", r"ilian tape", r"metalheadz", r"exit records", r"critical music",
                         r"sub basics", r"skee mask", r"photek", r"\bdbridge\b")),
 ("UK bass",           L(r"livity", r"hessle", r"hyperdub", r"tempa", r"deep medi", r"\blaksa\b",
                         r"timedance", r"whities", r"ad 93")),
 ("Ambient",           L(r"incienso", r"peak oil", r"slow-wave", r"\b12k\b", r"kranky", r"analogical force",
                         r"past inside the present", r"a strangely isolated place")),
 ("Experimental & IDM",L(r"warp records", r"rephlex", r"blank mind", r"nous'klaer", r"aphex twin",
                         r"aleksi per", r"snd & rtn", r"autechre", r"editions mego", r"pan\b")),
 ("Dub & reggae",      L(r"ndagga", r"wackies", r"pressure sounds", r"blood & fire", r"on-u",
                         r"mark ernestus")),
 ("Global",            L(r"awesome tapes", r"soundway", r"analog africa", r"honest jon", r"strut",
                         r"anatolian weapons", r"\bsetenta\b", r"nyege")),
 ("Downtempo & beats", L(r"brainfeeder", r"stones throw", r"thundercat", r"ninja tune", r"mo'wax")),
 ("Electro",           L(r"\bclone\b", r"bunker", r"shipwrec", r"frustrated funk", r"\bdexter\b",
                         r"cultivated electronics", r"solar one")),
 ("Hard & industrial", L(r"tresor", r"sonic groove", r"ostgut", r"token\b", r"perc trax", r"mord\b")),
 ("Tech house",        L(r"rawax", r"planet rhythm", r"soma quality", r"\brepeat\b", r"short span",
                         r"sushitech")),
]

# styles, in priority order: the more specific the style, the earlier it sits
STYLE = [
 ("Dub techno",        ["Dub Techno"]),
 ("Hypnotic techno",   ["Deep Techno"]),
 ("Minimal",           ["Minimal", "Minimal Techno", "Micro House"]),
 ("Jungle & D&B",      ["Drum n Bass", "Jungle", "Halftime", "Hardcore"]),
 ("UK bass",           ["Dubstep", "Bass Music", "UK Garage", "Grime", "Broken Beat"]),
 ("Electro",           ["Electro"]),
 ("Acid",              ["Acid", "Acid House"]),
 ("Trance & prog",     ["Trance", "Progressive Trance", "Progressive House", "Hard Trance", "Goa Trance"]),
 ("Breakbeat",         ["Breakbeat", "Breaks", "Big Beat"]),
 ("Dub & reggae",      ["Dub", "Reggae", "Dancehall", "Roots Reggae"]),
 ("Global",            ["Cumbia", "Afrobeat", "Highlife", "Samba", "Bossa Nova",
                        "Soukous", "Afro-Cuban", "Latin Jazz", "Éthio-jazz", "Mbalax"]),
 ("Ambient",           ["Ambient", "Drone", "New Age"]),
 ("Experimental & IDM",["IDM", "Experimental", "Abstract", "Leftfield", "Musique Concrète", "Noise"]),
 ("Downtempo & beats", ["Downtempo", "Trip Hop", "Hip Hop", "Instrumental", "Jazzy Hip-Hop"]),
 ("Disco & soul",      ["Disco", "Soul", "Funk", "Jazz-Funk", "Boogie", "Italo-Disco", "Rhythm & Blues"]),
 ("Italo & synth",     ["Synth-pop", "New Wave", "EBM", "Electro-Industrial"]),
 ("Hard & industrial", ["Industrial", "Hard Techno", "Schranz"]),
 ("Tribal",            ["Tribal", "Tribal House"]),
 ("Deep house",        ["Deep House"]),
 ("Tech house",        ["Tech House"]),
 ("House",             ["House", "Garage House", "Italo House", "Ambient House"]),
 ("Techno",            ["Techno"]),
]

def load():
    recs = {}
    for r in csv.DictReader(open(DATA, newline="", encoding="utf-8")):
        recs.setdefault(r["discogs_id"], r)
    meta = {}
    for r in csv.DictReader(open(COLL, newline="", encoding="utf-8"), delimiter=";"):
        meta[r["release_id"]] = r
    return recs, meta

LISTEN_SECTIONS = {"Ambient", "Experimental & IDM", "Downtempo & beats"}
CLUB_STYLES = {"Techno", "House", "Deep House", "Tech House", "Minimal", "Minimal Techno",
               "Electro", "Trance", "Acid", "Acid House", "Deep Techno", "Dub Techno",
               "Progressive House", "Garage House", "Italo House", "Tribal House"}
LISTEN_STYLES = {k for n, ks in [] for k in ks}


def _listen_styles():
    out = set()
    for name, keys in STYLE:
        if name in LISTEN_SECTIONS:
            out |= set(keys)
    return out


def classify(r):
    hay = f"{r['label']} {r['artist']} {r['release']}"
    for name, pat in SCENE:
        if pat.search(hay):
            return name, "scene"
    styles = [s.strip() for s in r["styles"].split(";") if s.strip()]
    genres = [g.strip() for g in r["genres"].split(";") if g.strip()]
    listen = _listen_styles()
    for name, keys in STYLE:
        if any(k in styles for k in keys):
            if name in LISTEN_SECTIONS:
                # ambient / experimental / downtempo only win when the record is
                # not mostly a club record: "Ambient; Deep House; House" is house
                if len(set(styles) & CLUB_STYLES) > len(set(styles) & listen):
                    continue
            return name, "style"
    for name, keys in STYLE:
        if any(k in genres for k in keys):
            return name, "genre"
    return "Unsorted", "none"

if __name__ == "__main__":
    recs, meta = load()
    c = collections.Counter(); how = collections.Counter(); un = []
    for r in recs.values():
        n, h = classify(r); c[n] += 1; how[h] += 1
        if n == "Unsorted": un.append((r["artist"], r["release"], r["genres"], r["styles"]))
    print(f"{sum(c.values())} releases, {len(c)} sections, matched by {dict(how)}\n")
    for k, v in c.most_common():
        print(f"  {v:4d}  {k}   ({v/50:.1f} cubes)")
    print("\nUNSORTED sample:")
    for x in un[:15]: print("   ", x)
