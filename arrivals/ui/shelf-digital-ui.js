// claudiOrg "Digital" column: page glue (DOM only). The logic is in shelf-digital.js (node-tested); shelves.html calls the DGUI.* hooks.
// Uses the page's globals: $, esc, toast, C, S, D, F, refresh, paintSel.
(function () {
  "use strict";
  const DG = window.ShelfDigital;
  const client = DG.createClient({fetch: (...a) => window.fetch(...a)});
  const G = {dg: DG.normalize(null), chips: new Set(), loading: true, busy: false};
  const view = () => (typeof C !== "undefined" ? C.view : "releases");
  const live = () => typeof S !== "undefined" && S.mode !== "crates" && document.querySelector("#cw");
  const when = iso => { const d = iso ? new Date(iso) : null; return d && !isNaN(d) ? d.toLocaleString(undefined, {day: "numeric", month: "short", hour: "2-digit", minute: "2-digit"}) : "unknown time"; };
  const selIds = () => (S.mode === "crates" ? [...S.sel] : F.selectedReleaseIds(C.selmode, C.sel, C.selT)).filter(id => D.rel[id]);
  const nameOf = id => { const r = D.rel[id]; return r ? r.artist + " – " + r.release : "Release " + id; };
  const rerender = () => { if (live()) refresh(); };

  // ---- cells, filters, sort (called from shelves.html)
  function cell(r, t) {
    const c = t ? DG.trackCell(G.dg, r.id, t.pos, DG.trackKeys(r.id, r.tracks, t)) : DG.releaseCell(G.dg, r.id), ex = (DG.relEntry(G.dg, r.id) || {}).status === "excluded";
    const txt = `<span class="dg ${c.cls}" title="${esc(c.title)}">${esc(c.text)}</span>`;
    const btn = !DG.hasData(G.dg) && !ex ? "" : ex
      ? `<button type="button" class="dgx" data-dgx="${esc(r.id)}" data-on="0" title="Check digital again for this release" aria-label="Check digital again: ${esc(r.release)}">↺</button>`
      : `<button type="button" class="dgx" data-dgx="${esc(r.id)}" data-on="1" title="I don't need a digital copy of this release" aria-label="Don't need digital: ${esc(r.release)}">⊘</button>`;
    return `<td class="dgc">${txt}${btn}</td>`;
  }
  const filterReleases = list => DG.filterReleases(list, G.dg, G.chips);
  const filterTracks = rows => DG.filterTracks(rows, G.dg, G.chips, x => x.rid, x => x.t.pos, x => DG.trackKeys(x.rid, (D.rel[x.rid] || {}).tracks, x.t));
  const sortRel = r => DG.releaseSort(G.dg, r.id);
  const sortTrack = x => DG.trackSort(G.dg, x.rid, x.t.pos, DG.trackKeys(x.rid, (D.rel[x.rid] || {}).tracks, x.t));
  const active = () => G.chips.size > 0;
  const clearChips = () => G.chips.clear();
  const activeChips = () => [...G.chips].map(k => `<button class="xchip" data-dgc="${k}" aria-label="Remove Digital ${esc(DG.CHIP_NAMES[k])}">Digital: ${esc(DG.CHIP_NAMES[k])} ✕</button>`);

  // ---- filter panel block (chips with counts) + status line
  function panel() {
    const box = document.querySelector("#dgbox"); if (!box) return;
    const n = DG.countChips(D.list, G.dg);
    box.innerHTML = `<span class="l" style="font:500 12px var(--font);color:var(--ink-2)">Digital (Rekordbox)</span><div class="fl">`
      + DG.CHIPS.map(k => `<button type="button" class="fchip" data-dgc="${k}" aria-pressed="${G.chips.has(k)}">${esc(DG.CHIP_NAMES[k])}<span class="c">${n[k]}</span></button>`).join("") + `</div>`
      + (DG.hasData(G.dg) ? "" : `<div class="hint">No digital data yet: use “Refresh from Rekordbox”.</div>`);
  }
  function statusLine() {
    const dg = G.dg, busy = G.busy || G.loading;
    const state = G.busy ? `<span class="sc-busy" role="status"><i class="sc-record sm spin" aria-hidden="true"></i> Reading Rekordbox…</span>`
      : G.loading ? `<span class="sc-busy" role="status"><i class="sc-record sm spin" aria-hidden="true"></i> Loading digital…</span>`
      : DG.hasData(dg) ? `<span class="muted">Digital: Rekordbox, read ${esc(when(dg.builtAt))}</span>` : `<span class="muted">Digital: no data yet</span>`;
    return `<span class="dgstat">${state}<button type="button" class="btn" data-dgrefresh ${busy ? "disabled" : ""} title="Read your Rekordbox library again (read-only; Rekordbox is never changed)">Refresh from Rekordbox</button></span>`
      + (!DG.hasData(dg) && dg.error && !busy ? `<span class="dgerr" role="alert">${esc(dg.error)}</span>` : (dg.error && !busy ? `<span class="dgerr" role="alert">Last refresh: ${esc(dg.error)}</span>` : ""));
  }
  function bulk(ids) {
    const s = DG.splitByExcluded(ids, G.dg), off = !ids.length;
    return `<button class="btn" data-dgbulk="1" ${off || !s.included.length ? "disabled" : ""} title="Mark the selected releases as not needing a digital copy">Don't need digital (${s.included.length})</button>`
      + `<button class="btn" data-dgbulk="0" ${off || !s.excluded.length ? "disabled" : ""} title="Include the selected releases in the digital check again">Check digital again (${s.excluded.length})</button>`;
  }

  // ---- loading / refresh / exclude
  async function load() { G.loading = true; G.dg = await client.getDigital(); G.loading = false; rerender(); }
  async function doRefresh() {
    if (G.busy) return; G.busy = true; rerender();
    try { G.dg = await client.refresh(); } finally { G.busy = false; rerender(); }
    if (DG.hasData(G.dg) && !G.dg.error) toast("Digital check updated from Rekordbox");
  }
  async function doExclude(ids, on) {
    if (!ids.length) return;
    try { G.dg = await client.setExcluded(ids, on); rerender(); toast(on ? `${DG.plural(ids.length, "release")} marked as not needing digital` : `${DG.plural(ids.length, "release")} will be checked again`); }
    catch (e) { toast("Could not save: " + e.message); }
  }

  // ---- clicks (capture phase, so a click on these never also selects the row underneath)
  document.addEventListener("click", e => {
    const t = e.target.closest ? e.target : null; if (!t) return;
    let el;
    const eat = fn => { e.stopPropagation(); e.preventDefault(); fn(); };
    if ((el = t.closest("[data-dgx]"))) return eat(() => doExclude([el.dataset.dgx], el.dataset.on === "1"));
    if ((el = t.closest("[data-dgc]"))) return eat(() => { const k = el.dataset.dgc; G.chips.has(k) ? G.chips.delete(k) : G.chips.add(k); if (typeof C !== "undefined") C.limit = 200; rerender(); });
    if (t.closest("[data-dgrefresh]")) return eat(doRefresh);
    if ((el = t.closest("[data-dgbulk]"))) return eat(() => { const s = DG.splitByExcluded(selIds(), G.dg); doExclude(el.dataset.dgbulk === "1" ? s.included : s.excluded, el.dataset.dgbulk === "1"); });
  }, true);

  // Bandcamp cart: releases marked "don't need digital" are not put in the cart (the page tells the user how many were left out)
  const leaveOutExcluded = ids => DG.splitByExcluded(ids, G.dg).included;
  window.DGUI = {cell, filterReleases, filterTracks, sortRel, sortTrack, active, clearChips, activeChips, panel, statusLine, bulk, load, leaveOutExcluded, state: G};
  load();
})();
