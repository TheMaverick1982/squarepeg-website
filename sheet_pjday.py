"""The 8.5x11 a server holds up at the table on PJ Day.

One job: get a phone pointed at the donation page. So the QR is four inches
across and everything else on the sheet is support for it.

Desktop-printer ready to the house rules -- letter, no bleed, white border,
white ground -- and deliberately light: the QR is the only large block of ink
on the page, and coverage is reported at the end of every run.

The QR is drawn as vector rectangles rather than placed as an image, so it
stays crisp at any size and on any printer. A raster QR scaled to four inches
is where fuzzy module edges come from, and a fuzzy QR is a sheet nobody can
use.

Run:  python3 sheet_pjday.py
Out:  Claude outputs/pjday/SquarePeg-PJDay-ServerSheet-8.5x11.pdf (+ .png proof)
"""
import subprocess
from pathlib import Path

import qrcode
from PIL import Image
from reportlab.pdfgen import canvas
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.lib.colors import HexColor

ROOT = Path(__file__).parent
FONTS = ROOT / "src" / "fonts-ttf"
LOGO = ROOT / "src" / "brand" / "logo-src.png"
OUT = ROOT / "Claude outputs" / "pjday"

for alias, fn in [("D", "big-shoulders-display-latin-900-normal"),
                  ("B", "figtree-latin-800-normal"),
                  ("S", "figtree-latin-700-normal"),
                  ("M", "figtree-latin-600-normal"),
                  ("R", "figtree-latin-400-normal")]:
    pdfmetrics.registerFont(TTFont(alias, str(FONTS / f"{fn}.ttf")))

INK = HexColor("#15181C")
GREY = HexColor("#5E646B")
GREY_2 = HexColor("#8A9098")
RED = HexColor("#D50117")
LINE = HexColor("#D8D4CE")

W, H = 612, 792                      # US Letter, portrait
MARGIN = 40                          # the white border; nothing prints outside it
DONATE = "https://give.connecticutchildrens.org/team/867895"


def centred(c, t, f, s, cx, y, fill):
    c.setFont(f, s); c.setFillColor(fill); c.drawCentredString(cx, y, t)


def tracked_w(t, f, s, track):
    return sum(pdfmetrics.stringWidth(ch, f, s) + track for ch in t) - track


def tracked_centred(c, t, f, s, cx, y, track, fill):
    c.setFont(f, s); c.setFillColor(fill)
    x = cx - tracked_w(t, f, s, track) / 2
    for ch in t:
        c.drawString(x, y, ch); x += c.stringWidth(ch, f, s) + track


def fit(t, f, target, cap, track_ratio=0.03, lo=6, hi=300):
    for _ in range(40):
        mid = (lo + hi) / 2.0
        if tracked_w(t, f, mid, mid * track_ratio) < target:
            lo = mid
        else:
            hi = mid
    sz = min(lo, cap)
    return sz, sz * track_ratio


def qr_vector(c, url, x, y, side):
    """Draw the QR as filled rectangles. Returns the module count so the run
    can report it -- a module count that jumps between runs means the URL
    changed length and the sheet needs reprinting."""
    q = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, border=0)
    q.add_data(url); q.make(fit=True)
    m = q.get_matrix()
    n = len(m)
    step = side / float(n)
    c.setFillColor(HexColor("#000000"))
    for r, row in enumerate(m):
        run = 0
        for col in range(n + 1):
            on = col < n and row[col]
            if on:
                run += 1
                continue
            if run:
                # Draw each horizontal run as one rectangle rather than one per
                # module: fewer path ops, and no hairline seams between
                # neighbours where a printer rounds coordinates.
                c.rect(x + (col - run) * step, y + (n - 1 - r) * step,
                       run * step + 0.12, step + 0.12, stroke=0, fill=1)
                run = 0
    return n


def ink_coverage(png):
    import numpy as np
    a = np.array(Image.open(png).convert("L")).astype(float)
    return (255 - a).mean() / 255 * 100


def sheet():
    OUT.mkdir(parents=True, exist_ok=True)
    pdf = OUT / "SquarePeg-PJDay-ServerSheet-8.5x11.pdf"
    c = canvas.Canvas(str(pdf), pagesize=(W, H))
    cx = W / 2.0

    # White page. Only a hairline frame, so the sheet reads as a card without
    # paying for a border in ink.
    c.setStrokeColor(LINE); c.setLineWidth(1)
    c.rect(MARGIN, MARGIN, W - 2 * MARGIN, H - 2 * MARGIN, stroke=1, fill=0)

    # Laid out bottom-up from the footer: the fine print and the footer rule
    # are fixed, the QR block sits above them, and the headline takes what is
    # left. Sized downward from the logo, the red rule landed inside the QR
    # and the sub-line landed on top of the fine print.
    im = ImageReader(Image.open(LOGO))
    iw, ih = im.getSize()
    lh = 42
    c.drawImage(im, cx - (lh * iw / ih) / 2, 702, lh * iw / ih, lh, mask="auto")

    tracked_centred(c, "FRIDAY, DECEMBER 11", "B", 15, cx, 672, 3.2, RED)

    t = "PJ DAY FOR THE KIDS"
    sz, tr = fit(t, "D", W - 2 * MARGIN - 30, 86)
    tracked_centred(c, t, "D", sz, cx, 610, tr, INK)

    centred(c, "Connecticut Children’s Center for Cancer & Blood Disorders",
            "M", 15, cx, 580, GREY)

    c.setFillColor(RED); c.rect(cx - 45, 558, 90, 3, stroke=0, fill=1)

    # The QR. 3.6 inches, which is what makes this scannable at arm's length
    # across a table rather than something a guest has to take hold of.
    side = 260
    qy = 278
    n = qr_vector(c, DONATE, cx - side / 2, qy, side)

    tracked_centred(c, "SCAN TO DONATE", "D", 46, cx, 219, 5, INK)
    centred(c, "Any amount. It goes straight to the hospital.", "M", 15, cx, 193, GREY)

    fine = [
        "Donations go directly to Connecticut Children’s Foundation, Inc., a 501(c)(3), through",
        "Square Peg’s team fundraising page. Square Peg is not donating a share of your bill and",
        "never holds your money. Around 120 Connecticut children are diagnosed with cancer at",
        "that center every year. Donations are tax deductible.",
    ]
    y = 160
    for line in fine:
        centred(c, line, "R", 9.5, cx, y, GREY_2); y -= 13

    c.setStrokeColor(LINE); c.setLineWidth(0.8)
    c.line(MARGIN + 80, 96, W - MARGIN - 80, 96)
    centred(c, "squarepegpizzeria.com/pj-day", "M", 11, cx, 78, GREY)

    c.setTitle("Square Peg — PJ Day donation sheet")
    c.showPage(); c.save()

    stem = str(pdf)[:-4]
    subprocess.run(["pdftoppm", "-r", "150", "-png", "-singlefile", str(pdf), stem],
                   check=True)
    png = stem + ".png"
    print("  ", pdf.name)
    print("   QR: %d modules at %.2f in, vector" % (n, side / 72.0))
    print("   ink coverage: %.1f%%  (letter, no bleed, white border)" % ink_coverage(png))
    return pdf, png


if __name__ == "__main__":
    sheet()
