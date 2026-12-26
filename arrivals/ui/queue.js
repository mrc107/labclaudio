/* The queue ("Playing next"): the rules, the rows and the two buttons. No player in here: player.js keeps the list and plays it.
     <script src="/ui/queue.js"></script>   right before player.js
   In the browser it defines window.SoundQueue; in Node it is require()d (tested).
     plan(clips, tracks, pos)    what to play: {how: "youtube" | "bandcamp" | "none", list: [{vid, pos, title}]}. pos: one track only
     add(list, r, pos, first), move(list, n, to), remove(list, n), split(list, n)    each gives a new list; n is the number of an entry
     buttons(id, pos, name)      the "Play next" and "Add to queue" buttons of a record (pos "") or of one track
     bind(root, find)            makes them work: find(id) gives the record as player.js's open() takes it, or null
   An entry is {n, pos, r}: r is the record, pos "" the whole record. The same record may be in the list twice, so entries have their own number. */
(function (root) {
  "use strict";
  var MAX = 500;
  function esc(s) { return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]; }); }
  function norm(x) { return " " + String(x || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().replace(/[^\p{L}\p{N}]+/gu, " ").trim() + " "; }

  /* The video whose title has the track's name in it, as whole words; the one with the fewest other words, so "Tune" is not "Tune (Remix)". "" when none does.
     tracks: the record's own tracks. A video that names a longer one of them ("Tune (Dub)") is that track's, never "Tune"'s. */
  function videoFor(name, videos, tracks) {
    var t = norm(name), best = null; if (t.trim().length < 3) return "";
    var longer = (tracks || []).map(function (o) { return norm(o.title || o.track); }).filter(function (o) { return o !== t && o.indexOf(t) >= 0; });
    (videos || []).forEach(function (v) { var x = norm(v.title), n = x.length; if (x.indexOf(t) >= 0 && !longer.some(function (o) { return x.indexOf(o) >= 0; }) && (!best || n < best.n && x.split(" ").length < best.w)) best = { id: v.id, n: n, w: x.split(" ").length }; });
    return best ? best.id : "";
  }
  function onBandcamp(c) { return /^https:\/\/bandcamp\.com\/EmbeddedPlayer\//.test(c && c.bandcamp || ""); }
  function plan(c, tracks, pos) {
    c = c || {}; var videos = c.videos || [], list = [], seen = {}; tracks = Array.isArray(tracks) ? tracks : [];
    tracks.forEach(function (t) { if (pos && t.pos !== pos) return; var v = videoFor(t.title, videos, tracks); if (v && !seen[v]) { seen[v] = 1; list.push({ vid: v, pos: t.pos, title: t.title }); } });
    if (!list.length && !pos) list = videos.map(function (v) { return { vid: v.id, pos: "", title: v.title }; });
    return list.length ? { how: "youtube", list: list } : { how: onBandcamp(c) ? "bandcamp" : "none", list: [] };
  }

  function top(list) { return list.reduce(function (m, x) { return Math.max(m, x.n); }, 0); }
  var last = 0;
  function number(list) { last = Math.max(last, top(list)) + 1; return last; }
  function add(list, r, pos, first) { var e = { n: number(list), pos: pos || "", r: r }; return first ? [e].concat(list) : list.length < MAX ? list.concat(e) : list; }
  function remove(list, n) { return list.filter(function (x) { return x.n !== n; }); }
  function move(list, n, to) { var e = list.find(function (x) { return x.n === n; }); if (!e) return list; var l = remove(list, n); l.splice(Math.max(0, to), 0, e); return l; }
  function split(list, n) {
    var i = list.findIndex(function (x) { return x.n === n; }), e = list[i], t = e && !e.pos && Array.isArray(e.r.tracks) ? e.r.tracks.filter(function (x) { return x.pos; }) : []; if (!t.length) return list;
    return list.slice(0, i).concat(t.map(function (x) { return { n: number(list), pos: x.pos, r: e.r }; }), list.slice(i + 1));
  }
  var KEEP = ["key", "title", "sub", "meta", "cover", "href", "clips", "tracks"];
  function save(list) { return JSON.stringify(list.map(function (e) { var r = {}; KEEP.forEach(function (k) { if (e.r[k] !== undefined) r[k] = e.r[k]; }); return { n: e.n, pos: e.pos, r: r }; })); }
  function load(text) {
    try { var l = JSON.parse(text || "[]"); return Array.isArray(l) ? l.filter(function (e) { return e && e.n > 0 && e.r && e.r.key; }) : []; } catch (e) { return []; }
  }

  function trackName(e) { var t = e.pos && (e.r.tracks || []).find(function (x) { return x.pos === e.pos; }); return t ? t.title : ""; }
  function name(e) { return e.pos ? e.pos + " " + trackName(e) : e.r.sub || e.r.title; }
  var ICO = { next: "M4 6h10M4 12h7M4 18h7M15 11l6 4-6 4z", add: "M4 6h16M4 12h9M4 18h9M18 14v6M15 17h6", grip: "M9 6h.01M15 6h.01M9 12h.01M15 12h.01M9 18h.01M15 18h.01", up: "M6 15l6-6 6 6", down: "M6 9l6 6 6-6", close: "M6 6l12 12M18 6L6 18" };
  function ico(k, w) { return '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="' + (w || 2) + '" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false"><path d="' + ICO[k] + '"/></svg>'; }
  function buttons(id, pos, label) {
    var at = esc(id + "|" + (pos || "")), l = label ? ": " + esc(label) : "";
    return '<span class="sc-qb"><button type="button" data-qnext="' + at + '" title="Play next" aria-label="Play next' + l + '">' + ico("next") + '</button><button type="button" data-qadd="' + at + '" title="Add to queue" aria-label="Add to queue' + l + '">' + ico("add") + "</button></span>";
  }
  function row(e, i, all) {
    var nm = esc(e.r.title + ", " + name(e)), can = !e.pos && (e.r.tracks || []).length > 1, b = function (a, t, k, off) { return '<button type="button" class="sc-q-b" data-q="' + a + '" title="' + t + '" aria-label="' + t + ": " + nm + '"' + (off ? " disabled" : "") + ">" + ico(k) + "</button>"; };
    return '<li data-qn="' + e.n + '"><button type="button" class="sc-q-grip" data-q="grip" title="Drag to move (or use the arrow keys)" aria-label="Move ' + nm + ", " + (i + 1) + " of " + all.length + '. Use the arrow keys.">' + ico("grip", 3) + "</button>" +
      '<button type="button" class="sc-q-t" data-q="play" title="Play now"><b>' + esc(e.r.title) + "</b> <span>" + esc(name(e)) + "</span></button>" +
      (can ? '<button type="button" class="sc-p-s" data-q="split" title="Show its tracks one by one, so that you can move each of them">' + e.r.tracks.length + " tracks</button>" : e.pos ? "<small>" + esc(e.r.sub) + "</small>" : "") +
      b("up", "Move up", "up", !i) + b("down", "Move down", "down", i === all.length - 1) + b("remove", "Remove", "close") + "</li>";
  }
  function listHtml(list) {
    return list.length ? '<div class="sc-q-h"><h2>Playing next</h2><button type="button" class="sc-p-s" data-q="clear">Clear</button></div><ol class="sc-q-l">' + list.map(row).join("") + "</ol>"
      : '<div class="sc-q-h"><h2>Playing next</h2></div><p class="sc-q-0">Nothing yet. Use “Play next” or “Add to queue” on a record or a track.</p>';
  }

  function bind(el, find) {
    el.addEventListener("click", function (ev) {                 // capture: the row or tile around the button must not play or select
      var b = ev.target.closest && ev.target.closest("[data-qnext],[data-qadd]"); if (!b) return;
      var first = b.hasAttribute("data-qnext"), at = b.getAttribute(first ? "data-qnext" : "data-qadd"), i = at.indexOf("|"), P = root.SoundShell.player(), r = find(at.slice(0, i));
      if (!P || !r) return;                                      // not one of this page's: perhaps the player's own
      ev.preventDefault(); ev.stopPropagation(); P.enqueue(r, at.slice(i + 1), first);
    }, true);
  }

  var api = { videoFor: videoFor, onBandcamp: onBandcamp, plan: plan, add: add, remove: remove, move: move, split: split, save: save, load: load, name: name, listHtml: listHtml, buttons: buttons, bind: bind };
  if (typeof module !== "undefined" && module.exports) module.exports = api; else root.SoundQueue = api;
})(typeof window !== "undefined" ? window : globalThis);
