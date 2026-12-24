"""One-off carry-over of the Apps Script settings into the Python tracker's database.

    python -m tracker.settings_import --file settings.json                      # dry run (the default): counts only
    python -m tracker.settings_import --file settings.json --db PATH --apply    # backup, then ONE transaction

settings.json is what the Apps Script's api_getSettings returns (copy it from the website's Settings page or the Apps Script
editor): {"shops": [{"email","name","order","cart"}], "tasteLabels": [..], "personalWord": "..", "discogsUser": "..",
"saved": true} plus two optional keys of ours: "labelPrefix" (your Gmail label prefix, e.g. "shop/") and "zgLabel" (the staging
label; it must be <prefix>z_general, which is what the sync searches, unless --allow-custom-zg).

The file holds your shop list: keep it OUTSIDE the repo. No secrets belong in it (the Gmail app password lives in the Keychain).
The dry run prints counts, the prefix and the staging label (so you can eyeball them against Gmail), never shop names or addresses.
A wrong prefix is silent: the sync searches a label that does not exist and reports "no new mail". Check the printed Gmail
search form against your Gmail label list before --apply.

Refuses: a database under Documents/Desktop/iCloud (store.check_location), --apply on the real app database without
--i-know-this-is-the-real-db, invalid settings (same checks as the Settings page), zero shops (--allow-empty), and saved
settings that already differ (--overwrite).
"""
import argparse
import json
import re
import shutil
import sys
import tempfile
from pathlib import Path

from . import api as _api
from . import importer as _imp
from . import store as st
from .sync import PREFIX_KEY

ZG_KEY = "ZG_LABEL"
FILE_KEYS = {"shops", "tasteLabels", "personalWord", "discogsUser", "saved", "labelPrefix", "zgLabel"}
PREFIX_RE = re.compile(r"[A-Za-z0-9_.-]+(/[A-Za-z0-9_.-]+)*/\Z")      # no spaces: the sync searches label:<prefix with / as ->


class SettingsRefused(Exception):
    """The carry-over will not run (bad file, bad prefix, real db without the flag, ...)."""


def _read_file(path):
    path = Path(path).expanduser()
    if not path.is_file():
        raise SettingsRefused(f"settings file not found: {path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (ValueError, OSError) as e:
        raise SettingsRefused(f"{path.name} is not valid JSON ({type(e).__name__})") from None
    if not isinstance(data, dict):
        raise SettingsRefused("the settings file must hold one JSON object")
    extra = sorted(set(data) - FILE_KEYS)
    if extra:
        raise SettingsRefused("unknown key(s) in the file: " + ", ".join(extra) + " (typo?)")
    return data


def _check_prefix(prefix):
    if prefix == "":
        return ""
    if len(prefix) > 50 or not PREFIX_RE.match(prefix) or prefix.startswith("/") or "//" in prefix:
        raise SettingsRefused('the label prefix must look like "shop/" (letters, digits, _ . - only; ends with "/", '
                              'no leading "/" or "//", at most 50 characters)')
    return prefix


def _plan(data, label_prefix, allow_empty, allow_custom_zg):
    prefix = label_prefix if label_prefix is not None else data.get("labelPrefix", "")
    if not isinstance(prefix, str):
        raise SettingsRefused("the label prefix must be text")
    prefix = _check_prefix(prefix.strip())
    try:
        settings, errors = _api.validate_settings({k: v for k, v in data.items() if k in ("shops", "tasteLabels", "personalWord", "discogsUser")})
    except _api.ApiError as e:
        raise SettingsRefused(f"the settings are not valid: {e}") from None
    if errors:
        raise SettingsRefused("the settings are not valid:\n" + "\n".join(errors))
    if not settings["shops"] and not allow_empty:
        raise SettingsRefused("the file has no shops: saving it would hide the defaults and search nothing (--allow-empty to force)")
    derived = prefix + "z_general" if prefix else ""
    zg = data.get("zgLabel", derived)
    if not isinstance(zg, str):
        raise SettingsRefused("zgLabel must be text")
    if zg and not prefix:
        raise SettingsRefused("a staging label needs a label prefix (the sync derives its search from the prefix)")
    if zg != derived and not allow_custom_zg:
        raise SettingsRefused(f"the staging label must be <prefix>z_general (the sync searches that one); "
                              f"got a different one: add --allow-custom-zg if you really mean it")
    shops_in = data.get("shops") if isinstance(data.get("shops"), list) else []
    return settings, prefix, zg, len(shops_in), _notes(data, settings, len(shops_in))


def _notes(data, settings, n_shops_in):
    """Counts only: what validate_settings left out or shortened, so nothing disappears without a word."""
    notes = []
    if n_shops_in > len(settings["shops"]):
        notes.append(f"{n_shops_in - len(settings['shops'])} shop row(s) dropped (blank, duplicate, or past the 50-shop cap)")
    labels = data.get("tasteLabels") if isinstance(data.get("tasteLabels"), list) else []
    kept = set(settings["tasteLabels"])
    lost = sum(1 for x in labels if not isinstance(x, str) or x.strip() not in kept)
    if lost:
        notes.append(f"{lost} taste label(s) dropped or shortened (blank, duplicate, too long, or past the 100-label cap)")
    pw = data.get("personalWord")
    if isinstance(pw, str) and pw.strip() != settings["personalWord"]:
        notes.append("personal word shortened (40 characters at most)")
    return notes


def _write(tx, settings, prefix, zg, overwrite):
    """Returns True when anything changed. Raises SettingsRefused when different settings are already saved."""
    new = json.dumps(settings)
    cur = tx.get_setting("SETTINGS")
    if cur and cur != new and not overwrite:
        raise SettingsRefused("settings are already saved here and differ from the file: nothing was changed. "
                              "Add --overwrite to replace them.")
    changed = False
    for key, value in (("SETTINGS", new), (PREFIX_KEY, prefix), (ZG_KEY, zg)):
        if tx.get_setting(key) != value:
            tx.set_setting(key, value)
            changed = True
    return changed


def run(file, db=None, apply=False, real_db_ok=False, label_prefix=None, allow_empty=False, allow_custom_zg=False, overwrite=False):
    data = _read_file(file)
    settings, prefix, zg, n_in, notes = _plan(data, label_prefix, allow_empty, allow_custom_zg)
    db_path = st.check_location(db) if db is not None else st.default_db_path()
    if apply and not real_db_ok:
        try:
            default = st.default_db_path()
        except st.StorageLocationError:
            default = None
        if default is not None and _imp._same_file(db_path, default):
            raise SettingsRefused("this is the real app database: add --i-know-this-is-the-real-db to write to it")
    if apply and not db_path.exists():
        raise SettingsRefused(f"database not found: {db_path} (check --db; the app creates it on its first run)")
    rep = {"db": str(db_path), "applied": False, "backup": None, "changed": False, "prefix": prefix, "zg": zg,
           "shops_in_file": n_in, "shops_kept": len(settings["shops"]), "taste_labels": len(settings["tasteLabels"]),
           "personal_word": bool(settings["personalWord"]), "discogs_user": bool(settings["discogsUser"]), "notes": notes}
    # Always decide on a scratch COPY first: every refusal happens before the real db, a backup or a folder is touched.
    tmp = tempfile.mkdtemp(prefix="tracker-settings-dry-")          # our own scratch folder, removed below
    try:
        copy = Path(tmp) / "tracker.db"
        if db_path.exists():
            _imp._copy_readonly(db_path, copy)
        with st.Store(copy).transaction() as tx:
            rep["changed"] = _write(tx, settings, prefix, zg, overwrite)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if not apply:
        return rep
    if rep["changed"]:                                              # nothing to change = no write and no new backup
        store = st.Store(db_path)
        rep["backup"] = store.backup()["path"]
        with store.transaction() as tx:
            _write(tx, settings, prefix, zg, overwrite)
    rep["applied"] = True
    return rep


def format_report(rep):
    out = [("APPLIED" if rep["applied"] else "DRY RUN (nothing was written)") + f"  db: {rep['db']}"]
    if rep["backup"]:
        out.append(f"backup: {rep['backup']}")
    out.append(f"shops in file: {rep['shops_in_file']}, {rep['shops_kept']} shop(s) kept")
    out += ["note: " + n for n in rep["notes"]]
    out.append(f"taste labels: {rep['taste_labels']}  personal word: {'yes' if rep['personal_word'] else 'no'}"
               f"  discogs user: {'yes' if rep['discogs_user'] else 'no'}")
    if rep["prefix"]:
        out.append(f"label prefix: {rep['prefix']}")
        out.append(f"staging label: {rep['zg']}   (Gmail search form: label:{rep['zg'].replace('/', '-')})")
        out.append("Check that label exists in Gmail: a wrong one is silent, the sync just finds nothing.")
    else:
        out.append("label prefix: (empty): the label rules are OFF, nothing is searched until a prefix is set.")
    out.append("changes the database: " + ("yes" if rep["changed"] else "no (already the same)"))
    return "\n".join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m tracker.settings_import", description=__doc__.split("\n\n")[0])
    ap.add_argument("--file", required=True, help="the settings JSON (keep it outside the repo)")
    ap.add_argument("--db", help="tracker database file (default: the app database; dry run only)")
    ap.add_argument("--label-prefix", help='Gmail label prefix such as "shop/"; beats the file; "" turns the label rules off')
    ap.add_argument("--apply", action="store_true", help="really write (backup first, one transaction); default is a dry run")
    ap.add_argument("--overwrite", action="store_true", help="replace settings that are already saved and differ")
    ap.add_argument("--allow-empty", action="store_true", help="accept a file with no shops")
    ap.add_argument("--allow-custom-zg", action="store_true", help="accept a staging label other than <prefix>z_general")
    ap.add_argument("--i-know-this-is-the-real-db", action="store_true", help="needed to --apply to the default app database")
    a = ap.parse_args(argv)
    try:
        rep = run(a.file, a.db, apply=a.apply, real_db_ok=a.i_know_this_is_the_real_db, label_prefix=a.label_prefix,
                  allow_empty=a.allow_empty, allow_custom_zg=a.allow_custom_zg, overwrite=a.overwrite)
    except (SettingsRefused, st.StorageLocationError, st.SchemaError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    print(format_report(rep))
    return 0


if __name__ == "__main__":
    sys.exit(main())
