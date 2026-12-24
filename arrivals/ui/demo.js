// Loaded first on every page of the demo copy (demo.py), never by the normal app. The buttons for mail, orders and Discogs stay where they
// are, switched off. The server refuses those calls anyway: this only says so before you click.
(function (root) {
  "use strict";
  var NOTE = "Off in this demo copy";
  // one line per page or part of the app; tests/js/demo.test.cjs checks that every button named here still exists
  var OFF = {
    "New releases": ["[data-a=order]", "#sendmode", "#syncBtn", "#syncApply", "#syncNo", "#nmBtn", "#nmConfirm", "#nmCancel"],
    "Orders": ["[data-key][data-next]"],
    "Weekly box": ["button[onclick='save()']", "button[onclick='addToDiscogs()']", "button[onclick='findOther()']", "button[onclick^='lookup(']"],
    "Totals": ["#checkbtn", "#clearbtn", "#confirmbtn", "#mail"],
    "Shop settings": ["#gnew", "#gsave", "#gcancel", "#gaddr", "#gpass", "#lblSave", "#lblPrefix", "#add", "#save", "button.rm"],
    "Settings": ["#check", "#save", "#ytsave", "#token", "#ytkey"],
    "Collection": ["[data-collect]"],
    "Shelves": ["#bcbtn", "[data-dgrefresh]"]
  };
  var SHOW = ["#syncPanel", "#nmPanel"];                    // hidden in the normal app until there is a mailbox: here they are part of the tour
  if (typeof module !== "undefined" && module.exports) { module.exports = { OFF: OFF, SHOW: SHOW, NOTE: NOTE }; return; }

  var doc = root.document, all = [];
  Object.keys(OFF).forEach(function (k) { all = all.concat(OFF[k]); });
  var pick = all.join(",");
  function sweep() {
    doc.querySelectorAll(pick).forEach(function (el) {
      if (!el.disabled) el.disabled = true;
      if (el.title !== NOTE) el.title = NOTE;
      if (!el.hasAttribute("data-demo-off")) el.setAttribute("data-demo-off", "");
    });
    doc.querySelectorAll(SHOW.join(",")).forEach(function (el) { if (el.hidden) el.hidden = false; });
    var bar = doc.querySelector(".sc-nav .sc-brand");
    if (bar && !doc.querySelector(".demo-chip")) {
      bar.insertAdjacentHTML("afterend", '<span class="demo-chip" title="A copy to try out. Mail, orders and Discogs are switched off; everything else works.">Demo</span>');
    }
  }
  var css = doc.createElement("style");
  css.textContent = ".first-run{display:none!important}" +          // "Get started: connect your Gmail": not in a demo
    "[data-demo-off]{opacity:.45!important;cursor:not-allowed!important;filter:saturate(.35)}" +
    ".demo-chip{flex:none;align-self:center;margin:0 8px 0 -4px;padding:2px 8px;border:1px solid currentColor;border-radius:99px;font-size:12px;font-weight:600;opacity:.8}" +
    ".demo-say{position:fixed;left:50%;bottom:24px;transform:translateX(-50%);z-index:2147483000;padding:10px 16px;border-radius:8px;background:#111;color:#fff;font-size:14px}";
  (doc.head || doc.documentElement).appendChild(css);
  new MutationObserver(sweep).observe(doc.documentElement, { childList: true, subtree: true, attributes: true, attributeFilter: ["disabled", "title", "hidden"] });

  // O orders the chosen card in the normal app: here it only says why nothing happens
  root.addEventListener("keydown", function (e) {
    var t = e.target, typing = t && (t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName));
    if (typing || e.metaKey || e.ctrlKey || e.altKey || !/^o$/i.test(e.key) || !doc.querySelector("[data-a=order]")) return;
    e.preventDefault();
    e.stopImmediatePropagation();
    if (e.repeat || doc.querySelector(".demo-say")) return;
    var say = doc.createElement("div");
    say.className = "demo-say";
    say.setAttribute("role", "status");
    say.textContent = "Ordering is off in this demo copy";
    doc.body.appendChild(say);
    setTimeout(function () { say.remove(); }, 2200);
  }, true);
})(typeof window !== "undefined" ? window : this);
