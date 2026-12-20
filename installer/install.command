#!/bin/bash
# Double-click this file in Finder: it opens Terminal and starts the labClaudio setup wizard.
# (First time, macOS may refuse an app from the internet: right-click this file > Open > Open. See INSTALL.txt.)
cd "$(dirname "$0")/.." || exit 1
if ! command -v python3 >/dev/null 2>&1 || ! python3 -c 'import sys; sys.exit(0)' 2>/dev/null; then
  echo "Python 3 is needed to run the installer. macOS offers to install the Command Line Tools: accept, wait, then double-click this file again."
  xcode-select --install 2>/dev/null
  read -r -p "Press Return to close." _; exit 1
fi
python3 installer/setup_wizard.py "$@"
status=$?
echo
read -r -p "Press Return to close this window." _
exit $status
