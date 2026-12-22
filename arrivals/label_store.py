#!/usr/bin/env python3
"""Label store: one finished label PDF per release, reused until something the label shows has changed.

    labels_store/<format>/<release id>.pdf   the label exactly as the generator drew it
    labels_store/<format>/<release id>.fp    fingerprint it was drawn from (written after the PDF, so a half-written label never counts)

A label is reused only if its fingerprint still matches: the release's track rows (BPM included), its label / catalogue number, the
33/45 side speeds, the label sheet, the format and the generator code. Anything else = it is drawn again. Selected labels are put together
in shelf order by merge_pdfs(), a small PDF merger for the simple files reportlab writes (standard library only; the app's own Python
has no PDF library). It refuses files it does not understand, and the caller then falls back to rendering everything as before.
"""
import hashlib
import json
import os
import re
from pathlib import Path

VERSION = 1                                            # bump to throw every stored label away (e.g. after a change in how they are made)


# ---------- fingerprint ----------
def code_hash(dirs):
    """Hash of every *.py in the given folders: generator code changes -> every stored label is stale."""
    h = hashlib.sha256()
    for d in dirs:
        for p in sorted(Path(d).glob("*.py")):
            h.update(p.name.encode())
            h.update(p.read_bytes())
    return h.hexdigest()


def file_hash(path):
    if not path or not Path(path).is_file():
        return "none"
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def context(root, fmt, sheet, extra_code_dirs=(), rpm_file=None):
    """What every label of this format shares: format, generator code, label sheet, side speeds of 33/45 releases."""
    root = Path(root)
    dirs = [root / fmt["release_dir"], root / "sandbox", root / "arrivals", *extra_code_dirs]
    rpm = {}
    rp = Path(rpm_file) if rpm_file else root / "rpm_sides.csv"
    if rp.is_file():
        for line in rp.read_text(encoding="utf-8").splitlines()[1:]:
            rid, _, rest = line.partition(",")
            rpm.setdefault(rid.strip(), []).append(rest.strip())
    return dict(v=VERSION, fmt={k: fmt[k] for k in sorted(fmt) if isinstance(fmt[k], (str, int, float, bool))},
                code=code_hash([d for d in dirs if d.is_dir()]), sheet=file_hash(sheet), rpm=rpm)


def fingerprint(rid, rows, ctx):
    """rows = the release's track rows (list of dicts, as written to tracks.csv)."""
    shared = {k: v for k, v in ctx.items() if k != "rpm"}
    blob = json.dumps([shared, ctx["rpm"].get(rid, []), [[str(r.get(c, "")) for c in sorted(r)] for r in rows]],
                      sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


# ---------- the store ----------
class Store:
    def __init__(self, root, fmt_name):
        self.dir = Path(root) / "labels_store" / fmt_name

    def pdf(self, rid):
        return self.dir / f"{rid}.pdf"

    def has(self, rid, fp):
        p, f = self.pdf(rid), self.dir / f"{rid}.fp"
        try:
            return f.read_text().strip() == fp and p.stat().st_size > 0 and p.read_bytes()[:5] == b"%PDF-"
        except OSError:
            return False

    def put(self, rid, src, fp):
        """Copy a finished label in (atomic: temp file, then rename); the fingerprint goes last."""
        self.dir.mkdir(parents=True, exist_ok=True)
        tmp = self.dir / f"{rid}.pdf.tmp"
        tmp.write_bytes(Path(src).read_bytes())
        os.replace(tmp, self.pdf(rid))
        ftmp = self.dir / f"{rid}.fp.tmp"
        ftmp.write_text(fp)
        os.replace(ftmp, self.dir / f"{rid}.fp")


# ---------- PDF merging (classic xref files from reportlab only) ----------
def _parse(path):
    return _parse_bytes(Path(path).read_bytes(), Path(path).name)


def _parse_bytes(data, name):
    """-> (objects {id: bytes between 'obj' and 'endobj'}, root id, info id or None). Raises ValueError for anything unusual."""
    path = name
    if not data.startswith(b"%PDF-") or any(x in data for x in (b"/ObjStm", b"/Type /XRef", b"/Encrypt")):
        raise ValueError(f"{path}: not a plain PDF")
    m = list(re.finditer(rb"startxref\s+(\d+)\s+%%EOF", data))
    if not m:
        raise ValueError(f"{path}: no startxref")
    xpos = int(m[-1].group(1))
    if data[xpos:xpos + 4] != b"xref":
        raise ValueError(f"{path}: xref is not a classic table")
    tpos = data.index(b"trailer", xpos)
    tok, offs, i = data[xpos + 4:tpos].split(), {}, 0
    while i < len(tok):
        start, count = int(tok[i]), int(tok[i + 1])
        i += 2
        for k in range(count):
            off, _gen, flag = int(tok[i]), tok[i + 1], tok[i + 2]
            i += 3
            if flag == b"n":
                offs[start + k] = off
    trailer = data[tpos:data.index(b"startxref", tpos)]
    root = int(re.search(rb"/Root\s+(\d+) 0 R", trailer).group(1))
    info = re.search(rb"/Info\s+(\d+) 0 R", trailer)
    order = sorted(offs.items(), key=lambda kv: kv[1])
    objs = {}
    for n, (oid, off) in enumerate(order):
        end = order[n + 1][1] if n + 1 < len(order) else xpos
        body = re.sub(rb"^\s*\d+ \d+ obj\s?", b"", data[off:end])
        objs[oid] = re.sub(rb"\s*endobj\s*$", b"", body)
    return objs, root, int(info.group(1)) if info else None


def _split(body):
    """(dictionary part, stream part): references are renumbered in the first only; stream bytes are never touched."""
    m = re.search(rb">>\s*stream\r?\n", body)
    return (body[:m.start() + 2], body[m.start() + 2:]) if m else (body, b"")


def merge_pdfs(paths, out):
    """Put the pages of the given one-label PDFs into one PDF, in the order given (a path may repeat = several copies)."""
    objs, pages, nxt = {}, [], 3                          # object 1 = catalog, 2 = page tree, the rest follow
    cache = {}
    for path in paths:
        if path not in cache:
            cache[path] = _parse(path)
        src, root, info = cache[path]
        base = nxt - 1
        ref = lambda m, b=base: b"%d 0 R" % (int(m.group(1)) + b)
        cat = src[root]
        pt = int(re.search(rb"/Pages\s+(\d+) 0 R", cat).group(1))
        kids = [int(k) for k in re.findall(rb"(\d+) 0 R", re.search(rb"/Kids\s*\[(.*?)\]", src[pt], re.S).group(1))]
        for k in kids:
            if b"/Kids" in src[k]:
                raise ValueError("nested page tree")
        for oid, body in src.items():
            if oid in (root, pt, info):
                continue
            head, stream = _split(body)
            head = re.sub(rb"(\d+) 0 R", ref, head)
            if oid in kids:
                head = re.sub(rb"/Parent\s+\d+ 0 R", b"/Parent 2 0 R", head)
                pages.append(oid + base)
            objs[oid + base] = head + stream
        nxt = base + max(src) + 1
    buf = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offs = {}
    final = {1: b"<< /Type /Catalog /Pages 2 0 R >>",
             2: b"<< /Type /Pages /Count %d /Kids [%s] >>" % (len(pages), b" ".join(b"%d 0 R" % p for p in pages))}
    final.update(objs)
    for oid in sorted(final):
        offs[oid] = len(buf)
        buf += b"%d 0 obj\n" % oid + final[oid].strip(b"\r\n") + b"\nendobj\n"
    size = max(final) + 1
    xpos = len(buf)
    buf += b"xref\n0 %d\n0000000000 65535 f \n" % size
    for oid in range(1, size):
        buf += (b"%010d 00000 n \n" % offs[oid]) if oid in offs else b"0000000000 65535 f \n"
    buf += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (size, xpos)
    n = len(_parse_pages(_parse_bytes(bytes(buf), "merged")))      # check the result before anything is written
    if n != len(pages) or len(pages) < len(paths):
        raise ValueError(f"merge check failed ({n} pages found, {len(paths)} labels given)")
    # written in place (same file, no rename): the renderer container shares this folder and keeps the old file's identity
    Path(out).write_bytes(bytes(buf))
    return len(pages)


def _parse_pages(parsed):
    objs, root, _ = parsed
    pt = int(re.search(rb"/Pages\s+(\d+) 0 R", objs[root]).group(1))
    return re.findall(rb"(\d+) 0 R", re.search(rb"/Kids\s*\[(.*?)\]", objs[pt], re.S).group(1))


def assemble(store, rids, out):
    """The labels of rids, in that order, as one PDF at `out`."""
    return merge_pdfs([store.pdf(r) for r in rids], out)
