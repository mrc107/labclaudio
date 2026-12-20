#!/usr/bin/env python3
"""Move an install made before the rename (djadmin-labels) to the labClaudio names. Safe to run any number of times.

    python3 migrate.py config            preview: what would be copied
    python3 migrate.py config --apply    copy the settings and the Discogs token to the new places
    python3 migrate.py agent --apply     stop the old-named LaunchAgent and archive its plist (run just before loading the new one)

What it does (see venvs.py for every name):
  config  ~/.config/djadmin-labels/*      -> ~/.config/soundClaudio/labClaudio/   (token files mode 600, folder 700)
          <install>/djadmin.toml          -> <install>/labclaudio.toml            (token_file paths rewritten to the new folder)
  agent   launchctl bootout local.djadmin.labels; ~/Library/LaunchAgents/local.djadmin.labels.plist is MOVED into the backup folder
Before anything changes, a copy of every old file goes to ~/.config/soundClaudio/labClaudio/migrated-<timestamp>/.
Nothing is deleted: the old config folder, djadmin.toml and the old Python environments stay where they are (the code still reads
them as a fallback) until you archive them yourself. Files that already exist under the new name are never overwritten.
Your data files (records*.csv, shelf plan, BPM overrides, stored labels) are not touched.
Standard library only; any Python 3.
"""
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import venvs as V  # noqa: E402


def stamp():
    return time.strftime("%Y%m%d_%H%M%S")


def backup_dir(home=None, ts=None):
    return V.config_dir(home) / f"migrated-{ts or stamp()}"


def rewrite_paths(text, home=None):
    """Settings text with every path into the old config folder pointed at the new one. Pure."""
    old_abs, new_abs = str(V.old_config_dir(home)), str(V.config_dir(home))
    text = text.replace(old_abs + "/", new_abs + "/").replace(old_abs + '"', new_abs + '"')
    return text.replace("~/.config/djadmin-labels/", "~/.config/soundClaudio/labClaudio/")


def _atomic_copy_text(src_text, dst, mode):
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(str(dst) + ".tmp")
    tmp.write_text(src_text, encoding="utf-8")
    os.chmod(tmp, mode)
    os.replace(tmp, dst)


def config_plan(root, home=None):
    """[(kind, source, target)] still to do. kind: "copy" (a file of the old config folder), "toml" (djadmin.toml -> labclaudio.toml),
    "fix" (labclaudio.toml still points into the old folder). Empty = nothing to migrate. Pure apart from reading."""
    root, todo = Path(root), []
    old, new = V.old_config_dir(home), V.config_dir(home)
    if old.is_dir():
        for src in sorted(p for p in old.rglob("*") if p.is_file()):
            dst = new / src.relative_to(old)
            if not dst.exists():
                todo.append(("copy", src, dst))
    old_toml, new_toml = root / V.OLD_TOML_NAME, root / V.TOML_NAME
    if old_toml.is_file() and not new_toml.exists():
        todo.append(("toml", old_toml, new_toml))
    elif new_toml.is_file():
        text = new_toml.read_text(encoding="utf-8")
        if rewrite_paths(text, home) != text:
            todo.append(("fix", new_toml, new_toml))
    return todo


def migrate_config(root, home=None, apply=False, log=print, ts=None):
    """Copy the old settings to the new names (see the module text). Returns the plan it carried out (or would, without apply)."""
    todo = config_plan(root, home)
    if not todo:
        return []
    bak = backup_dir(home, ts)
    for kind, src, dst in todo:
        log(f"{'' if apply else 'would '}{'copy' if kind != 'fix' else 'update'} {src}" + ("" if kind == "fix" else f" -> {dst}"))
    if not apply:
        return todo
    new = V.config_dir(home)
    new.mkdir(parents=True, exist_ok=True)
    os.chmod(new, 0o700)
    bak.mkdir(parents=True, exist_ok=True)
    os.chmod(bak, 0o700)
    old = V.old_config_dir(home)
    if old.is_dir() and any(k == "copy" for k, _, _ in todo) and not (bak / "djadmin-labels").exists():
        shutil.copytree(old, bak / "djadmin-labels")             # the whole old folder, as it was
    for kind, src, dst in todo:
        if kind == "copy":
            dst.parent.mkdir(parents=True, exist_ok=True)
            tmp = Path(str(dst) + ".tmp")
            tmp.unlink(missing_ok=True)
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)   # token / private settings: only you can read them, from the first byte
            with os.fdopen(fd, "wb") as out:
                out.write(src.read_bytes())
            shutil.copystat(src, tmp)
            os.chmod(tmp, 0o600)
            os.replace(tmp, dst)
        else:
            text = src.read_text(encoding="utf-8")
            shutil.copy2(src, bak / f"{src.name}{'' if kind == 'toml' else '.before-fix'}")
            mode = src.stat().st_mode & 0o777
            _atomic_copy_text(rewrite_paths(text, home), dst, mode)
    log(f"backup of the old files: {bak}")
    return todo


def retire_old_agent(home=None, apply=False, log=print, run=subprocess.run, ts=None):
    """Stop the old-named LaunchAgent and move its plist into the backup folder. True if there was one (or would be, without apply).
    Call it right before loading the new LaunchAgent, so the port is free and only one service runs."""
    old = V.old_plist_path(home)
    if not old.exists():
        return False
    bak = backup_dir(home, ts)
    if not apply:
        log(f"would stop {V.OLD_LABEL} and move {old} into {bak}")
        return True
    bak.mkdir(parents=True, exist_ok=True)
    run(["launchctl", "bootout", f"gui/{os.getuid()}/{V.OLD_LABEL}"], capture_output=True)
    target = bak / old.name
    if target.exists():
        target = bak / f"{old.name}.{stamp()}"
    shutil.move(str(old), str(target))
    log(f"stopped {V.OLD_LABEL}; its plist is archived in {target}")
    return True


def ensure_log_dir(home=None):
    """launchd does not create the folder of a log path; without it the service still runs but logs nothing."""
    V.log_dir(home).mkdir(parents=True, exist_ok=True)


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="Move an older djadmin-labels install to the labClaudio names (safe to repeat).")
    ap.add_argument("what", choices=["config", "agent"])
    ap.add_argument("--apply", action="store_true", help="do it (without: only show what would happen)")
    ap.add_argument("--root", default=str(ROOT), help="install folder (default: the folder of this file)")
    a = ap.parse_args(argv)
    if a.what == "config":
        if not migrate_config(a.root, apply=a.apply):
            print("ok: settings already use the labClaudio names")
    else:
        if retire_old_agent(apply=a.apply):
            if a.apply:
                ensure_log_dir()
        else:
            print(f"ok: no old LaunchAgent ({V.OLD_LABEL})")


if __name__ == "__main__":
    main()
