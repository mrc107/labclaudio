#!/usr/bin/env python3
"""labClaudio setup wizard: walks a new user through everything needed on a Mac, step by step.

    python3 installer/setup_wizard.py              interactive: explains each step and asks before changing anything
    python3 installer/setup_wizard.py --dry-run    only shows what it would do (nothing is changed, nothing is asked except nothing)
    python3 installer/setup_wizard.py --skip-discogs   leave the Discogs login for later

Steps: 1 tools (Homebrew, uv, Docker + Colima)  2 Docker running  3 Python environments + settings file + label image  4 Discogs login
(a personal token, checked live)  5 label size  6 starter data files  7 service that starts at login  8 final check (doctor.py).

Safe to run again: a finished step is recognised and skipped. Every file it replaces is first copied to <name>.bak_<timestamp>; files are
written to a .tmp name and renamed. The Discogs token is typed hidden, kept in a file only you can read (mode 600) and never printed.
Standard library only (works with the Python 3 that macOS ships).
"""
import argparse
import csv
import getpass
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import venvs  # noqa: E402  names and places (config folder, LaunchAgent, Python environments)
CONFIG_DIR = venvs.config_dir()                    # ~/.config/soundClaudio/labClaudio
TOKEN_FILE = CONFIG_DIR / venvs.TOKEN_NAME
OLD_TOKEN_FILE = venvs.old_config_dir() / venvs.TOKEN_NAME   # before the rename: read only, migrate.py copies it
TOML = ROOT / venvs.TOML_NAME
EXAMPLE = venvs.EXAMPLE_NAME
API = "https://api.discogs.com"
DEVELOPER_PAGE = "https://www.discogs.com/settings/developers"
UA = "labClaudio-setup/1.0 +local"
RECORD_COLS = ["discogs_id", "artist", "release", "label", "catno", "genres", "styles", "country", "country_code", "year", "rpm", "slowit",
               "pos", "track_artist", "track", "bpm", "bpm_at_33", "bpm_source"]
SHELF_COLS = ["print_order", "cube", "unit", "col", "row", "section", "home_section", "pos_in_cube", "artist", "release", "label", "catno",
              "year", "country", "styles", "date_added", "discogs_id"]
OVERRIDE_COLS = ["discogs_id", "pos", "bpm", "source"]


# ---------------------------------------------------------------- small helpers (also used by the tests)
def stamp():
    return time.strftime("%Y%m%d_%H%M%S")


def backup(path):
    """Copy path to <path>.bak_<timestamp> (if it exists) and return the copy's path."""
    path = Path(path)
    if path.exists():
        dst = Path(f"{path}.bak_{stamp()}")
        shutil.copy2(path, dst)
        return dst
    return None


def atomic_write(path, text, mode=None):
    """Write to <path>.tmp, then rename; the old file is backed up first. mode: e.g. 0o600."""
    path = Path(path)
    private = mode is not None and not (mode & 0o077)           # a secret: never readable by others, not even for a moment
    if private and not path.parent.exists():
        path.parent.mkdir(parents=True, mode=0o700)
    path.parent.mkdir(parents=True, exist_ok=True)
    backup(path)
    tmp = Path(str(path) + ".tmp")
    if mode is None:
        tmp.write_text(text, encoding="utf-8")
    else:
        tmp.unlink(missing_ok=True)
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)   # created with the final mode from the start
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.chmod(tmp, mode)                                      # the umask may have removed bits
    os.replace(tmp, path)


def plist_root(plist_path):
    """Install root a LaunchAgent plist points at (ProgramArguments[1] = <root>/arrivals/labels_server.py), or None if missing/unreadable."""
    import plistlib
    try:
        with open(plist_path, "rb") as f:
            args = plistlib.load(f).get("ProgramArguments") or []
        return Path(args[1]).parent.parent if len(args) > 1 else None
    except Exception:
        return None


def repoint_problem(plist_path, new_root, repoint=False):
    """Message if writing the plist would move the live service to a different install root (and --repoint was not given), else None."""
    cur = plist_root(plist_path)
    if cur is None or repoint or Path(cur) == Path(new_root):
        return None
    return (f"Refusing to repoint the service: {plist_path} runs from {cur}, not {new_root}. "
            f"If that is really what you want, run again with --repoint.")


def toml_quote(value):
    """A TOML basic string (JSON string syntax is a subset of it)."""
    return json.dumps(value, ensure_ascii=False)


def set_toml_value(text, section, key, value):
    """Return `text` with `key = value` set inside [section] (value is already a TOML literal). Other lines, comments and order are kept;
    a missing key or section is added. Pure."""
    lines = text.splitlines()
    header = f"[{section}]"
    start = next((i for i, l in enumerate(lines) if l.strip() == header), None)
    if start is None:
        return (text.rstrip("\n") + "\n\n" if text.strip() else "") + f"{header}\n{key} = {value}\n"
    end = next((i for i in range(start + 1, len(lines)) if lines[i].lstrip().startswith("[")), len(lines))
    for i in range(start + 1, end):
        if lines[i].split("#")[0].split("=")[0].strip() == key and "=" in lines[i]:
            comment = ""
            if "#" in lines[i].split("=", 1)[1]:                       # keep a trailing comment
                comment = "   #" + lines[i].split("=", 1)[1].split("#", 1)[1]
            lines[i] = f"{key} = {value}{comment}"
            return "\n".join(lines) + "\n"
    at = end
    while at > start + 1 and not lines[at - 1].strip():                # insert after the last real line of the section
        at -= 1
    lines.insert(at, f"{key} = {value}")
    return "\n".join(lines) + "\n"


def token_line(token):
    return f"discogs_token: {token}\n"


def read_token_file(path):
    """The token inside a `discogs_token: <token>` file, or None."""
    try:
        for line in Path(path).expanduser().read_text(encoding="utf-8").splitlines():
            if line.strip().startswith("discogs_token:"):
                return line.split(":", 1)[1].strip().strip("'\"") or None
    except OSError:
        pass
    return None


def _ctx():
    """certifi's certificates when it is importable (old Macs with the python.org Python have none of their own), else the default."""
    try:
        import certifi
        import ssl
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return None


def discogs_get(path, token, timeout=20):
    req = urllib.request.Request(API + path, headers={"User-Agent": UA, "Authorization": f"Discogs token={token}"})
    with urllib.request.urlopen(req, timeout=timeout, context=_ctx()) as r:
        return json.load(r)


def check_token(token, fetch=discogs_get):
    """-> (username or None, message). Asks Discogs who this token belongs to; never raises."""
    try:
        who = fetch("/oauth/identity", token)
        return who.get("username"), "ok"
    except urllib.error.HTTPError as e:
        return None, "Discogs does not accept this token (401)" if e.code == 401 else f"Discogs answered HTTP {e.code}"
    except Exception as e:                                             # offline, DNS, timeout
        return None, f"could not reach Discogs ({e.__class__.__name__})"


def has_bpm_field(user, token, fetch=discogs_get):
    """True/False if the collection has a custom field called BPM; None if it could not be checked."""
    try:
        return any(f.get("name", "").strip().lower() == "bpm" for f in fetch(f"/users/{user}/collection/fields", token).get("fields", []))
    except Exception:
        return None


def data_dir(root=ROOT, env=None, home=None):
    """The data folder of the install in `root`: LABCLAUDIO_DATA, then [paths] data of its settings file, else root itself (the same
    rule as labclaudio_config.data_root, which this cannot import: the installer app ships without it, the system Python has no tomllib)."""
    root = Path(root)
    env = os.environ if env is None else env
    v = env.get("LABCLAUDIO_DATA", "")
    if not v:
        try:
            import tomllib
            with open(venvs.toml_file(root, home), "rb") as f:
                v = (tomllib.load(f).get("paths") or {}).get("data", "")
        except (ImportError, OSError, ValueError):
            v = ""
    if not v:
        return root
    p = Path(str(v)).expanduser()
    return p if p.is_absolute() else root / p


def default_data_root():
    """labclaudio_config.DATA when it can be imported (Python 3.11+), else the same rule computed here."""
    try:
        import labclaudio_config as C
        return Path(C.DATA)
    except ImportError:
        return data_dir(ROOT)


def starter_files(root=None):
    """[(path, header)] of the data files a fresh install needs and does not have yet (empty tables with their header row).
    root = the data folder; None = labclaudio_config.DATA (not the program folder: the Mac app's program is read-only)."""
    root = Path(root) if root is not None else default_data_root()
    want = [(root / "records_v1.csv", RECORD_COLS), (root / "shelf" / "shelf_plan.csv", SHELF_COLS),
            (root / "arrivals" / "bpm_overrides.csv", OVERRIDE_COLS)]
    have_records = any(root.glob("records_v*.csv"))
    return [(p, h) for p, h in want if not p.exists() and not (p.name == "records_v1.csv" and have_records)]


# ---------------------------------------------------------------- Homebrew
HOMEBREW_INSTALL_URL = "https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh"   # Homebrew's own installer (brew.sh)
BREW_PLACES = ("/opt/homebrew/bin/brew", "/usr/local/bin/brew")                              # Apple chip, Intel


def find_brew(which=shutil.which, exists=os.path.exists):
    """Path of `brew`, or None. A Homebrew installed a minute ago is not on PATH until the next Terminal, so look in its usual places too."""
    found = which("brew")
    if found:
        return found
    return next((p for p in BREW_PLACES if exists(p)), None)


def put_on_path(brew, environ=os.environ):
    """Make `brew` and the tools it installs (uv, docker, colima) visible to this process and to everything it starts (setup.sh)."""
    folder = str(Path(brew).parent)
    parts = environ.get("PATH", "").split(os.pathsep)
    if folder not in parts:
        environ["PATH"] = os.pathsep.join([folder] + [x for x in parts if x])


# ---------------------------------------------------------------- the wizard
class Wizard:
    def __init__(self, dry_run=False, skip_discogs=False, assume_yes=False, root=ROOT, repoint=False):
        self.dry, self.skip_discogs, self.yes, self.root = dry_run, skip_discogs, assume_yes, Path(root)
        self.repoint = repoint
        self.todo = []                                                 # what a dry run would have done

    # -- output / input
    def say(self, msg=""):
        print(msg)

    def step(self, n, title):
        self.say(f"\n=== {n}. {title}")

    def ask_yes(self, question, default=True):
        if self.yes:
            return default
        tail = "[Y/n]" if default else "[y/N]"
        while True:
            a = input(f"{question} {tail} ").strip().lower()
            if not a:
                return default
            if a in ("y", "yes", "s", "si", "sì"):
                return True
            if a in ("n", "no"):
                return False

    def run(self, cmd, **kw):
        """Run a command, echoing it first. In a dry run only echo it."""
        shown = " ".join(str(c) for c in cmd)
        if self.dry:
            self.todo.append(shown)
            self.say(f"   would run: {shown}")
            return 0
        self.say(f"   + {shown}")
        return subprocess.run([str(c) for c in cmd], cwd=kw.pop("cwd", self.root), **kw).returncode

    def write(self, path, text, mode=None):
        if self.dry:
            self.todo.append(f"write {path}")
            self.say(f"   would write {path}")
        else:
            atomic_write(path, text, mode)
            self.say(f"   wrote {path}")

    # -- steps
    def intro(self):
        self.say("labClaudio setup")
        self.say(f"Installing in: {self.root}")
        self.say("This folder is where the app will live (the service points at it): move it where you want it BEFORE going on.")
        if any(s in str(self.root) for s in ("/Downloads", "/Library/Mobile Documents", "/Desktop")):
            self.say("! It is in a folder that macOS may sync or clean up (Downloads / Desktop / iCloud). Something like ~/labClaudio is safer.")
            if not self.dry and not self.ask_yes("Continue here anyway?", default=False):
                sys.exit("Move the folder, then run the installer again.")
        if sys.platform != "darwin":
            sys.exit("This installer is for macOS.")
        self.say("\nSteps: tools, Docker, Python environments, Discogs login, label size, starter files, background service, final check.")
        self.say("Nothing is changed without your yes" + (" (dry run: nothing is changed at all)." if self.dry else "."))

    def tools(self):
        self.step(1, "Tools (Homebrew, uv, Docker, Colima)")
        brew = find_brew()
        if brew:
            put_on_path(brew)
        else:
            brew = self.install_homebrew()
            if not brew:
                return                                                  # dry run: nothing more can be checked without brew
        have = lambda t: shutil.which(t) is not None
        missing = [(t, f) for t, f in (("uv", "uv"), ("docker", "docker"), ("colima", "colima")) if not have(t)]
        for t in ("uv", "docker", "colima"):
            self.say(f"   {'ok' if have(t) else 'MISSING'}: {t}")
        if missing:
            cmd = ["brew", "install"] + [f for _, f in missing]
            self.say("   uv = fast Python environment tool; docker + colima = run the label generator in a container (it needs Linux fonts paths).")
            if self.dry or self.ask_yes(f"Install {', '.join(t for t, _ in missing)} with Homebrew?"):
                self.run(cmd)

    def install_homebrew(self):
        """Homebrew is missing: with one yes, install it with Homebrew's own installer and carry on. -> path of brew, or None in a dry run."""
        self.say("   Homebrew is not installed. It is the standard macOS package manager; the next steps use it to get uv, Docker and Colima.")
        self.say("   The setup can install it for you with Homebrew's own installer (from brew.sh). It takes a few minutes, may install Apple's")
        self.say("   command line tools first, and asks for your Mac login password once, typed here in the Terminal (this setup never sees it).")
        self.say("   On a slow install the password can time out and be asked a second time.")
        if self.dry:
            self.todo.append("install Homebrew")
            self.say(f"   would run: sudo -v, then Homebrew's installer from {HOMEBREW_INSTALL_URL}")
            self.say("   and then, with Homebrew: brew install uv docker colima (whichever are missing)")
            return None
        if not self.ask_yes("Install Homebrew now?"):
            sys.exit("Homebrew is needed for the next steps. Install it from https://brew.sh, then run this setup again.")
        # `sudo -v` asks for the password once and keeps it for a few minutes, so Homebrew's installer can run without asking again
        # (NONINTERACTIVE=1 also skips its "Press RETURN" question). If that way fails, run the installer the normal, interactive way.
        installer = f'/bin/bash -c "$(curl -fsSL {HOMEBREW_INSTALL_URL})"'
        quiet = self.run(["/usr/bin/sudo", "-v"]) == 0
        if quiet:
            self.run(["/bin/bash", "-c", "NONINTERACTIVE=1 " + installer])
        brew = find_brew()
        if not brew:
            self.say("   Homebrew did not finish with the quiet install; trying the normal one (it will ask you to press RETURN)." if quiet
                     else "   The password was not accepted here; trying Homebrew's normal installer, which asks again.")
            self.run(["/bin/bash", "-c", installer])
            brew = find_brew()
        if not brew:
            sys.exit("Homebrew could not be installed. Install it by hand from https://brew.sh, then run this setup again.")
        put_on_path(brew)
        self.say(f"   ok: Homebrew installed ({brew})")
        return brew

    def docker_up(self):
        self.step(2, "Docker running")
        up = lambda: subprocess.run(["docker", "info"], capture_output=True).returncode == 0 if shutil.which("docker") else False
        if up():
            self.say("   ok: Docker is running")
            return
        self.say("   Docker is not running. Colima starts a small Linux VM for it (first start takes a few minutes).")
        if shutil.which("colima") and (self.dry or self.ask_yes("Run `colima start` now?")):
            self.run(["colima", "start"])

    def environments(self):
        self.step(3, "Python environments, settings file, label image")
        self.say("   Runs ./setup.sh --apply: two isolated Python environments from the pinned lock files, labclaudio.toml from the example,")
        self.say("   and the Docker image the labels are drawn in. Safe to repeat.")
        if self.dry:
            self.run(["./setup.sh"])
        elif self.ask_yes("Go ahead?"):
            self.run(["./setup.sh", "--apply"])

    def discogs(self):
        self.step(4, "Discogs login")
        if self.skip_discogs:
            self.say("   skipped (--skip-discogs). Run the installer again, or set DISCOGS_TOKEN, before using the app.")
            return
        existing = os.environ.get("DISCOGS_TOKEN") or read_token_file(TOKEN_FILE) or read_token_file(OLD_TOKEN_FILE)
        if existing:
            user, msg = check_token(existing)
            if user:
                self.say(f"   ok: a saved token works (Discogs user: {user})")
                if self.dry or self.ask_yes("Keep it?"):
                    self.remember_user(user)
                    self.check_field(user, existing)
                    return
            else:
                self.say(f"   the saved token does not work: {msg}")
        if self.dry:
            self.say(f"   would open {DEVELOPER_PAGE}, ask for your personal access token (typed hidden), check it with Discogs,")
            self.say(f"   save it in {TOKEN_FILE} (only you can read it) and put your username in labclaudio.toml")
            return
        self.say("   The app reads and updates your Discogs collection, so it needs a personal access token.")
        self.say(f"   1) I open {DEVELOPER_PAGE}; log in to Discogs if asked.")
        self.say("   2) Click 'Generate new token' and copy it.")
        self.say("   3) Paste it here (you will not see it as you type).")
        if self.ask_yes("Open the Discogs page in your browser now?"):
            subprocess.run(["open", DEVELOPER_PAGE])
        for attempt in range(3):
            token = getpass.getpass("   Discogs token (Enter to skip): ").strip()
            if not token:
                self.say("   skipped: you can run this installer again later.")
                return
            user, msg = check_token(token)
            if user:
                break
            self.say(f"   {msg}. Try again ({2 - attempt} left).")
        else:
            self.say("   giving up for now; run the installer again when you have the token.")
            return
        self.say(f"   Logged in as {user}.")
        atomic_write(TOKEN_FILE, token_line(token), 0o600)
        os.chmod(CONFIG_DIR, 0o700)
        self.say(f"   token saved in {TOKEN_FILE} (mode 600)")
        self.remember_user(user, token_file=True)
        self.check_field(user, token)

    def remember_user(self, user, token_file=False):
        text = TOML.read_text(encoding="utf-8") if TOML.exists() else (self.root / EXAMPLE).read_text(encoding="utf-8")
        text = set_toml_value(text, "discogs", "user", toml_quote(user))
        if token_file or "token_file" not in text:
            text = set_toml_value(text, "discogs", "token_file", toml_quote(str(TOKEN_FILE)))
        if self.dry:
            self.say(f"   would set [discogs] user = {user!r} in labclaudio.toml")
        else:
            atomic_write(TOML, text)
            self.say("   labclaudio.toml: Discogs user and token file set")

    def check_field(self, user, token):
        found = has_bpm_field(user, token)
        if found:
            self.say("   ok: your collection has a 'BPM' field")
        elif found is False:
            self.say("   Your Discogs collection has no custom field called BPM. Add it once on discogs.com:")
            self.say("   Collection > Customize (top right of your collection) > Add Field > name it BPM, type 'Text'.")
            self.say("   Without it the app still works (BPMs then come from Rekordbox, a file you edit, or the microphone).")

    def label_size(self):
        self.step(5, "Label size")
        self.say("   89x36 = wide label with a BPM scale (printed from the website, recommended);  51x29 = DYMO shelf label.")
        text = TOML.read_text(encoding="utf-8") if TOML.exists() else ""
        if self.dry:
            self.say("   would ask which one to use and write it to labclaudio.toml [labels] format")
            return
        if not TOML.exists():
            self.say("   labclaudio.toml not found yet (step 3 creates it): skipped")
            return
        choice = "89x36"
        if not self.yes:
            a = input("   Which one? [89x36 / 51x29] (Enter = 89x36) ").strip()
            choice = a if a in ("89x36", "51x29") else "89x36"
        atomic_write(TOML, set_toml_value(text, "labels", "format", toml_quote(choice)))
        self.say(f"   format = {choice}")

    def starter(self):
        self.step(6, "Starter data files")
        data = data_dir(self.root)
        files = starter_files(data)
        if not files:
            self.say("   ok: nothing to create")
            return
        self.say(f"   Empty tables (header row only) the app expects to find in {data}: " + ", ".join(str(p.relative_to(data)) for p, _ in files))
        if self.dry or self.ask_yes("Create them?"):
            for p, header in files:
                if self.dry:
                    self.todo.append(f"create {p}")
                    self.say(f"   would create {p}")
                    continue
                p.parent.mkdir(parents=True, exist_ok=True)
                tmp = Path(str(p) + ".tmp")
                with open(tmp, "w", newline="", encoding="utf-8") as f:
                    csv.writer(f).writerow(header)
                os.replace(tmp, p)
                self.say(f"   created {p}")

    def service(self):
        self.step(7, "Background service")
        self.say("   A LaunchAgent starts the local label service at login (it listens on 127.0.0.1:8766, this Mac only).")
        extra = ["--repoint"] if self.repoint else []
        problem = repoint_problem(venvs.live_plist(), self.root, self.repoint)      # the new plist, or the old-named one of an older install
        if problem:
            self.say(f"   ! {problem}")
            if not self.dry:
                return
        if self.dry:
            self.run(["./setup.sh", "--service"] + extra)
        elif self.ask_yes("Install it now?"):
            self.run(["./setup.sh", "--apply", "--service"] + extra)

    def check(self):
        self.step(8, "Final check")
        py = venvs.python("arrivals", self.root / "arrivals")
        if self.dry or not py.exists():
            self.say("   would run doctor.py (needs step 3 first)" if self.dry else "   doctor.py needs step 3 (Python environments): skipped")
            return
        self.run([py, "doctor.py"])
        self.say("\nDone. Open http://127.0.0.1:8766/ to make labels from release IDs.")
        self.say("To use it from the soundClaudio website, open its Settings page and check the 'Labels app address' is http://127.0.0.1:8766.")
        self.say("Run this installer again any time: finished steps are recognised.")

    def go(self):
        self.intro()
        if not self.dry and not self.ask_yes("\nStart?"):
            return
        for s in (self.tools, self.docker_up, self.environments, self.discogs, self.label_size, self.starter, self.service, self.check):
            s()
        if self.dry:
            self.say(f"\nDry run finished: {len(self.todo)} change(s) listed above, nothing was changed.")


def main(argv=None):
    ap = argparse.ArgumentParser(description="labClaudio setup wizard")
    ap.add_argument("--dry-run", action="store_true", help="show what would happen, change nothing")
    ap.add_argument("--skip-discogs", action="store_true", help="do not ask for the Discogs token now")
    ap.add_argument("--yes", action="store_true", help="answer yes to every question (not to the token prompt)")
    ap.add_argument("--repoint", action="store_true", help="allow the service to be moved to this folder if it currently runs from another one")
    a = ap.parse_args(argv)
    Wizard(a.dry_run, a.skip_discogs, a.yes, repoint=a.repoint).go()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit("\nStopped. Nothing half-written: run it again whenever you like.")
