# 89 × 36 mm generators

Same building blocks as the 51 x 29 generators (now in this same folder, see below), set up for the 89 mm stock; see [../README.md](../README.md).
Run `make_labels_info89.py` (the others are imported by it).


---

## 51 x 29 mm generators (formerly `release/README.md`)

The 51 x 29 mm generators now live in this same folder (one copy, `LABEL_W` defaults to 51); the old separate `release/` folder was moved to the pre-tidy backup. The text below is its README, kept as it was.


Part of [labClaudio](../../README.md). The wider 89 × 36 mm info label is in [../](../README.md).
The local service that makes these labels from your browser is in [../../arrivals/](../../arrivals/README.md).

## Why are there files called v4 … v15?

They are building blocks: each one imports the previous one (v15 imports v14, which imports v12, v11, v10, v9 and v4).
**Only `make_labels_v15.py` (51 × 29 mm) and `make_labels_info89.py` (89 × 36 mm) are run directly.**
Do not delete the others: the generators stop working without them.

## What the labels show

* **Track-info label:** artist, title, label · catalogue number, year / country / RPM, styles, and a QR code to the release on Discogs (top-right corner).
* **BPM label** (`bpm_label.py`), meant for the top edge of the sleeve so it shows while flicking through the crate.

Print at **100 %** (Actual size), paper size = the label (51 × 29 mm). The pages have no margins, so the driver must not "fit to page".

## Reading the BPM label

```
──┼──┼──┃──┼──┃█─┼──┼──┼──┼──┼──┼──        overview: every track, marks only
A1 B1    143   ┼──┼──┼──┼──┼──┼──┃──┼──┼   one row per track group
A2       115   ┼──┼──┼──┼─┃┼──┼──┼──┼──┼
B3       —     ┼──┼──┼──┼──┼──┼──┼──┼──┼   no BPM known
Artist — Title · CATNO                     which sleeve it goes on
```

* The scale runs **65 to 175 BPM**, a tick every 10 BPM from 70 to 170. All rows use the same width on every label, so a BPM is always at the same spot.
* Tracks within 4 BPM share a row; the number is the centre of the group and the mark is as wide as its range. Rows follow the order on the record.
* An arrowhead at either end means the track is off the scale; the real number is printed next to it.
* Records with more groups than fit in one column (big compilations) use two columns, each with a half-width scale.

## Files

```
make_labels_v15.py   track-info label (header + QR)           <- run this one
bpm_label.py         BPM label
make_labels_v14.py   building block: header fitting, scale helpers
make_labels_v9 … v12 building blocks used by the above
make_labels_v4.py    building block: fonts, fitting, header layout
fit_labels.py        name cleaning and width fitting rules
fonts/               Fira Sans Condensed (latin + latin-ext, 4 weights; licence in fonts/OFL.txt)
```

Design notes, test commands and print-run details for developers are kept in the development repository.
