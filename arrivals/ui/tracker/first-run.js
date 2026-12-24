// The first-run guide: a short checklist for a new user (shops, Discogs user, Gmail access). Pure helpers + one insert.
// State is {saved, shops (count), discogsUser, mail (bool)}; nothing from it is ever printed into the card.
(function (root) {
  "use strict";
  var S = "/ui/tracker/settings.html";

  // here = the guide is shown on the settings page itself: then it never says "open Settings".
  function steps(st, here) {
    st = st && typeof st === "object" ? st : {};
    var saved = st.saved === true;
    var shops = typeof st.shops === "number" ? st.shops : 0;
    var duser = typeof st.discogsUser === "string" ? st.discogsUser.trim() : "";
    var where = here ? "" : "In Shop settings, ";
    return [
      { id: "shops", done: saved && shops > 0, href: S + "#shops", title: "Add your shops",
        help: where + (here ? "Press" : "press") + " \"+ Add a shop\", enter the address it mails from and its name, then Save." },
      { id: "discogs", done: saved && duser !== "", href: S + "#duser", title: "Set your Discogs user",
        help: "The name on your Discogs profile. " + (here ? "Type it below and press Save." : "Enter it in Shop settings and press Save.") },
      { id: "gmail", done: st.mail === true, href: S + "#gmailbox", title: "Connect your Gmail",
        help: "Make an app password at myaccount.google.com/apppasswords (not your Google password; 2-step verification must be on), paste it under Gmail access and press Save and test." }
    ];
  }
  function remaining(st) { return steps(st, false).filter(function (s) { return !s.done; }).length; }
  function shouldShow(st) { return remaining(st) > 0; }

  function html(st, here) {
    if (!shouldShow(st)) return "";
    var left = remaining(st);
    var li = steps(st, here).map(function (s) {
      return '<li data-done="' + s.done + '" style="margin:6px 0"><a href="' + s.href + '"><b>' + (s.done ? "✓ " : "") + s.title + "</b></a>" +
        (s.done ? "" : '<div style="color:var(--mute,#aaa);font-size:14px">' + s.help + "</div>") + "</li>";
    }).join("");
    return '<section class="setup-card first-run" role="note" style="border:1px solid var(--acc,#5CD0C8);border-radius:10px;padding:12px 16px;margin:8px 0;max-width:70ch;background:var(--card,#1d1a17)">' +
      '<h2 style="margin:0 0 6px;font-size:17px">Get started <span style="font-weight:400;font-size:14px">(' + left + (left === 1 ? " step left)" : " steps left)") + "</span></h2>" +
      '<ol style="margin:0;padding-left:20px">' + li + "</ol>" +
      '<p style="margin:8px 0 0;color:var(--mute,#aaa);font-size:14px">Then press "Check for new mail" on the New releases page. It shows what it found and adds nothing until you confirm.</p></section>';
  }
  function show(el, st, here) {
    if (!el || !shouldShow(st) || (el.querySelector && el.querySelector(".first-run"))) return false;
    el.insertAdjacentHTML("afterbegin", html(st, here));
    return true;
  }

  var KEY = "us_seen_settings";
  function seenSettings(store) { try { return !!store && store.getItem(KEY) === "1"; } catch (e) { return false; } }
  function markSeen(store) { try { if (store) store.setItem(KEY, "1"); } catch (e) {} }
  // A brand-new user (api_list says setup:true) lands on Settings the first time; once Settings was opened, never again.
  // Only when the browser can really remember it: if storage is blocked we would bounce the user on every visit.
  function canRemember(store) {
    try { if (!store) return false; store.setItem("us_probe", "1"); var ok = store.getItem("us_probe") === "1"; if (store.removeItem) store.removeItem("us_probe"); return ok; } catch (e) { return false; }
  }
  function goToSettings(listResult, seen, store) { return !!listResult && listResult.setup === true && !seen && (store === undefined || canRemember(store)); }

  var api = { canRemember: canRemember, seenSettings: seenSettings, markSeen: markSeen, goToSettings: goToSettings, steps: steps, remaining: remaining, shouldShow: shouldShow, html: html, show: show };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.TrackerFirstRun = api;
})(typeof window !== "undefined" ? window : this);
