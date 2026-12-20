"""The little local web server behind the installer window. Listens on 127.0.0.1 only; every request needs the random key that is in the
address the installer opened (so another web page cannot drive it), and the Host header must be this server."""
import json
import secrets
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import engine as E

HERE = Path(__file__).resolve().parent
DISCOGS_PAGE = "https://www.discogs.com/settings/developers"


class App:
    def __init__(self, resources, dest=None, home=None, arch=None, no_service=False, port=8766, opener=None):
        self.inst = E.Installer(resources, dest, home, arch, no_service, port)
        self.key = secrets.token_urlsafe(16)
        self.opener = opener or (lambda url: subprocess.run(["open", url]))
        self.thread = None
        self.mic = {"state": "off", "line": ""}
        self.verified = {"token": "", "user": ""}
        self.lock = threading.Lock()

    def state(self):
        s = self.inst.state
        return {**{k: s[k] for k in ("steps", "percent", "error", "done", "log", "repoint")}, "installed": self.inst.installed(), "dest": str(self.inst.dest),
                "running": bool(self.thread and self.thread.is_alive()), "mic": self.mic, "port": self.inst.port}

    def start_install(self, dest=None):
        with self.lock:
            if self.thread and self.thread.is_alive():
                return
            if dest:
                self.inst.dest = Path(dest).expanduser()
            self.inst.state.update(steps=[{"name": n, "state": "todo"} for n in E.STEPS], percent=0, error="", done=False, repoint=None)
            self.thread = threading.Thread(target=self.inst.run_all, daemon=True)
            self.thread.start()

    def choose_repoint(self, choice):
        """The dialog answer: "keep" leaves the live service as it is, "switch" moves it to this folder (old plist is backed up). Then installs again."""
        if choice not in ("keep", "switch"):
            raise ValueError("choice must be keep or switch")
        self.inst.keep_current, self.inst.repoint = choice == "keep", choice == "switch"
        self.start_install()

    def check_token(self, token):
        r = self.inst.check_token(token)
        if r["ok"]:
            self.verified = {"token": token.strip(), "user": r["user"]}
        return r

    def finish(self, fmt, mic):
        """Saves the checked token (if any) and the label size, restarts the service; the microphone packages install in the background."""
        self.inst.save_details(self.verified["token"], self.verified["user"], fmt)
        if mic and self.mic["state"] in ("off", "failed"):
            self.mic = {"state": "running", "line": "starting…"}

            def go():
                try:
                    self.inst.install_mic(lambda l: self.mic.update(line=l[:120]))
                    self.mic = {"state": "done", "line": ""}
                except Exception as e:
                    self.mic = {"state": "failed", "line": str(e)}
            threading.Thread(target=go, daemon=True).start()

    def handler(self, httpd):
        app = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def send(self, body, ctype="application/json", code=200):
                data = body if isinstance(body, bytes) else json.dumps(body).encode()
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(data)

            def ok(self):
                host = self.headers.get("Host", "")
                key = self.headers.get("X-Key") or (self.path.split("k=")[1].split("&")[0] if "k=" in self.path else "")
                return host == f"127.0.0.1:{httpd.server_address[1]}" and secrets.compare_digest(key, app.key)

            def do_GET(self):
                if not self.ok():
                    return self.send({"error": "forbidden"}, code=403)
                if self.path.startswith("/api/state"):
                    return self.send(app.state())
                html = (HERE / "page.html").read_text(encoding="utf-8").replace("__KEY__", app.key)
                return self.send(html.encode(), "text/html; charset=utf-8")

            def do_POST(self):
                if not self.ok():
                    return self.send({"error": "forbidden"}, code=403)
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                try:
                    if self.path == "/api/install":
                        app.start_install(body.get("dest"))
                        return self.send({"ok": True})
                    if self.path == "/api/repoint":
                        app.choose_repoint(str(body.get("choice", "")))
                        return self.send({"ok": True})
                    if self.path == "/api/token":
                        return self.send(app.check_token(str(body.get("token", ""))))
                    if self.path == "/api/finish":
                        if body.get("skip"):
                            app.verified = {"token": "", "user": ""}
                        app.finish(body.get("format", "89x36"), bool(body.get("mic")))
                        return self.send({"ok": True})
                    if self.path == "/api/open":
                        url = {"discogs": DISCOGS_PAGE, "app": f"http://127.0.0.1:{app.inst.port}/", "collection": f"http://127.0.0.1:{app.inst.port}/collection"}.get(body.get("what"))
                        if not url:
                            return self.send({"error": "unknown"}, code=400)
                        app.opener(url)
                        return self.send({"ok": True})
                    if self.path == "/api/quit":
                        self.send({"ok": True})
                        threading.Thread(target=httpd.shutdown, daemon=True).start()
                        return
                    return self.send({"error": "not found"}, code=404)
                except Exception as e:
                    return self.send({"ok": False, "error": f"{e.__class__.__name__}: {e}"}, code=500)
        return H


def make_server(app):
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler)
    httpd.RequestHandlerClass = app.handler(httpd)
    return httpd
