#!/bin/bash
# Double-click: opens Terminal and starts the labClaudio setup for macOS 10.13 and later (no Homebrew, no Docker).
# First time, macOS may refuse a file from the internet: right-click > Open > Open (see INSTALL.txt).
cd "$(dirname "$0")/.." || exit 1
PY=""
for c in /Library/Frameworks/Python.framework/Versions/3.12/bin/python3 /Library/Frameworks/Python.framework/Versions/3.11/bin/python3 \
         /usr/local/bin/python3.12 /usr/local/bin/python3.11 /usr/local/bin/python3; do
  if [ -x "$c" ] && "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' 2>/dev/null; then PY="$c"; break; fi
done
if [ -z "$PY" ]; then
  echo "This needs Python 3.12 (3.11 or later)."
  echo "Download the 'macOS 64-bit universal2 installer' of Python 3.12.x from https://www.python.org/downloads/macos/ ,"
  echo "install it (it works on macOS 10.13 and later), then double-click this file again."
  open "https://www.python.org/downloads/macos/"
  read -r -p "Press Return to close." _; exit 1
fi
"$PY" legacy/legacy_wizard.py "$@"
status=$?
echo
read -r -p "Press Return to close this window." _
exit $status
