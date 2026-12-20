# Using labClaudio

How to install it: [README](../README.md). This page explains what you can do once it runs at <http://127.0.0.1:8766/>.

## The pages

* **New arrivals** (`http://127.0.0.1:8766/`): paste Discogs release IDs or links, then make their labels.
* **Collection** (`http://127.0.0.1:8766/collection`): your whole Discogs collection, newest additions first, with tick boxes and the BPM state of
  each release (a small meter). Tick some and press **Make labels**. A search box looks through the whole collection.
* **Make labels** (`/make?ids=…`): the steps for the chosen releases. Other tools can open this page directly (see [integration.md](integration.md)).

On the Make-labels page:

1. **Check.** It looks for tracks with no BPM. Partial releases count: one gap is enough.
2. **Fill the missing BPMs (optional).** "The BPM is missing for N tracks". For each track you can:
   * **tap** along to the record (space bar or the Tap button; about ±1 BPM);
   * **record** 25 seconds with the microphone or a line-in and let it compute the BPM (experimental), then **Use**, **Try again**, type it yourself or **Skip**;
   * **type** the number;
   * or **Print anyway**.
3. **33/45 records.** Discogs does not say which side is which speed, so the page asks, per side, and remembers the answer.
   Until a side is set, its label shows no 33 rpm range.
4. **Make labels.** The PDF opens in Preview. Print at **100 %** (actual size, no fit-to-page).

## Label formats

* **89 × 36 mm** (the default, recommended): a wide info label with a 43-circle BPM scale along the top edge, plus a **BPM label** with one scale per
  track (a second PDF, `labels_89x36_bpm.pdf`). Both mark the ±8 % pitch range under the circles (a line, also for a single BPM) and, for sides at
  45 rpm, the range reachable at 33 rpm (a thinner line, with a vertical line at each slowed BPM); the numbers get thinner the further they are from
  the real 0 % BPM. The BPM label lists only tracks positioned like `A1` (`A.01` and a bare `A` are read as `A1`; tracks listed by number only are left off).
* **51 × 29 mm** (DYMO roll, shelf labels): an info label plus a BPM label, printed per shelf cube in shelf order.

You pick the format in the installer (open **Install labClaudio** again to change it). In the settings file `labclaudio.toml` it is `[labels] format = "89x36"` or `"51x29"`.

## Editing BPMs

Every release in the Collection has an **Edit** button next to its BPM meter, and New arrivals has an **Edit BPMs** button.
The editor lists each track with the BPM the label would print and where it came from. Per track you can:

* **Re-tap**: tap along to the record again; the new value replaces the old one.
* **Re-scan**: measure it again with the microphone (experimental). *Skip* or *‹ Back to the BPMs* returns without saving.
* **½** and **×2**: halve or double a value that was caught at the wrong speed.
* **Played at 33**: for a 45 rpm side you played at 33⅓ (the BPM is multiplied by 0.741).

Corrected values are saved as *checked*, the most trusted kind, and go to the Discogs BPM field like any other. *Make labels for this release*
takes you straight to the Make-labels steps; *Back* returns to where you opened the editor, and your ticks in the Collection are kept.

## Adding releases to your Discogs collection at the end

When you make labels for a release that is not in your Discogs collection yet (for example one searched by ID), the last step shows
*Not in your Discogs collection yet* with **Add to my Discogs collection** and **Not now**. Adding puts one copy in your collection (never a second one)
and writes the BPMs saved on this Mac into its Discogs BPM field. You see "n of N done" while it works. If some fail, *Try again* only resends the ones
not added yet. *Not now* changes nothing on Discogs; the BPMs stay saved on this Mac.

A release you tick in the Collection list (already yours, never labelled; any age) goes to the **Latest labels** cube of the shelf plan, not to New arrivals.
That cube is created after New arrivals the first time, with that cube's position fields copied as a placeholder (edit them in `shelf/shelf_plan.csv`).

## The tempo warning and the Tempo guide

The app learns the usual tempos of each style from your own BPMs (tapped, typed or confirmed) and from Rekordbox. If a tapped or typed value looks
wrong for the release's styles (about half, double, or unusual), it warns you, for example "300 is unusual for Deep House (usually 124.4)", and you can
keep it (saved as checked) or fix it. A record with several styles is checked against each style's own range, so 70 and 124 can both be fine on a
Dubstep / Deep House release. The tap page shows a hint like "Usual: Deep House ~124 · Dubstep ~70" (up to 3 styles). In the BPM editor, open
**Tempo guide** to see the whole learned table. Learned tempos only ever stop a BPM from being halved or doubled by the built-in style rule; they never
change a value on their own.

## The tap-page player

When a release has a video, the Tap page shows the player next to the Discogs vinyl tracklist (the playing track is highlighted), so you can compare
titles before tapping. Tap with the space bar or the Tap button. When you click into the player, it takes the keyboard and the space bar would only pause
the video: a bar **Click here to tap with the space bar** then appears over the Tap area. Click it and the space bar taps again.

## Where BPMs come from (the most precise method wins)

Every track keeps the method of its BPM. Precision, best first:

1. **Rekordbox** analysis (read-only, with Rekordbox closed): the best. A track that has it is never searched again.
2. **Beatport** numbers (typed into the overrides file).
3. **Tap tempo** (`tap`, about ±1 BPM) and **deejay.de** numbers, equal.
4. **Microphone** (`mic`, experimental: off by 5–16 % in a real test) and **typed by hand** (`manual`), equal.
5. Older entries in your Discogs "BPM" field and DiscoDOS (origin unknown).
6. MusicBrainz + AcousticBrainz (old releases only; printed with `~`; only tried when nothing else exists).

Values you correct in the BPM editor are saved as *checked*, above all of these.

When a label is printed, a track is searched **only with methods above the one it already has, never below** (today the only automatic one is Rekordbox;
the missing ones are then asked from you). A better BPM replaces the worse one in the records file (with a dated backup) and in the Discogs "BPM" field,
one line per track with the method: `A1 123 rekordbox` (`tap`, `mic`, `manual`, `beatport`, `deejay`; a line with no method, like `A1 123`, counts as an
old entry; other text you wrote in the field is kept, and every replaced text is logged). A less precise BPM never replaces a more precise one.

## Safety

labClaudio previews before writing, makes a dated backup before changing a data file, writes files atomically (a temporary file, then a rename) and is
safe to run twice. The service answers only on `127.0.0.1` (this Mac) and does nothing until you press a button in the browser.
