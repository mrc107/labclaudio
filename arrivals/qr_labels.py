"""The QR label: one small label per record. Its QR opens the public scan page (<base>/s/<token>), which shows label and BPM.
Separate from the info label (that one keeps its Discogs QR). Vector QR, error level M, drawn on the same canvas as the other
labels (printpage.label_canvas), so size, turning and print presets are the same.
Usage: python3 arrivals/qr_labels.py --ids 51366,2 --out qr.pdf [--push]     (no --out = dry run: shows what would be made)"""
import argparse
import csv
import os
import sys
import tempfile
from pathlib import Path

MM = 72 / 25.4
TEXT_MAX = 60


def qr_matrix(url):
    import segno
    return [[bool(v) for v in row] for row in segno.make(url, error="m", boost_error=False).matrix]


def draw_modules(c, matrix, x, y, size):
    """Black modules as vector rectangles (horizontal runs merged), the matrix filling the square (x, y, size, size)."""
    n = len(matrix)
    mod = size / n
    c.setFillColorRGB(0, 0, 0)
    for r, row in enumerate(matrix):
        py = y + size - (r + 1) * mod
        i = 0
        while i < n:
            if row[i]:
                j = i
                while j < n and row[j]:
                    j += 1
                c.rect(x + i * mod, py, (j - i) * mod, mod, stroke=0, fill=1)
                i = j
            else:
                i += 1


def layout(w, h, n_modules, quiet=3):
    """Where the QR goes on a w x h (points) label: left, centred, as large as the height allows, whole modules (the quiet zone is blank paper)."""
    margin = 1.5 * MM
    side = h - 2 * margin
    mod = side / (n_modules + 2 * quiet)
    qr = mod * n_modules
    return {"x": margin + quiet * mod, "y": (h - qr) / 2, "qr": qr, "module": mod, "text_x": margin + side + 2 * MM}


def _fit(s, limit=TEXT_MAX):
    s = " ".join(str(s or "").split())
    return s if len(s) <= limit else s[: limit - 1] + "…"


def draw_label(c, url, artist, title, w, h):
    m = qr_matrix(url)
    L = layout(w, h, len(m))
    draw_modules(c, m, L["x"], L["y"], L["qr"])
    c.setFillColorRGB(0, 0, 0)
    room = w - L["text_x"] - 2 * MM
    y = h - 8 * MM
    for text, size, font in ((artist, 9, "Helvetica-Bold"), (title, 8, "Helvetica")):
        s = _fit(text)
        while len(s) > 1 and c.stringWidth(s, font, size) > room:
            s = _fit(s, len(s) - 2)
        c.setFont(font, size)
        c.drawString(L["text_x"], y, s)
        y -= 4.5 * MM
    foot = "Scan: label & BPM"
    while len(foot) > 4 and c.stringWidth(foot, "Helvetica", 6.5) > room:
        foot = foot[:-2].rstrip(" &") + "…"                 # narrow labels: shorten the footer instead of running off the edge
    c.setFont("Helvetica", 6.5)
    c.drawString(L["text_x"], 4 * MM, foot)


def urls_for(ids, tokens, base):
    if not base:
        raise ValueError("no scan address: set [scan] base_url in labclaudio.toml")
    import scan_page as SP
    return [SP.url(base, tokens.token_for(i)) for i in ids]


def make_pdf(items, out, w_mm, h_mm):
    """items = [(url, artist, title)] -> one label per item at out (written to a .tmp first, then renamed)."""
    from printpage import label_canvas
    out = Path(out)
    fd, tmp = tempfile.mkstemp(dir=out.parent, prefix=out.name + ".", suffix=".tmp")
    os.close(fd)
    try:
        c = label_canvas(tmp, w_mm * MM, h_mm * MM)
        for url, artist, title in items:
            draw_label(c, url, artist, title, w_mm * MM, h_mm * MM)
            c.showPage()
        c.save()
        os.replace(tmp, out)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return out


def main(argv=None):
    import arrivals as A
    import labclaudio_config as C
    import scan_page as SP
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--ids", required=True, help="Discogs release ids, comma separated")
    ap.add_argument("--out", help="PDF to write; without it nothing is written (dry run)")
    ap.add_argument("--push", action="store_true", help="also send each record's public data to the scan page")
    a = ap.parse_args(argv)
    ids = [i.strip() for i in a.ids.split(",") if i.strip()]
    base = C.get("scan", "base_url")
    recs = C.newest_records()
    if not recs:
        sys.exit("no records file found")
    with open(recs, newline="", encoding="utf-8") as fh:
        by = {}
        for r in csv.DictReader(fh):
            by.setdefault(r["discogs_id"], []).append(r)
    missing = [i for i in ids if i not in by]
    if missing:
        sys.exit(f"not in the records file: {', '.join(missing)}")
    tokens = SP.TokenStore(Path(C.DATA) / "arrivals" / "scan_tokens.csv")
    if not base:
        sys.exit("no scan address: set base_url under [scan] in labclaudio.toml")
    dry = not (a.out or a.push)
    urls = [SP.url(base, "<token>")] * len(ids) if dry else urls_for(ids, tokens, base)
    items = [(u, by[i][0]["artist"], by[i][0]["release"]) for u, i in zip(urls, ids)]
    fmt = C.label_format()
    print(f"{len(items)} QR label(s), {fmt['width']}x{fmt['height']} mm" + ("  [dry run: nothing written, no tokens made, nothing sent]" if dry else ""))
    for (u, ar, ti), i in zip(items, ids):
        print(f"  {i}: {ar} - {ti}  ->  {u}")
    if a.push:
        import scan_push as PP
        key = os.environ.get("LABCLAUDIO_SCAN_KEY") or _keychain_key()
        p = PP.Pusher(base, key, Path(C.DATA) / "arrivals")
        ov = A.load_overrides()
        if not key:
            sys.exit("no push key: set LABCLAUDIO_SCAN_KEY or the Keychain item soundclaudio-scan-push-key. Nothing sent, no PDF written.")
        results = {}
        for i in ids:
            results[i] = p.push(by[i], ov)
            print(f"  push {i}: {results[i]}" + (f" ({p.last_error})" if results[i] == "failed" else ""))
        if any(v == "failed" for v in results.values()):
            sys.exit("some pushes failed: no PDF written, so no label points at a missing page. Run again.")
    if a.out:
        print("wrote", make_pdf(items, a.out, fmt["width"], fmt["height"]))


def _keychain_key():
    import subprocess
    r = subprocess.run(["security", "find-generic-password", "-s", "soundclaudio-scan-push-key", "-w"], capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else ""


if __name__ == "__main__":
    main()
