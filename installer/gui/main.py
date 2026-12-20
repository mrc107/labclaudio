#!/usr/bin/env python3
"""Entry point of "Install labClaudio.app": starts the installer server and opens its page in the default browser.
    main.py --resources <dir with payload.zip and runtime-*>  [--arch arm64|x86_64]  [--dest <folder>]  [--no-browser]"""
import argparse
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import server as S  # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--resources", required=True)
    ap.add_argument("--arch")
    ap.add_argument("--dest")
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--home", help="for tests: pretend this is the home folder")
    ap.add_argument("--no-service", action="store_true", help="for tests: do not install or start the LaunchAgent")
    a = ap.parse_args(argv)
    app = S.App(a.resources, a.dest, a.home, a.arch, a.no_service)
    httpd = S.make_server(app)
    url = f"http://127.0.0.1:{httpd.server_address[1]}/?k={app.key}"
    print("installer page:", url, flush=True)
    if not a.no_browser:
        subprocess.run(["open", url])
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
