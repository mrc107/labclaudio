# Mac app: manual acceptance checklist

Tick each line. Write down what you saw if it fails. Use the zip from the release (or a local build).

Safe test setup: use a spare Mac user (System Settings > Users & Groups), or in Terminal use a temp home: `export HOME=$(mktemp -d)` and open the app from that same Terminal with `"/path/to/soundClaudio.app/Contents/MacOS/soundClaudio" --port 8790`. A spare port keeps your real service on 8766 untouched.

1. [ ] Unzip the zip. Check the zip with `shasum -a 256 -c <file>.sha256`.
2. [ ] Open it from a downloaded (quarantined) copy the way docs/app.md section 3 says for your macOS (macOS 15+: Done, then Privacy & Security > Open Anyway; macOS 14 or older: right-click > Open). Expected: one warning, then the window opens.
3. [ ] The window title and menu say soundClaudio (not Python).
4. [ ] First page is **Welcome to soundClaudio** (setup page).
5. [ ] Paste a wrong token. Expected: a clear error, nothing saved.
6. [ ] Paste your real token. Expected: your Discogs username appears. Pick a label size. Save.
7. [ ] The data folder `~/labClaudio` (in the test home) now has starter files and a settings file. The token is not visible in any page.
8. [ ] Make one label PDF (the app has no Docker, it uses the built-in drawing). Expected: a PDF that looks like the normal one.
9. [ ] Quit with Cmd-Q and open again. Expected: no setup page this time.
10. [ ] Microphone: open the BPM page and start a recording. Expected: macOS asks for permission. Press Allow. A BPM comes back for a playing record.
11. [ ] Say no once (reset with `tccutil reset Microphone` for the test user) and check the page shows a readable message, not a crash.
12. [ ] Background switch ON: app menu > Keep soundClaudio running in the background. Confirm the question. Quit and reopen the app. Check `launchctl list | grep labclaudio` shows the helper.
13. [ ] With the switch on and the app closed, open the tracker page and press **Etichette**. Expected: it works (the helper answers).
14. [ ] Background switch OFF: same menu item. Expected: the helper stops, its plist is in the archive folder (not deleted), the Etichette button does nothing when the app is closed.
15. [ ] Update banner: needs a release newer than the app. Test with an older build or a spare release. Expected: one bar, correct version, the link opens the release page in the browser, the x hides it.
16. [ ] No internet (turn Wi-Fi off): the app still starts, no banner, no error.
17. [ ] Quit leaves nothing: after Cmd-Q, `lsof -nP -iTCP:<port> -sTCP:LISTEN` shows nothing and `pgrep -fl labels_server` shows nothing.
18. [ ] Force quit (Force Quit window, or `kill -9` of the app process). Within a few seconds the same two checks show nothing. (The server stops when the app disappears.)
19. [ ] Open the app twice. Expected: the second copy does not start a second server.
20. [ ] Intel Mac (if you have one): repeat 2 to 10 with the x86_64 zip. Also try the arm64 zip on Intel: expected a dialog telling you to take the Intel one.
21. [ ] macOS 12 (if you have one): repeat 2 to 6.
22. [ ] Rebuild once with your real home and check the build prints no leak warning.
23. [ ] Uninstall by archive: move the app into an archive folder. The data folder is untouched.

## Shelves

24. [ ] New user, no plan: open Shelves. Expected: "Set up your shelves" and no toolbar strip above it.
25. [ ] Wizard: set shelves, shape, records per crate, optional to-file crate. Preview shows "N releases in M crates" and writes no shelf plan (only shelf_layout.json).
26. [ ] Press Create my shelves. Expected: shelf/shelf_plan.csv exists and the Crates view shows every crate.
27. [ ] Edit layout: change one shelf's rows, preview, and check the shelf plan is still unchanged until you apply.
28. [ ] BPM move example: Tracks tab, BPM range 88-92, choose "Select whole releases containing them", Select all, Move to... a crate. Expected: the dialog gives the release count; after Move, every release is in that crate (check in the Releases view).
29. [ ] Cancel a move dialog. Expected: nothing changes and Undo is not spent.
30. [ ] Undo last move. Expected: pins and plan go back to how they were before the move; a toast says what was put back.
31. [ ] Keyboard only: Tab reaches the mode switch, search, filters, sleeves and the Move button; Enter or Space selects a sleeve; Escape closes the crate drawer.
32. [ ] Dark mode: switch macOS to Dark (or set the page to dark). Expected: text stays readable on every Shelves page, including the wizard and the move dialog.

## Support menu items

33. [ ] Menu > Check setup...: a box lists "OK" lines. Stop the soundClaudio service (or use a fresh account) and open it again: the failing line says what to do.
34. [ ] Menu > Report a problem...: a zip appears on the Desktop and Finder shows it. Open it: info.txt, setup-check.txt, labclaudio.log, data-folder.txt. Search the files for your Discogs token, your e-mail and your user name: none should appear.
35. [ ] Point the app at an unusable data folder (for example `LABCLAUDIO_DATA=/Volumes/not-there/labClaudio` when you start it from Terminal). Expected: a clear message and the app closes; no crash window.

## 0.3.0: Shops (the tracker pages) as a new user

Use a spare Mac user or a temp home, never your own data. Tick each line.

36. [ ] First start: the tracker opens on **Settings** (once), with the "Get started" steps. It goes to the New releases page on the next visit.
37. [ ] Add a shop (any address) and your Discogs user. Both are saved and shown again after a reload.
38. [ ] Gmail access: type your Gmail address and a Google **app password** (not your normal password) and press **Save and test**. Expected: one message, "connected". With a wrong password: a clear message and nothing changed.
39. [ ] **New password** replaces the saved one (the old one is kept if the new one fails). The password is never shown on any page.
40. [ ] New releases page: **Check for new mail** shows what it found and adds nothing until you press **Add them**. **Not now** adds nothing.
41. [ ] **Load one more month** (bottom of New releases) asks first, then loads, and the cards appear.
42. [ ] Optional Gmail filter guide (Settings > Gmail access): the steps are readable, and saving a prefix such as `shop/` sticks after a reload. Clearing it also sticks.
43. [ ] Play a clip on a card with preview files. Autoplay next is on: when the last track ends, the next release starts. Pause during the wait: nothing starts by itself.
44. [ ] A release with several YouTube links shows one tab per link.
45. [ ] A shop whose clips do not load shows **Listen on <shop>**, not an error.
46. [ ] Light and dark theme, and a phone-width window: every button is at least 44 px and the icons are readable.
47. [ ] Orders page: a draft order never sends anything. Nothing in the app writes to your mailbox.
48. [ ] No file of the tester's holds anything of yours: the build prints no leak warning (see 22) and the data folder starts empty.

## Names and tabs

49. [ ] Five tabs on every page: Collection, Print, Shelves, Shops, Settings, in that order, in one row. The current tab is marked on each page.
50. [ ] Old addresses still open the right page: `/` and `/collection` (Collection), `/shelves` and `/shelves/setup` (Shelves), `/tracker` (Shops), `/setup` (Settings), `/make?ids=...` (Print steps).
51. [ ] Print queue survives a reload: add a record to the print queue, reload the page (or go to another tab and come back). The record is still in the queue.
52. [ ] No old name visible: no labClaudio, djAdmin, traClaudio or claudiOrg in any page text, menu, window title or dialog. File, folder and download names (for example `labClaudio-*.zip`, `~/labClaudio`) are the only exception.
