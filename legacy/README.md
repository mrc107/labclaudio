# labClaudio on older Macs (macOS 10.13 – 14, Intel or Apple Silicon): technical notes

Full user guide: [../INSTALL.md](../INSTALL.md). Most people should use the **Install labClaudio** app instead
([../INSTALL-APP.md](../INSTALL-APP.md)); this manual package is the fallback when the app does not work. It also runs on newer Macs.

The developer setup needs Homebrew, Docker and Colima (macOS 15+). This variant needs none of them:

* **Python 3.12** from python.org (its universal2 installer works from macOS 10.13; 3.11 also works). Not Homebrew's, not `uv`.
* **Labels are drawn by Python itself** (`[labels] renderer = "native"`), not inside the `labels-render` container. The fonts the generators ask for at
  Linux paths (`/usr/share/fonts/...`) are bundled in `legacy/fonts/` and `arrivals/fontmap.py` redirects to them. The result is pixel-identical to the
  Docker output (checked on 9 releases, both labels, at 200 dpi).
* **Pinned libraries** (`requirements.txt`): every pin has a wheel for macOS 10.13 (Intel) or is pure Python. Optional extras:
  `requirements-rekordbox.txt` (read BPMs from Rekordbox) and `requirements-bpm.txt` (measure BPMs with the microphone). The labels, the Collection
  page, typing BPMs by hand and the Discogs write-back work without them.
* The service and the Collection page are the same code as on a modern Mac.

## Install
(The full step-by-step is in [INSTALL.md](../INSTALL.md).)

Download `labClaudio-legacy-<version>.zip` from <https://github.com/mrc107/labclaudio/releases/latest>, unzip it somewhere
permanent (not Downloads / Desktop / iCloud), clear the quarantine mark (`xattr -dr com.apple.quarantine <folder>`), double-click
`legacy/install-legacy.command` (or `python3.12 legacy/legacy_wizard.py`). It explains each step, asks before changing anything, logs you in to
Discogs with a personal token (typed hidden, checked live, stored mode 600 in `~/.config/soundClaudio/labClaudio/discogs.yaml`), creates
`arrivals/.venv`, writes `labclaudio.toml`, installs the LaunchAgent `local.soundclaudio.labclaudio` and runs `doctor.py`. `--dry-run` shows the plan and changes nothing.
An existing djadmin-labels install (LaunchAgent `local.djadmin.labels`, `djadmin.toml`, `~/.config/djadmin-labels/`) is migrated with dated backups;
the old paths are still read as a fallback.

## What was and was not tested
Tested on a modern Mac: the native renderer against Docker (identical pages), the wizard dry run, the package contents, and that every pinned wheel
exists for `macosx_10_13_x86_64` / cp312. **Not tested on a real macOS 10.13 machine** (none was available): the wheel tags say the pins support 10.13, the
runtime behaviour there is unverified. Rekordbox itself may need a newer macOS than 10.13 depending on its version; that is independent of this tool.
Browsers on 10.13 (Safari 13, Chrome up to 116) run the pages; the microphone page needs a browser that allows `getUserMedia` on `127.0.0.1`.
