// "Load one more month" (News page). Pure text helpers + mount(): the two-step flow (preview, confirm, load).
// Messages are put in with textContent only.
(function (root) {
  "use strict";
  function buttonLabel(st) { return st && st.job ? "Continue loading " + st.job.from + " \u2013 " + st.job.to : "Load one more month"; }
  function infoLine(st) { return "New releases history loaded back to " + ((st && st.loadedBack) || "(not started)"); }
  function previewText(p) {
    return "Next month: " + p.from + " \u2013 " + p.to + ": about " + p.newCards + " new cards (" + p.alreadyOrdered + " already ordered), " +
      p.ordersToLog + " orders to log, " + p.ordersUpdates + " order rows updated" + (p.capped ? " (at least, first pages only)" : "");
  }

  // ids: {info, btn, confirm, cancel, msg, setup?}  (element ids; setup = where to show the "not set up" card)
  function mount(ids, gs, onDone) {
    var doc = root.document, el = {};
    ["info", "btn", "confirm", "cancel", "msg", "setup"].forEach(function (k) { el[k] = ids[k] ? doc.getElementById(ids[k]) : null; });
    var job = null, pending = false, busy = false;
    function say(t, kind) { el.msg.textContent = t; el.msg.className = "msg" + (kind ? " " + kind : ""); }
    function paint(st) { if (el.info) el.info.textContent = infoLine(st); el.btn.textContent = buttonLabel(st); }
    async function refresh() { try { var st = await gs("api_backfillState"); paint(st); job = st.job || null; } catch (e) {} }
    async function run() {
      var prev = null;
      for (var n = 1; ; n++) {
        if (n > 200) throw new Error("Stopped after 200 calls; press the button to continue.");
        var r = await gs("api_backfillStep");
        if (r.state) paint(r.state);
        say(r.message || "", r.finished ? "good" : "");
        if (r.finished) return;
        var cur = JSON.stringify(r.state || null);
        if (cur === prev) throw new Error("Stopped: two identical answers in a row, loading is not advancing.");
        prev = cur;
      }
    }
    function done() { if (typeof onDone === "function") { try { onDone(); } catch (e) {} } }
    el.cancel.onclick = function () { pending = false; el.btn.disabled = false; el.confirm.hidden = true; el.cancel.hidden = true; refresh(); say(""); };
    el.btn.onclick = async function () {
      if (busy) return;
      busy = true; el.btn.disabled = true;
      try {
        if (!job && !pending) {
          say("Checking next month\u2026");
          var p = await gs("api_backfillPreview");
          say(previewText(p));
          pending = true; el.confirm.hidden = false; el.cancel.hidden = false;
        } else if (job) { say("Working\u2026"); await run(); await refresh(); done(); }
      } catch (e) {
        say(e.message, "bad");
        if (el.setup && root.TrackerSetup && root.TrackerSetup.isNoMail(e.message)) root.TrackerSetup.show(el.setup);
        await refresh(); done();
      }
      busy = false; el.btn.disabled = pending;
    };
    el.confirm.onclick = async function () {
      if (busy) return;
      busy = true; el.btn.disabled = true; el.confirm.hidden = true; el.cancel.hidden = true; pending = false;
      try { say("Working\u2026"); await run(); } catch (e) { say(e.message, "bad"); }
      await refresh();
      busy = false; el.btn.disabled = false; done();
    };
    (async function () {
      try { var st = await gs("api_backfillState"); paint(st); job = st.job || null; if (st.last && st.last.message) say("Last run: " + st.last.message); }
      catch (e) { if (el.info) el.info.textContent = "History: " + e.message; }
      el.btn.disabled = false;
    })();
  }

  var api = { buttonLabel: buttonLabel, infoLine: infoLine, previewText: previewText, mount: mount };
  if (typeof module !== "undefined" && module.exports) module.exports = api; else root.TrackerBackfillView = api;
})(typeof window !== "undefined" ? window : this);
