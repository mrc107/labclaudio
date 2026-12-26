// The One desk layout (layouts.css, chosen in shell.js): the shelves and what is left to do under the tabs, and the open record on the right.
// It runs in the outermost page only, so it stays while pages change and music plays. Pure part (around, railHtml, recordHtml) is node-tested.
(function (root) {
  "use strict";
  var Q = root.SoundQueue || (typeof require !== "undefined" ? require("./queue.js") : null);
  function esc(s) { return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]; }); }
  function list(v) { return (Array.isArray(v) ? v : String(v || "").split(/;\s*/)).filter(Boolean).join(", "); }
  function bpm(t) { var n = parseFloat(t.bpm); return n > 0 ? String(Math.round(n * 10) / 10) : ""; }
  /** Where a record stands: {i, n, before, after}, or null when it is in no crate. */
  function around(d, id) {
    var c = d.cubes.filter(function (x) { return x.ids.indexOf(id) >= 0; })[0]; if (!c) return null; var i = c.ids.indexOf(id);
    return { i: i + 1, n: c.ids.length, before: d.releases[c.ids[i - 1]] || null, after: d.releases[c.ids[i + 1]] || null };
  }
  function railHtml(d, shared) {
    var l = Object.values(d.releases), n = function (f) { return l.filter(f).length; }, units = [];
    d.cubes.forEach(function (c) { if (units.indexOf(c.unit) < 0) units.push(c.unit); });
    var todo = shared ? [] : [["bpm", "BPM missing", n(function (r) { return r.tracks.some(bpm) && !r.tracks.every(bpm); })], ["nobpm", "No BPM at all", n(function (r) { return !r.tracks.some(bpm); })], ["crate", "No crate", d.cubes.length ? n(function (r) { return !r.cube; }) : 0]].filter(function (x) { return x[2]; });
    return (todo.length ? "<h2>To do</h2><ul>" + todo.map(function (x) { return '<li><a href="/shelves?view=list&amp;todo=' + x[0] + '"><span>' + x[1] + "</span><b>" + x[2] + "</b></a></li>"; }).join("") + "</ul>" : "") +
      (units.length ? "<h2>Shelves</h2>" + units.map(function (u) {
        var cs = d.cubes.filter(function (c) { return c.unit === u; }).sort(function (a, b) { return a.row - b.row || a.col - b.col; });
        return '<div class="sc-mini" role="group" aria-label="Shelf ' + esc(u) + '" style="--n:' + Math.max.apply(null, cs.map(function (c) { return +c.col || 1; })) + '">' + cs.map(function (c) { return '<a href="/shelves?cube=' + encodeURIComponent(c.code) + '" data-crate="' + esc(c.code) + '" style="grid-area:' + (+c.row || 1) + "/" + (+c.col || 1) + '" title="' + esc(c.code + (c.sections.length ? ": " + c.sections.map(function (s) { return s.name; }).join(", ") : "")) + '">' + esc(c.code) + "</a>"; }).join("") + "</div>";
      }).join("") + '<p class="sc-mini-t">Lit: where the open record stands.</p>' : "");
  }
  function neighbour(r, t) { return r ? '<button type="button" data-open="' + esc(r.id) + '"><small>' + t + "</small><b>" + esc(r.artist) + "</b><span>" + esc(r.release) + "</span></button>" : '<p><small>' + t + "</small>" + (t === "Left of it" ? "Start" : "End") + " of the crate</p>"; }
  /** pos: the track that was asked for, "" for the whole record. */
  function recordHtml(d, id, cover, shared) {
    var r = d && d.releases[id]; if (!r) return '<p class="sc-rec-0">' + (d && id ? "Nothing is known yet about the tracks or the place of this record." : "Click a record: its tracks and its place on the shelves appear here.") + "</p>";
    var w = around(d, id), more = [r.label, r.catno, r.year, r.country].filter(Boolean).map(esc).join(" · "), st = list(r.styles);
    return '<div class="sc-rec-h">' + (cover ? '<img src="' + esc(cover) + '" alt="">' : "") + "<h2>" + esc(r.artist) + "</h2><p>" + esc(r.release) + '</p><p class="sc-rec-m">' + more + "</p>" + (st ? '<p class="sc-rec-m">' + esc(st) + "</p>" : "") + "</div>" +
      '<div class="sc-rec-b">' + Q.buttons(r.id, "", r.artist + ", " + r.release) + (shared ? "" : '<a href="/collection?edit=' + encodeURIComponent(r.id) + '">Edit the BPMs</a>') + '<a href="https://www.discogs.com/release/' + encodeURIComponent(r.id) + '" target="_blank" rel="noopener">Discogs</a></div>' +
      (r.tracks.length ? "<h3>Tracks</h3><ol>" + r.tracks.map(function (t) { var b = bpm(t); return '<li><button type="button" data-open="' + esc(r.id) + '" data-pos="' + esc(t.pos) + '"><small>' + esc(t.pos) + "</small><span>" + esc(t.track) + "</span></button>" + (b ? '<a href="/shelves?next=' + encodeURIComponent(r.id + "|" + t.pos) + '" title="What mixes with it, on the Tempo map">' + b + "</a>" : "") + (t.pos ? Q.buttons(r.id, t.pos, t.track) : "") + "</li>"; }).join("") + "</ol>" : "") +
      (w ? '<h3><a href="/shelves?cube=' + encodeURIComponent(r.cube) + "&amp;sel=" + encodeURIComponent(r.id) + '">Crate ' + esc(r.cube) + "</a></h3><p>Number " + w.i + " of " + w.n + ', between</p><div class="sc-rec-n">' + neighbour(w.before, "Left of it") + neighbour(w.after, "Right of it") + "</div>" : d.cubes.length ? "<h3>No crate</h3><p>It has no place on the shelves yet.</p>" : "");
  }
  var pure = { around: around, railHtml: railHtml, recordHtml: recordHtml };
  if (typeof module !== "undefined" && module.exports) { module.exports = pure; return; }

  var doc = document, rail = null, rec = null, data = null, open = "", playing = "", shared = function () { return doc.body.classList.contains("shared"); };
  function load() { return fetch("/shelves/data").then(function (r) { if (!r.ok) throw new Error("no answer"); return r.json(); }).then(function (d) { data = d; draw(); }, function () { if (rail && !data) rail.innerHTML = ""; }); }
  function record(id) { var r = data && data.releases[id]; return r ? root.SoundPlayer.fromRelease(r) : null; }
  function draw() {
    if (!rail) return; if (data) rail.innerHTML = railHtml(data, shared()); var r = data && data.releases[open], x = record(open);
    rec.innerHTML = recordHtml(data, open, x ? x.cover : "", shared()); rec.scrollTop = 0; mark(r); hideDupes();
  }
  function mark(r) { Array.prototype.forEach.call(rail.querySelectorAll("[data-crate]"), function (a) { if (r && a.dataset.crate === r.cube) a.setAttribute("aria-current", "true"); else a.removeAttribute("aria-current"); }); }
  function changed(e) {
    if (!rail || e.detail.type !== "change") return; var k = String(e.detail.key || ""); playing = k; hideDupes();
    if (k === open || !/^\d+$/.test(k)) return;                                   // records only: the clips of a new release have other keys
    open = k; draw(); if (data && !data.releases[k]) load();
  }
  /** The player hides its own track list only while this column shows the tracks of the record that plays. */
  function hideDupes() { doc.documentElement.toggleAttribute("data-rec-plays", !!(rec && open && open === playing && data && data.releases[open])); }
  function click(e) {
    var b = e.target.closest("[data-open]"), r = b && record(b.dataset.open); if (!r) return;
    var pos = b.dataset.pos || ""; root.SoundPlayer.open(r, pos); var again = pos && rec.querySelector('[data-open][data-pos="' + CSS.escape(pos) + '"]'); if (!doc.activeElement || doc.activeElement === doc.body) (again || rec).focus({ preventScroll: true });
  }
  function on() {
    var nav = doc.querySelector("body > .sc-nav"); if (rail || !nav || !root.SoundPlayer) return;
    rail = doc.createElement("div"); rail.className = "sc-rail"; nav.appendChild(rail);
    rec = doc.createElement("aside"); rec.className = "sc-rec"; rec.tabIndex = -1; rec.setAttribute("aria-label", "The open record"); doc.body.appendChild(rec);
    Q.bind(rec, record); rec.addEventListener("click", click);
    ["keydown", "keyup", "keypress"].forEach(function (k) { rec.addEventListener(k, function (e) { e.stopPropagation(); }); });     // no key pressed here may reach the page: O orders records
    draw(); load();
  }
  function off() { if (!rail) return; rail.remove(); rec.remove(); rail = rec = null; hideDupes(); }
  root.addEventListener("soundplayer", changed);
  root.SoundDesk = { on: on, off: off, refresh: load };
})(typeof window !== "undefined" ? window : globalThis);
