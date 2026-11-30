"""TV slide — Artistry Creative Studio, the Shelton partner offer.

Built around their own room rather than a flat colour: the photo of the
studio is the argument. Someone waiting on a pizza in Shelton sees a place
they'd walk into, then the offer, then the code.

Two rules shaped the layout:

  * Their logo is a finished card -- dark green ground, gold rule, gold
    corner sprays -- not a transparent wordmark. Floating it over a photo
    would show the seam, so it sits inside a deep-green panel whose colour
    is sampled from the logo itself. Panel and logo then read as one object.

  * The mural ("Creativity Feeds The Soul") is the best thing in the frame
    and sits left of centre, so the panel takes the right third, where the
    photo is only wall and tables.

The code is set in Figtree, not Big Shoulders: the condensed display zero is
close enough to an O that a code read across a dining room gets typed wrong.

Run:  python3 tv_artistry.py
Out:  Claude outputs/tv-slide-artistry-1920x1080.{png,jpg,pdf}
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
OUT = ROOT / "Claude outputs"

for alias, fn in [("D", "big-shoulders-display-latin-900-normal"),
                  ("B", "figtree-latin-800-normal"),
                  ("S", "figtree-latin-700-normal"),
                  ("M", "figtree-latin-600-normal"),
                  ("R", "figtree-latin-400-normal")]:
    pdfmetrics.registerFont(TTFont(alias, str(FONTS / f"{fn}.ttf")))

# All four sampled off their logo card, so the panel and the logo sitting
# inside it are the same green and the same gold.
GREEN = HexColor("#2B3A29")
GREEN_D = HexColor("#1E2A1D")
GOLD = HexColor("#DFB46A")
CREAM = HexColor("#F1E4C6")
SAGE = HexColor("#A9BC9A")      # muted cream-green for secondary lines
WHITE = HexColor("#FFFFFF")

W, H = 1920, 1080
PANEL = 820
PX = W - PANEL                   # panel left edge
PCX = PX + PANEL / 2
URL = "https://artistry-creative-studio.com/?utm_source=tv&utm_medium=qr"
CODE = "PEG10"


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


def cover(c, path, x, y, w, h):
    """Fill the box, cropping the overflow -- the photo is 1.77:1 and the
    slide is 1.78:1, so this trims a few pixels rather than reframing."""
    im = Image.open(path).convert("RGB")
    iw, ih = im.size
    scale = max(w / iw, h / ih)
    nw, nh = int(iw * scale + 0.5), int(ih * scale + 0.5)
    im = im.resize((nw, nh), Image.LANCZOS)
    ox, oy = (nw - int(w)) // 2, (nh - int(h)) // 2
    im = im.crop((ox, oy, ox + int(w), oy + int(h)))
    c.drawImage(ImageReader(im), x, y, w, h)


def qr_image(url):
    q = qrcode.QRCode(version=None, error_correction=qrcode.constants.ERROR_CORRECT_M,
                      box_size=10, border=0)
    q.add_data(url); q.make(fit=True)
    return q.make_image(fill_color="black", back_color="white").convert("RGB"), len(q.get_matrix())


def draw():
    c = canvas.Canvas(str(OUT / "tv-slide-artistry-1920x1080.pdf"), pagesize=(W, H))

    # ---- the room --------------------------------------------------------
    cover(c, PHOTO, 0, 0, W, H)

    # Scrim along the top so the Square Peg line holds where a ceiling light
    # falls behind it. Stacked bands rather than one rect: the hard bottom
    # edge of a flat 30% rect drew a visible seam across the mural.
    c.saveState(); c.setFillColor(HexColor("#000000"))
    c.setFillAlpha(0.34); c.rect(0, H - 104, PX, 104, stroke=0, fill=1)
    for i in range(14):
        c.setFillAlpha(0.34 * (1 - (i + 1) / 14.0))
        c.rect(0, H - 104 - (i + 1) * 6, PX, 6, stroke=0, fill=1)
    c.restoreState()

    # ---- right-hand panel ------------------------------------------------
    c.setFillColor(GREEN); c.rect(PX, 0, PANEL, H, stroke=0, fill=1)
    c.setFillColor(GOLD); c.rect(PX, 0, 8, H, stroke=0, fill=1)

    # their logo card, given its own margin -- it brings its own gold border
    lw = 660
    lh = lw * 916.0 / 1717.0
    place(c, Image.open(PARTNER_LOGO), PCX, H - 56 - lh, lh, anchor="c")

    y = H - 56 - lh - 54
    c.setFillColor(HexColor("#4A5C45")); c.rect(PX + 70, y, PANEL - 140, 2, stroke=0, fill=1)

    # ---- the offer -------------------------------------------------------
    tracked_centered(c, "ONLINE OFFER", "B", 24, PCX, y - 52, 4.2, GOLD)
    tracked_centered(c, "10% OFF", "D", 158, PCX, y - 192, 5, CREAM)
    centered(c, "for Square Peg Rewards members", "M", 32, PCX, y - 244, SAGE)

    # ---- scan + code, side by side ---------------------------------------
    img, modules = qr_image(URL)
    px_per = max(5, round(210 / modules))
    side = px_per * modules
    pad = 20
    qx, qy = PX + 74, 120
    c.setFillColor(WHITE)
    c.roundRect(qx - pad, qy - pad, side + pad * 2, side + pad * 2, 16, stroke=0, fill=1)
    c.drawImage(ImageReader(img), qx, qy, side, side)

    tx = qx + side + pad + 46
    tracked(c, "SCAN, THEN USE CODE", "B", 21, tx, qy + side - 34, 3.4, GOLD)
    # Figtree for the code itself -- see the module docstring.
    tracked(c, CODE, "B", 74, tx, qy + side - 118, 3, CREAM)
    left(c, "at checkout online", "R", 26, tx, qy + side - 158, SAGE)
    left(c, "artistry-creative-studio.com", "M", 25, tx, qy + 6, GOLD)

    # ---- Square Peg's own mark, top left over the ceiling ----------------
    x = 86
    lw2 = place(c, Image.open(SP_LOGO), x, H - 122, 66)
    tracked(c, "A SQUARE PEG PARTNER", "B", 25, x + lw2 + 40, H - 100, 4, WHITE)

    # ---- what they actually do, bottom left over the table ---------------
    # 232 tall, not 196: at 196 the last line of copy sat on the baseline of
    # the line above it.
    bw, bh, bx, by = 880, 232, 86, 92
    c.saveState(); c.setFillColor(GREEN_D); c.setFillAlpha(0.88)
    c.roundRect(bx, by, bw, bh, 18, stroke=0, fill=1); c.restoreState()
    c.setFillColor(GOLD); c.rect(bx, by, 6, bh, stroke=0, fill=1)

    tracked(c, "RIGHT HERE IN SHELTON", "B", 21, bx + 44, by + bh - 50, 3.4, GOLD)
    left(c, "Paint nights, kids’ classes", "S", 40, bx + 44, by + bh - 104, CREAM)
    left(c, "and private parties", "S", 40, bx + 44, by + bh - 150, CREAM)
    left(c, "Every material on the table. Nothing to bring.",
         "R", 25, bx + 44, by + 28, SAGE)

    c.setTitle("Artistry Creative Studio — 10% off for Square Peg Rewards members")
    c.showPage(); c.save()
    return modules, side


def main():
    OUT.mkdir(exist_ok=True)
    modules, side = draw()
    stem = OUT / "tv-slide-artistry-1920x1080"
    subprocess.run(["pdftoppm", "-r", "72", "-png", "-singlefile",
                    str(stem) + ".pdf", str(stem)], check=True)
    Image.open(str(stem) + ".png").convert("RGB").save(str(stem) + ".jpg", quality=92)
    print("QR: %d modules at %dpx" % (modules, side))
    print("wrote", stem.name + ".png / .jpg / .pdf")


if __name__ == "__main__":
    main()
