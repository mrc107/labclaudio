/* soundClaudio player: ONE bar at the bottom, the same on every page, and the music goes on when you change page.
     <script src="/ui/player.js"></script>   right after shell.js
   How it survives a page change: the page that is open when you press play stays open underneath (the host). Other pages then
   open in a frame above it, between the navigation bar and the player. Nothing playing = ordinary page loads, no frame.
   Pages reach it with SoundShell.player() (it is the same player from inside the frame):
     open({key, title, sub, meta, cover, href, clips, tracks})   a record. clips: an address that answers {bandcamp, videos, found}, or that object.
                                                                  The same key again reloads nothing.
     embed({key, title, sub, cover, href, src, url, ntracks})     a card of New releases with somebody else's player
     clips({key, title, sub, cover, href, src, tracks: [{title, mp3}]}, i)   sound files: play, seek, pitch, key lock
     page: document, in clips and embed, is the page that hears about "ended" and "error"
     toggle() prev() next() seekBy(s) pitchBy(p) pitch(p) dim({min, max} | null) close() current() state()
   The page gets the window event "soundplayer": detail.type = change | play | pause | ended | error | user | close, detail.key, detail.index.
   Bandcamp and YouTube play only inside their own little windows: seek and pitch work for sound files only. */
(function (root) {
  "use strict";
  var FILE = /\.(?!html?$)[a-z0-9]{1,5}$/i;
  function esc(s) { return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]; }); }
  function web(u) { return /^(https?:\/\/|\/(?!\/))/i.test(String(u || "")) ? String(u) : ""; }
  function time(s) { s = Math.floor(s || 0); return isFinite(s) ? Math.floor(s / 60) + ":" + String(s % 60).padStart(2, "0") : "0:00"; }
  function pct(v) { return (v > 0 ? "+" : v < 0 ? "−" : "±") + Math.abs(v).toFixed(1) + "%"; }

  /* The address a click should open above the music, or "" to leave the click alone (another site, a file, a new tab, a jump on this page). */
  var KEYS = ["keydown", "keyup", "keypress"];
  function inside(href, target, here) {
    var u, h; try { h = new URL(here); u = new URL(href, h); } catch (e) { return ""; }
    if ((target && target !== "_self") || u.origin !== h.origin || !/^https?:$/.test(u.protocol) || FILE.test(u.pathname)) return "";
    if (u.pathname === h.pathname && u.search === h.search && u.hash) return "";
    return u.pathname + u.search + u.hash;
  }
  /* Opening a record means play: YouTube and SoundCloud can start by themselves, Bandcamp always waits for its own button. */
  function play(u) { return /youtube/.test(u) ? u + (u.indexOf("?") < 0 ? "?" : "&") + "autoplay=1" : /soundcloud/.test(u) ? u.replace("auto_play=false", "auto_play=true") : u; }
  /* What to show for a record once its clips are known: Bandcamp first, then YouTube, else nothing. */
  function pick(c, vid) {
    c = c || {}; var v = c.videos || [];
    if (/^https:\/\/bandcamp\.com\/EmbeddedPlayer\//.test(c.bandcamp || "")) return { kind: "bandcamp", src: "Bandcamp", url: c.bandcamp };
    if (v.length) { var id = vid || v[0].id; return { kind: "youtube", src: c.found ? "YouTube, found by search" : "YouTube", vid: id, url: play("https://www.youtube-nocookie.com/embed/" + encodeURIComponent(id)) }; }
    return { kind: "none", src: "No clips", url: "" };
  }
  /* id: the Discogs id of a record; its tracks with a BPM get a link to What next? (Shelves) */
  function trackRows(tracks, id) {
    return (Array.isArray(tracks) ? tracks : []).map(function (t) {
      return '<li data-bpm="' + esc(parseFloat(t.bpm) || "") + '"><span class="sc-p-pos">' + esc(t.pos) + '</span><span class="sc-p-t">' + esc(t.title) + '</span><b>' + esc(parseFloat(t.bpm) ? Math.round(parseFloat(t.bpm) * 10) / 10 : "") + "</b>" +
        (/^[0-9]+$/.test(id || "") && parseFloat(t.bpm) && t.pos ? '<a class="sc-p-next" href="/shelves?next=' + id + encodeURIComponent("|" + t.pos) + '" title="What can I play after ' + esc(t.title) + '?">What next?</a>' : "") + "</li>";
    }).join("");
  }
  var ICO = { prev: "M6 5v14M19 5l-10 7 10 7z", play: "M7 4l13 8-13 8z", pause: "M8 5v14M16 5v14", next: "M18 5v14M5 5l10 7-10 7z", close: "M6 6l12 12M18 6L6 18", less: "M6 9l6 6 6-6", more: "M6 15l6-6 6 6" };
  function ico(n) { return '<svg width="18" height="18" viewBox="0 0 24 24" fill="' + (/play|prev|next/.test(n) ? "currentColor" : "none") + '" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false"><path d="' + ICO[n] + '"/></svg>'; }
  function who(r, src) {
    return (web(r.cover) ? '<img class="sc-p-cover" alt="" src="' + esc(web(r.cover)) + '">' : "") + '<div class="sc-p-who"><b title="' + esc(r.title) + '">' + esc(r.title) + "</b><span>" + esc(r.sub) + "</span>" +
      (r.meta ? "<small>" + esc(r.meta) + "</small>" : "") + '<small>' + (src === r.hrefText ? "" : '<i class="sc-p-src">' + esc(src) + "</i>") + (web(r.href) ? ' <a href="' + esc(web(r.href)) + '" target="_blank" rel="noopener">' + esc(r.hrefText || "Discogs") + " ↗</a>" : "") + "</small></div>";
  }
  var BUTTONS = '<div class="sc-p-end"><button type="button" class="sc-p-b sc-p-size" data-sp="size"></button><button type="button" class="sc-p-b" data-sp="close" aria-label="Close the player" title="Close the player">' + ico("close") + "</button></div>";
  function recordHtml(r, p, videos) {
    var frame = p.url ? '<div class="sc-p-media sc-p-' + p.kind + '"><iframe title="' + esc(p.src) + ' player" src="' + esc(p.url) + '" allow="autoplay; encrypted-media" allowfullscreen></iframe></div>'
      : '<p class="sc-p-none">' + esc(p.kind === "wait" ? "Looking for a player…" : "No Bandcamp album or video found for this record.") + "</p>";
    var vids = p.kind === "youtube" && videos && videos.length > 1 ? '<div class="sc-p-vids">' + videos.map(function (v) { return '<button type="button" data-sp="vid" data-vid="' + esc(v.id) + '" aria-pressed="' + (v.id === p.vid) + '">' + esc(v.title || "Video") + "</button>"; }).join("") + "</div>" : "";
    var list = trackRows(r.tracks, r.key);
    return who(r, p.src) + frame + vids + (list ? '<ul class="sc-p-tracks" aria-label="Tracks">' + list + "</ul>" : "") + BUTTONS;
  }
  function clipsHtml(r) {
    return who(r, r.src) + '<div class="sc-p-deck"><div class="sc-p-keys"><button type="button" class="sc-p-b" data-sp="prev" aria-label="Previous track">' + ico("prev") + '</button><button type="button" class="sc-p-b sc-p-play" data-sp="toggle" aria-label="Play">' + ico("play") +
      '</button><button type="button" class="sc-p-b" data-sp="next" aria-label="Next track">' + ico("next") + '</button></div><div class="sc-p-line"><div class="sc-p-now" aria-live="polite"></div><div class="sc-p-scrub"><span class="sc-p-cur">0:00</span><input type="range" class="sc-p-seek" min="0" max="1000" value="0" aria-label="Seek"><span class="sc-p-dur">0:00</span></div></div></div>' +
      '<div class="sc-p-pitch"><label>Pitch <input type="range" class="sc-p-fader" min="-8" max="8" step="0.1" value="0"></label><output class="sc-p-pv">±0.0%</output><button type="button" class="sc-p-s" data-sp="reset">Reset</button><button type="button" class="sc-p-s" data-sp="wide" aria-pressed="false" title="Pitch range of 16 percent">±16</button><button type="button" class="sc-p-s" data-sp="lock" aria-pressed="false" title="Keep the key when the speed changes">Key lock</button></div>' + BUTTONS;
  }

  var pure = { inside: inside, pick: pick, trackRows: trackRows, recordHtml: recordHtml, clipsHtml: clipsHtml, time: time, pct: pct };
  if (typeof module !== "undefined" && module.exports) { module.exports = pure; return; }
  if (root.SoundShell && root.SoundShell.framed) return;            // inside the frame: the player of the page around it is the one

  var doc = document, html = doc.documentElement, bar = null, frame = null, cur = null, ask = 0, small = true, seen = null, shelf = null;
  var au = null, q = [], qi = -1, speed = 0, wide = false, lock = false, only = null;
  function $(s) { return bar && bar.querySelector(s); }
  // "ended" and "error" ask for a next step: only the page that started the music gets them (its document, if it is still there).
  function tell(type) {
    var d = { type: type, key: cur ? cur.key : "", index: qi }, mine = /^(ended|error)$/.test(type) && cur && cur.page;
    [root, frame && frame.contentWindow].forEach(function (w) { try { if (w && (!mine || w.document === mine)) w.dispatchEvent(new w.CustomEvent("soundplayer", { detail: d })); } catch (e) { /* the page in the frame is being replaced */ } });
  }
  function measure() { html.style.setProperty("--sc-player-h", bar && !bar.hidden ? bar.offsetHeight + "px" : "0px"); }
  function make() {
    if (bar) return;
    bar = doc.createElement("section"); bar.className = "sc-player"; bar.setAttribute("aria-label", "Player"); bar.hidden = true;
    doc.body.appendChild(bar);
    bar.addEventListener("click", click); bar.addEventListener("input", input);
    KEYS.forEach(function (k) { bar.addEventListener(k, function (e) { if (frame) e.stopPropagation(); }); });     // its own buttons work, the page asleep below hears nothing
    bar.addEventListener("error", function (e) { if (e.target.className === "sc-p-cover") e.target.remove(); }, true);
    if (root.ResizeObserver) new ResizeObserver(measure).observe(bar);
  }
  function show(content, kind) {
    make(); bar.innerHTML = content; bar.dataset.kind = kind; bar.hidden = false; html.classList.add("sc-playing"); size(small); dim(only); measure();
  }
  function size(s) {
    small = !!s; if (!bar) return; bar.classList.toggle("sc-p-small", small);
    var b = $(".sc-p-size"); if (b) { b.innerHTML = ico(small ? "more" : "less"); b.title = small ? "Show the tracks" : "Make the player smaller"; b.setAttribute("aria-label", b.title); }
  }
  function stopClips() { q = []; qi = -1; if (au) { au.pause(); au.removeAttribute("src"); au.load(); } }

  function open(r) {
    if (cur && cur.key === r.key && cur.how === "record") return;
    stopClips(); cur = Object.assign({ how: "record" }, r); var n = ++ask;
    function draw(c, vid) { cur.got = c; var p = pick(c, vid); show(recordHtml(r, p, c && c.videos), p.kind); tall(p.kind, r.tracks); }
    if (typeof r.clips !== "string") draw(r.clips);
    else { show(recordHtml(r, { kind: "wait", src: "Looking…" }), "wait"); 
      var clipsOf = fetch(r.clips).then(function (x) { return x.json(); }).catch(function () { return {}; });
      Promise.all([clipsOf, Array.isArray(r.tracks) ? r.tracks : tracksOf(r.key)]).then(function (a) { if (n !== ask) return; cur.tracks = a[1]; r = Object.assign({}, r, { tracks: a[1] }); draw(a[0]); }); }
    tell("change");
  }
  function tall(kind, tracks) { var m = $(".sc-p-media"); if (m && kind === "bandcamp") m.style.setProperty("--sc-p-tall", root.SoundShell.bandcampHeight(Array.isArray(tracks) ? tracks.length : tracks) + "px"); }
  function embed(r) {
    if (cur && cur.key === r.key && cur.url === r.url) return;
    stopClips(); ask++; cur = Object.assign({ how: "embed" }, r);
    var kind = /bandcamp/i.test(r.url) ? "bandcamp" : /soundcloud/i.test(r.url) ? "soundcloud" : "youtube";
    show(recordHtml(r, { kind: kind, src: r.src, url: web(play(r.url)) }), kind); tall(kind, r.ntracks); tell("change");
  }

  /* ---- sound files ---- */
  function audio() {
    if (au) return au;
    au = doc.createElement("audio"); au.preload = "none"; doc.body.appendChild(au);
    au.onplay = au.onpause = function () { var b = $(".sc-p-play"), on = !au.paused; if (b) { b.innerHTML = ico(on ? "pause" : "play"); b.setAttribute("aria-label", on ? "Pause" : "Play"); } if (au.getAttribute("src")) tell(on ? "play" : "pause"); };
    au.ontimeupdate = function () { if (!$(".sc-p-cur")) return; $(".sc-p-cur").textContent = time(au.currentTime); $(".sc-p-dur").textContent = time(au.duration); if (au.duration) $(".sc-p-seek").value = au.currentTime / au.duration * 1000; };
    au.onended = function () { if (qi < q.length - 1) { qi++; start(); } else tell("ended"); };
    au.onerror = function () { if (!au.getAttribute("src")) return; au.removeAttribute("src"); au.load(); note("This clip could not be loaded."); tell("error"); };   // Play must not replay the broken clip
    return au;
  }
  function note(t) { var n = $(".sc-p-now"); if (n) { n.textContent = t; n.title = t; } }
  function clips(r, i) {
    ask++; var same = cur && cur.how === "clips" && cur.key === r.key && cur.src === r.src;
    cur = Object.assign({ how: "clips" }, r); q = r.tracks || []; qi = i || 0;
    if (!same) { show(clipsHtml(r), "clips"); fader(); }
    start();
  }
  function start() {
    var t = q[qi]; if (!t) return; var a = audio();
    a.src = t.mp3; tune(); a.play().catch(function () {});
    note((t.title || "Track " + (qi + 1)) + " · " + (qi + 1) + " of " + q.length); tell("change");
  }
  function tune() { if (!au) return; au.playbackRate = 1 + speed / 100; au.preservesPitch = au.mozPreservesPitch = au.webkitPreservesPitch = lock; }
  function fader() {
    var f = $(".sc-p-fader"); if (!f) return; var m = wide ? 16 : 8; f.min = -m; f.max = m; f.value = speed; $(".sc-p-pv").textContent = pct(speed);
    $('[data-sp="wide"]').setAttribute("aria-pressed", wide); $('[data-sp="lock"]').setAttribute("aria-pressed", lock);
  }
  function pitch(v) { var m = wide ? 16 : 8; speed = Math.max(-m, Math.min(m, Math.round(v * 10) / 10)) || 0; tune(); fader(); }
  function toggle() { if (!au || !au.getAttribute("src")) { if (q[qi]) start(); return; } if (au.paused) au.play().catch(function () {}); else au.pause(); }
  function step(d) { if (d < 0 && au && au.currentTime > 3 || !q[qi + d]) { if (d < 0 && au) au.currentTime = 0; return; } qi += d; start(); }
  function seekBy(s) { if (au && au.duration) au.currentTime = Math.max(0, au.currentTime + s); }

  function close() {
    if (!cur) return; tell("close"); stopClips(); ask++; cur = null; bar.innerHTML = ""; bar.hidden = true; html.classList.remove("sc-playing"); measure();
  }
  function dim(r) { only = r || null; if (bar) bar.querySelectorAll(".sc-p-tracks li").forEach(function (li) { var b = parseFloat(li.dataset.bpm); li.classList.toggle("sc-p-off", !!r && !(b >= r.min && b <= r.max)); }); }
  function click(e) {
    var b = e.target.closest("[data-sp]"); if (!b) return; var a = b.dataset.sp;
    if (/^(prev|next|toggle|close)$/.test(a)) tell("user");
    if (a === "close") close(); else if (a === "size") size(!small); else if (a === "toggle") toggle(); else if (a === "prev") step(-1); else if (a === "next") step(1);
    else if (a === "reset") pitch(0); else if (a === "wide") { wide = !wide; pitch(speed); } else if (a === "lock") { lock = !lock; tune(); fader(); }
    else if (a === "vid") { var p = pick(cur.got, b.dataset.vid); show(recordHtml(cur, p, cur.got.videos), p.kind); }
  }
  function input(e) { if (e.target.classList.contains("sc-p-fader")) pitch(+e.target.value); else if (e.target.classList.contains("sc-p-seek") && au && au.duration) au.currentTime = e.target.value / 1000 * au.duration; }

  /* ---- changing page while something plays ---- */
  function go(url, push) {
    root.dispatchEvent(new Event("soundgo"));                                       // the search results close
    if (!frame) {
      frame = doc.createElement("iframe"); frame.className = "sc-frame"; frame.title = "Page"; doc.body.insertBefore(frame, bar); html.classList.add("sc-framed");
    }
    if (push) history.pushState({ sc: 1 }, "", url);
    size(true); frame.contentWindow.location.replace(url);
  }
  function where(w) { return w.location.pathname + w.location.search + w.location.hash; }
  /* the page in the frame says where it is: the address, the title and the current tab follow */
  function arrived(w, section) {
    if (!frame || w !== frame.contentWindow) return;
    if (where(w) !== where(root)) history.replaceState({ sc: 1 }, "", where(w));
    if (w.document.title) doc.title = w.document.title;
    if (seen !== w.document) { seen = w.document; dim(null); root.SoundShell.query(w.location.search); }     // a new page: the last one's BPM filter and search are gone
    root.SoundShell.setCurrent(section, true);
  }
  function linkOf(e) { return e.button || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey ? null : e.target.closest && e.target.closest("a[href]"); }
  // No frame yet: after the page's own handlers, so a page that switches views by itself keeps doing so.
  root.addEventListener("click", function (e) {
    if (frame || !cur || e.defaultPrevented) return; var a = linkOf(e), to = a && !a.hasAttribute("download") && inside(a.getAttribute("href"), a.target, location.href);
    if (to) { e.preventDefault(); go(to, true); }
  });
  // With a frame: the page underneath is asleep. It must not see clicks on the tabs or any key (one of its shortcuts orders records).
  root.addEventListener("click", function (e) {
    if (!frame) return; var a = linkOf(e), to = a && inside(a.getAttribute("href"), a.target, location.href);
    if (to) { e.preventDefault(); e.stopImmediatePropagation(); go(to, true); }
  }, true);
  KEYS.forEach(function (k) {
    root.addEventListener(k, function (e) { if (frame && !(e.target.closest && e.target.closest(".sc-nav,.sc-player"))) e.stopImmediatePropagation(); }, true);
    doc.addEventListener("DOMContentLoaded", quiet); if (doc.readyState !== "loading") quiet();
    function quiet() { doc.querySelectorAll(".sc-nav").forEach(function (n) { n.addEventListener(k, function (e) { e.stopPropagation(); }); }); }          // a letter typed on a search result is not a shortcut of the page
  });
  root.addEventListener("popstate", function () { if (frame && where(frame.contentWindow) !== where(root)) frame.contentWindow.location.replace(where(root)); });

  /* the tracks of a record on the shelves, for a page that does not have them (Collection); read once */
  function tracksOf(id) {
    shelf = shelf || fetch("/shelves/data").then(function (x) { return x.json(); }).then(function (d) { return d.releases || {}; }).catch(function () { shelf = null; return {}; });
    return shelf.then(function (m) { return rows((m[id] || {}).tracks); });
  }
  function rows(t) { return (t || []).map(function (x) { return { pos: x.pos, title: x.track, bpm: x.bpm }; }); }
  /* a release as GET /shelves/data gives it */
  function record(r) {
    open({ key: r.id, title: r.artist, sub: r.release, meta: [r.label, r.catno, r.year, r.cube || "No crate yet"].filter(Boolean).join(" · "), cover: "cover" in r ? r.cover : "/shelves/art?id=" + r.id, href: "https://www.discogs.com/release/" + r.id,
      clips: "/shelves/clips?id=" + r.id, tracks: rows(r.tracks) });
  }

  root.SoundPlayer = { record: record, open: open, embed: embed, clips: clips, toggle: toggle, prev: function () { step(-1); }, next: function () { step(1); }, seekBy: seekBy, pitch: pitch, pitchBy: function (d) { pitch(speed + d); }, dim: dim, close: close,
    current: function () { return cur ? cur.key : ""; }, state: function () { return { key: cur ? cur.key : "", how: cur ? cur.how : "", index: qi, count: q.length, playing: !!(au && !au.paused && au.getAttribute("src")), framed: !!frame }; }, note: note, arrived: arrived, go: go };
})(typeof window !== "undefined" ? window : this);
