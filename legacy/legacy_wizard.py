#!/usr/bin/env python3
"""labClaudio setup for OLD Macs (macOS 10.13 High Sierra and later): no Homebrew, no Docker.

    python3 legacy/legacy_wizard.py              interactive: explains each step and asks before changing anything
    python3 legacy/legacy_wizard.py --dry-run    only shows what it would do
    python3 legacy/legacy_wizard.py --skip-discogs

Needs Python 3.11+ (python.org's 3.12 installer works from 10.13). Labels are drawn by this Python (settings: [labels] renderer = "native",
fonts bundled in legacy/fonts) instead of a Docker container. The Discogs login, label size, starter files and checks are the same as the
modern installer (installer/setup_wizard.py), which this reuses. Safe to run again; every replaced file is backed up first.
An install made before the rename (djadmin-labels) is migrated on the way (migrate.py: backup, old files kept, old LaunchAgent archived).
"""
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "installer"))
import setup_wizard as W  # noqa: E402
sys.path.insert(0, str(ROOT))
import migrate as M  # noqa: E402  old djadmin-labels names -> labClaudio names
import venvs as V  # noqa: E402

LEGACY = ROOT / "legacy"
VENV = ROOT / "arrivals" / ".venv"
BPM_VENV = ROOT / "bpm-listen" / ".venv"
PLIST = V.plist_path()
TEMPLATE = f"{V.LABEL}.plist.template"
MIN_MACOS = (10, 13)


def macos_version():
    v = platform.mac_ver()[0]
    try:
        return tuple(int(x) for x in v.split(".")[:2])
    except ValueError:
        return (0, 0)


def render_plist(template, root, home):
    """The LaunchAgent text for this folder and user. Pure."""
    return template.replace("__ROOT__", str(root)).replace("__HOME__", str(home))


class LegacyWizard(W.Wizard):
    def pip(self, venv, req, optional=False):
        cmd = [venv / "bin" / "python", "-m", "pip", "install", "--disable-pip-version-check", "-r", req]
        rc = self.run(cmd)
        if rc and optional:
            self.say(f"   (optional part not installed; the rest works without it: {req.name})")
        return rc

    def make_venv(self, folder):
        py = folder / "bin" / "python"
        if py.exists():
            self.say(f"   ok: {folder} exists")
        else:
            self.run([sys.executable, "-m", "venv", folder])

    # -- steps (same numbering as the modern wizard where they exist)
    def intro(self):
        self.say("labClaudio setup for macOS 10.13 and later (no Homebrew, no Docker)")
        self.say(f"Installing in: {self.root}")
        self.say("This folder is where the app will live (the service points at it): move it where you want it BEFORE going on.")
        mv = macos_version()
        if sys.platform != "darwin":
            sys.exit("This installer is for macOS.")
        if mv < MIN_MACOS:
            sys.exit(f"macOS {mv[0]}.{mv[1]} is too old: 10.13 or later is needed.")
        if sys.version_info < (3, 11):
            sys.exit(f"Python {sys.version.split()[0]} is too old: 3.11 or later is needed (3.12 from python.org).")
        if sys.version_info >= (3, 13):
            self.say("! Python 3.13+: the labels work, but the optional microphone BPM packages are pinned for 3.12 and may not install.")
        self.say("\nSteps: Python environment, Discogs login, label size, starter files, background service, final check.")
        self.say("Nothing is changed without your yes" + (" (dry run: nothing is changed at all)." if self.dry else "."))

    def tools(self):
        self.step(1, "Python")
        self.say(f"   ok: Python {sys.version.split()[0]} ({sys.executable})")

    def docker_up(self):
        self.step(2, "Docker")
        self.say("   not needed on this version: the labels are drawn by Python itself, with the fonts in legacy/fonts.")

    def environments(self):
        self.step(3, "Python environments and settings file")
        self.say("   Creates arrivals/.venv with the label libraries (reportlab, Pillow, ...), pinned for old Macs; optional extras are tried too:")
        self.say("   Rekordbox BPM reading (pyrekordbox) and microphone BPM measuring (bpm-listen). If an optional one fails, the rest still works.")
        if not self.dry and not self.ask_yes("Go ahead?"):
            return
        self.make_venv(VENV)
        if self.pip(VENV, LEGACY / "requirements.txt"):
            sys.exit("The label libraries did not install: check the messages above (internet connection?), then run this again.")
        self.pip(VENV, LEGACY / "requirements-rekordbox.txt", optional=True)
        if self.dry or self.ask_yes("Also set up the microphone BPM measuring (bigger download)?", default=False):
            self.make_venv(BPM_VENV)
            self.pip(BPM_VENV, LEGACY / "requirements-bpm.txt", optional=True)
        M.migrate_config(self.root, apply=not self.dry, log=lambda m: self.say(f"   {m}"))   # djadmin.toml / old token folder -> new names
        text = W.TOML.read_text(encoding="utf-8") if W.TOML.exists() else (self.root / W.EXAMPLE).read_text(encoding="utf-8")
        new = W.set_toml_value(text, "labels", "renderer", W.toml_quote("native"))
        if self.dry:
            self.say("   would set [labels] renderer = \"native\" in labclaudio.toml")
        elif new != text or not W.TOML.exists():
            W.atomic_write(W.TOML, new)
            self.say("   labclaudio.toml: labels are drawn without Docker (renderer = native)")
        else:
            self.say("   ok: labclaudio.toml already uses the native renderer")
        sites = sorted((VENV / "lib").glob("python3*/site-packages"))
        if sites and not self.dry:
            import site
            site.addsitedir(str(sites[0]))                 # certifi from the new environment, for the Discogs login check below

    def service(self):
        self.step(7, "Background service")
        self.say("   A LaunchAgent starts the local label service at login (127.0.0.1:8766, this Mac only).")
        want = render_plist((LEGACY / TEMPLATE).read_text(encoding="utf-8"), self.root, Path.home())
        old = V.old_plist_path().exists()                  # LaunchAgent of an install made before the rename
        uid = str(os.getuid())
        loaded = subprocess.run(["launchctl", "print", f"gui/{uid}/{V.LABEL}"], capture_output=True).returncode == 0
        if PLIST.exists() and PLIST.read_text(encoding="utf-8") == want and not old and loaded:
            self.say(f"   ok: {PLIST} is up to date and the service is loaded")
            return
        if self.dry:
            self.todo.append(f"write {PLIST}")
            self.say(f"   would write {PLIST} and load it")
            if old:
                M.retire_old_agent(apply=False, log=lambda m: self.say(f"   {m}"))
            return
        if not self.ask_yes("Install it now?"):
            return
        W.atomic_write(PLIST, want)
        M.ensure_log_dir()                                 # launchd does not create the log folder itself
        if old:
            M.retire_old_agent(apply=True, log=lambda m: self.say(f"   {m}"), run=subprocess.run)
        self.run(["launchctl", "bootout", f"gui/{uid}/{V.LABEL}"], capture_output=True)
        if self.run(["launchctl", "bootstrap", f"gui/{uid}", PLIST]):
            self.run(["launchctl", "load", "-w", PLIST])      # older launchctl syntax

    def check(self):
        self.step(8, "Final check")
        py = VENV / "bin" / "python"
        if self.dry or not py.exists():
            self.say("   would run doctor.py (needs step 3 first)" if self.dry else "   doctor.py needs step 3: skipped")
            return
        self.run([py, "doctor.py"])
        self.say("\nDone. Open http://127.0.0.1:8766/ to make labels from release IDs, or http://127.0.0.1:8766/collection for your collection.")
        self.say("Run this again any time: finished steps are recognised.")


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="labClaudio setup for macOS 10.13+")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--skip-discogs", action="store_true")
    ap.add_argument("--yes", action="store_true")
    a = ap.parse_args(argv)
    LegacyWizard(a.dry_run, a.skip_discogs, a.yes).go()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit("\nStopped. Run it again whenever you like.")
