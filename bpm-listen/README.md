# bpm-listen

Estimates the BPM of a record from an audio clip: a file, the built-in microphone, or a line-in. **Prototype.** It reads or
records audio and never writes to a library or database.

It is the "ear" of the labClaudio label flow: when the **Labels** page finds tracks with no BPM, the page records a clip in
the browser and the labels service (`arrivals/labels_server.py`, route `POST /bpm/analyze`) runs
`bpm_listen.py analyze clip.wav --json` and returns the result. The user confirms it and it is saved to
`arrivals/bpm_overrides.csv` with `source = mic`. See [../arrivals/README.md](../arrivals/README.md).

## Setup (own venv, Python 3.12; librosa does not support the newest Python yet)

```sh
uv venv --python 3.12 .venv && uv pip install --python .venv/bin/python -r requirements.lock.txt
```

The labels service uses this folder (`[paths] bpm_listen` in `labclaudio.toml`, default `bpm-listen`) and its environment. Since 2026-12-18 `./setup.sh --apply` puts that environment in `~/Library/Application Support/labClaudio/venvs/bpm-listen` (outside the repo, see `venvs.py`); a `.venv` made by hand here with the command above still works as a fallback. Versions are pinned in
`requirements.lock.txt`; `./setup.sh --apply` at the repo root creates the environment from it.

## Use

```sh
.venv/bin/python bpm_listen.py selftest                      # synthetic click tracks at known tempi
.venv/bin/python bpm_listen.py analyze clip.wav              # BPM of a file; add --json for the service
.venv/bin/python bpm_listen.py record --list-devices         # input devices
.venv/bin/python bpm_listen.py record --seconds 25 --save clip.wav   # record from the default input, analyse, keep the WAV
.venv/bin/python bpm_listen.py eval cases.csv                # CSV columns: path,expected_bpm -> accuracy report
```

* `--device N` picks an input; `--save` writes the clip atomically (`.tmp` then rename).
* The first `record` makes macOS ask for microphone access for the terminal.
* `eval` counts a hit within 2 % (at least 1.5 BPM) and reports octave errors (half or double) separately.

## How it works

Onset strength → autocorrelation → peaks scored with a mild tempo prior and their half/double harmonics → folded into
75–172 BPM (the range of the label's 43-circle scale) → refined in 0.1 BPM steps with a phase-independent beat-frequency
measure. Three overlapping 14 s windows must agree for confidence `high` (two: `medium`, else `low`); the result also lists
the half and double tempo to try if it sounds wrong.

## Recording tips

Best: a line-out of the mixer into any input. A microphone works but hears the room: put it close to a speaker. Play at the
record's correct speed (33 or 45) with the pitch at 0, otherwise the BPM is for the wrong speed.

## Known limits

* Tested on synthetic clips only. A synthetic 170 BPM clip is misread (136.4, confidence `low`); real music is untested.
  Measure with `eval` (files, then microphone recordings of the same tracks) before trusting it.
* Tempo-octave errors are reduced by folding into the range, not removed.
