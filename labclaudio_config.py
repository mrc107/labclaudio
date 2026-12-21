"""Settings that differ per person or per machine, in one place.

Reads `labclaudio.toml` from the repo root (git-ignored; copy `labclaudio.example.toml` and edit). If that is missing it
reads ~/.config/soundClaudio/labClaudio/labclaudio.toml, then the old name `djadmin.toml` (installs made before the rename;
setup.sh and the installers copy it to the new name). A missing file or key falls back to the defaults below, so the tools
still start on a fresh checkout. Standard library only (tomllib, Python 3.11+). Names and places: venvs.py.

    import labclaudio_config as C
    C.get("service", "port")           # a value
    C.path("paths", "rekordbox_db")    # a Path: ~ expanded, relative paths are relative to the repo root
"""
import re
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import venvs  # noqa: E402  the one place that names files and folders (labclaudio.toml, with djadmin.toml as fallback)

FILE = venvs.toml_file(ROOT)

DEFAULTS = {
    "discogs": {
        "user": "",                                   # your Discogs username (required for collection calls)
        "token_file": "~/.config/soundClaudio/labClaudio/discogs.yaml",   # used when the DISCOGS_TOKEN environment variable is not set
        "user_agent": "labClaudio/1.0 +local",
    },
    "paths": {
        "rekordbox_db": "~/Library/Pioneer/rekordbox/master.db",
        "sheet": "labels_sheet.xlsx",                 # optional .xlsx with hand-edited names; labels still print when the file is missing
        "bpm_listen": "bpm-listen",                   # folder with bpm_listen.py and its own .venv
    },
    "service": {
        "port": 8766,                                 # labels service
        "dashboard_port": 8765,
        "generator": "",                              # "" = the one of [labels] format; set a module name to force another
    },
    "integration": {
        # extra browser origins allowed to call the service, exact match, e.g. ["https://hub.example.com"].
        # Always allowed: the service's own pages (127.0.0.1 / localhost). Apps Script pages are opt-in, see script_hosts.
        "allowed_origins": [],
        # Google Apps Script pages that may call the service. Empty (default) = none: anyone can host a page there.
        # Pin the exact sandbox host, e.g. ["n-abc123-0lu-script.googleusercontent.com"] (the browser console shows it as the
        # page's origin), or ["*"] to allow any Apps Script page to read (adding to the collection always needs a pinned host).
        "script_hosts": [],
        # sites that may only READ GET /ping (e.g. a hub page that shows the app's version), exact origins,
        # e.g. ["https://hub.example.com"]. Nothing else is allowed to them.
        "site_origins": [],
    },
    "labels": {
        "renderer": "docker",                         # "docker" (the labels-render image) or "native" (this Python + the fonts in legacy/fonts: old Macs)
        "docker_image": "labels-render",
        "new_section": "New arrivals",                # shelf-plan cube that receives new records
        "old_section": "Latest labels",               # shelf-plan cube for older releases labelled from the Collection page
        "format": "89x36",                            # label size printed by the make-labels page: "89x36" (info label with the BPM scale) or "51x29" (shelf label)
    },
}


def load(path=FILE):
    """Defaults overlaid with the TOML file (unknown keys are kept, a missing file is fine)."""
    cfg = {k: dict(v) for k, v in DEFAULTS.items()}
    if Path(path).exists():
        with open(path, "rb") as fh:
            for section, vals in tomllib.load(fh).items():
                cfg.setdefault(section, {}).update(vals if isinstance(vals, dict) else {})
    return cfg


CFG = load()


def get(section, key):
    return CFG[section][key]


def path(section, key):
    """A configured path as a Path: `~` expanded, relative paths resolved against the repo root."""
    p = Path(str(get(section, key))).expanduser()
    return p if p.is_absolute() else ROOT / p


# What each label size needs: the layout module, the folder it lives in (relative to the repo), and whether the BPM goes on
# its own second label (51x29) or on the label itself (89x36, a scale along the top edge).
FORMATS = {
    "89x36": {"width": 89, "height": 36, "generator": "make_labels_info89", "release_dir": "wide89/release",
              "bpm_separate": True, "bpm_generator": "bpm_label89"},
    "51x29": {"width": 51, "height": 29, "generator": "make_labels_v15", "release_dir": "wide89/release",
              "bpm_separate": True, "bpm_generator": "bpm_label"},
}


def label_format(cfg=None):
    """The chosen label size as a dict (name, width, height, generator, release_dir, bpm_separate). Unknown name = clear error."""
    cfg = cfg or CFG
    name = str(cfg["labels"]["format"])
    if name not in FORMATS:
        raise SystemExit(f"[labels] format = {name!r} is not one of {', '.join(FORMATS)}")
    f = dict(FORMATS[name], name=name)
    if cfg["service"].get("generator"):
        f["generator"] = cfg["service"]["generator"]
    return f


def newest_records(root=ROOT):
    """The highest-numbered records_vN.csv in root (a number, not text: v11 beats v9), or None. Shared by doctor.py and arrivals."""
    files = [(int(m.group(1)), p) for p in Path(root).glob("records_v*.csv")
             if (m := re.fullmatch(r"records_v(\d+)\.csv", p.name))]
    return max(files)[1] if files else None
