"""The ONE default output folder of the five build scripts (build_app, build_package, build_mac_app, make_release, make_hotfix).
Standard library only; ships with them (the public package carries make_release and make_hotfix, which import this)."""
import os
from pathlib import Path

BUILD_ENV = "SOUNDCLAUDIO_BUILD_DIR"


def default_out():
    """~/Library/Caches/soundClaudio-build/dist, outside iCloud (codesign fails on files that iCloud syncs).
    $SOUNDCLAUDIO_BUILD_DIR overrides it; --out on a script still wins over both. Old files in the repo's dist/ stay where they are."""
    return Path(os.environ.get(BUILD_ENV) or "~/Library/Caches/soundClaudio-build/dist").expanduser()
