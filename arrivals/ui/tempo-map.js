// Tempo map: the collection drawn by tempo (left to right) in bands of related styles (top to bottom), on a canvas.
// What mixes with the chosen track comes from what-next.js, which is shown beside it: the map only draws its answer.
// Pure part (band, items, place, scale) is node-tested; mount() draws into an element. In the browser: window.TempoMap (load shelf-filter.js and records.js first).
(function (root) {
  "use strict";
  const F = root.ShelfFilter || require("./shelf-filter.js"), R = root.Records || require("./records.js");
  const MIN = 58, MAX = 192, AXIS = 30, STRIP = 58;                    // the tempos of the whole map; the numbers on top; the whole collection below
  const esc = s => String(s == null ? "" : s).replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));

  /* ---------------------------------------------------------------- bands: from Discogs styles, then genres; no crate codes, so they fit any collection */
  const BANDS = ["Techno", "Minimal, tech house", "House", "Acid, electro", "Trance, progressive", "Breaks, jungle, bass", "Ambient, IDM", "Dub, disco, the rest"];
  const STYLE = [[/^(acid|electro|ebm|bleep|acid house|electroclash)$/i, 3], [/trance|progressive/i, 4], [/break|jungle|drum n bass|bass|dubstep|uk garage|halftime|grime|hardcore|juke|footwork/i, 5],
    [/minimal|tech house|tribal/i, 1], [/ambient|idm|experimental|drone|abstract|leftfield|berlin-school/i, 6], [/techno/i, 0], [/house|garage/i, 2]];
  /** Which band a record belongs to: the one most of its styles name. Plain "House" and "Techno" say less than the others and count half. */
  function band(r) {
    const n = BANDS.map(() => 0);
    F.splitList(r.styles).forEach((s, i) => { const m = STYLE.find(x => x[0].test(s)), w = /^(house|techno)$/i.test(s) ? 1 : 2; n[m ? m[1] : 7] += w - i / 100; });     // a tie: the style named first
    const top = Math.max(...n); if (top > 0) return n.indexOf(top);
    return 7;                                                           // only genres (Jazz, Reggae…), or nothing at all
  }
  const middle = l => { const s = [...l].sort((a, b) => a - b), m = s.length >> 1; return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2; };
  /** What the map can show: one item for each record with a BPM {r, id, f: band, mid: its middle tempo, pos: the track nearest to it}. */
  function items(rels) {
    const out = [];
    for (const r of rels) {
      const t = (r.tracks || []).map(x => [F.parseBpm(x.bpm), x.pos]).filter(x => x[0] != null); if (!t.length) continue;
      const mid = middle(t.map(x => x[0])); out.push({r, id: String(r.id), f: band(r), mid, pos: t.reduce((a, b) => Math.abs(b[0] - mid) < Math.abs(a[0] - mid) ? b : a)[1]});
    }
    return out;
  }
  /** The answer of WhatNext.find as {record id: {at, pos, pct}}: its best track, at the tempo it is heard at. A 45 at 33 sits where it sounds. */
  function fits(rows) {
    const o = {};
    for (const x of rows || []) { const id = String(x.r.id); if (x.bpm == null || o[id] && (o[id].pair || !x.pair) && Math.abs(o[id].pct) <= Math.abs(x.pct)) continue; o[id] = {at: x.bpm * (x.speed === "33" ? R.SLOW : 1), pos: x.t.pos, pct: x.pct, pair: x.pair, out: x.out}; }
    return o;
  }
  /** The part of the scale that is shown, kept inside the map and never narrower than 3 BPM. */
  function scale(lo, hi) { const n = Math.max(3, Math.min(MAX - MIN, hi - lo)); lo = Math.max(MIN, Math.min(MAX - n, lo)); return {lo, hi: lo + n}; }

  /** Records slower or faster than the whole map stand at its edge. Puts covers in their bands, the best ones first; what finds no room is counted and drawn as a tick, so nothing is left out silently.
      o: {items, fit, base: {id, at}|null, lo, hi, w, h, left, size, cap}. Gives {lanes: [{y, h, n, shown, rest: [tempo]}], at: {id: [x, y]}} */
  function place(o) {
    const C = o.size, gap = C + 3, by = BANDS.map(() => []), at = {}, sx = b => o.left + (b - o.lo) / (o.hi - o.lo) * (o.w - o.left);
    for (const i of o.items) {
      const base = o.base && i.id === o.base.id, f = o.fit[i.id], b = Math.max(MIN, Math.min(MAX, base ? o.base.at : f ? f.at : i.mid)); if (b < o.lo || b > o.hi) continue;
      by[i.f].push([base ? -2 : f ? (f.pair ? -1 : Math.abs(f.pct)) : 100, b, i.id]);
    }
    const n = BANDS.length, room = o.h - AXIS - STRIP, two = 2 * gap + 9 + o.cap, min = two <= room / n ? two : Math.min(C + 14 + o.cap, room / n), w = by.map(l => Math.sqrt(l.length)), sum = w.reduce((a, x) => a + x, 0) || 1, free = room - min * n; let y = AXIS;
    const lanes = by.map((l, k) => {
      const h = min + free * (l.length || sum > 1 ? w[k] / sum : 1 / n), rows = Math.max(1, Math.floor((h - o.cap - 9) / gap)), top = y + o.cap + (h - o.cap - 9 - rows * gap + 3) / 2, mid = (rows - 1) / 2;
      const order = [...Array(rows).keys()].sort((a, b) => Math.abs(a - mid) - Math.abs(b - mid)), used = order.map(() => []), rest = [];
      l.sort((a, b) => a[0] - b[0] || a[1] - b[1] || (a[2] < b[2] ? -1 : 1)).forEach(([, b, id]) => {
        const x = Math.max(o.left + 2, Math.min(o.w - C - 2, sx(b) - C / 2)), row = order.findIndex((_, j) => used[j].every(u => Math.abs(u - x) >= gap));
        if (row < 0) return rest.push(b); used[row].push(x); at[id] = [x, top + order[row] * gap];
      });
      const L = {y, h, n: l.length, shown: l.length - rest.length, rest}; y += h; return L;
    });
    return {lanes, at};
  }

  /* ---------------------------------------------------------------- on the page */
  /** mount(el, {data, cover(r) -> url|"", onpick({id, pos}), nobpm() (the records without a BPM; without it: only their number)}). Gives {show(base, rows, tempo), close()}. */
  function mount(el, opt) {
    const rels = Object.values(opt.data), all = items(rels), byId = new Map(all.map(i => [i.id, i])), off = rels.length - all.length;
    const hist = Array(MAX - MIN).fill(0); all.forEach(i => { hist[Math.max(0, Math.min(hist.length - 1, Math.floor(i.mid) - MIN))]++; });
    const T = Object.assign({w: 0, h: 0, left: 0, size: 36, cap: 0, base: null, fit: {}, tempo: 0, at: {}, lanes: []}, scale(MIN, MAX));
    el.innerHTML = `<div class="tm-bar"><span class="segc" role="group" aria-label="Tempos on the map"><button type="button" data-tm="near" disabled>Around this track</button><button type="button" data-tm="all">All tempos</button></span>
      <button type="button" class="btn tm-z" data-tm="out" aria-label="Zoom out" title="Zoom out">−</button><button type="button" class="btn tm-z" data-tm="in" aria-label="Zoom in" title="Zoom in">+</button>
      <span class="tm-off">${off ? opt.nobpm ? `<button type="button" class="tm-link" data-tm="nobpm">${off} without a BPM</button>` : off + " without a BPM are not here" : ""}</span></div>
      <div class="tm-map"><canvas tabindex="0" role="img" aria-label="Map of the collection by tempo. Left and Right move it, plus and minus zoom. To choose a track with the keyboard, use the search beside it."></canvas>
      <div class="tm-names">${BANDS.map(b => `<div><b>${esc(b)}</b><small></small></div>`).join("")}</div><div class="tm-tip" hidden></div></div>`;
    const box = el.querySelector(".tm-map"), c = el.querySelector("canvas"), g = c.getContext("2d"), names = [...el.querySelectorAll(".tm-names>div")], tip = el.querySelector(".tm-tip"), pics = new Map(); let col = {}, wait = 0;
    const sx = b => T.left + (b - T.lo) / (T.hi - T.lo) * (T.w - T.left), toB = x => T.lo + (x - T.left) / (T.w - T.left) * (T.hi - T.lo);
    const px = b => T.left + 14 + (b - MIN) / (MAX - MIN) * (T.w - T.left - 28), pb = x => MIN + (x - T.left - 14) / (T.w - T.left - 28) * (MAX - MIN);
    const soon = () => { if (!wait) wait = requestAnimationFrame(() => { wait = 0; draw(); }); };
    const set = (lo, hi) => { Object.assign(T, scale(lo, hi)); soon(); };
    const near = () => { const p = R.PITCH / 100 + .006; set(T.tempo * (1 - p), T.tempo * (1 + p)); };
    const zoom = (f, x) => { const b = toB(x), n = (T.hi - T.lo) / f, a = (x - T.left) / (T.w - T.left); set(b - n * a, b - n * a + n); };
    const pan = d => { const b = d / (T.w - T.left) * (T.hi - T.lo); set(T.lo - b, T.hi - b); };
    function colours() { const s = getComputedStyle(el), v = n => s.getPropertyValue(n).trim(); col = {paper: v("--paper"), stock: v("--stock"), ink: v("--ink"), ink2: v("--ink-2"), rule: v("--rule"), sec: v("--sec") || v("--accent"), on: v("--sec-ink") || v("--accent-ink"), font: v("--font") || "sans-serif"}; }
    function size() {
      const w = box.clientWidth, h = box.clientHeight; if (!w || !h) return;
      const d = Math.min(2, devicePixelRatio || 1), wide = w > 620; c.width = w * d; c.height = h * d; Object.assign(T, {w, h, d, left: wide ? 158 : 0, size: wide ? 36 : 32, cap: wide ? 0 : 19});
      const two = Math.floor(((h - AXIS - STRIP) / BANDS.length - 9 - T.cap) / 2) - 3; if (two >= 28 && two < T.size) T.size = two;          // a little smaller, when that gives every band a second row
      el.classList.toggle("tm-narrow", !wide); soon();
    }
    function pic(i) {
      let p = pics.get(i.id); if (p === undefined) { const u = opt.cover(i.r); p = null; if (u) { p = new Image(); p.onload = soon; p.src = u; } pics.set(i.id, p); }
      return p && p.complete && p.naturalWidth ? p : null;
    }
    function art(i, x, y) {
      const C = T.size, p = pic(i); g.save(); g.beginPath(); g.roundRect(x, y, C, C, 4); g.clip(); g.fillStyle = col.rule; g.fillRect(x, y, C, C);
      if (p) { const m = Math.min(p.naturalWidth, p.naturalHeight); g.drawImage(p, (p.naturalWidth - m) / 2, (p.naturalHeight - m) / 2, m, m, x, y, C, C); } else { g.strokeStyle = col.ink2; g.lineWidth = 1.5; g.beginPath(); g.arc(x + C / 2, y + C / 2, C * .3, 0, 7); g.moveTo(x + C / 2 + 2, y + C / 2); g.arc(x + C / 2, y + C / 2, 2, 0, 7); g.stroke(); }
      g.restore();
    }
    function draw() {
      if (!T.w || !el.isConnected) return; const {w, h, size: C, base} = T, floor = h - STRIP, font = (n, k) => { g.font = `${k || 600} ${n}px ${col.font}`; }, some = Object.keys(T.fit).length > 0;
      Object.assign(T, place({items: all, fit: T.fit, base: base && {id: String(base.id), at: T.tempo}, lo: T.lo, hi: T.hi, w, h, left: T.left, size: C, cap: T.cap}));
      g.setTransform(T.d, 0, 0, T.d, 0, 0); g.clearRect(0, 0, w, h); g.textAlign = "center"; g.textBaseline = "middle";
      T.lanes.forEach((L, i) => { g.fillStyle = i % 2 ? col.paper : col.stock; g.fillRect(0, L.y, w, L.h); });
      const step = [1, 2, 5, 10, 20].find(n => n * (w - T.left) / (T.hi - T.lo) >= 46) || 20, marks = []; for (let t = Math.ceil(T.lo / step) * step; t <= T.hi; t += step) marks.push(t);
      if (T.tempo) { const a = Math.max(T.left, sx(T.tempo * (1 - R.PITCH / 100))), z = Math.min(w, sx(T.tempo * (1 + R.PITCH / 100))); if (z > a) { g.globalAlpha = .12; g.fillStyle = col.sec; g.fillRect(a, AXIS, z - a, floor - AXIS); g.globalAlpha = 1; } }
      g.fillStyle = col.rule; marks.forEach(t => g.fillRect(sx(t), AXIS, 1, floor - AXIS));
      g.fillStyle = col.ink2; T.lanes.forEach(L => L.rest.forEach(b => g.fillRect(sx(b), L.y + L.h - 7, 1.5, 5)));
      for (const id in T.at) { const own = base && id === String(base.id); g.globalAlpha = own || !some && !T.tempo || T.fit[id] ? 1 : .28; art(byId.get(id), ...T.at[id]); } g.globalAlpha = 1;
      for (const id in T.at) if (T.fit[id] && T.fit[id].pair) { const [x, y] = T.at[id]; g.lineWidth = 2; g.strokeStyle = col.sec; g.beginPath(); g.roundRect(x - 1, y - 1, C + 2, C + 2, 5); g.stroke(); }
      const me = base && T.at[String(base.id)]; if (me) { g.lineWidth = 2; g.strokeStyle = col.stock; g.beginPath(); g.roundRect(me[0] - 2, me[1] - 2, C + 4, C + 4, 6); g.stroke(); g.lineWidth = 3; g.strokeStyle = col.sec; g.beginPath(); g.roundRect(me[0] - 4.5, me[1] - 4.5, C + 9, C + 9, 8); g.stroke(); }
      /* the numbers on top */
      g.fillStyle = col.paper; g.fillRect(0, 0, w, AXIS); const nx = T.tempo ? sx(T.tempo) : -99; g.fillStyle = col.ink; font(13);
      marks.forEach(t => { const x = sx(t); if (x > T.left + 12 && x < w - 12 && Math.abs(x - nx) > 42) g.fillText(t, x, 15); });
      if (nx > T.left && nx < w) { g.fillStyle = col.sec; g.globalAlpha = .6; g.fillRect(nx - 1, AXIS, 2, floor - AXIS); g.globalAlpha = 1; const x = Math.max(T.left + 28, Math.min(w - 28, nx)); g.beginPath(); g.roundRect(x - 27, 4, 54, 22, 11); g.fill(); g.fillStyle = col.on; g.fillText(T.tempo.toFixed(1), x, 15.5); }
      /* the whole collection below: drag the window, or click to jump */
      g.fillStyle = col.paper; g.fillRect(0, floor, w, STRIP); const top = Math.max(1, ...hist), bw = px(MIN + 1) - px(MIN), low = h - 17, a = px(T.lo), z = px(T.hi); g.fillStyle = col.stock; g.beginPath(); g.roundRect(a, floor + 3, z - a, STRIP - 20, 5); g.fill();
      hist.forEach((n, i) => { const t = i + MIN, y = n / top * (STRIP - 26); g.fillStyle = t + 1 > T.lo && t < T.hi ? col.ink : col.ink2; g.globalAlpha = t + 1 > T.lo && t < T.hi ? 1 : .5; if (n) g.fillRect(px(t), low - y - 1, Math.max(1, bw - 1), y); }); g.globalAlpha = 1;
      g.lineWidth = 2; g.strokeStyle = col.ink; g.beginPath(); g.roundRect(a, floor + 3, z - a, STRIP - 20, 5); g.stroke(); g.fillStyle = col.ink2; font(12, 500); for (let t = 60; t <= MAX; t += 20) g.fillText(t, px(t), h - 7);
      names.forEach((e, i) => { const L = T.lanes[i]; e.style.transform = `translateY(${L.y}px)`; e.style.height = (T.cap || L.h) + "px"; e.lastChild.textContent = L.shown < L.n ? `${L.shown} of ${L.n} shown` : `${L.n} here`; });
      el.querySelector('[data-tm="near"]').disabled = !T.tempo; el.dataset.shown = Object.keys(T.at).length;
    }
    const hit = p => { const id = Object.keys(T.at).reverse().find(i => { const [x, y] = T.at[i]; return p[0] >= x && p[0] < x + T.size && p[1] >= y && p[1] < y + T.size; }); return id && byId.get(id); };
    /* mouse, pen and fingers. The page still scrolls up and down under a finger (touch-action: pan-y). */
    const stacked = matchMedia("(max-width:900px)"), pt = {}; let moved = 0, pinch = 0, strip = false; const rel = e => { const b = c.getBoundingClientRect(); return [e.clientX - b.left, e.clientY - b.top]; };
    const jump = x => { const n = (T.hi - T.lo) / 2, b = pb(x); set(b - n, b + n); };
    c.addEventListener("pointerdown", e => { if (e.button) return; const p = pt[e.pointerId] = rel(e); if (Object.keys(pt).length === 1) moved = 0; pinch = 0; strip = p[1] > T.h - STRIP; try { c.setPointerCapture(e.pointerId); } catch (x) { /* already gone */ } if (strip) jump(p[0]); });
    c.addEventListener("pointermove", e => {
      const p = rel(e), was = pt[e.pointerId];
      if (was) {
        tip.hidden = true; pt[e.pointerId] = p; if (strip) return jump(p[0]); const ids = Object.keys(pt);
        if (ids.length > 1) { const [a, b] = ids.map(i => pt[i]), d = Math.abs(a[0] - b[0]) + 1; if (pinch) zoom(d / pinch, (a[0] + b[0]) / 2); pinch = d; moved = 9; } else { moved += Math.abs(p[0] - was[0]) + Math.abs(p[1] - was[1]); pan(p[0] - was[0]); }
        return;
      }
      const i = hit(p); c.style.cursor = i ? "pointer" : p[1] > T.h - STRIP ? "ew-resize" : "grab"; tip.hidden = !i || e.pointerType === "touch"; if (tip.hidden) return;
      const f = T.fit[i.id]; tip.innerHTML = `<b>${esc(i.r.artist)}</b><span>${esc(i.r.release)}</span><small>${esc(R.bpmText(R.fromTracks(i.r)))} BPM${f && f.pct != null ? " · fader " + (f.pct > 0 ? "+" : "") + f.pct.toFixed(1) + "%" : ""} · ${esc(i.r.cube || R.NO_CRATE)}</small>`;
      tip.style.transform = `translate(${Math.max(0, Math.min(p[0] + 14, T.w - tip.offsetWidth - 6))}px,${Math.max(0, Math.min(p[1] + 14, T.h - tip.offsetHeight - 6))}px)`;
    });
    const up = e => { const p = pt[e.pointerId]; delete pt[e.pointerId]; if (!p || strip || moved >= 5 || e.type !== "pointerup") return; const i = hit(p); if (i) opt.onpick({id: i.id, pos: String((T.fit[i.id] || i).pos)}); };
    c.addEventListener("pointerup", up); c.addEventListener("pointercancel", up); c.addEventListener("pointerleave", () => { tip.hidden = true; });
    c.addEventListener("wheel", e => { if (stacked.matches && !e.ctrlKey && !e.metaKey && Math.abs(e.deltaY) > Math.abs(e.deltaX)) return;      // the page scrolls; pinching still zooms
      e.preventDefault(); if (Math.abs(e.deltaY) > Math.abs(e.deltaX)) zoom(Math.exp(-e.deltaY * (e.ctrlKey ? .01 : .0022)), rel(e)[0]); else pan(-e.deltaX); }, {passive: false});
    c.addEventListener("keydown", e => { if (e.metaKey || e.ctrlKey || e.altKey) return; const k = {ArrowLeft: 60, ArrowRight: -60}[e.key], z = {"+": 1.4, "=": 1.4, "-": 1 / 1.4}[e.key]; if (k) pan(k); else if (z) zoom(z, (T.left + T.w) / 2); else return; e.preventDefault(); });
    el.addEventListener("click", e => { const b = e.target.closest("[data-tm]"); if (!b) return; const a = b.dataset.tm; if (a === "near") near(); else if (a === "all") set(MIN, MAX); else if (a === "nobpm") opt.nobpm(); else zoom(a === "in" ? 1.5 : 1 / 1.5, (T.left + T.w) / 2); });
    /* the size of the window, and another look or the computer going dark */
    const ro = new ResizeObserver(size), mo = new MutationObserver(() => { colours(); soon(); }), mq = matchMedia("(prefers-color-scheme: dark)"), dark = () => { colours(); soon(); };
    ro.observe(box); mo.observe(document.documentElement, {attributes: true, attributeFilter: ["data-look", "data-theme"]}); mq.addEventListener("change", dark); if (document.fonts) document.fonts.ready.then(soon);
    colours(); size();
    return {
      /** What next? has a new answer. The window follows only when another tempo is chosen: a tick in the styles must not move the map. */
      show(base, rows, tempo) { const other = !!tempo && tempo !== T.tempo; Object.assign(T, {base, fit: fits(rows), tempo: tempo || 0}); if (other) near(); else soon(); },
      close() { ro.disconnect(); mo.disconnect(); mq.removeEventListener("change", dark); if (wait) cancelAnimationFrame(wait); },
    };
  }

  const api = {BANDS, MIN, MAX, band, items, fits, scale, place, mount};
  if (typeof module !== "undefined" && module.exports) module.exports = api; else root.TempoMap = api;
})(typeof window !== "undefined" ? window : globalThis);
