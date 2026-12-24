"""Keychain helper for the tracker: get / set / delete one secret by (service, account). Standard library only.

Why `security -i` and not ctypes + Security.framework
-----------------------------------------------------
The obvious `security add-generic-password -w <secret>` puts the secret in argv, where any user process can read it
with `ps`. Two ways avoid that:
  1. `security -i` (interactive mode): the program is started with NO secret in argv and reads its commands from
     stdin (a pipe). The secret travels only through that pipe.
  2. ctypes against Security.framework (SecKeychainAddGenericPassword ...): no subprocess at all, but ~60 lines of
     C-struct plumbing, deprecated APIs, and nothing here can test it without touching the real Keychain.
Option 1 is a handful of lines, uses the tool Apple ships and documents, and its only moving part (the runner that
starts `security`) is injectable, so the argv/stdin split can be tested without a Keychain. Chosen: option 1.

Limits (on purpose, so nothing is guessed): `security -i` parses a command line with its own quoting rules. We only
pass secrets made of printable ASCII without double quote or backslash (a Gmail app password is 16 lowercase
letters) and refuse anything else with a plain-language error instead of trying to escape it.
Reading (`find-generic-password -w`) and deleting use argv, which holds only the service and account names, never
the secret.

No error message, repr or log line ever contains the secret.
"""
import subprocess

SERVICE = "soundClaudio-tracker-imap"
SECURITY_BIN = "/usr/bin/security"
TIMEOUT_S = 20
_NOT_FOUND_RC = 44  # `security` exit code for errSecItemNotFound


class KeychainError(Exception):
    """Plain-language Keychain problem. Never carries a secret."""


def _clean(value, what):
    """Names and secrets go inside "..." on a `security -i` line: allow printable ASCII only, no " or backslash."""
    if not isinstance(value, str) or not value:
        raise KeychainError(f"The {what} is empty.")
    if any(not (32 <= ord(c) < 127) or c in '"\\' for c in value):
        raise KeychainError(f"The {what} has a character this helper cannot pass to the Keychain safely "
                            f"(only printable ASCII, no double quote or backslash).")
    return value


def _default_runner(argv, stdin=None):
    """Run argv, feed `stdin` (text) on the pipe, return (returncode, stdout, stderr). No shell."""
    try:
        p = subprocess.run(argv, input=stdin, capture_output=True, text=True, timeout=TIMEOUT_S, check=False)
    except FileNotFoundError:
        raise KeychainError("The macOS `security` tool was not found; the Keychain is only available on a Mac.")
    except subprocess.TimeoutExpired:
        raise KeychainError(f"The Keychain did not answer within {TIMEOUT_S} s (is a permission dialog waiting?).")
    return p.returncode, p.stdout, p.stderr


class Keychain:
    """The real macOS Keychain, through /usr/bin/security. `runner(argv, stdin) -> (rc, out, err)` is injectable."""

    def __init__(self, runner=None, security_bin=SECURITY_BIN):
        self._run = runner or _default_runner
        self._bin = security_bin

    def __repr__(self):
        return "Keychain()"

    def get(self, service, account):
        """Return the secret, or None if there is no such item."""
        rc, out, err = self._run([self._bin, "find-generic-password", "-s", service, "-a", account, "-w"], None)
        if rc == _NOT_FOUND_RC:
            return None
        if rc != 0:
            raise KeychainError(f"Could not read '{service}' / '{account}' from the Keychain (security exit {rc}).")
        return out[:-1] if out.endswith("\n") else out

    def set(self, service, account, secret):
        """Create or update the item. The secret goes through stdin only, then is read back to confirm it was stored
        (`security -i` does not reliably report a failed command through its exit code)."""
        service, account, secret = _clean(service, "service name"), _clean(account, "account name"), _clean(secret, "secret")
        line = f'add-generic-password -U -s "{service}" -a "{account}" -w "{secret}"\n'
        rc, out, err = self._run([self._bin, "-i"], line)
        if rc != 0:
            raise KeychainError(f"Could not store '{service}' / '{account}' in the Keychain (security exit {rc}).")
        if self.get(service, account) != secret:
            raise KeychainError(f"The Keychain did not keep '{service}' / '{account}' (read-back did not match).")

    def delete(self, service, account):
        """Remove the item. Returns True if it existed, False if it was not there."""
        rc, out, err = self._run([self._bin, "delete-generic-password", "-s", service, "-a", account], None)
        if rc == _NOT_FOUND_RC:
            return False
        if rc != 0:
            raise KeychainError(f"Could not delete '{service}' / '{account}' from the Keychain (security exit {rc}).")
        return True


class FakeKeychain:
    """In-memory stand-in with the same get/set/delete API, for tests and dry runs. Never touches the real Keychain."""

    def __init__(self, items=None):
        self._items = dict(items or {})
        self.calls = []  # (verb, service, account) only, never the secret

    def __repr__(self):
        return f"FakeKeychain({len(self._items)} items)"

    def get(self, service, account):
        self.calls.append(("get", service, account))
        return self._items.get((service, account))

    def set(self, service, account, secret):
        self.calls.append(("set", service, account))
        _clean(secret, "secret")
        self._items[(service, account)] = secret

    def delete(self, service, account):
        self.calls.append(("delete", service, account))
        return self._items.pop((service, account), None) is not None


def password_getter(account, keychain=None, service=SERVICE):
    """Return a no-argument function for MailClient(password_getter=...). Raises KeychainError if nothing is stored."""
    kc = keychain or Keychain()

    def getter():
        secret = kc.get(service, account)
        if secret is None:
            raise KeychainError(f"No Gmail app password is stored for '{account}'. Store one first "
                                f"(Keychain service '{service}').")
        return secret
    return getter
