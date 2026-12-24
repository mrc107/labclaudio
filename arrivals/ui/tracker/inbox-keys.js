// Pure helpers for the Inbox page (site/index.html): which key does what, the shortcuts setting, and colour contrast.
// No DOM access here, so tests/inbox.test.js can run them with `node --test`.
// Browser: loaded with <script src="inbox-keys.js">, exposes window.InboxKeys. Node: require('../site/inbox-keys.js').
(function (root) {
  'use strict';

  // Keys a slider uses natively (moving the thumb). The page must never take them from a focused slider.
  const SLIDER_KEYS = ['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown', 'Home', 'End', 'PageUp', 'PageDown'];

  // What kind of element has the focus. `t` is a plain description: { tag, type, isCard, isTrack, editable }.
  function targetKind(t) {
    t = t || {};
    const tag = String(t.tag || '').toLowerCase(), type = String(t.type || '').toLowerCase();
    if (t.editable || tag === 'textarea' || tag === 'select') return 'text';
    if (tag === 'input') return type === 'range' ? 'slider' : ['button', 'checkbox', 'radio', 'submit', 'reset'].includes(type) ? 'control' : 'text';
    if (tag === 'button' || tag === 'a' || tag === 'summary') return 'control';
    if (t.isTrack) return 'track';
    if (t.isCard) return 'card';
    return 'page';
  }

  // Shortcut letters/keys and the action names the page maps them to.
  const LETTERS = { j: 'next-card', k: 'prev-card', o: 'order', w: 'wishlist', s: 'skip', x: 'skip', u: 'undo',
    '+': 'pitch-up', '=': 'pitch-up', '-': 'pitch-down', '0': 'pitch-reset' };
  const NAV = { ArrowLeft: 'seek-back', ArrowRight: 'seek-fwd', ArrowUp: 'prev-track', ArrowDown: 'next-track' };

  // keyAction({ key, meta, ctrl, alt, target, mode, shortcutsOn }) -> action name, or null to leave the key alone
  // (null means: no preventDefault, the browser does its normal thing).
  function keyAction(ev) {
    const key = ev.key, kind = targetKind(ev.target);
    if (ev.mode !== 'inbox' || ev.meta || ev.ctrl || ev.alt) return null;
    if (kind === 'text') return null;                                     // typing in the search box etc.
    if (kind === 'slider' && (SLIDER_KEYS.includes(key) || key === 'Enter' || key === ' ')) return null;
    if ((kind === 'control' || kind === 'track') && (key === 'Enter' || key === ' ')) return null;   // native button/link activation; track rows have their own handler
    if (key === 'Enter') return kind === 'card' || kind === 'page' ? 'open' : null;  // opening a card is an activation, not a shortcut: works with shortcuts off
    if (!ev.shortcutsOn) return null;                                     // WCAG 2.1.4: everything else can be switched off
    if (key === ' ') return 'play';
    if (NAV[key]) return NAV[key];
    return LETTERS[key] || LETTERS[String(key || '').toLowerCase()] || null;
  }

  // The shortcuts setting as stored in localStorage ('0' = off). Default: on, as before.
  const shortcutsFromStorage = v => v !== '0';
  const shortcutsToStorage = on => on ? '1' : '0';

  // Order from the keyboard: with "Send directly" on, an email order needs a second press. Web orders only open the shop page.
  const orderNeedsConfirm = (sendOrders, orderVia) => !!sendOrders && orderVia !== 'web';

  // "Send directly" as the page shows and uses it: never on for a touch device (the backend also gets draftOnly, see api_act).
  const sendOnDevice = (serverSend, touch) => !!serverSend && !touch;

  // WCAG 2.x contrast ratio between two #rrggbb colours.
  function luminance(hex) {
    const h = String(hex).replace('#', '');
    const c = [0, 2, 4].map(i => parseInt(h.slice(i, i + 2), 16) / 255).map(v => v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4));
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
  }
  function contrast(a, b) {
    const x = luminance(a), y = luminance(b);
    return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05);
  }

  const api = { targetKind, keyAction, shortcutsFromStorage, shortcutsToStorage, orderNeedsConfirm, sendOnDevice, contrast, SLIDER_KEYS };
  if (typeof module === 'object' && module.exports) module.exports = api; else root.InboxKeys = api;
})(this);
