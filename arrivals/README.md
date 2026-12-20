# New records → Discogs → labels

One command turns "the records I just added to Discogs" into printed shelf labels.

```
open the box
   │
   ▼
1. add each record to Discogs ── barcode scan in the Discogs app (exact pressing)
   │                             or: arrivals.py find / add  (for records without a barcode)
   ▼
2. arrivals.py run ───────────── new collection items → tracklist + BPM → records_vN+1.csv
   │                             → New arrivals cube in the shelf plan → labels PDF (shelf order)
   ▼
3. print batches/<date>/labels_89x36.pdf (100 %, 89 × 36 mm, no fit-to-page; the size is `[labels] format` in `labclaudio.toml`)
```

## The make-labels page (`/make`)

Other tools can open the make-labels page directly (see [../docs/integration.md](../docs/integration.md) for the routes and who may call them),
at `http://127.0.0.1:8766/make?ids=<release ids>`. You can also open it yourself. The service
(`labels_server.py`) runs as a LaunchAgent (`~/Library/LaunchAgents/local.soundclaudio.labclaudio.plist`, log
`~/Library/Logs/soundClaudio/labclaudio.log`) and starts Colima itself when needed. Restart it with
`launchctl kickstart -k gui/$(id -u)/local.soundclaudio.labclaudio`.

On that page:

1. **Check.** It asks the service which tracks have no BPM (`arrivals.py gaps`, read-only). Partial releases count: one gap
   is enough.
2. **Record the missing ones (optional).** "The BPM is missing for N tracks": *Record and compute* or *Print anyway*.
   For each missing track it shows the release, then you put the disc on and start the turntable (normal speed, pitch 0).
   The page records 25 s from the input you choose (built-in mic, audio interface or line-in; the choice is remembered)
   with echo cancellation, noise suppression and auto-gain **off**. The clip goes to `bpm-listen`, which answers with a BPM,
   a confidence (`high` only if three windows agree) and the half/double alternatives. You choose **Use**, **Try again**,
   **type it yourself** (type the number) or **Skip**.
3. **Save.** The value goes to `bpm_overrides.csv` with `source = mic`.
4. **Generate.** *Make labels* runs the normal `arrivals.py run` and opens the PDF in Preview. The label printed from this page is the **89 × 36 mm** info label, with the BPM scale on the label itself (so there is no separate BPM PDF). Set `[labels] format = "51x29"` in `labclaudio.toml` for the old shelf label plus its BPM label.

### The app window (v0.1.4)

`http://127.0.0.1:8766/` is one page, `arrivals/ui/app.html`: **New arrivals**, **Collection** (with a print queue in shelf order) and the
**Make labels** steps (BPM check, side speeds, microphone BPM, assembly, PDF). It talks to the same routes as before, so `/make?ids=..&src=..`
links keep working. `/api/collection` now also returns `order` and `shelf` (from `shelf/shelf_plan.csv`) and `store` (`stored` when a finished
label is in `labels_store/`). The previous plain pages stay at `/classic`, `/classic/collection` and `/classic/make`. Edit `ui/app.html` and
reload: it is read on every request, no restart needed (changes to `labels_server.py` still need one).

### The label store

Every label the app draws is kept in `labels_store/<format>/<release id>.pdf` (next to a `.fp` fingerprint). When you select releases,
the service looks each one up: a stored label is **reused** if nothing it shows has changed (the track rows with their BPMs, label and
catalogue number, the 33/45 side speeds, the label sheet, the format and the generator code); only missing or changed labels are drawn.
The chosen labels are then put together **in shelf order** into the usual `batches/<date>/selection/labels_<format>.pdf`, ready to print
in one go. The log line says what happened: `label store: 38 label(s) reused, 2 drawn`. A newly recorded or better BPM changes that
release's fingerprint, so exactly that label is redrawn. If anything goes wrong the app draws every label as before. Safe to delete the
folder at any time (everything is drawn again); not part of the package or git. Only the info label is stored: the separate BPM label of
the 51 x 29 format is still drawn each time.

| Route | What |
|---|---|
| `GET /ping` | is the service up |
| `GET /make?ids=` | the page above |
| `GET /missing?ids=` | `{"missing": [...], "unknown": [...]}` via `arrivals.py gaps` (`&no_mb=1` skips MusicBrainz) |
| `POST /bpm/analyze` | body = WAV clip (up to 12 MB) → `{"bpm", "confidence", "alternatives", "windows"}` |
| `POST /bpm/save` | `{"id","pos","bpm","source"}` → `arrivals.py set-bpm` (overrides + records + Discogs field) |
| `GET /collection` | standalone page: the whole collection, tick boxes → `/make` |
| `POST /labels` | `{"ids": [...]}` → `arrivals.py run`, then the PDF is opened (for the 51 × 29 format, also the BPM PDF) |
| `GET /bpm/tracks?ids=` | BPM editor list: every track with its current BPM and source |
| `GET /bpm/check?bpm=&styles=` | is a tapped / typed BPM plausible for these styles (`ok`, `kind`, `guides`, `style`) |
| `GET /bpm/guide` | the learned tempo guide; `?styles=a,b` gives one track's guides plus `per_style` |
| `GET /collection/outside?ids=` | which releases are not in the Discogs collection |
| `POST /collection/add` | `{"ids": [...]}` → adds them (never a second copy) and writes their BPMs; poll `/bpm/push?job=` |

Safety: bound to `127.0.0.1`; POSTs are answered only for the service's own page or an `Origin` you allowed in `labclaudio.toml` (see docs/integration.md); the
clip is analysed in a temporary folder and deleted; nothing is written except `bpm_overrides.csv` (idempotent, atomic, one
timestamped backup the first time it changes each day) and the label batch. The first run asks the browser for microphone
access. Release IDs that are not yet in `records` are looked up on Discogs first, which can take minutes.

### New in v0.1.6: editing BPMs, adding to Discogs, tempo warnings, the tap player

**Edit BPMs.** Every release in the Collection has an *Edit* button next to its BPM meter, and New arrivals has an *Edit BPMs* button.
The editor lists each track with the BPM the label would print and where it came from. Per track you can:
* **Re-tap**: tap along to the record again; the new value replaces the old one.
* **Re-scan**: measure it again with the microphone (experimental). *Skip* or *‹ Back to the BPMs* returns without saving.
* **½** and **×2**: halve or double a value that was caught at the wrong speed.
* **Played at 33**: for a 45 rpm side you played at 33⅓ (the BPM is multiplied by 0.741).
Corrected values are saved as *checked*, the most trusted kind, and go to the Discogs BPM field like any other. *Make labels for this release*
takes you straight to the Make-labels steps; *Back* returns to where you opened the editor, and your ticks in the Collection are kept.

**Adding releases to Discogs at the end.** When you make labels for a release that is not in your Discogs collection yet (for example one
searched by ID), the last step shows *Not in your Discogs collection yet* with **Add to my Discogs collection** and **Not now**. Adding
puts one copy in your collection (never a second one) and writes the BPMs saved on this Mac into its Discogs BPM field. You see
"n of N done" while it works. If some fail, *Try again* only resends the ones not added yet. *Not now* changes nothing on Discogs; the BPMs
stay saved on this Mac.

**The tempo warning and the Tempo guide.** The app learns the usual tempos of each style from your own BPMs (tapped, typed or confirmed)
and from Rekordbox. If a tapped or typed value looks wrong for the release's styles (about half, double, or unusual), it warns you, for
example "300 is unusual for Deep House (usually 124.4)", and you can keep it (saved as checked) or fix it. A record with several styles
is checked against each style's own range, so 70 and 124 can both be fine on a Dubstep / Deep House release. The tap page shows a hint
like "Usual: Deep House ~124 · Dubstep ~70" (up to 3 styles). In the BPM editor, open **Tempo guide** to see the whole learned table.
Learned tempos only ever stop a BPM from being halved or doubled by the built-in style rule; they never change a value on their own.

**The tap-page player and the space-bar bar.** When a release has a video, the Tap page shows the player next to the Discogs vinyl
tracklist (the playing track is highlighted), so you can compare titles before tapping. Tap with the space bar or the Tap button. When
you click into the player, it takes the keyboard and the space bar would only pause the video: a bar **Click here to tap with the space
bar** then appears over the Tap area. Click it and the space bar taps again.

## The dashboard (alternative, standalone)

```sh
cd ~/labClaudio/arrivals
.venv/bin/python dashboard.py        # opens http://127.0.0.1:8765, this computer only
```

1. **Confirm the box.** Records the record tracker shows as arrived/paid are pre-ticked (the
   shipment guess); open orders are listed unticked below. Untick what isn't there, tick an open order
   that came too, or search Discogs for anything that isn't in the tracker and add it.
2. **Pick the exact release.** Each row searches Discogs by catalogue number. When exactly one vinyl
   release has that exact cat#, it is preselected (and says so); otherwise you choose, or paste a
   release ID / URL. Nothing is ever picked by artist/title alone.
3. **Add ticked to Discogs** shows the list and asks once more; it tops each release up to the number
   of copies, so pressing it twice never adds duplicates.
4. **Make labels** runs `arrivals.py run` for exactly the ticked releases, then links the PDF.

The tracker list comes from `batches/<date>/tracker_releases.csv` (the Releases tab of the
tracker sheet; File → Download → CSV). The box you confirm is
saved in `batches/<date>/box.json`.

## Settings

Per-person and per-machine values (Discogs user, Rekordbox path, ports, the Docker image name, extra allowed origins) live in
`../labclaudio.toml`, copied from `../labclaudio.example.toml`. The root README and [../docs/integration.md](../docs/integration.md)
describe `./setup.sh`, `./doctor.py` and the interface other tools use.

## Setup (once)

`../setup.sh` does the steps below (it previews first); they are listed so you can see what it does.

```sh
cd ~/labClaudio/arrivals
uv venv --python 3.12 .venv                     # private Python for this tool
uv pip install --python .venv/bin/python -r requirements.lock.txt   # pinned versions
docker build -t labels-render docker           # the label generator, with the fonts it expects
```

* `uv venv --python 3.12 .venv` makes an isolated Python in `.venv`, so nothing touches the system Python.
* `docker build -t labels-render docker` builds an image named (`-t`) labels-render from the `docker/`
  folder (its Dockerfile plus the two Liberation Narrow fonts). Colima must be running.

Discogs token: `export DISCOGS_TOKEN=...` (from discogs.com/settings/developers), or the one in
`~/.discodos/config.yaml` is used.

## Each batch

```sh
cd ~/labClaudio/arrivals
.venv/bin/python arrivals.py run --dry-run      # see what's new and how many BPMs were found
.venv/bin/python arrivals.py run                # write records, shelf plan, labels
```

`run` picks up everything added to the collection since the last run (`--since 2026-12-01` to choose).
Close Rekordbox first, so it can read its BPMs (read-only). `--no-mb` skips the slow MusicBrainz step.

### Records without a barcode

```sh
.venv/bin/python arrivals.py find "Nectar Drops Of Nectar" --catno PRIVATEPARTS11
.venv/bin/python arrivals.py add 12345678            # dry run: shows what it would add
.venv/bin/python arrivals.py add 12345678 --yes      # adds it to the Uncategorized folder
```

`add` skips a release that's already in the collection unless you pass `--again` (second copy).

### Missing BPMs

Tracks with no BPM are listed in `batches/<date>/missing_bpm.txt`. Either record them from the **Labels** page (above),
or put numbers from Beatport or deejay.de in `bpm_overrides.csv` (`discogs_id,pos,bpm,source`) and run `run` again the same
day: it rebuilds the same batch (same records file, same labels PDF) instead of starting a new one.

Two small commands do the same from the terminal:

```sh
.venv/bin/python arrivals.py gaps --ids 38712951,37749063 --no-mb   # JSON: tracks with no BPM (read-only)
.venv/bin/python arrivals.py set-bpm --id 38712951 --pos A1 --bpm 122 --source mic   # one value into bpm_overrides.csv
```

* `--ids` is a comma-separated list of Discogs release IDs; `--no-mb` skips the slow MusicBrainz step.
* `set-bpm` is idempotent (same value: nothing written), replaces an older row for the same track, refuses BPMs outside
  40–300, writes atomically and keeps a timestamped backup of the first change each day.

## Where BPMs come from (the most precise method wins)

Every track keeps the method of its BPM (`bpm_source` in `records_vN.csv`). Precision, best first (`arrivals/bpm_store.py`, `RANK`):

1. **Rekordbox** analysis (`master.db`, read-only, Rekordbox closed): the best. A track that has it is never searched again.
2. **Beatport** numbers (`arrivals/bpm_overrides.csv`, by hand or by Claude in a browser).
3. **Tap tempo** (`tap`, tapped along to the record on the Make-labels page, about ±1 BPM) and **deejay.de** numbers, equal.
4. **Microphone** (`mic`, experimental: off by 5–16% in a real test on 2026-12-18) and **typed by hand** (`manual`), equal.
   (Order changed on 2026-12-19: the microphone used to rank second.)
5. Your older Discogs "BPM" field entries and DiscoDOS (origin unknown).
6. MusicBrainz + AcousticBrainz (old releases only; printed with `~`; only tried when nothing else exists).

When a label is printed, a track is searched **only with methods above the one it already has, never below** (today the only automatic one is Rekordbox;
the missing ones are then asked from you). A better BPM replaces the worse one in the records file (timestamped backup, first change of the day) and
in the Discogs "BPM" field, one line per track with the method: `A1 123 rekordbox` (`tap`, `mic`, `manual`, `beatport`, `deejay`; a line with no method, like `A1 123`, counts as an old entry; other text you wrote in the field is kept; every replaced text is logged in `arrivals/bpm_field_log.csv`).
A less precise BPM never replaces a more precise one. `arrivals.py run --no-discogs` / `set-bpm --no-discogs` skip the Discogs write.

**Standalone** (open `http://127.0.0.1:8766/` yourself, not from another tool): **New arrivals** (paste release IDs) and **Collection** (`/collection`: the whole
Discogs collection, newest additions first, tick boxes, the BPM state of each release; tick some and press *Make labels*).
A release ticked in the Collection list (already yours, never labelled; any age) goes to the **Latest labels** shelf-plan cube (`[labels] old_section`; created after New arrivals the first time, with that cube's position fields copied as a placeholder: edit them in `shelf/shelf_plan.csv`), not to New arrivals.

## What it writes

| File | Change |
|---|---|
| `../records_vN+1.csv` | new file: previous records + new tracks (old file untouched) |
| `../shelf/shelf_plan.csv` | new records inserted in the New arrivals cube; backup `.bak_<time>` first |
| `batches/<date>/tracks.csv`, `collection.csv` | this batch only |
| `batches/<date>/labels_89x36.pdf` | the labels, in shelf order (`labels_51x29.pdf` with the 51 × 29 format) |
| `bpm_overrides.csv` | only through `set-bpm` / the Labels page; backup `.bak_<time>` before the day's first change |
| `state.json` | date of the last run |

The label layout is whatever `../release/make_labels_v14.py` draws (`--generator` or `[service] generator` in `labclaudio.toml` to pick another).

## Tests

```sh
.venv/bin/python -m pytest -q tests
```
