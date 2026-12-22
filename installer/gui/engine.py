"""The work of the click-to-install app, with no user interface in it. Standard library only (plus installer/setup_wizard.py for the Discogs helpers).

An Installer copies the program files and a ready-made Python into the install folder, writes the settings, creates the starter data files and starts
the background service. Then `save_details` stores the user's Discogs token and label size. Everything is idempotent (run it again to repair/update),
files it replaces are backed up first, and nothing outside the install folder, ~/Library/LaunchAgents, ~/.config/soundClaudio/labClaudio,
~/Library/Logs/soundClaudio and the Python environments folder is touched. An install made before the rename (djadmin-labels: old LaunchAgent,
~/.config/djadmin-labels, djadmin.toml) is migrated on the way (migrate.py: timestamped backup, old files kept, old plist archived).
`home` and `no_service` exist so tests can run it without touching the real machine.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
import setup_wizard as W  # noqa: E402  atomic_write, set_toml_value, check_token, has_bpm_field, starter_files, token helpers
import venvs as V  # noqa: E402  names and places (shipped next to this file in the app)
import migrate as M  # noqa: E402  old djadmin-labels install -> labClaudio names

LABEL = V.LABEL
TEMPLATE = f"{V.LABEL}.plist.template"
DEFAULT_DEST = Path.home() / "labClaudio"
STEPS = ["Copying the program files", "Setting up Python", "Writing the settings", "Creating the starter files", "Starting the service", "Checking everything"]


def venv_base(home=None):
    """Where the Python environments live: same place as venvs.py / setup.sh (outside the repo, so iCloud never touches them)."""
    return V.base(Path(home or Path.home()))


def render_plist(template, root, home, venv=None):
    venv = venv if venv is not None else venv_base(home)
    return template.replace("__VENV__", str(venv)).replace("__ROOT__", str(root)).replace("__HOME__", str(home))


class RepointNeeded(RuntimeError):
    """The live service runs from another folder; the user has to choose (keep it, or switch to this folder)."""


class Installer:
    def __init__(self, resources, dest=None, home=None, arch=None, no_service=False, port=8766, repoint=False):
        self.repoint = repoint
        self.keep_current = False                          # the user chose "Keep the current install": leave the live plist alone
        self.res = Path(resources)
        self.dest = Path(dest or DEFAULT_DEST)
        self.home = Path(home or Path.home())
        self.arch = arch or ("arm64" if os.uname().machine == "arm64" else "x86_64")
        self.no_service, self.port = no_service, port
        self.state = {"steps": [{"name": n, "state": "todo"} for n in STEPS], "percent": 0, "error": "", "done": False, "log": [], "repoint": None}

    # -- bookkeeping
    def log(self, msg):
        self.state["log"] = (self.state["log"] + [msg])[-40:]

    def _set(self, i, st, frac=0.0):
        self.state["steps"][i]["state"] = st
        weights = [1, 5, 1, 1, 2, 1]
        done = sum(weights[:i]) + (weights[i] * frac if st == "doing" else (weights[i] if st == "done" else 0))
        self.state["percent"] = int(100 * done / sum(weights))

    def installed(self):
        has_toml = (self.dest / V.TOML_NAME).exists() or (self.dest / V.OLD_TOML_NAME).exists()
        has_env = (self.venv_dir("arrivals") / "bin").exists() or (V.old_base(self.home) / "arrivals" / "bin").exists()
        return has_toml and has_env

    def venv_dir(self, name):
        return venv_base(self.home) / name

    # -- steps
    def copy_code(self):
        """Program files from payload.zip. Existing files are replaced atomically (a copy of each changed one is kept as .bak_<time>)."""
        stamp = time.strftime("%Y%m%d_%H%M%S")
        with zipfile.ZipFile(self.res / "payload.zip") as z:
            names = [n for n in z.namelist() if not n.endswith("/")]
            for k, n in enumerate(names):
                target = self.dest / n
                data = z.read(n)
                target.parent.mkdir(parents=True, exist_ok=True)
                if target.exists():
                    if target.read_bytes() == data:
                        continue
                    shutil.copy2(target, f"{target}.bak_{stamp}")
                tmp = Path(str(target) + ".tmp")
                tmp.write_bytes(data)
                if n.endswith((".command", ".sh")):
                    os.chmod(tmp, 0o755)
                os.replace(tmp, target)
                if k % 20 == 0:
                    self._set(0, "doing", k / len(names))

    def copy_runtime(self):
        """The bundled Python (with the libraries already inside) is placed in the venvs folder (same as setup.sh). Skipped when the same version is already there."""
        src = self.res / f"runtime-{self.arch}"
        dst = self.venv_dir("arrivals")
        dst.parent.mkdir(parents=True, exist_ok=True)
        marker = (src / ".runtime-id").read_text().strip() if (src / ".runtime-id").exists() else "unknown"
        if (dst / ".runtime-id").exists() and (dst / ".runtime-id").read_text().strip() == marker and (dst / "bin" / "python").exists():
            self.log("Python is already up to date")
            return
        if dst.exists() and not (dst / ".runtime-id").exists():
            self.log("Using the existing Python environment (not made by this installer, left untouched)")
            return                                         # e.g. built by setup.sh and used by the running service
        tmp = dst.with_name("arrivals.new")
        if tmp.exists():
            shutil.rmtree(tmp)                             # our own leftover from an interrupted run
        files = sum(len(f) for _, _, f in os.walk(src)) or 1
        done = [0]

        def cp(s, d, **k):
            shutil.copy2(s, d, follow_symlinks=False)
            done[0] += 1
            if done[0] % 200 == 0:
                self._set(1, "doing", done[0] / files)
        shutil.copytree(src, tmp, symlinks=True, copy_function=cp)
        if dst.exists():                                   # an older copy of our own runtime: kept aside, never deleted
            os.replace(dst, dst.with_name(f"arrivals.bak_{time.strftime('%Y%m%d_%H%M%S')}"))
        os.replace(tmp, dst)
        subprocess.run(["xattr", "-dr", "com.apple.quarantine", str(dst)], capture_output=True)    # the venv is outside dest: clear it too
        subprocess.run(["xattr", "-dr", "com.apple.quarantine", str(self.dest)], capture_output=True)   # downloaded zip -> no "unidentified developer" on each file

    def settings(self):
        """Old names first (djadmin.toml, ~/.config/djadmin-labels -> new names, backed up), then the native renderer in labclaudio.toml."""
        M.migrate_config(self.dest, self.home, apply=True, log=self.log)
        toml = self.dest / V.TOML_NAME
        text = toml.read_text(encoding="utf-8") if toml.exists() else (self.dest / V.EXAMPLE_NAME).read_text(encoding="utf-8")
        new = W.set_toml_value(text, "labels", "renderer", W.toml_quote("native"))
        if new != text or not toml.exists():
            W.atomic_write(toml, new)

    def starter(self):
        import csv
        for p, header in W.starter_files(W.data_dir(self.dest, home=self.home)):     # the data folder of this install ([paths] data), not always dest
            p.parent.mkdir(parents=True, exist_ok=True)
            tmp = Path(str(p) + ".tmp")
            with open(tmp, "w", newline="", encoding="utf-8") as f:
                csv.writer(f).writerow(header)
            os.replace(tmp, p)

    def plist_path(self):
        return V.plist_path(self.home)

    def live_plist(self):
        """The plist of the running service: the new one, or the old-named one of an install made before the rename."""
        return V.live_plist(self.home)

    def service(self):
        tpl = self.dest / "launchd" / TEMPLATE                # has __VENV__, like setup.sh uses
        if not tpl.exists():
            tpl = self.dest / "legacy" / TEMPLATE
        want = render_plist(tpl.read_text(encoding="utf-8"), self.dest, self.home)
        M.ensure_log_dir(self.home)                           # launchd does not create the log folder itself
        if self.no_service:
            return
        pl = self.plist_path()
        problem = W.repoint_problem(self.live_plist(), self.dest, self.repoint)
        if problem and self.keep_current:
            self.log("Kept the current service install (not switched)")
            return
        if problem:
            self.state["repoint"] = str(W.plist_root(self.live_plist()))
            raise RepointNeeded(problem)
        old_running = V.old_plist_path(self.home).exists()        # an install made before the rename
        same = pl.exists() and pl.read_text(encoding="utf-8") == want and not old_running
        if not same:
            if pl.exists():
                shutil.copy2(pl, f"{pl}.bak_{time.strftime('%Y%m%d_%H%M%S')}")   # old plist kept so this can be reverted
            W.atomic_write(pl, want)
        if old_running:                                        # new plist written: now stop the old label and archive its plist
            M.retire_old_agent(self.home, apply=True, log=self.log, run=subprocess.run)
        uid = str(os.getuid())
        loaded = subprocess.run(["launchctl", "print", f"gui/{uid}/{LABEL}"], capture_output=True).returncode == 0
        if same and loaded:
            subprocess.run(["launchctl", "kickstart", "-k", f"gui/{uid}/{LABEL}"], capture_output=True)
        else:                                                  # new plist, or an up-to-date plist whose service never got loaded
            subprocess.run(["launchctl", "bootout", f"gui/{uid}/{LABEL}"], capture_output=True)
            if subprocess.run(["launchctl", "bootstrap", f"gui/{uid}", str(pl)], capture_output=True).returncode:
                subprocess.run(["launchctl", "load", "-w", str(pl)], capture_output=True)   # older launchctl

    def ping(self, tries=30):
        for _ in range(tries):
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/ping", timeout=2) as r:
                    return V.is_our_ping(json.load(r))
            except Exception:
                time.sleep(1)
        return False

    def verify(self):
        if self.no_service:
            return
        if not self.ping():
            raise RuntimeError(f"The labels service did not start. See {V.log_file(self.home)}")

    def run_all(self):
        fns = [self.copy_code, self.copy_runtime, self.settings, self.starter, self.service, self.verify]
        try:
            for i, fn in enumerate(fns):
                self._set(i, "doing")
                fn()
                self._set(i, "done")
            self.state["done"] = True
        except Exception as e:
            self.state["error"] = f"{e.__class__.__name__}: {e}"
            for s in self.state["steps"]:
                if s["state"] == "doing":
                    s["state"] = "failed"

    # -- the user's details
    def check_token(self, token):
        """-> {"ok", "user", "message", "bpm_field"}; asks Discogs who the token belongs to."""
        user, msg = W.check_token(token.strip())
        if not user:
            return {"ok": False, "user": "", "message": msg, "bpm_field": None}
        return {"ok": True, "user": user, "message": f"Logged in as {user}", "bpm_field": W.has_bpm_field(user, token.strip())}

    def save_details(self, token, user, fmt):
        """Token -> ~/.config/soundClaudio/labClaudio/discogs.yaml (mode 600); user, token path and label size -> labclaudio.toml; service restarted."""
        cfg = V.config_dir(self.home)
        tokfile = cfg / V.TOKEN_NAME
        if token:
            W.atomic_write(tokfile, W.token_line(token.strip()), 0o600)
            os.chmod(cfg, 0o700)
        toml = self.dest / V.TOML_NAME
        if not toml.exists() and (self.dest / V.OLD_TOML_NAME).exists():
            toml = self.dest / V.OLD_TOML_NAME             # not migrated yet (should not happen after settings()): keep using it
        label = LABEL
        if self.keep_current:                              # the live service runs from the old folder: its toml gets the settings
            live = W.plist_root(self.live_plist())
            label = V.live_label(self.home)
            for name in (V.TOML_NAME, V.OLD_TOML_NAME):
                if live and (live / name).exists():
                    toml = live / name
                    break
        text = toml.read_text(encoding="utf-8")
        if user:
            text = W.set_toml_value(text, "discogs", "user", W.toml_quote(user))
        if token:
            text = W.set_toml_value(text, "discogs", "token_file", W.toml_quote(str(tokfile)))
        if fmt in ("89x36", "51x29"):
            text = W.set_toml_value(text, "labels", "format", W.toml_quote(fmt))
        W.atomic_write(toml, text)
        if not self.no_service:
            subprocess.run(["launchctl", "kickstart", "-k", f"gui/{os.getuid()}/{label}"], capture_output=True)
            if not self.ping():
                raise RuntimeError(f"The service did not restart. See {V.log_file(self.home)}")

    def install_mic(self, on_line):
        """Optional: the microphone BPM measuring (bpm-listen/.venv + pinned libraries, a few hundred MB). on_line(text) gets pip's output."""
        py = self.venv_dir("arrivals") / "bin" / "python"
        venv = self.venv_dir("bpm-listen")
        if not (venv / "bin" / "python").exists():
            subprocess.run([str(py), "-m", "venv", str(venv)], check=True)
        p = subprocess.Popen([str(venv / "bin" / "python"), "-m", "pip", "install", "--disable-pip-version-check", "-r",
                              str(self.dest / "legacy" / "requirements-bpm.txt")], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        for line in p.stdout:
            on_line(line.strip())
        if p.wait():
            raise RuntimeError("The microphone packages did not install (the rest works without them)")
