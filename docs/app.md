# soundClaudio Mac app

soundClaudio as a normal Mac app (it was called labClaudio up to version 0.2.0; its tabs are Collection, Print, Shelves, Shops and Settings): one window, no Terminal, no Homebrew, no Docker. Needs macOS 12 or newer.

## 1. Download the right file

Open the Releases page of soundClaudio on GitHub (the page keeps its address `mrc107/labclaudio`). You will see two zip files:

* `soundClaudio-app-<version>-arm64.zip` for Macs with an **Apple chip** (M1, M2, M3, M4 ...).
* `soundClaudio-app-<version>-x86_64.zip` for Macs with an **Intel** chip.

How to tell which one you have: click the Apple menu (top left) > **About This Mac**. If you read "Chip: Apple M..." take arm64. If you read "Processor: Intel ..." take x86_64.
If you pick the wrong one, the app tells you so and does not start. Nothing is damaged. Just download the other one.

## 2. Unzip and move

Double-click the zip. You get `soundClaudio.app`. Drag it into **Applications**.

## 3. Open it the first time

The app is not signed by Apple (that costs money and the app is free). So macOS stops it the first time and asks you to confirm. You do this **once**; after that, double-click works.

**How to tell which macOS you have:** Apple menu > About This Mac. The number is under the name, for example "macOS Sequoia 15.2".

**macOS 15 (Sequoia) and later (including macOS 26):**
1. Double-click `soundClaudio.app`. A message says it could not be verified. Press **Done** (not "Move to Bin").
2. Open **System Settings > Privacy & Security** and scroll to the bottom. You will see *"soundClaudio" was blocked to protect your Mac*.
3. Press **Open Anyway**, then confirm with your password or Touch ID. The app opens.

**macOS 14 (Sonoma) and earlier (macOS 12, 13, 14):**
1. In Applications, **right-click** (or Control-click) `soundClaudio.app` and choose **Open**.
2. A window warns about an unknown developer. Press **Open** again.

If neither works: in Terminal, `xattr -dr com.apple.quarantine /Applications/soundClaudio.app`.
That removes the "downloaded from the internet" mark from that one app only (`xattr` edits file marks; `-d` deletes one mark, `-r` goes through the whole app folder).

### Coming from labClaudio.app (version 0.2.0 or older)

The app has a new name and the same identity: the same data folder (`~/labClaudio`), settings, Discogs token, background switch, microphone permission and update source.
Download `soundClaudio-app-<version>-...zip`, drag `soundClaudio.app` into Applications and quit the old `labClaudio.app` first (only one copy runs at a time).
If the old app is still running, or its background service is on, the new app attaches to it and uses it (and shows a one-time note in the window if that service is an older version). If you want the background service to run from the new app,
switch it off and on again in the soundClaudio menu, then move the old `labClaudio.app` into your archive folder (do not delete it before that).

## 4. The setup page

On the first start the window shows **Welcome to soundClaudio**. Two things:

1. **Discogs token.** A token is a long password that lets soundClaudio read your Discogs collection. On Discogs, open Settings > Developers and press "Generate new token". Copy it and paste it into the field. soundClaudio checks it right away and shows your Discogs username. The token is saved in a file only you can read. It is never shown again.
2. **Label size.** Choose **89 x 36 mm** (wide info label with a BPM scale, recommended) or **51 x 29 mm** (DYMO shelf label). You can change this later.

Press save. The app opens the normal page. This setup page only comes back if the token or username is missing.

## 5. Where your data lives

In the folder **labClaudio** in your home folder (`~/labClaudio`). The app puts empty starter files there on first run: your records list, BPM corrections, settings (`labclaudio.toml`) and the stored labels.

* The app itself (`soundClaudio.app`) holds no data. You can replace it with a newer one and keep everything.
* To use another folder, see `LABCLAUDIO_DATA` in DEVELOPMENT.md.
* The app menu has **Open data folder**.

## 5b. When something goes wrong

Two items in the same menu (the soundClaudio menu, next to the Apple menu):

* **Discogs setup...** opens the setup page again (to paste a new token or change the label size).
* **Check setup...** shows a short list: is soundClaudio running, does the data folder work, is the Discogs token saved. Each line that is not OK says what to do.
* **Report a problem...** saves one zip on your Desktop and shows it in Finder. It holds the last log lines, the versions, the setup check and the *names* of your data files. Passwords, tokens, e-mail addresses, your Discogs username and your Mac user name are removed, and nothing of your collection is inside. **Nothing is sent anywhere**: you attach the zip to a message to whoever is helping you.

Logs live in `~/Library/Logs/soundClaudio/`. They are emptied automatically (the last 3 copies are kept) when they pass 2 MB.

If the data folder cannot be used when soundClaudio starts (for example it is on a disk that is not connected), a message says why and soundClaudio stops instead of failing later.

## 6. "Keep running in the background"

In the soundClaudio menu (top of the screen, next to the Apple menu) there is **Keep soundClaudio running in the background...**. It is a switch, off by default.

* **Off:** soundClaudio runs only while the window is open. Close the app and it stops completely.
* **On:** a small helper (a macOS "LaunchAgent") starts at login and keeps soundClaudio ready all the time.

Why it matters: the **Print labels** button (called *Etichette* in the old tracker sheet) talks to the labels service on your Mac. If soundClaudio is not running, the button does nothing. So if you use that button, turn the switch on.

The app always asks before changing it. When you switch it off, the helper file is moved to an archive folder, not deleted. After changing it, quit and reopen the app.

## 7. Updates

When the app starts it asks GitHub if a newer release exists. If yes, a small bar appears at the top of the window: "soundClaudio x.y.z is available. Download". Click it, download the new zip and replace the old app in Applications. Your data stays.
The check only reads a version number. Nothing is downloaded or installed by itself. Without internet, nothing happens.

## 8. Microphone (BPM from a record)

The BPM page can listen to a record through the microphone and work out the tempo. The first time you use it, macOS asks "soundClaudio would like to access the microphone". Press **Allow**. The sound is analysed on your Mac and not sent anywhere.
If you pressed Don't Allow: System Settings > Privacy & Security > Microphone > switch soundClaudio on.

## 9. Uninstall

Archive, do not delete:

1. Quit soundClaudio.
2. If you turned on the background switch, turn it off first (see 6).
3. Make a folder, for example `~/Archive`, and **move** `soundClaudio.app` into it.
4. Leave `~/labClaudio` where it is if you may come back. Or move it into the archive folder too. It holds your work.

Later, to come back, move the app back and open it.

## Problems

* "Can't be opened": see step 3.
* Window says the port is in use by something else: another program uses port 8766. Quit it, or start the app with a different port (DEVELOPMENT.md).
* The app logs are in `~/Library/Logs/soundClaudio/`.

## 10. Shelves

Shelves tells you which crate each record goes in. Open it from the **Shelves** tab. The first time, it asks you to set up your shelves. Full guide, with the BPM track filter, moving releases and undo: [docs/claudiorg.md](claudiorg.md).
