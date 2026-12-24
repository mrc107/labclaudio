# Shelves: your shelves

Shelves is the part of soundClaudio that tells you where each record lives. You tell it how your crates (the boxes or slots that hold records) are arranged. It works out which release goes in which crate, and it prints the order.

The Shelves tab has three views:

* **Crates**: a map of every crate, with how full each one is.
* **Releases**: a table of the releases in one crate.
* **Tracks**: the same, but one row per track. Good for filtering by tempo.

Nothing is written to your shelf plan until you press a button that says so.

## Words used on this page

* **Shelf**: a group of crates that stand together, such as a cube shelf, a wall rack or a cabinet.
* **Crate**: one box or slot. Each crate has a code like `B2.3`. The letter is the shelf, `2` is the column, `3` is the row.
* **Records per crate** (capacity): how many releases fit in one crate. You choose a number from 20 to 120.
* **Shelf plan**: the list that says which release goes in which crate, in print order.

## Setting up your shelves

Open **Shelves** in the app, then press **Set up your shelves**. The wizard has these steps:

1. **Number of shelves.** Type 1 to 10.
2. **Shape each shelf.** For each shelf, type a name, the number of **columns** (across, 1 to 8) and **rows** (high, 1 to 8). A shelf with 5 columns and 2 rows has 10 crates. The grid on screen shows you the crate codes as you type.
3. **Reading order.** Choose **By columns** (down the first column, then the next one to the right) or **By rows** (along the top row, then the next row down). This decides which crate comes first when the records are sorted.
4. **How full is a crate?** Set records per crate.
5. **To file (optional).** Keep one crate for records you have not filed yet. The newest records wait there, unsorted, until you have time to file them. Choose which crate, and how many records it holds.
6. **Preview.** See where your records would go. Then press **Next** and **Finish** to create the plan.

Good to know: a crate shows how full it is. "too full" means it holds more than the records per crate you set. Go back a step and change the number, or add a shelf.

## Reading the preview

The preview is a sentence summary, not a change. It tells you:

* how many releases fit (for example "320 releases in 20 crates");
* how many crates each section gets;
* which releases would move compared with the current plan;
* any warnings, such as a section that has no crate.

Previewing saves your **layout** (the shape you chose). The old layout is kept as a backup. Previewing does **not** touch your shelf plan.

## Moving releases

You can move a release by hand. This is useful when you put a record back in a different place.

1. Find the releases. Use the search box (artist, title, label, track, style) or the filters on the left (year, label, style, and so on).
2. Tick the releases you want to move. Use **Select all shown** to tick everything in the list.
3. Press **Move to...**. Pick a crate from the **Shelf map** or the **List**.
4. Read the dialog. It says how many releases will move and how full the target crate will be. **Nothing changes until you confirm.**
5. Press **Move**.

A moved release is **pinned**. A pin means "keep this one here, even when I re-plan." Pins survive every later re-plan.

If the target crate is over capacity, the dialog warns you. You can still move, but the crate will be too full.

## The track filter (move by BPM)

Use the **Tracks** tab to find records by tempo.

1. Type a BPM range in the **BPM range** box, for example `88-92`, or one number, for example `90`.
2. The table shows only the tracks in that range. Each row is one track. The summary line says how many tracks and how many releases they belong to, for example "30 tracks on 28 releases".
3. Choose what a tick selects:
   * **Select tracks**: only the tracks you tick.
   * **Select whole releases containing them**: the whole release that holds each ticked track. Use this when a record must stay in one crate.
4. Press **Move to...** and pick a crate. The dialog says how many releases will move, for example "28 releases will move to C1.2".
5. Confirm with **Move**.

Example: you want all records between 88 and 92 BPM in crate C1.2. Type `88-92`, press **Select all 30** (or tick the rows), choose **Select whole releases containing them**, then **Move to...** C1.2. Check the count in the dialog, then press **Move**. Every release that has a track in that range now sits in C1.2.

## Undo

Press **Undo last move** to put back the last move. Undo goes back one step only. It works after you close the page too, until you make another move.

Undo does not show what it will change before it runs. It puts back the pins and the shelf plan as they were before the last move.

## Where your files live

Your data folder is `~/labClaudio` by default. The shelf files are in its `shelf` folder:

| File | What it is |
|---|---|
| `shelf/shelf_layout.json` | The shape of your shelves (shelves, columns, rows, capacity, to file). |
| `shelf/pins.json` | The releases you moved by hand. Every re-plan keeps them. |
| `shelf/shelf_plan.csv` | The shelf plan itself: crate, section and print order for each release. |
| `shelf/shelf_undo.json` | What the last move changed, so Undo can put it back. |
| `shelf/*.bak_YYYYmmdd_HHMMSS` | Timestamped backups. Each time a file is replaced, the old copy is kept next to it. |

The app keeps these backups, and it does not delete them itself. To keep a safe copy, copy the whole `shelf` folder before you make big changes. Files are written in one step (a temporary file, then a rename), so a crash should not leave a half-written file.

## If something looks wrong

* The page says **Set up your shelves**: there is no layout yet, or the plan has no records. Run the wizard.
* A release is in the wrong crate: check **Undo last move**. Then move it again by hand.
* You want to start again: copy `shelf/` somewhere safe first, then run the wizard again.

## Add to Bandcamp cart

The toolbar button **Add to Bandcamp cart** adds the releases you selected (or, with nothing selected in Releases or Tracks, the ones your filters show) to your Bandcamp cart. Nothing is bought; you check out on bandcamp.com yourself. How it works, the results it reports and its limits: [bandcamp-cart.md](bandcamp-cart.md).
