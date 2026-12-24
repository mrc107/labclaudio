// Pure date helpers for the Inbox time filter (site/index.html). No DOM access: tests/time-filter.test.js runs them with `node --test`.
// Browser: <script src="time-filter.js"> exposes window.TimeFilter. Node: require('../site/time-filter.js').
(function (root) {
  'use strict';

  const PRESETS = { week: [7, 'days'], month: [1, 'months'], '3months': [3, 'months'], '6months': [6, 'months'], year: [12, 'months'] };
  const UNITS = ['days', 'weeks', 'months'];
  const ALL = { from: null, to: null };

  // `now` minus n units, as a new Date. Months clamp to the month end (31 Mar - 1 month = 28 Feb).
  function ago(now, n, unit) {
    const d = new Date(now.getTime());
    if (unit === 'months') {
      const day = d.getDate();
      d.setDate(1);
      d.setMonth(d.getMonth() - n);
      const last = new Date(d.getFullYear(), d.getMonth() + 1, 0).getDate();
      d.setDate(Math.min(day, last));
    } else d.setDate(d.getDate() - n * (unit === 'weeks' ? 7 : 1));
    return d;
  }

  function validAmount(a) {
    if (!a || !UNITS.includes(a.unit)) return null;
    if (a.n === '' || a.n === null || a.n === undefined) return null;
    const n = Number(a.n);
    return Number.isInteger(n) && n >= 0 && n <= 1200 ? n : null;
  }

  // spec: { preset: 'week'|'month'|'3months'|'6months'|'year'|'all'|'custom', from: {n, unit}, to: {n, unit} }
  // custom = "from <from> to <to> ago". If from is nearer than to, the two are swapped. Anything invalid -> All.
  function timeRange(spec, now) {
    now = now || new Date();
    if (!spec) return { from: null, to: null };
    if (PRESETS[spec.preset]) return { from: ago(now, PRESETS[spec.preset][0], PRESETS[spec.preset][1]), to: null };
    if (spec.preset !== 'custom') return { from: null, to: null };
    const a = validAmount(spec.from), b = validAmount(spec.to);
    if (a === null || b === null) return { from: null, to: null };
    let f = ago(now, a, spec.from.unit), t = ago(now, b, spec.to.unit);
    if (f > t) { const x = f; f = t; t = x; }
    return { from: f, to: t };
  }

  // Is the received date (ISO or date string) inside the range? An unparseable date is kept only when there is no limit.
  function inRange(received, range) {
    if (!range || (range.from === null && range.to === null)) return true;
    const t = received ? new Date(received).getTime() : NaN;
    if (isNaN(t)) return false;
    if (range.from !== null && t < range.from.getTime()) return false;
    if (range.to !== null && t > range.to.getTime()) return false;
    return true;
  }

  // Stored choice (localStorage us_time) <-> spec. Bad data or an unknown preset -> All.
  function fromStorage(s) {
    try {
      const o = JSON.parse(s);
      if (o && typeof o.preset === 'string' && (PRESETS[o.preset] || o.preset === 'all' || o.preset === 'custom')) return o;
    } catch (e) {}
    return { preset: 'all' };
  }
  function toStorage(spec) { return JSON.stringify(spec); }

  const api = { PRESETS, UNITS, ago, timeRange, inRange, fromStorage, toStorage };
  if (typeof module !== 'undefined' && module.exports) module.exports = api; else root.TimeFilter = api;
})(typeof window !== 'undefined' ? window : this);
