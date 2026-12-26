# Integrating with labClaudio

labClaudio (formerly *djadmin-labels*) is a **standalone app**: it makes labels and fills in missing BPMs with or without any other software.
Other tools, first of all the soundClaudio record tracker website (trackClaudio, formerly djAdmin), use it through the small, stable interface below.
A caller never imports this repo's code and this repo never imports a caller's: they only talk over HTTP on the same
machine (or the command line).

Current interface version: **api 1** (`GET /ping` → `"api": 1`).

## 1. Is it there?

`GET http://127.0.0.1:8766/ping`

```json
{"ok": true, "app": "labClaudio", "aliases": ["djadmin-labels"], "version": "0.5.0", "api": 1, "features": ["labels"],
 "capabilities": ["labels", "missing-bpm", "bpm-record", "rpm-sides", "collection", "bpm-discogs"], "generator": "make_labels_v15"}
```

Callers should check `app` and `api`, and use `capabilities` to decide what to offer (a build without microphone support
simply omits `bpm-record`). `app` was `"djadmin-labels"` before v0.1.7; that old id is listed in `aliases`, so a caller written for it should
accept `app == "labClaudio"` **or** `"djadmin-labels" in aliases`. From v0.3.0 the Mac app is called soundClaudio; `app` stays `"labClaudio"` (this is the labels part of it), `aliases` is unchanged (soundClaudio is the umbrella name, not an alias of this service: a future hub or tracker service may answer as soundClaudio and must not be taken for the labels service), and `features` (`["labels"]`) is new and additive: a service of v0.2.0 and older has no `features`, so never require it. If the request fails, the service is not running: say so and show how to start it
(open the **Install labClaudio** app and press *Update / repair*; or, from a source checkout,
`cd arrivals && "$HOME/Library/Application Support/soundClaudio/labClaudio/venvs/arrivals/bin/python" labels_server.py`, or `./setup.sh --apply --service`;
environments made by `./setup.sh` and by the app live outside the repo, see `venvs.py`; a manual older-Mac install uses `arrivals/.venv`). The port is `[service] port`
in `labclaudio.toml` (default 8766; an old `djadmin.toml` is still read).

## 2. Three ways to use it

**A. Hand over to the page (what the tracker website does today).** Open a browser tab on
`http://127.0.0.1:8766/make?ids=<comma-separated Discogs release ids>`. The page does everything: it checks for missing
BPMs, offers to record them, then generates the labels. The caller needs nothing else. With no `ids` the start page `/`
asks for them.

**B. Call the JSON routes** (to build your own screen):

| Route | Request | Response |
|---|---|---|
| `GET /missing?ids=1,2[&no_mb=1]` | release ids | `{"missing":[{"discogs_id","pos","artist","release","track","rpm","catno"}], "unknown":[ids], "speeds":[{"discogs_id","artist","release","sides":["A","B"],"current":{"A":"45"}}]}` or `{"error"}` |
| `POST /bpm/analyze` | body = WAV clip (≤ 12 MB), `Content-Type: audio/wav` | `{"bpm","confidence":"high\|medium\|low","alternatives":[],"windows":[]}` |
| `POST /bpm/save` | `{"id","pos","bpm","source"?}` (`source` `mic` or `manual`) | `{"ok":true,"changed","records","discogs"}` or `{"ok":false,"error"}`; stored in `bpm_overrides.csv`, in the records file and in the Discogs BPM field as `A1 123 <method>` (a more precise BPM already on record is kept; the Discogs write failing does not undo the local save; capability `bpm-discogs`) |
| `GET /collection`, `GET /api/collection?page=N` | | the standalone Collection page, and its data: `{"items":[{"id","added","artist","title","label","catno","year","recorded","tracks","with_bpm","worst","best"}],"page","pages","total"}`, newest additions first, 100 per page (capability `collection`) |
| `POST /rpm/save` | `{"id","sides":{"A":"45","B":"33"}}` | `{"ok":true}` or `{"ok":false,"error"}`; speed of each side of a "33/45" release, stored in `rpm_sides.csv` (the `/make` page asks for it; `GET /missing` also returns `speeds`: the releases still to ask about) |
| `POST /labels` | `{"ids":[...], "no_mb":bool, "dry_run":bool, "section":"latest"?}` (`latest`: releases you already own and never labelled go to the Latest labels cube) | `{"ok","out","pdf","bpm_pdf"}`; opens the PDF in Preview (`bpm_pdf` is only true with the 51 × 29 format, whose BPM is a second label) |

Routes added in v0.1.6: `GET /bpm/tracks?ids=` (BPM editor list), `GET /bpm/check?bpm=&styles=` (is a BPM plausible), `GET /bpm/guide[?styles=]`
(learned tempo guide, `per_style`), `GET /collection/outside?ids=` (releases not in the Discogs collection), `POST /collection/add {ids}`
(a job: adds each release once, never a second copy, and writes its BPMs; strict origin check).

**C. Command line** (scripts, cron, other tools on the same Mac), from `arrivals/`:

```sh
PY="$HOME/Library/Application Support/soundClaudio/labClaudio/venvs/arrivals/bin/python"   # or arrivals/.venv/bin/python in a manual older-Mac install
"$PY" arrivals.py gaps --ids 1,2 --no-mb                  # JSON, read-only
"$PY" arrivals.py set-bpm --id 1 --pos A1 --bpm 122 --source mic
"$PY" arrivals.py run --ids 1,2 --dry-run                 # then without --dry-run
```

## 3. Who may call it (browser)

The service listens on `127.0.0.1` only. A browser page may call it if its `Origin` is the service's own pages (127.0.0.1 and localhost), an exact origin you list in `labclaudio.toml`,
or an Apps Script page you opted in with `script_hosts` (pin the sandbox host `<name>-script.googleusercontent.com`; `["*"]` allows any for reads). By default Apps Script origins are refused:

```toml
[integration]
allowed_origins = ["https://tracker.example.com"]
script_hosts = ["n-abc123-0lu-script.googleusercontent.com"]   # opt-in: only this sandbox host may call
```

The tracker's live website may read `GET /ping` only (CORS), so its hub page can show the version.

`POST` routes refuse any other origin (403). Opening `/make` in a tab is a plain navigation and needs no allow-listing.

## 4. Versioning

* Adding a route, a field or a capability does **not** change `api`.
* A breaking change (renamed route, removed or retyped field) raises `api` to 2, and the old routes stay for one release.
* Renaming the app id is not a breaking change as long as the old id stays in `aliases` (done in v0.1.7: `djadmin-labels` → `labClaudio`).
* `version` is the app's own release number (the `VERSION` file).

## 5. What a caller should do (the tracker website)

* Keep one setting for the address (for the website: `LABELS_URL` in `site/config.js`, default `http://127.0.0.1:8766`).
* Call `/ping` when the page opens; enable the button when it answers, otherwise show "labels service off" with the start command.
* Pass only the Discogs release ids the user picked; never build labels or BPMs on the caller's side.
