"""Artistry Creative Studio — the Shelton partner offer, TV and social.

Built around their own room rather than a flat colour: the photo of the
studio is the argument. Someone waiting on a pizza in Shelton sees a place
they'd walk into, then the offer, then the code.

Two rules shaped it:

  * Their logo is a finished card -- dark green ground, gold rule, gold
    corner sprays -- not a transparent wordmark. Floating it over a photo
    would show the seam, so it sits inside a panel whose colour is sampled
    from the logo itself. Panel and logo then read as one object.

  * The mural ("Creativity Feeds The Soul") is the best thing in the frame
    and sits left of centre, so in the wide layouts the panel takes the
    right third, where the photo is only wall and tables. At 1:1 there is no
    right third, so the photo becomes a band across the bottom instead.

The code is set in Figtree, not Big Shoulders: the condensed display zero is
close enough to an O that a code read across a dining room gets typed wrong.

Run:  python3 tv_artistry.py
Out:  Claude outputs/artistry/SquarePeg-Artistry-{TV,Facebook,Instagram}.png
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
PHOTO = ROOT / "src" / "partners" / "artistry-interior.jpg"
PARTNER_LOGO = ROOT / "assets" / "img-src" / "partner-artistry-creative-studio.png"
SP_LOGO = ROOT / "src" / "brand" / "logo-on-dark.png"
OUT = ROOT / "Claude outputs" / "artistry"

for alias, fn in [("D", "big-shoulders-display-latin-900-normal"),
                  ("B", "figtree-latin-800-normal"),
                  ("S", "figtree-latin-700-normal"),
                  ("M", "figtree-latin-600-normal"),
                  ("R", "figtree-latin-400-normal")]:
    pdfmetrics.registerFont(TTFont(alias, str(FONTS / f"{fn}.ttf")))

# All sampled off their logo card, so the panel and the logo inside it are
# the same green and the same gold.
GREEN = HexColor("#2B3A29")
GREEN_D = HexColor("#1E2A1D")
GOLD = HexColor("#DFB46A")
CREAM = HexColor("#F1E4C6")
SAGE = HexColor("#A9BC9A")
WHITE = HexColor("#FFFFFF")

URL = "https://artistry-creative-studio.com/?utm_source=tv&utm_medium=qr"
CODE = "PEG10"
LOGO_AR = 916.0 / 1717.0
SIZES = [("TV", 1920, 1080), ("Facebook", 1200, 630), ("Instagram", 1080, 1080)]


def left(c, t, f, s, x, y, fill):
    c.setFont(f, s); c.setFillColor(fill); c.drawString(x, y, t)


def centered(c, t, f, s, cx, y, fill):
    c.setFont(f, s); c.setFillColor(fill); c.drawCentredString(cx, y, t)


def tracked(c, t, f, s, x, y, track, fill):
    """Glyph by glyph. Big Shoulders sets % hard against the character before
    it, so "10% OFF" collides when drawn as one string."""
    c.setFont(f, s); c.setFillColor(fill)
    for ch in t:
        c.drawString(x, y, ch); x += c.stringWidth(ch, f, s) + track
    return x


def tracked_w(t, f, s, track):
    return sum(pdfmetrics.stringWidth(ch, f, s) + track for ch in t) - track


def tracked_centered(c, t, f, s, cx, y, track, fill):
    tracked(c, t, f, s, cx - tracked_w(t, f, s, track) / 2, y, track, fill)


def place(c, img, x, y, h, anchor="l"):
    im = ImageReader(img)
    iw, ih = im.getSize()
    w = h * iw / ih
    if anchor == "c":
        x -= w / 2
    c.drawImage(im, x, y, w, h, mask="auto")
    return w


def cover(c, path, x, y, w, h, bias=0.5):
    """Fill the box, cropping the overflow. `bias` picks what survives a tall
    crop -- the Instagram band takes 0.62 so the mural stays in frame rather
    than the ceiling."""
    im = Image.open(path).convert("RGB")
    iw, ih = im.size
    scale = max(w / iw, h / ih)
    nw, nh = int(iw * scale + 0.5), int(ih * scale + 0.5)
    im = im.resize((nw, nh), Image.LANCZOS)
    ox = int((nw - w) * 0.5)
    oy = int((nh - h) * bias)
    im = im.crop((ox, oy, ox + int(w), oy + int(h)))
    c.drawImage(ImageReader(im), x, y, w, h)


def scrim(c, x, y, w, h, alpha=0.34, bands=14, band=6):
    """Stacked bands, not one rect: a flat rect's hard edge drew a visible
    seam across the mural."""
    c.saveState(); c.setFillColor(HexColor("#000000"))
    c.setFillAlpha(alpha); c.rect(x, y, w, h, stroke=0, fill=1)
    for i in range(bands):
        c.setFillAlpha(alpha * (1 - (i + 1) / float(bands)))
        c.rect(x, y - (i + 1) * band, w, band, stroke=0, fill=1)
    c.restoreState()


def qr_image(url):
    q = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M,
                      box_size=10, border=0)
    q.add_data(url); q.make(fit=True)
    return q.make_image(fill_color="black", back_color="white").convert("RGB")


def qr_block(c, x, y, side, pad):
    c.setFillColor(WHITE)
    c.roundRect(x - pad, y - pad, side + pad * 2, side + pad * 2, pad * 0.8, stroke=0, fill=1)
    c.drawImage(ImageReader(qr_image(URL)), x, y, side, side)


def draw(path, W, H):
    c = canvas.Canvas(str(path), pagesize=(W, H))
    square = W / float(H) < 1.4
    s = H / 1080.0

    if not square:
        # ---------- wide: TV and Facebook ---------------------------------
        panel = 820 * s
        px = W - panel
        pcx = px + panel / 2

        cover(c, PHOTO, 0, 0, W, H)
        scrim(c, 0, H - 104 * s, px, 104 * s, band=6 * s)

        c.setFillColor(GREEN); c.rect(px, 0, panel, H, stroke=0, fill=1)
        c.setFillColor(GOLD); c.rect(px, 0, 8 * s, H, stroke=0, fill=1)

        lw = 660 * s
        lh = lw * LOGO_AR
        place(c, Image.open(PARTNER_LOGO), pcx, H - 56 * s - lh, lh, anchor="c")

        y = H - 56 * s - lh - 54 * s
        c.setFillColor(HexColor("#4A5C45"))
        c.rect(px + 70 * s, y, panel - 140 * s, 2 * s, stroke=0, fill=1)

        tracked_centered(c, "ONLINE OFFER", "B", 24 * s, pcx, y - 52 * s, 4.2 * s, GOLD)
        tracked_centered(c, "10% OFF", "D", 158 * s, pcx, y - 192 * s, 5 * s, CREAM)
        centered(c, "for Square Peg Rewards members", "M", 32 * s, pcx, y - 244 * s, SAGE)

        side, pad = 222 * s, 20 * s
        qx, qy = px + 74 * s, 120 * s
        qr_block(c, qx, qy, side, pad)

        tx = qx + side + pad + 46 * s
        tracked(c, "SCAN, THEN USE CODE", "B", 21 * s, tx, qy + side - 34 * s, 3.4 * s, GOLD)
        tracked(c, CODE, "B", 74 * s, tx, qy + side - 118 * s, 3 * s, CREAM)
        left(c, "at checkout online", "R", 26 * s, tx, qy + side - 158 * s, SAGE)
        left(c, "artistry-creative-studio.com", "M", 25 * s, tx, qy + 6 * s, GOLD)

        x = 86 * s
        lw2 = place(c, Image.open(SP_LOGO), x, H - 122 * s, 66 * s)
        tracked(c, "A SQUARE PEG PARTNER", "B", 25 * s, x + lw2 + 40 * s,
                H - 100 * s, 4 * s, WHITE)

        bw, bh, bx, by = 880 * s, 232 * s, 86 * s, 92 * s
        c.saveState(); c.setFillColor(GREEN_D); c.setFillAlpha(0.88)
        c.roundRect(bx, by, bw, bh, 18 * s, stroke=0, fill=1); c.restoreState()
        c.setFillColor(GOLD); c.rect(bx, by, 6 * s, bh, stroke=0, fill=1)

        tracked(c, "RIGHT HERE IN SHELTON", "B", 21 * s, bx + 44 * s,
                by + bh - 50 * s, 3.4 * s, GOLD)
        left(c, "Paint nights, kids’ classes", "S", 40 * s, bx + 44 * s,
             by + bh - 104 * s, CREAM)
        left(c, "and private parties", "S", 40 * s, bx + 44 * s,
             by + bh - 150 * s, CREAM)
        left(c, "Every material on the table. Nothing to bring.",
             "R", 25 * s, bx + 44 * s, by + 28 * s, SAGE)

    else:
        # ---------- square: Instagram -------------------------------------
        band = 380 * s                      # the photo, across the bottom
        cx = W / 2.0

        c.setFillColor(GREEN); c.rect(0, band, W, H - band, stroke=0, fill=1)
        cover(c, PHOTO, 0, 0, W, band, bias=0.62)
        c.setFillColor(GOLD); c.rect(0, band - 7 * s, W, 7 * s, stroke=0, fill=1)

        # The panel is only 700pt tall and has to carry the logo, the offer
        # and the code block. At a 525pt logo it could not: the code row ran
        # straight through "10% OFF". 380 is what leaves daylight between all
        # three, so the logo is smaller here than on the wide slides.
        x = 86 * s
        lw2 = place(c, Image.open(SP_LOGO), x, H - 84 * s, 46 * s)
        tracked(c, "A SQUARE PEG PARTNER", "B", 22 * s, x + lw2 + 30 * s,
                H - 68 * s, 3.6 * s, CREAM)

        lw = 380 * s
        lh = lw * LOGO_AR
        place(c, Image.open(PARTNER_LOGO), cx, H - 125 * s - lh, lh, anchor="c")

        yy = H - 125 * s - lh - 26 * s
        c.setFillColor(HexColor("#4A5C45"))
        c.rect(96 * s, yy, W - 192 * s, 2 * s, stroke=0, fill=1)

        tracked_centered(c, "ONLINE OFFER", "B", 21 * s, cx, yy - 36 * s, 4 * s, GOLD)
        tracked_centered(c, "10% OFF", "D", 104 * s, cx, yy - 130 * s, 3.4 * s, CREAM)
        centered(c, "for Square Peg Rewards members", "M", 25 * s, cx, yy - 166 * s, SAGE)

        side, pad = 120 * s, 12 * s
        qx, qy = 86 * s, 400 * s
        qr_block(c, qx, qy, side, pad)

        tx = qx + side + pad + 30 * s
        tracked(c, "SCAN, THEN USE CODE", "B", 18 * s, tx, qy + side - 20 * s, 3 * s, GOLD)
        tracked(c, CODE, "B", 50 * s, tx, qy + side - 80 * s, 2.6 * s, CREAM)
        left(c, "at checkout \u00b7 artistry-creative-studio.com", "R", 20 * s,
             tx, qy + side - 112 * s, SAGE)

        # the what-it-is line, over the photo band
        scrim(c, 0, 0, W, 96 * s, alpha=0.52, bands=10, band=5 * s)
        centered(c, "Paint nights, kids’ classes and private parties in Shelton",
                 "S", 27 * s, cx, 58 * s, WHITE)
        centered(c, "Every material on the table. Nothing to bring.",
                 "R", 22 * s, cx, 26 * s, HexColor("#D9D2C2"))

    c.setTitle("Artistry Creative Studio — 10% off for Square Peg Rewards members")
    c.showPage(); c.save()


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for name, W, H in SIZES:
        stem = OUT / ("SquarePeg-Artistry-%s-%dx%d" % (name, W, H))
        draw(str(stem) + ".pdf", W, H)
        subprocess.run(["pdftoppm", "-r", "72", "-png", "-singlefile",
                        str(stem) + ".pdf", str(stem)], check=True)
        print("wrote", stem.name + ".png")


if __name__ == "__main__":
    main()
