# Add to Bandcamp cart (Shelves)

**What it does.** On the Shelves page, the toolbar button **Add to Bandcamp cart** takes the releases you selected (or, with nothing
selected in Releases / Tracks, the releases your filters show), finds their album pages on Bandcamp, and puts them in your
Bandcamp cart. **Nothing is ever bought.** The helper only presses *Buy Digital Album* (which just opens Bandcamp's own purchase
dialog) and *Add to cart*. You open the cart on bandcamp.com and check out yourself.

## How it works

1. **Look-up** - `GET /shelves/bandcamp?ids=a,b` (`arrivals/labels_server.py` + `arrivals/bandcamp_lookup.py`). For each Discogs
   release it reads the release's artist and label pages on Discogs, takes the `*.bandcamp.com` sites listed there, reads each
   site's `/music` page and matches the album by title (`bandcamp_album(d, page=True)`). Bandcamp's own search is behind a bot
   check, so it is not used. Answers are cached in `<data>/shelf/bandcamp_cache.json` (a found URL for good, a "not on
   Bandcamp" for 30 days; a failed lookup is never cached). Requests are paced (at most one Bandcamp request a second, Discogs
   1.1 s), with the app's own User-Agent (`labClaudio/1.0 +local`, no personal data). Only this app's own pages may call it.
2. **Confirmation** - the dialog lists what was found and what was not, and says again that nothing is bought.
3. **In the Mac app** - `macapp/bandcamp_cart.py` opens one extra window, **Bandcamp cart**, on bandcamp.com and goes through the
   albums one by one: load page -> inject `macapp/bandcamp_cart.js` -> press *Buy Digital Album* -> if a name-your-price box
   appears type the album's default (else minimum) price -> press *Add to cart* -> check that the cart count went up.
   Between albums it waits 2 s. The dialog shows progress and a result per release.
4. **In a plain browser** - the album pages open in new tabs, 10 at a time ("Open the next 10"); you press the buttons yourself.

## Results per release

| Result | Meaning |
|---|---|
| added to cart | the cart count on the page went up |
| already in cart | the count did not change but the side cart already names the album |
| not on Bandcamp | no Bandcamp page found through Discogs (also: not found, Discogs does not know the release) |
| skipped | only vinyl / CD (physical), a free download, or you already own it |
| needs login | Bandcamp sent the window to its login page and you did not log in |
| failed | page did not load, no recognisable buy button, dialog did not open, or the cart did not change (check the cart yourself) |

## Login and human checks

Log in to Bandcamp **in the Bandcamp cart window** (the first time the run pauses and says so, and shows the login page).
Press **Continue** in the Shelves dialog afterwards. "Continue" without logging in adds to a guest cart; whether Bandcamp
merges a guest cart into your account on login is **not verified**. A "verify you are human" page pauses the run the same
way. Our code never reads, stores or sends cookies or credentials; the web view talks to Bandcamp with its own session.
You stay logged in after closing the cart window or quitting the app, until you log out on Bandcamp or Bandcamp ends the login itself.
The login is kept by the Mac's web view, for this app only. Other sites are forgotten each time the app starts (`macapp/webdata.py`).

## Safety rules built in

* The injected script clicks a button only if its text is exactly *Buy/Pre-order Digital Album/Track* or *Add to cart* (and the
  latter is bound to Bandcamp's `addToCart`). Check out, PayPal, Buy Now, gift, download, login buttons are refused (tested).
* Only plain `https://<name>.bandcamp.com/album|track/<slug>` URLs are ever loaded; anything else is refused.
* The page must confirm (`confirmed=true`) before the app side starts; only one run at a time; **Stop** ends it before the next album.
* The price typed is the album's own default or minimum price, never more.

## Limits (read before relying on it)

* **Fragile by nature.** It drives Bandcamp's page markup (`li.buyItem.digital ... button`, `#userPrice`,
  `.cart-button-wrapper button` bound to `addToCart`, the cart count in `[data-test=mb-cart]`). When Bandcamp changes its pages
  the result is "failed / not recognised", never a guess. `macapp/tests/js/` holds the saved markup; re-save a page and re-run
  `node --test macapp/tests/js` to see what broke. Bandcamp's Content-Security-Policy forbids `eval`, so the helper uses
  `window.run_js` (not `evaluate_js`).
* **Currency and price.** The price entered is in the seller's currency as the dialog shows it (a comma or point is kept as
  the dialog formats it). Name-your-price albums are added at their default price, not at 0.
* **Physical-only releases are skipped**, as are free downloads and releases you already own.
* Only releases whose artist or label lists a `*.bandcamp.com` site on Discogs are found; custom domains (shop.example.com
  pages that use Bandcamp) are not. Title matching is by album name, so a different release with the same name can match.
* The add-to-cart step itself has been tested against Bandcamp's real page up to (not including) the final press, and against a
  scripted fake for the whole sequence; the final press and the cart-count check on the live site are the first thing to look at
  if a run reports failures.
* One helper window per app run; closing it stops the run.
