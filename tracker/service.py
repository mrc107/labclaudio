"""One tracker Api per process, built on first use (the labels app imports this lazily, so a tracker problem never stops the labels).

The database lives in <Application Support>/soundClaudio/tracker/tracker.db (store.default_db_path); env LABCLAUDIO_TRACKER_DB
overrides it (tests). The store itself refuses iCloud / Documents / Desktop paths. Mail client: built from the saved address (Settings > Gmail access), else mail=None: calls that need
Gmail answer "Email access is not set up yet". Standard library only.
"""
import sys
import threading
from pathlib import Path

from . import api as _api
from . import keychain as _kc
from . import store as _store

sys.path.append(str(Path(__file__).resolve().parent.parent))
import demo  # noqa: E402  the demo copy (LABCLAUDIO_DEMO=1)

_LOCK = threading.Lock()
_API = None


def _keychain():
    return _kc.Keychain()


def get_api():
    """The process-wide Api, created once (thread-safe). A failure to open the database is raised, not cached: the next call retries."""
    global _API
    if _API is None:
        with _LOCK:
            if _API is None:
                if demo.ON:                                          # the demo copy has no mailbox and never opens the Keychain
                    _API = _api.Api(_store.Store())
                    return _API
                made = _api.Api(_store.Store(), mail=None, keychain=_keychain())
                made.restore_mail()
                _API = made
    return _API


def reset():
    """Forget the Api (tests: pick up a new LABCLAUDIO_TRACKER_DB)."""
    global _API
    with _LOCK:
        _API = None
