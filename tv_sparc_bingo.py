"""Sweaters, Slices & Bingo - SPARC young professionals mixer, East Hartford.

Thu Dec 3 2026, 5:30-7:30pm. The Chamber's event in our dining room, so this
is co-branded: their mark and ours both sit on it, neither one dominant.

Three pieces from one layout engine:
  TV slide   1920x1080  - with QR, it's a screen people stand in front of
  Instagram  1080x1080  - no QR, a QR in a feed is a dead square
  Facebook   1200x630   - no QR

Art direction is deliberately not our usual char-and-ember: the Chamber's
palette is river blue to green, so the ground is a deep evening navy with a
blue-green gradient rule lifted from their wave mark, and the only ember red
is the bingo card. Reads as "their event, our room" rather than a Square Peg
promo.

The free drink on their listing is left off on purpose -- we don't give away
alcohol and whose tab it is was never confirmed.

Run:  python3 tv_sparc_bingo.py
Out:  Claude outputs/sparc-bingo/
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
SP_LOGO = ROOT / "src" / "brand" / "logo-src.png"
CHAMBER = ROOT / "src" / "partners" / "crv-chamber-logo.png"
OUT = ROOT / "Claude outputs" / "sparc-bingo"

for alias, fn in [("D", "big-shoulders-display-latin-900-normal"),
                  ("B", "figtree-latin-800-normal"),
                  ("S", "figtree-latin-700-normal"),
                  ("M", "figtree-latin-600-normal"),
                  ("R", "figtree-latin-400-normal")]:
    pdfmetrics.registerFont(TTFont(alias, str(FONTS / f"{fn}.ttf")))

NAVY = HexColor("#0E1F2E")
NAVY_2 = HexColor("#13293B")
RIVER = HexColor("#35A8DC")
TEAL = HexColor("#1C8C8C")
PINE = HexColor("#0E7A4A")
CREAM = HexColor("#FBF7F2")
DIM = HexColor("#9DB2C2")
EMBER = HexColor("#D50117")
WHITE = HexColor("#FFFFFF")
GOLD = HexColor("#E8C65A")

URL = ("https://www.crvchamber.org/events/register/19515"
       "?utm_source=squarepeg&utm_medium=tv")


def centered(c, t, f, s, cx, y, fill):
    c.setFont(f, s); c.setFillColor(fill); c.drawCentredString(cx, y, t)


def left(c, t, f, s, x, y, fill):
    c.setFont(f, s); c.setFillColor(fill); c.drawString(x, y, t)


def tracked(c, t, f, s, x, y, track, fill):
    """Big Shoulders sets & and $ hard against the next glyph, so every
    display line goes down one character at a time."""
    c.setFont(f, s); c.setFillColor(fill)
    for ch in t:
        c.drawString(x, y, ch); x += c.stringWidth(ch, f, s) + track
    return x


def tracked_w(t, f, s, track):
    return sum(pdfmetrics.stringWidth(ch, f, s) + track for ch in t) - track


def tracked_c(c, t, f, s, cx, y, track, fill):
    tracked(c, t, f, s, cx - tracked_w(t, f, s, track) / 2, y, track, fill)


def wrap(c, text, f, s, width):
    out, line = [], ""
    for word in text.split():
        trial = (line + " " + word).strip()
        if c.stringWidth(trial, f, s) <= width:
            line = trial
        else:
            out.append(line); line = word
    if line:
        out.append(line)
    return out


def white_mark():
    """Our logo flattened to white; the on-dark file is still the red mark."""
    src = Image.open(SP_LOGO).convert("RGBA")
    flat = Image.new("RGBA", src.size, (255, 255, 255, 0))
    flat.putalpha(src.getchannel("A"))
    return flat


def light_mark(path):
    """Chamber mark flattened to cream. Their logo is grey/blue/green on
    transparency and the greys vanish on navy, so it goes down as one tone."""
    src = Image.open(path).convert("RGBA")
    flat = Image.new("RGBA", src.size, (251, 247, 242, 0))
    flat.putalpha(src.getchannel("A"))
    return flat


def place(c, img, x, y, h, anchor="l"):
    im = ImageReader(img)
    iw, ih = im.getSize()
    w = h * iw / ih
    if anchor == "c":
        x -= w / 2
    elif anchor == "r":
        x -= w
    c.drawImage(im, x, y, w, h, mask="auto")
    return w


def qr_image(url):
    q = qrcode.QRCode(version=None, error_correction=qrcode.constants.ERROR_CORRECT_M,
                      box_size=10, border=0)
    q.add_data(url); q.make(fit=True)
    return q.make_image(fill_color="black", back_color="white").convert("RGB"), len(q.get_matrix())


def river(c, y, w, h=7):
    """A flat nod to the Chamber's wave mark: one rule, blue to green."""
    steps = 120
    for i in range(steps):
        t = i / (steps - 1)
        if t < 0.5:
            u = t * 2
            col = HexColor("#%02X%02X%02X" % (
                int(0x35 + (0x1C - 0x35) * u),
                int(0xA8 + (0x8C - 0xA8) * u),
                int(0xDC + (0x8C - 0xDC) * u)))
        else:
            u = (t - 0.5) * 2
            col = HexColor("#%02X%02X%02X" % (
                int(0x1C + (0x0E - 0x1C) * u),
                int(0x8C + (0x7A - 0x8C) * u),
                int(0x8C + (0x4A - 0x8C) * u)))
        c.setFillColor(col)
        c.rect(i * w / steps, y, w / steps + 1, h, stroke=0, fill=1)


def bingo_card(c, x, y, size, seed=7):
    """A small original bingo card. B-I-N-G-O across the top, a free centre
    square. Numbers are drawn from a fixed seed so every render matches."""
    import random
    rnd = random.Random(seed)
    cell = size / 5
    c.setFillColor(CREAM)
    c.roundRect(x - 10, y - 10, size + 20, size + 20 + cell * 0.72, 12, stroke=0, fill=1)

    hy = y + size + 6
    for i, ch in enumerate(("B", "I", "N", "G", "O")):
        centered(c, ch, "D", cell * 0.66, x + cell * (i + 0.5), hy, EMBER)

    cols = [rnd.sample(range(1 + 15 * i, 16 + 15 * i), 5) for i in range(5)]
    c.setStrokeColor(HexColor("#D8CEC2")); c.setLineWidth(1.4)
    for i in range(5):
        for j in range(5):
            cx0, cy0 = x + cell * i, y + cell * (4 - j)
            c.rect(cx0, cy0, cell, cell, stroke=1, fill=0)
            if i == 2 and j == 2:
                c.setFillColor(EMBER)
                c.circle(cx0 + cell / 2, cy0 + cell / 2, cell * 0.33, stroke=0, fill=1)
                centered(c, "FREE", "B", cell * 0.21, cx0 + cell / 2,
                         cy0 + cell / 2 - cell * 0.075, WHITE)
            else:
                centered(c, str(cols[i][j]), "S", cell * 0.36, cx0 + cell / 2,
                         cy0 + cell * 0.32, HexColor("#2B2B2B"))


def draw(path, W, H, qr=True):
    c = canvas.Canvas(str(path), pagesize=(W, H))
    # Scale on whichever axis runs out first, or the 16:9 layout overflows
    # the shorter Facebook canvas.
    sq = min(W / 1920.0, H / 1080.0)
    wide = W / float(H) > 1.4
    SAFE = 92 * sq if wide else 78 * sq

    # ---- ground ---------------------------------------------------------
    c.setFillColor(NAVY); c.rect(0, 0, W, H, stroke=0, fill=1)
    c.setFillColor(NAVY_2)
    c.circle(W * 0.80, H * 0.72, W * 0.34, stroke=0, fill=1)
    river(c, H - 10 * sq, W, 10 * sq)
    river(c, 0, W, 10 * sq)

    if wide:
        # =============== 16:9 — card on the right, words on the left =====
        x = SAFE
        place(c, white_mark(), x, H - 118 * sq, 50 * sq)
        place(c, light_mark(CHAMBER), x + 232 * sq, H - 128 * sq, 70 * sq)

        y = H - 236 * sq
        tracked(c, "SPARC YOUNG PROFESSIONALS HOLIDAY MIXER", "B", 23 * sq, x, y, 4.6 * sq, RIVER)

        y -= 104 * sq
        tracked(c, "SWEATERS,", "D", 104 * sq, x, y, 4 * sq, CREAM)
        y -= 94 * sq
        tracked(c, "SLICES", "D", 104 * sq, x, y, 4 * sq, CREAM)
        sw = tracked_w("SLICES", "D", 104 * sq, 4 * sq)
        tracked(c, "& BINGO", "D", 104 * sq, x + sw + 30 * sq, y, 4 * sq, GOLD)

        y -= 62 * sq
        river(c, y, 210 * sq, 6 * sq)

        y -= 86 * sq
        dw = tracked_w("THU DEC 3", "D", 76 * sq, 4 * sq)
        tracked(c, "THU DEC 3", "D", 76 * sq, x, y, 4 * sq, CREAM)
        c.setFillColor(TEAL)
        c.roundRect(x + dw + 34 * sq, y - 14 * sq, 238 * sq, 76 * sq, 12 * sq, stroke=0, fill=1)
        centered(c, "5:30 – 7:30 PM", "B", 31 * sq, x + dw + 34 * sq + 119 * sq,
                 y + 12 * sq, WHITE)

        y -= 72 * sq
        for line in wrap(c, "A few rounds of holiday bingo, pizza samples and fried "
                            "dough out of our kitchen, and the happy hour menu right "
                            "through it.", "R", 28 * sq, 820 * sq):
            left(c, line, "R", 28 * sq, x, y, DIM); y -= 40 * sq

        y -= 26 * sq
        left(c, "Free for SPARC members", "B", 30 * sq, x, y, CREAM)
        y -= 40 * sq
        left(c, "$25 for non-members under 40", "B", 30 * sq, x, y, CREAM)

        left(c, "Square Peg East Hartford  ·  130 Long Hill St",
             "M", 24 * sq, x, SAFE + 34 * sq, HexColor("#7D93A5"))

        bingo_card(c, W - SAFE - 430 * sq, H * 0.46, 430 * sq)

        if qr:
            img, modules = qr_image(URL)
            px_per = max(4, round(168 * sq / modules))
            side = px_per * modules
            qx = W - SAFE - side
            qy = SAFE + 26 * sq
            c.setFillColor(CREAM)
            c.roundRect(qx - 14 * sq, qy - 14 * sq, side + 28 * sq, side + 28 * sq,
                        12 * sq, stroke=0, fill=1)
            c.drawImage(ImageReader(img), qx, qy, side, side)
            centered(c, "SCAN TO REGISTER", "B", 22 * sq, qx + side / 2,
                     qy + side + 26 * sq, CREAM)
    else:
        # =============== square — stacked, centred ========================
        # Explicit baselines as a fraction of height: a running cursor walked
        # the copy straight through the bingo card.
        cx = W / 2
        s = W / 1080.0
        h = H / 1080.0

        place(c, white_mark(), cx - 108 * s, H - 118 * h, 46 * s)
        place(c, light_mark(CHAMBER), cx + 108 * s, H - 128 * h, 64 * s, "c")

        tracked_c(c, "SPARC YOUNG PROFESSIONALS MIXER", "B", 20 * s, cx,
                  H - 206 * h, 4.2 * s, RIVER)
        tracked_c(c, "SWEATERS,", "D", 90 * s, cx, H - 300 * h, 4 * s, CREAM)
        tracked_c(c, "SLICES & BINGO", "D", 70 * s, cx, H - 382 * h, 4 * s, GOLD)

        river(c, H - 428 * h, 200 * s, 6 * s)

        tracked_c(c, "THURSDAY DECEMBER 3", "D", 54 * s, cx, H - 500 * h, 3 * s, CREAM)
        centered(c, "5:30 – 7:30 PM", "B", 29 * s, cx, H - 546 * h, TEAL)

        yb = H - 606 * h
        for line in wrap(c, "Holiday bingo, pizza samples and fried dough, and the "
                            "happy hour menu right through it.", "R", 25 * s, W * 0.70):
            centered(c, line, "R", 25 * s, cx, yb, DIM); yb -= 36 * h

        centered(c, "Free for SPARC members", "B", 26 * s, cx, H - 690 * h, CREAM)
        centered(c, "$25 for non-members under 40", "B", 26 * s, cx, H - 728 * h, CREAM)

        # Card fills what is left between the last price line and the footer.
        # bingo_card draws its B-I-N-G-O header ABOVE `size`, so the real top
        # is y + size + ~0.14*size -- that overhang is what kept eating the
        # copy above it.
        card = 158 * s
        bingo_card(c, cx - card / 2, 116 * h, card)

        centered(c, "Square Peg East Hartford  ·  130 Long Hill St",
                 "M", 22 * s, cx, 78 * h, HexColor("#7D93A5"))
        centered(c, "Register at crvchamber.org", "B", 23 * s, cx, 44 * h, RIVER)

    c.setTitle("Sweaters, Slices & Bingo — Square Peg East Hartford")
    c.showPage(); c.save()


def render(stem, W, H, qr):
    pdf = OUT / (stem + ".pdf")
    draw(pdf, W, H, qr)
    subprocess.run(["pdftoppm", "-r", "72", "-png", "-singlefile",
                    str(pdf), str(OUT / stem)], check=True)
    im = Image.open(str(OUT / stem) + ".png").convert("RGB")
    im = im.resize((W, H), Image.LANCZOS)
    im.save(str(OUT / stem) + ".png")
    im.save(str(OUT / stem) + ".jpg", quality=92)
    print("wrote", stem, im.size)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    render("SquarePeg-SPARC-Bingo-TV-1920x1080", 1920, 1080, True)
    render("SquarePeg-SPARC-Bingo-Instagram-1080x1080", 1080, 1080, False)
    render("SquarePeg-SPARC-Bingo-Facebook-1200x630", 1200, 630, False)


if __name__ == "__main__":
    main()
