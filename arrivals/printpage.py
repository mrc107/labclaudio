"""Page orientation for the DYMO LabelWriter 450. The 89 x 36 label is laid out in landscape, but the driver takes it with the
36 mm side across the print head and does not rotate PDFs itself, so the PDF page is written portrait (36 x 89 mm), turned 90
degrees clockwise. Confirmed on paper 15 Dec 2026. Print with: -o media=Custom.102.05x252.28 (100 %, no scaling).
The smaller 51 x 29 format is left as it was."""
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas


class _Turned(canvas.Canvas):
    def __init__(self, path, w, h):
        super().__init__(path, pagesize=(h, w))
        self._long = w

    def showPage(self):                                 # first operator of every page: (x, y) -> (y, long side - x)
        self._code.insert(0, "0 -1 1 0 0 %.4f cm" % self._long)
        super().showPage()


def label_canvas(path, w, h):
    """A canvas to draw a w x h (landscape) label on."""
    return _Turned(path, w, h) if w > 80 * mm else canvas.Canvas(path, pagesize=(w, h))
