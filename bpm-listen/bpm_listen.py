#!/usr/bin/env python3
"""bpm_listen: estimate the BPM of a record from an audio clip. Prototype: reads or records audio, never writes to
any library or database.

  bpm_listen.py analyze clip.wav            BPM of a file (line-in, phone upload, anything soundfile/librosa reads)
  bpm_listen.py record --seconds 25         record from the default input (built-in mic works) and analyze
  bpm_listen.py record --list-devices       show the input devices
  bpm_listen.py eval cases.csv              CSV with columns path,expected_bpm -> accuracy report
  bpm_listen.py selftest                    synthetic click tracks at known tempi (checks the maths, not real music)

Method: onset strength -> autocorrelation -> peaks scored with a mild tempo prior and their half/double harmonics ->
folded into LO..HI (same range as the 43-circle label scale). Three overlapping windows must agree for 'high' confidence.
"""
import argparse
import csv
import sys
from pathlib import Path

import numpy as np

SR = 22050
HOP = 512
LO, HI = 75.0, 172.0                  # the BPM range of the label scale
PRIOR_CENTER, PRIOR_SPREAD = 118.0, 0.55   # log-normal bump, only a tie-breaker between octaves


def fold(bpm, lo=LO, hi=HI):
    """Bring a tempo into [lo, hi) by doubling or halving (fixes the classic octave error)."""
    while bpm < lo:
        bpm *= 2
    while bpm >= hi:
        bpm /= 2
    return bpm


def tempo_candidates(y, sr=SR):
    """-> list of (bpm, score) sorted best first, for one mono clip."""
    import librosa
    env = librosa.onset.onset_strength(y=y, sr=sr, hop_length=HOP)
    env = env - env.mean()
    if not np.any(env):
        return []
    ac = librosa.autocorrelate(env, max_size=int(8 * sr / HOP))        # up to 8 s of lag
    ac = ac / (ac[0] + 1e-9)
    fps = sr / HOP
    lags = np.arange(1, len(ac))
    bpms = 60.0 * fps / lags
    cands = {}
    for lag, bpm in zip(lags, bpms):
        if 30 <= bpm <= 400 and 0 < lag < len(ac) - 1 and ac[lag] > ac[lag - 1] and ac[lag] >= ac[lag + 1]:
            f = fold(bpm)
            support = ac[lag]
            for k, w in ((2, 0.5), (0.5, 0.5)):                          # a real tempo also shows at 2x and 1/2x
                l2 = int(round(lag * k))
                if 0 < l2 < len(ac):
                    support += w * ac[l2]
            prior = np.exp(-0.5 * (np.log2(f / PRIOR_CENTER) / PRIOR_SPREAD) ** 2)
            key = round(f)
            cands[key] = max(cands.get(key, 0), support * (0.6 + 0.4 * prior))
    return sorted(cands.items(), key=lambda kv: -kv[1])[:5]


def refine(y, bpm, sr=SR):
    """Sub-integer tempo: strongest beat-frequency of the onset envelope in 0.1 BPM steps (phase independent, |DFT|)."""
    import librosa
    env = librosa.onset.onset_strength(y=y, sr=sr, hop_length=HOP)
    env = env - env.mean()
    fps = sr / HOP
    n = np.arange(len(env))
    best, best_s = bpm, -1.0
    for b in np.arange(bpm - 2.5, bpm + 2.51, 0.1):
        s = abs(np.sum(env * np.exp(-2j * np.pi * (b / 60.0 / fps) * n)))
        if s > best_s:
            best, best_s = b, s
    return round(float(best), 1)


def analyze_signal(y, sr=SR):
    """-> dict(bpm, confidence, alternatives, windows)."""
    secs = len(y) / sr
    if secs < 8:
        return dict(bpm=None, confidence="too short (need 8+ s)", alternatives=[], windows=[])
    wlen = min(secs, 14.0)
    starts = np.linspace(0, secs - wlen, 3) if secs > wlen + 1 else [0.0]
    per = []
    for s in starts:
        seg = y[int(s * sr):int((s + wlen) * sr)]
        c = tempo_candidates(seg, sr)
        per.append(c[0][0] if c else None)
    whole = tempo_candidates(y, sr)
    if not whole:
        return dict(bpm=None, confidence="no rhythm found", alternatives=[], windows=per)
    top = whole[0][0]
    agree = sum(1 for p in per if p and abs(p - top) <= max(2, top * 0.02))
    conf = "high" if agree == len(per) else "medium" if agree >= 2 else "low"
    alts = [round(top / 2, 1) if top / 2 >= 40 else None, round(top * 2, 1)]
    return dict(bpm=refine(y, top, sr), confidence=conf, alternatives=[a for a in alts if a], windows=per)


def load(path):
    import librosa
    y, _ = librosa.load(path, sr=SR, mono=True)
    return y


def record(seconds, device=None):
    import sounddevice as sd
    print(f"recording {seconds:.0f} s ... (first run: macOS asks for microphone access for the terminal)", file=sys.stderr)
    x = sd.rec(int(seconds * SR), samplerate=SR, channels=1, dtype="float32", device=device)
    sd.wait()
    y = x[:, 0]
    peak = float(np.max(np.abs(y)))
    if peak < 0.01:
        print("warning: signal is almost silent: wrong input device or volume too low", file=sys.stderr)
    return y


def report(res):
    if res["bpm"] is None:
        print(res["confidence"])
        return
    print(f"BPM {res['bpm']}   confidence {res['confidence']}   (windows: {res['windows']}; if wrong try {res['alternatives']})")


def selftest():
    """Click tracks: kick on the beat, hi-hat on the off-beat, a little noise. Expect the tempo back within 1 BPM."""
    rng = np.random.default_rng(1)
    ok = True
    for bpm in (78, 95, 110, 125, 140, 160, 170):
        secs = 24
        y = np.zeros(secs * SR, dtype="float32")
        beat = 60.0 / bpm
        t = np.arange(int(0.12 * SR)) / SR
        kick = np.sin(2 * np.pi * 55 * t) * np.exp(-t * 30)
        hat = rng.standard_normal(len(t)) * np.exp(-t * 90) * 0.25
        for i in range(int(secs / beat)):
            p = int(i * beat * SR)
            y[p:p + len(kick)] += kick[:len(y) - p]
            q = int((i + 0.5) * beat * SR)
            y[q:q + len(hat)] += hat[:max(0, min(len(hat), len(y) - q))]
        y += rng.standard_normal(len(y)).astype("float32") * 0.02
        res = analyze_signal(y)
        good = res["bpm"] is not None and abs(res["bpm"] - bpm) <= 1.0
        ok &= good
        print(f"{bpm:>4} -> {res['bpm']}  {res['confidence']:<6} {'OK' if good else 'FAIL'}")
    sys.exit(0 if ok else 1)


def evaluate(csv_path):
    n = hit = octave = 0
    for row in csv.DictReader(open(csv_path, newline="", encoding="utf-8")):
        exp = float(row["expected_bpm"])
        res = analyze_signal(load(row["path"]))
        n += 1
        if res["bpm"] is None:
            print(f"?   {row['path']}  {res['confidence']}")
            continue
        err = res["bpm"] - exp
        within = abs(err) <= max(1.5, exp * 0.02)
        oct_err = any(abs(res["bpm"] - exp * k) <= max(1.5, exp * k * 0.02) for k in (0.5, 2))
        hit += within
        octave += (not within) and oct_err
        print(f"{'OK ' if within else 'OCT' if oct_err else 'BAD'} exp {exp:6.1f}  got {res['bpm']:6.1f}  {res['confidence']:<6}  {row['path']}")
    if n:
        print(f"\n{hit}/{n} within 2 % ; {octave} octave errors ; {n - hit - octave} other")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("analyze"); a.add_argument("file"); a.add_argument("--json", action="store_true", help="machine-readable output (used by the labels service)")
    r = sub.add_parser("record"); r.add_argument("--seconds", type=float, default=25); r.add_argument("--device", default=None)
    r.add_argument("--list-devices", action="store_true"); r.add_argument("--save", help="also keep the clip as a WAV file")
    e = sub.add_parser("eval"); e.add_argument("csv")
    sub.add_parser("selftest")
    args = ap.parse_args()
    if args.cmd == "selftest":
        selftest()
    elif args.cmd == "eval":
        evaluate(args.csv)
    elif args.cmd == "analyze":
        res = analyze_signal(load(args.file))
        if args.json:
            import json
            print(json.dumps({"bpm": res["bpm"], "confidence": res["confidence"], "alternatives": res["alternatives"],
                              "windows": [None if w is None else float(w) for w in res["windows"]]}))
        else:
            report(res)
    else:
        import sounddevice as sd
        if args.list_devices:
            print(sd.query_devices())
            return
        dev = int(args.device) if args.device and args.device.isdigit() else args.device
        y = record(args.seconds, dev)
        if args.save:
            import soundfile as sf
            out = Path(args.save)
            tmp = out.with_suffix(out.suffix + ".tmp")
            sf.write(tmp, y, SR, format="WAV")
            tmp.replace(out)                                           # atomic: no half-written file
        report(analyze_signal(y))


if __name__ == "__main__":
    main()
