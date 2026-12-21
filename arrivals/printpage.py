"""Page orientation for the DYMO LabelWriter 450. The 89 x 36 label is laid out in landscape, but the driver takes it with the
36 mm side across the print head and does not rotate PDFs itself, so the PDF page is written portrait (36 x 89 mm), turned 90
degrees clockwise. Confirmed on paper 15 Dec 2026. Print with: -o media=Custom.102.05x252.28 (100 %, no scaling).
The smaller 51 x 29 format is left as it was.

Every 89 x 36 PDF also carries Acrobat's print presets (ViewerPreferences): Actual size, paper picked by PDF page size,
one-sided. Acrobat Reader then opens its print dialog ready for the DYMO, so printing is just Cmd-P, Print (owner's test
print, 20 Dec 2026). Without them Acrobat used the printer's default 59 x 102 mm paper and turned and shrank the label."""
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfdoc
from reportlab.pdfgen import canvas

PRINT_PRESETS = {"PrintScaling": "None", "Duplex": "Simplex", "PickTrayByPDFSize": "true"}


class _Turned(canvas.Canvas):
    def __init__(self, path, w, h):
        super().__init__(path, pagesize=(h, w))
        self._long = w
        add_print_presets(self)

    def showPage(self):                                 # first operator of every page: (x, y) -> (y, long side - x)
        self._code.insert(0, "0 -1 1 0 0 %.4f cm" % self._long)
        super().showPage()


def add_print_presets(c):
    """Write Acrobat's print-dialog presets into the PDF. ReportLab's checked setter does not know PickTrayByPDFSize
    (a PDF 1.7 key), so that one goes straight into the dictionary; 'true' is written as the PDF boolean true."""
    c.setViewerPreference("PrintScaling", "None")
    c.setViewerPreference("Duplex", "Simplex")
    pdfdoc.PDFDictionary.__setitem__(c._doc.Catalog.ViewerPreferences, "PickTrayByPDFSize", "true")


def label_canvas(path, w, h):
    """A canvas to draw a w x h (landscape) label on."""
    return _Turned(path, w, h) if w > 80 * mm else canvas.Canvas(path, pagesize=(w, h))
