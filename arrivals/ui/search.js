/* The one search box in the bar at the top (shell.js loads this file when the box is first used).
   Two answers, never mixed: "In your collection" (round sleeve, crate code) and "New in the shops" (square picture, shop and date).
   Every word must be found, in any order, accents and capitals ignored. A record also matches by its track titles.
   While you type, the page you are on is filtered too, if it asked for that with SoundShell.onsearch(fn). */
(function (root) {
  "use strict";
  var MAX = 6;
  function fold(s) { return String(s == null ? "" : s).normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase(); }
  function esc(s) { return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]; }); }
  function web(u) { u = String(u || ""); return /^https:\/\//.test(u) || /^\/(?!\/)/.test(u) ? u : ""; }
  function words(q) { return fold(q).split(/\s+/).filter(Boolean); }
  function has(hay, w) { return w.every(function (x) { return hay.indexOf(x) >= 0; }); }

  /** What can be found: releases = GET /shelves/data, extra = the records without a crate (GET /api/collection/all), cards = the New releases list. */
  function index(releases, extra, cards) {
    var seen = {}, recs = Object.keys(releases || {}).map(function (id) { seen[id] = 1; return releases[id]; });
    (extra || []).forEach(function (x) { if (!seen[x.id]) recs.push({ id: x.id, artist: x.artist, release: x.title, label: x.label, catno: x.catno, year: x.year, cube: x.shelf || "", cover: x.cover, tracks: [] }); });
    return {
      collection: recs.map(function (r) {
        return { r: r, head: fold([r.artist, r.release, r.label, r.catno, r.year, r.cube].join(" ")), tracks: (r.tracks || []).map(function (t) { return { t: t, hay: fold([t.artist, t.track].join(" ")) }; }) };
      }),
      news: (cards || []).map(function (c) { return { c: c, hay: fold([c.title, c.context === c.title ? "" : c.context, c.catno, c.genres, c.host].join(" ")) }; })
    };
  }
  /** {collection: [{r, track}], news: [card]}; records found by artist or title come before those found by a track. */
  function find(ix, q) {
    var w = words(q), out = { collection: [], news: [] }, late = []; if (!w.length) return out;
    ix.collection.forEach(function (x) {
      if (has(x.head, w)) return out.collection.push({ r: x.r, track: null });
      var hit = x.tracks.find(function (t) { return has(x.head + " " + t.hay, w); }); if (hit) late.push({ r: x.r, track: hit.t });
    });
    out.collection = out.collection.concat(late);
    out.news = ix.news.filter(function (x) { return has(x.hay, w); }).map(function (x) { return x.c; });
    return out;
  }
  function day(iso) { var d = new Date(iso || ""); return isNaN(d) ? "" : d.toLocaleDateString("en-GB", { day: "numeric", month: "short" }); }
  var MARK = { wishlist: "Wishlist", ordered: "Ordered", skipped: "Skipped" };
  function recRow(x) {
    var r = x.r, img = "cover" in r ? web(r.cover) : "/shelves/art?id=" + encodeURIComponent(r.id);
    return '<li class="sc-s-row sc-s-mine"><button type="button" role="option" class="sc-s-go" data-play="' + esc(r.id) + '" title="Play it">' + (img ? '<img alt="" loading="lazy" src="' + esc(img) + '">' : "<i></i>") +
      "<span><b>" + esc(r.artist) + "</b> " + esc(r.release) + "<small>" + (x.track ? esc(x.track.pos + " " + x.track.track) + " · " : "") + esc([r.label, r.catno, r.year].filter(Boolean).join(" · ")) + "</small></span></button>" +
      (root.SoundQueue ? root.SoundQueue.buttons(r.id, x.track ? x.track.pos : "", x.track ? x.track.track : r.release) : "") +
      (r.cube ? '<a class="sc-s-tag" href="/shelves?cube=' + encodeURIComponent(r.cube) + "&sel=" + encodeURIComponent(r.id) + '" title="Show it in its crate">Crate ' + esc(r.cube) + "</a>" : '<em class="sc-s-tag">No crate yet</em>') + "</li>";
  }
  function newsRow(c) {
    return '<li class="sc-s-row sc-s-news"><a role="option" class="sc-s-go" href="/tracker?card=' + encodeURIComponent(c.id) + '" title="Open it in New releases">' + (web(c.image) ? '<img alt="" loading="lazy" src="' + esc(web(c.image)) + '">' : "<i></i>") +
      "<span>" + esc(c.title) + "<small>" + esc([c.host, day(c.received), c.catno].filter(Boolean).join(" · ")) + "</small></span></a>" + '<em class="sc-s-tag">' + esc(MARK[c.status] || "New") + "</em></li>";
  }
  function group(cls, title, list, row, more, empty) {
    return '<section class="sc-s-group ' + cls + '" aria-label="' + title + '"><h2>' + title + ' <span>' + list.length + "</span></h2>" +
      (list.length ? '<ul role="listbox" aria-label="' + title + '">' + list.slice(0, MAX).map(row).join("") + "</ul>" + (list.length > MAX ? '<a class="sc-s-more" href="' + more + '">Show all ' + list.length + "</a>" : "") : "<p>" + empty + "</p>") + "</section>";
  }
  function panelHtml(res, q, state) {
    var e = encodeURIComponent(q);
    return group("sc-s-c", "In your collection", res.collection, recRow, "/collection?q=" + e, state && state.collection || "Nothing in the collection.") +
      group("sc-s-n", "New in the shops", res.news, newsRow, "/tracker?q=" + e, state && state.news || "Nothing in New releases.");
  }

  var pure = { words: words, index: index, find: find, panelHtml: panelHtml, MAX: MAX };
  if (typeof module !== "undefined" && module.exports) { module.exports = pure; return; }

  var doc = root.document, input = doc.querySelector(".sc-nav .sc-q"); if (!input) return;
  var panel = doc.createElement("div"), ix = null, state = {}, loading = null, byId = {}, timer = null; panel.className = "sc-results"; panel.id = "sc-results"; panel.hidden = true;
  input.parentNode.appendChild(panel); input.setAttribute("aria-controls", "sc-results");
  function json(r) { if (!r.ok) throw new Error(String(r.status)); return r.json(); }
  function news() {
    if (root.gs) return root.gs("api_list").then(function (d) { return d.cards || []; });
    return root.fetch("/tracker/api", { method: "POST", headers: { "Content-Type": "application/json" }, body: '{"fn":"api_list","args":[]}' }).then(json).then(function (j) { if (!j.ok) throw new Error(j.error); return j.result.cards || []; });
  }
  /* read when the box is first used, and again when it is used after five minutes: the lists change slowly */
  function load() {
    if (loading && Date.now() - loading.at < 3e5) return loading;
    var bad = function (k, t) { return function () { state[k] = t; return null; }; };
    state = {};
    loading = Promise.all([root.fetch("/shelves/data").then(json).then(function (d) { return d.releases || {}; }).catch(bad("collection", "The collection could not be read.")),
      root.fetch("/api/collection/all").then(json).then(function (d) { return d.items || []; }).catch(function () { return []; }), news().catch(bad("news", "New releases could not be read."))])
      .then(function (a) { byId = a[0] || {}; ix = index(a[0], a[1], a[2]); (a[1] || []).forEach(function (x) { if (!byId[x.id]) byId[x.id] = { id: x.id, artist: x.artist, release: x.title, label: x.label, catno: x.catno, year: x.year, cube: "", tracks: [], cover: x.cover }; }); draw(); });
    loading.at = Date.now(); return loading;
  }
  function show(on) { panel.hidden = !on; input.setAttribute("aria-expanded", String(on)); }
  function draw() {
    var q = input.value.trim(); if (!q || doc.activeElement !== input && panel.hidden) return show(false);
    panel.innerHTML = ix ? panelHtml(find(ix, q), q, state) : "<p>Looking…</p>"; show(true);
  }
  function typed() { clearTimeout(timer); timer = setTimeout(function () { draw(); root.SoundShell.filterPage(input.value); }, 120); }
  function rows() { return Array.prototype.slice.call(panel.querySelectorAll(".sc-s-go,.sc-s-more")); }
  input.addEventListener("focus", function () { load(); draw(); });
  input.addEventListener("input", typed);
  input.parentNode.addEventListener("keydown", function (e) {
    var l = rows(), i = l.indexOf(doc.activeElement);
    if (e.key === "Escape") { if (!panel.hidden) { e.preventDefault(); show(false); input.focus(); show(false); } return; }
    if (e.key === "ArrowDown" || e.key === "ArrowUp") { if (panel.hidden || !l.length) return; e.preventDefault(); i += e.key === "ArrowDown" ? 1 : -1; (i < 0 ? input : l[Math.min(i, l.length - 1)]).focus(); return; }
    if (e.key === "Enter" && doc.activeElement === input) { e.preventDefault(); clearTimeout(timer); show(false); if (!root.SoundShell.filterPage(input.value) && input.value.trim()) go("/collection?q=" + encodeURIComponent(input.value.trim())); }
  });
  function go(url) { var a = doc.createElement("a"); a.href = url; input.parentNode.appendChild(a); a.click(); a.remove(); }       // as a link: the player keeps the music on
  /* Settings and the setup pages do not load the player: it comes when it is first needed */
  function play(r) {
    if (root.SoundPlayer) return root.SoundPlayer.record(r);
    var add = function (u, then) { var s = doc.createElement("script"); s.src = u; s.onload = then; doc.head.appendChild(s); };
    add("/ui/queue.js", function () { bind(); add("/ui/player.js", function () { root.SoundPlayer.record(r); }); });
  }
  var bound = false;
  function bind() { if (bound || !root.SoundQueue) return; bound = true; root.SoundQueue.bind(panel, function (id) { return byId[id] && root.SoundShell.player().fromRelease(byId[id]); }); }
  bind();
  panel.addEventListener("click", function (e) {
    var b = e.target.closest("[data-play]"); if (b && byId[b.dataset.play]) { play(byId[b.dataset.play]); return show(false); }
    if (e.target.closest("a[href]")) show(false);
  });
  doc.addEventListener("pointerdown", function (e) { if (!input.parentNode.contains(e.target)) show(false); }, true);
  root.addEventListener("soundgo", function () { show(false); });
  root.addEventListener("blur", function () { setTimeout(function () { if (doc.activeElement && doc.activeElement.classList.contains("sc-frame")) show(false); }, 0); });
  if (doc.activeElement === input) { load(); typed(); }                                  // what was typed while this file was on its way
})(typeof window !== "undefined" ? window : this);
