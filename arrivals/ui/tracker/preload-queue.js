// Preparing the next few cards while one is in view, and "autoplay next". Pure: no DOM, no network.
(function (root) {
  "use strict";
  function has(set, id) {
    if (!set) return false;
    if (typeof set.has === "function") return set.has(id);
    if (Array.isArray(set)) return set.indexOf(id) >= 0;
    return Object.prototype.hasOwnProperty.call(set, id) && !!set[id];
  }

  // Indices of the next `ahead` cards after visibleIndex (null = nothing in view: start at the top; negative = not found: nothing) not yet requested, in order.
  function plan(cards, visibleIndex, ahead, requested) {
    var out = [];
    if (!Array.isArray(cards)) return out;
    ahead = ahead == null ? 4 : ahead;
    // null/undefined = nothing in view yet (start at the top, used at load); a negative or non-numeric index = "not found": prepare nothing.
    var from;
    if (visibleIndex == null) from = 0;
    else if (typeof visibleIndex === "number" && isFinite(visibleIndex) && visibleIndex >= 0) from = Math.floor(visibleIndex) + 1;
    else return out;
    for (var i = from; i < cards.length && i < from + ahead; i++) {
      var c = cards[i];
      if (c && !has(requested, c.id)) out.push(i);
    }
    return out;
  }

  // run(item) -> Promise. push(item) returns a promise for that job's result; at most `concurrency` run at once;
  // a failing job rejects only its own promise.
  function createQueue(run, concurrency) {
    var limit = concurrency > 0 ? concurrency : 2, active = 0, waiting = [];
    function pump() {
      while (active < limit && waiting.length) {
        (function (job) {
          active++;
          Promise.resolve().then(function () { return run(job.item); }).then(job.res, job.rej).then(function () { active--; pump(); });
        })(waiting.shift());
      }
    }
    return {
      push: function (item) { return new Promise(function (res, rej) { waiting.push({ item: item, res: res, rej: rej }); pump(); }); },
      get active() { return active; },
      get waiting() { return waiting.length; }
    };
  }

  // Next index after i whose card has any source. srcOf(card) -> array (empty = none) or undefined (unknown = skipped too). -1 at the end: never loops.
  function nextPlayable(cards, i, srcOf) {
    if (!Array.isArray(cards)) return -1;
    var f = typeof srcOf === "function" ? srcOf : function (c) { return c && c.sources; };
    for (var j = Math.max(-1, Math.floor(i)) + 1; j < cards.length; j++) {
      var s = f(cards[j]);
      if (Array.isArray(s) && s.length) return j;
    }
    return -1;
  }

  // Stale-work guard: a counter bumped by any user action; async work takes a token first and drops out if it changed.
  function createGuard() {
    var n = 0;
    return { bump: function () { n++; return n; }, token: function () { return n; }, valid: function (t) { return t === n; } };
  }

  var api = { createGuard: createGuard, plan: plan, createQueue: createQueue, nextPlayable: nextPlayable };
  if (typeof module !== "undefined" && module.exports) module.exports = api; else root.TrackerPreload = api;
})(typeof window !== "undefined" ? window : this);
