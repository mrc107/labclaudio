// The first-run card: "Email access is not set up yet". Shown when api_list says setup:true, or when any call answers with that message.
// No password field here: it lives in Settings > Gmail access (an app password kept in the macOS Keychain).
(function (root) {
  "use strict";
  var MESSAGE = "Email access is not set up yet";
  var TEXT = "Add your Gmail app password in Shop settings, under \"Gmail access\" (it is kept in the macOS Keychain). Until then nothing is read from or sent to your mailbox: " +
    "soundClaudio shows what is already in it, and anything that needs email says so instead of failing.";

  function isNoMail(text) { return String(text == null ? "" : text).toLowerCase().indexOf(MESSAGE.toLowerCase()) >= 0; }
  function shouldShow(listResult) { return !!(listResult && listResult.setup === true); }
  function html() {
    return '<section class="setup-card" role="note" style="border:1px solid var(--acc,#ff6a1a);border-radius:10px;padding:12px 16px;margin:8px 0;max-width:70ch;background:var(--card,#1d1a17)">' +
      '<h2 style="margin:0 0 6px;font-size:17px">' + MESSAGE + "</h2><p style=\"margin:0\">" + TEXT + "</p></section>";
  }
  function show(el) {
    if (!el || (el.querySelector && el.querySelector(".setup-card"))) return false;
    el.insertAdjacentHTML("afterbegin", html());
    return true;
  }

  var api = { MESSAGE: MESSAGE, TEXT: TEXT, isNoMail: isNoMail, shouldShow: shouldShow, html: html, show: show };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.TrackerSetup = api;
})(typeof window !== "undefined" ? window : this);
