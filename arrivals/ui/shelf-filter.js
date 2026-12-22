// Pure logic for the Shelves page (filters, BPM parsing, selection, move preview maths). No DOM, so node --test can run it.
// In the browser it defines window.ShelfFilter; in Node it is require()d.
//
// Data shapes (from GET /shelves/data):
//   release r = {id, cube, artist, release, label, catno, year, country, styles, genres, added, section, tracks:[{pos, track, artist, bpm, source}], tags?}
//   styles / genres are "A; B" strings (an array is accepted too); tags is an optional string or array.
//
// Filter rule: AND across fields, OR within a field. Fields: year (range), country, genre, style, artist, label, tag, plus the search box q.
// "tag" = Discogs styles + genres + any `tags` field the release carries.
(function (root) {
  "use strict";

  const FIELDS = ["country", "genre", "style", "artist", "label", "tag"];

  // ---------------------------------------------------------------- text helpers
  const fold = s => String(s == null ? "" : s).normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();

  function splitList(v) {
    const out = [], seen = new Set();
    const items = Array.isArray(v) ? v : [v];
    for (const it of items) {
      if (it == null) continue;
      for (const p of String(it).split(";")) {      // ";" only: Discogs names such as "Folk, World, & Country" contain commas
        const s = p.trim();
        if (s && !seen.has(s)) { seen.add(s); out.push(s); }
      }
    }
    return out;
  }

  // ---------------------------------------------------------------- BPM
  const NUM = "(\\d+(?:[.,]\\d+)?)";
  const num = s => parseFloat(String(s).replace(",", "."));

  /** "90" -> 90, "89.5" -> 89.5, "89,5" -> 89.5, " 90 bpm " -> 90, "" / "0" / "abc" / "90-92" -> null. */
  function parseBpm(v) {
    if (typeof v === "number") return Number.isFinite(v) && v > 0 ? v : null;
    const m = new RegExp("^\\s*" + NUM + "\\s*(?:bpm)?\\s*$", "i").exec(v == null ? "" : String(v));
    if (!m) return null;
    const n = num(m[1]);
    return n > 0 ? n : null;
  }

  /** "88-92" -> {min:88,max:92}; "92-88" is swapped; "88-" -> {88, Infinity}; "-92" -> {0, 92}; "90" -> {90, 90};
   *  separators: - – — .. to. Blank or unreadable -> null (the page tells those apart by checking the text is non-blank). */
  function parseRange(text) {
    const t = text == null ? "" : String(text);
    if (!t.trim()) return null;
    const one = new RegExp("^\\s*" + NUM + "\\s*$").exec(t);
    if (one) return {min: num(one[1]), max: num(one[1])};
    const m = new RegExp("^\\s*" + NUM + "?\\s*(?:-|–|—|\\.\\.|to)\\s*" + NUM + "?\\s*$", "i").exec(t);
    if (!m || (m[1] == null && m[2] == null)) return null;
    let min = m[1] == null ? 0 : num(m[1]), max = m[2] == null ? Infinity : num(m[2]);
    if (min > max) [min, max] = [max, min];
    return {min, max};
  }

  const inRange = (n, r) => n != null && n >= r.min && n <= r.max;

  // ---------------------------------------------------------------- release fields
  const cache = new WeakMap();
  function derived(r) {
    let d = cache.get(r);
    if (d) return d;
    const styles = splitList(r.styles), genres = splitList(r.genres), extra = splitList(r.tags);
    d = {
      styles, genres,
      tags: splitList([...styles, ...genres, ...extra]),
      year: /^\d{4}$/.test(String(r.year || "").trim()) ? +String(r.year).trim() : null,
      hay: fold([r.artist, r.release, r.label, r.catno, r.section, r.country, r.year, styles.join(" "), genres.join(" "), extra.join(" "),
        (r.tracks || []).map(t => t.track).join(" ")].join(" \u0001 ")),
    };
    cache.set(r, d);
    return d;
  }

  function fieldValues(r, field) {
    const d = derived(r);
    switch (field) {
      case "style": return d.styles;
      case "genre": return d.genres;
      case "tag": return d.tags;
      case "country": return r.country ? [String(r.country).trim()] : [];
      case "artist": return r.artist ? [String(r.artist).trim()] : [];
      case "label": return r.label ? [String(r.label).trim()] : [];
      default: return [];
    }
  }

  const releaseYear = r => derived(r).year;

  function yearBounds(rels) {
    let min = Infinity, max = -Infinity;
    for (const r of rels) { const y = releaseYear(r); if (y != null) { if (y < min) min = y; if (y > max) max = y; } }
    return min <= max ? {min, max} : null;
  }

  // ---------------------------------------------------------------- release filter
  function emptyFilter() {
    const sets = {};
    for (const f of FIELDS) sets[f] = new Set();
    return {q: "", year: null, sets};
  }

  const isActive = f => !!(f.q.trim() || f.year || FIELDS.some(k => f.sets[k].size));

  /** skip: a field name (or "year" / "q") left out of the test, used to count facet options "given the other filters". */
  function matchRelease(r, f, skip) {
    if (skip !== "q" && f.q.trim()) {
      const hay = derived(r).hay;
      for (const tok of fold(f.q).split(/\s+/)) if (tok && !hay.includes(tok)) return false;
    }
    if (skip !== "year" && f.year && !inRange(releaseYear(r), f.year)) return false;
    for (const k of FIELDS) {
      if (k === skip) continue;
      const want = f.sets[k];
      if (want.size && !fieldValues(r, k).some(v => want.has(v))) return false;
    }
    return true;
  }

  function filterReleases(rels, f) { return rels.filter(r => matchRelease(r, f)); }

  const byText = (a, b) => String(a).localeCompare(String(b), undefined, {numeric: true, sensitivity: "base"});

  /** Options of one facet with counts computed under every OTHER filter. Selected values come first (even at count 0, so they can be
   *  unticked), then by count, then by name. opts: {query: narrow the list by text, limit: max items (default 60)}.
   *  Returns {items:[{value,count,on}], total}. */
  function facetOptions(rels, f, field, opts) {
    const o = opts || {}, limit = o.limit || 60, q = fold(o.query || "").trim(), counts = new Map();
    for (const r of rels) {
      if (!matchRelease(r, f, field)) continue;
      for (const v of fieldValues(r, field)) counts.set(v, (counts.get(v) || 0) + 1);
    }
    for (const v of f.sets[field]) if (!counts.has(v)) counts.set(v, 0);
    let items = [...counts].map(([value, count]) => ({value, count, on: f.sets[field].has(value)}));
    if (q) items = items.filter(i => fold(i.value).includes(q));
    items.sort((a, b) => (b.on - a.on) || (b.count - a.count) || byText(a.value, b.value));
    return {items: items.slice(0, limit), total: items.length};
  }

  // ---------------------------------------------------------------- tracks
  /** Side of a vinyl position: "A1" -> "A", "b2" -> "B", "AA" -> "A"; anything else ("1", "1-3", "") -> "?". */
  function trackSide(pos) {
    const m = /^\s*([A-Za-z])/.exec(pos == null ? "" : String(pos));
    return m ? m[1].toUpperCase() : "?";
  }

  /** "none" when the track has no readable BPM, else the recorded source (blank source -> "unknown"). */
  function trackSource(t) {
    if (parseBpm(t.bpm) == null) return "none";
    const s = String(t.source || "").trim().toLowerCase();
    return s && s !== "none" ? s : "unknown";
  }

  function emptyTrackFilter() { return {bpm: null, artist: "", title: "", sides: new Set(), sources: new Set()}; }
  const trackFilterActive = tf => !!(tf.bpm || tf.artist.trim() || tf.title.trim() || tf.sides.size || tf.sources.size);

  function matchTrack(r, t, tf) {
    if (tf.bpm && !inRange(parseBpm(t.bpm), tf.bpm)) return false;
    if (tf.artist.trim() && !fold(t.artist || r.artist).includes(fold(tf.artist).trim())) return false;
    if (tf.title.trim() && !fold(t.track).includes(fold(tf.title).trim())) return false;
    if (tf.sides.size && !tf.sides.has(trackSide(t.pos))) return false;
    if (tf.sources.size && !tf.sources.has(trackSource(t))) return false;
    return true;
  }

  const trackKey = (rid, i) => rid + "#" + i;
  const keyRelease = key => key.slice(0, key.lastIndexOf("#"));

  /** Every track of the releases that pass the release filter f and the track filter tf: [{key, rid, i, r, t}]. */
  function trackRows(rels, f, tf) {
    const out = [];
    for (const r of rels) {
      if (!matchRelease(r, f)) continue;
      (r.tracks || []).forEach((t, i) => { if (matchTrack(r, t, tf)) out.push({key: trackKey(r.id, i), rid: r.id, i, r, t}); });
    }
    return out;
  }

  /** Distinct sides / sources present in a set of releases, for the filter chips. */
  function trackFacets(rels) {
    const sides = new Map(), sources = new Map();
    for (const r of rels) for (const t of r.tracks || []) {
      const a = trackSide(t.pos), b = trackSource(t);
      sides.set(a, (sides.get(a) || 0) + 1); sources.set(b, (sources.get(b) || 0) + 1);
    }
    const order = (m, last) => [...m].map(([value, count]) => ({value, count})).sort((x, y) => (x.value === last) - (y.value === last) || byText(x.value, y.value));
    return {sides: order(sides, "?"), sources: order(sources, "none")};
  }

  /** Stable sort with blanks always last. valueFn(item) -> string | number | "" | null. */
  function sortBy(list, valueFn, dir, numeric) {
    const d = dir < 0 ? -1 : 1;
    return list.map((x, i) => [x, i, valueFn(x)]).sort((a, b) => {
      const x = a[2], y = b[2], bx = x === "" || x == null, by = y === "" || y == null;
      if (bx || by) return (bx - by) || (a[1] - b[1]);
      const c = numeric ? x - y : byText(x, y);
      return d * c || (a[1] - b[1]);
    }).map(a => a[0]);
  }

  // ---------------------------------------------------------------- selection
  /** Click on a row or a tick box. mods: {shift, meta, toggle}. order = the ids as shown, top to bottom.
   *  Same rules the cube drawer always had: plain click selects only that one (again = none), meta toggles, shift selects the range from the
   *  anchor (clearing the rest unless meta). toggle = a tick box: plain click toggles, shift adds the range without clearing. */
  function click(sel, order, anchor, id, mods) {
    const m = mods || {}, next = new Set(sel);
    if (m.shift && anchor != null && order.includes(anchor) && order.includes(id)) {
      const a = order.indexOf(anchor), b = order.indexOf(id);
      if (!m.meta && !m.toggle) next.clear();
      order.slice(Math.min(a, b), Math.max(a, b) + 1).forEach(x => next.add(x));
      return {sel: next, anchor};
    }
    if (m.meta || m.toggle) { next.has(id) ? next.delete(id) : next.add(id); return {sel: next, anchor: id}; }
    if (next.size === 1 && next.has(id)) next.clear(); else { next.clear(); next.add(id); }
    return {sel: next, anchor: id};
  }

  const releasesOfTracks = keys => new Set([...keys].map(keyRelease));
  function tracksOfReleases(rows, relSet) { const s = new Set(); for (const x of rows) if (relSet.has(x.rid)) s.add(x.key); return s; }

  /** Which release ids the action (move, print) applies to. */
  function selectedReleaseIds(mode, sel, selT) { return mode === "tracks" ? [...releasesOfTracks(selT)] : [...sel]; }

  /** Change between "select tracks" and "select whole releases": nothing the user picked is lost.
   *  tracks -> releases: the releases of the ticked tracks.  releases -> tracks: every track now listed in those releases. */
  function switchMode(state, to, rows) {
    if (to === state.mode) return state;
    if (to === "releases") return {mode: to, sel: releasesOfTracks(state.selT), selT: new Set()};
    return {mode: to, sel: state.sel, selT: tracksOfReleases(rows || [], state.sel)};
  }

  const plural = (n, one, many) => n + " " + (n === 1 ? one : many || one + "s");

  /** "12 tracks on 8 releases selected". In tracks mode N = ticked tracks. In releases mode N = the tracks listed for those releases
   *  (rows = the current track table), or omitted when there is no track table. */
  function selectionSummary(mode, sel, selT, rows) {
    let releases, tracks;
    if (mode === "tracks") { tracks = selT.size; releases = releasesOfTracks(selT).size; }
    else { releases = sel.size; tracks = rows ? rows.reduce((n, x) => n + (sel.has(x.rid) ? 1 : 0), 0) : null; }
    const text = !releases ? "Nothing selected"
      : tracks == null ? plural(releases, "release") + " selected"
      : plural(tracks, "track") + " on " + plural(releases, "release") + " selected";
    return {tracks, releases, text};
  }

  // ---------------------------------------------------------------- move preview
  const codeCmp = (a, b) => byText(a, b);

  /** Crates whose count changes: cubesBefore [{code, ids}] (page data), cubesAfter [{code, count}] (the server preview). */
  function cubeDeltas(cubesBefore, cubesAfter) {
    const before = new Map(cubesBefore.map(c => [c.code, c.ids.length])), out = [];
    for (const c of cubesAfter) {
      const b = before.get(c.code) || 0;
      if (b !== c.count) out.push({code: c.code, before: b, after: c.count, delta: c.count - b});
    }
    return out.sort((a, b) => codeCmp(a.code, b.code));
  }

  /** What the Move dialog shows. rels = page releases by id; rep = POST /shelves/move {apply:false} answer; capacity = layout capacity (or null). */
  function movePreview(rels, cubes, ids, target, rep, capacity) {
    const moving = ids.filter(i => rels[i] && rels[i].cube !== target), from = new Map();
    for (const i of moving) from.set(rels[i].cube, (from.get(rels[i].cube) || 0) + 1);
    const changes = cubeDeltas(cubes, rep.cubes || []);
    const tgt = (rep.cubes || []).find(c => c.code === target), after = tgt ? tgt.count : null;
    const over = (rep.over_capacity || []).map(code => { const c = (rep.cubes || []).find(x => x.code === code); return {code, count: c ? c.count : null, capacity}; });
    return {
      selected: ids.length, moving: moving.length, alreadyThere: ids.length - moving.length,
      from: [...from].map(([code, n]) => ({code, n})).sort((a, b) => codeCmp(a.code, b.code)),
      changes, targetAfter: after,
      targetOver: capacity != null && after != null && after > capacity,
      overCapacity: over,
      others: Math.max(0, (rep.moved_from_current || 0) - moving.length),     // releases the re-plan would shift besides the chosen ones
      unplaced: (rep.unplaced || []).length, goneFromPlan: rep.gone_from_plan || 0, newInPlan: rep.new_in_plan || 0, stalePins: Object.keys(rep.stale_pins || {}).length,
    };
  }

  /** Plain-language lines for the releases a re-plan would add, drop or leave without a crate (only non-zero counts). movePreview() result in. */
  function planNotes(p) {
    const out = [], n = (k, one, many) => plural(k, one, many);
    if (p.unplaced) out.push(`${n(p.unplaced, "release")} ${p.unplaced === 1 ? "has" : "have"} no crate in your layout and will not be on the shelves.`);
    if (p.goneFromPlan) out.push(`${n(p.goneFromPlan, "release")} ${p.goneFromPlan === 1 ? "is" : "are"} no longer in your collection and will leave the shelves.`);
    if (p.newInPlan) out.push(`${n(p.newInPlan, "release")} in your collection ${p.newInPlan === 1 ? "is" : "are"} not on the shelves yet and will be added.`);
    return out;
  }

  const api = {
    FIELDS, fold, splitList, parseBpm, parseRange, fieldValues, releaseYear, yearBounds,
    emptyFilter, isActive, matchRelease, filterReleases, facetOptions,
    trackSide, trackSource, emptyTrackFilter, trackFilterActive, matchTrack, trackKey, keyRelease, trackRows, trackFacets, sortBy,
    click, releasesOfTracks, tracksOfReleases, selectedReleaseIds, switchMode, selectionSummary, plural,
    cubeDeltas, movePreview, planNotes, codeCmp,
  };
  if (typeof module !== "undefined" && module.exports) module.exports = api; else root.ShelfFilter = api;
})(typeof window !== "undefined" ? window : globalThis);
