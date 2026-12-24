// What the News page says while it checks Gmail for new mail. Pure: state in, {phase, text, canApply, token, cards} out.
// Card titles stay plain strings: the page must put them in with textContent.
(function (root) {
  "use strict";
  function n(v) { return typeof v === "number" && isFinite(v) ? v : 0; }
  function plural(k, one, many) { return k + " " + (k === 1 ? one : many); }

  function describe(st) {
    var none = { phase: "idle", text: "", canApply: false, token: null, cards: [] };
    if (!st || typeof st !== "object" || st.state === "idle" || !st.state) return none;
    if (st.state === "running")
      return { phase: "running", text: st.kind === "apply" ? "Adding the new cards…" : "Checking Gmail for new mail (read only)…", canApply: false, token: null, cards: [] };
    var r = st.result && typeof st.result === "object" ? st.result : {};
    var cards = Array.isArray(r.cards) ? r.cards.filter(function (c) { return c && typeof c.title === "string"; }) : [];
    if (r.status === "not_configured") return { phase: "setup", text: String(r.message || "Add at least one shop in Shop settings first."), canApply: false, token: null, cards: [] };
    if (r.status !== "ok") return { phase: "error", text: String(r.message || "The mail check did not work."), canApply: false, token: null, cards: [] };
    var c = r.counts && typeof r.counts === "object" ? r.counts : {};
    var cardsNew = n(c.new_cards), orders = n(c.orders_new) + n(c.orders_moved) + n(c.cards_ordered);
    var any = cardsNew + orders + n(c.thread_links) > 0;
    if (st.kind === "apply")
      return { phase: "applied", text: any ? "Added " + plural(cardsNew, "new card", "new cards") + (orders ? " and updated " + plural(orders, "order", "orders") : "") + "." : "No new mail.", canApply: false, token: null, cards: [] };
    if (!any) return { phase: "nothing", text: "No new mail.", canApply: false, token: null, cards: [] };
    var parts = [];
    if (cardsNew) parts.push(plural(cardsNew, "new card", "new cards"));
    if (orders) parts.push(plural(orders, "order", "orders"));
    var token = typeof st.token === "string" && st.token ? st.token : null;
    return { phase: "preview", text: parts.join(" and ") + " would be added. Nothing is saved until you confirm.", canApply: !!token, token: token, cards: cards };
  }

  var api = { describe: describe };
  if (typeof module !== "undefined" && module.exports) module.exports = api; else root.TrackerSyncView = api;
})(typeof window !== "undefined" ? window : this);
