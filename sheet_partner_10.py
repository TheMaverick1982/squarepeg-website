"""The 8.5x11 partner handout: 10% off at Square Peg.

The letter-size companion to the 18x24 partner poster. Two differences from
the poster, both deliberate:

  * No photographs. This prints on a partner's own office printer, so the
    page is white and the ink goes on type and two QR codes. Coverage is
    reported at the end of every run.
  * No receipt. The poster said "bring in your receipt from today, or just
    tell us you saw this poster", which makes the offer depend on a partner
    transaction and gives a server something to adjudicate. This version is
    simply: photograph the sheet, show it to your server. Nothing to keep,
    nothing to prove.

The QRs are drawn as vector rectangles rather than placed as images, so they
stay crisp at any size and on any printer.

Run:  python3 sheet_partner_10.py
Out:  Claude outputs/partner/SquarePeg-Partner-10Off-8.5x11.pdf (+ .png proof)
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
OUT = ROOT / "Claude outputs" / "partner"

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
GOLD = HexColor("#B8860B")      # darker than the poster's: readable on white
LINE = HexColor("#D8D4CE")

W, H = 612, 792                 # US Letter, portrait
MARGIN = 40                     # the white border; nothing prints outside it

LOCATIONS_URL = "https://squarepegpizzeria.com/locations/?utm_source=partner-sheet"
REWARDS_URL = "https://onelink.to/squarepeg-app"


def centred(c, t, f, s, cx, y, fill):
    c.setFont(f, s); c.setFillColor(fill); c.drawCentredString(cx, y, t)


def tracked_w(t, f, s, track):
    return sum(pdfmetrics.stringWidth(ch, f, s) + track for ch in t) - track


def tracked_centred(c, t, f, s, cx, y, track, fill):
    c.setFont(f, s); c.setFillColor(fill)
    x = cx - tracked_w(t, f, s, track) / 2
    for ch in t:
        c.drawString(x, y, ch); x += c.stringWidth(ch, f, s) + track


def fit(t, f, target, cap, track_ratio=0.03, lo=6, hi=320):
    for _ in range(40):
        mid = (lo + hi) / 2.0
        if tracked_w(t, f, mid, mid * track_ratio) < target:
            lo = mid
        else:
            hi = mid
    sz = min(lo, cap)
    return sz, sz * track_ratio


# These two match sheet_pjday.py. If a third print sheet needs them they
# should move into a shared module; two copies is not yet worth the import.
def qr_vector(c, url, x, y, side):
    q = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, border=0)
    q.add_data(url); q.make(fit=True)
    m = q.get_matrix()
    n = len(m)
    step = side / float(n)
    c.setFillColor(HexColor("#000000"))
    for r, row in enumerate(m):
        run = 0
        for col in range(n + 1):
            if col < n and row[col]:
                run += 1
                continue
            if run:
                # One rect per horizontal run: fewer path ops, and no hairline
                # seams where a printer rounds neighbouring module edges.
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
    pdf = OUT / "SquarePeg-Partner-10Off-8.5x11.pdf"
    c = canvas.Canvas(str(pdf), pagesize=(W, H))
    cx = W / 2.0

    c.setStrokeColor(LINE); c.setLineWidth(1)
    c.rect(MARGIN, MARGIN, W - 2 * MARGIN, H - 2 * MARGIN, stroke=1, fill=0)

    # ---- top -------------------------------------------------------------
    im = ImageReader(Image.open(LOGO))
    iw, ih = im.getSize()
    lh = 42
    c.drawImage(im, cx - (lh * iw / ih) / 2, 690, lh * iw / ih, lh, mask="auto")

    tracked_centred(c, "HOME OF THE DETROIT-STYLE PIZZA", "B", 14, cx, 660, 3.4, GOLD)

    # ---- the offer -------------------------------------------------------
    t = "10% OFF"
    sz, tr = fit(t, "D", W - 2 * MARGIN - 80, 150)
    tracked_centred(c, t, "D", sz, cx, 530, tr, RED)

    tracked_centred(c, "YOUR MEAL AT SQUARE PEG PIZZERIA", "B", 19, cx, 500, 2.6, INK)

    c.setStrokeColor(LINE); c.setLineWidth(0.9)
    c.line(MARGIN + 90, 474, W - MARGIN - 90, 474)

    # ---- how to use it ---------------------------------------------------
    centred(c, "Take a picture of this and show it to your server.", "S", 21,
            cx, 446, INK)
    centred(c, "Good for your next order.", "M", 17, cx, 414, GREY)
    centred(c, "Dough made fresh from scratch, never frozen.", "R", 14, cx, 378, GREY_2)

    # ---- the two codes ---------------------------------------------------
    side = 108
    qy = 186
    lx, rx = cx - 150, cx + 150          # column centres
    for x, url, eyebrow, head in [
        (lx, LOCATIONS_URL, "WHERE TO FIND US", "Ten locations"),
        (rx, REWARDS_URL, "SQUARE PEG REWARDS", "$5 off your first order"),
    ]:
        tracked_centred(c, eyebrow, "B", 10, x, 338, 2.2, GOLD)
        centred(c, head, "S", 15, x, 316, INK)
        qr_vector(c, url, x - side / 2, qy, side)
        tracked_centred(c, "SCAN", "B", 9, x, 170, 2.4, GREY_2)

    # ---- terms -----------------------------------------------------------
    fine = [
        "One offer per customer, per table, per visit. Good for your next order. 10% off food and drink before tax",
        "and gratuity. Not combinable with any other offer, discount, promotion or reward. Dine in or take out,",
        "ordered in person — not valid on online orders or third-party delivery apps. No cash value.",
        "Square Peg Pizzeria reserves the right to end this offer at any time.",
    ]
    y = 136
    for line in fine:
        centred(c, line, "R", 8.5, cx, y, GREY_2); y -= 12

    c.setStrokeColor(LINE); c.setLineWidth(0.8)
    c.line(MARGIN + 80, 76, W - MARGIN - 80, 76)
    centred(c, "squarepegpizzeria.com", "M", 11, cx, 58, GREY)

    c.setTitle("Square Peg Pizzeria — 10% off")
    c.showPage(); c.save()

    stem = str(pdf)[:-4]
    subprocess.run(["pdftoppm", "-r", "150", "-png", "-singlefile", str(pdf), stem],
                   check=True)
    png = stem + ".png"
    print("  ", pdf.name)
    print("   ink coverage: %.1f%%  (letter, no bleed, white border, no photos)"
          % ink_coverage(png))
    return pdf, png


if __name__ == "__main__":
    sheet()
