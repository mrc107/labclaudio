"""Lets the label generators run on a Mac without Docker.

The generators ask for fonts at Linux paths (/usr/share/fonts/...). This redirects any such path that does not exist on this machine
to the same path under legacy/fonts/ in the repo (bundled copies of the same files), for the three libraries that open font files:
reportlab, Pillow and fontTools. On the Docker image the paths exist, so nothing is redirected there. Call install() before importing
a generator (render.py and render_bpm.py do). Standard library only; the three libraries are patched only if they are importable.
"""
import os
from pathlib import Path

PREFIX = "/usr/share/fonts/"
DEFAULT_ROOT = Path(__file__).resolve().parent.parent / "legacy" / "fonts"


def remap(path, root):
    """The bundled copy of a Linux font path when the original is missing; anything else is returned unchanged. Pure apart from os.path."""
    if isinstance(path, (str, os.PathLike)):
        p = os.fspath(path)
        if p.startswith(PREFIX) and not os.path.exists(p):
            return str(Path(root) / p[len(PREFIX):])
    return path


def install(root=None):
    root = Path(os.environ.get("LABELS_FONT_ROOT") or root or DEFAULT_ROOT)
    if not root.is_dir():
        return False
    try:
        from reportlab.pdfbase import ttfonts
        old = ttfonts.TTFont.__init__
        ttfonts.TTFont.__init__ = lambda self, name, filename, *a, **k: old(self, name, remap(filename, root), *a, **k)
    except ImportError:
        pass
    try:
        from PIL import ImageFont
        old_t = ImageFont.truetype
        ImageFont.truetype = lambda font=None, *a, **k: old_t(remap(font, root), *a, **k)
    except ImportError:
        pass
    try:
        from fontTools import ttLib
        old_f = ttLib.TTFont.__init__
        ttLib.TTFont.__init__ = lambda self, file=None, *a, **k: old_f(self, remap(file, root), *a, **k)
    except ImportError:
        pass
    return True
