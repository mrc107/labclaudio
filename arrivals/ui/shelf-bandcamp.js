/* claudiOrg: "Add to Bandcamp cart". Nothing is ever bought: releases are only ADDED to the cart, checkout stays yours.
 *
 * Flow: the toolbar button (attach) -> a dialog looks up the Bandcamp album page of every selected release
 * (GET /shelves/bandcamp, a few ids at a time) -> lists what was found and says what will happen -> on "Add":
 *   - in the Mac app (window.pywebview.api.bandcamp_cart_*): a helper window "Bandcamp cart" loads each album page and presses
 *     Bandcamp's own Buy Digital Album -> Add to cart (macapp/bandcamp_cart.py); this dialog shows progress and results,
 *     and a Continue button when the helper window needs you (login, human check);
 *   - in a plain browser: the album pages open in new tabs, 10 at a time, and you press "Add to cart" there yourself.
 * The pure helpers are tested with `node --test arrivals/tests/js`. Docs: docs/bandcamp-cart.md.
 */
(function (root) {
  "use strict";
  const BATCH_TABS = 10, LOOKUP_CHUNK = 4;
  const URL_OK = /^https:\/\/[a-z0-9-]+\.bandcamp\.com\/(album|track)\/[a-z0-9_-]+$/;
  const esc = s => String(s == null ? "" : s).replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));
  const plural = (n, w) => n + " " + w + (n === 1 ? "" : "s");

  const chunk = (a, n) => { const out = []; for (let i = 0; i < a.length; i += n) out.push(a.slice(i, i + n)); return out; };
  const tabBatches = urls => chunk(urls.filter(u => URL_OK.test(u)), BATCH_TABS);
  const inApp = win => !!(win && win.pywebview && win.pywebview.api && typeof win.pywebview.api.bandcamp_cart_start === "function");

  const WHY = {not_on_bandcamp: "not found on Bandcamp", release_not_found: "Discogs does not know this release", ambiguous_title: "several albums fit the title: not guessing", lookup_incomplete: "lookup did not finish: try again later"};
  /* lookups: {id: {url, reason}} from /shelves/bandcamp; title(id) -> "Artist – Release". -> {ready: [{id,title,url,reason}], missing: [{id,title,reason,why}]} */
  function classify(ids, lookups, title) {
    const ready = [], missing = [];
    for (const id of ids) {
      const l = (lookups || {})[id] || {url: null, reason: "lookup_incomplete"};
      const t = title(id) || ("Release " + id);
      if (l.url && URL_OK.test(l.url)) ready.push({id, title: t, url: l.url, reason: "ok", album: typeof l.album === "string" ? l.album : (l.url.split("/").pop() || "")});
      else { const reason = l.url ? "not_on_bandcamp" : (WHY[l.reason] ? l.reason : "lookup_incomplete"); missing.push({id, title: t, reason, why: WHY[reason]}); }   // an unsafe url counts as "not found"
    }
    return {ready, missing};
  }

  /* per-release result of the helper -> label + tone (tone picks the colour, the label always says it in words) */
  const STATUS = {added: ["added to cart", "ok"], in_cart: ["already in cart", "ok"], not_on_bandcamp: ["not on Bandcamp", "muted"], not_found: ["not found", "muted"],
                  needs_login: ["needs login", "warn"], skipped: ["skipped", "muted"], failed: ["failed", "bad"]};
  const statusLabel = s => (STATUS[s] || [s, "muted"])[0], statusTone = s => (STATUS[s] || [s, "muted"])[1];
  function summarize(results) {
    const n = {}; results.forEach(r => n[r.status] = (n[r.status] || 0) + 1);
    const parts = [];
    if (n.added) parts.push(n.added + " added");
    if (n.in_cart) parts.push(n.in_cart + " already in the cart");
    if (n.skipped) parts.push(n.skipped + " skipped");
    const miss = (n.not_on_bandcamp || 0) + (n.not_found || 0);
    if (miss) parts.push(miss + " not on Bandcamp");
    if (n.needs_login) parts.push(n.needs_login + " needed a login");
    if (n.failed) parts.push(n.failed + " failed");
    return parts.join(", ") || "nothing done";
  }

  /* rows for the confirmation list: the matched Bandcamp album is shown so the user sees what will be added */
  const readyRows = ready => ready.map(r => ({title: r.title, why: "on Bandcamp", detail: r.album ? "album: " + r.album : ""}));
  const api = {readyRows, chunk, tabBatches, inApp, classify, statusLabel, statusTone, summarize, URL_OK, BATCH_TABS, LOOKUP_CHUNK, plural};
  if (typeof module !== "undefined" && module.exports) { module.exports = api; return; }

  /* ---------------------------------------------------------------- the dialog (browser only) */
  const CSS = `dialog#bc{width:min(680px,94vw);max-height:86vh;padding:0;border:1px solid var(--rule);border-radius:14px;background:var(--stock);color:var(--ink);box-shadow:var(--shadow)}
dialog#bc[open]{display:flex;flex-direction:column}dialog#bc::backdrop{background:rgba(10,10,14,.5)}
#bc .bch{padding:16px 20px 8px}#bc .bch h2{margin:0;font:600 18px var(--cond)}#bc .bcb{padding:0 20px;overflow:auto;flex:1 1 auto;min-height:60px}
#bc .bcf{display:flex;gap:8px;align-items:center;justify-content:flex-end;padding:12px 20px;border-top:1px solid var(--rule)}
#bc p{margin:8px 0;line-height:1.4}#bc .note{display:block;font-size:inherit;background:var(--paper);border:1px solid var(--rule);border-radius:8px;padding:8px 12px}
#bc ul.bcl{list-style:none;margin:8px 0;padding:0;border:1px solid var(--rule);border-radius:8px;max-height:34vh;overflow:auto}
#bc ul.bcl li{display:flex;gap:10px;justify-content:space-between;padding:6px 10px;border-bottom:1px solid var(--rule)}#bc ul.bcl li:last-child{border:0}
#bc .tag{font-weight:600;white-space:nowrap}#bc .tag.ok{color:var(--ok)}#bc .tag.warn{color:var(--warn)}#bc .tag.bad{color:var(--bad)}#bc .tag.muted{color:var(--ink-2)}
#bc .sub{color:var(--ink-2);font-size:12px}#bc progress{width:100%}#bc .wait{background:var(--warn-soft);color:var(--ink);border:1px solid var(--warn);border-radius:8px;padding:8px 12px}`;

  function attach(button, getSel, info) {
    button.addEventListener("click", () => open(getSel(), info));
  }

  function open(sel, info) {
    const ids = [...new Set((sel.ids || []).map(String))];
    const title = id => { const r = info(id); return r ? [r.artist, r.release].filter(Boolean).join(" – ") : ""; };
    if (!document.getElementById("bc-style")) { const st = document.createElement("style"); st.id = "bc-style"; st.textContent = CSS; document.head.appendChild(st); }
    let dlg = document.getElementById("bc");
    if (!dlg) { dlg = document.createElement("dialog"); dlg.id = "bc"; dlg.setAttribute("aria-labelledby", "bch"); document.body.appendChild(dlg); }
    let timer = null, closed = false, attached = false;
    const frame = (h, body, foot) => { dlg.innerHTML = `<div class="bch"><h2 id="bch">${h}</h2></div><div class="bcb" aria-live="polite">${body}</div><div class="bcf">${foot}</div>`; };
    const close = () => { closed = true; clearInterval(timer); dlg.close(); };
    const NOTE = `<p class="note"><b>Nothing is bought.</b> Releases are only added to your Bandcamp cart; you check out yourself on bandcamp.com when you are ready.</p>`;
    if (!dlg.open) dlg.showModal();
    dlg.onclose = () => { closed = true; clearInterval(timer); };
    dlg.onclick = e => { if (e.target.closest("[data-bcclose]")) close(); };

    if (inApp(window)) {                        // a run is still going (the dialog was closed meanwhile): show it instead of starting over
      window.pywebview.api.bandcamp_cart_status().then(s => { if (s && (s.state === "running" || s.state === "waiting") && !closed) { attached = true; watch(); } }).catch(() => {});
    }
    if (!ids.length) {
      frame("Add to Bandcamp cart", `<p>Nothing is selected yet.</p><p class="sub">Click releases to select them (shift or ⌘ for more), or open Releases or Tracks and use the filters: with nothing selected, the releases the filters show are used.</p>`, `<button class="btn primary" data-bcclose>OK</button>`);
      return;
    }
    const lookups = {}; let done = 0;
    const progress = () => frame("Looking for Bandcamp pages…", `<p>Checking ${plural(ids.length, "release")} (this can take a few seconds each the first time; answers are remembered).</p><progress max="${ids.length}" value="${done}"></progress><p class="sub">${done} of ${ids.length}</p>`, `<button class="btn" data-bcclose>Cancel</button>`);
    progress();
    (async () => {
      for (const part of chunk(ids, LOOKUP_CHUNK)) {
        if (closed || attached) return;
        try {
          const r = await fetch("/shelves/bandcamp?ids=" + part.join(","));
          const j = await r.json();
          if (!r.ok) throw new Error(j.error || ("HTTP " + r.status));
          Object.assign(lookups, j);
        } catch (e) { part.forEach(id => lookups[id] = {url: null, reason: "lookup_incomplete"}); }
        done += part.length; if (!closed && !attached) progress();
      }
      if (!closed && !attached) review();
    })();

    function list(rows, tone) { return rows.length ? `<ul class="bcl">${rows.map(r => `<li><span>${esc(r.title)}</span><span class="tag ${tone || statusTone(r.status)}">${esc(r.why || statusLabel(r.status))}${r.detail ? `<span class="sub"> · ${esc(r.detail)}</span>` : ""}</span></li>`).join("")}</ul>` : ""; }

    function review() {
      const {ready, missing} = classify(ids, lookups, title), app = inApp(window);
      const scope = sel.scope === "filtered" ? "the releases your filters show" : "the releases you selected";
      const how = app ? `<p>The app opens a <b>Bandcamp cart</b> window and goes through the albums one by one, pressing Bandcamp's own “Buy Digital Album” then “Add to cart”. If a name-your-price box asks for a price, the album's default (or minimum) price is entered. Log in to Bandcamp in that window first if you want the items in your own account.</p>`
        : `<p>You are in a normal browser, so the album pages open in new tabs, ${BATCH_TABS} at a time. Press “Buy Digital Album” then “Add to cart” on each. (In the soundClaudio app this is done for you.)</p>`;
      const btn = !ready.length ? "" : app ? `<button class="btn primary" data-bcgo>Add ${plural(ready.length, "release")} to the cart</button>` : `<button class="btn primary" data-bctabs>Open the first ${Math.min(ready.length, BATCH_TABS)} pages</button>`;
      frame("Add to Bandcamp cart", `<p>${plural(ids.length, "release")} from ${scope}: <b>${ready.length}</b> found on Bandcamp${missing.length ? `, ${missing.length} not` : ""}.</p>${NOTE}${how}${list(readyRows(ready), "ok")}${missing.length ? `<p class="sub">Not added:</p>${list(missing, "muted")}` : ""}`,
        `<button class="btn" data-bcclose>Cancel</button>${btn}`);
      dlg.onclick = e => {
        if (e.target.closest("[data-bcclose]")) return close();
        if (e.target.closest("[data-bcgo]")) return runApp(ready, missing);
        if (e.target.closest("[data-bctabs]")) return tabs(ready, 0);
      };
    }

    function tabs(ready, from) {
      const urls = tabBatches(ready.map(r => r.url)), shown = urls.slice(0, from + 1), batch = urls[from] || [];
      batch.forEach(u => window.open(u, "_blank", "noopener"));
      const next = from + 1 < urls.length;
      frame("Bandcamp pages opened", `<p>Opened ${plural(batch.length, "page")} (${Math.min((from + 1) * BATCH_TABS, ready.length)} of ${ready.length}). On each tab press “Buy Digital Album”, then “Add to cart”. If nothing opened, allow pop-ups for this page.</p>${NOTE}`,
        `<button class="btn" data-bcclose>${next ? "Stop" : "Done"}</button>${next ? `<button class="btn primary" data-bcnext>Open the next ${Math.min(BATCH_TABS, ready.length - (from + 1) * BATCH_TABS)}</button>` : ""}`);
      dlg.onclick = e => { if (e.target.closest("[data-bcclose]")) return close(); if (e.target.closest("[data-bcnext]")) return tabs(ready, from + 1); };
    }

    async function runApp(ready, missing) {
      const A = window.pywebview.api;
      const items = ready.concat(missing.map(m => ({id: m.id, title: m.title, url: null, reason: m.reason})));
      let r;
      try { r = await A.bandcamp_cart_start(items, true); } catch (e) { r = {ok: false, error: String(e && e.message || e)}; }
      if (!r || !r.ok) { frame("Could not start", `<p>${esc((r && r.error) || "the Bandcamp cart helper did not start")}</p>`, `<button class="btn primary" data-bcclose>OK</button>`); dlg.onclick = e => { if (e.target.closest("[data-bcclose]")) close(); }; return; }
      watch();
    }

    function watch() {                          // follow a run in the helper window (also one that was started before this dialog was reopened)
      const A = window.pywebview.api;
      const tick = async () => {
        if (closed) return;
        let s; try { s = await A.bandcamp_cart_status(); } catch (e) { return; }
        paint(s);
        if (s.state === "done" || s.state === "cancelled") clearInterval(timer);
      };
      timer = setInterval(tick, 1000); tick();
    }

    let lastPaint = "";
    function paint(s) {
      const sig = JSON.stringify(s); if (sig === lastPaint) return; lastPaint = sig;     // repaint only on change: keeps scroll and focus
      const fin = s.state === "done" || s.state === "cancelled";
      const head = fin ? (s.state === "cancelled" ? "Stopped" : "Finished") : "Adding to your Bandcamp cart…";
      const wait = s.waiting ? `<p class="wait" role="alert">${esc(s.waiting.message)}</p>` : "";
      const prog = fin ? `<p><b>${esc(summarize(s.results))}</b>.</p><p>Your cart is in the “Bandcamp cart” window: open the cart there and check out when you are ready. Nothing was bought.</p>`
        : `<progress max="${s.total}" value="${s.results.length}"></progress><p class="sub">${s.results.length} of ${s.total}${s.current ? " · now: " + esc(s.current) : ""}</p>`;
      frame(head, `${wait}${prog}${list(s.results)}`,
        fin ? `<button class="btn primary" data-bcclose>Close</button>` : `${s.waiting ? `<button class="btn primary" data-bccont>Continue</button>` : ""}<button class="btn" data-bccancel>Stop</button>`);
      dlg.onclick = async e => {
        if (e.target.closest("[data-bcclose]")) return close();
        const A = window.pywebview.api;
        if (e.target.closest("[data-bccont]")) { await A.bandcamp_cart_continue(); }
        if (e.target.closest("[data-bccancel]")) { await A.bandcamp_cart_cancel(); }
      };
    }
  }

  api.attach = attach; api.open = open;
  root.ShelfBandcamp = api;
})(typeof window !== "undefined" ? window : globalThis);
