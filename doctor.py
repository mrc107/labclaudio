#!/usr/bin/env python3
"""doctor: checks that labClaudio can run on this machine. Read-only: it changes nothing and prints no secrets.

    ./doctor.py            exit code 1 if a required check fails (optional ones only warn)
"""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import labclaudio_config as C  # noqa: E402
import venvs  # noqa: E402

rows = []   # (status, name, detail)


def check(name, ok, detail="", fix="", required=True):
    rows.append(("ok" if ok else ("FAIL" if required else "warn"), name, detail if ok else (fix or detail)))
    return ok


def run(cmd, timeout=15):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stdout + p.stderr).strip()
    except Exception as e:
        return 1, str(e)


def venv_has(folder, module, legacy=None):
    py = venvs.python(folder, legacy)
    if not py.exists():
        return False, f"environment {folder} missing ({py.parent.parent})"
    # find_spec checks that the package is installed without importing it (importing pyrekordbox is slow)
    code, out = run([str(py), "-c", f"import importlib.util,sys;sys.exit(0 if importlib.util.find_spec('{module}') else 1)"])
    return code == 0, f"{module} not installed in {py.parent.parent}" if code else f"{module} installed ({py.parent.parent})"


# ---- core ----
check("Python 3.11+", sys.version_info >= (3, 11), sys.version.split()[0], "tomllib needs Python 3.11 or newer")
check("settings file", C.FILE.exists(), str(C.FILE.name if C.FILE.parent == ROOT else C.FILE),
      f"missing: cp {venvs.EXAMPLE_NAME} {venvs.TOML_NAME} (defaults are used meanwhile)", required=False)
if C.FILE.name == venvs.OLD_TOML_NAME:
    check("settings file name", False, "", f"still the old name {venvs.OLD_TOML_NAME}: ./setup.sh --apply copies it to {venvs.TOML_NAME}", required=False)
check("Discogs user set", bool(os.environ.get("DISCOGS_USER") or C.get("discogs", "user")), C.get("discogs", "user") or "env",
      f"set [discogs] user in {venvs.TOML_NAME}")
tok_file = C.path("discogs", "token_file")
has_tok = bool(os.environ.get("DISCOGS_TOKEN")) or (tok_file.exists() and "discogs_token" in tok_file.read_text())
check("Discogs token", has_tok, "found (not shown)", f"set DISCOGS_TOKEN or add `discogs_token:` to {tok_file}")
NATIVE = C.get("labels", "renderer") == "native"      # old Macs: labels drawn by this Python, no Docker (legacy/README.md)
ok, d = venv_has("arrivals", "pyrekordbox")
check("labels environment (arrivals)", ok or NATIVE, d, "./setup.sh --apply", required=not NATIVE)
if not NATIVE:
    check("uv installed", shutil.which("uv") is not None, "found", "brew install uv", required=False)

# ---- label rendering ----
if NATIVE:
    for mod in ("reportlab", "PIL", "fontTools", "openpyxl"):
        check(f"native renderer: {mod}", venv_has("arrivals", mod)[0], "installed", "python3 legacy/legacy_wizard.py")
    fonts = ROOT / "legacy" / "fonts"
    check("native renderer: bundled fonts", (fonts / "truetype" / "freefont" / "FreeSans.ttf").exists(), "found", "legacy/fonts is incomplete")
else:
    has_docker = shutil.which("docker") is not None
    code, _ = run(["docker", "info"]) if has_docker else (1, "")
    check("Docker running (labels are rendered in a container)", code == 0, "running", "brew install docker colima; colima start")
    if code == 0:
        img = C.get("labels", "docker_image")
        check(f"image {img}", run(["docker", "image", "inspect", img])[0] == 0, "present", "./setup.sh --apply")
print(f"   data folder: {C.DATA}" + ("" if C.DATA == ROOT else "  (LABCLAUDIO_DATA or [paths] data)"))
recs = C.newest_records(C.DATA)
check("records file", recs is not None, recs.name if recs else "", "no records_vN.csv: run arrivals.py run, or import your collection")
check("shelf plan", (C.DATA / "shelf" / "shelf_plan.csv").exists(), "found", "missing shelf/shelf_plan.csv", required=False)

# ---- BPM sources ----
check("Rekordbox database", C.path("paths", "rekordbox_db").exists(), "found (read-only use)",
      f"{C.path('paths', 'rekordbox_db')} not found: BPMs from Rekordbox are skipped", required=False)
ok, d = venv_has("bpm-listen", "librosa", C.path("paths", "bpm_listen"))
check("record-a-BPM tool (bpm-listen)", ok, d, "./setup.sh --apply", required=False)
bl_py = venvs.python("bpm-listen", C.path("paths", "bpm_listen"))
if bl_py.exists():
    code, out = run([str(bl_py), "-c", "import sounddevice as s;print(sum(1 for d in s.query_devices() if d['max_input_channels']>0))"])
    check("audio inputs (microphone / line-in)", code == 0 and out.split()[-1:] not in ([], ["0"]), f"{out.split()[-1] if out else '?'} input device(s)",
          "no input device found", required=False)

# ---- printer ----
code, out = run(["lpstat", "-p"])
check("a printer is configured", code == 0 and "printer" in out, out.splitlines()[0] if out else "", "no printer found by lpstat", required=False)

# ---- service ----
port = C.get("service", "port")
try:
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/ping", timeout=3) as r:
        j = json.loads(r.read())
    check(f"labels service on :{port}", venvs.is_our_ping(j), f"{j.get('app')} version {j.get('version')}, api {j.get('api')}, {','.join(j.get('capabilities', []))}",
          f"answers but is not {venvs.APP}")
except Exception:
    check(f"labels service on :{port}", False, "", "not running: ./setup.sh --apply --service", required=False)
check("LaunchAgent (starts at login)", venvs.plist_path().exists(), f"installed ({venvs.LABEL})", "./setup.sh --apply --service", required=False)
if venvs.old_plist_path().exists():
    check("old LaunchAgent name", False, "", f"{venvs.old_plist_path()} is left from before the rename: ./setup.sh --apply --service moves it",
          required=False)

# ---- report ----
w = max(len(n) for _, n, _ in rows)
for st, n, d in rows:
    print(f"{ {'ok': '✓', 'FAIL': '✗', 'warn': '!'}[st] } {n:<{w}}  {d}")
bad = [n for st, n, _ in rows if st == "FAIL"]
print(f"\n{len(rows) - len(bad)}/{len(rows)} fine" + (f"; required problems: {', '.join(bad)}" if bad else "; nothing required is missing"))
sys.exit(1 if bad else 0)
