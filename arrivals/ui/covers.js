/* Covers for a list of records: a wall of square covers, and "flick" (flipping through a crate). No framework, no build step.
   In the browser it defines window.SoundCovers; in Node it is require()d (the pure parts are tested).
     SoundCovers.wall(list, opts)       -> HTML for a wall of covers (call SoundCovers.bind(root, opts) once on a parent to make it work)
     SoundCovers.flick(el, list, opts)  -> flipping through the crate inside el; returns {go(i), at(), destroy()}
   A record is {id, artist, title, lo, hi, with_bpm, cube, ...} (the Collection items). opts:
     cover(r)    -> picture address or ""      sub(r) -> the quiet line under a cover (default: BPM range · crate)
     pick(id)    -> called when a record is played (click on a tile, Enter / Play / front cover in flick)
     tick(id, on)-> bind(): the tick box was changed (optional: a page may also listen to [data-pick] itself)
     ticked(id)  -> is it ticked?               readonly -> no tick boxes        playing -> key of the playing record (string)
     one         -> wall as one scrolling row   at -> flick: id to start at      onturn(id) -> flick moved       cap -> flick cap (400)
   Markup contract: a tile is ONE button [data-play=id] (plays); the tick box is a separate input [data-pick=id] next to it.
   Every playable element carries data-rid=id, so mark(root, key) can put aria-current="true" on the playing one. */
(function (root) {
  "use strict";
  var ESC = {"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"};
  function esc(s) { return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) { return ESC[c]; }); }
  function src(u) { u = String(u || ""); return /^\/(?!\/)|^https?:\/\//.test(u) ? u : ""; }     // a picture is /path or http(s); never javascript: or data:
  function bpmText(r) {
    if (r.lo == null || r.hi == null || !(r.with_bpm > 0 || r.with_bpm == null)) return "";
    var a = Math.round(r.lo), b = Math.round(r.hi); return a === b ? String(a) : a + "–" + b;
  }
  function defSub(r) { return [bpmText(r), r.cube].filter(Boolean).join(" · "); }

  /* ---------- to-do filters ---------- */
  var NEED = {
    bpm: function (r) { return !bpmText(r); },
    label: function (r) { return r.store !== "stored"; },
    crate: function (r) { return !r.cube; }
  };
  function byNeed(list, key) { return NEED[key] ? list.filter(NEED[key]) : list; }
  function needCount(list) { return {bpm: byNeed(list, "bpm").length, label: byNeed(list, "label").length, crate: byNeed(list, "crate").length}; }
  function hasCrates(list) { return list.some(function (r) { return !!r.cube; }); }      // none has a crate: the shelves are not set up, "No crate" means nothing

  /* ---------- the wall ---------- */
  function qb(r) { return root.SoundQueue ? root.SoundQueue.buttons(r.id, "", r.artist + ", " + r.title) : ""; }     // "Play next" and "Add to queue" (queue.js)
  function tile(r, o) {
    var id = esc(r.id), name = esc(r.artist) + ", " + esc(r.title), u = src(o.cover ? o.cover(r) : ""), sub = (o.sub || defSub)(r);
    var on = o.ticked && o.ticked(r.id), play = o.playing != null && String(o.playing) === String(r.id);
    return '<div class="cv-t' + (on ? " on" : "") + '"><button type="button" class="cv-play" data-play="' + id + '" data-rid="' + id + '"' + (play ? ' aria-current="true"' : "") + ' aria-label="Play ' + name + '">' +
      '<span class="cv-img"><span class="cv-ph" aria-hidden="true">' + esc(r.artist) + "</span>" +
      (u ? '<img class="cv-i" src="' + esc(u) + '" alt="" width="132" height="132" loading="lazy" decoding="async">' : "") + "</span>" +
      '<span class="cv-a">' + esc(r.artist) + '</span><span class="cv-n">' + esc(r.title) + '</span><span class="cv-m">' + esc(sub) + "</span></button>" +
      (o.readonly ? "" : '<label class="cv-tickl" title="Add to the print queue (labels)"><input class="cb cv-tick" type="checkbox" data-pick="' + id + '"' + (on ? " checked" : "") + ' aria-label="Select ' + name + '"></label>') + qb(r) + "</div>";
  }
  function wall(list, o) { o = o || {}; return '<div class="cv-wall' + (o.one ? " cv-one" : "") + '">' + list.map(function (r) { return tile(r, o); }).join("") + "</div>"; }

  function mark(rootEl, key) {            // the playing record: aria-current="true" on everything that stands for it
    var els = rootEl.querySelectorAll("[data-rid]"); key = key == null ? "" : String(key);
    for (var i = 0; i < els.length; i++) { if (key && els[i].dataset.rid === key) els[i].setAttribute("aria-current", "true"); else els[i].removeAttribute("aria-current"); }
  }

  /* ---------- flick ---------- */
  var BACK = 2, AHEAD = 10;               // covers drawn: two behind the front (leaving), ten after it
  function windowIdx(n, cur, back, ahead) {
    var a = Math.max(0, cur - (back == null ? BACK : back)), b = Math.min(n - 1, cur + (ahead == null ? AHEAD : ahead)), out = [];
    for (var i = a; i <= b; i++) out.push(i);
    return out;
  }
  function slideStyle(o) {                // o: place relative to the front (0 = front, 1.. = behind, <0 = flicked past)
    if (o < 0) return {transform: "translateY(46%) rotateX(-72deg)", opacity: 0, filter: ""};
    return {transform: "translateY(" + (-o * 26 + o * o * 1.2).toFixed(2) + "px) scale(" + +(1 - o * 0.045).toFixed(3) + ")", opacity: 1,
      filter: o > 0 ? "brightness(" + (1 - Math.min(0.55, o * 0.09)).toFixed(2) + ")" : ""};
  }
  function css(st) { return "transform:" + st.transform + ";opacity:" + st.opacity + (st.filter ? ";filter:" + st.filter : "") + ";z-index:" + (st.z || 1); }
  function slide(r, i, cur, o) {
    var d = i - cur, st = slideStyle(d), u = src(o.cover ? o.cover(r) : ""); st.z = 50 - d;
    return '<div class="fk-s" data-id="' + esc(r.id) + '" data-i="' + i + '" style="' + css(st) + '"><span class="cv-ph" aria-hidden="true">' + esc(r.artist) + "</span>" +
      (u ? '<img class="cv-i" src="' + esc(u) + '" alt="" decoding="async">' : "") + "</div>";
  }
  function stackHtml(list, cur, o) { return windowIdx(list.length, cur).map(function (i) { return slide(list[i], i, cur, o || {}); }).join(""); }
  function capList(list, cap) { cap = cap || 400; return {list: list.slice(0, cap), more: Math.max(0, list.length - cap)}; }
  function flickNote(total, cap) { cap = cap || 400; return total > cap ? "Flicking through the first " + cap + " of " + total + ". Search or filter to narrow it." : ""; }
  function step(n, cur, d) { return n ? Math.max(0, Math.min(n - 1, cur + d)) : 0; }

  var active = null, wired = false;
  function wireOnce() {                   // one set of page-wide listeners for whichever flick is on the page
    if (wired || typeof document === "undefined") return; wired = true;
    document.addEventListener("keydown", function (e) {
      if (!active) return; if (!active.el.isConnected) { active = null; return; }
      var t = e.target, tag = t && t.tagName; if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || (t && t.isContentEditable) || e.metaKey || e.ctrlKey || e.altKey) return;
      var d = {ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1}[e.key];
      if (d) { e.preventDefault(); active.go(active.at() + d); return; }
      if (e.key === "Home") { e.preventDefault(); active.go(0); } else if (e.key === "End") { e.preventDefault(); active.go(1e9); }
      else if (e.key === "Enter" && tag !== "BUTTON" && tag !== "A" && tag !== "SUMMARY") { e.preventDefault(); active.play(); }
    });
    window.addEventListener("soundplayer", function () { if (active && active.el.isConnected) active.paint(); });
  }
  function bindErrors(el) { el.addEventListener("error", function (e) { if (e.target && e.target.classList && e.target.classList.contains("cv-i")) e.target.classList.add("no"); }, true); }

  function flick(el, list, o) {
    o = o || {}; wireOnce();
    var cap = capList(list, o.cap), L = cap.list, cur = Math.max(0, L.findIndex(function (r) { return r.id === o.at; })), lastX = null, swiped = 0, wheelT = 0;
    var playing = function () { return o.playing ? String(o.playing() || "") : ""; };
    if (!L.length) { el.innerHTML = ""; return {go: function () {}, at: function () { return 0; }, destroy: function () {}}; }
    el.innerHTML = '<div class="fk" role="group" aria-label="Flick through the records"><div class="fk-main"><div class="fk-stack" aria-hidden="true">' + stackHtml(L, cur, o) + '</div>' +
      '<div class="fk-ctl"><button type="button" class="fk-b" data-fk="-1" aria-label="Previous record">‹</button><span class="fk-pos num" role="status"></span><button type="button" class="fk-b" data-fk="1" aria-label="Next record">›</button></div>' +
      '<div class="fk-card"></div></div><ol class="fk-idx" aria-label="Records">' + L.map(function (r, i) {
        return '<li><button type="button" class="fk-ix" data-fki="' + i + '" data-rid="' + esc(r.id) + '"><b>' + esc(r.artist) + '</b><span>' + esc(r.title) + "</span></button></li>"; }).join("") + "</ol></div>" +
      (cap.more ? '<p class="fk-note muted">' + esc(flickNote(list.length, o.cap)) + "</p>" : "");
    var stack = el.querySelector(".fk-stack"), pos = el.querySelector(".fk-pos"), card = el.querySelector(".fk-card"), idx = el.querySelector(".fk-idx"), ixs = idx.querySelectorAll(".fk-ix");
    var inst = {el: el, at: function () { return cur; }};
    inst.paint = function () {
      var r = L[cur], on = playing() === String(r.id), tk = o.ticked && o.ticked(r.id);
      card.innerHTML = "<h2>" + esc(r.artist) + "</h2><p>" + esc(r.title) + '</p><p class="muted">' + esc((o.sub || defSub)(r)) + '</p><div class="fk-act"><button type="button" class="btn primary" data-fkplay aria-pressed="' + on + '">' + (on ? "Playing" : "Play") + "</button>" +
        (o.readonly ? "" : '<label class="fk-tk"><input class="cb" type="checkbox" data-pick="' + esc(r.id) + '"' + (tk ? " checked" : "") + "> Add to print queue</label>") + qb(r) + "</div>";
      mark(el, playing());
    };
    inst.go = function (i) {
      i = step(L.length, 0, i); cur = i;
      var want = windowIdx(L.length, cur), have = {};
      Array.prototype.slice.call(stack.children).forEach(function (s) { var k = +s.dataset.i; if (want.indexOf(k) < 0) s.remove(); else have[k] = s; });
      want.forEach(function (k) { if (!have[k]) { stack.insertAdjacentHTML("beforeend", slide(L[k], k, cur, o)); have[k] = stack.lastElementChild; } });
      want.forEach(function (k) { var st = slideStyle(k - cur); st.z = 50 - (k - cur); have[k].style.cssText = css(st); });
      pos.textContent = (cur + 1) + " of " + L.length;
      for (var j = 0; j < ixs.length; j++) ixs[j].classList.toggle("front", j === cur);
      var b = ixs[cur], y = b.offsetTop - idx.offsetTop; if (y < idx.scrollTop || y > idx.scrollTop + idx.clientHeight - 60) idx.scrollTop = Math.max(0, y - 90);
      inst.paint(); if (o.onturn) o.onturn(L[cur].id);
    };
    inst.play = function () { if (o.pick) o.pick(L[cur].id); };
    inst.destroy = function () { if (active === inst) active = null; };
    el.addEventListener("click", function (e) {
      var t = e.target.closest ? e.target.closest("[data-fk],[data-fki],[data-fkplay],.fk-stack") : null; if (!t) return;
      if (t.hasAttribute("data-fk")) inst.go(cur + +t.dataset.fk);
      else if (t.hasAttribute("data-fki")) inst.go(+t.dataset.fki);
      else if (t.hasAttribute("data-fkplay")) inst.play();
      else if (Date.now() - swiped > 400) inst.play();       // the front cover (not the end of a swipe)
    });
    stack.addEventListener("wheel", function (e) { e.preventDefault(); var n = Date.now(); if (n - wheelT < 110) return; wheelT = n; inst.go(cur + ((e.deltaY || e.deltaX) > 0 ? 1 : -1)); }, {passive: false});
    stack.addEventListener("pointerdown", function (e) { lastX = e.clientX; });
    stack.addEventListener("pointerup", function (e) { if (lastX == null) return; var d = e.clientX - lastX; lastX = null; if (Math.abs(d) > 40) { swiped = Date.now(); inst.go(cur + (d < 0 ? 1 : -1)); } });
    bindErrors(el); active = inst; inst.go(cur);
    return inst;
  }

  /* ---------- a wall on a page: clicks ---------- */
  function bind(rootEl, o) {
    o = o || {}; bindErrors(rootEl);
    rootEl.addEventListener("click", function (e) {
      var t = e.target.closest ? e.target.closest("[data-play]") : null;
      if (t && rootEl.contains(t) && o.pick) o.pick(t.dataset.play);
    });
    rootEl.addEventListener("change", function (e) { var t = e.target; if (t && t.matches && t.matches("[data-pick]") && o.tick) o.tick(t.dataset.pick, t.checked); });
  }

  var api = {esc: esc, wall: wall, tile: tile, bind: bind, mark: mark, flick: flick, stackHtml: stackHtml, windowIdx: windowIdx, slideStyle: slideStyle,
    capList: capList, flickNote: flickNote, step: step, byNeed: byNeed, needCount: needCount, hasCrates: hasCrates, NEED: NEED};
  if (typeof module !== "undefined" && module.exports) module.exports = api; else root.SoundCovers = api;
})(typeof window !== "undefined" ? window : globalThis);
