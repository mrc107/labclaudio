// Pure helpers for BPM as a number range, ready-made BPM filters and "what my pitch fader can reach". No DOM, node-tested.
// In the browser it defines window.Records; in Node it is require()d. Typed ranges are parsed by ShelfFilter.parseRange (shelf-filter.js).
(function (root) {
  "use strict";

  const NO_CRATE = "No crate", ADD_BPM = "Add BPM", NO_BPM = "No BPM yet";
  const RANGES = [["Under 105", 0, 104.99], ["105–118", 105, 118], ["118–124", 118, 124], ["124–130", 124, 130], ["130–145", 130, 145], ["Over 145", 145.01, 999]];
  const PITCH = 8;                               // a pitch fader of ±8%
  const SLOW = (100 / 3) / 45;                   // a 45 played at 33 1/3 runs at 74.1%: 25.9% slower with the fader at 0
  const r1 = n => Math.round(n * 10) / 10;
  const F = root.ShelfFilter || require("./shelf-filter.js");    // the page's BPM parser: load shelf-filter.js before this file
  const num = F.parseBpm;
  const up = 1 + PITCH / 100, down = 1 - PITCH / 100;

  /** "124–128" (whole numbers, en dash), "124" when both ends round to the same number, "" when no track has a BPM. */
  function bpmText(r) {
    if (!r || r.lo == null || r.hi == null || !(r.with_bpm > 0 || r.with_bpm == null)) return "";
    const a = Math.round(r.lo), b = Math.round(r.hi);
    return a === b ? String(a) : a + "–" + b;
  }
  /** "3/4" when some tracks have no BPM yet, else "". */
  const bpmPart = r => r && r.tracks > 0 && r.with_bpm > 0 && r.with_bpm < r.tracks ? r.with_bpm + "/" + r.tracks : "";
  /** {lo, hi, tracks, with_bpm} from a release with tracks:[{bpm}] (Shelves). */
  function fromTracks(r) {
    const ts = (r && r.tracks) || [], b = ts.map(t => num(t.bpm)).filter(x => x != null);
    return {lo: b.length ? r1(Math.min(...b)) : null, hi: b.length ? r1(Math.max(...b)) : null, tracks: ts.length, with_bpm: b.length};
  }
  const is45 = r => !!r && /45/.test(String(r.rpm || ""));

  /** The BPM a record must print so that the fader can bring it into {min,max}. mode: "exact" | "pitch" (±8%) | "slow" (a 45 at 33, ±8%). */
  function reach(t, mode) {
    if (mode === "pitch") return {min: r1(t.min / up), max: r1(t.max / down)};
    if (mode === "slow") return {min: r1(t.min / (SLOW * up)), max: r1(t.max / (SLOW * down))};
    return {min: t.min, max: t.max};
  }
  function span(a, b) {
    if (b === Infinity) return Math.round(a) + "+";
    return a === b ? String(Math.round(a)) : Math.round(a) + "–" + Math.round(b);
  }
  /** One plain sentence about what the fader buttons mean for this target; "" for exact. */
  function reachText(t, mode) {
    const w = reach(t, mode), to = span(t.min, t.max), from = span(w.min, w.max);
    if (mode === "pitch") return `Records of ${from} BPM reach ${to} with the fader (±${PITCH}%).`;
    if (mode === "slow") return `45s of ${from} BPM reach ${to} at 33 (−${Math.round((1 - SLOW) * 100)}% at 0, ±${PITCH}%).`;
    return "";
  }
  /** Does the record fit the target range? r.tracks is a list of {bpm} (Shelves) or r has only lo/hi (Collection): then the ranges must overlap. */
  function fits(r, range, mode) {
    if (mode === "slow" && !is45(r)) return false;
    const w = reach(range, mode);
    if (Array.isArray(r.tracks)) return r.tracks.some(t => { const n = num(t.bpm); return n != null && n >= w.min && n <= w.max; });
    return r.lo != null && r.hi != null && r.lo <= w.max && r.hi >= w.min;
  }

  const api = {NO_CRATE, ADD_BPM, NO_BPM, RANGES, PITCH, SLOW, bpmText, bpmPart, fromTracks, is45, reach, reachText, fits};
  if (typeof module !== "undefined" && module.exports) module.exports = api; else root.Records = api;
})(typeof window !== "undefined" ? window : globalThis);
