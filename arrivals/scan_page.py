"""Data for the public scan page (the QR label): one random token per record, and the few fields that may go online.

Pure helpers, no network. The worker side (PUT /api/scan/<token>, GET /s/<token>) is a separate task.
Public fields only: label, artist, title, and per track: position, title, BPM. Never the Discogs id, catalogue number,
BPM source, file paths or anything from Rekordbox.
"""
import csv
import os
import secrets
import tempfile
from pathlib import Path

ALPHABET = "abcdefghijklmnopqrstuvwxyz234567"     # base32, lower case: easy to type and QR-friendly
TOKEN_LEN = 10                                     # 32**10 = 2**50 possibilities: not guessable
TEXT_MAX = 120
TRACKS_MAX = 60                                  # the worker refuses more; BPM outside BPM_RANGE is sent as "unknown"
BPM_RANGE = (20, 400)
HEADER = ["discogs_id", "token"]


class TokenStore:
    """discogs_id -> token, kept in a small CSV. A token is minted once and never changes, so a reprint carries the same QR."""

    def __init__(self, path):
        self.path = Path(path)

    def _load(self):
        if not self.path.exists():
            return {}
        with open(self.path, newline="", encoding="utf-8") as fh:
            rd = csv.reader(fh)
            if next(rd, None) != HEADER:
                raise ValueError(f"{self.path} is not a scan token file; not touching it")
            return {row[0]: row[1] for row in rd if len(row) == 2}

    def _save(self, m):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=self.path.name + ".", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", newline="", encoding="utf-8") as fh:
                w = csv.writer(fh)
                w.writerow(HEADER)
                w.writerows(sorted(m.items()))
            os.replace(tmp, self.path)             # atomic: a crash never leaves half a file
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise

    def token_for(self, discogs_id):
        m = self._load()
        key = str(discogs_id).strip()
        if key not in m:
            used = set(m.values())
            while True:
                t = "".join(secrets.choice(ALPHABET) for _ in range(TOKEN_LEN))
                if t not in used:
                    break
            m[key] = t
            self._save(m)
        return m[key]


def _text(v):
    return " ".join(str(v or "").split())[:TEXT_MAX]


def _bpm(v):
    return float(v) if v is not None and BPM_RANGE[0] <= v <= BPM_RANGE[1] else None   # nan fails both comparisons


def payload(rows, overrides):
    """The public JSON for one release: rows = its tracks.csv/records rows, overrides = bpm_overrides. Same BPM as the printed label."""
    import arrivals as A                           # imported here: the helpers above stay usable without the whole app
    first = rows[0] if rows else {}
    tracks = [{"pos": _text(t["pos"]), "title": _text(t["track"]), "bpm": _bpm(t["bpm"])}
              for t in A.effective_tracks(rows, overrides)][:TRACKS_MAX]
    return {"label": _text(first.get("label")), "artist": _text(first.get("artist")),
            "title": _text(first.get("release")), "tracks": tracks}


def url(base, token):
    return base.rstrip("/") + "/s/" + token
