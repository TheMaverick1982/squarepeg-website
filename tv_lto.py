"""The monthly LTO board — one TV slide per market.

    python3 tv_lto.py            # both markets
    python3 tv_lto.py ct         # just Connecticut

December's menu is identical across markets except the dessert, so the items
live in one dict and each market names the dessert it runs. That is also why
this is a generator rather than two files: the next month the two diverge
somewhere else and nothing here has to change but the data.

Not a copy of the printed menu. A printed menu is read at arm's length with
time to spare; a TV slide gets about four seconds across a dining room, so the
descriptions are trimmed to the part that makes someone order and the type is
sized to be read standing up.

The headline is the credit line, not the food. Every December special was
designed by a customer through Square Peg Labs, which is a far better reason to
look at the board than "specials" is -- and it is the strongest advertisement
Labs will get all month.

No photographs: these dishes are new this month and nobody has shot them yet.
Inventing stand-in food would misrepresent the plate.

Out:  Claude outputs/lto/SquarePeg-LTO-<Month>-<Market>-1920x1080.png
"""
import subprocess
import sys
from pathlib import Path

import qrcode
from reportlab.pdfgen import canvas
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.lib.colors import HexColor

ROOT = Path(__file__).parent
FONTS = ROOT / "src" / "fonts-ttf"
SP_LOGO = ROOT / "src" / "brand" / "logo-on-dark.png"
OUT = ROOT / "Claude outputs" / "lto"

for alias, fn in [("D", "big-shoulders-display-latin-900-normal"),
                  ("B", "figtree-latin-800-normal"),
                  ("S", "figtree-latin-700-normal"),
                  ("M", "figtree-latin-600-normal"),
                  ("R", "figtree-latin-400-normal")]:
    pdfmetrics.registerFont(TTFont(alias, str(FONTS / f"{fn}.ttf")))

INK = HexColor("#12161A")
INK_2 = HexColor("#1B2127")
PANEL = HexColor("#191F25")
CREAM = HexColor("#FBF0E2")
RED = HexColor("#CE2027")
GOLD = HexColor("#E0B65F")
MUTED = HexColor("#98A0A8")
WHITE = HexColor("#FFFFFF")

LABS_URL = "https://squarepegpizzeria.com/play/labs/?utm_source=tv&utm_medium=lto"

MONTH = "DECEMBER"

SANDWICH = [
    ("The Sweet Bird", "16",
     "Roasted chicken, fresh mozzarella, romaine, red and caramelized onions, "
     "roasted red peppers and hot honey, on a 10-inch roll.",
     "Designed by Brian H. · Bolton"),
]

PIZZA = [
    ("Rudolph the Red-Nosed Pizza", "SM 16  ·  LG 26",
     "Red sauce, mozzarella, pepperoni and hot cherry peppers.",
     "Designed by Alan D."),
    ("Prosciutto Problems", "SM 18  ·  LG 28",
     "Parm cream sauce, fresh mozzarella, prosciutto, caramelized onions, "
     "hot cherry peppers and fresh basil.",
     "Designed by Sara S. · Glastonbury"),
]

COCKTAIL = [
    ("Sleigh Bell Splash", "9",
     "Malibu rum and cranberry juice with a lime garnish, in a sugar-rimmed glass.",
     "Designed by Hannah C. · Plainville"),
]

# The only thing that differs between the two markets this month.
DESSERT = {
    "ct": ("Popping Good Cake Pops", "5",
           "Chocolate, strawberry, carrot, red velvet or peanut butter.", None),
    "delray": ("Deep Fried Oreos", "12",
               "Five sandwich cookies deep fried, powdered sugar, chocolate "
               "sauce and a scoop of vanilla ice cream.", None),
}

MARKETS = [("ct", "Connecticut"), ("delray", "Delray Beach")]

W, H = 1920, 1080


# ---------------------------------------------------------------- type tools
def left(c, t, f, s, x, y, fill):
    c.setFont(f, s); c.setFillColor(fill); c.drawString(x, y, t)


def right(c, t, f, s, x, y, fill):
    c.setFont(f, s); c.setFillColor(fill); c.drawRightString(x, y, t)


def centered(c, t, f, s, cx, y, fill):
    c.setFont(f, s); c.setFillColor(fill); c.drawCentredString(cx, y, t)


def tracked(c, t, f, s, x, y, track, fill):
    c.setFont(f, s); c.setFillColor(fill)
    for ch in t:
        c.drawString(x, y, ch); x += c.stringWidth(ch, f, s) + track
    return x


def tracked_w(t, f, s, track):
    return sum(pdfmetrics.stringWidth(ch, f, s) + track for ch in t) - track


def tracked_centered(c, t, f, s, cx, y, track, fill):
    tracked(c, t, f, s, cx - tracked_w(t, f, s, track) / 2, y, track, fill)


def wrap(t, f, s, width):
    out, line = [], ""
    for word in t.split():
        trial = (line + " " + word).strip()
        if pdfmetrics.stringWidth(trial, f, s) <= width:
            line = trial
        else:
            out.append(line); line = word
    if line:
        out.append(line)
    return out


def place(c, img, x, y, h):
    im = ImageReader(img)
    iw, ih = im.getSize()
    w = h * iw / ih
    c.drawImage(im, x, y, w, h, mask="auto")
    return w


# ---------------------------------------------------------------- the blocks
def section(c, x, w, y, label):
    tracked(c, label, "B", 25, x, y, 4.4, RED)
    c.setFillColor(HexColor("#39414A"))
    lw = tracked_w(label, "B", 25, 4.4)
    c.rect(x + lw + 24, y + 8, w - lw - 24, 1.5, stroke=0, fill=1)
    return y - 48


def item(c, x, w, y, name, price, desc, credit):
    """Each item reports where it ended, and the description's own wrapped line
    count drives that -- a fixed per-item height is what lets a three-line
    description walk into the block below it."""
    left(c, name, "S", 38, x, y, CREAM)
    right(c, price, "B", 30, x + w, y + 4, GOLD)

    # The description wraps to the full column: the price sits on the name's
    # baseline, 34pt above the first description line, so nothing collides and
    # reserving the price's width on every line only forced extra wraps.
    y -= 34
    for line in wrap(desc, "R", 24, w):
        left(c, line, "R", 24, x, y, MUTED)
        y -= 29

    if credit:
        y -= 4
        left(c, credit, "M", 23, x, y, GOLD)
        y -= 28
    return y - 24


def labs_card(c, x, y, w, h):
    c.setFillColor(PANEL); c.roundRect(x, y, w, h, 14, stroke=0, fill=1)
    c.setFillColor(RED); c.rect(x, y, 6, h, stroke=0, fill=1)

    q = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M,
                      box_size=10, border=0)
    q.add_data(LABS_URL); q.make(fit=True)
    img = q.make_image(fill_color="black", back_color="white").convert("RGB")
    side = h - 56
    qx, qy = x + 36, y + 28
    c.setFillColor(WHITE)
    c.roundRect(qx - 10, qy - 10, side + 20, side + 20, 8, stroke=0, fill=1)
    c.drawImage(ImageReader(img), qx, qy, side, side)

    tx = qx + side + 44
    tracked(c, "YOUR TURN", "B", 24, tx, y + h - 54, 4.2, RED)
    left(c, "Build one at squarepegpizzeria.com/play/labs", "S", 25,
         tx, y + h - 94, CREAM)
    left(c, "If we pick yours it goes on next month’s menu —", "R", 24,
         tx, y + h - 128, MUTED)
    left(c, "and that dish is on us.", "R", 24, tx, y + h - 158, MUTED)


# ---------------------------------------------------------------- the slide
def draw(path, market, market_label):
    c = canvas.Canvas(str(path), pagesize=(W, H))
    c.setFillColor(INK); c.rect(0, 0, W, H, stroke=0, fill=1)
    c.setStrokeColor(INK_2); c.setLineWidth(2)
    c.rect(26, 26, W - 52, H - 52, stroke=1, fill=0)

    cx = W / 2.0

    lw = place(c, SP_LOGO, cx - 86, H - 118, 58)
    tracked_centered(c, "%s SPECIALS" % MONTH, "D", 118, cx, H - 236, 5, CREAM)
    c.setFillColor(RED); c.rect(cx - 150, H - 274, 300, 5, stroke=0, fill=1)
    centered(c, "Every one of these was designed by a Square Peg customer.",
             "S", 34, cx, H - 330, GOLD)

    top = H - 396
    lx, lw_col = 120, 790
    rx, rw_col = 1010, 790

    y = section(c, lx, lw_col, top, "SANDWICH")
    for name, price, desc, credit in SANDWICH:
        y = item(c, lx, lw_col, y, name, price, desc, credit)

    y = section(c, lx, lw_col, y - 14, "SIGNATURE BRICK OVEN PIZZA")
    for name, price, desc, credit in PIZZA:
        y = item(c, lx, lw_col, y, name, price, desc, credit)

    y2 = section(c, rx, rw_col, top, "DESSERT")
    name, price, desc, credit = DESSERT[market]
    y2 = item(c, rx, rw_col, y2, name, price, desc, credit)

    y2 = section(c, rx, rw_col, y2 - 14, "COCKTAIL")
    for name, price, desc, credit in COCKTAIL:
        y2 = item(c, rx, rw_col, y2, name, price, desc, credit)

    labs_card(c, rx, 120, rw_col, 190)

    left(c, "Here until the 31st, then they’re gone.", "R", 23, lx, 70, MUTED)

    print("    ends:  left %d   right %d   (floor 110)" % (y, y2))
    c.setTitle("Square Peg — %s specials, %s" % (MONTH.title(), market_label))
    c.showPage(); c.save()


def main():
    want = sys.argv[1].lower() if len(sys.argv) > 1 else None
    OUT.mkdir(parents=True, exist_ok=True)
    for key, label in MARKETS:
        if want and want != key:
            continue
        stem = OUT / ("SquarePeg-LTO-%s-%s-1920x1080" % (MONTH.title(), label.replace(" ", "")))
        draw(str(stem) + ".pdf", key, label)
        subprocess.run(["pdftoppm", "-r", "72", "-png", "-singlefile",
                        str(stem) + ".pdf", str(stem)], check=True)
        print("wrote", stem.name + ".png")


if __name__ == "__main__":
    main()
