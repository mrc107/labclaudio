"""Gmail over IMAP for the tracker: READ-ONLY unless MailClient(write_enabled=True). Standard library only.

Safety model
------------
Every command to the server goes through ONE choke point, MailClient._cmd. It only lets through:
  - reads: LOGIN, LOGOUT, NOOP, LIST, CAPABILITY, EXAMINE (select with readonly=True), UID FETCH, UID SEARCH
  - writes, ONLY when write_enabled=True: SELECT (read-write), UID STORE, APPEND
Everything else (COPY, EXPUNGE, DELETE, MOVE, CREATE, ...) is refused in both modes: no method here needs them.
FETCH must use BODY.PEEK (a plain BODY[] / RFC822 / RFC822.TEXT would mark mail as read) or it is refused.
Sending mail is not implemented (no SMTP). Drafts are only APPENDed to the Drafts folder.

Gmail specifics (all CONFIRMED against the documented Gmail IMAP extensions, none verified live yet, see report)
  X-GM-RAW <query>      Gmail search syntax; its after:/before: dates use PACIFIC midnight, not the account's zone
  X-GM-LABELS           labels per message; system labels look like \\Inbox; names are IMAP modified UTF-7
  X-GM-THRID / X-GM-MSGID  thread id / message id
  UIDVALIDITY           if it changes, saved UIDs are meaningless: we report resync_needed and do not guess
"""
import contextlib
import datetime as dt
import html
import html.parser
import imaplib
import logging
import re
import ssl
import time
from dataclasses import dataclass, field
from email import message_from_bytes, policy
from email.message import EmailMessage
from email.utils import formatdate
from zoneinfo import ZoneInfo

log = logging.getLogger("tracker.imap")

DEFAULT_HOST = "imap.gmail.com"
DEFAULT_PORT = 993
DEFAULT_TZ = "Europe/Rome"
TIMEOUT_S = 30
BACKOFF_S = (2.0, 5.0, 15.0)
CHUNK = 100  # uids per FETCH command

# Used only when the server's LIST does not tell us the special-use folder (Gmail localises these names).
def _uidvalidity_of(imap):
    """The UIDVALIDITY that SELECT reported, or None. Some servers send it as a code of an untagged OK line ("* OK [UIDVALIDITY 9]")
    instead of its own line, and imaplib keeps those under "OK": look there too."""
    _, data = imap.response("UIDVALIDITY")
    uv = None
    for d in data or []:
        if d:
            uv = int(d)
    if uv is None:
        for lines in (getattr(imap, "untagged_responses", None) or {}).values():
            for line in lines or []:
                m = re.search(rb"UIDVALIDITY (\d+)", line if isinstance(line, bytes) else str(line).encode())
                if m:
                    uv = int(m.group(1))
    return uv


FALLBACK_FOLDERS = {"\\All": "[Gmail]/All Mail", "\\Drafts": "[Gmail]/Drafts", "\\Sent": "[Gmail]/Sent Mail"}
HEADER_FIELDS = "FROM TO CC REPLY-TO SUBJECT DATE MESSAGE-ID IN-REPLY-TO REFERENCES"
META_ATTRS = "UID FLAGS INTERNALDATE X-GM-LABELS X-GM-THRID X-GM-MSGID"


class MailError(Exception):
    """Plain-language mail problem. Never carries the password."""


class WriteDisabledError(MailError):
    """A command that could change the mailbox (or mark mail read) was refused by the choke point."""


class AuthError(MailError):
    pass


class ThrottledError(MailError):
    pass


class AlertError(MailError):
    pass


# ------------------------------------------------------------------ small pure helpers

def _q(s):
    """IMAP quoted string."""
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _unq(s):
    return re.sub(r"\\(.)", r"\1", s)


def utf7_decode(s):
    """IMAP modified UTF-7 (RFC 3501 5.1.3) to str: 'Societ&AOA-' -> 'Società'."""
    def repl(m):
        if m.group(1) == "":
            return "&"
        b64 = m.group(1).replace(",", "/")
        b64 += "=" * (-len(b64) % 4)
        import base64
        return base64.b64decode(b64).decode("utf-16-be")
    return re.sub(r"&([^-]*)-", repl, s)


def utf7_encode(s):
    """str to IMAP modified UTF-7."""
    import base64
    out, buf = [], []

    def flush():
        if buf:
            b = base64.b64encode("".join(buf).encode("utf-16-be")).decode().rstrip("=").replace("/", ",")
            out.append("&" + b + "-")
            buf.clear()
    for c in s:
        if 0x20 <= ord(c) <= 0x7e:
            flush()
            out.append("&-" if c == "&" else c)
        else:
            buf.append(c)
    flush()
    return "".join(out)


_TOKEN = re.compile(r'\s*(?:(\()|(\))|"((?:[^"\\]|\\.)*)"|(BODY(?:\.PEEK)?\[[^\]]*\](?:<\d+>)?)|([^\s()"]+))')


def _tokens(text):
    """Yield (kind, value): kind is '(' ')' 'q' (quoted, unescaped) or 'a' (atom)."""
    pos = 0
    while True:
        m = _TOKEN.match(text, pos)
        if not m:
            return
        pos = m.end()
        if m.group(1):
            yield "(", "("
        elif m.group(2):
            yield ")", ")"
        elif m.group(3) is not None:
            yield "q", _unq(m.group(3))
        else:
            yield "a", m.group(4) or m.group(5)


def _read_list(it):
    """Read the items of a parenthesised list whose '(' was already consumed. Nested lists come back as lists."""
    items = []
    for kind, val in it:
        if kind == ")":
            return items
        if kind == "(":
            items.append(_read_list(it))
        else:
            items.append(val)
    return items


def parse_labels(text):
    """Parse the value of X-GM-LABELS, e.g. '("\\\\Inbox" Foo "a/b" "two words")', into a list of str.
    System labels keep their backslash (r'\\Inbox'); 'a/b' stays one nested-label string."""
    it = _tokens(text)
    for kind, _ in it:
        if kind == "(":
            return [utf7_decode(x) for x in _read_list(it) if isinstance(x, str) and x != "NIL"]
        break
    return []


_MONTHS = {m: i for i, m in enumerate("Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(), 1)}
_INTERNALDATE = re.compile(r"\s*(\d{1,2})-([A-Za-z]{3})-(\d{4}) (\d\d):(\d\d):(\d\d) ([+-])(\d\d)(\d\d)")


def parse_internaldate(s):
    """'01-Dec-2026 00:30:00 +0100' -> aware datetime (locale independent)."""
    m = _INTERNALDATE.match(s)
    if not m:
        raise MailError(f"Unreadable INTERNALDATE from the server: {s[:40]!r}")
    d, mon, y, hh, mm, ss, sign, oh, om = m.groups()
    off = dt.timedelta(hours=int(oh), minutes=int(om)) * (1 if sign == "+" else -1)
    return dt.datetime(int(y), _MONTHS[mon.title()], int(d), int(hh), int(mm), int(ss), tzinfo=dt.timezone(off))


def fmt_internaldate(d):
    return f"{d.day:02d}-{list(_MONTHS)[d.month - 1]}-{d.year} {d:%H:%M:%S} {d:%z}"


@dataclass
class Fetched:
    """One FETCH response, attributes parsed in whatever order the server sent them."""
    uid: int = 0
    thrid: str = None
    gm_msgid: str = None
    labels: list = field(default_factory=list)
    flags: list = field(default_factory=list)
    internaldate: dt.datetime = None
    body: bytes = None


def _parse_meta(meta, rec):
    """Walk 'N (UID 5 X-GM-LABELS (...) INTERNALDATE "..." BODY[...] {123} ...)' token by token."""
    it = _tokens(meta)
    next(it, None)  # message sequence number
    next(it, None)  # '('
    for kind, key in it:
        if kind != "a":
            continue
        k = key.upper()
        if k in ("UID", "X-GM-THRID", "X-GM-MSGID"):
            _, v = next(it, (None, ""))
            if k == "UID":
                rec.uid = int(v)
            elif k == "X-GM-THRID":
                rec.thrid = v
            else:
                rec.gm_msgid = v
        elif k == "INTERNALDATE":
            _, v = next(it, (None, ""))
            rec.internaldate = parse_internaldate(v)
        elif k in ("FLAGS", "X-GM-LABELS"):
            kind2, _ = next(it, (None, None))
            items = _read_list(it) if kind2 == "(" else []
            items = [x for x in items if isinstance(x, str)]
            if k == "FLAGS":
                rec.flags = items
            else:
                rec.labels = [utf7_decode(x) for x in items if x != "NIL"]
        # BODY[...] {n}: the literal comes from the tuple, nothing to read here


def parse_fetch(data):
    """imaplib FETCH data -> list[Fetched]. Handles literals (tuples) and attributes that arrive AFTER a literal."""
    recs, meta, rec = [], None, None

    def close():
        if rec is not None:
            _parse_meta(meta, rec)
            recs.append(rec)
    for item in data or []:
        if isinstance(item, tuple):
            if rec is None or meta is None or re.match(rb"^\d+ \(", item[0]):
                close()
                rec, meta = Fetched(), ""
            meta += (item[0].decode("utf-8", "replace") + " ")
            if rec.body is None:
                rec.body = item[1]
        elif isinstance(item, (bytes, str)):
            text = item.decode("utf-8", "replace") if isinstance(item, bytes) else item
            if re.match(r"^\d+ \(", text):
                close()
                rec, meta = Fetched(), text
            elif rec is not None:
                meta += text
    close()
    return recs


# ------------------------------------------------------------------ the date window (Gmail = Pacific midnight)

@dataclass(frozen=True)
class Window:
    """Rome-calendar date range (inclusive) plus the widened Gmail query that is guaranteed to cover it.

    Gmail's after:/before: cut at PACIFIC midnight, 8 to 10 hours behind Rome, so the same query on its own would
    put a mail received at 00:30 Rome on the 1st into the previous day's results (and drop one received at 23:30
    on the last day if before: were tight). The query is therefore widened by one day on each side, and
    window(internaldate) is the exact test: it converts INTERNALDATE to the Rome calendar and checks the date."""
    from_date: dt.date
    to_date: dt.date
    tz: str
    query: str

    def __call__(self, internaldate):
        if internaldate.tzinfo is None:
            raise ValueError("INTERNALDATE must be timezone-aware")
        return self.from_date <= internaldate.astimezone(ZoneInfo(self.tz)).date() <= self.to_date

    def filter(self, items, key=lambda m: m.internaldate):
        return [i for i in items if self(key(i))]


def window(from_date, to_date, tz=DEFAULT_TZ):
    """Window for the Rome-calendar days from_date..to_date inclusive."""
    if to_date < from_date:
        raise ValueError("to_date is before from_date")
    after = from_date - dt.timedelta(days=1)
    before = to_date + dt.timedelta(days=2)  # before: is exclusive, so +1 is the inclusive end widened, +1 again
    q = f"after:{after:%Y/%m/%d} before:{before:%Y/%m/%d}"
    return Window(from_date, to_date, tz, q)


# ------------------------------------------------------------------ message parsing

@dataclass
class Message:
    uid: int
    folder: str
    thrid: str = None
    gm_msgid: str = None
    labels: list = field(default_factory=list)
    flags: list = field(default_factory=list)
    internaldate: dt.datetime = None
    subject: str = ""
    from_: str = ""
    to: str = ""
    cc: str = ""
    reply_to: str = ""
    date: str = ""
    message_id: str = None  # None when the mail has no Message-ID
    in_reply_to: str = None
    references: list = field(default_factory=list)
    text: str = None  # only after fetch_text

    @property
    def dedup_key(self):
        """A stable key even when Message-ID is missing (Gmail's own id, else folder+uid)."""
        return self.message_id or (f"gm:{self.gm_msgid}" if self.gm_msgid else f"uid:{self.folder}:{self.uid}")


class _Stripper(html.parser.HTMLParser):
    BLOCK = {"br", "p", "div", "tr", "li", "h1", "h2", "h3", "h4", "h5", "h6", "table", "blockquote"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.skip = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "head"):
            self.skip += 1
        elif tag in self.BLOCK:
            self.out.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "head"):
            self.skip = max(0, self.skip - 1)
        elif tag in self.BLOCK:
            self.out.append("\n")

    def handle_data(self, data):
        if not self.skip:
            self.out.append(data)


def html_to_text(src):
    """Minimal HTML to text: drop script/style/head, block tags become newlines, entities decoded."""
    p = _Stripper()
    try:
        p.feed(src)
        p.close()
    except Exception:  # broken markup: fall back to a crude tag removal
        return re.sub(r"<[^>]*>", " ", html.unescape(src)).strip()
    text = "".join(p.out).replace("\xa0", " ")
    text = re.sub(r"[ \t]+", " ", text)
    return re.sub(r"\n\s*\n+", "\n\n", re.sub(r" ?\n ?", "\n", text)).strip()


def _part_text(part):
    payload = part.get_payload(decode=True)
    if payload is None:
        return ""
    for cs in (part.get_content_charset(), "utf-8"):
        try:
            return payload.decode(cs) if cs else payload.decode("ascii")
        except (LookupError, UnicodeDecodeError):
            continue
    return payload.decode("cp1252", "replace")


def extract_text(msg):
    """Plain text of a parsed email: text/plain parts if any has content, else the HTML parts stripped."""
    plain, htmls = [], []
    for part in msg.walk():
        if part.is_multipart() or part.get_content_disposition() == "attachment":
            continue
        ctype = part.get_content_type()
        if ctype == "text/plain":
            plain.append(_part_text(part))
        elif ctype == "text/html":
            htmls.append(_part_text(part))
    text = "\n".join(p for p in plain if p.strip()).strip()
    if not text:
        text = "\n".join(html_to_text(h) for h in htmls).strip()
    return text


def _hdr(msg, name):
    try:
        v = msg[name]
        return re.sub(r"\s+", " ", str(v)).strip() if v is not None else ""
    except Exception:  # malformed header: keep the raw text rather than fail the whole mail
        raw = msg.get(name, failobj="")
        return re.sub(r"\s+", " ", str(raw)).strip()


def build_message(rec, folder, with_text=False):
    m = Message(uid=rec.uid, folder=folder, thrid=rec.thrid, gm_msgid=rec.gm_msgid, labels=rec.labels,
                flags=rec.flags, internaldate=rec.internaldate)
    if rec.body:
        parsed = message_from_bytes(rec.body, policy=policy.default)
        m.subject, m.from_, m.to, m.cc = (_hdr(parsed, h) for h in ("Subject", "From", "To", "Cc"))
        m.reply_to, m.date = _hdr(parsed, "Reply-To"), _hdr(parsed, "Date")
        m.message_id = _hdr(parsed, "Message-ID") or None
        m.in_reply_to = _hdr(parsed, "In-Reply-To") or None
        m.references = _hdr(parsed, "References").split()
        if with_text:
            m.text = extract_text(parsed)
    return m


def group_threads(messages):
    """{X-GM-THRID: [messages oldest first]}. Mails without a thread id get a thread of their own."""
    out = {}
    for m in messages:
        out.setdefault(m.thrid or f"single:{m.dedup_key}", []).append(m)
    for v in out.values():
        v.sort(key=lambda m: (m.internaldate or dt.datetime.min.replace(tzinfo=dt.timezone.utc), m.uid))
    return out


# ------------------------------------------------------------------ sync state

@dataclass
class SyncResult:
    folder: str
    uidvalidity: int
    uids: list
    last_uid: int
    resync_needed: bool = False


def commit(state, result):
    """Record a SyncResult in the caller's persisted dict {folder: {'uidvalidity': n, 'last_uid': n}}."""
    if result.resync_needed:
        raise MailError("UIDVALIDITY changed for this folder: forget its saved state and re-read it from scratch "
                        "before committing.")
    state[result.folder] = {"uidvalidity": result.uidvalidity, "last_uid": result.last_uid}


def _default_ssl_factory(host, port, timeout):
    return imaplib.IMAP4_SSL(host, port, ssl_context=ssl.create_default_context(), timeout=timeout)


# ------------------------------------------------------------------ the client

class MailClient:
    READ_NAMES = {"login", "logout", "noop", "list", "capability", "fetch", "search"}
    WRITE_NAMES = {"store", "append"}  # the only writes any method here performs
    UID_READ, UID_WRITE = {"FETCH", "SEARCH"}, {"STORE"}
    RETRY = {"UID SEARCH", "UID FETCH", "EXAMINE", "LIST"}  # reads only: asking twice changes nothing in Gmail
    _UNSAFE_FETCH = re.compile(r"\b(?:BODY|BINARY)\[|\bRFC822(?:\.TEXT)?(?![\w.])", re.I)

    def __init__(self, host=DEFAULT_HOST, port=DEFAULT_PORT, user=None, password_getter=None, ssl_factory=None,
                 write_enabled=False, timeout=TIMEOUT_S, backoff=BACKOFF_S, sleep=time.sleep):
        if not user or password_getter is None:
            raise ValueError("user and password_getter are required")
        self.host, self.port, self.user = host, port, user
        self.write_enabled = bool(write_enabled)
        self.timeout, self._backoff, self._sleep = timeout, tuple(backoff), sleep
        self._password_getter = password_getter
        self._ssl_factory = ssl_factory or _default_ssl_factory
        self._imap = None
        self._sel = None  # (folder, readonly, uidvalidity)
        self._scrub = []  # secrets to blank out of error text (only filled while logging in)
        self._special = None

    def __repr__(self):
        return f"MailClient(host={self.host!r}, user={self.user!r}, write_enabled={self.write_enabled})"

    window = staticmethod(window)

    # ---- connection
    def connect(self):
        if self._imap is not None:
            return self
        try:
            self._imap = self._ssl_factory(self.host, self.port, self.timeout)
        except (OSError, imaplib.IMAP4.error) as e:
            self._imap = None
            raise MailError(f"Could not connect to {self.host}:{self.port} ({type(e).__name__}: {self._clean(str(e))}).")
        password = self._password_getter()
        self._scrub = [password]
        try:
            self._cmd("login", self.user, password)
        except (ThrottledError, AlertError):
            self.close()
            raise
        except MailError as e:
            self.close()
            raise AuthError(f"Gmail refused the login for {self.user}: {e}. Check the app password.") from None
        finally:
            self._scrub = []
            del password
        return self

    def close(self):
        imap, self._imap, self._sel = self._imap, None, None
        if imap is not None:
            with contextlib.suppress(Exception):
                imap.logout()

    def __enter__(self):
        return self.connect()

    def __exit__(self, *exc):
        self.close()
        return False

    def noop(self):
        self._cmd("noop")

    # ---- the choke point
    def _clean(self, text):
        for s in self._scrub:
            if s:
                text = text.replace(s, "***")
        return text

    def _check_allowed(self, name, args, kw):
        n = name.lower()
        if n == "uid":
            sub = str(args[0]).upper() if args else ""
            if sub in self.UID_READ:
                if sub == "FETCH" and self._UNSAFE_FETCH.search(str(args[-1])):
                    raise WriteDisabledError("Refused: this FETCH would mark mail as read. Use BODY.PEEK.")
                return f"UID {sub}"
            if sub in self.UID_WRITE and self.write_enabled:
                return f"UID {sub}"
            raise WriteDisabledError(f"Refused: 'UID {sub}' is not allowed"
                                     + ("" if self.write_enabled else " (this client is read-only)") + ".")
        if n == "select":
            readonly = kw.get("readonly", args[1] if len(args) > 1 else False)
            if readonly:
                return "EXAMINE"
            if self.write_enabled:
                return "SELECT"
            raise WriteDisabledError("Refused: read-write SELECT in a read-only client (EXAMINE only).")
        if n in self.READ_NAMES:
            return n.upper()
        if n in self.WRITE_NAMES and self.write_enabled:
            return n.upper()
        raise WriteDisabledError(f"Refused: '{name.upper()}' is not allowed"
                                 + ("" if self.write_enabled else " (this client is read-only)") + ".")

    def _take_alert(self):
        try:
            _, data = self._imap.response("ALERT")
        except Exception:
            return None
        texts = [d.decode("utf-8", "replace") if isinstance(d, bytes) else str(d) for d in (data or []) if d]
        return "; ".join(texts) or None

    def _cmd(self, name, *args, **kw):
        """The ONLY place that talks to the server. Checks the command, sends it, handles THROTTLED / ALERT."""
        verb = self._check_allowed(name, args, kw)
        if self._imap is None:                    # first use, or closed after the last run: connect() logs in, then we go on
            self.connect()
        fn = getattr(self._imap, name)
        log.debug("imap %s", verb)  # verb only: arguments can hold the password or mail details
        attempt, again = 0, verb in self.RETRY
        while True:
            text = None
            try:
                typ, data = fn(*args, **kw)
            except (OSError, imaplib.IMAP4.abort) as e:
                sel = self._sel
                self.close()                      # a dead connection is not kept: the next call opens a new one
                if again and not isinstance(e, TimeoutError):   # Gmail drops idle connections: log in again and ask once more
                    again = False
                    log.info("imap %s: connection lost, trying once more", verb)
                    self.connect()
                    if not verb.startswith("UID") or (sel and self._select(sel[0], writable=not sel[1]) == sel[2]):   # same folder, same numbering
                        fn = getattr(self._imap, name)
                        continue
                raise MailError(f"Connection problem during {verb} ({type(e).__name__}: {self._clean(str(e))}). "
                                f"Timeout is {self.timeout} s.") from None
            except imaplib.IMAP4.error as e:
                typ, data, text = "NO", None, self._clean(str(e))
            else:
                if typ != "OK":
                    text = self._clean(" ".join(d.decode("utf-8", "replace") if isinstance(d, bytes) else str(d)
                                                for d in (data or []) if d))
            alert = self._take_alert()
            if alert:
                raise AlertError(f"Gmail sent an ALERT: {self._clean(alert)}")
            if text is None:
                return data
            if "[ALERT]" in text.upper():
                raise AlertError(f"Gmail sent an ALERT: {text}")
            if "THROTTLED" in text.upper():
                if verb == "APPEND" or attempt >= len(self._backoff):
                    raise ThrottledError(f"Gmail is throttling this account ([THROTTLED]) after {attempt} "
                                         f"retries. Wait several minutes and try again.")
                log.warning("imap %s throttled, waiting %.0f s", verb, self._backoff[attempt])
                self._sleep(self._backoff[attempt])
                attempt += 1
                continue
            raise MailError(f"Gmail refused {verb}: {text[:200]}")

    # ---- folders
    def list_folders(self):
        """[(attributes, raw_name)] from LIST. Names stay in the server's (modified UTF-7) form."""
        out = []
        for line in self._cmd("list") or []:
            if not line:
                continue
            s = line.decode("utf-8", "replace") if isinstance(line, bytes) else line
            m = re.match(r'\((?P<a>[^)]*)\)\s+(?:"[^"]*"|NIL)\s+(?P<n>.+)$', s)
            if m:
                n = m.group("n").strip()
                n = _unq(n[1:-1]) if n.startswith('"') and n.endswith('"') else n
                out.append((m.group("a").split(), n))
        return out

    def resolve_folder(self, folder=None):
        """Raw folder name. None -> All Mail; '\\Drafts' style special-use names are looked up with LIST because
        Gmail localises '[Gmail]/Drafts' (e.g. '[Gmail]/Bozze')."""
        folder = folder or "\\All"
        if not folder.startswith("\\"):
            return folder
        if self._special is None:
            self._special = {a: n for attrs, n in self.list_folders() for a in attrs if a.startswith("\\")}
        return self._special.get(folder) or FALLBACK_FOLDERS.get(folder) or folder

    def _select(self, folder, writable=False):
        """Select (EXAMINE unless writable). Returns the UIDVALIDITY of the selected folder."""
        name = self.resolve_folder(folder)
        if self._sel and self._sel[0] == name and (not writable or not self._sel[1]):
            return self._sel[2]
        self._cmd("select", _q(name), readonly=not writable)
        uv = _uidvalidity_of(self._imap)
        if uv is None:
            raise MailError(f"The server did not report UIDVALIDITY for '{name}'.")
        self._sel = (name, not writable, uv)
        return uv

    # ---- reads
    @staticmethod
    def _uidset(uids):
        return ",".join(str(int(u)) for u in uids)

    def _search(self, folder, *crit):
        name = self.resolve_folder(folder)
        uv = self._select(name)
        data = self._cmd("uid", "SEARCH", *crit)
        uids = sorted(int(x) for d in data or [] if d for x in d.split())
        return name, uv, uids

    def search_raw(self, query, folder=None):
        """UIDs matching a Gmail search ('from:x subject:y after:2026/12/01'). ASCII queries only."""
        if not query.isascii():
            raise MailError("Non-ASCII Gmail queries are not supported yet (use ASCII search terms).")
        return self._search(folder, "X-GM-RAW", _q(query))[2]

    def search_window(self, query, win, folder=None):
        """search_raw widened for Gmail's Pacific dates, then cut exactly by Rome INTERNALDATE."""
        uids = self.search_raw(f"{query} {win.query}".strip(), folder)
        keep = []
        for i in range(0, len(uids), CHUNK):
            data = self._cmd("uid", "FETCH", self._uidset(uids[i:i + CHUNK]), "(UID INTERNALDATE)")
            keep += [r.uid for r in parse_fetch(data) if r.internaldate and win(r.internaldate)]
        return sorted(keep)

    def search_thread(self, thrid, folder=None):
        """UIDs of every mail in a Gmail thread (X-GM-THRID)."""
        return self._search(folder, "X-GM-THRID", str(int(thrid)))[2]

    def _fetch(self, uids, folder, spec, with_text):
        name = self.resolve_folder(folder)
        self._select(name)
        out = []
        uids = list(uids)
        for i in range(0, len(uids), CHUNK):
            data = self._cmd("uid", "FETCH", self._uidset(uids[i:i + CHUNK]), spec)
            out += [build_message(r, name, with_text) for r in parse_fetch(data)]
        return sorted(out, key=lambda m: m.uid)

    def fetch_headers(self, uids, folder=None):
        return self._fetch(uids, folder, f"({META_ATTRS} BODY.PEEK[HEADER.FIELDS ({HEADER_FIELDS})])", False)

    def fetch_text(self, uids, folder=None, max_bytes=262144):
        """Headers + text body (plain preferred, else HTML stripped). At most max_bytes of each mail are read."""
        return self._fetch(uids, folder, f"({META_ATTRS} BODY.PEEK[]<0.{int(max_bytes)}>)", True)

    def new_uids(self, state, folder=None, query=None):
        """UIDs newer than state[folder]['last_uid'] (optionally matching a Gmail query). Does not change `state`:
        pass the result to commit() once you have stored what you read. If UIDVALIDITY changed, returns
        resync_needed=True and NO uids: the saved UIDs are meaningless and nothing is guessed."""
        name = self.resolve_folder(folder)
        uv = self._select(name)
        saved = state.get(name)
        if saved and saved["uidvalidity"] != uv:
            return SyncResult(name, uv, [], saved["last_uid"], resync_needed=True)
        last = saved["last_uid"] if saved else 0
        crit = ["UID", f"{last + 1}:*"] if last else []
        if query:
            if not query.isascii():
                raise MailError("Non-ASCII Gmail queries are not supported yet (use ASCII search terms).")
            crit += ["X-GM-RAW", _q(query)]
        data = self._cmd("uid", "SEARCH", *(crit or ["ALL"]))
        # 'N:*' always returns the highest uid even if it is <= last: drop those.
        uids = sorted(u for u in (int(x) for d in data or [] if d for x in d.split()) if u > last)
        return SyncResult(name, uv, uids, max(uids) if uids else last)

    # ---- writes (write_enabled only, dry_run by default)
    def _require_write(self):
        if not self.write_enabled:
            raise WriteDisabledError("This client is read-only (write_enabled=False): no changes can be made.")

    @staticmethod
    def _label_atom(label):
        if not label or any(ord(c) < 32 for c in label):
            raise MailError("Empty or invalid label.")
        if re.fullmatch(r"\\[A-Za-z]+", label):  # system label such as \Inbox
            return label
        return _q(utf7_encode(label))

    def _store(self, uids, sign, label, folder, dry_run):
        self._require_write()
        if not uids:
            raise MailError("No UIDs given.")
        cmd = f"UID STORE {self._uidset(uids)} {sign}X-GM-LABELS ({self._label_atom(label)})"
        if dry_run:
            return cmd
        self._select(folder, writable=True)
        self._cmd("uid", "STORE", self._uidset(uids), f"{sign}X-GM-LABELS", f"({self._label_atom(label)})")
        return cmd

    def add_label(self, uids, label, folder=None, dry_run=True):
        return self._store(uids, "+", label, folder, dry_run)

    def remove_label(self, uids, label, folder=None, dry_run=True):
        return self._store(uids, "-", label, folder, dry_run)

    def archive(self, uids, folder=None, dry_run=True):
        """Archive in Gmail = remove the \\Inbox label."""
        return self._store(uids, "-", "\\Inbox", folder, dry_run)

    def build_reply_draft(self, original, body, to=None, now=None, subject=None):
        if not original.message_id:
            raise MailError("Cannot build a threaded reply: the original mail has no Message-ID.")
        m = EmailMessage(policy=policy.SMTP)
        m["From"] = self.user
        m["To"] = to or original.reply_to or original.from_
        subj = original.subject or ""
        m["Subject"] = subject or (subj if re.match(r"(?i)^re:", subj) else f"Re: {subj}")   # an order has its own subject
        m["Date"] = formatdate(now.timestamp(), localtime=True) if now else formatdate(localtime=True)
        m["In-Reply-To"] = original.message_id
        m["References"] = " ".join([*original.references, original.message_id])
        m.set_content(body)
        return m.as_bytes()

    def append_draft(self, original, body, to=None, folder=None, dry_run=True, now=None, subject=None):
        """Save a reply to `original` as a DRAFT (APPEND with \\Draft). Nothing is sent; there is no SMTP here."""
        self._require_write()
        raw = self.build_reply_draft(original, body, to, now, subject)
        name = self.resolve_folder(folder or "\\Drafts")  # LIST is a read, allowed in dry run too
        cmd = f"APPEND {_q(name)} (\\Draft) {{{len(raw)}}}\r\n" + raw.decode("utf-8", "replace")
        if dry_run:
            return cmd
        self._cmd("append", _q(name), "(\\Draft)", None, raw)
        return cmd
