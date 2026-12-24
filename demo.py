"""The demo copy: the whole app with someone's records in it, where nothing can reach a mailbox, a shop or a Discogs account.

On only when LABCLAUDIO_DEMO=1 (set by the demo app's own start script, never by the normal app). Three things follow:
  * the server refuses every call that is not on the lists below, so a new address is off until someone adds it here;
  * Discogs is answered from the files that came with the copy, and writing to it is refused;
  * every page gets /ui/demo.js, which shows the buttons for mail and orders but switches them off.
prepare() puts the records in a folder of their own the first time the demo opens. Standard library only.
"""
import json
import os
import re
import shutil
from pathlib import Path

ON = os.environ.get("LABCLAUDIO_DEMO") == "1"
NOTE = "Off in this demo copy"
PORT = 8777                             # never 8766: a real soundClaudio on the same Mac must not notice the demo

# What works. Everything else is refused.
POSTS = {"/tracker/api", "/labels", "/bpm/analyze", "/bpm/save", "/rpm/save", "/pairings",
         "/shelves/layout", "/shelves/plan", "/shelves/move", "/shelves/undo", "/shelves/digital/exclude"}
TRACKER = {"api_list", "api_sources", "api_act", "api_tracker", "api_refreshRelease", "arr_box", "arr_reset", "arr_digital", "arr_prices", "tot_data",
           "api_getSettings", "api_backfillState", "api_mailStatus", "api_syncStatus", "api_getLabelPrefix"}
CARD_ACTIONS = {"skip", "wishlist", "reopen"}           # api_act: "order" is not one of them


class Off(RuntimeError):
    def __init__(self, note=NOTE):
        super().__init__(note)


def post_off(path):
    return ON and path not in POSTS


def tracker_off(body):
    """Is this {fn, args} for POST /tracker/api refused in the demo?"""
    if not ON:
        return False
    fn, args = (body.get("fn"), body.get("args")) if isinstance(body, dict) else (None, None)
    if not isinstance(fn, str) or fn not in TRACKER:
        return True
    if fn != "api_act":
        return False
    return not (isinstance(args, list) and len(args) >= 2 and isinstance(args[1], str) and args[1] in CARD_ACTIONS)


def page(html):
    """The HTML of a page with the demo script as the first thing it loads (bytes in, bytes out)."""
    return re.sub(rb"<head[^>]*>", lambda m: m.group(0) + b'<script src="/ui/demo.js"></script>', html, count=1) if ON else html


def discogs(path, method="GET", data=None):
    """What Discogs would say, from the copy's own files. Raises Off for anything they do not hold, and for every change."""
    if method != "GET":
        raise Off()
    data = Path(data)

    def release(rid):
        try:
            return json.loads((data / "arrivals" / "art_cache" / f"{rid}.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise Off() from None
    m = re.fullmatch(r"/releases/(\d+)", path)
    if m:
        return release(m.group(1))
    m = re.fullmatch(r"/users/[^/]*/collection/releases/(\d+)", path)
    if m:
        try:
            items = json.loads((data / "arrivals" / "collection_cache.json").read_text(encoding="utf-8")).get("items", [])
        except (OSError, ValueError):
            items = []
        it = next((i for i in items if str(i.get("id")) == m.group(1)), None)
        if it is None:
            return {"releases": []}
        rel = release(m.group(1))
        return {"releases": [{"id": int(m.group(1)), "instance_id": 1, "folder_id": 1, "rating": 0, "notes": [], "date_added": it.get("added") or "",
                              "basic_information": {k: rel.get(k) or [] for k in ("labels", "artists", "formats", "genres", "styles")} | {
                                  "title": rel.get("title", ""), "year": rel.get("year", 0)}}]}
    if re.fullmatch(r"/users/[^/]*/collection/folders/0/releases", path):          # "what is new since the last labels?": nothing
        return {"releases": [], "pagination": {"page": 1, "pages": 1, "items": 0}}
    if re.fullmatch(r"/users/[^/]*/collection/fields", path):
        return {"fields": []}
    raise Off()


def prepare(seed, home=None):
    """The demo's own folder, filled from `seed` the first time. Each build has its own (named after the build), so a newer demo never
    mixes with an older one and nothing is overwritten. -> that folder ("data" and "tracker.db" are in it)."""
    seed, home = Path(seed), Path(home or Path.home())
    stamp = (seed / "BUILD").read_text(encoding="utf-8").strip()
    if not re.fullmatch(r"[0-9A-Za-z-]{1,40}", stamp):
        raise ValueError("the demo's build name is damaged")
    dest = home / f"demo-{stamp}"
    if not dest.is_dir():
        home.mkdir(parents=True, exist_ok=True)
        tmp = home / f".demo-{stamp}.{os.getpid()}.tmp"
        try:
            shutil.copytree(seed, tmp)
            os.replace(tmp, dest)                        # the whole folder or none of it
        except BaseException:                            # a full disk: do not leave half a copy behind
            shutil.rmtree(tmp, ignore_errors=True)
            raise
    return dest
