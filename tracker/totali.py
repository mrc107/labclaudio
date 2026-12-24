"""The weekly "nuovo totale" step: text -> items -> matches -> store writes. Standard library only.

Flow (the AI, if any, only ever does step 1 and never touches the store):
  1. Extractor.extract(text)       text -> {"items", "total_stated", "special_total", "shipping", "notes"}
     RegexExtractor is a deterministic parser (works with no AI at all). A future AI extractor must pass
     validate_extraction() (extract_validated() does both).
  2. reconcile(store, extraction)  pure matching against ALL open 'ordered' releases. Reads only. Returns a plan.
  3. apply_plan(store, plan, confirmed, dry_run=True)
                                   writes ONLY what the user confirmed, in ONE transaction, after a backup.

Rules (from the shop-totale rules): items are split on '+', commas (not decimal commas) and newlines; prices accept
',' or '.', '21.9' -> 21.90, '20..99' -> 20.99; 'TOT n' = total_stated; 'SPECIAL/SCONTO/FAI/PAGHI n' = special_total;
UPS (and similar) = shipping, not an item; |sum - TOT| < 1 euro is rounding; the shop's numbers are never "fixed",
only reported; each open order is used at most once (except a repeated identical name = two copies, which puts both
prices in price_charged: "30.99 + 30.99"); confidence is high/medium/low/none and a match is never forced.
"""
import difflib
import hashlib
import math
import re
import time
import unicodedata
from abc import ABC, abstractmethod

__all__ = ["Extractor", "strip_quoted", "RegexExtractor", "ExtractionError", "validate_extraction", "extract_validated",
           "message_id_for_text", "paid_sum", "reconcile", "apply_plan"]

MAX_ITEMS = 200
MAX_ITEM_PRICE = 1000.0      # one record above this is not a record
MAX_TOTAL = 20000.0
MAX_NAME_LEN = 200
MAX_RAW_LEN = 50000
ROUNDING_LIMIT_CENTS = 100   # |diff| strictly under 1 euro is rounding


class ExtractionError(ValueError):
    """The extractor's output is malformed. str(e) is plain language, one problem per line."""


# ---------------------------------------------------------------- small helpers

def _round2(x):
    return round(x + 0.0, 2)


def _cents(x):
    return int(round(x * 100))


def _money(x):
    return f"{x:.2f}"


def _norm_text(s):
    return re.sub(r"\s+", " ", str(s or "")).strip()


def message_id_for_text(text):
    """A stable id for a pasted email: the same text (any spacing/case) always gives the same id."""
    norm = _norm_text(text).lower()
    return "paste-" + hashlib.sha256(norm.encode("utf-8")).hexdigest()[:16]


def paid_sum(s):
    """Port of totPaid_ in totali.js: '30.99 + 30.99' -> {'sum': 61.98, 'n': 2}; '' -> None."""
    nums = re.findall(r"\d+(?:[.,]\d+)?", "" if s is None else str(s))
    if not nums:
        return None
    return {"sum": _round2(sum(float(x.replace(",", ".")) for x in nums)), "n": len(nums)}


# ---------------------------------------------------------------- quoted replies

_QUOTE_HEAD = re.compile(
    r"^\s*(?:Il\s+.{4,80}?\s+ha\s+scritto\s*:|On\s+.{4,100}?\s+wrote\s*:|-{2,}\s*(?:Original Message|Messaggio originale)\s*-{2,})\s*$", re.I)
_FROM_LINE = re.compile(r"^\s*(?:Da|From)\s*:", re.I)
_SENT_LINE = re.compile(r"^\s*(?:Inviato|Sent|Date|Data)\s*:", re.I)      # a Da:/From: line only counts as a header when this follows
_QUOTE_LINE = re.compile(r"^\s*>")


def strip_quoted(text):
    """Cut the quoted OLDER mail from a reply: the shop writes the new totale on top and the mail client quotes the previous one
    underneath ("Il 28/11/2025 15:58, X ha scritto:" / "On ... wrote:" / "Da: ... Inviato: ..." / lines starting with '>').
    Counting the quoted items would add last week's list to this week's.

    -> (kept_text, note or None).
    - From the first quote HEADER on, everything is dropped. If nothing with a digit is above it (the new text sits below), only the
      header and the '>' lines are dropped.
    - Without a header, only the '>' lines are dropped (the new text may come after them).
    - If nothing with a digit would be left, nothing is cut and the note says so."""
    raw = "" if text is None else str(text).replace("\r\n", "\n").replace("\r", "\n")
    lines = raw.split("\n")
    head = None
    for i, line in enumerate(lines):
        nxt = lines[i + 1].strip() if i + 1 < len(lines) else ""
        joined = line + " " + nxt                                                       # a header wrapped over two lines
        if _QUOTE_HEAD.match(line) or (re.match(r"^\s*(?:Il|On)\s", line) and _QUOTE_HEAD.match(joined)):
            head = i
            break
        if _FROM_LINE.match(line) and _SENT_LINE.match(nxt):
            head = i
            break

    def clean(ls):
        return [l for l in ls if not _QUOTE_LINE.match(l)]
    if head is not None:
        above = clean(lines[:head])
        if re.search(r"\d", "\n".join(above)):
            kept = above
        else:                                                                           # header on top: drop it and the '>' lines only
            kept = clean(lines[:head] + [l for l in lines[head + 1:] if not _QUOTE_HEAD.match(l)])
    else:
        kept = clean(lines)
    dropped = len(lines) - len(kept)
    if dropped == 0:
        return raw, None
    kept_text = "\n".join(kept).strip()
    if not re.search(r"\d", kept_text):
        return raw, "could not tell what is quoted (the whole text looks quoted), nothing was cut"
    return kept_text, f"quoted earlier mail ignored ({dropped} line{'s' if dropped != 1 else ''})"


# ---------------------------------------------------------------- 1. extractors

class Extractor(ABC):
    """Turns pasted text into the JSON-shaped dict below. An implementation may call an AI; whatever it returns is
    checked by validate_extraction() before anything else looks at it."""

    @abstractmethod
    def extract(self, text):
        """-> {"items": [{"name": str, "price": float}], "total_stated": float|None, "special_total": float|None,
               "shipping": float|None, "notes": [str]}"""


_NUM = r"\d+(?:[.,]+\d+)?"
_CUR = r"(?:EURO|EUR|\u20ac)"
# "speciale ruben 93": up to two words may stand between the ITALIAN word and its number (the shop writes a first name there).
# English "special moon 25.99" is a record name, so SPECIAL takes only "price"/"prezzo" before its number.
_SPECIAL_WORDS = r"(?:\s+(?!(?:edition|ed|ltd|lp|ep|mix|remix|version|vinyl|box|series|issue|colou?r|press)\b)[A-Za-z]{2,12}){0,2}"
_KW = re.compile(
    r"(?<![A-Za-z])(?P<kind>TOTALE|TOT|PREZZO\s+SPECIALE" + _SPECIAL_WORDS + r"|SPECIALE" + _SPECIAL_WORDS + r"|SPECIAL(?:\s+(?:PRICE|PREZZO))?"
    + r"|SCONTO|FAI|PAGHI|UPS|SPEDIZIONE|SHIPPING|CORRIERE)"
    r"(?![A-Za-z])\s*" + _CUR + r"?\s*:?\s*" + _CUR + r"?\s*(?P<num>" + _NUM + r")(?P<more>(?:\s*\+\s*" + _NUM + r")*)",
    re.I)
# "+ 10.99 ups": the shipping amount written BEFORE its word (the keyword form above wants it after)
# the "+" is required and nothing may cross a line: "Bar 10\nspedizione 8" is the keyword form, Bar keeps its price
_SHIP_AFTER = re.compile(r"\+[ \t]*(?P<num>" + _NUM + r")[ \t]*" + _CUR + r"?[ \t]*(?:UPS|SPEDIZIONE|CORRIERE|SPED\.?)(?![A-Za-z])", re.I)
_SPLIT = re.compile(r"[+\n;]|,(?![\d.])")      # not a decimal comma, not "17,.99"
_ITEM = re.compile(r"^(?P<name>.*?)[\s:]*(?:\u20ac\s*)?(?P<price>" + _NUM + r")\s*" + _CUR + r"?\.?\s*$", re.I | re.S)
_NUM_ONLY = re.compile(r"^\s*(?:\u20ac\s*)?" + _NUM + r"\s*" + _CUR + r"?\s*$", re.I)


def _num(s):
    return _round2(float(re.sub(r"[.,]+", ".", s)))


class RegexExtractor(Extractor):
    """Deterministic parser. Never guesses: text it cannot read as 'NAME PRICE' goes to notes, not to items."""

    def extract(self, text):
        raw, cut_note = strip_quoted("" if text is None else str(text))
        notes, out = [], {"total_stated": None, "special_total": None, "shipping": None}
        if cut_note:
            notes.append(cut_note)
        text = raw.replace("\r\n", "\n").replace("\r", "\n")
        text = "\n".join(_norm_text(line) for line in text.split("\n"))

        def ship_after(m):
            if out["shipping"] is None:
                out["shipping"] = _num(m.group("num"))
                return "\n"
            return m.group(0)
        text = _SHIP_AFTER.sub(ship_after, text)

        def keyword(m):
            kind = m.group("kind").upper().split()[0]
            field = {"TOTALE": "total_stated", "TOT": "total_stated", "PREZZO": "special_total", "SPECIALE": "special_total",
                     "SPECIAL": "special_total", "SCONTO": "special_total", "FAI": "special_total",
                     "PAGHI": "special_total"}.get(kind, "shipping")
            value = _num(m.group("num"))
            more = re.findall(_NUM, m.group("more") or "")
            label = m.group("kind").upper()
            extra_words = [w for w in label.split() if w not in ("PREZZO", "SPECIALE", "SPECIAL", "PRICE")]
            if extra_words and field == "special_total":
                notes.append(f"read '{label} {m.group('num')}' as the special price {m.group('num')} (the word(s) {' '.join(w.lower() for w in extra_words)} skipped): check")
            if out[field] is None:
                out[field] = value
                if more:
                    notes.append(f"{label} {m.group('num')} is followed by extra amounts {', '.join(more)} "
                                 "(an earlier balance?); kept as written, not added")
            else:
                notes.append(f"later {label} {m.group('num')}{m.group('more') or ''} ignored (first one kept; may be a running total)")
            return "\n"

        text = _KW.sub(keyword, text)
        segs = [s.strip() for s in _SPLIT.split(text)]
        segs = [s for s in segs if s]
        merged = []
        for s in segs:                       # "NAME, 19,99": a lone price belongs to the name before it
            if merged and _NUM_ONLY.match(s) and not _ITEM.match(merged[-1]) and re.search(r"[A-Za-z]", merged[-1]):
                merged[-1] += " " + s
            else:
                merged.append(s)
        items = []
        for s in merged:
            m = _ITEM.match(s)
            if m and re.fullmatch(r"\d+", m.group("price")) and re.search(r"\d[.,]\d{2}\s*$", m.group("name").rstrip()):
                lone = m.group("price")                 # "...36,99  97": a bare number after a price is neither a price nor a total
                m2 = _ITEM.match(s[:m.start("price")].rstrip())
                if m2:
                    notes.append(f"lone number {lone} left out, not used as a total or a price")
                    m = m2
            name = m.group("name") if m else ""
            if ":" in name:
                name = name.rsplit(":", 1)[1]
            name = re.sub(r"^[\s\-\u2013.]+|[\s\-\u2013.]+$", "", name)
            name = re.sub(r"(?<=\S)\s+1$", "", name)          # "YING 1 19,99": the 1 is a quantity
            if not m or not re.search(r"[A-Za-z]", name):
                notes.append(f"could not read as 'NAME PRICE', left out: {s[:80]}")
                continue
            tok = m.group("price")
            if re.fullmatch(r"\d+", tok) and float(tok) > MAX_ITEM_PRICE:
                notes.append(f"price {tok} for '{name[:40]}' cannot be read (above {MAX_ITEM_PRICE:g}); the item was left out: set it by hand")
                continue
            price = _num(tok)
            if re.search(r"\d[.,]\d{3,}", tok) or re.search(r"[.,]{2,}|[.,][.,]", tok):
                notes.append(f"price {tok} for '{name[:40]}' looks mistyped; read as {price:.2f}: check it")
            items.append({"name": name, "price": price})
        out["items"] = items
        out["notes"] = notes
        out["raw"] = _norm_text(raw)
        return out


def validate_extraction(obj):
    """Safety gate for ANY extractor (especially an AI). Returns a clean copy or raises ExtractionError.

    Rejects: wrong types, negative/zero/absurd prices, prices with more than 2 decimals, more than 200 items, empty or
    huge names, unknown fields. Nothing is repaired: bad input is refused, not fixed."""
    problems = []
    if not isinstance(obj, dict):
        raise ExtractionError("The extractor did not return an object (a dict with items, totals and notes).")
    allowed = {"items", "total_stated", "special_total", "shipping", "notes", "raw"}
    extra = sorted(set(obj) - allowed)
    if extra:
        problems.append(f"unexpected field(s): {', '.join(map(str, extra))}")

    def amount(v, what, limit):
        if v is None:
            return None
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            problems.append(f"{what} must be a number or empty, got {type(v).__name__}")
            return None
        if not math.isfinite(v):
            problems.append(f"{what} is not a finite number")
            return None
        if v <= 0:
            problems.append(f"{what} must be above zero, got {v}")
        elif v > limit:
            problems.append(f"{what} of {v} is absurdly high (limit {limit:g})")
        elif abs(_round2(v) - v) > 1e-9:
            problems.append(f"{what} {v} has more than 2 decimals")
        return v

    items_in = obj.get("items")
    items = []
    if not isinstance(items_in, list):
        problems.append("items must be a list")
        items_in = []
    elif len(items_in) > MAX_ITEMS:
        problems.append(f"too many items ({len(items_in)}; the limit is {MAX_ITEMS})")
        items_in = []
    for i, it in enumerate(items_in, 1):
        if not isinstance(it, dict):
            problems.append(f"item {i} is not an object with name and price")
            continue
        if set(it) - {"name", "price"}:
            problems.append(f"item {i} has unexpected field(s): {', '.join(sorted(map(str, set(it) - {'name', 'price'})))}")
        name = it.get("name")
        if not isinstance(name, str) or not name.strip():
            problems.append(f"item {i} has no name text")
            name = None
        elif len(name) > MAX_NAME_LEN:
            problems.append(f"item {i} name is too long ({len(name)} characters)")
        elif re.search(r"[\x00-\x08\x0b-\x1f\x7f]", name):
            problems.append(f"item {i} name contains control characters")
        price = amount(it.get("price"), f"item {i} price", MAX_ITEM_PRICE)
        if it.get("price") is None:
            problems.append(f"item {i} has no price")
        if name is not None and price is not None:
            items.append({"name": _norm_text(name), "price": _round2(price)})
    clean = {"items": items,
             "total_stated": amount(obj.get("total_stated"), "total_stated", MAX_TOTAL),
             "special_total": amount(obj.get("special_total"), "special_total", MAX_TOTAL),
             "shipping": amount(obj.get("shipping"), "shipping", MAX_ITEM_PRICE)}
    notes = obj.get("notes", [])
    if notes is None or notes == "":
        notes = []
    if isinstance(notes, str):
        notes = [notes]
    if not isinstance(notes, list) or not all(isinstance(n, str) for n in notes):
        problems.append("notes must be text or a list of text")
        notes = []
    elif len(notes) > 100 or any(len(n) > 2000 for n in notes):
        problems.append("notes are too long")
        notes = []
    clean["notes"] = list(notes)
    raw = obj.get("raw")
    if raw is not None:
        if not isinstance(raw, str) or len(raw) > MAX_RAW_LEN:
            problems.append("raw must be the pasted text (under 50000 characters)")
        else:
            clean["raw"] = raw
    if problems:
        raise ExtractionError("The extracted shop bill cannot be used:\n- " + "\n- ".join(problems))
    for k in ("total_stated", "special_total", "shipping"):
        if clean[k] is not None:
            clean[k] = _round2(clean[k])
    return clean


def extract_validated(extractor, text):
    """extractor.extract(text) -> validated dict, with the pasted text attached as 'raw' (used for the stable id)."""
    ext = validate_extraction(extractor.extract(text))
    ext.setdefault("raw", _norm_text(text))
    return ext


# ---------------------------------------------------------------- 2. matching

_STOP = {"ltd", "lp", "ep", "12", "7", "10", "vinyl", "2xlp", "inch", "the", "and", "di", "ft", "feat", "va"}


def _tokens(s):
    s = unicodedata.normalize("NFD", str(s or "").lower())
    s = "".join(c for c in s if not unicodedata.combining(c)).replace("\u00f8", "o")
    return re.sub(r"[^a-z0-9]+", " ", s).split()


def _content(tokens):
    return [t for t in tokens if t not in _STOP] or tokens


def _tok_sim(a, b):
    if a == b:
        return 1.0
    if min(len(a), len(b)) >= 3 and (a.startswith(b) or b.startswith(a)):
        return 0.9
    if min(len(a), len(b)) >= 5:
        r = difflib.SequenceMatcher(None, a, b).ratio()
        if r >= 0.85:
            return r
    return 0.0


def _coverage(item_toks, pool):
    """Mean over the item's words of the best similarity to any word in pool."""
    if not item_toks or not pool:
        return 0.0
    return sum(max(_tok_sim(t, p) for p in pool) for t in item_toks) / len(item_toks)


def _score(name, rel):
    """(score 0..1, reasons) of one item name against one release row."""
    toks = _content(_tokens(name))
    flat = " ".join(toks)
    reasons, best = [], 0.0
    sk = " ".join(_content(_tokens(rel.get("short_key"))))
    if sk:
        r = 1.0 if sk == flat else difflib.SequenceMatcher(None, flat, sk).ratio()
        if r >= 0.85:
            best = r
            reasons.append("short_key " + ("exact" if r == 1.0 else f"close ({sk})"))
    cat = "".join(_tokens(rel.get("catno")))
    if cat and cat == "".join(toks):
        best, reasons = 1.0, reasons + ["catalogue number"]
    t = _coverage(toks, _content(_tokens(rel.get("title"))))
    if t > best:
        best, reasons = t, [f"title words {t:.0%}"]
    pool = set(_tokens(rel.get("title"))) | set(_tokens(rel.get("artist"))) | set(_tokens(rel.get("short_key")))
    p = 0.85 * _coverage(toks, [x for x in pool if x not in _STOP] or list(pool))
    if p > best:
        best, reasons = p, [f"artist/title/short_key words {p / 0.85:.0%}"]
    return round(best, 4), reasons


def _label(rel):
    return " \u2013 ".join(x for x in (rel.get("artist"), rel.get("title")) if x) or rel["key"]


def _confidence(best, margin):
    if best >= 0.9 and margin >= 0.2:
        return "high"
    if best >= 0.7 and margin >= 0.1 - 1e-9:
        return "medium"
    if best >= 0.5:
        return "low"
    return "none"


def reconcile(store, extraction, message_id=None, date=None):
    """Match the items of a (validated) extraction against every open 'ordered' release. READS ONLY.

    Returns the plan: {message_id, date, link, matches[], unmatched[], duplicates[], sum_items, total_stated,
    special_total, shipping, diff, rounding, verdict, notes, raw}. matches[i] belongs to item i; apply_plan takes item
    indexes."""
    ext = validate_extraction(extraction)
    raw = ext.get("raw")
    if not message_id:
        message_id = message_id_for_text(raw) if raw else "paste-" + hashlib.sha256(
            repr((ext["items"], ext["total_stated"], ext["special_total"], ext["shipping"])).encode()).hexdigest()[:16]
    rows = store.rows("Releases")
    ordered = [r for r in rows if str(r["status"] or "").strip().lower() == "ordered"]
    arrived = [r for r in rows if str(r["status"] or "").strip().lower() == "arrived"]

    matches, taken = [], {}                  # taken: release key -> (item index, normalized name)
    order = sorted(range(len(ext["items"])), key=lambda i: -max([_score(ext["items"][i]["name"], r)[0] for r in ordered] or [0]))
    by_index = {}
    for i in order:
        it = ext["items"][i]
        scored = sorted(((_score(it["name"], r), r) for r in ordered), key=lambda x: -x[0][0])
        cands = [{"key": r["key"], "release": _label(r), "score": s[0]} for s, r in scored[:3] if s[0] >= 0.3]
        m = {"index": i, "as_written": it["name"], "price": it["price"], "release_key": None, "release": "",
             "confidence": "none", "score": 0.0, "reasons": [], "candidates": cands, "copy": False}
        if scored and scored[0][0][0] > 0:
            (best, why), rel = scored[0]
            margin = best - (scored[1][0][0] if len(scored) > 1 else 0.0)
            conf = _confidence(best, margin)
            m.update(score=best, reasons=list(why), confidence=conf)
            if conf != "none":
                m.update(release_key=rel["key"], release=_label(rel))
            if conf in ("low",) and len(scored) > 1 and margin < 0.1:
                m["reasons"].append(f"ambiguous: {len(cands)} similar candidates")
            if rel["key"] in taken and conf != "none":
                j, nm = taken[rel["key"]]
                if nm == " ".join(_tokens(it["name"])):
                    m["copy"] = True
                    m["reasons"].append(f"same name as item {j}: a second copy of the same order")
                else:
                    m.update(confidence="low", release_key=None, release="")
                    m["reasons"].append(f"best candidate {_label(rel)} is already matched to item {j}")
                    nxt = [c for c in cands if c["key"] not in taken]
                    if nxt and nxt[0]["score"] >= 0.5:
                        m.update(release_key=nxt[0]["key"], release=nxt[0]["release"])
            if m["release_key"] and m["confidence"] != "none" and not m["copy"]:
                taken[m["release_key"]] = (i, " ".join(_tokens(it["name"])))
        if m["confidence"] in ("none", "low") or not m["release_key"]:
            # maybe a second copy of something that already arrived (earlier totale)?
            sc = sorted(((_score(it["name"], r), r) for r in arrived), key=lambda x: -x[0][0])
            if sc and sc[0][0][0] >= 0.9 and m["confidence"] == "none":
                (b2, w2), rel = sc[0]
                m.update(release_key=rel["key"], release=_label(rel), confidence="low", score=b2, copy=True,
                         reasons=w2 + [f"already arrived on {rel['arrived_date'] or '?'}: maybe a second copy "
                                       "(pick it explicitly to add this price)"])
        by_index[i] = m
    matches = [by_index[i] for i in range(len(ext["items"]))]
    unmatched = [m["index"] for m in matches if not m["release_key"]]
    dups = {}
    for k in {m["release_key"] for m in matches if m["copy"] and m["release_key"]}:
        dups[k] = [m["index"] for m in matches if m["release_key"] == k]
    sum_c = sum(_cents(it["price"]) for it in ext["items"])
    plan = {"message_id": message_id, "date": date, "link": "paste:" + message_id, "matches": matches,
            "unmatched": unmatched,
            "duplicates": [{"release_key": k, "items": v} for k, v in dups.items()],
            "sum_items": sum_c / 100, "total_stated": ext["total_stated"], "special_total": ext["special_total"],
            "shipping": ext["shipping"], "diff": None, "diff_with_shipping": None, "rounding": "unknown",
            "verdict": "no total stated: nothing to compare", "notes": list(ext["notes"]), "raw": raw or ""}
    if ext["total_stated"] is not None:
        d = sum_c - _cents(ext["total_stated"])
        plan["diff"] = d / 100
        if ext["shipping"] is not None:
            plan["diff_with_shipping"] = (sum_c + _cents(ext["shipping"]) - _cents(ext["total_stated"])) / 100
        if abs(d) < ROUNDING_LIMIT_CENTS:
            plan["rounding"], plan["verdict"] = "ok", f"OK: items {sum_c / 100:.2f} vs TOT {ext['total_stated']:.2f} (rounding, diff {d / 100:+.2f})"
        else:
            plan["rounding"] = "flag"
            plan["verdict"] = f"CHECK: items {sum_c / 100:.2f} vs TOT {ext['total_stated']:.2f}, difference {d / 100:+.2f} euro"
            if plan["diff_with_shipping"] is not None and abs(plan["diff_with_shipping"]) < 1:
                plan["verdict"] += " (explained by the shipping line)"
    return plan


# ---------------------------------------------------------------- 3. applying

def _confirm_map(plan, confirmed):
    """list of item indexes, or {index: release_key_or_None} -> {index: override_key_or_None}."""
    n = len(plan["matches"])
    pairs = confirmed.items() if isinstance(confirmed, dict) else [(i, None) for i in (confirmed or [])]
    out = {}
    for i, key in pairs:
        if isinstance(i, bool) or not isinstance(i, int) or not 0 <= i < n:
            raise ValueError(f"confirmed item {i!r} is not one of the {n} items of this plan")
        out[i] = key
    return out


def _prepare(reader, plan, confirmed):
    """All decisions, from reads only. Returns a dict describing exactly what apply would write (or why it refuses)."""
    mid = plan.get("message_id")
    if not mid:
        raise ValueError("plan has no message_id")
    prep = {"message_id": mid, "refused": None, "per_item": [], "releases": {}, "skipped": []}
    if reader.processed(mid) or reader.rows("Totali", {"message_id": mid}):
        prep["refused"] = (f"This shop bill was already recorded (message id {mid}). Nothing was written. "
                           "Pasting the same email again changes nothing.")
        return prep
    cmap = _confirm_map(plan, confirmed)
    date = plan.get("date") or time.strftime("%Y-%m-%d", time.gmtime())
    prep["date"] = date
    used = {}                                  # release key -> item indexes that will write to it
    for m in plan["matches"]:
        i = m["index"]
        res = {"index": i, "as_written": m["as_written"], "price": m["price"], "key": None, "release": "",
               "confidence": m["confidence"], "action": "CHECK", "why": ""}
        prep["per_item"].append(res)
        if i not in cmap:
            res["why"] = "not confirmed"
            continue
        override = cmap[i]
        key = override or m.get("release_key")
        if override is None and m["confidence"] not in ("high", "medium"):
            res["why"] = f"confidence is {m['confidence']}: pick the release explicitly to apply it"
            prep["skipped"].append(res.copy())
            continue
        if not key:
            res["why"] = "no release to apply to"
            prep["skipped"].append(res.copy())
            continue
        rel = reader.get("Releases", key)
        if rel is None:
            res["why"] = f"release {key!r} does not exist"
            prep["skipped"].append(res.copy())
            continue
        status = str(rel["status"] or "").strip().lower()
        if status == "removed":
            res["why"] = "that release is removed: left alone"
            prep["skipped"].append(res.copy())
            continue
        is_copy = bool(m.get("copy")) or (override is not None and status in ("arrived", "paid", "collected"))
        if status != "ordered" and not is_copy:
            res["why"] = f"that release is now '{status}', no longer 'ordered': left alone"
            prep["skipped"].append(res.copy())
            continue
        if key in used and not (is_copy and used[key]["copy_ok"]):
            res["why"] = f"release already used by item {used[key]['items'][0]} in this apply"
            prep["skipped"].append(res.copy())
            continue
        used.setdefault(key, {"items": [], "copy_ok": True, "rel": rel})["items"].append(i)
        res.update(key=key, release=_label(rel), action="marked arrived")
    for key, u in used.items():
        prices = [_money(plan["matches"][i]["price"]) for i in u["items"]]
        rel = u["rel"]
        prior = str(rel["price_charged"] or "").strip()
        if str(rel["status"] or "").strip().lower() == "ordered":
            new_charged = " + ".join(prices)
        else:                                   # a later copy: add to what is there
            new_charged = " + ".join(([prior] if prior else []) + prices)
        prep["releases"][key] = {"from": rel["status"], "to": "arrived" if str(rel["status"]).lower() == "ordered" else rel["status"],
                                 "price_charged": new_charged, "items": u["items"], "label": _label(rel),
                                 "was_ordered": str(rel["status"] or "").strip().lower() == "ordered"}
    return prep


def _execute(tx, plan, prep):
    date = prep["date"]
    for key, r in prep["releases"].items():
        if r["was_ordered"]:
            res = tx.upsert_release({"key": key, "status": "arrived", "arrived_date": date, "price_charged": r["price_charged"]},
                                    fill_empty_only=True)
        else:
            res = tx.upsert_release({"key": key, "price_charged": r["price_charged"]}, fill_empty_only=False)
        r["store_result"] = str(res)
        r["ignored"] = list(res.ignored)
    unmatched = []
    link = plan.get("link") or "paste:" + prep["message_id"]
    for res in prep["per_item"]:
        rel = prep["releases"].get(res["key"]) if res["key"] else None
        if rel is not None and rel["ignored"]:
            res["action"] = "CHECK"
            res["why"] = "store refused part of the change (status already further): " + ", ".join(x["reason"] for x in rel["ignored"])
        if res["action"] != "marked arrived":
            unmatched.append(res["as_written"])
        tx.upsert("Arrivals", {"date": date, "as_written": res["as_written"], "price": _money(res["price"]),
                               "matched_key": res["key"] if res["action"] == "marked arrived" else None,
                               "matched_release": res["release"] if res["action"] == "marked arrived" else None,
                               "confidence": res["confidence"], "action": res["action"], "totale_link": link})
    d = plan.get("diff")
    tx.upsert("Totali", {"date": date, "total_stated": plan.get("total_stated"), "special_total": plan.get("special_total"),
                         "sum_items": _money(plan["sum_items"]), "diff_vs_tot": None if d is None else f"{d:.2f}",
                         "n_items": len(plan["matches"]), "unmatched": "; ".join(unmatched) or None,
                         "raw": plan.get("raw") or None, "link": link, "message_id": prep["message_id"]})
    if not tx.mark_processed(prep["message_id"], "totale"):
        raise RuntimeError("message id was marked processed by someone else while applying")


def apply_plan(store, plan, confirmed, dry_run=True):
    """Write the confirmed matches. dry_run=True (the default) only reports what WOULD be written; the store file is
    not touched at all.

    confirmed: list of item indexes (high/medium matches only; a low/none item in the list is skipped with a reason),
    or {index: release_key} to pick a release explicitly (the only way to apply a low/none item).
    A repeated paste of an already-recorded totale is refused: nothing is written.
    A real run makes store.backup() first and then writes everything in ONE transaction (all or nothing).

    Returns {"applied", "dry_run", "message", "items", "skipped", "releases", "backup"}."""
    prep = _prepare(store, plan, confirmed)
    out = {"applied": False, "dry_run": dry_run, "message": "", "items": prep["per_item"], "skipped": prep["skipped"],
           "releases": prep["releases"], "backup": None, "message_id": prep["message_id"]}
    if prep["refused"]:
        out["message"], out["items"], out["releases"] = prep["refused"], [], {}
        return out
    n = sum(1 for x in prep["per_item"] if x["action"] == "marked arrived")
    if dry_run:
        out["message"] = f"Dry run: would mark {n} release(s) arrived and record {len(prep['per_item'])} arrival line(s). Nothing written."
        return out
    out["backup"] = store.backup()["path"]
    with store.transaction() as tx:
        prep = _prepare(tx, plan, confirmed)      # re-check inside the lock: the store may have moved on
        if prep["refused"]:
            out["message"], out["items"], out["releases"] = prep["refused"], [], {}
            return out
        _execute(tx, plan, prep)
    n = sum(1 for x in prep["per_item"] if x["action"] == "marked arrived")
    out.update(applied=True, items=prep["per_item"], skipped=prep["skipped"], releases=prep["releases"],
               message=f"Recorded the shop bill: {n} release(s) marked arrived, {len(prep['per_item']) - n} line(s) to CHECK.")
    return out
