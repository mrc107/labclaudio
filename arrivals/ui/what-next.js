// "What next?": pick one track, see the tracks that can follow it (tempo with the pitch fader, 45s at 33, similar styles, your good pairings).
// Pure part (styleMap, similar, find, pairs) and HTML builders are node-tested; mount() draws into an element and listens on that element only.
// In the browser it defines window.WhatNext (load shelf-filter.js and records.js first); in Node it is require()d.
(function (root) {
  "use strict";

  const F = root.ShelfFilter || require("./shelf-filter.js");
  const R = root.Records || require("./records.js");
  const num = F.parseBpm, splitList = F.splitList;
  const PITCH = R.PITCH, SLOW = R.SLOW, LIMIT = 100, SEP = "\u0000";
  const esc = s => String(s == null ? "" : s).replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
  const r1 = n => Math.round(n * 10) / 10;
  const all = d => Array.isArray(d) ? d : Object.values(d || {});
  const keyOf = (id, pos) => id + "|" + pos;

  // ---------------------------------------------------------------- pairs
  /** One key for a pair, whichever way round (a < b as strings). */
  const pairKey = (a, b) => (a < b ? a + SEP + b : b + SEP + a);
  const isPair = (pairs, a, b) => { const k = pairKey(a, b); return (pairs || []).some(p => pairKey(p.a, p.b) === k); };

  // ---------------------------------------------------------------- styles
  /** map[a][b] = {n: records with both, v: cosine n / sqrt(n1*n2)}; map[a][a].n = records with a. Built from the collection itself. */
  function styleMap(releases) {
    const cnt = {}, co = {};
    for (const r of all(releases)) {
      const ss = splitList(r.styles);
      for (const a of ss) { cnt[a] = (cnt[a] || 0) + 1; for (const b of ss) if (a !== b) { (co[a] = co[a] || {})[b] = (co[a][b] || 0) + 1; } }
    }
    const map = {};
    for (const a in cnt) {
      map[a] = {[a]: {n: cnt[a], v: 1}};
      for (const b in co[a] || {}) map[a][b] = {n: co[a][b], v: co[a][b] / Math.sqrt(cnt[a] * cnt[b])};
    }
    return map;
  }
  /** Style names closest to the track's styles, closest first, never the track's own. opts {max: 8, min: 3 records together}. */
  function similar(own, map, opts) {
    const max = opts && opts.max != null ? opts.max : 8, min = opts && opts.min != null ? opts.min : 3, mine = new Set(own), best = {};
    for (const a of own) for (const b in (map && map[a]) || {}) { const e = map[a][b]; if (!mine.has(b) && e.n >= min && !(best[b] >= e.v)) best[b] = e.v; }
    return Object.keys(best).sort((x, y) => best[y] - best[x] || x.localeCompare(y)).slice(0, max);
  }
  function closeness(own, theirs, map, min) {
    let n = 0;
    for (const a of own) for (const b of theirs) {
      if (a === b) return 1;
      const e = map && map[a] && map[a][b];
      if (e && e.n >= min && e.v > n) n = e.v;
    }
    return n;
  }

  // ---------------------------------------------------------------- tempo
  /** The tempo that counts: the chosen track's BPM, times SLOW when that 45 is played at 33. */
  const baseTempo = (bpm, at33) => at33 ? bpm * SLOW : bpm;

  /** Tracks that can follow base. Rows [{r, t, bpm, pct, speed:""|"33", pair, near, out, same}]; see the order rule in the code. */
  function find(o) {
    const rels = all(o.releases), pairs = o.pairs || [], modes = o.modes || {pitch: true}, styles = o.styles || new Set();
    const br = rels.find(r => String(r.id) === String(o.base.id));
    const bt = br && (br.tracks || []).find(t => String(t.pos) === String(o.base.pos));
    const bb = bt && num(bt.bpm);
    if (!bb) return [];
    const tempo = baseTempo(bb, o.at33), bkey = keyOf(o.base.id, o.base.pos), own = splitList(br.styles), eps = 1e-9, out = [];
    const pairSet = new Set(pairs.map(p => pairKey(p.a, p.b)));
    for (const r of rels) {
      const rs = splitList(r.styles), styleOk = !styles.size || rs.some(s => styles.has(s)), same = String(r.id) === String(o.base.id);
      let near = null;
      for (const t of r.tracks || []) {
        if (same && String(t.pos) === String(o.base.pos)) continue;
        const k = keyOf(r.id, t.pos), pair = pairSet.has(pairKey(bkey, k)), b = num(t.bpm);
        if (b == null && !pair) continue;
        let pct = null, speed = "", off = false;
        if (b != null) {
          const c = [];
          if (modes.pitch || !modes.slow) c.push([(tempo / b - 1) * 100, ""]);
          if (modes.slow && R.is45(r)) c.push([(tempo / (b * SLOW) - 1) * 100, "33"]);
          if (!c.length) { off = true; c.push([(tempo / b - 1) * 100, ""]); }              // not a 45 and only "45s at 33" is on: a good pairing still shows its pitch
          [pct, speed] = c.reduce((x, y) => Math.abs(y[0]) < Math.abs(x[0]) ? y : x);
        }
        const fits = pct != null && !off && Math.abs(pct) <= PITCH + eps && styleOk;
        if (!pair && !fits) continue;
        if (near === null) near = closeness(own, rs, o.map, 3);
        out.push({r, t, bpm: b, pct, speed, pair, near, out: !fits, same});
      }
    }
    const sc = x => x.pct == null ? 99 : Math.abs(x.pct) - 6 * x.near;
    const art = x => String(x.t.artist || x.r.artist || "");
    return out.sort((x, y) => (y.pair - x.pair) || (x.pair && (x.out - y.out)) || (x.same - y.same) || (sc(x) - sc(y)) || art(x).localeCompare(art(y)) || String(x.t.pos).localeCompare(String(y.t.pos)));
  }

  // ---------------------------------------------------------------- HTML builders (pure strings, everything escaped)
  const bpmTxt = b => b == null ? "" : String(r1(b));
  function pitchText(pct, speed) {
    if (pct == null) return "";
    const v = r1(pct), s = v === 0 ? "0%" : (v > 0 ? "+" : "−") + Math.abs(v).toFixed(1) + "%";
    return speed === "33" ? "at 33, " + s : s;
  }
  const rangeText = (t, mode) => { const w = R.reach({min: t, max: t}, mode), a = Math.round(w.min), b = Math.round(w.max); return a + "–" + b; };

  /** The ready-made buttons, each with its resulting BPM range as the second line. */
  function controlsHtml(s) {
    const t = baseTempo(s.baseBpm, s.at33), btn = (act, on, l1, l2) =>
      `<button type="button" class="wn-chip" data-wn-act="${act}" aria-pressed="${on ? "true" : "false"}"><span>${esc(l1)}</span><small>${esc(l2)}</small></button>`;
    return `<div class="wn-chips" role="group" aria-label="Tempo">` +
      btn("mode-pitch", s.pitch, `±${PITCH}%`, rangeText(t, "pitch") + " BPM") +
      btn("mode-slow", s.slow, `45s at 33, ±${PITCH}%`, rangeText(t, "slow") + " BPM, sound like " + Math.round(t)) +
      (s.canSlow ? btn("at33", s.at33, `This one at 33 (−${Math.round((1 - SLOW) * 100)}%), ±${PITCH}%`, rangeText(s.baseBpm * SLOW, "pitch") + " BPM") : "") + `</div>`;
  }

  /** tools: also Play, the queue buttons, and the record's other tracks with a BPM, to go on from one of those. */
  function headHtml(r, t, bpm, tools) {
    const st = splitList(r.styles).join(", "), many = tools ? (r.tracks || []).filter(x => num(x.bpm) != null) : [];
    return `<div class="wn-head"><div class="wn-title"><span class="wn-kicker">What next after</span> <strong>${esc(t.artist || r.artist)}</strong> – ${esc(t.track)} <span class="wn-pos">${esc(t.pos)}</span></div>` +
      `<div class="wn-meta">${bpm != null ? `<span>${esc(bpmTxt(bpm))} BPM</span>` : ""}${st ? `<span>${esc(st)}</span>` : ""}${r.cube ? `<span>Crate ${esc(r.cube)}</span>` : ""}</div>` +
      (tools ? `<div class="wn-tools"><button type="button" class="wn-btn" data-wn-act="playbase">Play</button>${root.SoundQueue ? root.SoundQueue.buttons(r.id, t.pos, t.track) : ""}</div>` : "") +
      (many.length > 1 ? `<div class="wn-tracks" role="group" aria-label="Go on from">${many.map(x => `<button type="button" class="wn-tr" data-wn-act="pick" data-wn-id="${esc(r.id)}" data-wn-pos="${esc(x.pos)}" aria-pressed="${x.pos === t.pos}" title="${esc(x.track)}">${esc(x.pos)} <small>${esc(bpmTxt(num(x.bpm)))}</small></button>`).join("")}</div>` : "") + `</div>`;
  }

  function searchBoxHtml(q) {
    return `<div class="wn-search"><label class="wn-lab" for="wn-q">Choose another track</label><input id="wn-q" type="search" data-wn-search autocomplete="off" role="combobox" aria-expanded="false" aria-controls="wn-res" placeholder="Artist, track or release" value="${esc(q || "")}"><div class="wn-res" id="wn-res" role="listbox" data-wn-results></div></div>`;
  }
  function searchResultsHtml(list, active) {
    if (!list.length) return `<p class="wn-none">No track with a BPM matches.</p>`;
    return list.map((x, i) => `<button type="button" role="option" class="wn-opt" data-wn-act="pick" data-wn-id="${esc(x.r.id)}" data-wn-pos="${esc(x.t.pos)}" aria-selected="${i === active ? "true" : "false"}">` +
      `<strong>${esc(x.t.artist || x.r.artist)}</strong> – ${esc(x.t.track)} <small>${esc(x.t.pos)} · ${esc(bpmTxt(num(x.t.bpm)))} BPM · ${esc(x.r.release)}</small></button>`).join("");
  }

  function styleItem(name, o, similarGroup) {
    const on = o.chosen.has(name), n = o.counts[name] || 0;
    return `<label class="wn-style${similarGroup ? " wn-similar" : ""}"><input type="checkbox" data-wn-style="${esc(name)}"${on ? " checked" : ""}> <span>${esc(name)}</span> <small>${n}</small></label>`;
  }
  /** The style menu body: groups This track / Similar / All other styles (with a filter box above 20). */
  function styleMenuHtml(o) {
    const f = F.fold(o.filter || ""), others = o.others.filter(n => !f || F.fold(n).includes(f));
    return `<div class="wn-menu">` +
      `<button type="button" class="wn-btn" data-wn-act="same-similar">Same and similar only</button>` +
      (o.own.length ? `<fieldset><legend>This track</legend>${o.own.map(n => styleItem(n, o)).join("")}</fieldset>` : "") +
      (o.similar.length ? `<fieldset><legend>Similar</legend>${o.similar.map(n => styleItem(n, o, true)).join("")}</fieldset>` : "") +
      `<fieldset><legend>All other styles</legend>${o.others.length > 20 ? `<input type="search" class="wn-filter" data-wn-filter placeholder="Filter styles" aria-label="Filter styles" value="${esc(o.filter || "")}">` : ""}` +
      `<div data-wn-others>${others.map(n => styleItem(n, o)).join("") || `<p class="wn-none">No style matches.</p>`}</div></fieldset></div>`;
  }

  function rowHtml(x, o) {
    const r = x.r, t = x.t, id = esc(r.id), pos = esc(t.pos), cv = o.cover && o.cover(r), st = splitList(r.styles).join(", ");
    const star = o.readonly ? "" : `<button type="button" class="wn-star" data-wn-act="star" data-wn-id="${id}" data-wn-pos="${pos}" aria-pressed="${x.pair ? "true" : "false"}" aria-label="${x.pair ? "Marked as a good pairing" : "Good pairing"}" title="${x.pair ? "Marked as a good pairing" : "Good pairing"}">${x.pair ? "★" : "☆"}</button>`;
    return `<tr class="wn-row${x.pair ? " wn-marked" : ""}${x.out ? " wn-out" : ""}" data-wn-row data-wn-id="${id}" data-wn-pos="${pos}">` +
      `<td class="wn-c-star">${star}</td><td class="wn-c-cover">${cv ? `<img src="${esc(cv)}" alt="" loading="lazy">` : `<span class="wn-nocover"></span>`}</td>` +
      `<td class="wn-c-artist">${esc(t.artist || r.artist)}</td>` +
      `<td class="wn-c-track"><button type="button" class="wn-play" data-wn-act="play" data-wn-id="${id}" data-wn-pos="${pos}">${esc(t.track)}</button> <small class="wn-pos">${pos}</small></td>` +
      `<td class="wn-c-pitch">${esc(pitchText(x.pct, x.speed))}${x.out ? ` <small>outside range</small>` : ""}</td><td class="wn-c-bpm">${esc(bpmTxt(x.bpm))}</td>` +
      `<td class="wn-c-styles">${esc(st)}</td><td class="wn-c-crate">${esc(r.cube || "")}</td>` +
      `<td class="wn-c-next">${root.SoundQueue ? root.SoundQueue.buttons(r.id, t.pos, t.track) : ""}<button type="button" class="wn-btn wn-next" data-wn-act="next" data-wn-id="${id}" data-wn-pos="${pos}">What next?</button></td></tr>`;
  }
  const tableHtml = (heading, rows, o) => rows.length ? `<h3 class="wn-h">${esc(heading)}</h3><table class="wn-table"><thead><tr><th></th><th></th><th>Artist</th><th>Track</th><th>Pitch</th><th>BPM</th><th>Styles</th><th>Crate</th><th></th></tr></thead><tbody>${rows.map(x => rowHtml(x, o)).join("")}</tbody></table>` : "";

  function emptyHtml(kind) {
    const m = {map: "Click a cover on the map, or search for a track, to see what mixes with it.", nobase: "Search for a track above to see which tracks can follow it.", nobpm: "This track has no BPM yet. Add one to see what fits.",
      none: "Nothing fits with these settings. Try the other tempo button, or tick fewer styles."};
    return `<p class="wn-empty">${esc(m[kind])}</p>`;
  }

  // ---------------------------------------------------------------- the page part
  /** mount(el, {data, base, readonly, onplay(row), onpick(base), pairs, savePair(a, b, on) -> Promise<pairs>, cover(r) -> url|"", tools, ondraw(base, rows, tempo)}). Returns {setBase, setPairs, refresh}. */
  function mount(el, opt) {
    const rels = all(opt.data && opt.data.releases !== undefined ? opt.data.releases : opt.data);
    const map = styleMap(rels), byId = new Map(rels.map(r => [String(r.id), r]));
    const index = [];
    for (const r of rels) for (const t of r.tracks || []) if (num(t.bpm) != null) index.push({r, t, hay: F.fold([t.artist, r.artist, t.track, r.release].join(" "))});
    const s = {base: opt.base || null, at33: false, pitch: true, slow: false, styles: new Set(), pairs: opt.pairs || [], shown: LIMIT, open: false, filter: "", q: "", active: -1, found: [], msg: ""};
    const ro = !!opt.readonly, cover = opt.cover || (() => "");
    const baseOf = () => { const r = s.base && byId.get(String(s.base.id)); const t = r && (r.tracks || []).find(x => String(x.pos) === String(s.base.pos)); return t ? {r, t} : null; };

    // Everything is drawn again: the control that had the focus gets it back, so a keyboard user does not start from the top after every tick.
    function draw() {
      const f = document.activeElement, d = f && el.contains(f) ? f.dataset : null; paint(); if (!d) return;
      const same = x => d.wnStyle != null ? x.dataset.wnStyle === d.wnStyle : x.dataset.wnAct === d.wnAct && x.dataset.wnId === d.wnId && x.dataset.wnPos === d.wnPos;
      const to = d.wnStyle != null || d.wnAct ? [...el.querySelectorAll(d.wnStyle != null ? "[data-wn-style]" : "[data-wn-act]")].find(same) : null; if (to) to.focus({preventScroll: true});
    }
    const tellMap = (base, rows, tempo) => { if (opt.ondraw) opt.ondraw(base, rows, tempo); };
    function paint() {
      const b = baseOf(), search = searchBoxHtml(s.q);
      if (!b) { el.innerHTML = `<div class="wn">${search}${emptyHtml(opt.tools ? "map" : "nobase")}</div>`; return tellMap(null, [], 0); }
      const bpm = num(b.t.bpm), head = headHtml(b.r, b.t, bpm, opt.tools);
      if (bpm == null) { tellMap(null, [], 0); el.innerHTML = `<div class="wn">${head}${search}${emptyHtml("nobpm")}</div>`; return; }
      if (!R.is45(b.r)) s.at33 = false;
      const own = splitList(b.r.styles), sim = similar(own, map);
      const base = {id: b.r.id, pos: b.t.pos}, args = {releases: rels, base, at33: s.at33, modes: {pitch: s.pitch, slow: s.slow}, pairs: s.pairs, map};
      const open = find(Object.assign({styles: new Set()}, args)), counts = {};
      for (const x of open) if (!x.out) for (const n of splitList(x.r.styles)) counts[n] = (counts[n] || 0) + 1;
      const rows = s.styles.size ? find(Object.assign({}, args, {styles: s.styles})) : open;
      const marked = rows.filter(x => x.pair), rest = rows.filter(x => !x.pair);
      const known = new Set([...own, ...sim]), others = Object.keys(map).filter(n => !known.has(n)).sort((x, y) => x.localeCompare(y));
      const o = {readonly: ro, cover}, menu = {own, similar: sim, others, chosen: s.styles, counts, filter: s.filter};
      el.innerHTML = `<div class="wn">${head}${search}${controlsHtml({baseBpm: bpm, canSlow: R.is45(b.r), at33: s.at33, pitch: s.pitch, slow: s.slow})}` +
        `<details class="wn-styles" data-wn-details${s.open ? " open" : ""}><summary>Styles: ${s.styles.size ? s.styles.size + " chosen" : "all"}</summary>${styleMenuHtml(menu)}</details>` +
        `<p class="wn-msg" role="status">${esc(s.msg)}</p>` +
        (rows.length ? tableHtml("Your good pairings", marked, o) + tableHtml("Fits by tempo", rest.slice(0, s.shown), o) +
          (rest.length > s.shown ? `<button type="button" class="wn-btn wn-more" data-wn-act="more">Show more (${rest.length - s.shown} left)</button>` : "") : emptyHtml("none")) + `</div>`;
      tellMap(base, rows, baseTempo(bpm, s.at33));
    }
    function setBase(b, silent) { s.base = b; s.shown = LIMIT; s.styles = new Set(); s.filter = ""; s.q = ""; s.msg = ""; draw(); if (!silent && opt.onpick) opt.onpick(b); }
    const pick = (id, pos) => setBase({id: String(id), pos: String(pos)});
    const rowOf = (id, pos) => { const b = baseOf(); return b && find({releases: rels, base: s.base, at33: s.at33, modes: {pitch: s.pitch, slow: s.slow}, pairs: s.pairs, map}).find(x => String(x.r.id) === id && String(x.t.pos) === pos); };
    const showResults = () => {
      const box = el.querySelector("[data-wn-results]"), inp = el.querySelector("[data-wn-search]");
      if (!box) return;
      box.innerHTML = s.q.trim() ? searchResultsHtml(s.found, s.active) : "";
      if (inp) inp.setAttribute("aria-expanded", s.q.trim() ? "true" : "false");
    };
    const search = q => {
      s.q = q; s.active = -1;
      const w = F.fold(q).split(/\s+/).filter(Boolean);
      s.found = w.length ? index.filter(x => w.every(p => x.hay.includes(p))).slice(0, 12) : [];
      showResults();
    };

    el.addEventListener("click", ev => {
      const a = ev.target.closest && ev.target.closest("[data-wn-act]");
      if (!a || !el.contains(a)) {
        const row = ev.target.closest && ev.target.closest("[data-wn-row]");
        const x = row && rowOf(row.dataset.wnId, row.dataset.wnPos);
        if (x && opt.onplay) opt.onplay(x);
        return;
      }
      const act = a.dataset.wnAct, id = a.dataset.wnId, pos = a.dataset.wnPos;
      if (act === "pick" || act === "next") return pick(id, pos);
      if (act === "playbase") { const b = baseOf(); if (b && opt.onplay) opt.onplay(b); return; }
      if (act === "play") { const x = rowOf(id, pos); if (x && opt.onplay) opt.onplay(x); return; }
      if (act === "mode-pitch" || act === "mode-slow") {
        const k = act === "mode-pitch" ? "pitch" : "slow";
        if (s[k] && !s[k === "pitch" ? "slow" : "pitch"]) return;          // at least one stays on
        s[k] = !s[k]; s.shown = LIMIT; return draw();
      }
      if (act === "at33") { s.at33 = !s.at33; s.shown = LIMIT; return draw(); }
      if (act === "more") { s.shown += LIMIT; return draw(); }
      if (act === "same-similar") { const b = baseOf(); const own = splitList(b.r.styles); s.styles = new Set([...own, ...similar(own, map)]); s.shown = LIMIT; s.open = true; return draw(); }
      if (act === "star" && !ro && opt.savePair) {
        const b = baseOf(), k = keyOf(id, pos), bk = keyOf(s.base.id, s.base.pos), on = !isPair(s.pairs, bk, k);
        const [x, y] = bk < k ? [bk, k] : [k, bk];
        s.msg = "";
        Promise.resolve(opt.savePair(x, y, on)).then(p => { s.pairs = p || s.pairs; draw(); }, e => { s.msg = "Could not save: " + (e && e.message || "try again"); draw(); });
      }
    });
    el.addEventListener("change", ev => {
      const c = ev.target.closest && ev.target.closest("[data-wn-style]");
      if (!c) return;
      const n = c.dataset.wnStyle;
      if (c.checked) s.styles.add(n); else s.styles.delete(n);
      s.shown = LIMIT; s.open = true; draw();
    });
    el.addEventListener("input", ev => {
      const t = ev.target;
      if (t.matches && t.matches("[data-wn-search]")) return search(t.value);
      if (t.matches && t.matches("[data-wn-filter]")) {
        s.filter = t.value;
        const b = baseOf(), box = el.querySelector("[data-wn-others]");
        if (b && box) { const f = F.fold(s.filter); const names = Object.keys(map).filter(n => !new Set([...splitList(b.r.styles), ...similar(splitList(b.r.styles), map)]).has(n) && (!f || F.fold(n).includes(f))).sort((x, y) => x.localeCompare(y));
          box.innerHTML = names.map(n => styleItem(n, {chosen: s.styles, counts: {}})).join("") || `<p class="wn-none">No style matches.</p>`; }
      }
    });
    el.addEventListener("keydown", ev => {
      if (!(ev.target.matches && ev.target.matches("[data-wn-search]"))) return;
      if (ev.key === "ArrowDown" || ev.key === "ArrowUp") { ev.preventDefault(); const n = s.found.length; if (n) { s.active = (s.active + (ev.key === "ArrowDown" ? 1 : -1) + n + (s.active < 0 ? (ev.key === "ArrowDown" ? 0 : 1) : 0)) % n; showResults(); } }
      else if (ev.key === "Enter") { ev.preventDefault(); const x = s.found[Math.max(0, s.active)]; if (x) pick(x.r.id, x.t.pos); }
      else if (ev.key === "Escape") { s.q = ""; s.found = []; ev.target.value = ""; showResults(); }
    });
    el.addEventListener("toggle", ev => { if (ev.target.matches && ev.target.matches("[data-wn-details]")) s.open = ev.target.open; }, true);    // toggle does not bubble

    draw();
    return {setBase: b => setBase(b, true), setPairs: p => { s.pairs = p || []; draw(); }, pick, refresh: draw};
  }

  const api = {esc, pairKey, isPair, styleMap, similar, baseTempo, find, pitchText, controlsHtml, headHtml, searchBoxHtml, searchResultsHtml, styleMenuHtml, rowHtml, emptyHtml, mount};
  if (typeof module !== "undefined" && module.exports) module.exports = api; else root.WhatNext = api;
})(typeof window !== "undefined" ? window : globalThis);
