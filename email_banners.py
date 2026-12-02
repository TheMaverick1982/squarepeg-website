"""Email banners for the PJ Day and Golden Pie blasts.

Writes source assets into assets/img-src/, which `build.py` then turns into
plain JPEG under /img/email/ -- Outlook on Windows renders neither WebP nor
AVIF, and everything the website serves is both. Same arrangement as
giftcard-email-hero.png: a generator makes the source, the build makes the
servable file.

    python3 email_banners.py

Out:  assets/img-src/pjday-email.jpg
      assets/img-src/goldenpie-email.jpg

Both are 1000x500, which is the 500px email column at 2x.
"""
import subprocess
import sys
from pathlib import Path

from PIL import Image
from reportlab.pdfgen import canvas
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.lib.colors import HexColor

ROOT = Path(__file__).parent
FONTS = ROOT / "src" / "fonts-ttf"
IMG_SRC = ROOT / "assets" / "img-src"
GOLD_CARD = ROOT / "Claude outputs" / "SquarePeg-GoldenPie-front.png"
TMP = ROOT / "Claude outputs" / "_banners"

for alias, fn in [("D", "big-shoulders-display-latin-900-normal"),
                  ("B", "figtree-latin-800-normal"),
                  ("S", "figtree-latin-700-normal"),
                  ("M", "figtree-latin-600-normal"),
                  ("R", "figtree-latin-400-normal")]:
    pdfmetrics.registerFont(TTFont(alias, str(FONTS / f"{fn}.ttf")))

# PJ Day — same navy and gold as the slides, so the email and the screen match.
NAVY = HexColor("#141B34")
NAVY_2 = HexColor("#1E2748")
CREAM = HexColor("#FBF0E2")
RED = HexColor("#D50117")
GOLD = HexColor("#E8C65A")
MUTED = HexColor("#9AA3C0")

# Golden Pie — the card is the only bright thing, so the ground gets out of
# its way.
INK = HexColor("#0B0B0B")
INK_2 = HexColor("#161310")
BRASS = HexColor("#D4AF37")

W, H = 1000, 500


def tracked(c, t, f, s, x, y, track, fill):
    c.setFont(f, s); c.setFillColor(fill)
    for ch in t:
        c.drawString(x, y, ch); x += c.stringWidth(ch, f, s) + track
    return x


def tracked_w(t, f, s, track):
    return sum(pdfmetrics.stringWidth(ch, f, s) + track for ch in t) - track


def fit(t, f, target, cap, track_ratio=0.03, lo=10, hi=400):
    for _ in range(40):
        mid = (lo + hi) / 2.0
        if tracked_w(t, f, mid, mid * track_ratio) < target:
            lo = mid
        else:
            hi = mid
    sz = min(lo, cap)
    return sz, sz * track_ratio


def left(c, t, f, s, x, y, fill):
    c.setFont(f, s); c.setFillColor(fill); c.drawString(x, y, t)


def render(name, draw_fn, quality=86):
    TMP.mkdir(parents=True, exist_ok=True)
    pdf = TMP / (name + ".pdf")
    c = canvas.Canvas(str(pdf), pagesize=(W, H))
    draw_fn(c)
    c.showPage(); c.save()
    stem = TMP / name
    subprocess.run(["pdftoppm", "-r", "72", "-png", "-singlefile",
                    str(pdf), str(stem)], check=True)
    out = IMG_SRC / (name + ".jpg")
    Image.open(str(stem) + ".png").convert("RGB").save(
        out, "JPEG", quality=quality, optimize=True, progressive=True)
    print("  %-26s %s  %d KB" % (out.name, Image.open(out).size,
                                 out.stat().st_size / 1024))


def pjday(c):
    c.setFillColor(NAVY); c.rect(0, 0, W, H, stroke=0, fill=1)
    band = 112
    c.saveState()
    c.setFillColor(NAVY_2); c.setFillAlpha(0.55)
    x = 0
    while x < W:
        c.rect(x, 0, 38, H, stroke=0, fill=1); x += band
    y = 0
    while y < H:
        c.rect(0, y, W, 38, stroke=0, fill=1); y += band
    c.setFillColor(RED); c.setFillAlpha(0.16)
    x = 66
    while x < W:
        c.rect(x, 0, 4, H, stroke=0, fill=1); c.rect(x + 12, 0, 4, H, stroke=0, fill=1)
        x += band
    y = 66
    while y < H:
        c.rect(0, y, W, 4, stroke=0, fill=1); c.rect(0, y + 12, W, 4, stroke=0, fill=1)
        y += band
    c.restoreState()

    # Type panel, so the headline is never read through a stripe.
    c.saveState(); c.setFillColor(NAVY); c.setFillAlpha(0.72)
    c.rect(38, 38, W - 76, H - 76, stroke=0, fill=1); c.restoreState()
    c.setStrokeColor(GOLD); c.setLineWidth(1.6)
    c.rect(38, 38, W - 76, H - 76, stroke=1, fill=0)

    x = 78
    tracked(c, "FRIDAY, DECEMBER 11", "B", 19, x, H - 108, 3.6, GOLD)
    sz, tr = fit("WEAR YOUR PAJAMAS", "D", W - 2 * x, 86)
    tracked(c, "WEAR YOUR PAJAMAS", "D", sz, x, H - 212, tr, CREAM)
    tracked(c, "TO DINNER", "D", sz, x, H - 296, tr, CREAM)
    c.setFillColor(RED); c.rect(x, H - 332, 86, 4, stroke=0, fill=1)
    left(c, "PJ Day for the Kids · Connecticut Children’s", "M", 21,
         x, H - 380, MUTED)
    left(c, "Nine Connecticut restaurants", "R", 19, x, H - 410, MUTED)


def goldenpie(c):
    c.setFillColor(INK); c.rect(0, 0, W, H, stroke=0, fill=1)
    # A faint warm wash behind the card, so the gold has something to sit in
    # rather than floating on flat black.
    c.saveState()
    for i in range(26):
        c.setFillColor(INK_2); c.setFillAlpha(0.05)
        c.circle(W - 290, H / 2, 300 - i * 9, stroke=0, fill=1)
    c.restoreState()
    c.setStrokeColor(BRASS); c.setLineWidth(1.4)
    c.rect(26, 26, W - 52, H - 52, stroke=1, fill=0)

    # The card, tipped. It is the whole promotion, so it gets the right half
    # and the type stays out of its way.
    im = Image.open(GOLD_CARD).convert("RGBA")
    cw = 470
    ch = cw * im.height / im.width
    c.saveState()
    c.translate(W - 258, H / 2)
    c.rotate(-7)
    c.drawImage(ImageReader(im), -cw / 2, -ch / 2, cw, ch, mask="auto")
    c.restoreState()

    x = 70
    col = 430
    tracked(c, "HIDDEN IN PLAIN SIGHT", "B", 18, x, H - 142, 3.6, BRASS)
    sz, tr = fit("THE GOLDEN", "D", col, 76)
    tracked(c, "THE GOLDEN", "D", sz, x, H - 232, tr, CREAM)
    tracked(c, "PIE", "D", sz, x, H - 306, tr, CREAM)
    left(c, "Find one, eat free.", "S", 25, x, H - 358, BRASS)


def main():
    if not GOLD_CARD.exists():
        sys.exit("missing %s -- run card_golden_pie.py first" % GOLD_CARD)
    print("writing email banner sources:")
    render("pjday-email", pjday)
    render("goldenpie-email", goldenpie)
    print("\nnow rebuild so build.py writes /img/email/*.jpg from these.")


if __name__ == "__main__":
    main()
