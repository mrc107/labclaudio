# The installer app, screen by screen

The steps to install soundClaudio with this installer (download, unzip, open, press Install, paste your token) are in the
**[README](README.md#older-macs-before-macos-12)**. This page only adds what the README does not say:
what each installer screen shows, and what to do if a step fails.

## The screens

1. **Install labClaudio** *("Makes shelf labels from your Discogs collection, with a BPM scale and a QR code to the release.")*
   Shows the **Install folder** (`~/labClaudio`; keep it) and an **Install** button. A progress bar runs through six steps (about a minute):
   program files, Python, settings, starter files, background service, check.
   * **If a step fails**, a **Try again** button appears. Press it; if it fails again, see the [troubleshooting table](README.md#troubleshooting).
   * **If soundClaudio is already installed in another folder**, the page asks **Keep the current install** (changes nothing) or
     **Switch to this folder** (the background service then uses the folder shown).
2. **Your details.** **Open Discogs**, the box **Paste your token** (checked at once: *"Logged in as …"*), **Label size**, an optional
   *Also set up measuring BPMs with the microphone* tick box, **Finish and start**, and **Skip Discogs for now** (add the token later by
   opening the installer again).
3. **All set.** *"soundClaudio is running."* **Open soundClaudio**, **Open my collection**, **Close installer**.

## What it does on your Mac

* Copies the program to `~/labClaudio` (your records, shelf plan and settings file `labclaudio.toml` live there).
* Puts its own Python in `~/Library/Application Support/soundClaudio/labClaudio/venvs/` (outside any synced folder such as iCloud).
* Starts a small background service (a LaunchAgent, `~/Library/LaunchAgents/local.soundclaudio.labclaudio.plist`) that listens only on this Mac, port 8766.
  Its log is `~/Library/Logs/soundClaudio/labclaudio.log`.
* Saves your token in `~/.config/soundClaudio/labClaudio/discogs.yaml`, readable only by you.
* Clears the "downloaded from the internet" mark on the files it installs, so macOS does not ask again for each one.
* Changes nothing outside the install folder, your login items, its Python folder and the Discogs settings file.

## Check the download (optional)

The file `Install-labClaudio-<version>.zip.sha256` next to the zip holds its checksum. In Terminal:
`cd ~/Downloads && shasum -a 256 Install-labClaudio-*.zip` and compare the two long codes.
(`shasum -a 256` computes the SHA-256 fingerprint of a file.)

Update, repair and uninstall: see the [README](README.md#update-or-repair).
Upgrading from an older version: [Coming from the old version](README.md#coming-from-the-old-version).
