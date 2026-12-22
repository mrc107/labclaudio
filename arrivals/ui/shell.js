/* soundClaudio top navigation bar. Include with one tag, no framework:
     <script src="/ui/shell.js"></script>                       (current section is guessed from the address)
     <script src="/ui/shell.js" data-current="shelving"></script>   (or say it: labels | tracker | shelving)
     <script src="/ui/shell.js" data-css="nav"></script>       (a page with its own look: load only /ui/nav.css, the bar + section colours)
   It loads /ui/sound.css (or /ui/nav.css with data-css="nav") if the page has not, sets data-section on <html>,
   and puts the bar at the top of <body>.
   Tabs are plain links: Tab/Shift+Tab move between them, Left/Right/Home/End jump along the row.
   traClaudio shows as disabled ("coming soon") until TRACKER_READY is true. */
(function (root) {
  "use strict";
  var TRACKER_READY = false;
  var SECTIONS = [
    { id: "labels", name: "Labels", href: "/", sub: "labClaudio" },
    { id: "tracker", name: "traClaudio", href: "/tracker", sub: "arrivals tracker", soon: !TRACKER_READY },
    { id: "shelving", name: "claudiOrg", href: "/shelves", sub: "shelving" }
  ];

  function currentSection(pathname) {
    var p = String(pathname || "/").replace(/\/+$/, "") || "/";
    if (p === "/shelves" || p.indexOf("/shelves/") === 0) return "shelving";
    if (p === "/tracker" || p.indexOf("/tracker/") === 0) return "tracker";
    return "labels";
  }
  function stylesheet(mode) { return mode === "nav" ? "/ui/nav.css" : "/ui/sound.css"; }
  function esc(s) { return String(s).replace(/[&<>"]/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]; }); }
  function mark(id) { return '<svg class="sc-mark" aria-hidden="true" focusable="false"><use href="/ui/logo.svg#' + id + '"></use></svg>'; }

  function html(current, sections) {
    var tabs = (sections || SECTIONS).map(function (s) {
      var cur = s.id === current, soon = !!s.soon;
      var inner = mark("sc-" + s.id) + "<span>" + esc(s.name) + "</span>" + (soon ? "<small>coming soon</small>" : "");
      if (soon) return '<span class="sc-tab" role="link" tabindex="0" aria-disabled="true" data-section="' + s.id + '" title="' + esc(s.name) + ' is coming soon">' + inner + "</span>";
      return '<a class="sc-tab" href="' + s.href + '" data-section="' + s.id + '"' + (cur ? ' aria-current="page"' : "") + ">" + inner + "</a>";
    }).join("");
    return '<a class="sc-brand" href="/" aria-label="soundClaudio home"><svg aria-hidden="true" focusable="false"><use href="/ui/logo.svg#sc-mark"></use></svg><span>soundClaudio</span></a>' +
      '<nav class="sc-tabs" aria-label="Sections">' + tabs + "</nav>";
  }

  function keys(e) {
    var k = e.key; if (["ArrowLeft", "ArrowRight", "Home", "End"].indexOf(k) < 0) return;
    var tabs = Array.prototype.slice.call(e.currentTarget.querySelectorAll(".sc-tab"));
    var i = tabs.indexOf(document.activeElement); if (i < 0) return;
    var n = k === "Home" ? 0 : k === "End" ? tabs.length - 1 : (i + (k === "ArrowRight" ? 1 : -1) + tabs.length) % tabs.length;
    e.preventDefault(); tabs[n].focus();
  }

  var ME = typeof document !== "undefined" ? document.currentScript : null;
  function mount() {
    if (document.querySelector("body > .sc-nav")) return;
    var me = ME || document.querySelector('script[src$="/ui/shell.js"]');
    var cur = (me && me.getAttribute("data-current")) || currentSection(location.pathname);
    var href = stylesheet(me && me.getAttribute("data-css"));
    if (!document.querySelector('link[href$="/ui/sound.css"]') && !document.querySelector('link[href$="' + href + '"]')) {
      var l = document.createElement("link"); l.rel = "stylesheet"; l.href = href; document.head.appendChild(l);
    }
    document.documentElement.setAttribute("data-section", cur);
    var bar = document.createElement("header");
    bar.className = "sc-nav"; bar.innerHTML = html(cur);
    bar.querySelector(".sc-tabs").addEventListener("keydown", keys);
    document.body.insertBefore(bar, document.body.firstChild);
  }

  var api = { currentSection: currentSection, html: html, stylesheet: stylesheet, SECTIONS: SECTIONS };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else { root.SoundShell = api; if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", mount); else mount(); }
})(typeof window !== "undefined" ? window : this);
