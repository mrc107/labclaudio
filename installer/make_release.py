#!/usr/bin/env python3
"""One command for a release, in three safe levels. Standard library only.

    python3 installer/make_release.py              check, then print the plan (builds and publishes NOTHING)
    python3 installer/make_release.py --build      build every zip + .sha256 into the build folder and check them
    python3 installer/make_release.py --publish    export the public repo, push it, create the GitHub release (asks you to type the version)

The assets of version X (all from the VERSION file):
    Install-labClaudio-X.zip         the installer app (macOS 10.13+)           installer/build_app.py
    labClaudio-X.zip                 the developer package                      installer/build_package.py
    labClaudio-legacy-X.zip          the manual package for old Macs            installer/build_package.py --legacy
    soundClaudio-app-X-arm64.zip     the Mac app, Apple chip (labClaudio-app-* up to 0.2.0)   installer/build_mac_app.py
    soundClaudio-app-X-x86_64.zip    the Mac app, Intel                         installer/build_mac_app.py
Every zip gets a .sha256 file ("<hash>  <name>", what `shasum -a 256 -c` reads). Publishing is the only step that leaves this Mac,
so it is a separate flag and waits for you to type the version.
"""
import argparse
import hashlib
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_dir import default_out  # noqa: E402  the one shared build folder (~/Library/Caches/soundClaudio-build/dist)
PUBLIC_DEFAULT = Path.home() / "Documents" / "GitHub" / "labclaudio-public"
BREW_PY = "/opt/homebrew/bin/python3"                   # has pip; the service venv has none (build_app.py / build_mac_app.py need it)


def read_version(root=ROOT):
    v = (Path(root) / "VERSION").read_text().strip()
    if not re.fullmatch(r"\d+\.\d+\.\d+", v):
        raise SystemExit(f"VERSION is '{v}': expected 1.2.3")
    return v


def asset_names(v):
    """The five zips of version v. The installer and developer names did not change; the Mac app zips are soundClaudio-app-*
    (build_mac_app.zip_name makes the same names). The repo (mrc107/labclaudio) did not change either."""
    return [f"Install-labClaudio-{v}.zip", f"labClaudio-{v}.zip", f"labClaudio-legacy-{v}.zip",
            f"soundClaudio-app-{v}-arm64.zip", f"soundClaudio-app-{v}-x86_64.zip"]


def build_steps(root=ROOT, py=None):
    """-> [(title, argv)]. Pure: nothing is run."""
    py = py or (BREW_PY if Path(BREW_PY).exists() else sys.executable)
    i = Path(root) / "installer"
    return [("installer app", [py, str(i / "build_app.py")]),
            ("developer package", [py, str(i / "build_package.py")]),
            ("legacy package", [py, str(i / "build_package.py"), "--legacy"]),
            ("Mac app (both chips)", [py, str(i / "build_mac_app.py")])]


def publish_commands(v, public, repo, dist):
    """-> [argv] shown before anything is run. '<public commit>' is filled in after the push."""
    assets = [str(Path(dist) / n) for n in asset_names(v)] + [str(Path(dist) / (n + ".sha256")) for n in asset_names(v)]
    return [
        ["python3", str(ROOT / "installer" / "export_public.py"), "--dest", str(public)],
        ["git", "-C", str(public), "add", "-A"],
        ["git", "-C", str(public), "commit", "-m", f"labClaudio v{v}"],                  # skipped when there is nothing new (a re-run)
        ["git", "-C", str(public), "push", "origin", "HEAD"],
        ["gh", "release", "create", f"v{v}", "-R", repo, "--target", "<public commit>", "--title", f"labClaudio v{v}", "--generate-notes", *assets],
    ]


def write_sha(path):
    """Write <zip>.sha256 next to the zip (replaces an old one). -> the hash."""
    path = Path(path)
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    tmp = path.with_name(path.name + ".sha256.tmp")
    tmp.write_text(f"{h.hexdigest()}  {path.name}\n")
    tmp.replace(path.with_name(path.name + ".sha256"))
    return h.hexdigest()


def check_dist(v, dist):
    """-> list of problems (empty = every asset is there and its .sha256 matches)."""
    problems, dist = [], Path(dist)
    for n in asset_names(v):
        z = dist / n
        if not z.exists() or z.stat().st_size == 0:
            problems.append(f"missing or empty: {n}")
            continue
        s = dist / (n + ".sha256")
        if not s.exists():
            problems.append(f"no checksum file: {n}.sha256")
            continue
        want = s.read_text().split()[0] if s.read_text().split() else ""
        h = hashlib.sha256()
        with open(z, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        if h.hexdigest() != want:
            problems.append(f"checksum does not match: {n}")
    return problems


def head_commit(root=ROOT, run=subprocess.run):
    return run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()


def stamp_file(v, dist):
    return Path(dist) / f"built-from-{v}.txt"


def stamp_problems(v, dist, head):
    """The build folder is shared by every checkout: only publish files built from exactly this commit."""
    f = stamp_file(v, dist)
    built = f.read_text().strip() if f.exists() else ""
    return [] if head and built == head else [f"built from {built[:9] or 'an unknown commit'}, but this is {head[:9] or '?'}: run --build again"]


def preflight(root=ROOT, run=subprocess.run, which=shutil.which):
    """-> [(ok, text)]. Reads only."""
    root, out = Path(root), []
    try:
        v = read_version(root)
        out.append((True, f"VERSION {v}"))
    except SystemExit as e:
        return [(False, str(e))]
    dirty = run(["git", "-C", str(root), "status", "--porcelain", "--untracked-files=no"], capture_output=True, text=True).stdout.strip()
    out.append((not dirty, "no uncommitted changes to tracked files" if not dirty else "uncommitted changes:\n" + dirty))
    branch = run(["git", "-C", str(root), "branch", "--show-current"], capture_output=True, text=True).stdout.strip()
    out.append((branch == "main", f"on branch {branch or '?'} (releases come from main)"))
    for tool in ("gh", "git", "shasum"):
        out.append((which(tool) is not None, f"{tool} is installed"))
    return out


def preflight_public(public, repo, run=subprocess.run, which=shutil.which):
    """-> [(ok, text)]: the clone that gets pushed is the right one. Reads only (one network read: the release list)."""
    g = lambda *a: run(["git", "-C", str(public), *a], capture_output=True, text=True)
    if not (Path(public) / ".git").exists():
        return [(False, f"{public} is not a git clone")]
    url = g("remote", "get-url", "origin").stdout.strip()
    branch = g("branch", "--show-current").stdout.strip()
    dirty = g("status", "--porcelain", "--untracked-files=no").stdout.strip()
    out = [(url.removesuffix(".git").endswith("/" + repo), f"public clone origin is {url or '?'} (must be {repo})"),
           (branch == "main", f"public clone is on branch {branch or 'detached'} (must be main)"),
           (not dirty, "public clone has no uncommitted changes to tracked files" if not dirty else "public clone has uncommitted changes:\n" + dirty)]
    if which("gh"):
        auth = run(["gh", "auth", "status"], capture_output=True, text=True).returncode == 0
        out.append((auth, "gh is logged in" if auth else "gh is not logged in: run `gh auth login`"))
    return out


def release_exists(v, repo, run=subprocess.run):
    return run(["gh", "release", "view", f"v{v}", "-R", repo], capture_output=True, text=True).returncode == 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--build", action="store_true", help=f"build every zip and checksum into {default_out()}")
    ap.add_argument("--publish", action="store_true", help="export the public repo, push it and create the GitHub release (asks first)")
    ap.add_argument("--public", default=str(PUBLIC_DEFAULT), help="clone of the public repo")
    ap.add_argument("--repo", default="mrc107/labclaudio", help="GitHub repo that gets the release")
    a = ap.parse_args(argv)
    a.public = str(Path(a.public).expanduser().resolve())
    v, dist = read_version(), default_out()

    print(f"== checks for v{v}")
    checks = preflight()
    for ok, text in checks:
        print(f"  {'ok ' if ok else 'FIX'} {text}")
    if not all(ok for ok, _ in checks) and (a.build or a.publish):
        sys.exit("Fix the lines marked FIX, then run again.")

    print("\n== build steps")
    steps = build_steps()
    for title, cmd in steps:
        print(f"  {title}: {' '.join(cmd)}")
    print("\n== publish steps (they leave this Mac: only with --publish, after you type the version)")
    for cmd in publish_commands(v, a.public, a.repo, dist):
        print("  " + " ".join(cmd[:8]) + (" ..." if len(cmd) > 8 else ""))
    if not (a.build or a.publish):
        print("\nNothing was built or published. Add --build, then --publish.")
        return 0

    if a.build:
        for n in asset_names(v):                       # this version's old zips go first: whatever is in the build folder afterwards is fresh
            for old in (dist / n, dist / (n + ".sha256")):
                old.unlink(missing_ok=True)
        stamp_file(v, dist).unlink(missing_ok=True)
        for title, cmd in steps:
            print(f"\n== {title}")
            if subprocess.run(cmd, cwd=ROOT).returncode != 0:
                sys.exit(f"{title} failed: nothing more was built.")
        for n in asset_names(v):
            if (dist / n).exists():
                write_sha(dist / n)
        stamp_file(v, dist).write_text(head_commit() + "\n")
    problems = check_dist(v, dist) + stamp_problems(v, dist, head_commit())
    print(f"\n== assets in {dist}")
    for n in asset_names(v):
        z = dist / n
        print(f"  {'ok ' if z.exists() else 'FIX'} {n}" + (f"  {z.stat().st_size / 1e6:.0f} MB" if z.exists() else ""))
    if problems:
        sys.exit("Problems:\n  " + "\n  ".join(problems))

    if a.publish:
        import datetime as dt
        pc = preflight_public(a.public, a.repo)
        for ok, text in pc:
            print(f"  {'ok ' if ok else 'FIX'} {text}")
        if not all(ok for ok, _ in pc):
            sys.exit("Fix the lines marked FIX, then run again. Nothing was published.")
        if release_exists(v, a.repo):
            sys.exit(f"Release v{v} already exists on {a.repo}. Bump VERSION, or delete that release by hand first.")
        print("\nAssets that will be uploaded:")
        for n in asset_names(v):
            st = (dist / n).stat()
            print(f"  {n}  {st.st_size / 1e6:.0f} MB  built {dt.datetime.fromtimestamp(st.st_mtime):%Y-%m-%d %H:%M}")
        if input(f"\nThis pushes the public repo and creates release v{v} on GitHub. Type {v} to go on: ").strip() != v:
            sys.exit("Not confirmed. Nothing was published.")
        sha = None
        for cmd in publish_commands(v, a.public, a.repo, dist):
            if cmd[:4] == ["git", "-C", a.public, "commit"] and not subprocess.run(
                    ["git", "-C", a.public, "status", "--porcelain"], capture_output=True, text=True).stdout.strip():
                print("(nothing new to commit in the public repo: carrying on with the push and the release)")
                continue
            if "<public commit>" in cmd and not sha:
                sys.exit("The public repo was not pushed, so there is no commit to release. Nothing more was done.")
            cmd = [sha if c == "<public commit>" else c for c in cmd]
            print("+ " + " ".join(cmd[:8]))
            if subprocess.run(cmd, cwd=ROOT).returncode != 0:
                sys.exit(f"stopped at: {' '.join(cmd[:4])}")
            if cmd[:4] == ["git", "-C", a.public, "push"]:
                sha = subprocess.run(["git", "-C", a.public, "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
                print(f"  pushed {sha[:10]}. If the next step fails, run this script with --publish again: it carries on from here.")
        print(f"\nRelease v{v} is published: https://github.com/{a.repo}/releases/tag/v{v}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
