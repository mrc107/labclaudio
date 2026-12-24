"""Load the CSVs exported from the Ultrasuoni Google Sheet into the tracker SQLite store.

    python -m tracker.importer --csv-dir DIR --db PATH            # DRY RUN (default): report only
    python -m tracker.importer --csv-dir DIR --db PATH --apply    # backup, then ONE transaction

What it does
- Reads Releases, Links, Totali, Arrivals, Lists and _processed (by column NAME, so the Sheet's column order does not
  matter). Other CSVs (Review...) are only listed as "not imported".
- Date columns are normalised to ISO yyyy-mm-dd: Google serial numbers (46367 -> 2026-..), DD/MM/YYYY, ISO kept.
  Anything else is kept as written and counted as "unparsed". Prices stay text. Empty cells mean "not given".
- Validation (rejected rows are listed with their line number, never their content): blank key, duplicate key inside
  the CSV, unknown Releases status, wrong number of cells. --apply refuses while there are rejected rows, unless
  --skip-rejected is given.
- Keys: Releases.key, Links.id, _processed.message_id, Totali.message_id (when filled; unique index
  ux_totali_message_id). Arrivals, Lists and Totali rows without a message_id have no natural key: a row is skipped
  when an IDENTICAL row (content hash of all columns, blank == empty) already exists, so a second run adds nothing.
- Into an EMPTY db the CSV is the truth (fill_empty_only=False). Into a db that already has rows nothing filled is
  overwritten (fill_empty_only=True); the store itself never lowers a Releases status and never touches 'removed'.
- The dry run opens the real db read-only, copies it to a temp folder and runs the SAME code on the copy, so its
  numbers are exactly what --apply would do. Nothing is created or changed next to the real db.
- Never prints cell contents: only counts, column names, line numbers and reasons.
- Refuses a db under Documents/Desktop/iCloud (store.check_location) and refuses --apply on the default app db
  unless --i-know-this-is-the-real-db is given.

Standard library only.
"""
import argparse
import csv
import hashlib
import json
import os
import re
import shutil
import sqlite3
import sys
import tempfile
from collections import Counter
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import quote

from . import store as st

TABLES = ["Releases", "Links", "Totali", "Arrivals", "Lists", "_processed"]
DATE_COLUMNS = {
    "Releases": ["release_date", "promo_date", "order_date", "arrived_date"],
    "Links": ["received", "resolved_at", "decided_at"],
    "Totali": ["date"],
    "Arrivals": ["date"],
    "Lists": ["date"],
    "_processed": ["processed_at"],
}
LINK_STATUSES = {"open", "skipped", "ordered", "wishlist"}
SHEET_EPOCH = date(1899, 12, 30)
_SERIAL = re.compile(r"^(\d{5})(\.\d+)?$")
_DMY = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{4})$")
_ISO = re.compile(r"^(\d{4})-(\d{2})-(\d{2})(?:[T ].*)?$")


class ImportRefused(Exception):
    """The importer will not run (bad folder, rejected rows, real db without the explicit flag...)."""


# ---------------------------------------------------------------- dates

def normalise_date(v):
    """(value, kind). kind: empty | iso | serial | dmy | other. Unrecognised text is returned unchanged."""
    if v is None or str(v).strip() == "":
        return v, "empty"
    s = str(v).strip()
    try:
        m = _ISO.match(s)
        if m:
            date(int(m[1]), int(m[2]), int(m[3]))
            return s, "iso"
        m = _SERIAL.match(s)
        if m and 20000 <= int(m[1]) <= 80000:
            return (SHEET_EPOCH + timedelta(days=int(m[1]))).isoformat(), "serial"
        m = _DMY.match(s)
        if m:
            return date(int(m[3]), int(m[2]), int(m[1])).isoformat(), "dmy"
    except ValueError:
        pass
    return v, "other"


# ---------------------------------------------------------------- reading and validating

def _blank(v):
    return v is None or str(v).strip() == ""


def _new_info(file_state):
    return {"file": file_state, "read": 0, "insert": 0, "update": 0, "unchanged": 0, "rejected": [],
            "missing_columns": [], "extra_columns": [], "unknown_statuses": {}, "dates_normalised": 0,
            "dates_unparsed": 0, "skipped_removed": 0, "status_ignored": 0}


def read_table(csv_dir, table, schema):
    """-> (info, rows). rows = [(line, {column: text})] for every cell-count-correct row, keyed by schema column."""
    cols = schema["tables"][table]["columns"]
    path = Path(csv_dir) / f"{table}.csv"
    if not path.is_file():
        return _new_info("missing"), []
    csv.field_size_limit(10 ** 8)
    info, rows = _new_info("ok"), []
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.reader(f)
        header = next(reader, None)
        if not header:
            info["file"] = "header_only"
            return info, rows
        header = [h.strip() for h in header]
        info["missing_columns"] = [c for c in cols if c not in header]
        info["extra_columns"] = [h for h in header if h not in cols]
        prev = reader.line_num
        for raw in reader:
            line, prev = prev + 1, reader.line_num  # a quoted cell may span lines: report where the row STARTS
            if not raw:
                continue
            info["read"] += 1
            if len(raw) != len(header):
                info["rejected"].append((line, f"{len(raw)} cells, the header has {len(header)}"))
                continue
            rows.append((line, {h: v for h, v in zip(header, raw) if h in cols}))
    if info["read"] == 0:
        info["file"] = "header_only"
    return info, rows


def prepare(table, schema, info, rows):
    """Normalise dates and statuses, reject bad rows (recorded in info). -> list of clean row dicts."""
    spec = schema["tables"][table]
    key = spec["primary_key"] or ("message_id" if table == "Totali" else None)
    key_required = spec["primary_key"] is not None
    valid_status = set(schema.get("release_status_order", [])) | set(schema.get("release_status_extra", []))
    seen, out, unknown = {}, [], Counter()
    for line, row in rows:
        if key is not None:
            row[key] = row.get(key, "").strip()
            if _blank(row[key]):
                if key_required:
                    info["rejected"].append((line, f"blank key ({key})"))
                    continue
            elif row[key] in seen:
                info["rejected"].append((line, f"duplicate key ({key}), first seen on line {seen[row[key]]}"))
                continue
            else:
                seen[row[key]] = line
        status = row.get("status", "")
        if table == "Releases" and not _blank(status):
            row["status"] = status.strip().lower()
            if row["status"] not in valid_status:
                info["rejected"].append((line, f"unknown status {row['status'][:20]!r}"))
                continue
        if table == "Links" and not _blank(status) and status.strip().lower() not in LINK_STATUSES:
            unknown[status.strip().lower()[:20]] += 1
        for c in DATE_COLUMNS.get(table, []):
            if c in row and not _blank(row[c]):
                new, kind = normalise_date(row[c])
                if kind == "other":
                    info["dates_unparsed"] += 1
                elif kind in ("serial", "dmy"):
                    info["dates_normalised"] += 1
                row[c] = new
        out.append(row)
    info["unknown_statuses"] = dict(unknown)
    return out


# ---------------------------------------------------------------- writing (same code for dry run and apply)

def ensure_indexes(conn, schema):
    for table, idxs in schema.get("indexes", {}).items():
        for ix in idxs:
            cols = ", ".join(st._q(c) for c in ix["columns"])
            where = f" WHERE {ix['where']}" if ix.get("where") else ""
            conn.execute(f"CREATE {'UNIQUE ' if ix.get('unique') else ''}INDEX IF NOT EXISTS {st._q(ix['name'])} "
                         f"ON {st._q(table)} ({cols}){where}")


def _is_empty(tx):
    return not any(tx.conn.execute(f"SELECT 1 FROM {st._q(t)} LIMIT 1").fetchone() for t in TABLES)


def _row_hash(cols, row):
    return hashlib.sha256(json.dumps(["" if _blank(row.get(c)) else row[c] for c in cols]).encode()).hexdigest()


def _count(info, res):
    action = str(res)
    if action == "skipped_removed":
        info["skipped_removed"] += 1
        info["unchanged"] += 1
    else:
        info[{"inserted": "insert", "updated": "update"}.get(action, "unchanged")] += 1
    if res.ignored:
        info["status_ignored"] += 1


def _import_keyless(tx, table, cols, rows, info):
    existing = tx.rows(table)
    hashes = {_row_hash(cols, r) for r in existing}
    by_mid = {r["message_id"]: r for r in existing if table == "Totali" and not _blank(r["message_id"])}
    for row in rows:
        mid = row.get("message_id") if table == "Totali" else None
        if not _blank(mid):
            cur = by_mid.get(mid)
            if cur is not None:  # a total we already have: fill gaps only, never overwrite
                gaps = {c: v for c, v in row.items() if _blank(cur.get(c)) and not _blank(v)}
                if gaps:
                    sets = ", ".join(f"{st._q(c)} = ?" for c in gaps)
                    tx.conn.execute(f"UPDATE {st._q(table)} SET {sets} WHERE message_id = ?", [*gaps.values(), mid])
                    cur.update(gaps)
                    info["update"] += 1
                else:
                    info["unchanged"] += 1
                continue
        else:
            h = _row_hash(cols, row)
            if h in hashes:
                info["unchanged"] += 1
                continue
        _count(info, tx.upsert(table, row, False))
        hashes.add(_row_hash(cols, row))
        if not _blank(mid):
            by_mid[mid] = dict(row)


def import_all(tx, schema, data, infos):
    """Write every prepared table inside the caller's transaction. Returns the mode name."""
    ensure_indexes(tx.conn, schema)
    first_load = _is_empty(tx)
    for table in TABLES:
        rows, info = data[table], infos[table]
        cols = schema["tables"][table]["columns"]
        if not rows:
            continue
        if schema["tables"][table]["primary_key"] is None:
            _import_keyless(tx, table, cols, rows, info)
        else:
            for res in tx.upsert_many(table, rows, fill_empty_only=not first_load):
                _count(info, res)
    return "first_load" if first_load else "merge"


# ---------------------------------------------------------------- run

def _same_file(a, b):
    return os.path.realpath(a).casefold() == os.path.realpath(b).casefold()


def _ro_conn(path):
    """Read-only connection that creates no -wal/-shm files. When a non-empty -wal exists (the app is running or
    crashed) the WAL must be read too, so immutable mode is only used when there is nothing in a WAL."""
    wal = Path(str(path) + "-wal")
    live = wal.exists() and wal.stat().st_size > 0
    return sqlite3.connect(f"file:{quote(str(path))}?mode=ro" + ("" if live else "&immutable=1"), uri=True)


def _db_version(path):
    """schema_version of an existing db (read-only), or None."""
    conn = _ro_conn(path)
    try:
        r = conn.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
        return int(r[0]) if r and str(r[0]).isdigit() else None
    except sqlite3.Error:
        return None
    finally:
        conn.close()


def _copy_readonly(src, dest):
    conn = _ro_conn(src)
    try:
        conn.execute("VACUUM INTO ?", (str(dest),))
    finally:
        conn.close()


def run(csv_dir, db=None, apply=False, skip_rejected=False, real_db_ok=False):
    csv_dir = Path(csv_dir).expanduser()
    if not csv_dir.is_dir():
        raise ImportRefused(f"CSV folder not found: {csv_dir}")
    db_path = st.check_location(db) if db is not None else st.default_db_path()
    if apply and not real_db_ok:
        try:
            default = st.default_db_path()
        except st.StorageLocationError:
            default = None
        if default is not None and _same_file(db_path, default):
            raise ImportRefused("this is the real app database: add --i-know-this-is-the-real-db to write to it")
    schema = st.load_schema()

    infos, data = {}, {}
    for table in TABLES:
        infos[table], rows = read_table(csv_dir, table, schema)
        data[table] = prepare(table, schema, infos[table], rows)
    report = {"csv_dir": str(csv_dir), "db": str(db_path), "applied": False, "backup": None, "mode": None,
              "db_schema_migration_needed": False, "tables": infos,
              "not_imported_csvs": sorted(p.name for p in csv_dir.glob("*.csv") if p.stem not in TABLES)}
    rejected = sum(len(i["rejected"]) for i in infos.values())

    if apply:
        if rejected and not skip_rejected:
            raise ImportRefused(f"{rejected} row(s) were rejected (see the dry run); fix the CSV or add --skip-rejected")
        store = st.Store(db_path)  # creates or migrates (the store makes its own pre-migration backup)
        report["backup"] = store.backup()["path"]
        with store.transaction() as tx:
            report["mode"] = import_all(tx, schema, data, infos)
        report["applied"] = True
        return report

    tmp = tempfile.mkdtemp(prefix="tracker-import-dry-")  # our own scratch folder, removed again below
    try:
        copy = Path(tmp) / "tracker.db"
        if db_path.exists():
            version = _db_version(db_path)
            report["db_schema_migration_needed"] = version is not None and version < int(schema["version"])
            _copy_readonly(db_path, copy)
        with st.Store(copy).transaction() as tx:
            report["mode"] = import_all(tx, schema, data, infos)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return report


# ---------------------------------------------------------------- report text and CLI

def format_report(rep):
    out = [("APPLIED" if rep["applied"] else "DRY RUN (nothing was written)") + f"  csv: {rep['csv_dir']}  db: {rep['db']}",
           "mode: " + {"first_load": "first load into an EMPTY db (CSV values win)",
                       "merge": "merge into a db that already has rows (filled cells are kept, status never lowered)"}[rep["mode"]]]
    if rep["db_schema_migration_needed"]:
        out.append("note: the db has an older schema; --apply will migrate it (the store backs it up first)")
    if rep["backup"]:
        out.append(f"backup: {rep['backup']}")
    for table in TABLES:
        t = rep["tables"][table]
        out.append(f"{table}: file {t['file']} | read {t['read']} | insert {t['insert']} | update {t['update']} | "
                   f"unchanged {t['unchanged']} | rejected {len(t['rejected'])}")
        if t["missing_columns"]:
            out.append(f"    columns in schema but not in the CSV: {', '.join(t['missing_columns'])}")
        if t["extra_columns"]:
            out.append(f"    columns in the CSV but not in the schema (ignored): {', '.join(t['extra_columns'])}")
        if t["unknown_statuses"]:
            out.append("    unknown statuses: " + ", ".join(f"{k!r} x{v}" for k, v in sorted(t["unknown_statuses"].items())))
        if t["dates_normalised"] or t["dates_unparsed"]:
            out.append(f"    dates converted to ISO: {t['dates_normalised']}, left as written (unrecognised): {t['dates_unparsed']}")
        if t["skipped_removed"] or t["status_ignored"]:
            out.append(f"    'removed' rows left alone: {t['skipped_removed']}, lower status ignored: {t['status_ignored']}")
        for line, reason in t["rejected"]:
            out.append(f"    rejected line {line}: {reason}")
    if rep["not_imported_csvs"]:
        out.append("not imported (no table): " + ", ".join(rep["not_imported_csvs"]))
    return "\n".join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m tracker.importer", description=__doc__.split("\n\n")[0])
    ap.add_argument("--csv-dir", required=True, help="folder with Releases.csv, Links.csv, ... exported from the Sheet")
    ap.add_argument("--db", help="tracker database file (default: the app database; dry run only)")
    ap.add_argument("--apply", action="store_true", help="really write (backup first, one transaction); default is a dry run")
    ap.add_argument("--skip-rejected", action="store_true", help="with --apply: import the good rows even if some are rejected")
    ap.add_argument("--i-know-this-is-the-real-db", action="store_true", help="needed to --apply to the default app database")
    args = ap.parse_args(argv)
    try:
        rep = run(args.csv_dir, args.db, apply=args.apply, skip_rejected=args.skip_rejected,
                  real_db_ok=args.i_know_this_is_the_real_db)
    except (ImportRefused, st.StorageLocationError, st.SchemaError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    print(format_report(rep))
    return 3 if (not rep["applied"] and any(t["rejected"] for t in rep["tables"].values())) else 0


if __name__ == "__main__":
    sys.exit(main())
