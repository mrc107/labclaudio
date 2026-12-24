// Vinylfuture preview clips. The product URL ends with __<release number>; the clips are
// /streamit/<second-last digit>/<last digit>/<release number><a|b|c...>.mp3 (a = first track).
// Pure: no DOM, no network. The page supplies probe(url) -> Promise<boolean>.
(function (root) {
  "use strict";
  var LETTERS = "abcdefghijkl";

  function parseProductUrl(url) {
    var u;
    try { u = new URL(String(url || "")); } catch (e) { return null; }
    if (u.protocol !== "https:") return null;
    if (u.hostname !== "www.vinylfuture.com" && u.hostname !== "vinylfuture.com") return null;
    if (u.username || u.password || (u.port && u.port !== "443")) return null;
    var m = /^\/[^/]*__(\d{5,9})(?:\/lang_[a-z]{2})?\/?$/.exec(u.pathname);
    return m ? { id: m[1] } : null;
  }

  function clipUrl(id, track) {
    id = String(id); track = Math.floor(track);
    if (!/^\d{5,9}$/.test(id) || !(track >= 1 && track <= LETTERS.length)) return "";
    return "https://www.vinylfuture.com/streamit/" + id.charAt(id.length - 2) + "/" + id.charAt(id.length - 1) + "/" + id + LETTERS.charAt(track - 1) + ".mp3";
  }

  async function safe(probe, url) { try { return !!(await probe(url)); } catch (e) { return false; } }

  async function discover(id, probe, opts) {
    var max = opts && opts.maxTracks > 0 ? Math.min(opts.maxTracks, LETTERS.length) : 12, out = [];
    if (!clipUrl(id, 1) || typeof probe !== "function") return out;
    for (var t = 1; t <= max; t++) {
      var url = clipUrl(id, t);
      if (!(await safe(probe, url))) break;                       // the first missing letter ends the list
      out.push({ title: "Track " + t, mp3: url });
    }
    return out;
  }

  var api = { parseProductUrl: parseProductUrl, clipUrl: clipUrl, discover: discover };
  if (typeof module !== "undefined" && module.exports) module.exports = api; else root.TrackerVinylfutureClips = api;
})(typeof window !== "undefined" ? window : this);
