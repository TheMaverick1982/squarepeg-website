"""Email banner for the three Shelton nights before Christmas.

Writes assets/img-src/shelton-december-email.jpg, which build.py then turns
into a plain JPEG under /img/email/ -- Outlook on Windows renders neither WebP
nor AVIF, and everything the website serves is both.

Typographic on purpose. The three nights have three different pieces of
artwork in three different styles, and none of them crops to a 2:1 email
banner; one of them is a portrait flyer built around a face. A type banner
that names all three dates does the job the hero image has to do here, which
is tell a Shelton customer there are three things on, not sell any one of them.

    python3 email_banner_shelton.py

Palette follows the Nutcracker flyer -- cream ground, deep green, brand red --
so the email and the printed piece read as the same campaign.
"""
import subprocess
from pathlib import Path

from PIL import Image
from reportlab.pdfgen import canvas
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.lib.colors import HexColor

ROOT = Path(__file__).parent
FONTS = ROOT / "src" / "fonts-ttf"
LOGO = ROOT / "src" / "brand" / "logo-src.png"
IMG_SRC = ROOT / "assets" / "img-src"
TMP = ROOT / "Claude outputs" / "_banners"

for alias, fn in [("D", "big-shoulders-display-latin-900-normal"),
                  ("B", "figtree-latin-800-normal"),
                  ("S", "figtree-latin-700-normal"),
                  ("M", "figtree-latin-600-normal"),
                  ("R", "figtree-latin-400-normal")]:
    pdfmetrics.registerFont(TTFont(alias, str(FONTS / f"{fn}.ttf")))

CREAM = HexColor("#FBF0E2")
GREEN = HexColor("#1C5339")
GREEN_2 = HexColor("#2E7150")
RED = HexColor("#D50117")
INK = HexColor("#15181C")
MUTED = HexColor("#6E7A70")

W, H = 1000, 500

NIGHTS = [("DEC 16", "Nutcracker Paint & Sip"),
          ("DEC 18", "Customer Appreciation"),
          ("DEC 23", "Festivus")]


def tracked_w(t, f, s, track):
    return sum(pdfmetrics.stringWidth(ch, f, s) + track for ch in t) - track


def tracked(c, t, f, s, x, y, track, fill):
    # Glyph by glyph: Big Shoulders sets & and $ hard against the next
    # character, and a display line is where that shows.
    c.setFont(f, s); c.setFillColor(fill)
    for ch in t:
        c.drawString(x, y, ch); x += c.stringWidth(ch, f, s) + track


def tracked_centred(c, t, f, s, cx, y, track, fill):
    tracked(c, t, f, s, cx - tracked_w(t, f, s, track) / 2, y, track, fill)


def centred(c, t, f, s, cx, y, fill):
    c.setFont(f, s); c.setFillColor(fill); c.drawCentredString(cx, y, t)


def fit(t, f, target, cap, track_ratio=0.03, lo=10, hi=400):
    for _ in range(40):
        mid = (lo + hi) / 2.0
        if tracked_w(t, f, mid, mid * track_ratio) < target:
            lo = mid
        else:
            hi = mid
    sz = min(lo, cap)
    return sz, sz * track_ratio


def banner(c):
    cx = W / 2.0
    c.setFillColor(CREAM); c.rect(0, 0, W, H, stroke=0, fill=1)

    # A green keyline inset from the edge, so the banner still reads as a card
    # when the mail client puts it on a white ground.
    c.setStrokeColor(GREEN); c.setLineWidth(2.4)
    c.rect(26, 26, W - 52, H - 52, stroke=1, fill=0)

    im = ImageReader(Image.open(LOGO))
    iw, ih = im.getSize()
    lh = 54
    c.drawImage(im, cx - (lh * iw / ih) / 2, H - 118, lh * iw / ih, lh, mask="auto")

    tracked_centred(c, "SHELTON · 320 HOWE AVENUE", "B", 15, cx, H - 150, 3.4, MUTED)

    # Headline. Two lines, each solved to the same measure so the block reads
    # as one shape rather than two sentences that happen to be stacked.
    col = W - 200
    sz, tr = fit("THREE NIGHTS", "D", col, 92)
    tracked_centred(c, "THREE NIGHTS", "D", sz, cx, H - 244, tr, RED)
    sz2, tr2 = fit("BEFORE CHRISTMAS", "D", col, sz)
    tracked_centred(c, "BEFORE CHRISTMAS", "D", sz2, cx, H - 326, tr2, GREEN)

    # The three dates, bottom-up from a fixed baseline rather than a cursor.
    base = 92
    slot = (W - 150) / 3.0
    for i, (when, what) in enumerate(NIGHTS):
        x = 75 + slot * (i + 0.5)
        tracked_centred(c, when, "D", 40, x, base + 34, 1.6, INK)
        centred(c, what, "M", 15.5, x, base + 8, MUTED)
        if i:
            c.setFillColor(GREEN_2)
            c.circle(75 + slot * i, base + 26, 3.4, stroke=0, fill=1)


def main():
    TMP.mkdir(parents=True, exist_ok=True)
    pdf = TMP / "shelton-december.pdf"
    c = canvas.Canvas(str(pdf), pagesize=(W, H))
    banner(c)
    c.showPage(); c.save()
    stem = TMP / "shelton-december"
    subprocess.run(["pdftoppm", "-r", "72", "-png", "-singlefile", str(pdf), str(stem)],
                   check=True)
    out = IMG_SRC / "shelton-december-email.jpg"
    Image.open(str(stem) + ".png").convert("RGB").save(
        out, "JPEG", quality=86, optimize=True, progressive=True)
    print("  %s  %s  %d KB" % (out.name, Image.open(out).size, out.stat().st_size / 1024))
    print("\nnow rebuild so build.py writes /img/email/shelton-december.jpg")


if __name__ == "__main__":
    main()
