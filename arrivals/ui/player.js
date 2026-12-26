/* soundClaudio player: ONE bar at the bottom, the same on every page, and the music goes on when you change page.
     <script src="/ui/queue.js"></script><script src="/ui/player.js"></script>   right after shell.js
   How it survives a page change: the page that is open when you press play stays open underneath (the host). Other pages then
   open in a frame above it, between the navigation bar and the player. Nothing playing = ordinary page loads, no frame.
   Pages reach it with SoundShell.player() (it is the same player from inside the frame):
     open({key, title, sub, meta, cover, href, clips, tracks}, pos)   a record, from its track pos on. clips: an address that answers {bandcamp, videos, found}, or that object.
                                                                  The same key again reloads nothing.
     embed({key, title, sub, cover, href, src, url, ntracks})     a card of New releases with somebody else's player
     clips({key, title, sub, cover, href, src, tracks: [{title, mp3}]}, i)   sound files: play, seek, pitch, key lock
     enqueue(r, pos, first)                                       "Add to queue" (first: "Play next"). r as in open(); pos: one track of it, "" the whole record
     page: document, in clips and embed, is the page that hears about "ended" and "error"
     toggle() prev() next() seekBy(s) pitchBy(p) pitch(p) dim({min, max} | null) close() current() state()
   The page gets the window event "soundplayer": detail.type = change | play | pause | ended | error | user | close, detail.key, detail.index.
   YouTube is the player of a record; the switch opens Bandcamp when the record is there too. It is not remembered: Bandcamp never says when a track
   ends, so a remembered choice would stop the queue at every record. YouTube says so ("ended"), and then the next track or record starts.
   Bandcamp and YouTube play only inside their own little windows: seek and pitch work for sound files only. */
(function (root) {
  "use strict";
  var Q = root.SoundQueue || require("./queue.js");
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
  /* The address of a YouTube video. The app itself (127.0.0.1) goes through a small page at localhost: see yt.html for why. */
  function youtube(id, auto, list, loc) {
    var q = (auto ? "&autoplay=1" : "") + (list && list.length ? "&playlist=" + list.map(encodeURIComponent).join(",") : ""); id = encodeURIComponent(id); loc = loc || root.location || {};
    return loc.hostname === "127.0.0.1" ? "http://localhost:" + loc.port + "/ui/yt.html?v=" + id + q
      : "https://www.youtube-nocookie.com/embed/" + id + "?enablejsapi=1&playsinline=1&origin=" + encodeURIComponent(loc.origin || "") + q;
  }
  function youtubeAgain(u, loc) { var m = /^https:\/\/www\.youtube(?:-nocookie)?\.com\/embed\/([\w-]{11})(?:\?(.*))?$/.exec(u); return m ? youtube(m[1], true, (new URLSearchParams(m[2] || "").get("playlist") || "").split(",").filter(Boolean), loc) : u; }
  /* Opening a record means play: YouTube and SoundCloud can start by themselves, Bandcamp always waits for its own button. */
  function play(u) { return /youtube/.test(u) ? youtubeAgain(u) : /soundcloud/.test(u) ? u.replace("auto_play=false", "auto_play=true") : u; }
  /* What to show for a record once its clips are known: YouTube first, Bandcamp when that is asked for or the only one. both: the switch is shown. */
  function pick(c, vid, want) {
    c = c || {}; var v = c.videos || [], bc = Q.onBandcamp(c), both = bc && v.length > 0;
    if (bc && (want === "bandcamp" || !v.length)) return { kind: "bandcamp", src: "Bandcamp", url: c.bandcamp, both: both };
    if (v.length) { var id = vid || v[0].id; return { kind: "youtube", src: c.found ? "YouTube, found by search" : "YouTube", vid: id, url: youtube(id, true), both: both }; }
    return { kind: "none", src: "No clips", url: "", both: false };
  }
  /* id: the Discogs id of a record; its tracks with a BPM get a link to What next? (Shelves) */
  function trackRows(tracks, id) {
    return (Array.isArray(tracks) ? tracks : []).map(function (t) {
      return '<li data-bpm="' + esc(parseFloat(t.bpm) || "") + '"><span class="sc-p-pos">' + esc(t.pos) + '</span><span class="sc-p-t">' + esc(t.title) + '</span><b>' + esc(parseFloat(t.bpm) ? Math.round(parseFloat(t.bpm) * 10) / 10 : "") + "</b>" +
        (/^[0-9]+$/.test(id || "") && parseFloat(t.bpm) && t.pos ? '<a class="sc-p-next" href="/shelves?next=' + id + encodeURIComponent("|" + t.pos) + '" title="What can I play after ' + esc(t.title) + '?">What next?</a>' : "") + (/^[0-9]+$/.test(id || "") && t.pos ? Q.buttons(id, t.pos, t.title) : "") + "</li>";
    }).join("");
  }
  var ICO = { prev: "M6 5v14M19 5l-10 7 10 7z", play: "M7 4l13 8-13 8z", pause: "M8 5v14M16 5v14", next: "M18 5v14M5 5l10 7-10 7z", close: "M6 6l12 12M18 6L6 18", less: "M6 9l6 6 6-6", more: "M6 15l6-6 6 6" };
  function ico(n) { return '<svg width="18" height="18" viewBox="0 0 24 24" fill="' + (/play|prev|next/.test(n) ? "currentColor" : "none") + '" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false"><path d="' + ICO[n] + '"/></svg>'; }
  function who(r, src) {
    return (web(r.cover) ? '<img class="sc-p-cover" alt="" src="' + esc(web(r.cover)) + '">' : "") + '<div class="sc-p-who"><b title="' + esc(r.title) + '">' + esc(r.title) + "</b><span>" + esc(r.sub) + "</span>" +
      (r.meta ? "<small>" + esc(r.meta) + "</small>" : "") + '<small>' + (src === r.hrefText ? "" : '<i class="sc-p-src">' + esc(src) + "</i>") + (web(r.href) ? ' <a href="' + esc(web(r.href)) + '" target="_blank" rel="noopener">' + esc(r.hrefText || "Discogs") + " ↗</a>" : "") + "</small></div>";
  }
  var BUTTONS = '<div class="sc-p-end"><button type="button" class="sc-p-s sc-p-skip" data-sp="skip">Next</button><button type="button" class="sc-p-s sc-p-open" data-sp="queue" aria-expanded="false"></button><button type="button" class="sc-p-b sc-p-size" data-sp="size"></button><button type="button" class="sc-p-b" data-sp="close" aria-label="Close the player" title="Close the player">' + ico("close") + "</button></div>";
  /* the three parts of the bar: who plays, the little window, the rest. The window keeps running while the other two change. */
  function recordParts(r, p, videos) {
    var frame = p.url ? '<div class="sc-p-media sc-p-' + p.kind + '"><iframe title="' + esc(p.src) + ' player" src="' + esc(p.url) + '" allow="autoplay; encrypted-media; fullscreen" allowfullscreen></iframe></div>'
      : '<p class="sc-p-none">' + esc(p.kind === "wait" ? "Looking for a player…" : p.kind === "ready" ? "Your queue is ready." : "No Bandcamp album or video found for this record.") + (p.kind === "ready" ? ' <button type="button" class="sc-p-s" data-sp="skip">Play</button>' : "") + "</p>";
    var vids = p.kind === "youtube" && videos && videos.length > 1 ? '<div class="sc-p-vids">' + videos.map(function (v) { return '<button type="button" data-sp="vid" data-vid="' + esc(v.id) + '" aria-pressed="' + (v.id === p.vid) + '">' + esc(v.title || "Video") + "</button>"; }).join("") + "</div>" : "";
    var both = p.both ? '<div class="sc-p-from" role="group" aria-label="Player">' + [["youtube", "YouTube"], ["bandcamp", "Bandcamp"]].map(function (x) { return '<button type="button" class="sc-p-s" data-sp="from" data-from="' + x[0] + '" aria-pressed="' + (p.kind === x[0]) + '">' + x[1] + "</button>"; }).join("") + "</div>" : "";
    var list = trackRows(r.tracks, r.key);
    return [who(r, p.src), frame, both + vids + (list ? '<ul class="sc-p-tracks" aria-label="Tracks">' + list + "</ul>" : "") + BUTTONS];
  }
  function recordHtml(r, p, videos) { return recordParts(r, p, videos).join(""); }
  function clipsHtml(r) {
    return who(r, r.src) + '<div class="sc-p-deck"><div class="sc-p-keys"><button type="button" class="sc-p-b" data-sp="prev" aria-label="Previous track">' + ico("prev") + '</button><button type="button" class="sc-p-b sc-p-play" data-sp="toggle" aria-label="Play">' + ico("play") +
      '</button><button type="button" class="sc-p-b" data-sp="next" aria-label="Next track">' + ico("next") + '</button></div><div class="sc-p-line"><div class="sc-p-now" aria-live="polite"></div><div class="sc-p-scrub"><span class="sc-p-cur">0:00</span><input type="range" class="sc-p-seek" min="0" max="1000" value="0" aria-label="Seek"><span class="sc-p-dur">0:00</span></div></div></div>' +
      '<div class="sc-p-pitch"><label>Pitch <input type="range" class="sc-p-fader" min="-8" max="8" step="0.1" value="0"></label><output class="sc-p-pv">±0.0%</output><button type="button" class="sc-p-s" data-sp="reset">Reset</button><button type="button" class="sc-p-s" data-sp="wide" aria-pressed="false" title="Pitch range of 16 percent">±16</button><button type="button" class="sc-p-s" data-sp="lock" aria-pressed="false" title="Keep the key when the speed changes">Key lock</button></div>' + BUTTONS;
  }

  /* What YouTube's messages mean. y = {live, fresh}; gives "ended", an error number, or "". A video that is being loaded first says "ended" (0) about
     the one before it: only an ending after its own playing counts,
     and not within a second of it: that is the last word of a video that was just replaced. */
  function heard(y, m, now) {
    now = now === undefined ? Date.now() : now;
    if (!m || typeof m !== "object") return "";
    if (m.event === "onError") return Number(m.info) || 5;
    if (m.event !== "onStateChange") return "";
    if (m.info === 1) { if (!y.live) y.at = now; y.live = true; return "playing"; }
    if (m.info === 0 && y.live) { y.live = false; return now - y.at > 1000 ? "ended" : ""; }
    return "";
  }

  var pure = { inside: inside, pick: pick, trackRows: trackRows, recordHtml: recordHtml, clipsHtml: clipsHtml, time: time, pct: pct, youtube: youtube, play: play, heard: heard };
  if (typeof module !== "undefined" && module.exports) { module.exports = pure; return; }
  if (root.SoundShell && root.SoundShell.framed) return;            // inside the frame: the player of the page around it is the one

  var doc = document, html = doc.documentElement, bar = null, frame = null, cur = null, ask = 0, small = true, seen = null, shelf = null;
  var main = null, up = null, say = null, yt = null, list = [], showUp = false, asked = {}, why = "";
  var au = null, q = [], qi = -1, speed = 0, wide = false, lock = false, only = null, dragging = false;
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
    bar.innerHTML = '<div class="sc-p-up" hidden></div><p class="sc-p-say" role="status"></p><div class="sc-p-main"><div class="sc-p-part"></div><div class="sc-p-part"></div><div class="sc-p-part"></div></div>';
    up = bar.firstChild; say = up.nextSibling; main = bar.lastChild;
    doc.body.appendChild(bar);
    Q.bind(bar, function (id) { return cur && String(cur.key) === id ? cur : null; });                                             // the tracks in the player: they are of the record that plays
    bar.addEventListener("click", click); bar.addEventListener("input", input);
    // The queue's keys never reach a page (O orders a record on New releases); the other buttons' keys do not when that page is asleep below.
    up.addEventListener("keydown", gripKeys); KEYS.forEach(function (k) { bar.addEventListener(k, function (e) { if (frame) e.stopPropagation(); }); up.addEventListener(k, function (e) { e.stopPropagation(); }); });
    up.addEventListener("pointerdown", drag);
    bar.addEventListener("error", function (e) { if (e.target.className === "sc-p-cover") e.target.remove(); }, true);
    if (root.ResizeObserver) new ResizeObserver(measure).observe(bar);
  }
  function show(content, kind) {
    make(); var p = main.children, parts = Array.isArray(content) ? content : ["", content, ""];
    keep(function () {
      p[0].innerHTML = parts[0]; if (parts[1] !== null) { yt = null; p[1].innerHTML = parts[1]; } p[2].innerHTML = parts[2];      // null: the little window goes on as it is
      bar.dataset.kind = kind; bar.hidden = false; html.classList.add("sc-playing"); size(small); dim(only); paint(); measure();
    });
  }
  function size(s) {
    small = !!s; if (!bar) return; bar.classList.toggle("sc-p-small", small);
    var b = $(".sc-p-size"); if (b) { b.innerHTML = ico(small ? "more" : "less"); b.title = small ? "Show the tracks" : "Make the player smaller"; b.setAttribute("aria-label", b.title); }
  }
  function stopClips() { q = []; qi = -1; if (au) { au.pause(); au.removeAttribute("src"); au.load(); } }

  /* ---- a record: YouTube plays its tracks one after the other, then comes the queue ---- */
  function open(r, at) {                                                                    // at: the track to begin with
    why = ""; if (!cur || cur.key !== r.key || cur.how !== "record" || cur.pos) return start1(r, "", false, at);
    if (!at) return; if (!cur.got) { cur.first = at; return; }                               // its clips are still on their way
    var i = cur.list.findIndex(function (x) { return x.pos === at; });
    if (i < 0) return tellMe("No video found for " + Q.name({ r: cur, pos: at }) + ".");
    if (cur.from || cur.over || cur.list[i].vid !== cur.vid) { cur.at = i; video(); }
  }
  function start1(r, pos, queued, first) {
    stopClips(); cur = Object.assign({}, r, { how: "record", pos: pos || "", queued: !!queued, from: "", at: 0, list: [], bad: 0, got: null, vid: "", none: false, first: first || "" }); var n = ++ask; tellMe("");
    if (typeof r.clips !== "string") ready(r.clips);
    else {
      var w = recordParts(cur, { kind: "wait", src: "Looking…" }), keepIt = yt && yt.heard && yt.frame.isConnected;
      if (keepIt) { w[1] = null; if (yt.live) command("pauseVideo"); }                         // a running YouTube window is kept: it may start the next video without a click
      show(w, keepIt ? "youtube" : "wait");
      Promise.all([clipsOf(r.clips), Array.isArray(r.tracks) ? r.tracks : tracksOf(r.key)]).then(function (a) { if (n !== ask) return; cur.tracks = a[1]; ready(a[0]); });
    }
    tell("change");
  }
  function clipsOf(u) {
    return asked[u] = asked[u] || fetch(u).then(function (x) { return x.json(); }).then(function (c) { if (!c || c.error || c.sure === false) delete asked[u]; return c || {}; }, function () { delete asked[u]; return {}; });
  }
  function ready(c) { found(c); if (!(cur && cur.got === null)) why = ""; }          // null: it went on to the next record, whose words are still to come
  function found(c) {
    var p = Q.plan(c, cur.tracks, cur.pos); cur.got = c; cur.list = p.list;
    if (p.how === "youtube") {
      var i = cur.first ? p.list.findIndex(function (x) { return x.pos === cur.first; }) : 0; cur.at = Math.max(0, i);
      if (i < 0) because("No video found for " + Q.name({ r: cur, pos: cur.first }) + ": this is the record.");
      return video();
    }
    if (p.how === "bandcamp") { cur.from = "bandcamp"; draw(); return tellMe((cur.pos ? "Choose " + Q.name({ r: cur, pos: cur.pos }) + " in the list and press play. " : "") + "Bandcamp waits for your click." + (list.length ? " Press Next when it ends." : "")); }
    if (cur.queued && list.length) { because("Skipped " + Q.name({ r: cur, pos: cur.pos }) + ": nothing to play online."); return void skip(); }
    cur.none = !!cur.pos; draw(); if (cur.pos) tellMe("No video found for " + Q.name({ r: cur, pos: cur.pos }) + ".");
  }
  function draw() {                                                                        // everything but YouTube's window, which video() handles
    var p = cur.none ? { kind: "none", src: "No clips", url: "" } : pick(cur.got, cur.vid, cur.from); if (cur.pos && !cur.list.length) p.both = false;      // the videos are of other tracks: no switch to them
    show(recordParts(cur, p, cur.got.videos), p.kind); tall(p.kind, cur.tracks);
  }
  function video(vid) {
    var x = cur.list[cur.at]; cur.vid = vid || x && x.vid; cur.from = ""; cur.over = false; prepare();
    var p = pick(cur.got, cur.vid), parts = recordParts(cur, p, cur.got.videos);
    if (yt && yt.heard && yt.frame.isConnected) { parts[1] = null; show(parts, p.kind); yt.live = false; command("loadVideoById", [cur.vid]); }
    else { show(parts, p.kind); listen(main.querySelector("iframe"), p.url); }
    if (!vid && cur.list.length > 1) tellMe("Track " + (cur.at + 1) + " of " + cur.list.length + ": " + x.title); else tellMe(cur.pos ? Q.name({ r: cur, pos: cur.pos }) : "");
  }
  /* the next step: the record's next video, then the queue. ended: nobody pressed Next */
  function skip() {
    if (cur && cur.how === "record" && cur.from !== "bandcamp" && cur.at < cur.list.length - 1) { cur.at++; return video(); }
    var e = list[0]; if (!e) return false;
    change(list.slice(1)); start1(e.r, e.pos, true); return true;
  }
  function more() { return !!(list.length || cur && cur.how === "record" && cur.from !== "bandcamp" && cur.at < (cur.list || []).length - 1); }
  function ended() { cur.over = true; if (skip() === false) { tellMe("The end of the queue."); tell("ended"); } }
  function failed(code) { refused(code); if (cur.got !== null) why = ""; }
  function refused(code) {                                                                   // 2, 5, 100, 101, 150: this video does not play here
    cur.bad++; var gone = "This video cannot be played here" + (code === 101 || code === 150 ? " (its owner allows it on YouTube only)" : "") + ".";
    if (cur.at < cur.list.length - 1) { because(gone); cur.at++; return video(); }
    if (cur.bad >= cur.list.length && Q.onBandcamp(cur.got)) { cur.from = "bandcamp"; draw(); tellMe(gone + " Here is Bandcamp: it waits for your click."); return; }
    if (list.length) { because(gone); return void skip(); }
    tellMe(gone);
  }
  function prepare() { var e = list[0]; if (e && typeof e.r.clips === "string") clipsOf(e.r.clips); }          // so that the next record starts at once

  /* ---- YouTube's own messages (its documented player events, without its script: our pages load no script of others) ---- */
  function command(f, a) { yt.frame.contentWindow.postMessage(JSON.stringify({ event: "command", func: f, args: a || [], id: 1, channel: "widget" }), yt.origin); }
  function listen(f, url) {
    var y = yt = { frame: f, origin: new URL(url).origin, heard: false, live: false }, n = 0;
    var t = setInterval(function () { if (y !== yt || y.heard || ++n > 120 || !f.contentWindow) return clearInterval(t); f.contentWindow.postMessage('{"event":"listening","id":1,"channel":"widget"}', y.origin); }, 250);
  }
  root.addEventListener("message", function (e) {
    if (!yt || e.source !== yt.frame.contentWindow || e.origin !== yt.origin || !cur || cur.how !== "record" || !cur.got) return;      // got: before that, the window still plays the record before this one
    var m; try { m = JSON.parse(e.data); } catch (x) { return; }
    if (!yt.heard) { yt.heard = true; command("addEventListener", ["onStateChange"]); command("addEventListener", ["onError"]); if (m && m.info && m.info.playerState === 1) { yt.live = true; yt.at = Date.now(); } }
    var h = heard(yt, m); if (h === "ended") ended(); else if (typeof h === "number") failed(h);
  });

  /* ---- the queue (its rules: queue.js) ---- */
  var KEY = "sc.queue.v1";
  function change(l) { list = l; try { root.sessionStorage.setItem(KEY, Q.save(l)); } catch (e) { /* private window: for this page only */ } paint(); }
  function tellMe(t) { if (say) { say.textContent = (why + " " + t).trim(); measure(); } }
  /* why the player went on by itself: said together with what plays now */
  function because(t) { why = (why + " " + t).trim(); }
  /* Redrawing must not drop the keyboard focus on the page: a key pressed there can order a record. */
  function keep(draw) {
    var f = doc.activeElement, d = f && bar.contains(f) ? f.dataset : null, row = d && f.closest("[data-qn]"); draw(); if (!d || f.isConnected) return;
    var same = Array.prototype.filter.call(bar.querySelectorAll("button"), function (b) {
      var o = b.closest("[data-qn]"), x = b.dataset; return ["q", "sp", "vid", "from", "qadd", "qnext"].every(function (k) { return x[k] === d[k]; }) && (o ? o.dataset.qn : "") === (row ? row.dataset.qn : "") && (d.q || d.sp || d.qadd || d.qnext); })[0];
    if (!same || same.disabled || !same.offsetParent) same = $(".sc-p-open"); if (same) same.focus({ preventScroll: true });
  }
  function paint() {
    if (!bar) return; var b = $(".sc-p-open"), s = $(".sc-p-skip"); up.hidden = !showUp; if (showUp && !dragging) keep(function () { up.innerHTML = Q.listHtml(list); });
    if (b) { b.textContent = "Playing next" + (list.length ? " (" + list.length + ")" : ""); b.setAttribute("aria-expanded", showUp); }
    if (s) { s.hidden = !more(); s.title = list.length ? "Next: " + Q.name(list[0]) : "Next track"; }
    measure();
  }
  function enqueue(r, pos, first) {
    change(Q.add(list, Object.assign({ tracks: [] }, r), pos, first)); if (!cur) idle(); if (first) prepare();
    var e = first ? list[0] : list[list.length - 1]; tellMe((first ? "Plays next: " : "Added to the queue: ") + e.r.title + ", " + Q.name(e));
    if (!Array.isArray(r.tracks)) tracksOf(r.key).then(function (t) { change(list.map(function (x) { return x.r.key === r.key && !(x.r.tracks || []).length ? Object.assign({}, x, { r: Object.assign({}, x.r, { tracks: t }) }) : x; })); });
  }
  function idle() { show(["", recordParts({ title: "" }, { kind: "ready" })[1], BUTTONS], "none"); var s = $(".sc-p-skip"); if (s) s.hidden = true; }
  function focusRow(n, a) { var b = up.querySelector('[data-qn="' + n + '"] [data-q="' + a + '"]'); if (b && b.disabled) b = up.querySelector('[data-qn="' + n + '"] [data-q="grip"]'); if (b) b.focus(); }
  function place(n, to, a) {
    to = Math.max(0, Math.min(list.length - 1, to)); change(Q.move(list, n, to)); focusRow(n, a || "grip"); var e = list[to];
    if (e) tellMe(Q.name(e) + " is now " + (to + 1) + " of " + list.length);
  }
  function indexOf(n) { return list.findIndex(function (x) { return x.n === n; }); }
  function queueClick(b) {
    var a = b.dataset.q, li = b.closest("[data-qn]"), n = li ? +li.dataset.qn : 0, i = indexOf(n), e = list[i];
    if (a === "clear") { change([]); if (!cur) close(); return; }
    if (!e) return;
    if (a === "play") { why = ""; change(Q.remove(list, n)); start1(e.r, e.pos, true); }
    else if (a === "remove") { change(Q.remove(list, n)); tellMe("Removed: " + Q.name(e)); var next = list[Math.min(i, list.length - 1)]; if (next) focusRow(next.n, "remove"); else if (!cur) close(); }
    else if (a === "split") { change(Q.split(list, n)); if (list[i]) focusRow(list[i].n, "grip"); }
    else if (a === "up" || a === "down") place(n, i + (a === "up" ? -1 : 1), a);
  }
  function gripKeys(e) {
    var g = e.target.closest('[data-q="grip"]'), d = { ArrowUp: -1, ArrowDown: 1 }[e.key]; if (!g || !(d || e.key === "Home" || e.key === "End")) return;
    e.preventDefault(); var n = +g.closest("[data-qn]").dataset.qn, i = indexOf(n); place(n, d ? i + d : e.key === "Home" ? 0 : list.length - 1);
  }
  /* Dragging by the grip, the same for mouse, pen and finger. The rows step aside; the list changes when you let go. */
  function drag(e) {
    var g = e.target.closest && e.target.closest('[data-q="grip"]'); if (!g || e.button) return;
    var li = g.closest("[data-qn]"), ol = li.parentNode, rows = Array.prototype.slice.call(ol.children), from = rows.indexOf(li), to = from, y0 = e.clientY, y = y0, s0 = ol.scrollTop, h = li.offsetHeight, on = false, timer = 0;
    function lay() {
      var d = y - y0 + ol.scrollTop - s0; to = Math.max(0, Math.min(rows.length - 1, from + Math.round(d / h)));
      rows.forEach(function (r, i) { r.style.transform = r === li ? "translateY(" + d + "px)" : i > from && i <= to ? "translateY(-" + h + "px)" : i < from && i >= to ? "translateY(" + h + "px)" : ""; });
    }
    function edge() { var b = ol.getBoundingClientRect(), d = y < b.top + 24 ? -8 : y > b.bottom - 24 ? 8 : 0; if (d) { ol.scrollTop += d; lay(); } }
    function moved(x) { if (x.pointerId !== e.pointerId) return; y = x.clientY; if (!on && Math.abs(y - y0) < 4) return; if (!on) { on = dragging = true; li.classList.add("sc-q-on"); timer = setInterval(edge, 30); } x.preventDefault(); lay(); }
    function done(x) {
      if (x.pointerId !== undefined && x.pointerId !== e.pointerId) return; clearInterval(timer);
      ["pointermove", "pointerup", "pointercancel", "lostpointercapture"].forEach(function (k) { g.removeEventListener(k, k === "pointermove" ? moved : done); });
      li.classList.remove("sc-q-on"); rows.forEach(function (r) { r.style.transform = ""; }); if (!on) return;
      dragging = false; var n = +li.dataset.qn, next = to === from ? null : rows[to > from ? to + 1 : to];                      // the list may have changed meanwhile: aim at the row that comes after
      if (x.type !== "pointerup" || !next && to === from || indexOf(n) < 0) return paint();
      var left = Q.remove(list, n), at = next ? left.findIndex(function (e) { return e.n === +next.dataset.qn; }) : left.length; place(n, at < 0 ? 0 : at);
    }
    ["pointermove", "pointerup", "pointercancel", "lostpointercapture"].forEach(function (k) { g.addEventListener(k, k === "pointermove" ? moved : done); });
    try { g.setPointerCapture(e.pointerId); } catch (x) { /* a pointer that is already gone */ } g.focus(); e.preventDefault();
  }
  function tall(kind, tracks) { var m = $(".sc-p-media"); if (m && kind === "bandcamp") m.style.setProperty("--sc-p-tall", root.SoundShell.bandcampHeight(Array.isArray(tracks) ? tracks.length : tracks) + "px"); }
  function embed(r) {
    if (cur && cur.key === r.key && cur.url === r.url) return;
    stopClips(); ask++; why = ""; cur = Object.assign({ how: "embed" }, r); tellMe("");
    var kind = /bandcamp/i.test(r.url) ? "bandcamp" : /soundcloud/i.test(r.url) ? "soundcloud" : "youtube";
    show(recordParts(r, { kind: kind, src: r.src, url: web(play(r.url)) }), kind); tall(kind, r.ntracks); tell("change");
  }

  /* ---- sound files ---- */
  function audio() {
    if (au) return au;
    au = doc.createElement("audio"); au.preload = "none"; doc.body.appendChild(au);
    au.onplay = au.onpause = function () { var b = $(".sc-p-play"), on = !au.paused; if (b) { b.innerHTML = ico(on ? "pause" : "play"); b.setAttribute("aria-label", on ? "Pause" : "Play"); } if (au.getAttribute("src")) tell(on ? "play" : "pause"); };
    au.ontimeupdate = function () { if (!$(".sc-p-cur")) return; $(".sc-p-cur").textContent = time(au.currentTime); $(".sc-p-dur").textContent = time(au.duration); if (au.duration) $(".sc-p-seek").value = au.currentTime / au.duration * 1000; };
    au.onended = function () { if (qi < q.length - 1) { qi++; start(); } else if (!list.length) tell("ended"); else skip(); };
    au.onerror = function () { if (!au.getAttribute("src")) return; au.removeAttribute("src"); au.load(); note("This clip could not be loaded."); tell("error"); };   // Play must not replay the broken clip
    return au;
  }
  function note(t) { var n = $(".sc-p-now"); if (n) { n.textContent = t; n.title = t; } }
  function clips(r, i) {
    ask++; why = ""; var same = cur && cur.how === "clips" && cur.key === r.key && cur.src === r.src;
    cur = Object.assign({ how: "clips" }, r); q = r.tracks || []; qi = i || 0;
    if (!same) { show(clipsHtml(r), "clips"); fader(); tellMe(""); }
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
    if (!cur) { change([]); if (bar) { bar.hidden = true; showUp = false; up.hidden = true; html.classList.remove("sc-playing"); measure(); } return; }      // closing an idle queue empties it
    tell("close"); stopClips(); ask++; why = ""; cur = null; yt = null; Array.prototype.forEach.call(main.children, function (x) { x.innerHTML = ""; }); showUp = false; tellMe(""); if (list.length) return idle(); bar.hidden = true; html.classList.remove("sc-playing"); measure();
  }
  function dim(r) { only = r || null; if (bar) bar.querySelectorAll(".sc-p-tracks li").forEach(function (li) { var b = parseFloat(li.dataset.bpm); li.classList.toggle("sc-p-off", !!r && !(b >= r.min && b <= r.max)); }); }
  function click(e) {
    var k = e.target.closest("[data-q]"); if (k) return queueClick(k);
    var b = e.target.closest("[data-sp]"); if (!b) return; var a = b.dataset.sp;
    if (/^(prev|next|toggle|close|skip)$/.test(a)) tell("user");
    if (a === "skip") { why = ""; return void skip(); }
    if (a === "queue") { showUp = !showUp; return paint(); }
    if (a === "from") { if (b.dataset.from === "youtube") return cur.from && video(); cur.from = "bandcamp"; draw(); return tellMe("Bandcamp waits for your click." + (list.length ? " Press Next when it ends." : "")); }
    if (a === "close") close(); else if (a === "size") size(!small); else if (a === "toggle") toggle(); else if (a === "prev") step(-1); else if (a === "next") step(1);
    else if (a === "reset") pitch(0); else if (a === "wide") { wide = !wide; pitch(speed); } else if (a === "lock") { lock = !lock; tune(); fader(); }
    else if (a === "vid") { var i = cur.list.findIndex(function (x) { return x.vid === b.dataset.vid; }); if (i >= 0) cur.at = i; video(b.dataset.vid); }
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
    if (seen !== w.document) { seen = w.document; root.SoundShell.setView(w.document.documentElement.getAttribute("data-collview"), true); dim(null); root.SoundShell.query(w.location.search); }     // a new page: the last one's BPM filter and search are gone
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
    root.addEventListener(k, function (e) { if (frame && !(e.target.closest && e.target.closest(".sc-nav,.sc-player,.sc-rec"))) e.stopImmediatePropagation(); }, true);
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
  /* a release as GET /shelves/data gives it -> a record as open() takes it */
  function record(r, pos) { open(fromRelease(r), pos); }
  function fromRelease(r) {
    return ({ key: r.id, title: r.artist, sub: r.release, meta: [r.label, r.catno, r.year, r.cube || "No crate yet"].filter(Boolean).join(" · "), cover: "cover" in r ? r.cover : "/shelves/art?id=" + r.id, href: "https://www.discogs.com/release/" + r.id,
      clips: "/shelves/clips?id=" + r.id, tracks: rows(r.tracks) });
  }

  /* what was in the queue before the page was loaded again: shown, not played (a browser starts sound only after a click) */
  function restore() { try { list = Q.load(root.sessionStorage.getItem(KEY)); } catch (e) { list = []; } if (list.length && !cur) idle(); }
  if (doc.body) restore(); else doc.addEventListener("DOMContentLoaded", restore);

  root.SoundPlayer = { record: record, open: open, fromRelease: fromRelease, enqueue: enqueue, youtube: youtube, skip: skip, queue: function () { return list.slice(); }, embed: embed, clips: clips, toggle: toggle, prev: function () { step(-1); }, next: function () { step(1); }, seekBy: seekBy, pitch: pitch, pitchBy: function (d) { pitch(speed + d); }, dim: dim, close: close,
    current: function () { return cur ? cur.key : ""; }, state: function () { return { key: cur ? cur.key : "", how: cur ? cur.how : "", index: qi, count: q.length, playing: !!(au && !au.paused && au.getAttribute("src")), framed: !!frame }; }, note: note, arrived: arrived, go: go };
})(typeof window !== "undefined" ? window : this);
