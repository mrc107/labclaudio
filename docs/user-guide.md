# Using soundClaudio

How to install it: [README](../README.md). This page explains what you can do once it runs at <http://127.0.0.1:8766/>.

## The five tabs

The address `/` (or the logo) is the **start page**: the records you added last, and what is still to do (records with no BPM, no label or no crate).

Every page has the same row of five tabs at the top:

* **Collection** (`/collection`): your whole Discogs collection, newest additions first. Look at it as **Covers** (a wall), **Flick** (turn the sleeves
  one by one, as in a crate) or **List** (click a column heading to sort). **A click plays the record; only the tick box adds it to the print queue.**
  Then press **Make labels**. Press **Add records** to paste Discogs release IDs or links, then make their labels.
* **Print** (`/print`): the print queue. The records you picked for labels wait here, and the queue is remembered: it is still there after you reload the page.
  The steps for the chosen releases are at `/make?ids=…` (other tools can open this page directly, see [integration.md](integration.md)).
* **Shelves** (`/shelves`): where each record goes on your shelves. See [claudiorg.md](claudiorg.md). Its fourth view is [What next?](#what-next).
* **Shops** (`/tracker`): new releases, orders, deliveries and bills, from your shop mail. See [Shops](#shops). Optional Gmail sorting: [gmail-filter-guide.md](gmail-filter-guide.md).
* **Settings** (`/setup`): your Discogs token and label size. The shop settings stay under Shops for now.

The old addresses still open the same pages.

**Search** (top right, on every page) looks through your records and the new releases at once, in two separate lists: **In your collection** shows the
crate, **New in the shops** shows the shop and the date. Every word has to be found, in any order; track titles count too. Click a record to play it.
Collection and New releases also show only what you typed.

**The player** is one bar at the bottom. It keeps playing when you open another tab; close it with the cross. It uses the record's Bandcamp page,
else YouTube; new releases use the shop's own clips, and those have a pitch fader (±8 % or ±16 %).

**The look**: in Settings, or at the bottom of the start page, choose **Standard**, **White label** (always light) or **Booth** (always dark). It is kept
on this computer and changes nothing but colours, letters and shapes.

**BPM filters** (Shelves, Releases and Tracks): ready-made ranges, or type your own such as `118-124`. Then choose what the pitch fader may do:
**±8 %**, or **45s at 33, ±8 %**: records made for 45 rpm, played at 33. That alone makes them 25.9 % slower, so 160 BPM sounds like 118.5.

## What next?

Pick a track (from the player's track list, or search for it) and see which of your records mix with it:

* **±8 %**: what the pitch fader can match.
* **45s at 33, ±8 %**: 45 rpm records that match when you play them at 33.
* **This one at 33 (−26 %), ±8 %**: the same question when the chosen record itself is a 45 played at 33.
* **Styles**: the track's own styles and the ones that often appear beside them are at the top of the list.
* The **star** marks two tracks as a good pairing. Pairings are highlighted and always come first. They are kept in `pairings.json` in your data folder.

On the Print steps page (`/make?ids=…`):

1. **Check.** It looks for tracks with no BPM. Partial releases count: one gap is enough.
2. **Fill the missing BPMs (optional).** "The BPM is missing for N tracks". For each track you can:
   * **tap** along to the record (space bar or the Tap button; about ±1 BPM);
   * **record** 25 seconds with the microphone or a line-in and let it compute the BPM (experimental), then **Use**, **Try again**, type it yourself or **Skip**;
   * **type** the number;
   * or **Print anyway**.
3. **33/45 records.** Discogs does not say which side is which speed, so the page asks, per side, and remembers the answer.
   Until a side is set, its label shows no 33 rpm range.
4. **Make labels.** The PDF opens in Preview. Print at **100 %** (actual size, no fit-to-page).

## Shops

Connect Gmail once, under **Shop settings**, with an app password (made at myaccount.google.com/apppasswords, needs 2-step verification). It is kept in the Mac's Keychain.

* **New releases:** one card per record. Open it to hear the previews; a **Tip** is a record picked for you by the shop. **Order** writes a draft mail
  to the shop, or opens the shop's page for web shops; *Order sends the mail* above the list makes it send at once. **Wishlist** keeps a card, **Skip** puts it away.
  A player marked as guessed was found by title: check it is the right record. Some shops only play clips on their own site.
* **Check for new mail** shows what it found first; nothing is added until you press **Add them**.
* **Orders:** what is incoming, arrived, paid and in your collection. **Deliveries:** tick what was in the box. **Shop bills:** a shop's total against your orders.

## Label formats

* **89 × 36 mm** (the default, recommended): a wide info label with a 43-circle BPM scale along the top edge, plus a **BPM label** with one scale per
  track (a second PDF, `labels_89x36_bpm.pdf`). Both mark the ±8 % pitch range under the circles (a line, also for a single BPM) and, for sides at
  45 rpm, the range reachable at 33 rpm (a thinner line, with a vertical line at each slowed BPM); the numbers get thinner the further they are from
  the real 0 % BPM. The BPM label lists only tracks positioned like `A1` (`A.01` and a bare `A` are read as `A1`; tracks listed by number only are left off).
* **51 × 29 mm** (DYMO roll, shelf labels): an info label plus a BPM label, printed per crate in shelf order.

You pick the format in the installer (open **Install labClaudio** again to change it). In the settings file `labclaudio.toml` it is `[labels] format = "89x36"` or `"51x29"`.

## Editing BPMs

Every release in the Collection has an **Edit** button next to its BPM meter, and Add records has an **Edit BPMs** button.
The editor lists each track with the BPM the label would print and where it came from. Per track you can:

* **Re-tap**: tap along to the record again; the new value replaces the old one.
* **Listen (experimental)**: measure it again with the microphone. *Skip* or *‹ Back to the BPMs* returns without saving.
* **½** and **×2**: halve or double a value that was caught at the wrong speed.
* **Played at 33**: for a 45 rpm side you played at 33⅓ (the BPM is multiplied by 0.741).

Corrected values are saved as *Confirmed by you*, the most trusted kind, and go to the Discogs BPM field like any other. *Make labels for this release*
takes you straight to the Print steps; *Back* returns to where you opened the editor, and your ticks in the Collection are kept.

## Adding releases to your Discogs collection at the end

When you make labels for a release that is not in your Discogs collection yet (for example one searched by ID), the last step shows
*Not in your Discogs collection yet* with **Add to my Discogs collection** and **Not now**. Adding puts one copy in your collection (never a second one)
and writes the BPMs saved on this Mac into its Discogs BPM field. You see "n of N done" while it works. If some fail, *Try again* only resends the ones
not added yet. *Not now* changes nothing on Discogs; the BPMs stay saved on this Mac.

A release you tick in the Collection list (already yours, never labelled; any age) goes to the **Latest labels** crate of the shelf plan, not to **To file**.
That crate is created after **To file** the first time, with that crate's position fields copied as a placeholder (edit them in `shelf/shelf_plan.csv`).

## The tempo warning and the Tempo guide

The app learns the usual tempos of each style from your own BPMs (tapped, typed or confirmed) and from Rekordbox. If a tapped or typed value looks
wrong for the release's styles (about half, double, or unusual), it warns you, for example "300 is unusual for Deep House (usually 124.4)", and you can
keep it (saved as Confirmed by you) or fix it. A record with several styles is checked against each style's own range, so 70 and 124 can both be fine on a
Dubstep / Deep House release. The tap page shows a hint like "Usual: Deep House ~124 · Dubstep ~70" (up to 3 styles). In the BPM editor, open
**Tempo guide** to see the whole learned table. Learned tempos only ever stop a BPM from being halved or doubled by the built-in style rule; they never
change a value on their own.

## The tap-page player

When a release has a video, the Tap page shows the player next to the Discogs vinyl tracklist (the playing track is highlighted), so you can compare
titles before tapping. The player sits above the Tap button and opens the video that names the track, when there is one. Press play, then tap with the space
bar or the Tap button: no extra click. Click another title in the list and it plays at once. If the bar **Click here to tap with the space bar** appears, the
player still has the keyboard: click the bar.

## Where BPMs come from (the most precise method wins)

Every track keeps the method of its BPM. Precision, best first:

1. **Rekordbox** analysis (read-only, with Rekordbox closed): the best. A track that has it is never searched again.
2. **Beatport** numbers (typed into the overrides file).
3. **Tap tempo** (`tap`, about ±1 BPM) and **deejay.de** numbers, equal.
4. **Microphone** (`mic`, experimental: off by 5–16 % in a real test) and **typed by hand** (`manual`), equal.
5. Older entries in your Discogs "BPM" field and DiscoDOS (origin unknown).
6. MusicBrainz + AcousticBrainz (old releases only; printed with `~`; only tried when nothing else exists).

Values you correct in the BPM editor are saved as *Confirmed by you*, above all of these.

When a label is printed, a track is searched **only with methods above the one it already has, never below** (today the only automatic one is Rekordbox;
the missing ones are then asked from you). A better BPM replaces the worse one in the records file (with a dated backup) and in the Discogs "BPM" field,
one line per track with the method: `A1 123 rekordbox` (`tap`, `mic`, `manual`, `beatport`, `deejay`; a line with no method, like `A1 123`, counts as an
old entry; other text you wrote in the field is kept, and every replaced text is logged). A less precise BPM never replaces a more precise one.

## Safety

soundClaudio previews before writing, makes a dated backup before changing a data file, writes files atomically (a temporary file, then a rename) and is
safe to run twice. The service answers only on `127.0.0.1` (this Mac) and does nothing until you press a button in the browser.
