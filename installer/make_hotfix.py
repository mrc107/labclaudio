#!/usr/bin/env python3
"""Build a one-file fix for a tester: <build folder>/labClaudio-fix-<label>.command (build folder: ~/Library/Caches/soundClaudio-build/dist, or $SOUNDCLAUDIO_BUILD_DIR, or --out DIR)

    python3 installer/make_hotfix.py --label 0.1.10-pre arrivals/arrivals.py arrivals/labels_server.py

The .command file carries the listed program files inside it (base64 + SHA-256). The tester runs ONE line in Terminal:

    bash ~/Downloads/labClaudio-fix-<label>.command

and it, with no questions:
  1. finds the install from the LaunchAgent (works for the app install and the legacy install);
  2. backs up each file it replaces (<file>.bak_<time>), checks the new files compile with the install's own Python;
  3. swaps them in (atomic rename) and restarts the service;
  4. if the service does not answer within 30 s, puts the old files back and restarts again (nothing is left broken);
  5. runs the checks (ping, the BPM editor request, restarts, log lines, crash reports) and writes a report on the Desktop,
     opened in TextEdit, to send back. The report holds no token and no settings file.

    bash labClaudio-fix-<label>.command --undo     puts the newest backups back.
Standard library only. Only program files go in: never data or settings.
"""
import argparse
import base64
import hashlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_dir import default_out  # noqa: E402  the one shared build folder
ALLOWED_PREFIXES = ("arrivals/", "installer/", "legacy/", "wide89/release/", "shelf/")
FORBIDDEN = (".csv", ".toml", ".yaml", ".json", ".db", ".pdf", ".xlsx")

HEADER = r'''#!/bin/bash
# labClaudio fix __LABEL__ : swaps in fixed program files, restarts the service, runs the checks, writes a report.
# Run:  bash ~/Downloads/labClaudio-fix-__LABEL__.command        Undo:  bash ~/Downloads/labClaudio-fix-__LABEL__.command --undo
set -u
LABEL=${LABCLAUDIO_FIX_LABEL:-local.soundclaudio.labclaudio}     # the overrides are for testing the fix itself
PORT=${LABCLAUDIO_FIX_PORT:-8766}
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
STAMP=$(date +%Y%m%d_%H%M%S)
REPORT="$HOME/Desktop/labClaudio-report-$STAMP.txt"
say() { echo "$*"; echo "$*" >> "$REPORT"; }
fail() { say "STOPPED: $*"; open -e "$REPORT" 2>/dev/null; exit 1; }
: > "$REPORT"
say "labClaudio fix __LABEL__  -  $(date)"
say "macOS $(sw_vers -productVersion)  $(uname -m)  $(sysctl -n machdep.cpu.brand_string 2>/dev/null)"

[ -f "$PLIST" ] || fail "no labClaudio background service found ($PLIST). Is labClaudio installed?"
SERVER=$(/usr/libexec/PlistBuddy -c "Print :ProgramArguments:1" "$PLIST" 2>/dev/null)
PY=$(/usr/libexec/PlistBuddy -c "Print :ProgramArguments:0" "$PLIST" 2>/dev/null)
case "$SERVER" in */arrivals/labels_server.py) ;; *) fail "unexpected service setup: $SERVER";; esac
APP=$(dirname "$(dirname "$SERVER")")
[ -x "$PY" ] || fail "the service's Python is missing: $PY"
say "install folder: $APP"

ping_version() { curl -s -m 5 http://127.0.0.1:$PORT/ping | sed -n 's/.*"version": *"\([^"]*\)".*/\1/p'; }
restart() { launchctl kickstart -k "gui/$(id -u)/$LABEL" >/dev/null 2>&1 || { launchctl unload "$PLIST" 2>/dev/null; launchctl load -w "$PLIST"; }; }
wait_up() { for i in $(seq 1 30); do v=$(ping_version); [ -n "$v" ] && { echo "$v"; return 0; }; sleep 1; done; return 1; }

if [ "${1:-}" = "--undo" ]; then
  for f in __FILES__; do
    b=$(ls -t "$APP/$f".bak_* 2>/dev/null | head -1)
    [ -n "$b" ] && cp -p "$b" "$APP/$f.tmp_undo" && mv -f "$APP/$f.tmp_undo" "$APP/$f" && say "restored $f from $(basename "$b")"
  done
  restart; say "service version now: $(wait_up || echo 'not answering')"; open -e "$REPORT"; exit 0
fi

say "version before: $(ping_version || true)"
WORK=$(mktemp -d)
'''

FILE_BLOCK = r'''# ---- __REL__
mkdir -p "$WORK/$(dirname "__REL__")"
base64 -D > "$WORK/__REL__" <<'__EOF_MARK__'
__B64__
__EOF_MARK__
[ "$(shasum -a 256 "$WORK/__REL__" | cut -d' ' -f1)" = "__SHA__" ] || fail "__REL__: damaged copy (checksum), download the fix again"
[ "__REL__" = VERSION ] || [ -f "$APP/__REL__" ] || fail "__REL__ not found in $APP: different labClaudio version?"
'''

FOOTER = r'''
for f in __FILES__; do
  case "$f" in *.py) "$PY" -c "import ast,sys; ast.parse(open(sys.argv[1]).read())" "$WORK/$f" 2>>"$REPORT" || fail "$f does not load with this Mac's Python";; esac
done
for f in __FILES__; do
  [ -f "$APP/$f" ] || : > "$APP/$f"
  cp -p "$APP/$f" "$APP/$f.bak_$STAMP" || fail "could not back up $f"
  cp "$WORK/$f" "$APP/$f.tmp_fix" && mv -f "$APP/$f.tmp_fix" "$APP/$f" || fail "could not write $f"
  say "updated $f   (backup: $f.bak_$STAMP)"
done
rm -rf "$WORK"
restart
if ! V=$(wait_up); then
  say "the service did not come back: putting the old files back"
  for f in __FILES__; do mv -f "$APP/$f.bak_$STAMP" "$APP/$f"; done
  restart; say "service after undo: $(wait_up || echo 'not answering')"
  fail "fix not applied (old version restored)"
fi
say "version now: $V"

say ""
say "== check 1: the BPM editor request (up to 2 minutes)"
OUT=$(curl -s -m 120 -w '\nHTTP %{http_code}' "http://127.0.0.1:$PORT/bpm/tracks?ids=249504")
say "$(echo "$OUT" | tail -1)    $(echo "$OUT" | sed '$d' | head -c 300)"
say ""
say "== check 2: service restarts (runs) and last exit"
say "$(launchctl print "gui/$(id -u)/$LABEL" 2>/dev/null | grep -E 'runs|last exit|state =' | head -5)"
say ""
say "== check 3: log, last 40 lines"
say "$(tail -40 "$HOME/Library/Logs/soundClaudio/labclaudio.log" 2>/dev/null)"
say ""
say "== check 4: crash reports from today"
say "$(ls -lt "$HOME/Library/Logs/DiagnosticReports" 2>/dev/null | grep -i python | head -5)"
say ""
say "done. Send this file back: $REPORT"
open -e "$REPORT"
'''


def build(files, label, out_dir=None, root=ROOT):
    rels = []
    for f in files:
        rel = Path(f).as_posix()
        if not rel.startswith(ALLOWED_PREFIXES) or rel.endswith(FORBIDDEN) or ".." in rel:
            raise SystemExit(f"{rel}: only program files may go into a fix")
        if not (root / rel).is_file():
            raise SystemExit(f"{rel}: not found")
        rels.append(rel)
    blocks = []
    rels.append("VERSION")                      # /ping then reports the fix label, so nobody wonders which code runs
    for rel in rels:
        data = (label + "\n").encode() if rel == "VERSION" else (root / rel).read_bytes()
        b64 = base64.encodebytes(data).decode().strip()
        blocks.append(FILE_BLOCK.replace("__REL__", rel).replace("__SHA__", hashlib.sha256(data).hexdigest())
                      .replace("__B64__", b64).replace("__EOF_MARK__", "LABCLAUDIO_EOF_" + hashlib.sha256(rel.encode()).hexdigest()[:8]))
    files_word = " ".join(rels)
    text = (HEADER + "".join(blocks) + FOOTER).replace("__LABEL__", label).replace("__FILES__", files_word)
    out = Path(out_dir or default_out()) / f"labClaudio-fix-{label}.command"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text)
    out.chmod(0o755)
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--label", required=True)
    ap.add_argument("--out", help=f"output folder (default {default_out()})")
    ap.add_argument("files", nargs="+")
    a = ap.parse_args()
    print(build(a.files, a.label, a.out))
