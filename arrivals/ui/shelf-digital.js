// Pure logic for the "Digital" column of claudiOrg: is this release / track in the Rekordbox library, and in what quality.
// No DOM, so node --test can run it. Browser: window.ShelfDigital. Node: require().
//
// Data (GET /shelves/digital):
//   releases: {discogs_id: {status, best, worst, have, tracks}}   status: aiff | lossless | mp3_320 | mp3_low | partial | missing | excluded
//   tracks:   {"<discogs_id>|<pos>": {quality, format, kbps, path_hint}}
// Quality order, best to worst: aiff > lossless (wav/flac/alac) > mp3_320 > mp3_low.
(function (root) {
  "use strict";

  const QUALITIES = ["aiff", "lossless", "mp3_320", "mp3_low"];          // best -> worst
  const CHIPS = ["aiff", "lossless", "mp3_320", "mp3_low", "partial", "missing", "excluded"];
  const CHIP_NAMES = {aiff: "AIFF", lossless: "Lossless", mp3_320: "MP3 320", mp3_low: "MP3 <320", partial: "Partial", missing: "Missing", excluded: "Excluded"};
  const SHORT = {aiff: "AIFF", lossless: "WAV/FLAC", mp3_320: "320", mp3_low: "<320"};       // the non-colour cue
  const CLASS = {aiff: "dg-aiff", lossless: "dg-lossless", mp3_320: "dg-320", mp3_low: "dg-low", missing: "dg-none", excluded: "dg-none"};
  const MEANING = {aiff: "AIFF (best)", lossless: "WAV / FLAC (lossless)", mp3_320: "MP3 at 320 kbps", mp3_low: "MP3 below 320 kbps, or another lossy format"};
  const RANK = {mp3_low: 1, mp3_320: 2, lossless: 3, aiff: 4};

  // Text colours (the CSS in sound.css carries the same values; a test compares them and checks the contrast).
  const COLORS = {
    light: {red: "#B3261E", orange: "#A64B00", yellow: "#786000", green: "#1E6B3F", muted: "#5E6067", paper: "#F2F1EC", stock: "#FFFFFF", soft: "#F3E0EC"},
    dark:  {red: "#FF8F85", orange: "#FFA24A", yellow: "#F0D44F", green: "#6FD99A", muted: "#A2A5AD", paper: "#141519", stock: "#1D1F25", soft: "#47203A"},
  };

  function luminance(hex) {
    const c = [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16) / 255).map(v => v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4));
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
  }
  function contrast(a, b) {
    const x = luminance(a), y = luminance(b);
    return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05);
  }

  const validQ = q => QUALITIES.includes(q);
  const plural = (n, w) => n + " " + w + (n === 1 ? "" : "s");

  /** Normalise the endpoint payload so the page never crashes on a partial / failed answer. */
  function normalize(d) {
    d = d && typeof d === "object" ? d : {};
    return {ok: d.ok !== false, builtAt: d.built_at || null, source: d.source || "none", error: d.error || null,
      releases: d.releases && typeof d.releases === "object" ? d.releases : {}, tracks: d.tracks && typeof d.tracks === "object" ? d.tracks : {}};
  }
  /** Is the cache usable at all? (source "none" = no Rekordbox data, show the error text) */
  const hasData = dg => !!dg && dg.source !== "none";

  /** One cell: {key, cls, text, title}. key = status used by filters / sort. text always carries a non-colour cue. */
  function describeStatus(rel) {
    const st = rel && rel.status;
    if (!rel || st === "missing") return {key: "missing", cls: CLASS.missing, text: "—", title: "Not in your Rekordbox library"};
    if (st === "excluded") return {key: "excluded", cls: CLASS.excluded, text: "n/a", title: "You marked this one as not needing a digital copy"};
    if (st === "partial") {
      const w = validQ(rel.worst) ? rel.worst : null, n = rel.have | 0, of = rel.tracks | 0;
      return {key: "partial", cls: w ? CLASS[w] : CLASS.missing, text: (w ? SHORT[w] + " " : "") + "½ " + n + "/" + of,
        title: "Only " + n + " of " + of + " tracks are in Rekordbox" + (w ? "; the weakest one is " + MEANING[w] : "")};
    }
    if (validQ(st)) {
      const bw = validQ(rel.best) && validQ(rel.worst) && rel.best !== rel.worst ? "; best track " + MEANING[rel.best] : "";
      return {key: st, cls: CLASS[st], text: SHORT[st], title: "Weakest track: " + MEANING[st] + bw};
    }
    return {key: "missing", cls: CLASS.missing, text: "—", title: "Unknown"};
  }

  /** A track cell. tr = the /shelves/digital tracks entry or undefined; rel = its release entry. */
  function describeTrack(tr, rel) {
    if (rel && rel.status === "excluded") return describeStatus(rel);
    if (!tr || !validQ(tr.quality)) {
      return rel && rel.status === "partial" ? {key: "missing", cls: CLASS.missing, text: "—", title: "This track is not in Rekordbox (the release is partial)", release: "partial"}
        : {key: "missing", cls: CLASS.missing, text: "—", title: "Not in your Rekordbox library"};
    }
    const q = tr.quality, fmt = tr.format || "";
    const text = q === "mp3_low" || q === "mp3_320" ? (tr.kbps ? String(tr.kbps) : SHORT[q]) : (q === "lossless" && fmt ? String(fmt).toUpperCase() : SHORT[q]);
    return {key: q, cls: CLASS[q], text, title: MEANING[q] + (fmt ? " · " + fmt : "") + (tr.kbps ? " · " + tr.kbps + " kbps" : "") + (tr.path_hint ? " · " + tr.path_hint : ""),
      release: rel && rel.status === "partial" ? "partial" : undefined};
  }

  const relEntry = (dg, id) => (dg && dg.releases && dg.releases[id]) || null;
  /** Cache keys to try for track t of a release (tracks = the release's track list), same rules as digital.py match(): `id|pos`, empty pos -> `id|#n`,
   *  a repeated pos -> `id|pos#n`, n = 1-based place among the named tracks. For a repeat the suffixed key goes first (the plain key is the earlier track's). */
  function trackKeys(id, tracks, t) {
    const named = (tracks || []).filter(x => String(x.track || "").trim());
    const i = named.indexOf(t), pos = String((t && t.pos) || "").trim();
    if (i < 0) return [id + "|" + pos];
    const base = id + "|" + (pos || "#" + (i + 1));
    return pos && named.slice(0, i).some(x => String(x.pos || "").trim() === pos) ? [base + "#" + (i + 1), base] : [base];
  }
  const trackEntry = (dg, id, pos, keys) => { const m = (dg && dg.tracks) || {}; for (const k of (keys || [id + "|" + pos])) if (m[k]) return m[k]; return null; };
  const releaseCell = (dg, id) => describeStatus(relEntry(dg, id));
  const trackCell = (dg, id, pos, keys) => describeTrack(trackEntry(dg, id, pos, keys), relEntry(dg, id));

  /** Filter predicate: selected = Set of chip keys (OR within). Empty set = no filtering. */
  function matchesChips(cell, selected) {
    if (!selected || !selected.size) return true;
    return selected.has(cell.key) || (cell.release === "partial" && selected.has("partial"));
  }
  const filterReleases = (list, dg, selected) => selected && selected.size ? list.filter(r => matchesChips(releaseCell(dg, r.id), selected)) : list;
  /** rows = [{rid, t}] or any objects; idOf/posOf pick the release id and track position. */
  const filterTracks = (rows, dg, selected, idOf, posOf, keysOf) => selected && selected.size ? rows.filter(x => matchesChips(trackCell(dg, idOf(x), posOf(x), keysOf && keysOf(x)), selected)) : rows;

  /** Chip counts for a list (so a chip can show how many it would give). */
  function countChips(list, dg) {
    const out = Object.fromEntries(CHIPS.map(c => [c, 0]));
    for (const r of list) { const c = releaseCell(dg, r.id); out[c.key]++; }
    return out;
  }

  /** Sort value, ascending = worst first: missing 0, mp3_low 1, mp3_320 2, lossless 3, aiff 4; partial = worst rank - 0.5.
   *  Excluded is "" so it always sorts last, whichever direction. */
  function sortValue(cell, worst) {
    if (cell.key === "excluded") return "";
    if (cell.key === "missing") return 0;
    if (cell.key === "partial") return (RANK[worst] || 1) - 0.5;
    return RANK[cell.key];
  }
  const releaseSort = (dg, id) => { const e = relEntry(dg, id); return sortValue(describeStatus(e), e && e.worst); };
  const trackSort = (dg, id, pos, keys) => { const c = trackCell(dg, id, pos, keys); return c.release === "partial" && c.key === "missing" ? 0 : sortValue(c); };

  // ---------------------------------------------------------------- selection helpers
  /** Which of these release ids can be excluded / checked again, given the current exclusions? */
  function splitByExcluded(ids, dg) {
    const ex = [], inc = [];
    for (const id of ids) ((relEntry(dg, id) || {}).status === "excluded" ? ex : inc).push(id);
    return {excluded: ex, included: inc};
  }

  // ---------------------------------------------------------------- talking to the server / the app (everything injected, so tests use fakes)
  /** deps: {fetch}. (The Bandcamp cart lives in shelf-bandcamp.js.) */
  function createClient(deps) {
    const f = deps.fetch;
    async function json(res) { let j = {}; try { j = await res.json(); } catch (e) { /* not json */ } return j; }
    async function post(path, body) {
      const r = await f(path, {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)});
      const j = await json(r);
      if (!r.ok || j.ok === false) throw Object.assign(new Error(j.error || ("HTTP " + r.status)), {status: r.status});
      return j;
    }
    const down = msg => normalize({ok: false, source: "none", error: msg});
    async function getDigital() {
      try {
        const r = await f("/shelves/digital"), j = await json(r);
        if (!r.ok) return down(r.status === 404 ? "The digital check is not available in this version of the server." : (j.error || "HTTP " + r.status));
        return normalize(j);
      } catch (e) { return down("Could not reach the server: " + e.message); }
    }
    async function refresh() {
      let err = null;
      try { await post("/shelves/digital/refresh", {}); } catch (e) { err = e.message; }
      const dg = await getDigital();
      if (err && !dg.error) dg.error = err;       // a failed rebuild keeps the old cache but says why
      return dg;
    }
    async function setExcluded(ids, exclude) {
      await post("/shelves/digital/exclude", {ids: ids.map(String), exclude: !!exclude});
      return getDigital();
    }
    return {getDigital, refresh, setExcluded};
  }

  const api = {QUALITIES, CHIPS, CHIP_NAMES, SHORT, COLORS, luminance, contrast, normalize, hasData, describeStatus, describeTrack,
    relEntry, trackKeys, trackEntry, releaseCell, trackCell, matchesChips, filterReleases, filterTracks, countChips, sortValue, releaseSort, trackSort, splitByExcluded,
    createClient, plural};
  if (typeof module !== "undefined" && module.exports) module.exports = api; else root.ShelfDigital = api;
})(typeof window !== "undefined" ? window : globalThis);
