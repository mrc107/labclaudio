#!/usr/bin/env bash
# labClaudio setup. Safe to run twice. Without --apply it only shows what it would do.
#   ./setup.sh             preview
#   ./setup.sh --apply     do it
#   ./setup.sh --apply --service   also install/refresh the LaunchAgent (service starts at login)
#   --repoint                      allow --service to move a service that runs from ANOTHER install folder to this one
# An install made before the rename (djadmin-labels) is migrated: djadmin.toml -> labclaudio.toml, ~/.config/djadmin-labels ->
# ~/.config/soundClaudio/labClaudio, and with --service the old LaunchAgent local.djadmin.labels is stopped and its plist archived
# (migrate.py; backups in ~/.config/soundClaudio/labClaudio/migrated-<time>/; old files and old environments are kept).
set -euo pipefail
cd "$(dirname "$0")"
ROOT="$PWD"
APPLY=0; SERVICE=0; REPOINT=0
for a in "$@"; do case "$a" in --apply) APPLY=1;; --service) SERVICE=1;; --repoint) REPOINT=1;; *) echo "unknown option $a"; exit 2;; esac; done

step() { printf '\n== %s\n' "$1"; }
do_() { if [ "$APPLY" = 1 ]; then echo "+ $*"; "$@"; else echo "would run: $*"; fi; }
have() { command -v "$1" >/dev/null 2>&1; }

step "tools"
for t in uv docker; do have "$t" && echo "ok: $t" || echo "MISSING: $t  (brew install $t$( [ "$t" = docker ] && echo ' colima'))"; done
have uv || { echo "install uv first, then rerun"; exit 1; }

# Python environments live outside the repo (never synced/offloaded by iCloud). Same default as venvs.py.
# The old folder (~/Library/Application Support/labClaudio/venvs) is left alone: archive it once the service runs from the new one.
VENVS="${LABCLAUDIO_VENVS:-$HOME/Library/Application Support/soundClaudio/labClaudio/venvs}"
case "$VENVS$ROOT" in *[\#\&\\]*) echo "unsupported character (# & or \\) in $VENVS or $ROOT"; exit 1;; esac
venv() {   # venv <name> <lock>   -> "$VENVS/<name>"
  local d="$VENVS/$1"
  if [ -x "$d/bin/python" ]; then echo "ok: $d exists"; else do_ mkdir -p "$VENVS"; do_ uv venv -q --python 3.12 "$d"; fi
  if [ -x "$d/bin/python" ] || [ "$APPLY" = 0 ]; then do_ uv pip install -q --python "$d/bin/python" -r "$2"; fi
  [ -d "$1/.venv" ] && echo "note: old $1/.venv can be archived once the service runs from $d (./setup.sh --apply --service)"
  return 0
}
step "Python environment: labels / arrivals";           venv arrivals arrivals/requirements.lock.txt
step "Python environment: bpm-listen (record BPMs)";    venv bpm-listen bpm-listen/requirements.lock.txt

# any Python 3 runs migrate.py (standard library only)
PYM="$VENVS/arrivals/bin/python"; [ -x "$PYM" ] || PYM="$(command -v python3 || true)"
migrate() { if [ -z "$PYM" ]; then echo "no python3 found: skipping migrate.py $1"; return 0; fi
            if [ "$APPLY" = 1 ]; then "$PYM" migrate.py "$1" --apply; else "$PYM" migrate.py "$1"; fi; }

step "settings file"
migrate config                         # djadmin.toml / ~/.config/djadmin-labels from an older install -> new names (backed up)
if [ -f labclaudio.toml ]; then echo "ok: labclaudio.toml exists"
elif [ -f djadmin.toml ] && [ "$APPLY" = 0 ]; then echo "would copy djadmin.toml to labclaudio.toml (see above)"
else do_ cp labclaudio.example.toml labclaudio.toml; echo "edit labclaudio.toml: at least [discogs] user"; fi

step "label generator image (Docker)"
if have docker && docker image inspect labels-render >/dev/null 2>&1; then echo "ok: image labels-render exists"
elif have docker && docker info >/dev/null 2>&1; then do_ docker build -q -t labels-render arrivals/docker
else echo "Docker is not running (colima start), skipping the image"; fi

step "LaunchAgent (service at login)"
LABEL="local.soundclaudio.labclaudio"                       # same names as venvs.py
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
OLD_PLIST="$HOME/Library/LaunchAgents/local.djadmin.labels.plist"   # before the rename
LIVE="$PLIST"; [ ! -f "$PLIST" ] && [ -f "$OLD_PLIST" ] && LIVE="$OLD_PLIST"
RENDERED="$(sed -e "s#__VENV__#$VENVS#g" -e "s#__ROOT__#$ROOT#g" -e "s#__HOME__#$HOME#g" launchd/$LABEL.plist.template)"
LOADED=0; launchctl print "gui/$(id -u)/$LABEL" >/dev/null 2>&1 && LOADED=1   # an up to date plist is no use if the service never got loaded
if [ -f "$PLIST" ] && [ "$(cat "$PLIST")" = "$RENDERED" ] && [ ! -f "$OLD_PLIST" ] && [ "$LOADED" = 1 ]; then echo "ok: $PLIST is up to date and the service is loaded"
elif [ "$SERVICE" = 0 ]; then
  if [ -f "$OLD_PLIST" ]; then echo "the service still runs under the old name ($OLD_PLIST); add --service to move it to $LABEL"
  else echo "not installed or different; add --service to install it"; fi
else
  if [ -f "$LIVE" ] && [ "$REPOINT" = 0 ]; then
    CUR="$(plutil -extract ProgramArguments.1 raw -o - "$LIVE" 2>/dev/null || true)"; CUR="${CUR%/arrivals/labels_server.py}"
    if [ -n "$CUR" ] && [ "$CUR" != "$ROOT" ]; then
      echo "Refusing to repoint the service: $LIVE runs from $CUR, not $ROOT. Add --repoint if that is really what you want."; exit 3
    fi
  fi
  [ -f "$PLIST" ] && do_ cp "$PLIST" "$PLIST.bak_$(date +%Y%m%d_%H%M%S)"
  if [ "$APPLY" = 1 ]; then printf '%s\n' "$RENDERED" > "$PLIST.tmp" && mv "$PLIST.tmp" "$PLIST"; echo "+ wrote $PLIST"
    mkdir -p "$HOME/Library/Logs/soundClaudio"                  # launchd does not create the log folder
    migrate agent                                               # old label: stop it, archive its plist (no-op when there is none)
    launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
    launchctl bootstrap "gui/$(id -u)" "$PLIST"
  else echo "would write $PLIST and load it"; migrate agent; fi
fi

step "next"
echo "./doctor.py          check everything (read-only)"
[ "$APPLY" = 1 ] || echo "this was a preview: rerun with --apply"
