#!/usr/bin/env python3
"""Local dashboard for a new box of records: confirm what's in it, pick the exact Discogs
release for each, add them to the collection, then make the labels.

    .venv/bin/python dashboard.py [--tracker batches/<date>/tracker_releases.csv]

Opens http://127.0.0.1:8765 (this computer only). The box starts from the record tracker:
records marked arrived/paid are pre-ticked (the shipment guess), open orders are listed unticked,
and anything else can be found on Discogs and added. Nothing is added to Discogs until you tick a
record, pick its release and press "Add ticked to Discogs".
"""
import argparse
import csv
import datetime as dt
import json
import os
import re
import subprocess
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import arrivals as A

PORT = A.C.get("service", "dashboard_port")
BATCH = A.BATCHES / dt.date.today().isoformat()
BOX = BATCH / "box.json"
LOCK = threading.Lock()


# ---------- box state ----------
def box_from_tracker(path):
    rows = []
    for r in csv.DictReader(open(path, newline="", encoding="utf-8")):
        if r["status"] not in ("ordered", "arrived", "paid"):
            continue
        m = re.search(r"(\d+)\s*cop", r.get("notes", ""))
        rows.append(dict(key=r["key"], artist=r["artist"], title=r["title"], label=r.get("label", ""),
                         catno=r.get("catno", ""), tracker_status=r["status"],
                         source="shipment guess" if r["status"] != "ordered" else "pending order",
                         include=r["status"] != "ordered", copies=int(m.group(1)) if m else 1,
                         discogs_id="", discogs_title="", note=r.get("notes", ""), result=""))
    rows.sort(key=lambda r: not r["include"])          # shipment guess first, open orders below
    return rows


def load_box(tracker=None):
    if BOX.exists():
        return json.loads(BOX.read_text())
    if not tracker:
        hits = sorted(A.BATCHES.glob("*/tracker_releases.csv"))
        tracker = hits[-1] if hits else None
    return box_from_tracker(tracker) if tracker else []


def save_box(rows):
    BATCH.mkdir(parents=True, exist_ok=True)
    tmp = BOX.with_suffix(".tmp")
    tmp.write_text(json.dumps(rows, indent=1, ensure_ascii=False))
    os.replace(tmp, BOX)


# ---------- Discogs ----------
def norm_cat(s):
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def search(q="", catno=""):
    params = {"type": "release", "per_page": 15}
    if q:
        params["q"] = q
    if catno:
        params["catno"] = catno
    out = []
    for r in A.discogs("/database/search", params=params).get("results", []):
        fmts = r.get("format", [])
        out.append(dict(id=str(r["id"]), title=r.get("title", ""), catno=r.get("catno", ""),
                        year=r.get("year", ""), country=r.get("country", ""), format=", ".join(fmts),
                        vinyl="Vinyl" in fmts, thumb=r.get("thumb", ""),
                        url=f"https://www.discogs.com/release/{r['id']}"))
    out.sort(key=lambda r: not r["vinyl"])
    sure = [r for r in out if r["vinyl"] and catno and norm_cat(r["catno"]) == norm_cat(catno)]
    return {"results": out, "sure": sure[0]["id"] if len(sure) == 1 else ""}


def add_rows(rows):
    """Add every ticked row with a release picked; tops up to `copies` instances, never more."""
    log = []
    for r in rows:
        if not (r.get("include") and r.get("discogs_id")):
            continue
        rid = re.sub(r"\D", "", str(r["discogs_id"]))
        have = len(A.discogs(f"/users/{A.USER}/collection/releases/{rid}").get("releases", []))
        need = max(0, int(r.get("copies") or 1) - have)
        for _ in range(need):
            A.discogs(f"/users/{A.USER}/collection/folders/1/releases/{rid}", method="POST")
        r["result"] = f"added {need}" if need else f"already in collection ({have}x)"
        log.append(f'{r["artist"]} - {r["title"]}: {r["result"]}')
    return log


# ---------- web ----------
class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, body, ctype="application/json", code=200):
        data = body if isinstance(body, bytes) else (
            body.encode() if isinstance(body, str) else json.dumps(body, ensure_ascii=False).encode())
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def body(self):
        return json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")

    def do_GET(self):
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        try:
            if u.path == "/":
                return self.send((A.HERE / "dashboard.html").read_bytes(), "text/html; charset=utf-8")
            if u.path == "/api/box":
                return self.send(load_box(self.server.tracker))
            if u.path == "/api/search":
                return self.send(search(q.get("q", ""), q.get("catno", "")))
            if u.path == "/pdf":
                pdf = (BATCH / A.PDF_NAME)
                return self.send(pdf.read_bytes(), "application/pdf") if pdf.exists() else self.send("no PDF yet", "text/plain", 404)
            self.send("not found", "text/plain", 404)
        except Exception as e:
            self.send({"error": f"{e.__class__.__name__}: {e}"}, code=500)

    def do_POST(self):
        u = urlparse(self.path)
        try:
            with LOCK:
                if u.path == "/api/box":
                    save_box(self.body())
                    return self.send({"ok": True})
                if u.path == "/api/add":
                    rows = self.body()
                    log = add_rows(rows)
                    save_box(rows)
                    return self.send({"log": log, "rows": rows})
                if u.path == "/api/run":
                    ids = [re.sub(r"\D", "", str(r["discogs_id"])) for r in load_box()
                           if r.get("include") and r.get("discogs_id")]
                    since = (dt.date.today() - dt.timedelta(days=60)).isoformat()
                    p = subprocess.run([sys.executable, str(A.HERE / "arrivals.py"), "run", "--since", since,
                                        "--ids", ",".join(ids)], capture_output=True, text=True, cwd=A.HERE)
                    return self.send({"out": p.stdout + p.stderr, "ok": p.returncode == 0,
                                      "pdf": (BATCH / A.PDF_NAME).exists()})
            self.send("not found", "text/plain", 404)
        except Exception as e:
            self.send({"error": f"{e.__class__.__name__}: {e}"}, code=500)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tracker", help="CSV of the tracker's Releases tab (key,status,artist,title,...)")
    ap.add_argument("--no-browser", action="store_true")
    a = ap.parse_args()
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), H)
    srv.tracker = a.tracker
    print(f"dashboard: http://127.0.0.1:{PORT}   (Ctrl-C to stop)")
    if not a.no_browser:
        webbrowser.open(f"http://127.0.0.1:{PORT}")
    srv.serve_forever()


if __name__ == "__main__":
    main()
