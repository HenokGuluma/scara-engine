"""Unicode-capable fonts for the PDFs (fixes ■ boxes for non-English characters).

Uses DejaVu Sans when available (it is on GitHub's Ubuntu runners); otherwise
falls back to Helvetica.
"""
import os

from reportlab.lib.fonts import addMapping
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

REG, BOLD = "Helvetica", "Helvetica-Bold"
_DIRS = ["/usr/share/fonts/truetype/dejavu", "/usr/share/fonts/dejavu", "/usr/share/fonts/TTF"]
for d in _DIRS:
    r, b = os.path.join(d, "DejaVuSans.ttf"), os.path.join(d, "DejaVuSans-Bold.ttf")
    if os.path.exists(r) and os.path.exists(b):
        pdfmetrics.registerFont(TTFont("DejaVuSans", r))
        pdfmetrics.registerFont(TTFont("DejaVuSans-Bold", b))
        addMapping("DejaVuSans", 0, 0, "DejaVuSans")
        addMapping("DejaVuSans", 1, 0, "DejaVuSans-Bold")
        addMapping("DejaVuSans", 0, 1, "DejaVuSans")
        addMapping("DejaVuSans", 1, 1, "DejaVuSans-Bold")
        REG, BOLD = "DejaVuSans", "DejaVuSans-Bold"
        break
