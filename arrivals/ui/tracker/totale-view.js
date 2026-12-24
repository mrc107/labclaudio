// Pure rules of the "paste the weekly totale" review on the Totals page. No DOM here, so node can test it.
// A row: {index, ticked, pick, suggested, confidence}. `pick` is a release key chosen by the user ("" = none),
// `suggested` the key the server proposed, `confidence` high|medium|low|none.
(function (root) {
  "use strict";

  function money(x) {
    if (x === null || x === undefined || typeof x !== "number" || !isFinite(x)) return "–";
    return x.toFixed(2);
  }

  // High and medium lines accept the suggestion with null. Low and unmatched lines are only valid with an explicit pick.
  function resolved(r) {
    if (r.pick) return true;
    return (r.confidence === "high" || r.confidence === "medium") && !!r.suggested;
  }

  function countTicked(rows) { return rows.filter(function (r) { return r.ticked; }).length; }

  function canConfirm(rows) {
    var ticked = rows.filter(function (r) { return r.ticked; });
    return ticked.length > 0 && ticked.every(resolved);
  }

  // The body of api_totaleApply's `picks`: {"<index>": null | "<release key>"}, ticked lines only.
  function pickBody(rows) {
    var out = {};
    rows.forEach(function (r) { if (r.ticked) out[String(r.index)] = r.pick ? r.pick : null; });
    return out;
  }

  function differenceWords(d) {
    if (d === null || d === undefined) return "no total to compare";
    if (Math.abs(d) < 0.005) return "equal";
    return Math.abs(d).toFixed(2) + (d > 0 ? " more" : " less") + " than the stated total";
  }

  var api = { money: money, canConfirm: canConfirm, pickBody: pickBody, countTicked: countTicked, differenceWords: differenceWords };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.TotaleView = api;
})(typeof window !== "undefined" ? window : globalThis);
