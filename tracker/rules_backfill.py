"""Python port of the PURE rules of trackClaudio/backfill.js ("Load one more month"): dates, Gmail search strings,
promo planning, ordered marking, the z_general label decision and the resumable run state.

Same behaviour as the JavaScript, quirks included; proven equal by tracker/tests/test_rules_fixtures.py (backfill/ and labels/
fixtures). Standard library only. The P (Parse.js) helpers it needs come through rules_orders.py,
where they are aliases of tracker/parse.py.

Dates: 'YYYY-MM-DD' strings. The JS does UTC calendar arithmetic with Date.UTC; this port does the same arithmetic with plain
integers (no local time, no datetime) so that Date.UTC's quirks stay identical: years 0..99 mean 1900..1999, month/day
overflow rolls over, a non-number gives 'NaN' pieces ('0NaN-NaN-NaN'), years above 9999 print with more digits.
"""
import re

from . import rules_orders

from .rules_orders import (UNDEF, clean, contextFor, extractUrls, genresFromLabels, guessCatno, hostOf, js_str, js_truthy,
                           keepThread, kindOf, linkId, lookup, ownText, shopFor)

__all__ = ["FUNCS", "zg_label", "priority_label", "DECIDED", "PHASES"]

def zg_label():
    """The staging label ('<prefix>z_general'), or '' when no label prefix is configured (the label rules are then off)."""
    return rules_orders.PREFIX + "z_general" if rules_orders.PREFIX else ""


def priority_label():
    return rules_orders.PREFIX + "_priority" if rules_orders.PREFIX else ""
DECIDED = ["skipped", "ordered", "wishlist"]
PHASES = ["promos", "orders", "jobs"]

_NAN = float("nan")


# ---------------------------- JS number helpers ----------------------------

_NUM = re.compile(r"[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?\Z", re.ASCII)


def _to_num(v):
    """Number(v) for the JSON-ish values that can reach the date maths."""
    if v is UNDEF:
        return _NAN
    if v is None or v is False:
        return 0
    if v is True:
        return 1
    if isinstance(v, (int, float)):
        return v
    if isinstance(v, str):
        s = v.strip("\t\n\v\f\r \u00a0\u2028\u2029\ufeff")
        if s == "":
            return 0
        if _NUM.match(s):
            f = float(s)
            return int(f) if f == int(f) else f
        if s in ("Infinity", "+Infinity"):
            return float("inf")
        if s == "-Infinity":
            return float("-inf")
        return _NAN
    return _NAN


def _js_add(a, b):
    """a + b where a is a number and b whatever the caller passed ('5' concatenates, like JS)."""
    if isinstance(b, str):
        return _to_num(js_str(a) + b)
    return _to_num(a) + _to_num(b)


def _finite(x):
    return x == x and x not in (float("inf"), float("-inf"))


def _trunc(x):
    return int(x)


def _days_from_civil(y, m, d):
    y -= m <= 2
    era = y // 400
    yoe = y - era * 400
    doy = (153 * (m + (-3 if m > 2 else 9)) + 2) // 5 + d - 1
    doe = yoe * 365 + yoe // 4 - yoe // 100 + doy
    return era * 146097 + doe - 719468


def _civil_from_days(z):
    z += 719468
    era = z // 146097
    doe = z - era * 146097
    yoe = (doe - doe // 1460 + doe // 36524 - doe // 146096) // 365
    y = yoe + era * 400
    doy = doe - (365 * yoe + yoe // 4 - yoe // 100)
    mp = (5 * doy + 2) // 153
    d = doy - (153 * mp + 2) // 5 + 1
    m = mp + (3 if mp < 10 else -9)
    return y + (m <= 2), m, d


def _utc(y, mi, d):
    """new Date(Date.UTC(y, mi, d)) -> (getUTCFullYear, getUTCMonth()+1, getUTCDate()), or None for an Invalid Date."""
    for x in (y, mi, d):
        if not _finite(x):
            return None
    y, mi, d = _trunc(y), _trunc(mi), _trunc(d)
    if 0 <= y <= 99:
        y += 1900
    y += mi // 12
    mi %= 12
    days = _days_from_civil(y, mi + 1, 1) + (d - 1)
    if abs(days) > 100000000:                         # TimeClip: +-8.64e15 ms
        return None
    return _civil_from_days(days)


# ---------------------------- dates ----------------------------

_DAY = re.compile(r"^(\d{4})-(\d{2})-(\d{2})", re.ASCII)


def _parse_day(iso):
    m = _DAY.search(js_str(iso) if js_truthy(iso) else "")
    if not m:
        raise ValueError("bad ISO date: " + js_str(iso))
    return int(m.group(1)), int(m.group(2)), int(m.group(3))


def _pad(n, w):
    n = js_str(n)
    while len(n) < w:
        n = "0" + n
    return n


def _fmt(y, m, d, sep):
    return _pad(y, 4) + sep + _pad(m, 2) + sep + _pad(d, 2)


def _fmt_date(parts):
    if parts is None:
        return _fmt(_NAN, _NAN, _NAN, "-")
    return _fmt(parts[0], parts[1], parts[2], "-")


def _days_in_month(y, m):
    return _utc(y, m, 0)[2]


def initialLoadedBack(todayISO=UNDEF, lookbackDays=UNDEF):
    """todayISO minus lookbackDays (default 21): where the 30-min sync's window ends and the history starts."""
    ty, tm, td = _parse_day(todayISO)
    n = 21 if (lookbackDays is UNDEF or lookbackDays is None) else lookbackDays
    return _fmt_date(_utc(ty, tm - 1, td - _to_num(n)))


def monthWindow(loadedBackISO=UNDEF):
    """{from, to}: to = loadedBack, from = the same day one calendar month earlier (clamped: 03-31 -> 02-28)."""
    ty, tm, td = _parse_day(loadedBackISO)
    y, m = ty, tm - 1
    if m < 1:
        m = 12
        y -= 1
    d = min(td, _days_in_month(y, m))
    return {"from": _fmt(y, m, d, "-"), "to": _fmt(ty, tm, td, "-")}


def addDays(iso=UNDEF, n=UNDEF):
    """iso day + n days (n may be negative), as 'YYYY-MM-DD'."""
    ty, tm, td = _parse_day(iso)
    return _fmt_date(_utc(ty, tm - 1, _js_add(td, n)))


def gmailDate(iso=UNDEF):
    """'YYYY-MM-DD' -> 'YYYY/MM/DD' (Gmail's after:/before: format)."""
    y, m, d = _parse_day(iso)
    return _fmt(y, m, d, "/")


# ---------------------------- Gmail search strings ----------------------------

def _from_any(shops, key):
    return "(" + " OR ".join(key + ":" + js_str(s.get("email", UNDEF)) for s in shops) + ")"


def promoQuery(shops=UNDEF, win=UNDEF, sender_only=False):
    """The Apps Script query (shops + staging label). sender_only=True is the Python tracker's mode for a user with no Gmail
    label scheme: the shops' addresses inside the date window, still never the whole mailbox."""
    if not js_truthy(shops) or not len(shops):
        return ""
    if not zg_label() and not sender_only:      # without the staging label the Apps Script rules never searched: that would read the whole mailbox
        raise ValueError("The Gmail label prefix is not set up yet (Shop settings).")
    label = (" label:" + zg_label().replace("/", "-")) if zg_label() else ""
    return (_from_any(shops, "from") + label + " -subject:totale after:"
            + gmailDate(win.get("from", UNDEF)) + " before:" + gmailDate(win.get("to", UNDEF)))


def ordersQuery(shops=UNDEF, win=UNDEF):
    mail = [s for s in (shops if js_truthy(shops) else []) if s.get("order", UNDEF) == "mail"]
    if not mail:
        return ""
    return "in:sent " + _from_any(mail, "to") + " after:" + gmailDate(win.get("from", UNDEF)) + " before:" + gmailDate(win.get("to", UNDEF))


# ---------------------------- promos -> Inbox cards ----------------------------

def planPromos(existingIds=UNDEF, threads=UNDEF, shops=UNDEF, opts=UNDEF):
    """existingIds: {linkId: true}. threads: [{id, labels, subject, messages:[{id, from, body, date, subject}]}].
    -> {adds: [Links row objects, status always 'open'], threadAdds: [{id, tid}]}."""
    opts = opts if js_truthy(opts) else {}
    sender_only = js_truthy(opts.get("senderOnly", UNDEF)) and not zg_label()
    non_genre = list(opts.get("nonGenre") if js_truthy(opts.get("nonGenre", UNDEF)) else []) + [zg_label()]
    existing = existingIds if js_truthy(existingIds) else {}
    out = {"adds": [], "threadAdds": []}
    added_in = {}               # id -> tid of the thread that created the card in this batch
    pair_seen = set()           # 'id|tid' already in threadAdds
    for t in (threads if js_truthy(threads) else []):
        tid = t.get("id", UNDEF)
        labels = t.get("labels", UNDEF)
        labels = labels if js_truthy(labels) else []
        if not sender_only and (not zg_label() or zg_label() not in labels):
            continue                  # (sender_only: a user with no label scheme; the shop check below decides what is kept)
        pw = opts.get("personalWord", UNDEF)
        personal = keepThread([], pw if js_truthy(pw) else "", labels, t.get("subject", UNDEF))["personal"]
        genres = " / ".join(genresFromLabels(labels, non_genre))
        priority = "yes" if priority_label() and priority_label() in labels else ""
        for m in (t.get("messages") if js_truthy(t.get("messages", UNDEF)) else []):
            shop = shopFor(shops, m.get("from", UNDEF))
            if not shop:
                continue
            own = ownText(m.get("body", UNDEF))
            for u in extractUrls(own):
                id_ = linkId(u)
                if js_truthy(existing.get(id_, UNDEF)) or added_in.get(id_, UNDEF) is not UNDEF:
                    if added_in.get(id_, UNDEF) == tid:           # JS: addedIn[id] === t.id (both undefined counts)
                        continue
                    pk = id_ + "|" + js_str(tid)
                    if pk not in pair_seen:
                        pair_seen.add(pk)
                        out["threadAdds"].append({"id": id_, "tid": tid})
                    continue
                added_in[id_] = tid
                ctx = contextFor(own, u)
                out["adds"].append({
                    "id": id_, "status": "open", "url": u, "host": hostOf(u), "kind": kindOf(u),
                    "context": ctx, "catno": guessCatno([ctx, u]), "genres": genres,
                    "personal": "yes" if personal else "", "priority": priority, "thread_ids": tid,
                    "msg_id": m.get("id", UNDEF), "received": m.get("date", UNDEF), "subject": m.get("subject", UNDEF),
                    "shop": shop.get("email", UNDEF), "notes": ""})
    return clean(out)


def markOrdered(rows=UNDEF, ordered=UNDEF):
    """rows: Links row objects. ordered: {threads: {threadId: 1}, links: {linkId: orderSubject}}.
    -> NEW rows list: a row whose thread (any of its thread_ids) or link id is in `ordered` gets status 'ordered' and the
    note ingest_ writes; others are copied as is."""
    th = ordered.get("threads", UNDEF) if js_truthy(ordered) else UNDEF
    th = th if js_truthy(th) else {}
    ln = ordered.get("links", UNDEF) if js_truthy(ordered) else UNDEF
    ln = ln if js_truthy(ln) else {}
    out = []
    for r in (rows if js_truthy(rows) else []):
        row = dict(r)
        raw = r.get("thread_ids", UNDEF)
        in_thread = any(js_truthy(tid) and js_truthy(lookup(th, tid)) for tid in (js_str(raw) if js_truthy(raw) else "").split(","))
        key = js_str(r.get("id", UNDEF))
        via_link = ln[key] if key in ln else ""                    # hasOwnProperty
        if js_truthy(via_link) or in_thread:
            row["status"] = "ordered"
            row["notes"] = ("ordered via email: " + js_str(via_link) if js_truthy(via_link)
                            else 'you already replied "ordino" in this thread')
        out.append(row)
    return clean(out)


# ---------------------------- label z_general ----------------------------

def threadLabelAction(siblings=UNDEF, hasLabel=UNDEF):
    """siblings: Links rows of ONE thread ({status, zg_removed}). -> 'remove' | 'add' | None."""
    siblings = siblings if js_truthy(siblings) else []
    if not len(siblings):
        return None
    if all(s.get("status", UNDEF) in DECIDED for s in siblings):
        return "remove" if js_truthy(hasLabel) else None
    if not js_truthy(hasLabel) and any(s.get("zg_removed", UNDEF) == "yes" for s in siblings):
        return "add"
    return None


# ---------------------------- the _jobs row + the resumable run ----------------------------

def newJob(win=UNDEF, nowISO=UNDEF):
    f, t = win.get("from", UNDEF), win.get("to", UNDEF)
    return clean({"id": "totali-" + js_str(f) + "-" + js_str(t), "kind": "totali", "from": f, "to": t, "status": "pending",
                  "created_at": nowISO, "done_at": "", "notes": ""})


def _copy_state(s):
    job = s.get("job", UNDEF)
    return {"loadedBack": s.get("loadedBack", UNDEF),
            "job": ({"from": job.get("from", UNDEF), "to": job.get("to", UNDEF), "phase": job.get("phase", UNDEF),
                     "offset": job.get("offset", UNDEF)} if js_truthy(job) else None)}


def start(state=UNDEF, todayISO=UNDEF):
    """state = {loadedBack, job: null | {from, to, phase, offset}}. Starts the month before loadedBack unless a run is open."""
    state = state if js_truthy(state) else {}
    if js_truthy(state.get("job", UNDEF)):
        return clean(state)
    lb = state.get("loadedBack", UNDEF)
    lb = lb if js_truthy(lb) else initialLoadedBack(todayISO)
    w = monthWindow(lb)
    return clean({"loadedBack": lb, "job": {"from": w["from"], "to": w["to"], "phase": "promos", "offset": 0}})


def _lt(a, b):
    a, b = _to_num(a), _to_num(b)
    return a < b                                   # NaN compares False, like JS


def advance(state=UNDEF, event=UNDEF):
    """events: {type:'page', count, pageSize} (promos/orders: offset += count; a short page, count < pageSize, ends the
    phase), {type:'jobAdded'} (phase jobs -> run finished: job = null, loadedBack = job.from). An event that does not fit
    the state (no job, wrong phase) changes nothing."""
    if not js_truthy(state) or not js_truthy(state.get("job", UNDEF)) or not js_truthy(event):
        return clean(state)
    s = _copy_state(state)
    job = s["job"]
    typ = event.get("type", UNDEF)
    if typ == "page" and job["phase"] in ("promos", "orders"):
        job["offset"] = _js_add(job["offset"], event.get("count", UNDEF))
        if _lt(event.get("count", UNDEF), event.get("pageSize", UNDEF)):
            job["phase"] = PHASES[PHASES.index(job["phase"]) + 1]
            job["offset"] = 0
        return clean(s)
    if typ == "jobAdded" and job["phase"] == "jobs":
        s["loadedBack"] = job["from"]
        s["job"] = None
        return clean(s)
    return clean(state)


FUNCS = {
    "initialLoadedBack": initialLoadedBack, "monthWindow": monthWindow, "addDays": addDays, "gmailDate": gmailDate,
    "promoQuery": promoQuery, "ordersQuery": ordersQuery, "planPromos": planPromos, "markOrdered": markOrdered,
    "threadLabelAction": threadLabelAction, "newJob": newJob, "start": start, "advance": advance,
}
