"""The tracker's sync engine: the Python twin of what the Apps Script did every 30 minutes (Code.js syncInbox, orders.js,
backfill_gs.js), but writing ONLY to the local SQLite store. Standard library only.

    engine = SyncEngine(store, mail)          # mail = tracker.imap_client.MailClient (or any object with its read methods)
    engine.sync_incremental(dry_run=True)     # new mail -> Links cards, Releases rows, _processed log
    engine.drain_pending_mail_actions()       # the queue api.py fills (archive, labels, order drafts); dry run by default
    Api(store, mail=engine)                   # engine.backfill_preview / backfill_page are the "Load one more month" hooks

What it does, in plain words
  - Incremental sync keeps ONE saved position per Gmail folder and per stream (setting SYNC_STATE). Two streams:
      promos : new mail from your shops that carries the staging label  -> a Links card (status open), plus a Releases row
               with status "promo" (key from the "Artist - Title" subject) when that row does not exist yet.
      orders : new mail YOU sent to a mail-order shop, "ordino" style    -> rules_orders.planOrders: Releases row ordered
               (new row, or promo/wishlist moved forward), the mail is logged in _processed; links named in the mail close the
               matching open cards.
    A position moves forward only inside the same store transaction that wrote the data: if the write fails, nothing moves.
  - If Gmail changed UIDVALIDITY for a folder the saved positions mean nothing: the run stops, writes nothing, says so.
  - Nothing here sends mail. The queue drain can only: archive / un-archive a thread, add / remove a label, save a DRAFT.
    Real execution needs dry_run=False AND write_enabled=True AND a client built with write_enabled=True.

Decisions (details in the report): message ids and thread ids are stored the way Apps Script stored them (the hex form of
X-GM-MSGID / X-GM-THRID), so old rows and new rows agree and https://mail.google.com/mail/u/0/#all/<id> links work.
The label prefix is the setting LABEL_PREFIX (empty = the label rules are off and nothing is searched).
"""
import contextlib
import dataclasses
import hashlib
import json
import logging
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from . import api as _api
from . import imap_client as _imap
from . import parse as _parse
from . import rules_backfill as _bf
from . import rules_orders as _ro

log = logging.getLogger("tracker.sync")

STATE_KEY = "SYNC_STATE"
LAST_RUN_KEY = "SYNC_LAST_RUN"
PREFIX_KEY = "LABEL_PREFIX"
QUEUE_KEY = "pending_mail_actions"
NOTES_KEY = "pending_mail_actions_notes"     # {sha1(action json): {"error", "retries", "last"}}; the queue itself is never annotated

PROMO_LOOKBACK_DAYS = 21                     # first run only (no saved position): never read the whole mailbox
ORDERS_LOOKBACK_DAYS = 14
PREVIEW_PROMOS = 150
PREVIEW_ORDERS = 100
ORDERED_DAYS = 60                            # sent mails this many days after a backfill month count as "already ordered"
GMAIL_LINK = "https://mail.google.com/mail/u/0/#all/"
ROME = ZoneInfo("Europe/Rome")
FATAL = (_imap.AuthError, _imap.ThrottledError, _imap.AlertError)   # stop the whole run, do not hammer the server


class _ActionError(Exception):
    pass


# ---------------------------------------------------------------- tiny pure helpers

def _hex(n):
    return format(int(n), "x")


def _mid(m):
    """Message id as Apps Script knew it (hex of X-GM-MSGID); falls back to the mail's own dedup key."""
    return _hex(m.gm_msgid) if m.gm_msgid else m.dedup_key


def _tid(m):
    return _hex(m.thrid) if m.thrid else "single:" + m.dedup_key


def _parse_when(v):
    if isinstance(v, datetime):
        return v if v.tzinfo else v.replace(tzinfo=timezone.utc)
    d = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def due(now, last_run, every_minutes=30):
    """Pure: is it time to sync again? now / last_run are aware datetimes or ISO texts; last_run None = never ran.
    A clock that jumped far back (last_run more than a whole interval in the future) also counts as due."""
    if last_run in (None, ""):
        return True
    gap = _parse_when(now) - _parse_when(last_run)
    every = timedelta(minutes=every_minutes)
    if gap < timedelta(0):
        return -gap > every
    return gap >= every


def _canon(action):
    return hashlib.sha1(json.dumps(action, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _json(raw, fallback):
    try:
        v = json.loads(raw) if raw else fallback
    except ValueError:
        return fallback
    return v if isinstance(v, type(fallback)) else fallback


def _is_draft_or_trash(m):
    marks = set(m.flags or []) | set(m.labels or [])
    return bool(marks & {"\\Draft", "\\Trash", "\\Deleted"})


def _sent_ok(m, mail_shops, shops):
    """A mail YOU sent to a mail-order shop (not a shop's own mail, not a draft, not trashed)."""
    if _is_draft_or_trash(m) or _ro.shopFor(shops, m.from_):
        return False
    to = (m.to or "").lower()
    return any(s["email"].lower() in to for s in mail_shops)


class SyncEngine:
    def __init__(self, store, mail, clock=None):
        self.store = store
        self.mail = mail
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self._api = _api.Api(store)               # only for its settings reader: the shop list is parsed in ONE place
        self._lock = threading.Lock()             # one sync / drain at a time
        self._backup = None                       # path of this run's backup (None = not taken yet)
        self._in_run = 0

    # ------------------------------------------------------------ small plumbing
    def _now_iso(self):
        return _api._iso(self.clock())

    @contextlib.contextmanager
    def _run(self):
        """A "run" = one public write method, or run_once() around several: ONE backup per run."""
        if self._in_run == 0:
            self._backup = None
        self._in_run += 1
        try:
            yield
        finally:
            self._in_run -= 1

    def _backup_once(self):
        if self._backup is None:
            self._backup = self.store.backup()["path"]
        return self._backup

    @contextlib.contextmanager
    def _rules(self, prefix):
        """rules_orders keeps the label prefix in a module global: set it for this call, put the old one back."""
        old = _ro.PREFIX
        _ro.configure(prefix)
        try:
            yield
        finally:
            _ro.configure(old)

    def _config(self):
        with self.store._reader() as tx:
            return (self._api._settings(tx), tx.get_setting(PREFIX_KEY) or "",
                    _json(tx.get_setting(STATE_KEY), {}))

    def last_run(self):
        return self.store.get_setting(LAST_RUN_KEY) or None

    # ------------------------------------------------------------ reading Gmail (reads only)
    def _read_threads(self, groups):
        """groups: [(thrid or None, [Message headers])] -> ([thread dicts for planPromos], skipped count).
        A thread that cannot be read is skipped and counted (like the Apps Script); a login/throttle problem stops everything."""
        out, skipped = [], 0
        for thrid, heads in groups:
            try:
                uids = self.mail.search_thread(thrid) if thrid else [h.uid for h in heads]
                msgs = self.mail.fetch_text(uids)
            except FATAL:
                raise
            except _imap.MailError as e:
                skipped += 1
                log.warning("sync: thread skipped: %s", e)
                continue
            if not msgs:
                skipped += 1
                continue
            msgs = sorted(msgs, key=lambda m: (m.internaldate or datetime.min.replace(tzinfo=timezone.utc), m.uid))
            labels = []
            for m in msgs:
                labels += [x for x in (m.labels or []) if x not in labels]
            out.append({"id": _tid(msgs[0]), "subject": msgs[0].subject, "labels": labels,
                        "messages": [{"id": _mid(m), "from": m.from_, "body": m.text or "",
                                      "date": _api._iso(m.internaldate) if m.internaldate else "", "subject": m.subject}
                                     for m in msgs]})
        return out, skipped

    @staticmethod
    def _group(heads):
        """[(thrid, [headers])], newest thread first (Gmail's own search order); thread-less mails stand alone."""
        by = {}
        for h in heads:
            by.setdefault(h.thrid or f"single:{h.uid}", []).append(h)
        epoch = datetime.min.replace(tzinfo=timezone.utc)
        order = sorted(by.items(), key=lambda kv: (max((h.internaldate or epoch) for h in kv[1]), kv[0]), reverse=True)
        return [(k if not k.startswith("single:") else None, v) for k, v in order]

    def _sent_mails(self, thread_groups, mail_shops, shops):
        """Order-mail dicts for planOrders (oldest first) from thread groups of sent mail."""
        mails = []
        for thrid, heads in thread_groups:
            try:
                uids = self.mail.search_thread(thrid) if thrid else [h.uid for h in heads]
                msgs = self.mail.fetch_text(uids)
            except FATAL:
                raise
            except _imap.MailError as e:
                log.warning("sync: sent thread skipped: %s", e)
                continue
            mails += [m for m in msgs if _sent_ok(m, mail_shops, shops)]
        return mails

    @staticmethod
    def _order_dicts(msgs):
        seen, out = set(), []
        for m in sorted(msgs, key=lambda m: (m.internaldate or datetime.min.replace(tzinfo=timezone.utc), m.uid)):
            if _mid(m) in seen:
                continue
            seen.add(_mid(m))
            day = m.internaldate.astimezone(ROME).strftime("%Y-%m-%d") if m.internaldate else ""
            out.append({"id": _mid(m), "thread": _tid(m), "subject": m.subject, "body": m.text or "", "date": day})
        return out

    @staticmethod
    def _ordered_sets(order_mails):
        """Threads and links your order mails touch (Code.js orderedSets_)."""
        out = {"threads": {}, "links": {}}
        for m in order_mails:
            if not _parse.is_order_text(_parse.own_text(m["body"])):
                continue
            out["threads"][m["thread"]] = 1
            for u in _parse.ordered_urls(m["subject"], m["body"]):
                out["links"][_parse.link_id(u)] = m["subject"] or "ordino"
        return out

    # ------------------------------------------------------------ planning (pure over a store view: no writes)
    def _plan(self, tx, cfg, threads, order_mails, ordered, handled_promo_ids=()):
        """Everything that WOULD change, as plain data. Same code for dry run and real run (a real run applies it in the
        same transaction it was planned in)."""
        shops = cfg["shops"]
        now = self._now_iso()
        plan = {"links_add": [], "thread_adds": [], "links_ordered": [], "releases": [], "order_appends": [],
                "order_updates": [], "processed": []}
        links = tx.rows("Links")
        have = {r["id"]: True for r in links}
        pp = _bf.planPromos(have, threads, shops, {"nonGenre": [], "personalWord": cfg["personalWord"], "senderOnly": not _bf.zg_label()})
        keep_ids = set()
        for t in threads:                                   # taste filter of the Apps Script ingest (off when no taste labels)
            kt = _ro.keepThread(cfg["tasteLabels"], cfg["personalWord"], t["labels"], t["subject"])
            if kt["keep"]:
                keep_ids.add(t["id"])
        adds = [a for a in _bf.markOrdered(pp["adds"], ordered)
                if a["thread_ids"] in keep_ids]
        added = {a["id"] for a in adds}
        plan["links_add"] = adds
        plan["thread_adds"] = [x for x in pp["threadAdds"] if x["tid"] in keep_ids
                               and x["tid"] not in str((tx.get("Links", x["id"]) or {}).get("thread_ids") or "").split(",")]
        for r in links:                                     # cards still open whose link your order mail names
            if r["status"] in ("open", "wishlist") and r["id"] in ordered["links"] and r["id"] not in added:
                plan["links_ordered"].append({"id": r["id"], "status": "ordered", "decided_at": now,
                                              "notes": ("ordered via email: " + ordered["links"][r["id"]])[:500]})
        rel_rows = tx.rows("Releases")
        known = {r["key"] for r in rel_rows}
        fresh = []
        for a in adds:                                       # one "promo" Releases row per release, never over an existing row
            sub = _ro.parseSubject(a["subject"])
            if not sub["title"] or _ro._NOT_RELEASE.search(a["subject"] or ""):
                continue
            key = _ro.releaseKey(sub["artist"], sub["title"])
            if key in known:
                continue
            known.add(key)
            fresh.append({"key": key, "status": "promo", "artist": sub["artist"], "title": sub["title"], "catno": a["catno"],
                          "genres": a["genres"], "priority": a["priority"], "promo_date": str(a["received"])[:10],
                          "promo_link": GMAIL_LINK + a["thread_ids"]})
        plan["releases"] = fresh
        existing, rowkey = [], {}
        for i, r in enumerate(rel_rows + fresh):
            values = [r.get(c) or "" for c in _ro.COLS]
            existing.append({"row": i + 2, "values": values})
            rowkey[i + 2] = values[0]
        mails = [{"id": m["id"], "subject": m["subject"], "body": m["body"], "date": m["date"]} for m in order_mails]
        done = {m["id"]: 1 for m in mails if tx.processed(m["id"])}
        op = _ro.planOrders(existing, mails, done)
        for v in op["appends"]:
            row = dict(zip(_ro.COLS, v))
            for c in ("artist", "title"):                    # asText's apostrophe protects spreadsheet cells; a database does not need it
                if str(row[c]).startswith("'"):
                    row[c] = row[c][1:]
            plan["order_appends"].append(row)
        for u in op["updates"]:
            plan["order_updates"].append({"key": rowkey[u["row"]], _ro.COLS[u["col"] - 1]: u["value"]})
        plan["processed"] = [(i, op["kind"].get(i, "order")) for i in op["processed"]]
        # Log a promo mail only when its thread was READ and KEPT: a thread that failed to read, or that the taste filter
        # rejected, must stay visible to the next rescan (a later label or a retry can still turn it into a card).
        seen = {m["id"] for t in threads if t["id"] in keep_ids for m in t["messages"]}
        plan["processed"] += [(i, "promo") for i in handled_promo_ids if i in seen and not tx.processed(i)
                              and i not in {p[0] for p in plan["processed"]}]
        return plan

    @staticmethod
    def _counts(plan):
        return {"new_cards": len(plan["links_add"]), "cards_ordered": len(plan["links_ordered"])
                + sum(1 for a in plan["links_add"] if a["status"] == "ordered"),
                "thread_links": len(plan["thread_adds"]), "promo_releases": len(plan["releases"]),
                "orders_new": len(plan["order_appends"]), "orders_moved": sum(1 for u in plan["order_updates"] if "status" in u),
                "logged": len(plan["processed"])}

    def _apply(self, tx, plan):
        today = self._now_iso()[:10]
        for r in plan["links_add"]:
            tx.upsert("Links", r)
        for x in plan["thread_adds"]:
            cur = tx.get("Links", x["id"])
            tids = [t for t in str(cur["thread_ids"] or "").split(",") if t]
            if x["tid"] not in tids:
                tx.upsert("Links", {"id": x["id"], "thread_ids": ",".join(tids + [x["tid"]])})
        for r in plan["links_ordered"]:
            tx.upsert("Links", r)
        for r in plan["releases"] + plan["order_appends"] + plan["order_updates"]:
            tx.upsert_release(r)
        for mid, kind in plan["processed"]:
            tx.mark_processed(mid, kind, today)

    # ------------------------------------------------------------ incremental sync
    def sync_incremental(self, dry_run=True):
        """New mail since the saved position -> the store. dry_run (default) writes nothing and returns the plan.
        -> {"status": ok | not_configured | resync_needed | busy | error, "message", "dry_run", "counts", "planned", "backup"}"""
        if not self._lock.acquire(blocking=False):
            return {"status": "busy", "message": "A sync or queue run is already going.", "dry_run": dry_run}
        try:
            with self._run():
                return self._sync(dry_run)
        finally:
            self._lock.release()

    def _sync(self, dry_run):
        out = {"status": "ok", "message": "", "dry_run": dry_run, "counts": {}, "planned": {}, "backup": None}
        cfg, prefix, state = self._config()
        mail_shops = [s for s in cfg["shops"] if s["order"] == "mail"]
        with self._rules(prefix):
            zg = _bf.zg_label()
            promo_q = order_q = ""
            if cfg["shops"]:                                # with a label scheme: the staging label; without one: the shops' addresses only
                promo_q = ("(" + " OR ".join("from:" + s["email"] for s in cfg["shops"]) + ")" + (" label:" + zg.replace("/", "-") if zg else "")
                           + " -subject:totale")
            if mail_shops:
                order_q = "in:sent (" + " OR ".join("to:" + s["email"] for s in mail_shops) + ")"
            if not promo_q and not order_q:
                out["status"] = "not_configured"
                out["message"] = "Nothing to sync: add at least one shop in Shop settings."
                return out
            new_state = json.loads(json.dumps({"promos": state.get("promos") or {}, "orders": state.get("orders") or {}}))
            fetched = {}
            try:
                folder = self.mail.resolve_folder(None)
                for stream, q, days in (("promos", promo_q, PROMO_LOOKBACK_DAYS), ("orders", order_q, ORDERS_LOOKBACK_DAYS)):
                    if not q:
                        continue
                    first = folder not in new_state[stream]
                    res = self.mail.new_uids(new_state[stream], None, q + (f" newer_than:{days}d" if first else ""))
                    if res.resync_needed:
                        out["status"] = "resync_needed"
                        out["message"] = (f"Gmail renumbered the mail in '{res.folder}' (UIDVALIDITY changed), so the saved position "
                                          "is meaningless. NOTHING was read or changed. Run reset_sync_state(dry_run=False): the "
                                          f"next sync re-reads the last {PROMO_LOOKBACK_DAYS} days and skips what is already logged.")
                        return out
                    fetched[stream] = res
                promo_groups, skipped, handled = [], 0, []
                threads = []
                res = fetched.get("promos")
                promo_uids = list(res.uids) if res else []
                if promo_q and res:
                    # Rescan: a promo labelled AFTER it arrived has a uid below the saved position, so the position never
                    # sees it. Like the Apps Script, look at the last 21 days every run (a stateless search, the position
                    # is untouched). Mail already logged is dropped after its HEADER is fetched, so a repeat costs one search plus the headers
                    # of 21 days (the thread text is not read again). That header fetch is what grows with shop volume.
                    again = self.mail.new_uids({}, None, promo_q + f" newer_than:{PROMO_LOOKBACK_DAYS}d")
                    promo_uids = sorted(set(promo_uids) | set(again.uids))
                if promo_uids:
                    heads = self.mail.fetch_headers(promo_uids)
                    with self.store._reader() as tx:           # mail already logged is not read again (the rescan sees 21 days every run)
                        heads = [h for h in heads if not tx.processed(_mid(h))]
                    handled = [_mid(h) for h in heads if _ro.shopFor(cfg["shops"], h.from_)]
                    threads, skipped = self._read_threads(self._group(heads))
                sent = []
                res_o = fetched.get("orders")
                if res_o and res_o.uids:
                    heads = self.mail.fetch_headers(res_o.uids)
                    sent = self._sent_mails(self._group(heads), mail_shops, cfg["shops"])
            except FATAL as e:
                out["status"], out["message"] = "error", f"{type(e).__name__}: {e}"
                return out
            except _imap.MailError as e:
                out["status"], out["message"] = "error", f"Mail read failed: {e}"
                return out
            for stream, res in fetched.items():
                _imap.commit(new_state[stream], res)
            order_mails = self._order_dicts(sent)
            ordered = self._ordered_sets(order_mails)
            changed = new_state != {"promos": state.get("promos") or {}, "orders": state.get("orders") or {}}
            if skipped:
                out["message"] = f"{skipped} thread(s) could not be read and were skipped. "
            if dry_run:
                with self.store._reader() as tx:
                    plan = self._plan(tx, cfg, threads, order_mails, ordered, handled)
                out["planned"], out["counts"] = plan, self._counts(plan)
                out["counts"]["position_moves"] = changed
                out["message"] += "Dry run: nothing was written."
                return out
            if not changed:                                  # the position did not move: write only if the rescan found something
                with self.store._reader() as tx:
                    quiet = not any(self._counts(self._plan(tx, cfg, threads, order_mails, ordered, handled)).values())
                if quiet:
                    out["message"] += "No new mail."
                    return out
            try:
                out["backup"] = self._backup_once()
                with self.store.transaction() as tx:
                    plan = self._plan(tx, cfg, threads, order_mails, ordered, handled)
                    self._apply(tx, plan)
                    tx.set_setting(STATE_KEY, json.dumps(new_state))     # the position moves only with its data
            except (sqlite3.Error, ValueError, KeyError, OSError, RuntimeError) as e:
                log.exception("sync: store write failed, position not moved")
                out["status"], out["message"] = "error", f"The store write failed, nothing was saved and the position did not move ({type(e).__name__})."
                return out
            out["planned"], out["counts"] = plan, self._counts(plan)
            out["message"] += "Saved."
            return out

    def reset_sync_state(self, dry_run=True):
        """Forget the saved positions (after a resync_needed). The next sync re-reads only the first-run lookback window,
        and _processed / existing cards keep that harmless."""
        with self._run():
            state = self._config()[2]
            if dry_run:
                return {"dry_run": True, "would_forget": sorted(k for k in state if state[k])}
            self._backup_once()
            self.store.set_setting(STATE_KEY, "{}")
            return {"dry_run": False, "forgot": sorted(k for k in state if state[k]), "backup": self._backup}

    # ------------------------------------------------------------ the "Load one more month" hooks (api._MailHooks)
    def _bf_threads(self, query, start, size):
        """Page of threads (newest first) matching a search: [(thrid, [headers])]. Read-only."""
        try:
            uids = self.mail.search_raw(query)
            heads = self.mail.fetch_headers(uids) if uids else []
        except _imap.MailError as e:
            raise _api.MailError(f"Email access failed: {e}") from None
        return self._group(heads)[start:start + size]

    def _bf_ordered(self, cfg, win):
        q = _bf.ordersQuery(cfg["shops"], {"from": win["from"], "to": _bf.addDays(win["to"], ORDERED_DAYS)})
        if not q:
            return {"threads": {}, "links": {}}
        mail_shops = [s for s in cfg["shops"] if s["order"] == "mail"]
        groups = self._bf_threads(q, 0, 300)
        return self._ordered_sets(self._order_dicts(self._sent_mails(groups, mail_shops, cfg["shops"])))

    def backfill_preview(self, win, cfg):
        """What the next month would do. Writes nothing (store or Gmail)."""
        prefix = self.store.get_setting(PREFIX_KEY) or ""
        out = {"promoThreads": 0, "newCards": 0, "alreadyOrdered": 0, "ordersToLog": 0, "ordersUpdates": 0, "capped": False}
        with self._rules(prefix):
            pq = _bf.promoQuery(cfg["shops"], win, sender_only=not _bf.zg_label()) if cfg["shops"] else ""
            if pq:
                groups = self._bf_threads(pq, 0, PREVIEW_PROMOS)
                out["promoThreads"] = len(groups)
                out["capped"] = len(groups) >= PREVIEW_PROMOS
                threads, _ = self._wrap(lambda: self._read_threads(groups))
                with self.store._reader() as tx:
                    have = {r["id"]: True for r in tx.rows("Links")}
                plan = _bf.planPromos(have, threads, cfg["shops"], {"nonGenre": [], "personalWord": cfg["personalWord"], "senderOnly": not _bf.zg_label()})
                out["newCards"] = len(plan["adds"])
                marked = _bf.markOrdered(plan["adds"], self._wrap(lambda: self._bf_ordered(cfg, win)))
                out["alreadyOrdered"] = sum(1 for r in marked if r["status"] == "ordered")
            oq = _bf.ordersQuery(cfg["shops"], win)
            if oq:
                mail_shops = [s for s in cfg["shops"] if s["order"] == "mail"]
                groups = self._bf_threads(oq, 0, PREVIEW_ORDERS)
                out["capped"] = out["capped"] or len(groups) >= PREVIEW_ORDERS
                mails = self._wrap(lambda: self._order_dicts(self._sent_mails(groups, mail_shops, cfg["shops"])))
                with self.store._reader() as tx:
                    plan = self._plan(tx, cfg, [], mails, {"threads": {}, "links": {}})
                out["ordersToLog"] = len(plan["order_appends"])
                out["ordersUpdates"] = len(plan["order_updates"])
        return out

    @staticmethod
    def _wrap(fn):
        try:
            return fn()
        except _imap.MailError as e:
            raise _api.MailError(f"Email access failed: {e}") from None

    def backfill_page(self, phase, win, start, size, extra, cfg, dry_run=False):
        """One page of a month. dry_run=False HERE (unlike the other write methods): this is the hook Api.api_backfillStep calls
        with six arguments and expects it to write to the store (never to Gmail). dry_run=True plans only.
        -> {"threads": new positions read, "added": n, "logged": n, "skipped": n}"""
        if phase not in ("promos", "orders"):
            raise _api.ApiError(f"unknown phase {phase}")
        prefix = self.store.get_setting(PREFIX_KEY) or ""
        mail_shops = [s for s in cfg["shops"] if s["order"] == "mail"]
        with self._rules(prefix):
            if phase == "promos":
                q = _bf.promoQuery(cfg["shops"], win, sender_only=not _bf.zg_label()) if cfg["shops"] else ""
                if not q:
                    return {"threads": 0, "added": 0, "logged": 0, "skipped": 0}
                groups = self._bf_threads(q, start, size)
                threads, skipped = self._wrap(lambda: self._read_threads(groups))
                ordered = self._bf_ordered(cfg, win)
                n = max(0, len(groups) - extra)
                with self._backfill_tx(dry_run) as tx:
                    plan = self._plan(tx, cfg, threads, [], ordered)
                    if not dry_run:
                        plan["processed"] = []
                        self._apply(tx, plan)
                return {"threads": n, "added": len(plan["links_add"]), "logged": 0, "skipped": skipped}
            q = _bf.ordersQuery(cfg["shops"], win)
            if not q:
                return {"threads": 0, "added": 0, "logged": 0, "skipped": 0}
            groups = self._bf_threads(q, start, size)
            mails = self._wrap(lambda: self._order_dicts(self._sent_mails(groups, mail_shops, cfg["shops"])))
            with self._backfill_tx(dry_run) as tx:
                plan = self._plan(tx, cfg, [], mails, {"threads": {}, "links": {}})
                if not dry_run:
                    self._apply(tx, plan)
            return {"threads": max(0, len(groups) - extra), "added": 0,
                    "logged": len(plan["order_appends"]) + len(plan["order_updates"]), "skipped": 0}

    @contextlib.contextmanager
    def _backfill_tx(self, dry_run):
        if dry_run:
            with self.store._reader() as tx:
                yield tx
        else:
            with self.store.transaction() as tx:      # the Api took the store backup before the month's first write
                yield tx

    # ------------------------------------------------------------ the pending mail actions queue
    def drain_pending_mail_actions(self, dry_run=True, write_enabled=False):
        """Run the queue api.py fills. Dry run (default): reads Gmail to see what is true, returns the planned IMAP commands
        (client's dry_run methods), changes nothing. Real run only when dry_run=False AND write_enabled=True AND the client
        has write_enabled=True. An action leaves the queue only after it was done (or found already true); a failed one
        stays, with an error note and a retry count (setting pending_mail_actions_notes). NEVER sends mail."""
        if not self._lock.acquire(blocking=False):
            return {"status": "busy", "message": "A sync or queue run is already going.", "dry_run": dry_run}
        try:
            with self._run():
                return self._drain(dry_run, write_enabled)
        finally:
            self._lock.release()

    def _drain(self, dry_run, write_enabled):
        with self.store._reader() as tx:
            queue = _json(tx.get_setting(QUEUE_KEY), [])
            notes = _json(tx.get_setting(NOTES_KEY), {})
        real = (not dry_run) and bool(write_enabled) and bool(getattr(self.mail, "write_enabled", False))
        out = {"status": "ok", "dry_run": not real, "executed": real, "queued": len(queue), "done": 0, "failed": 0,
               "actions": [], "remaining": len(queue), "backup": None, "message": ""}
        if not dry_run and not real:
            out.update(status="blocked", message="Real run refused: it needs dry_run=False, write_enabled=True and a mail client "
                       "built with write_enabled=True. Nothing was changed.", executed=False)
            return out
        prefix = self.store.get_setting(PREFIX_KEY) or ""
        with self._rules(prefix):
            for action in list(queue):
                item = {"type": action.get("type") if isinstance(action, dict) else None, "status": "", "commands": [],
                        "error": "", "note": "", "retries": notes.get(_canon(action), {}).get("retries", 0)}
                out["actions"].append(item)
                try:
                    if not isinstance(action, dict):
                        raise _ActionError("not an action")
                    res = self._do_action(action, not real)
                    item["commands"], item["note"] = res["commands"], res.get("note", "")
                    item["status"] = "done" if real and res["done"] else ("blocked" if not res["done"] else "planned")
                    if not res["done"]:
                        raise _ActionError(res.get("note") or "not done")
                    if real:
                        self._ack(action, res.get("effects", []))
                        out["done"] += 1
                except _ActionError as e:
                    item["status"], item["error"] = ("blocked" if item["status"] == "blocked" else "failed"), str(e)
                    out["failed"] += 1
                    if real:
                        item["retries"] = self._note_failure(action, str(e))
                except FATAL as e:
                    item["status"], item["error"] = "failed", f"{type(e).__name__}: {e}"
                    out["failed"] += 1
                    out["status"], out["message"] = "stopped", "Stopped early: the mail server refused or throttled us. The rest stays queued."
                    if real:
                        item["retries"] = self._note_failure(action, item["error"])
                    break
                except (_imap.MailError, ValueError, KeyError) as e:
                    item["status"], item["error"] = "failed", f"{type(e).__name__}: {e}"
                    out["failed"] += 1
                    if real:
                        item["retries"] = self._note_failure(action, item["error"])
        out["backup"] = self._backup
        with self.store._reader() as tx:
            out["remaining"] = len(_json(tx.get_setting(QUEUE_KEY), []))
        return out

    def _ack(self, action, effects):
        """The action was done: drop it from the queue (and its note) and apply its store effects, in ONE transaction."""
        self._backup_once()
        with self.store.transaction() as tx:
            queue = _json(tx.get_setting(QUEUE_KEY), [])
            if action in queue:
                queue.remove(action)                       # first identical entry only
                tx.set_setting(QUEUE_KEY, json.dumps(queue))
            notes = _json(tx.get_setting(NOTES_KEY), {})
            if notes.pop(_canon(action), None) is not None:
                tx.set_setting(NOTES_KEY, json.dumps(notes))
            for fx in effects:
                fx(tx)

    def _note_failure(self, action, error):
        self._backup_once()
        with self.store.transaction() as tx:
            notes = _json(tx.get_setting(NOTES_KEY), {})
            cur = notes.get(_canon(action), {})
            notes[_canon(action)] = {"error": error[:300], "retries": int(cur.get("retries", 0)) + 1, "last": self._now_iso()}
            tx.set_setting(NOTES_KEY, json.dumps(notes))
            return notes[_canon(action)]["retries"]

    def _thread_msgs(self, thread_id):
        try:
            n = int(str(thread_id), 16)
        except ValueError:
            raise _ActionError(f"bad thread id {thread_id!r}") from None
        uids = self.mail.search_thread(n)
        if not uids:
            raise _ActionError("thread not found in Gmail")
        return self.mail.fetch_headers(uids)

    @staticmethod
    def _preview(fn, dry, *a, **kw):
        """Call a client write method; with a read-only client a dry run still answers (no command text available)."""
        try:
            return fn(*a, dry_run=dry, **kw)
        except _imap.WriteDisabledError:
            if dry:
                return f"(preview not available: the mail client is read-only) {fn.__name__}"
            raise

    def _do_action(self, a, dry):
        """-> {"done": bool, "commands": [...], "note": str, "effects": [fn(tx)]}. Reads Gmail always; writes only when not dry."""
        kind = a.get("type")
        if kind in ("archive_thread", "unarchive_thread", "remove_label", "add_label"):
            msgs = self._thread_msgs(a.get("thread_id"))
            if kind == "archive_thread":
                uids = [m.uid for m in msgs if "\\Inbox" in m.labels]
                what = "already out of the inbox"
                fn, args = self.mail.archive, ()
            elif kind == "unarchive_thread":
                uids = [m.uid for m in msgs if "\\Inbox" not in m.labels]
                what = "already in the inbox"
                fn, args = self.mail.add_label, ("\\Inbox",)
            else:
                label = a.get("label")
                if not label:
                    raise _ActionError("no label given")
                if kind == "remove_label":
                    uids = [m.uid for m in msgs if label in m.labels]
                    what = "label already absent"
                    fn, args = self.mail.remove_label, (label,)
                else:
                    uids = [m.uid for m in msgs if label not in m.labels]
                    what = "label already present"
                    fn, args = self.mail.add_label, (label,)
            effects = []
            if kind == "remove_label" and not uids:
                effects.append(self._clear_zg_flag(a["thread_id"]))     # absent already: nobody removed it, so no restore later
            if not uids:
                return {"done": True, "commands": [], "note": what, "effects": effects}
            cmd = self._preview(fn, dry, uids, *args)
            return {"done": True, "commands": [cmd], "effects": effects}
        if kind == "create_order_draft":
            return self._order_draft(a, dry)
        if kind == "delete_draft":
            return {"done": False, "commands": [], "note": "cannot delete a draft: the mail client has no delete command by design; "
                    "remove it by hand in Gmail (it stays queued until you clear it)"}
        raise _ActionError(f"unknown action type {kind!r}")

    @staticmethod
    def _clear_zg_flag(thread_id):
        def fx(tx):
            for r in tx.rows("Links"):
                if thread_id in str(r["thread_ids"] or "").split(",") and r["zg_removed"]:
                    tx.upsert("Links", {"id": r["id"], "zg_removed": ""}, clear_empty=True)
        return fx

    def _order_draft(self, a, dry):
        """A DRAFT reply "ordino + link" in the promo thread. a["send"] (SEND_ORDERS was on when queued) is reported, never obeyed."""
        with self.store._reader() as tx:
            row = tx.get("Links", a.get("link_id") or "")
        if row is None:
            raise _ActionError("unknown link")
        want = str(a.get("msg_id") or row["msg_id"] or "")
        orig = None
        for tid in [t for t in str(row["thread_ids"] or "").split(",") if t]:
            for m in self._thread_msgs(tid):
                if _mid(m) == want or (not want and orig is None):
                    orig = m
        if orig is None:
            raise _ActionError("the promo mail was not found in Gmail")
        orig = dataclasses.replace(orig, subject=a.get("subject") or orig.subject)
        body = "ordino\n" + str(a.get("url") or row["url"] or "")
        cmd = self._preview(self.mail.append_draft, dry, orig, body)
        note = "draft only: this tool never sends mail" + (" (sending was requested; it was NOT sent)" if a.get("send") else "")
        return {"done": True, "commands": [cmd if len(cmd) < 400 else cmd[:400] + "..."], "note": note}


# ---------------------------------------------------------------- scheduler helper

def run_once(engine, now=None, dry_run=True, write_enabled=False, every_minutes=30, force=False):
    """One scheduler tick for a later task to call from a thread: sync when due, then drain the queue.
    Dry runs record nothing, so they are "due" every time. -> {"ran": bool, "sync": ..., "drain": ...}"""
    now = now or engine.clock()
    if not force and not due(now, engine.last_run(), every_minutes):
        return {"ran": False, "reason": "not due yet", "sync": None, "drain": None}
    with engine._run():
        sync = engine.sync_incremental(dry_run=dry_run)
        drain = engine.drain_pending_mail_actions(dry_run=dry_run, write_enabled=write_enabled)
        if not dry_run and sync.get("status") in ("ok", "not_configured"):
            engine.store.set_setting(LAST_RUN_KEY, _api._iso(_parse_when(now)))
    return {"ran": True, "sync": sync, "drain": drain}
