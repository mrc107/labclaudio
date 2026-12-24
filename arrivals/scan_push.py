"""Push each release's public data to the worker (PUT /api/scan/<token>), so its QR page shows label and BPM.

The Mac stays the source of truth: the worker only holds a copy. Safe to run again and again: a release is sent only when its
payload changed since the last successful push (hash kept in scan_pushed.json next to the token file). A failure sends nothing,
remembers nothing, and is retried on the next run. Standard library only.
"""
import hashlib
import http.client
import json
import os
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

import scan_page as SP

STATE = "scan_pushed.json"
TOKENS = "scan_tokens.csv"


class Pusher:
    def __init__(self, base, key, folder, timeout=15):
        self.base, self.key, self.timeout = (base or "").rstrip("/"), key or "", timeout
        self.folder = Path(folder)
        self.tokens = SP.TokenStore(self.folder / TOKENS)
        self.state_path = self.folder / STATE
        self.last_error = ""

    def _state(self):
        try:
            return json.loads(self.state_path.read_text())
        except (OSError, ValueError):
            return {}

    def _save(self, st):
        self.folder.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.folder, prefix=STATE + ".", suffix=".tmp")
        with os.fdopen(fd, "w") as fh:
            json.dump(st, fh, sort_keys=True)
        os.replace(tmp, self.state_path)

    def push(self, rows, overrides, force=False):
        """One release. -> 'off' (no key or base), 'same' (already up to date), 'sent', or 'failed'."""
        if not (self.base and self.key and rows):
            return "off"
        did = str(rows[0]["discogs_id"]).strip()
        data = SP.payload(rows, overrides)
        body = json.dumps(data, sort_keys=True, allow_nan=False).encode()
        digest = hashlib.sha256(self.base.encode() + b"\n" + body).hexdigest()   # the address is part of it: a new base_url resends everything
        st = self._state()
        if not force and st.get(did) == digest:
            return "same"
        token = self.tokens.token_for(did)
        req = urllib.request.Request(f"{self.base}/api/scan/{token}", data=body, method="PUT",
                                     headers={"Authorization": f"Bearer {self.key}", "Content-Type": "application/json", "User-Agent": "soundClaudio-labClaudio/1"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout):
                pass
        except urllib.error.HTTPError as e:
            self.last_error = f"HTTP {e.code}"
            return "failed"
        except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError) as e:
            self.last_error = type(e).__name__
            return "failed"
        st[did] = digest
        self._save(st)
        return "sent"
