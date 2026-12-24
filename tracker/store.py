"""SQLite store for the Ultrasuoni tracker inside the labClaudio Mac app.

The tables and their column order live in schema.json (the one description). Standard library only.

Rules the store enforces itself, so callers cannot forget them:
- Releases.status only moves FORWARD (promo < wishlist < ordered < shipped < arrived < paid < collected).
  A lower write is ignored and reported (result.ignored), never applied. The only way back is
  set_status(key, status, force=True), meant for the user's own actions.
- A Releases row with status 'removed' is never changed by an upsert ('skipped_removed').
- upsert_release(fill_empty_only=True) (the default) never overwrites a filled cell.
- A multi-row write is ONE transaction: raise inside `with store.transaction()` and everything is rolled back.
- A schema change may only ADD columns at the END of a table (or add tables). Anything else raises SchemaError.
  A backup is made automatically before any schema change.

Files are never deleted by this module. backup() only REPORTS the backups beyond `keep`; removing old ones is the
user's job (project rule: archive, never delete).
"""
import contextlib
import csv
import json
import os
import re
import sqlite3
import threading
import time
from pathlib import Path

SCHEMA_PATH = Path(__file__).with_name("schema.json")
ENV_DB = "LABCLAUDIO_TRACKER_DB"
BUSY_TIMEOUT_MS = 5000


class SchemaError(Exception):
    """schema.json and the database disagree in a way we refuse to fix (reorder, removal, newer db...)."""


class StorageLocationError(Exception):
    """The database would live in a synced or user-document folder (WAL files and iCloud do not mix)."""


class UpsertResult(str):
    """The action word ('inserted', 'updated', 'unchanged', 'skipped_removed', ...) plus details.

    .changed = columns written, .ignored = list of {"column", "wanted", "kept"} for writes that were refused."""

    def __new__(cls, action, changed=(), ignored=()):
        self = super().__new__(cls, action)
        self.changed = list(changed)
        self.ignored = list(ignored)
        return self


# ---------------------------------------------------------------- schema and location

def load_schema(path=None):
    with open(path or SCHEMA_PATH, encoding="utf-8") as f:
        schema = json.load(f)
    for name, spec in schema["tables"].items():
        cols = spec["columns"]
        if len(set(cols)) != len(cols):
            raise SchemaError(f"duplicate column in {name}")
        if spec["primary_key"] is not None and spec["primary_key"] not in cols:
            raise SchemaError(f"primary key of {name} is not a column")
    return schema


def _forbidden_roots():
    home = Path.home()
    names = ["Documents", "Desktop", "Dropbox", "OneDrive", "Library/Mobile Documents", "Library/CloudStorage"]
    roots = set()
    for h in {home, home.resolve()}:
        for n in names:
            roots.add(h / n)
            roots.add((h / n).resolve())
    return roots


def _folded(path):
    return tuple(part.casefold() for part in Path(path).parts)


def check_location(path):
    """Refuse paths under Documents/Desktop/iCloud/Dropbox/OneDrive. Returns the absolute path.

    macOS paths are case-insensitive, so everything is compared casefolded. The path is checked as written
    (~ expanded, relative to the current folder, '..' collapsed) AND with symlinks resolved."""
    p = Path(path).expanduser()
    p = p if p.is_absolute() else Path.cwd() / p
    roots = [(root, _folded(root)) for root in _forbidden_roots()]
    for cand in {Path(os.path.normpath(p)), p.resolve()}:
        parts = _folded(cand)
        if any(("mobile documents" in part or "icloud" in part) for part in parts):
            raise StorageLocationError(f"{p}: iCloud folders are not allowed for the tracker database")
        for root, rparts in roots:
            if parts[:len(rparts)] == rparts:
                raise StorageLocationError(f"{p}: the tracker database must not live under {root}")
    return p


def default_db_path():
    env = os.environ.get(ENV_DB)
    if env:
        return check_location(env)
    return check_location(Path.home() / "Library" / "Application Support" / "soundClaudio" / "tracker" / "tracker.db")


# ---------------------------------------------------------------- helpers

_STATES = {}
_STATES_GUARD = threading.Lock()


def _state_for(path):
    """(write lock, thread-local) shared by EVERY Store object on the same file (keyed by casefolded real path)."""
    key = os.path.realpath(path).casefold()
    with _STATES_GUARD:
        if key not in _STATES:
            _STATES[key] = (threading.RLock(), threading.local())
        return _STATES[key]


def _retry(fn, attempts=6, sleep=time.sleep):
    """Run fn(); on 'database is locked/busy' wait a little (50 ms doubling, max 0.5 s) and try again."""
    for i in range(attempts):
        try:
            return fn()
        except sqlite3.OperationalError as e:
            msg = str(e).lower()
            if ("locked" not in msg and "busy" not in msg) or i == attempts - 1:
                raise
            sleep(min(0.05 * 2 ** i, 0.5))


def _q(name):
    return '"' + name.replace('"', '""') + '"'


def _empty(v):
    return v is None or str(v).strip() == ""


def _now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _val(v):
    return v if v is None or isinstance(v, str) else str(v)


def _mkdir_private(d):
    d = Path(d)
    if not d.exists():
        d.mkdir(parents=True, exist_ok=True)
        os.chmod(d, 0o700)


_BACKUP_RE = re.compile(r"^tracker-(\d{8}_\d{6})(?:_(\d+))?(?:-([a-z]+))?\.db$")


# ---------------------------------------------------------------- Tx: all reads/writes on one connection

class Tx:
    """Operations on one connection. Obtain a write one with `with store.transaction() as tx:`."""

    def __init__(self, store, conn):
        self.store = store
        self.conn = conn
        self.schema = store.schema
        self._depth = 0
        order = self.schema.get("release_status_order", [])
        self._order = order
        self._valid_status = set(order) | set(self.schema.get("release_status_extra", []))

    # -- schema helpers
    def _spec(self, table):
        try:
            return self.schema["tables"][table]
        except KeyError:
            raise ValueError(f"unknown table {table!r}") from None

    def _clean(self, table, row, clear_empty=False):
        """Validate column names, turn values into text. None and '' (or blanks) mean "not given" and are dropped,
        so an empty cell in an import can never wipe a filled one; clear_empty=True keeps them as '' (explicit wipe)."""
        cols = self._spec(table)["columns"]
        bad = [c for c in row if c not in cols]
        if bad:
            raise ValueError(f"{table}: unknown column(s) {bad}")
        out = {}
        for c, v in row.items():
            if v is None:
                continue
            v = _val(v)
            if _empty(v):
                if not clear_empty:
                    continue
                v = ""
            out[c] = v
        return out

    def _pk_value(self, table, vals):
        pk = self._spec(table)["primary_key"]
        if pk is None:
            raise ValueError(f"{table} has no primary key")
        v = vals.get(pk)
        if _empty(v):
            raise ValueError(f"{table}: row has no {pk!r}")
        return v

    def _select(self, table, key):
        spec = self._spec(table)
        cols = spec["columns"]
        r = self.conn.execute(f"SELECT {', '.join(_q(c) for c in cols)} FROM {_q(table)} WHERE {_q(spec['primary_key'])} = ?",
                              (key,)).fetchone()
        return None if r is None else dict(zip(cols, tuple(r)))

    def _insert(self, table, vals):
        cols = list(vals)
        self.conn.execute(f"INSERT INTO {_q(table)} ({', '.join(_q(c) for c in cols)}) VALUES ({', '.join('?' * len(cols))})",
                          [vals[c] for c in cols])

    def _update(self, table, key, changes):
        spec = self._spec(table)
        sets = ", ".join(f"{_q(c)} = ?" for c in changes)
        self.conn.execute(f"UPDATE {_q(table)} SET {sets} WHERE {_q(spec['primary_key'])} = ?", [*changes.values(), key])

    # -- reads
    def get(self, table, key):
        if self._spec(table)["primary_key"] is None:
            raise ValueError(f"{table} has no primary key; use rows()")
        return self._select(table, key)

    def rows(self, table, where=None):
        cols = self._spec(table)["columns"]
        sql, args = f"SELECT {', '.join(_q(c) for c in cols)} FROM {_q(table)}", []
        if where:
            bad = [c for c in where if c not in cols]
            if bad:
                raise ValueError(f"{table}: unknown column(s) {bad}")
            parts = []
            for c, v in where.items():
                if v is None:
                    parts.append(f"{_q(c)} IS NULL")
                else:
                    parts.append(f"{_q(c)} = ?")
                    args.append(_val(v))
            sql += " WHERE " + " AND ".join(parts)
        sql += " ORDER BY rowid"
        return [dict(zip(cols, tuple(r))) for r in self.conn.execute(sql, args)]

    def get_setting(self, key, default=None):
        r = self.conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return default if r is None else r[0]

    def processed(self, message_id):
        return self.conn.execute("SELECT 1 FROM _processed WHERE message_id = ?", (message_id,)).fetchone() is not None

    def pending_jobs(self, kind=None):
        where = {"status": "pending"}
        if kind is not None:
            where["kind"] = kind
        return sorted(self.rows("_jobs", where), key=lambda j: (j["from"] or "", j["id"]))

    # -- generic upsert
    def upsert(self, table, row, fill_empty_only=None, clear_empty=False):
        """Insert, or update the given columns of the row with the same primary key.

        fill_empty_only=None means the table's default: True for Releases, False elsewhere.
        '' / None cells are "not given" (never wipe a filled cell) unless clear_empty=True.
        Releases always goes through upsert_release, so its rules cannot be bypassed here."""
        if table == "Releases":
            return self.upsert_release(row, True if fill_empty_only is None else fill_empty_only, clear_empty)
        vals = self._clean(table, row, clear_empty)
        pk = self._spec(table)["primary_key"]
        if pk is None:
            self._insert(table, vals)
            return UpsertResult("inserted", vals)
        key = self._pk_value(table, vals)
        cur = self._select(table, key)
        if cur is None:
            self._insert(table, vals)
            return UpsertResult("inserted", vals)
        changes = self._diff(cur, vals, pk, bool(fill_empty_only))
        if not changes:
            return UpsertResult("unchanged")
        self._update(table, key, changes)
        return UpsertResult("updated", changes)

    @staticmethod
    def _diff(cur, vals, pk, fill_empty_only, skip=()):
        changes = {}
        for c, v in vals.items():
            if c == pk or c in skip:
                continue
            if fill_empty_only and not _empty(cur[c]):
                continue
            if _empty(cur[c]) and _empty(v) or cur[c] == v:
                continue
            changes[c] = v
        return changes

    def upsert_many(self, table, rows, fill_empty_only=None, clear_empty=False):
        return [self.upsert(table, r, fill_empty_only, clear_empty) for r in rows]

    # -- Releases rules
    def _rank(self, status):
        return self._order.index(status) if status in self._order else -1

    def _norm_status(self, status):
        """'Ordered ' -> 'ordered'. A truly unknown word raises ValueError."""
        s = str(status).strip().lower()
        if s not in self._valid_status:
            raise ValueError(f"unknown status {status!r}")
        return s

    def _status_refusal(self, current, want):
        """None when want may replace current; else the reason word. Never a backward or sideways step."""
        if want == "removed":
            return "ignored_not_forward"  # only set_status(force=True) can remove
        if not _empty(current) and current not in self._order:
            return "ignored_unknown_status"  # a status we do not know (e.g. 'Arrived'): leave the row alone
        if self._rank(want) < self._rank(current):
            return "ignored_lower"
        return None

    def upsert_release(self, row, fill_empty_only=True, clear_empty=False):
        vals = self._clean("Releases", row, clear_empty)
        key = self._pk_value("Releases", vals)
        if _empty(vals.get("status")):
            vals.pop("status", None)  # a blank status never clears or sets anything
        else:
            vals["status"] = self._norm_status(vals["status"])
        want = vals.get("status")
        cur = self._select("Releases", key)
        if cur is None:
            self._insert("Releases", vals)
            return UpsertResult("inserted", vals)
        if cur["status"] == "removed":
            return UpsertResult("skipped_removed")
        ignored = []
        changes = self._diff(cur, vals, "key", fill_empty_only, skip=("status",))
        if want is not None and want != cur["status"]:
            why = self._status_refusal(cur["status"], want)
            if why:
                ignored.append({"column": "status", "wanted": want, "kept": cur["status"], "reason": why})
            else:
                changes["status"] = want
        if changes:
            self._update("Releases", key, changes)
        return UpsertResult("updated" if changes else "unchanged", changes, ignored)

    def set_status(self, key, status, force=False):
        """Forward-only unless force=True (the user's own action, can also set/clear 'removed')."""
        status = self._norm_status(status)
        cur = self._select("Releases", key)
        if cur is None:
            raise KeyError(key)
        if force:
            if cur["status"] == status:
                return UpsertResult("unchanged")
            self._update("Releases", key, {"status": status})
            return UpsertResult("updated", ["status"])
        if cur["status"] == "removed":
            return UpsertResult("skipped_removed")
        if cur["status"] == status:
            return UpsertResult("unchanged")
        why = self._status_refusal(cur["status"], status)
        if why:
            return UpsertResult(why, ignored=[{"column": "status", "wanted": status, "kept": cur["status"], "reason": why}])
        self._update("Releases", key, {"status": status})
        return UpsertResult("updated", ["status"])

    # -- settings, meta, processed, jobs
    def _kv_set(self, table, key, value):
        self.conn.execute(f"INSERT INTO {_q(table)} (key, value) VALUES (?, ?) "
                          "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, _val(value)))

    def set_setting(self, key, value):
        self._kv_set("settings", key, value)

    def set_meta(self, key, value):
        self._kv_set("meta", key, value)

    def get_meta(self, key, default=None):
        r = self.conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return default if r is None else r[0]

    def mark_processed(self, message_id, type, processed_at=None):
        """True when newly marked, False when it was already there (the first record is kept)."""
        if _empty(message_id):
            raise ValueError("message_id is empty")
        cur = self.conn.execute("INSERT OR IGNORE INTO _processed (message_id, type, processed_at) VALUES (?, ?, ?)",
                                (message_id, type, processed_at or _now()))
        return cur.rowcount == 1

    def add_job(self, job_id, kind, date_from, date_to, notes=""):
        """True when added, False when a job with this id already exists (a second press never adds a second row)."""
        if _empty(job_id):
            raise ValueError("job id is empty")
        cur = self.conn.execute('INSERT OR IGNORE INTO _jobs (id, kind, "from", "to", status, created_at, done_at, notes) '
                                "VALUES (?, ?, ?, ?, 'pending', ?, NULL, ?)",
                                (job_id, kind, date_from, date_to, _now(), notes))
        return cur.rowcount == 1

    def finish_job(self, job_id, notes=None):
        changes = {"status": "done", "done_at": _now()}
        if notes is not None:
            changes["notes"] = notes
        if self._select("_jobs", job_id) is None:
            raise KeyError(job_id)
        self._update("_jobs", job_id, changes)


# ---------------------------------------------------------------- Store

class Store:
    def __init__(self, path=None, schema_path=None):
        self.path = check_location(path) if path is not None else default_db_path()
        self.schema = load_schema(schema_path)
        self._lock, self._local = _state_for(self.path)  # one write lock per db FILE, shared by all Store objects
        _mkdir_private(self.path.parent)
        self._ensure_schema()

    # -- connections
    def _connect(self):
        conn = sqlite3.connect(self.path, timeout=BUSY_TIMEOUT_MS / 1000, isolation_level=None)
        conn.execute(f"PRAGMA busy_timeout={BUSY_TIMEOUT_MS}")
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    @contextlib.contextmanager
    def transaction(self):
        """All writes inside commit together; an exception rolls all of them back.
        Nested use in the same thread joins the outer transaction (with a savepoint for the inner part)."""
        outer = getattr(self._local, "tx", None)
        if outer is not None:
            sp = f"sp{outer._depth}"
            outer._depth += 1
            outer.conn.execute(f"SAVEPOINT {sp}")
            try:
                yield outer
            except BaseException:
                outer.conn.execute(f"ROLLBACK TO {sp}")
                outer.conn.execute(f"RELEASE {sp}")
                raise
            else:
                outer.conn.execute(f"RELEASE {sp}")
            finally:
                outer._depth -= 1
            return
        with self._lock:
            conn = self._connect()
            try:
                _retry(lambda: conn.execute("BEGIN IMMEDIATE"))
                tx = Tx(self, conn)
                self._local.tx = tx
                try:
                    yield tx
                except BaseException:
                    if conn.in_transaction:
                        conn.execute("ROLLBACK")
                    raise
                else:
                    conn.execute("COMMIT")
            finally:
                self._local.tx = None
                conn.close()

    @contextlib.contextmanager
    def _reader(self):
        tx = getattr(self._local, "tx", None)  # inside our own transaction we must see our own writes
        if tx is not None:
            yield tx
            return
        conn = self._connect()
        try:
            yield Tx(self, conn)
        finally:
            conn.close()

    # -- schema / migration
    def _plan(self, conn):
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")}
        create, add = [], []
        for name, spec in self.schema["tables"].items():
            if name not in tables:
                create.append(name)
                continue
            info = sorted(conn.execute(f"PRAGMA table_info({_q(name)})").fetchall(), key=lambda r: r[0])
            have, want = [r[1] for r in info], spec["columns"]
            if len(have) > len(want) or have != want[:len(have)]:
                raise SchemaError(f"{name}: columns in the database {have} are not a prefix of schema.json {want}; "
                                  "columns may only be added at the end, never reordered or removed")
            have_pk = [r[1] for r in info if r[5]]
            if have_pk != ([spec["primary_key"]] if spec["primary_key"] else []):
                raise SchemaError(f"{name}: primary key differs from schema.json")
            add += [(name, c) for c in want[len(have):]]
        if "meta" in tables:
            r = conn.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
            if r is not None and str(r[0]).isdigit() and int(r[0]) > int(self.schema["version"]):
                raise SchemaError(f"database schema_version {r[0]} is newer than this code ({self.schema['version']})")
        return tables, create, add

    def _ensure_schema(self):
        with self._lock:
            conn = self._connect()
            try:
                _retry(lambda: conn.execute("PRAGMA journal_mode=WAL"))
                tables, create, add = self._plan(conn)
                if (create or add) and tables:  # an existing db is about to change: back it up first
                    self.backup_before_migration()
                _retry(lambda: conn.execute("BEGIN IMMEDIATE"))
                try:
                    _, create, add = self._plan(conn)  # again, now that we hold the write lock
                    for name in create:
                        spec = self.schema["tables"][name]
                        defs = [f"{_q(c)} TEXT" + (" NOT NULL PRIMARY KEY" if c == spec["primary_key"] else "")
                                for c in spec["columns"]]
                        conn.execute(f"CREATE TABLE IF NOT EXISTS {_q(name)} ({', '.join(defs)})")
                    for name, col in add:
                        conn.execute(f"ALTER TABLE {_q(name)} ADD COLUMN {_q(col)} TEXT")
                    for table, idxs in self.schema.get("indexes", {}).items():     # e.g. the unique Totali.message_id key
                        for ix in idxs:
                            cols = ", ".join(_q(c) for c in ix["columns"])
                            where = f" WHERE {ix['where']}" if ix.get("where") else ""
                            conn.execute(f"CREATE {'UNIQUE ' if ix.get('unique') else ''}INDEX IF NOT EXISTS {_q(ix['name'])} "
                                         f"ON {_q(table)} ({cols}){where}")
                    conn.execute("INSERT INTO meta (key, value) VALUES ('schema_version', ?) "
                                 "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (str(self.schema["version"]),))
                    conn.execute("COMMIT")
                except BaseException:
                    if conn.in_transaction:
                        conn.execute("ROLLBACK")
                    raise
            finally:
                conn.close()

    # -- backup (never deletes, never moves)
    def backup(self, dir=None, keep=14, _tag=""):
        """Copy the database with VACUUM INTO to <dir or <db folder>/backups>/tracker-YYYYmmdd_HHMMSS.db.

        Returns {"path": new file, "exceeding": [older backups beyond the newest `keep`, oldest first]}.
        Automatic pre-migration copies (-premigration) are not counted and never listed.
        NOTHING is deleted or moved: removing the exceeding files is the user's job (project rule: archive, never
        delete)."""
        target = Path(dir).expanduser() if dir else self.path.parent / "backups"
        _mkdir_private(target)
        stamp = time.strftime("%Y%m%d_%H%M%S")
        dest, n = target / f"tracker-{stamp}{_tag}.db", 0
        while dest.exists():
            n += 1
            dest = target / f"tracker-{stamp}_{n}{_tag}.db"
        tmp = dest.with_name(dest.name + ".tmp")
        conn = self._connect()
        try:
            conn.execute("VACUUM INTO ?", (str(tmp),))
        finally:
            conn.close()
        os.replace(tmp, dest)
        found = []
        for p in target.iterdir():
            m = _BACKUP_RE.match(p.name)
            if m and m.group(3) != "premigration":  # pre-migration safety copies never count toward `keep`
                found.append(((m.group(1), int(m.group(2) or 0)), p))
        found.sort()
        over = [str(p) for _, p in found[:max(0, len(found) - keep)]]
        return {"path": str(dest), "exceeding": over}

    def backup_before_migration(self):
        return self.backup(keep=10 ** 9, _tag="-premigration")

    # -- writes
    def upsert(self, table, row, fill_empty_only=None, clear_empty=False):
        with self.transaction() as tx:
            return tx.upsert(table, row, fill_empty_only, clear_empty)

    def upsert_many(self, table, rows, fill_empty_only=None, clear_empty=False):
        with self.transaction() as tx:
            return tx.upsert_many(table, rows, fill_empty_only, clear_empty)

    def upsert_release(self, row, fill_empty_only=True, clear_empty=False):
        with self.transaction() as tx:
            return tx.upsert_release(row, fill_empty_only, clear_empty)

    def set_status(self, key, status, force=False):
        with self.transaction() as tx:
            return tx.set_status(key, status, force)

    def set_setting(self, key, value):
        with self.transaction() as tx:
            tx.set_setting(key, value)

    def set_meta(self, key, value):
        with self.transaction() as tx:
            tx.set_meta(key, value)

    def mark_processed(self, message_id, type, processed_at=None):
        with self.transaction() as tx:
            return tx.mark_processed(message_id, type, processed_at)

    def add_job(self, job_id, kind, date_from, date_to, notes=""):
        with self.transaction() as tx:
            return tx.add_job(job_id, kind, date_from, date_to, notes)

    def finish_job(self, job_id, notes=None):
        with self.transaction() as tx:
            tx.finish_job(job_id, notes)

    # -- reads
    def get(self, table, key):
        with self._reader() as r:
            return r.get(table, key)

    def rows(self, table, where=None):
        with self._reader() as r:
            return r.rows(table, where)

    def get_setting(self, key, default=None):
        with self._reader() as r:
            return r.get_setting(key, default)

    def processed(self, message_id):
        with self._reader() as r:
            return r.processed(message_id)

    def pending_jobs(self, kind=None):
        with self._reader() as r:
            return r.pending_jobs(kind)

    def integrity_check(self):
        """{"ok": bool, "messages": [problems]}; messages is empty when everything is fine."""
        with self._reader() as r:
            msgs = [row[0] for row in r.conn.execute("PRAGMA integrity_check") if row[0] != "ok"]
            msgs += [f"foreign key problem: {tuple(row)}" for row in r.conn.execute("PRAGMA foreign_key_check")]
        return {"ok": not msgs, "messages": msgs}

    @staticmethod
    def _csv_cell(v, escape):
        if v is None:
            return ""
        return "'" + v if escape and v and v[0] in "=+-@" else v

    def export_csv(self, table, path, escape_formulas=False):
        """Write every row to a CSV (headers in schema order, UTF-8) via a .tmp file and an atomic rename.

        escape_formulas=True puts a ' in front of cells that start with = + - @ so a spreadsheet will not run them
        as formulas (off by default: the file then round-trips exactly)."""
        path = Path(path).expanduser()
        with self._reader() as r:
            cols = r._spec(table)["columns"]
            data = r.rows(table)
        tmp = path.with_name(path.name + ".tmp")
        try:
            with open(tmp, "w", newline="", encoding="utf-8") as f:
                w = csv.writer(f)
                w.writerow(cols)
                for row in data:
                    w.writerow([self._csv_cell(row[c], escape_formulas) for c in cols])
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, path)
        except BaseException:
            with contextlib.suppress(FileNotFoundError):
                tmp.unlink()  # our own half-written temp file only
            raise
        return path
