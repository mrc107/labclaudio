// gs(fn, ...args) -> Promise of the tracker's answer. One POST per call to this app's own door, POST /tracker/api.
// The pages were written for Apps Script / a worker; this shim keeps their gs() calls unchanged.
// The server answers {ok:true,result} or {ok:false,error} (HTTP 200); real HTTP errors (403/413/400/500) carry {error}.
(function (root) {
  "use strict";
  var URL = "/tracker/api";

  function makeGs(fetchFn, url) {
    return async function gs(fn) {
      var args = Array.prototype.slice.call(arguments, 1);
      var res;
      try {
        res = await fetchFn(url || URL, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ fn: fn, args: args }) });
      } catch (e) {
        throw new Error("The soundClaudio app did not answer. Is it still running?");
      }
      var j;
      try { j = await res.json(); } catch (e) { j = null; }
      if (!j || typeof j !== "object") throw new Error("The app did not answer properly (" + res.status + ")");
      if (j.ok === true) return j.result;
      throw new Error(String(j.error || "Something went wrong (" + res.status + ")"));
    };
  }

  var api = { makeGs: makeGs, URL: URL };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else {
    root.gs = makeGs(function (u, o) { return root.fetch(u, o); }, URL);
    // the labels app is this same app now: the Arrivals "Labels" button and the Settings address default to it
    root.DJADMIN = Object.assign({ API_URL: URL, LABELS_URL: root.location.origin }, root.DJADMIN || {});
  }
})(typeof window !== "undefined" ? window : this);
