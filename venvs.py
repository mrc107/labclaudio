"""Names and places of labClaudio on this Mac, in one spot, plus where the Python environments live.

    import venvs
    venvs.python("arrivals")                       # .../venvs/arrivals/bin/python
    venvs.python("bpm-listen", legacy=BPM_FOLDER)  # falls back to an older environment while it is still there
    venvs.config_dir()                             # ~/.config/soundClaudio/labClaudio
    venvs.LABEL, venvs.plist_path()                # the LaunchAgent

The environments live in ~/Library/Application Support/soundClaudio/labClaudio/venvs (outside the repo, so iCloud or any
folder sync never offloads or renames them), or in $LABCLAUDIO_VENVS when it is set. setup.sh uses the same default.

The app was called "djadmin-labels" before. The OLD_* names below are only READ, as a fallback, so an install made with an
older version keeps working until migrate.py has copied it over to the new names.

Standard library only and no tomllib, so any Python 3 can import it, including the installer running on the system Python.
"""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent

APP = "labClaudio"                                   # the /ping "app" value. NOT the product name any more: the tracker's Etichette hook and
                                                     # every released app look for exactly this, so it stays (the labels part of soundClaudio)
PRODUCT = "soundClaudio"                             # the name users see on the Mac app (bundle, window, menus, zips)
APP_ALIASES = ["djadmin-labels"]                     # older names of the same app (still accepted from /ping). NOT soundClaudio: that is the
                                                     # umbrella name, and a future hub/tracker service must never be taken for the labels service
FEATURES = ["labels"]                                # /ping "features" (additive, 0.3.0): what this service does inside soundClaudio
LABEL = "local.soundclaudio.labclaudio"              # LaunchAgent label (plist file name = LABEL + ".plist")
OLD_LABEL = "local.djadmin.labels"
TOML_NAME = "labclaudio.toml"                        # settings file in the install folder (git-ignored)
EXAMPLE_NAME = "labclaudio.example.toml"
OLD_TOML_NAME = "djadmin.toml"
TOKEN_NAME = "discogs.yaml"

DEFAULT = "~/Library/Application Support/soundClaudio/labClaudio/venvs"
OLD_DEFAULT = "~/Library/Application Support/labClaudio/venvs"


def _home(home=None):
    return Path(home) if home else Path.home()


def app_support(home=None):
    return _home(home) / "Library" / "Application Support" / "soundClaudio" / "labClaudio"


def config_dir(home=None):
    """Discogs token (discogs.yaml) and other per-user settings; mode 700."""
    return _home(home) / ".config" / "soundClaudio" / "labClaudio"


def old_config_dir(home=None):
    return _home(home) / ".config" / "djadmin-labels"


def log_dir(home=None):
    return _home(home) / "Library" / "Logs" / "soundClaudio"


def log_file(home=None):
    return log_dir(home) / "labclaudio.log"


def plist_path(home=None):
    return _home(home) / "Library" / "LaunchAgents" / f"{LABEL}.plist"


def old_plist_path(home=None):
    return _home(home) / "Library" / "LaunchAgents" / f"{OLD_LABEL}.plist"


def live_plist(home=None):
    """The LaunchAgent plist that runs the service now: the new one, else the old-named one, else (none yet) the new path."""
    new, old = plist_path(home), old_plist_path(home)
    return old if (not new.exists() and old.exists()) else new


def live_label(home=None):
    return OLD_LABEL if live_plist(home) == old_plist_path(home) else LABEL


def toml_file(root=ROOT, home=None):
    """The settings file to read: <root>/labclaudio.toml, else ~/.config/soundClaudio/labClaudio/labclaudio.toml,
    else the old <root>/djadmin.toml; when none exists, <root>/labclaudio.toml (where setup writes it)."""
    root = Path(root)
    for p in (root / TOML_NAME, config_dir(home) / TOML_NAME, root / OLD_TOML_NAME):
        if p.exists():
            return p
    return root / TOML_NAME


def token_file(home=None):
    """Where the installers keep the Discogs token. Reading falls back to the old folder (see token_paths)."""
    return config_dir(home) / TOKEN_NAME


def token_paths(home=None):
    """Token files to look in, newest name first."""
    return [config_dir(home) / TOKEN_NAME, old_config_dir(home) / TOKEN_NAME]


def is_our_ping(reply):
    """True if a /ping JSON reply comes from this app (new name, or an older install that still says "djadmin-labels")."""
    if not isinstance(reply, dict):
        return False
    names = {reply.get("app")} | set(reply.get("aliases") or [])
    return bool(names & ({APP} | set(APP_ALIASES)))


def base(home=None):
    """The folder that holds one environment per tool (new place; created there by setup.sh and the installers)."""
    env = os.environ.get("LABCLAUDIO_VENVS")
    if env:
        return Path(env).expanduser()
    return app_support(home) / "venvs" if home else Path(DEFAULT).expanduser()


def old_base(home=None):
    return _home(home) / "Library" / "Application Support" / "labClaudio" / "venvs" if home else Path(OLD_DEFAULT).expanduser()


def python(name, legacy=None):
    """The Python of environment `name` ("arrivals" or "bpm-listen").
    Order: the new environment if it exists; else the one in the old venvs folder (not when $LABCLAUDIO_VENVS is set);
    else the old in-repo `<legacy>/.venv`; else the new path (so error messages point at where setup.sh will create it).
    `legacy` defaults to ROOT/name. A half-built new environment still wins: re-run ./setup.sh --apply to repair it.
    The Mac app has no environments: its launcher sets $LABCLAUDIO_BPM_PYTHON to its own Python (librosa included)."""
    if name == "bpm-listen" and os.environ.get("LABCLAUDIO_BPM_PYTHON"):
        return Path(os.environ["LABCLAUDIO_BPM_PYTHON"])
    new = base() / name / "bin" / "python"
    candidates = [new]
    if not os.environ.get("LABCLAUDIO_VENVS"):
        candidates.append(old_base() / name / "bin" / "python")
    candidates.append(Path(legacy if legacy is not None else ROOT / name) / ".venv" / "bin" / "python")
    for p in candidates:
        if p.exists():
            return p
    return new
