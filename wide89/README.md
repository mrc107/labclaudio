# 89 × 36 mm info label

The wider label: artist, title, label · catalogue number, year · country · RPM, styles, a QR code to the Discogs release,
and a BPM scale along the top edge. It is the default size of labClaudio (`[labels] format = "89x36"` in `labclaudio.toml`).

## Layout

The bands are fixed (usable area 86.97 × 33.97 mm, 1.02 mm safe margin); text shrinks to fit inside its band.

| Zone | From top (mm) | Height |
|---|---|---|
| BPM scale (43 circles, 75-172 BPM) | 0 – 6.51 | 6.51 |
| Artist | 6.51 – 15.68 | 9.17 |
| Title | 17.39 – 23.37 | 5.98 |
| Label · catalogue number | 25.08 – 28.87 | 3.79 |
| Bottom row (year, country, RPM, styles) | 30.58 – 33.57 | 2.99 |

The QR code (12.3 mm) sits top-right under the scale. One typeface, Fira Sans Condensed, minimum 6 pt.

## Printing

Print at **100 %** (Actual size, no "fit to page") on 89 × 36 mm stock. The page is portrait (36 × 89 mm), as label printer drivers expect.
On a DYMO LabelWriter 450 use the custom page size so the driver does not clip the edges:

```sh
lp -d DYMO_LabelWriter_450 -n 1 -o media=Custom.102.05x252.28 labels_89x36.pdf      # -n = copies
```

(`lp` sends a file to a printer; `-d` names the printer; `-o` sets a driver option.)

## Files

```
release/make_labels_info89.py   the generator (it imports the building blocks next to it, see release/README.md)
make_all.py                     all releases -> one PDF + index
render.py, render_bpm.py        render helpers
bpm89_all.py                    all BPM labels -> one PDF (one page per disc)
```

Normally you do not run these yourself: labClaudio calls them when you press **Make labels**.
