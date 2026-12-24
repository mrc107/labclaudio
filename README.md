# soundClaudio

*soundClaudio was called labClaudio before (up to version 0.2.0).*

**soundClaudio prints labels for your vinyl records, with the BPM of every track, straight from your Discogs collection.**
soundClaudio is a small family of tools for record collectors and DJs. It runs on your own Mac:
you use it in your web browser, and your records, BPMs and settings are stored on your computer.
To do its work it contacts Discogs, and for BPMs, previews, fonts and update checks also MusicBrainz, AcousticBrainz, Bandcamp,
YouTube, SoundCloud, Google Fonts and GitHub. If you connect your shop mail, it also reads your Gmail and the shops' preview pages.

What it can do:

* make a label for each record you pick: artist, title, record label, year, a QR code to the Discogs page and a BPM scale;
* fill in missing BPMs: tap along to the record, measure it with the microphone, type it, or read it from Rekordbox;
* write the BPMs back into your Discogs collection (a field called **BPM**);
* print the labels in shelf order (it opens a PDF in Preview, the Mac's PDF viewer).

More about the features: [docs/user-guide.md](docs/user-guide.md).

---

## Mac app (the main way, no Terminal)

Download the soundClaudio zip for your chip, unzip it, and confirm it once the first time (macOS asks, [how](docs/app.md#3-open-it-the-first-time)). A setup page then asks for your Discogs token and label size. The Mac app needs **macOS 12 or newer**. See [docs/app.md](docs/app.md).

---

## What you need

| | |
|---|---|
| **A Mac** | macOS 10.13 High Sierra or newer (up to macOS 26), Intel or Apple Silicon. To check: Apple menu  > **About This Mac**. |
| **Free disk space** | About 1 GB. |
| **Internet** | For the download and to talk to Discogs. |
| **A Discogs account** | Free, at <https://www.discogs.com>. Your records should be in your Discogs **Collection**. |
| **A Discogs personal access token** | A long password-like code that lets soundClaudio read your collection. The installer shows you how to get it (see [step 5](#5-paste-your-discogs-token)). |
| **A "BPM" field in your Discogs collection** | Where the BPMs are stored. On discogs.com: **Collection** > **Customize** (or *Settings*) > **Add Field**, name it `BPM`, type *text*. The installer tells you if it is missing. |
| **A printer** | Any printer that takes label sheets or rolls: **89 × 36 mm** (recommended) or **51 × 29 mm** (DYMO-type shelf labels). |
| Optional | Rekordbox (its BPM analysis is used when found), a microphone (to measure BPMs by ear). |

You do **not** need the Terminal, Homebrew, Docker or Python for the main install below.

---

## Older Macs (before macOS 12)

If your Mac is older than macOS 12, or the Mac app does not work on your Mac, use the **installer** below. It is about 5 minutes, and it needs no Terminal.

> **Do not use the green "Code" button on this page.** It downloads the source code, not the installer.
> Use the **Releases** link in step 1.

### 1. Download

Go to **<https://github.com/mrc107/labclaudio/releases/latest>** (no GitHub account needed).
Under **Assets**, click **`Install-labClaudio-<version>.zip`** (for example `Install-labClaudio-0.4.0.zip`).
It goes to your **Downloads** folder.

The Releases page lists other files too. You only need that one:

| File on the Releases page | What it is | Do you need it? |
|---|---|---|
| `Install-labClaudio-<version>.zip` | The installer app | **Yes: this one** |
| `Install-labClaudio-<version>.zip.sha256` | A checksum to verify the download | No (optional, for the careful) |
| `labClaudio-legacy-<version>.zip` (+ `.sha256`) | The manual package for older Macs, only if the app does not work | Only if [the app fails](#the-manual-package-for-older-macs) |
| `labClaudio-<version>.zip` (+ `.sha256`) | The developer package (needs Homebrew and Docker) | No |
| *Source code (zip / tar.gz)* | Added by GitHub automatically | No |

### 2. Unzip

Open **Downloads** in Finder and double-click **`Install-labClaudio-<version>.zip`**.
Next to it appears an app called **Install labClaudio** (it has an app icon). Its full name is `Install labClaudio.app`,
but Finder hides the `.app` ending, so you see just **Install labClaudio**. There is no folder: the app is the whole thing.

Tip: drag **Install labClaudio** into your **Applications** folder. You will use it again to change your details or to repair.

### 3. Open it (macOS asks you to confirm the first time)

Double-click **Install labClaudio**. The first time, macOS refuses, with a message such as
*"Install labClaudio" cannot be opened because it is from an unidentified developer* (or *Apple could not verify…*).
That is because the app is not signed with a paid Apple certificate. To open it anyway:

* **macOS 10.13 to 14** (High Sierra, Mojave, Catalina, Big Sur, Monterey, Ventura, Sonoma):
  **right-click** (or Control-click) **Install labClaudio** > **Open**, then **Open** again in the box that appears.
* **macOS 15 and later** (Sequoia, Tahoe): press **Done** in the message, open **System Settings** > **Privacy & Security**,
  scroll down to *"Install labClaudio" was blocked…* and press **Open Anyway**. Confirm with your password or Touch ID.

You only have to do this once.

### 4. Press Install

Your web browser opens a page titled **Install labClaudio**. It explains what will happen and shows the **Install folder**
(`~/labClaudio`, meaning a folder called `labClaudio` in your home folder; leave it as it is).
Press **Install**. A progress bar runs through six steps (about a minute): program files, Python, settings, starter files,
background service, check.

(Had an older version installed? See [Coming from the old version](#coming-from-the-old-version).)

### 5. Paste your Discogs token

The next page, **Your details**, asks for your Discogs token:

1. Press **Open Discogs**. The Discogs *Developers* settings page opens (<https://www.discogs.com/settings/developers>); log in if asked.
2. Press **Generate new token** and copy the long code it shows.
3. Back on the installer page, paste it into the box **Paste your token**. It is checked straight away; you see *Logged in as* and your Discogs name.
4. Pick the **Label size**: **89 × 36 mm** (wide label with a BPM scale, recommended) or **51 × 29 mm** (DYMO shelf label).
5. Optional: tick **Also set up measuring BPMs with the microphone** (downloads a few hundred MB; you can do it later).
6. Press **Finish and start**.

No token at hand? Press **Skip Discogs for now** and add it later by opening **Install labClaudio** again.
The token stays on your Mac, in a file only you can read.

### 6. Done

The last page says **All set**. Press **Open soundClaudio** to start, or **Open my collection** to see your Discogs collection.
soundClaudio now starts by itself every time you log in. You can close the installer (**Close installer**).

---

## First use: your first label

1. Open your browser at **<http://127.0.0.1:8766/>** (bookmark it). This address means "this Mac"; nobody else can reach it. It opens the **Collection** tab.
2. Press **Add records**, then paste one or more Discogs release links (like `https://www.discogs.com/release/1234567-Artist-Title`) or just their numbers, and press the button to make labels.
   Or open **<http://127.0.0.1:8766/collection>**: your whole collection, newest additions first. Tick some records and press **Make labels**.
3. If tracks have no BPM yet, the page asks for them: **tap** along to the record (space bar or the Tap button), **measure** with the microphone, or **type** the number. You can also print anyway.
4. The labels open as a PDF in **Preview**. Print with **Scale 100 %** (or *Actual size*), no "fit to page", on paper of the label size you chose.

The full tour (the five tabs, BPM editor, adding records to Discogs, the tempo guide, the shelf plan): [docs/user-guide.md](docs/user-guide.md).

---

## Update or repair

1. Download the newest **`Install-labClaudio-<version>.zip`** from <https://github.com/mrc107/labclaudio/releases/latest> and unzip it (steps 1 to 3 above).
2. Open **Install labClaudio** and press **Update / repair**.

It replaces the program files (a `.bak_<date-time>` copy of each changed file is kept) and never touches your records, shelf plan or settings.

If the installer asks **Keep the current install** or **Switch to this folder**: soundClaudio is already running from another folder.
*Keep the current install* changes nothing; *Switch to this folder* makes the background service use the folder shown on the page.

---

## Where things are on your Mac

| What | Where | In Finder |
|---|---|---|
| The program, your records file, shelf plan and settings (`labclaudio.toml`) | `~/labClaudio` | your home folder > **labClaudio** |
| Your Discogs token (`discogs.yaml`) | `~/.config/soundClaudio/labClaudio/` | hidden folder: Finder > **Go** > **Go to Folder…**, paste the path |
| The Python that runs soundClaudio | `~/Library/Application Support/soundClaudio/labClaudio/` (`venvs` inside). *Manual install for older Macs: `arrivals/.venv` inside the install folder.* | hidden: **Go to Folder…** |
| The background service | `~/Library/LaunchAgents/local.soundclaudio.labclaudio.plist` | hidden: **Go to Folder…** |
| The log (what the service did, errors) | `~/Library/Logs/soundClaudio/labclaudio.log` | opens in Console when double-clicked |
| The address in your browser | <http://127.0.0.1:8766/> | |

`~` means your home folder (the one with your name and a house icon).

---

## Uninstall

**Without the Terminal:**

1. In Finder choose **Go** > **Go to Folder…**, paste `~/Library/LaunchAgents/` and move **`local.soundclaudio.labclaudio.plist`** to the Trash.
2. Restart the Mac (or log out and in): this stops the background service.
3. Move these to the Trash (use **Go to Folder…** for the hidden ones):
   * `~/labClaudio` (this holds your records file and shelf plan: keep a copy if you want them);
   * `~/.config/soundClaudio/labClaudio` (your token);
   * `~/Library/Application Support/soundClaudio/labClaudio` (the Python);
   * `~/Library/Logs/soundClaudio/labclaudio.log`.

**With the Terminal** (Applications > Utilities > Terminal), step 1 and 2 in one go, without restarting:

```sh
launchctl bootout gui/$(id -u)/local.soundclaudio.labclaudio
```

(`launchctl` manages background services; `bootout` stops and unloads one; `gui/$(id -u)` means "for my user".)
Then trash the plist and the folders as above.

You can also delete the token on Discogs: Settings > Developers > *Revoke*.

---

## The manual package for older Macs

The **Install labClaudio** app works on every Mac from macOS 10.13 on. Use the manual package only if the app does not work on your Mac:
it needs Python 3.12 from python.org and a few Terminal commands, and is designed for **macOS 10.13 to 14**.
Step by step: **[INSTALL.md](INSTALL.md)**. A screen-by-screen guide to the installer app: [INSTALL-APP.md](INSTALL-APP.md).

---

## Troubleshooting

| What you see | What to do |
|---|---|
| I cannot find `Install labClaudio.app` | Look for **Install labClaudio** (an app icon) next to the zip in Downloads. Finder hides the `.app` ending. |
| *"cannot be opened because it is from an unidentified developer"* / *"Apple could not verify…"* | [Step 3](#3-open-it-macos-asks-you-to-confirm-the-first-time): right-click > Open (macOS 10.13–14) or System Settings > Privacy & Security > **Open Anyway** (macOS 15+). |
| Double-clicking the zip shows nothing new | Look in Downloads for **Install labClaudio** (sort by *Date Added*). Safari may have unzipped it already. |
| The installer page did not open in the browser | Open **Install labClaudio** again. If it still does not appear, restart the Mac and try once more. |
| *Discogs does not accept this token* | Generate a new token on <https://www.discogs.com/settings/developers> and paste it again (copy the whole code, no spaces). |
| The installer says your collection has no **BPM** field | On discogs.com: Collection > Customize > **Add Field**, name `BPM`, type text. Then open the installer again. |
| Nothing opens at <http://127.0.0.1:8766/> | The service is not running. Open **Install labClaudio** and press **Update / repair**. Still nothing: restart the Mac. Look at the log `~/Library/Logs/soundClaudio/labclaudio.log`. |
| The installer asks *Keep the current install* / *Switch to this folder* | See [Update or repair](#update-or-repair). |
| The labels print too small, too big or shifted | Print at **100 %** (Actual size), no fit-to-page, with the paper size of your labels. Check the label size you picked in [step 5](#5-paste-your-discogs-token) (open the installer again to change it). |
| A label shows no BPM scale | The tracks have no BPM yet: add them on the page (tap, microphone or type). |
| The microphone gives a wrong BPM | Microphone measuring is experimental (it can be off by 5–16 %). Prefer tapping, or use **½** / **×2** in the BPM editor. |
| I used an older version | See [Coming from the old version](#coming-from-the-old-version). |

---

## Coming from the old version

If you installed an older version:

* **Nothing to do.** Run the new installer: it moves your settings, token and records over automatically, makes a dated backup of each changed file,
  and replaces the old background service with the new one. Old file locations are still read as a fallback.
* Old guides tell you to look for a file called `djadmin-labels…`. That file does not exist any more: use **Install labClaudio** (see step 2).
* To uninstall completely, also trash the old leftovers if present: `~/Library/LaunchAgents/local.djadmin.labels.plist`,
  `~/.config/djadmin-labels`, `~/Library/Application Support/labClaudio`, `~/Library/Logs/djadmin-labels.log`.

---

## Glossary

| Word | Meaning |
|---|---|
| **zip** (`.zip`) | A compressed file. Double-click it in Finder to unpack it. |
| **app** (`.app`) | A Mac program. Finder hides the `.app` ending, so `Install labClaudio.app` shows as **Install labClaudio**. |
| **`.command`** | A file that runs Terminal commands when double-clicked (used only by the manual package). |
| **Finder** | The Mac's file browser (the smiling-face icon in the Dock). |
| **Gatekeeper** | The part of macOS that blocks apps from unknown developers until you confirm. |
| **Terminal** | The Mac's text command window (Applications > Utilities > Terminal). Not needed for the main install. |
| **Discogs** | The online record database and marketplace where you keep your collection. |
| **Release** | One specific edition of a record on Discogs; its number is in the link (`/release/1234567`). |
| **Personal access token** | A secret code from Discogs that lets soundClaudio use your account. Treat it like a password. |
| **Custom field (BPM)** | An extra column you add to your Discogs collection; soundClaudio keeps the BPMs there. |
| **BPM** | Beats per minute: the tempo of a track. |
| **Background service** (LaunchAgent) | A small program macOS starts at login; here it serves the soundClaudio pages. |
| **127.0.0.1:8766** | The address of soundClaudio in your browser: `127.0.0.1` is "this Mac", `8766` the door it listens on. |
| **`~`** | Short for your home folder. |
| **soundClaudio** | The name of this app and of the family of tools it belongs to. |

## Shelves

Shelves works out which crate each record goes in. Set your shelves, crates and records per crate once, preview the plan, then move releases by search, filters or BPM. Nothing is written until you confirm. Guide: [docs/claudiorg.md](docs/claudiorg.md).
