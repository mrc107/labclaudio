// Juno preview clips. Juno's product URL gives the product id; the clips are SF<id>-<side>-<track>.mp3 and the number of
// sides/tracks is not in the URL, so we ask the browser (injected probe) side by side, track by track.
// Pure: no DOM, no network. The page supplies probe(url) -> Promise<boolean>.
(function (root) {
  "use strict";
  var LETTERS = "ABCDEFGH";
  function two(n) { return (n < 10 ? "0" : "") + n; }

  function parseProductUrl(url) {
    var u;
    try { u = new URL(String(url || "")); } catch (e) { return null; }
    if (u.protocol !== "https:") return null;
    if (u.hostname !== "www.juno.co.uk" && u.hostname !== "juno.co.uk") return null;
    if (u.username || u.password || (u.port && u.port !== "443")) return null;
    var m = /^\/products\/[A-Za-z0-9._~%-]+\/(\d+-\d{2})\/?$/.exec(u.pathname);
    return m ? { id: m[1] } : null;
  }

  function clipUrl(id, side, track) {
    if (!/^\d+-\d{2}$/.test(String(id))) return "";
    side = Math.floor(side); track = Math.floor(track);
    if (!(side >= 1 && track >= 1 && side <= 99 && track <= 99)) return "";
    return "https://www.juno.co.uk/MP3/SF" + id + "-" + two(side) + "-" + two(track) + ".mp3";
  }

  async function safe(probe, url) { try { return !!(await probe(url)); } catch (e) { return false; } }

  async function discover(id, probe, opts) {
    opts = opts || {};
    var maxSides = opts.maxSides > 0 ? opts.maxSides : 6, maxTracks = opts.maxTracks > 0 ? opts.maxTracks : 12;
    var out = [];
    if (!clipUrl(id, 1, 1) || typeof probe !== "function") return out;
    for (var s = 1; s <= maxSides; s++) {
      var found = 0;
      for (var t = 1; t <= maxTracks; t++) {
        var url = clipUrl(id, s, t);
        if (!(await safe(probe, url))) break;                      // a side ends at its first missing track
        out.push({ title: "Side " + (LETTERS[s - 1] || String(s)) + " track " + t, mp3: url });
        found++;
      }
      if (!found) break;                                           // track 1 of this side failed: no more sides
    }
    return out;
  }

  var api = { parseProductUrl: parseProductUrl, clipUrl: clipUrl, discover: discover };
  if (typeof module !== "undefined" && module.exports) module.exports = api; else root.TrackerJunoClips = api;
})(typeof window !== "undefined" ? window : this);
