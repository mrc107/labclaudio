# Installing labClaudio the manual way (older Macs: macOS 10.13 – 14)

**Most people do not need this guide.** The **Install labClaudio** app works on every Mac from macOS 10.13 on, with no Terminal:
see the [README](README.md#install-the-main-way-about-5-minutes) or [INSTALL-APP.md](INSTALL-APP.md).

Use this manual package only if the app does not work on your Mac. It is made for **macOS 10.13 High Sierra up to macOS 14 Sonoma**
(including **macOS 13 Ventura**), Intel or Apple Silicon. It needs Python 3.12 from python.org and a few Terminal steps, but no Homebrew and no Docker.
(It also runs on newer Macs; there, use the app.)

## 1. Which file?

| Your Mac | File (from <https://github.com/mrc107/labclaudio/releases/latest>) |
|---|---|
| Any Mac with macOS 10.13 or later: **the normal way** | `Install-labClaudio-<version>.zip` (the app, [INSTALL-APP.md](INSTALL-APP.md)) |
| macOS 10.13 – 14 (High Sierra … Sonoma), Intel or Apple Silicon, **when the app does not work** | **`labClaudio-legacy-<version>.zip`** ← this guide |

To check your macOS version: Apple menu > **About This Mac**.

## 2. What you need
* A Discogs account (the installer opens the page where you create a **personal access token**).
* About 1 GB of free disk space and an internet connection for the first run.
* Optional: Rekordbox (its BPM analysis is used when found), a microphone (to measure BPMs by ear).

## 3. Step by step

1. **Download** `labClaudio-legacy-<version>.zip` (and, if you like, `labClaudio-legacy-<version>.zip.sha256`) from the Releases page. No GitHub account is needed.
   To check the file: in Terminal, `cd ~/Downloads && shasum -a 256 labClaudio-legacy-*.zip` and compare with the code in the `.sha256` file.
2. **Install Python 3.12** from <https://www.python.org/downloads/macos/>: pick the newest *Python 3.12.x* (3.12.6 or later) and its
   **macOS 64-bit universal2 installer** (a `.pkg` file). Run it and accept the defaults.
   Then open `Applications` > `Python 3.12` and double-click **Install Certificates.command** once (it lets Python talk to Discogs securely).
3. **Unzip** the package (double-click the zip). You get a folder **`labClaudio-legacy-<version>`**. Move it somewhere permanent, for example
   your home folder, so it is `~/labClaudio-legacy-<version>`.
   Do **not** leave it in Downloads, Desktop or iCloud Drive: the background service will point at that folder.
4. **Unblock the files.** macOS marks downloaded files as untrusted. Open Terminal (Applications > Utilities > Terminal) and run
   `xattr -dr com.apple.quarantine ~/labClaudio-legacy-<version>` (type your real version number instead of `<version>`).
   (`xattr` changes extended file attributes; `-d` deletes one, `-r` does it for the folder and everything in it; `com.apple.quarantine` is the "downloaded" mark.)
5. **Start the installer:** in Finder open the folder, then `legacy`, and double-click **`install-legacy.command`** (Finder may show it as *install-legacy*).
   If macOS says it cannot be opened, right-click the file > **Open** > **Open**. Or in Terminal: `cd ~/labClaudio-legacy-<version>` then `python3.12 legacy/legacy_wizard.py`.
   *Prefer to look first?* Add `--dry-run` (`python3.12 legacy/legacy_wizard.py --dry-run`): it lists what it would do and changes nothing.
6. **Answer the questions.** Each step is explained and nothing changes without your yes:
   1. checks your macOS and Python versions;
   2. creates an isolated Python environment (`arrivals/.venv` inside the folder) and installs the pinned libraries (a few minutes);
      it also tries the optional Rekordbox reader, and asks whether to set up microphone BPM measuring (bigger download, can be skipped);
   3. writes your settings file `labclaudio.toml` with `renderer = "native"` (labels are drawn by Python itself, no Docker);
   4. **Discogs login:** it opens <https://www.discogs.com/settings/developers>. Log in, click **Generate new token**, copy it and paste it into the Terminal
      (nothing shows as you paste: that is normal). The installer checks the token live and keeps it in `~/.config/soundClaudio/labClaudio/discogs.yaml`, readable only by you.
      It also tells you if your collection has no custom field called **BPM**; if so add one on discogs.com (Collection > Customize > Add Field, name `BPM`, type text);
   5. asks the label size (**89x36** recommended, or 51x29);
   6. creates empty starter data files if they are missing;
   7. installs the background service (a LaunchAgent, `local.soundclaudio.labclaudio`: it starts at login and listens on `127.0.0.1:8766`, this Mac only);
   8. runs a final check (`doctor.py`) and lists anything still missing.
7. **Use it.** In your browser open
   * <http://127.0.0.1:8766/> to paste Discogs release IDs or links and make their labels, or
   * <http://127.0.0.1:8766/collection> to see your whole collection (newest first), tick releases and press **Make labels**.

   Missing BPMs are asked first (tap along, measure with the microphone, or type them). A BPM from a more precise method (Rekordbox is the best) replaces a less precise one
   and is also written to your Discogs *BPM* field. The label PDFs open in Preview; print them from there at 100 %.

A shorter version of these steps is in `legacy/INSTALL.txt` (inside the zip).

## 4. Running it again, updating, removing
* **Run the installer again** at any time: finished steps are recognised and skipped; files it replaces are copied to `<name>.bak_<time>` first.
* **Coming from djadmin-labels (the old name)?** The installer moves your settings and token to the new places (with dated backups), stops the old
  service `local.djadmin.labels` and archives its plist, then installs the new one. The old places are still read if something is left there.
* **Update:** download the newer zip, unzip it next to the old folder, copy `labclaudio.toml`, your `records_v*.csv`, `rpm_sides.csv`, `shelf/shelf_plan.csv` and
  `arrivals/bpm_overrides.csv` from the old folder into the new one (same places), then run the new folder's installer (it re-points the service to the new folder).
* **Stop the service:** `launchctl bootout gui/$(id -u)/local.soundclaudio.labclaudio`
  (`bootout` stops and unloads a background service; `gui/$(id -u)` means "for my user").
  **Remove it:** run that command, move `~/Library/LaunchAgents/local.soundclaudio.labclaudio.plist` to the Trash, then the folder
  (check with `pwd` and `ls` in Terminal, or in Finder, that it is the right one first) and `~/.config/soundClaudio/labClaudio` (your token).
* The log is `~/Library/Logs/soundClaudio/labclaudio.log`.

## 5. If something goes wrong
| Symptom | What to do |
|---|---|
| "`install-legacy.command` cannot be opened" | Step 4 (`xattr -dr com.apple.quarantine …`), or right-click > Open. |
| The installer says Python is missing or too old | Step 2: you need Python 3.11 or later; the python.org 3.12 installer is the tested one. |
| "could not reach Discogs (SSLCertVerificationError)" | You skipped *Install Certificates.command* (step 2). Run it, then the installer again. |
| "Discogs does not accept this token (401)" | Generate a new token on the Discogs developer page and paste it again. |
| A library fails to install | Run the installer again (internet?). The labels only need the first group; Rekordbox and microphone parts are optional. |
| `doctor.py` shows ✗ | Read the line: it names the fix. To see it again, from the folder run `arrivals/.venv/bin/python doctor.py` (this path is for this manual install; the app keeps its Python elsewhere). |
| Nothing opens at `127.0.0.1:8766` | `launchctl list \| grep labclaudio` (is the service loaded?); look at `~/Library/Logs/soundClaudio/labclaudio.log`; run the installer again (step 7 of the installer). |

## 6. What was tested, honestly
Tested on a recent Mac: the labels drawn without Docker are **pixel-identical** to the Docker ones; the installer run from the unzipped package; 48 offline tests; every
library pinned in `legacy/requirements*.txt` has a wheel for macOS 10.13 Intel **and** for macOS 13 (Apple Silicon and Intel).
**Not tested on a real macOS 10.13 or 13 machine.** If a step fails for you, please report the line of the message (open an issue on <https://github.com/mrc107/labclaudio/issues>).
More technical notes: [legacy/README.md](legacy/README.md).
