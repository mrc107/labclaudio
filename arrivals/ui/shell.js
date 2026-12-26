/* soundClaudio top navigation bar. Include with one tag, no framework:
     <script src="/ui/shell.js"></script>                       (current tab is guessed from the address)
     <script src="/ui/shell.js" data-current="shelves"></script>   (or say it: collection | print | shops | settings)
     <script src="/ui/shell.js" data-css="nav"></script>       (a page with its own look: load only /ui/nav.css, the bar + section colours)
   It loads /ui/sound.css (or /ui/nav.css with data-css="nav") if the page has not, sets data-section on <html>,
   and puts the bar at the top of <body>. Four tabs, the same on every page: Collection, Print, Shops, Settings.
   Collection has four views, each an address: List, Covers, Crates (the shelves), Tempo map. Their switch is SoundShell.viewsHtml("covers").
   Tabs are plain links: Tab/Shift+Tab move between them, Left/Right/Home/End jump along the row.
   A page that switches views without loading a page (app.html) calls SoundShell.setCurrent("print"), and SoundShell.refreshCount()
   after it changes the saved print queue (localStorage "sc.printQueue.v1"). The old ids labels / tracker / shelving still work. */
(function (root) {
  "use strict";
  var QUEUE_KEY = "sc.printQueue.v1";
  /* 24x24 line icons (stroke currentColor 1.8, round caps), drawn in docs/design/build.py */
  var ICONS = {
    collection: "<circle cx=\"12\" cy=\"12\" r=\"8.5\"/><circle cx=\"12\" cy=\"12\" r=\"2.6\"/>",
    print: "<path d=\"M4 6.5h16v11H4z\"/><path d=\"M7.5 10h6\"/><path d=\"M7.5 14h.01M10.5 14h.01M16.5 14h.01\"/><circle cx=\"13.5\" cy=\"14\" r=\".9\" fill=\"currentColor\"/>",
    shops: "<path d=\"M3.5 6h17v12.5h-17z\"/><path d=\"M3.5 7l8.5 6.5L20.500 7\"/>",
    settings: "<path d=\"M18.2 10.5L20.9 10.6L20.9 13.4L18.2 13.5L17.5 15.3L19.3 17.3L17.3 19.3L15.3 17.5L13.5 18.2L13.4 20.9L10.6 20.9L10.5 18.2L8.7 17.5L6.7 19.3L4.7 17.3L6.5 15.3L5.8 13.5L3.1 13.4L3.1 10.6L5.8 10.5L6.5 8.7L4.7 6.7L6.7 4.7L8.7 6.5L10.5 5.8L10.6 3.1L13.4 3.1L13.5 5.8L15.3 6.5L17.3 4.7L19.3 6.7L17.5 8.7z\"/><circle cx=\"12\" cy=\"12\" r=\"2.8\"/>"
  };
  var SECTIONS = [
    { id: "collection", name: "Collection", href: "/collection", icon: "collection" },
    { id: "print", name: "Print", href: "/print", icon: "print" },
    { id: "shops", name: "Shops", href: "/tracker", icon: "shops" },
    { id: "settings", name: "Settings", href: "/setup", icon: "settings" }
  ];
  /* one collection, four ways to see it */
  var VIEWS = [["list", "List", "/shelves?view=list"], ["covers", "Covers", "/collection"], ["crates", "Crates", "/shelves?view=crates"], ["map", "Tempo map", "/shelves?view=map"]];
  function viewsHtml(current) {
    return '<nav class="sc-views" aria-label="Collection views">' + VIEWS.map(function (v) { return '<a class="sc-view" data-cv="' + v[0] + '" href="' + v[2] + '"' + (v[0] === current ? ' aria-current="page"' : "") + ">" + v[1] + "</a>"; }).join("") + "</nav>";
  }
  /* The looks to choose from (their rules: looks.css). "" is the app as it is and follows the computer's light or dark setting; the others are always light or always dark. */
  var LOOK_KEY = "sc.look";
  var LOOKS = [
    { id: "", name: "Standard", theme: "", text: "Light or dark, like the rest of your computer or phone." },
    { id: "white", name: "White label", theme: "light", text: "Blue ink on a promo sleeve, stamped in red. Always light." },
    { id: "booth", name: "Booth", theme: "dark", text: "Lit keys on a plum faceplate, for a dark room. Always dark." }
  ];
  var MARKS = {        // the mark beside the name: a white label with one stamp across it; strobe dots left open so that they spell the C
    white: '<circle cx="32" cy="32" r="30" fill="var(--ink)"/><circle cx="32" cy="32" r="22" fill="var(--stock)"/><circle cx="32" cy="24" r="2.8" fill="var(--ink)"/><g transform="rotate(-9 32 38)"><rect x="14" y="31" width="36" height="13" fill="var(--accent)"/><path d="M20 37.5h24" stroke="var(--stock)" stroke-width="3" stroke-dasharray="6 3 10 3"/></g>',
    booth: [2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20].map(function (i) { var a = (i - .5) / 21 * 2 * Math.PI; return '<circle cx="' + (32 + 27 * Math.cos(a)).toFixed(1) + '" cy="' + (32 + 27 * Math.sin(a)).toFixed(1) + '" r="2.9" fill="var(--ink)"/>'; }).join("") +
      '<circle cx="32" cy="32" r="16" fill="none" stroke="var(--ink)" stroke-width="3"/><circle cx="32" cy="32" r="5" fill="var(--accent)"/>'
  };
  function knownLook(id) { return LOOKS.some(function (l) { return l.id === id; }) ? id : ""; }
  function savedLook() { try { return knownLook(localStorage.getItem(LOOK_KEY)); } catch (e) { return ""; } }
  function brandMark(look) { return MARKS[look] ? '<svg viewBox="0 0 64 64" aria-hidden="true" focusable="false">' + MARKS[look] + "</svg>" : '<svg aria-hidden="true" focusable="false"><use href="/ui/logo.svg#sc-mark"></use></svg>'; }
  function wear(look) {
    var h = document.documentElement, l = LOOKS.filter(function (x) { return x.id === look; })[0], old = document.querySelector(".sc-nav .sc-brand svg"), t;
    if (look) { h.setAttribute("data-look", look); h.setAttribute("data-theme", l.theme); } else if (h.hasAttribute("data-look")) { h.removeAttribute("data-look"); h.removeAttribute("data-theme"); }
    if (old) { t = document.createElement("template"); t.innerHTML = brandMark(look); old.replaceWith(t.content.firstChild); }
    Array.prototype.forEach.call(document.querySelectorAll('input[name="sc-look"]'), function (i) { i.checked = i.value === look; });
  }
  function looksHtml(look) {
    if (look === undefined) look = savedLook();
    return '<fieldset class="sc-looks"><legend class="sc-looks-legend">Look</legend>' + LOOKS.map(function (l) {
      return '<label class="sc-look"><span class="sc-look-sw sc-look-' + (l.id || "standard") + '" aria-hidden="true"><i></i><i></i><i></i></span><input type="radio" name="sc-look" value="' + l.id + '"' + (l.id === look ? " checked" : "") + "><b>" + esc(l.name) + "</b><small>" + esc(l.text) + "</small></label>"; }).join("") + "</fieldset>";
  }

  /* The layouts to choose from (their rules: layouts.css). "" is Tidy. The others need a wide window: a narrower one shows Tidy until there is room again.
     from: the narrowest window; wide: from here there is also room for a column on the right. A page needs more than 900 of its own, or it takes its phone form. */
  var LAYOUT_KEY = "sc.layout";
  var LAYOUTS = [
    { id: "classic", name: "Classic", from: 1280, wide: 1280, text: "The list first, search inside the page, the player on the right.", pic: [[4, 4, 112, 8], [4, 16, 74, 44], [82, 16, 34, 44, 1]] },
    { id: "", name: "Tidy", from: 0, wide: 0, text: "Tabs and search on top, covers first, the player at the bottom.", pic: [[4, 4, 112, 8], [4, 16, 112, 32], [4, 52, 112, 8, 1]] },
    { id: "desk", name: "One desk", from: 1120, wide: 1424, text: "Shelves and to-do on the left, the open record on the right, all at once.", pic: [[4, 4, 18, 44], [26, 4, 58, 44], [88, 4, 28, 44], [4, 52, 112, 8, 1]] }
  ];
  function layoutOf(id) { return LAYOUTS.filter(function (l) { return l.id === id; })[0] || LAYOUTS[1]; }
  function savedLayout() { try { return layoutOf(localStorage.getItem(LAYOUT_KEY)).id; } catch (e) { return ""; } }
  /** What a window this wide can show: {id, wide}. */
  function fitLayout(id, width) { var l = layoutOf(id); return l.id && width >= l.from ? { id: l.id, wide: width >= l.wide } : { id: "", wide: false }; }
  function collectionHref(id) { return id === "classic" ? "/shelves?view=list" : "/collection"; }
  var layout = null, now = "";                                                         // the layout that was chosen, and the one that fits
  function arrange(id) {
    var h = document.documentElement, o, f, a = document.querySelector('.sc-nav .sc-tab[data-section="collection"]'), fr;
    if (id !== undefined) layout = layoutOf(id).id; if (layout === null) layout = savedLayout();
    if (outer) { o = outer.document.documentElement; f = { id: o.getAttribute("data-layout") || "", wide: o.hasAttribute("data-wide") }; } else f = fitLayout(layout, window.innerWidth);
    if (f.id) h.setAttribute("data-layout", f.id); else h.removeAttribute("data-layout"); if (f.wide) h.setAttribute("data-wide", ""); else h.removeAttribute("data-wide");
    Array.prototype.forEach.call(document.querySelectorAll('input[name="sc-layout"]'), function (i) { i.checked = i.value === layout; });
    if (outer) return; if (a) a.setAttribute("href", collectionHref(layout)); now = f.id; desk();
    fr = document.querySelector(".sc-frame"); try { if (fr && fr.contentWindow.SoundShell) fr.contentWindow.SoundShell.arrange(layout); } catch (e) { /* the page in the frame is being replaced */ }
  }
  /* One desk brings a script of its own, loaded when it is first shown */
  function desk() {
    if (now !== "desk") { if (root.SoundDesk) root.SoundDesk.off(); return; } if (!document.querySelector("body > .sc-nav")) return;       // mount() comes back here
    if (root.SoundDesk) return root.SoundDesk.on(); if (document.querySelector("script[data-desk]")) return;
    var add = function (src, then) { var s = document.createElement("script"); s.src = src; s.setAttribute("data-desk", ""); s.onload = then; document.head.appendChild(s); }, go = function () { add("/ui/desk.js", desk); };
    var player = function () { if (root.SoundPlayer) go(); else add("/ui/player.js", go); }; if (root.SoundQueue) player(); else add("/ui/queue.js", player);
  }
  /** Which view of Collection this is ("list", "crates", "map"; "" for the others): One desk and Classic look at it. */
  function setView(v, fromFrame) {
    if (!fromFrame && document.documentElement.classList.contains("sc-framed")) return;          // this page lies under another one now
    [document, outer && outer.document].forEach(function (d) { if (!d) return; if (v) d.documentElement.setAttribute("data-collview", v); else d.documentElement.removeAttribute("data-collview"); });
  }
  function layoutsHtml(id) {
    id = id === undefined ? savedLayout() : layoutOf(id).id;
    return '<fieldset class="sc-looks sc-layouts"><legend class="sc-looks-legend">Layout</legend>' + LAYOUTS.map(function (l) {
      return '<label class="sc-look"><svg class="sc-look-pic" viewBox="0 0 120 64" preserveAspectRatio="none" aria-hidden="true">' + l.pic.map(function (r) { return '<rect x="' + r[0] + '" y="' + r[1] + '" width="' + r[2] + '" height="' + r[3] + '"' + (r[4] ? ' class="on"' : "") + "/>"; }).join("") + '</svg><input type="radio" name="sc-layout" value="' + l.id + '"' + (l.id === id ? " checked" : "") + "><b>" + l.name + "</b><small>" + l.text + (l.from ? " For windows wider than " + l.from + " pixels; a narrower one shows Tidy." : "") + "</small></label>"; }).join("") + "</fieldset>";
  }

  var LEGACY = { labels: "collection", tracker: "shops", shelving: "collection", shelves: "collection" };
  function known(id) { if (id === "") return ""; id = LEGACY[id] || id; return SECTIONS.some(function (s) { return s.id === id; }) ? id : "collection"; }

  function currentSection(pathname) {
    var p = String(pathname || "/").replace(/\/+$/, "") || "/";
    function under(base) { return p === base || p.indexOf(base + "/") === 0; }
    if (under("/tracker") || under("/ui/tracker")) return "shops";
    if (under("/setup")) return "settings";
    if (under("/print") || under("/make")) return "print";
    return "collection";
  }
  function stylesheet(mode) { return mode === "nav" ? "/ui/nav.css" : "/ui/sound.css"; }
  function esc(s) { return String(s).replace(/[&<>"]/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]; }); }
  function icon(name) {
    return '<svg class="sc-ico" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">' + (ICONS[name] || "") + "</svg>";
  }

  function html(current, sections) {
    current = known(current);
    var tabs = (sections || SECTIONS).map(function (s) {
      var cur = s.id === current;
      return '<a class="sc-tab" href="' + s.href + '" data-section="' + s.id + '"' + (cur ? ' aria-current="page"' : "") + ">" + icon(s.icon) + "<span>" + esc(s.name) + "</span></a>";
    }).join("");
    return '<a class="sc-brand" href="/" aria-label="soundClaudio home">' + brandMark(savedLook()) + '<span>soundClaudio</span></a>' +
      '<nav class="sc-tabs" aria-label="Sections">' + tabs + "</nav>" +
      '<div class="sc-search" role="search"><svg class="sc-ico" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true" focusable="false"><circle cx="10.5" cy="10.5" r="6.5"/><path d="M15.500 15.500L20.500 20.500"/></svg>' +
      '<input type="search" class="sc-q" placeholder="Search records and new releases" aria-label="Search your records and the new releases" autocomplete="off" spellcheck="false" aria-expanded="false"></div>';
  }

  function keys(e) {
    var k = e.key; if (["ArrowLeft", "ArrowRight", "Home", "End"].indexOf(k) < 0) return;
    var tabs = Array.prototype.slice.call(e.currentTarget.querySelectorAll(".sc-tab"));
    var i = tabs.indexOf(document.activeElement); if (i < 0) return;
    var n = k === "Home" ? 0 : k === "End" ? tabs.length - 1 : (i + (k === "ArrowRight" ? 1 : -1) + tabs.length) % tabs.length;
    e.preventDefault(); tabs[n].focus();
  }

  /* This page is shown inside another page of ours, above the music (see player.js): that page has the navigation bar and the player. */
  var outer = null;
  try { if (typeof window !== "undefined" && window.parent !== window && window.parent.SoundPlayer) outer = window.parent; } catch (e) { /* somebody else's page: not ours */ }
  function player() { return (outer || (typeof window !== "undefined" ? window : {})).SoundPlayer || null; }
  function say() { if (outer) outer.SoundPlayer.arrived(window, document.documentElement.getAttribute("data-section") || ""); }

  /* switch the current tab without loading a page. "" = none (the start page) */
  var forced = null;                       // setCurrent called before the bar exists (app.html draws its first view before the page has loaded)
  function setCurrent(id, fromFrame) {
    if (typeof document === "undefined") return;
    if (!fromFrame && document.documentElement.classList.contains("sc-framed")) return;   // this page lies under another one now
    id = known(id); forced = id;
    document.documentElement.setAttribute("data-section", id);
    var tabs = document.querySelectorAll(".sc-nav .sc-tab");
    for (var i = 0; i < tabs.length; i++) {
      if (tabs[i].getAttribute("data-section") === id) tabs[i].setAttribute("aria-current", "page"); else tabs[i].removeAttribute("aria-current");
    }
    say();
  }

  /* The search box of the bar (search.js, loaded when the box is first used). A page that can filter itself calls SoundShell.onsearch(fn(text)). */
  var filter = null;
  function onsearch(f) { filter = f; }
  function filterPage(q) {
    var fr = document.querySelector(".sc-frame"), s = fr ? fr.contentWindow.SoundShell : api; if (!s) return false;
    if (s !== api) return s.filterPage(q);
    return !!filter && filter(q) !== false;                       // false: this page has nothing to filter now
  }
  /* the box shows what the page is filtered by: ?q= in its address, else nothing */
  function query(search) { var i = document.querySelector(".sc-nav .sc-q"); if (i && document.activeElement !== i) i.value = new URLSearchParams(search).get("q") || ""; }

  /* number of releases in the saved print queue, shown next to the Print tab (nothing when it is empty) */
  function queueCount() {
    try {
      var q = JSON.parse(localStorage.getItem(QUEUE_KEY) || "null");
      return q && Array.isArray(q.ids) ? q.ids.length : 0;
    } catch (e) { return 0; }
  }
  function refreshCount() {
    if (typeof document === "undefined") return;
    var tab = document.querySelector('.sc-nav .sc-tab[data-section="print"]'); if (!tab) return;
    var n = queueCount(), old = tab.querySelector(".sc-count");
    if (!n) { if (old) old.remove(); tab.removeAttribute("aria-label"); return; }
    if (!old) { old = document.createElement("small"); old.className = "sc-count"; tab.appendChild(old); }
    old.textContent = n > 99 ? "99+" : String(n);
    tab.setAttribute("aria-label", "Print, " + n + " in the queue");
  }

  var ME = typeof document !== "undefined" ? document.currentScript : null;
  function mount() {
    if (document.querySelector("body > .sc-nav")) return;
    var me = ME || document.querySelector('script[src$="/ui/shell.js"]');
    var said = me && me.getAttribute("data-current");
    var cur = forced !== null ? forced : said ? known(said) : currentSection(location.pathname);
    var href = stylesheet(me && me.getAttribute("data-css"));
    if (!document.querySelector('link[href$="/ui/sound.css"]') && !document.querySelector('link[href$="' + href + '"]')) {
      var l = document.createElement("link"); l.rel = "stylesheet"; l.href = href; document.head.appendChild(l);
    }
    document.documentElement.setAttribute("data-section", cur);
    Array.prototype.forEach.call(document.querySelectorAll("[data-sc-looks]"), function (x) { x.innerHTML = looksHtml() + layoutsHtml(); });
    document.addEventListener("change", function (e) {
      if (e.target.name === "sc-layout") { var id = layoutOf(e.target.value).id; try { localStorage.setItem(LAYOUT_KEY, id); } catch (x) { /* private window: for this page only */ } if (outer) outer.SoundShell.arrange(id); else arrange(id); return; }
      if (e.target.name !== "sc-look") return;
      try { localStorage.setItem(LOOK_KEY, knownLook(e.target.value)); } catch (x) { /* private window: for this page only */ } wear(knownLook(e.target.value));
    });
    window.addEventListener("storage", function (e) { if (!e.key || e.key === LOOK_KEY) wear(savedLook()); });      // the page around this one, the pages inside it and the other tabs follow
    window.addEventListener("storage", function (e) { if (!outer && (!e.key || e.key === LAYOUT_KEY)) arrange(savedLayout()); });
    if (outer) return framed();
    var bar = document.createElement("header");
    bar.className = "sc-nav"; bar.innerHTML = html(cur);
    bar.querySelector(".sc-tabs").addEventListener("keydown", keys);
    document.body.insertBefore(bar, document.body.firstChild);
    query(location.search); arrange(); window.addEventListener("resize", function () { arrange(); });
    if (window.ResizeObserver) new ResizeObserver(function () { document.documentElement.style.setProperty("--sc-nav-h", bar.offsetHeight + "px"); }).observe(bar);
    bar.querySelector(".sc-q").addEventListener("focus", function () { var s = document.createElement("script"); s.src = "/ui/search.js"; document.head.appendChild(s); }, { once: true });
    refreshCount();
    window.addEventListener("storage", function (e) { if (!e.key || e.key === QUEUE_KEY) refreshCount(); });
  }

  /* inside another page: no second bar; tell the page around us where we are, now and after every move */
  function framed() {
    document.documentElement.classList.add("sc-in-frame"); say();
    ["pushState", "replaceState"].forEach(function (k) { var f = history[k]; history[k] = function () { var x = f.apply(history, arguments); say(); return x; }; });
    window.addEventListener("popstate", say); window.addEventListener("hashchange", say);
    document.addEventListener("click", function (e) {                    // other sites open in a new tab, never in here
      var a = e.target.closest && e.target.closest("a[href]"); if (a && !a.target && a.origin !== location.origin && /^http/.test(a.protocol)) { a.target = "_blank"; a.rel = "noopener"; }
    }, true);
    if (!("pywebview" in window)) Object.defineProperty(window, "pywebview", { configurable: true, get: function () { return outer.pywebview; } });   // the Mac app's own functions live in the outer page
  }

  /* height of Bandcamp's player so that all n tracks show without scrolling: 124 px of controls, 33 px a track */
  function bandcampHeight(n) { return 124 + 33 * Math.max(2, Math.min(Number(n) || 4, 40)); }

  var api = { player: player, framed: !!outer, bandcampHeight: bandcampHeight, currentSection: currentSection, html: html, stylesheet: stylesheet, viewsHtml: viewsHtml, VIEWS: VIEWS, SECTIONS: SECTIONS, ICONS: ICONS, LOOKS: LOOKS, knownLook: knownLook, looksHtml: looksHtml, LAYOUTS: LAYOUTS, fitLayout: fitLayout, layoutsHtml: layoutsHtml, arrange: arrange, setView: setView, QUEUE_KEY: QUEUE_KEY, setCurrent: setCurrent, onsearch: onsearch, filterPage: filterPage, query: query, refreshCount: refreshCount };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else { root.SoundShell = api; wear(savedLook()); arrange(); if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", mount); else mount(); }
})(typeof window !== "undefined" ? window : this);
