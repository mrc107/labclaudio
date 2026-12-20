// Tap tempo maths for the BPM step of the Make-labels page. Plain script: in the browser it defines window.Tap,
// in Node (tests) it is require()d. No DOM here, so it can be tested without a browser.
//
//   let times = [];  times = Tap.add(times, performance.now());  Tap.analyse(times) -> {bpm, taps, ready, steady}
//
// BPM = slope of a straight line fitted through every tap (time vs beat number): one shaky tap barely moves it.
// A gap of about 2x (3x...) the usual one counts as 2 (3...) beats: missed taps. A pause longer than RESET_MS starts over.
(function (root) {
  const RESET_MS = 2000;   // longer pause = start again (a missed beat at 75 BPM is 1600 ms)
  const MIN_TAPS = 8;      // Save unlocks from here
  const KEEP = 32;         // only the last taps count, so a tempo change is followed
  const DOUBLE_MS = 100;   // two taps closer than this = one finger bounce, counted once (300 BPM is 200 ms)
  const STEADY = 0.03;     // "steady" = the last 8 taps sit within 3% of a beat from the fitted line

  function add(times, t) {
    if (times.length && t - times[times.length - 1] > RESET_MS) return [t];
    if (times.length && t - times[times.length - 1] < DOUBLE_MS) return times;
    const out = times.concat([t]);
    return out.length > KEEP ? out.slice(out.length - KEEP) : out;
  }

  function median(xs) {
    const s = xs.slice().sort((a, b) => a - b), m = s.length >> 1;
    return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2;
  }

  function fit(ks, ts) {              // least squares t = a + b*k
    const n = ks.length, mk = ks.reduce((a, b) => a + b, 0) / n, mt = ts.reduce((a, b) => a + b, 0) / n;
    let sxy = 0, sxx = 0;
    for (let i = 0; i < n; i++) { sxy += (ks[i] - mk) * (ts[i] - mt); sxx += (ks[i] - mk) ** 2; }
    const b = sxy / sxx;
    return {a: mt - b * mk, b};
  }

  function analyse(times) {
    const n = times.length;
    if (n < 2) return {bpm: null, taps: n, ready: false, steady: false};
    const gaps = times.slice(1).map((t, i) => t - times[i]), med = median(gaps);
    const ks = [0];
    for (const g of gaps) { const r = g / med; ks.push(ks[ks.length - 1] + (r >= 1.5 ? Math.round(r) : 1)); }   // missed taps: 2x gap = 2 beats, 3x = 3
    const {a, b} = fit(ks, times);
    const bpm = Math.round(600000 / b) / 10;
    const last = Math.min(8, n), res = [];
    for (let i = n - last; i < n; i++) res.push((times[i] - (a + b * ks[i])) / b);
    const sd = Math.sqrt(res.reduce((s, x) => s + x * x, 0) / res.length);
    return {bpm, taps: n, ready: n >= MIN_TAPS, steady: n >= MIN_TAPS && sd < STEADY};
  }

  function scale(bpm, f) { return Math.round(bpm * f * 10) / 10; }

  const Tap = {add, analyse, scale, MIN_TAPS, RESET_MS};
  if (typeof module !== "undefined" && module.exports) module.exports = Tap; else root.Tap = Tap;
})(typeof window !== "undefined" ? window : globalThis);
