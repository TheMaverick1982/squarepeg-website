"""The monthly loyalty deal slide — TV, Facebook and Instagram from one run.

The offer is read out of DEALS in data/content.py rather than typed in, so the
screen and the website are the same offer by construction and next month is a
rerun rather than a redesign.

    python3 tv_loyalty_monthly.py              # the deal live today
    python3 tv_loyalty_monthly.py 2027-01-15   # whatever is live on that date

If nothing is live on the date it takes the next deal that starts after it, so
this can be run on the 28th to stage next month without editing anything.

The design is a receipt, because a loyalty deal is arithmetic and arithmetic is
the part people actually want to see. "$5 off $35" is an instruction; "YOU PAY
30.00" is a number. No food: a photograph of a pizza says nothing about a
discount, and the two compete for the same half-second of a diner's attention.

Everything on the receipt is derived -- spend, reward, total, dates -- so a
month with different numbers prints a correct receipt with no edits.

Run:  python3 tv_loyalty_monthly.py
Out:  Claude outputs/loyalty/SquarePeg-Loyalty-<Mon><Year>-{TV,Facebook,Instagram}.png
"""
import re
import subprocess
import sys
import datetime as dt
from pathlib import Path

import qrcode
from reportlab.pdfgen import canvas
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.lib.colors import HexColor

ROOT = Path(__file__).parent
sys.path.insert(0, str(ROOT))
from data.content import DEALS  # noqa: E402

FONTS = ROOT / "src" / "fonts-ttf"
SP_LOGO = ROOT / "src" / "brand" / "logo-on-dark.png"
OUT = ROOT / "Claude outputs" / "loyalty"

for alias, fn in [("D", "big-shoulders-display-latin-900-normal"),
                  ("B", "figtree-latin-800-normal"),
                  ("S", "figtree-latin-700-normal"),
                  ("M", "figtree-latin-600-normal"),
                  ("R", "figtree-latin-400-normal")]:
    pdfmetrics.registerFont(TTFont(alias, str(FONTS / f"{fn}.ttf")))

INK = HexColor("#13171B")        # the ground
INK_2 = HexColor("#1C2228")      # the hairline frame
CREAM = HexColor("#FBF0E2")      # the receipt, and the display type
PAPER_INK = HexColor("#20242A")  # type printed on the receipt
PAPER_MID = HexColor("#6E757C")
RED = HexColor("#CE2027")
MUTED = HexColor("#98A0A8")
WHITE = HexColor("#FFFFFF")

APP_URL = "https://onelink.to/squarepeg-app"
SIZES = [("TV", 1920, 1080), ("Facebook", 1200, 630), ("Instagram", 1080, 1080)]


# ---------------------------------------------------------------- the offer
def pick(on):
    """The deal covering `on`, else the next one to start. The dates are plain
    ISO strings in content.py, which compare correctly as strings."""
    live = [d for d in DEALS if d["starts"] <= on <= d["expires"]]
    if live:
        return live[0]
    later = sorted((d for d in DEALS if d["starts"] > on), key=lambda d: d["starts"])
    if not later:
        raise SystemExit("No deal live on %s and none scheduled after it. "
                         "Add one to DEALS in data/content.py." % on)
    return later[0]


def parse(deal):
    m = re.search(r"\$(\d+)\s*off\s+when\s+you\s+spend\s+\$(\d+)", deal["headline"], re.I)
    if not m:
        raise SystemExit("Could not read the amounts out of %r. The slide expects "
                         "'$N off when you spend $M+'." % deal["headline"])
    save, spend = int(m.group(1)), int(m.group(2))
    end = dt.date.fromisoformat(deal["expires"])
    days = deal["detail"].split(",")[0].strip()        # "Monday-Friday"
    return {
        "save": save,
        "spend": spend,
        "pay": spend - save,
        "days": days.upper().replace("–", " – "),
        "month": end.strftime("%B").upper(),
        "ends": "ENDS %s %d" % (end.strftime("%B").upper(), end.day),
        "thru": end.strftime("%m/%d/%y"),
        "stem": end.strftime("%b%Y"),
        "month_title": end.strftime("%B"),
    }


# ---------------------------------------------------------------- type tools
def left(c, t, f, s, x, y, fill):
    c.setFont(f, s); c.setFillColor(fill); c.drawString(x, y, t)


def right(c, t, f, s, x, y, fill):
    c.setFont(f, s); c.setFillColor(fill); c.drawRightString(x, y, t)


def centered(c, t, f, s, cx, y, fill):
    c.setFont(f, s); c.setFillColor(fill); c.drawCentredString(cx, y, t)


def tracked(c, t, f, s, x, y, track, fill):
    """Glyph by glyph. Big Shoulders sets $ hard against the character before
    it, so "$5 OFF" collides when drawn as one string."""
    c.setFont(f, s); c.setFillColor(fill)
    for ch in t:
        c.drawString(x, y, ch); x += c.stringWidth(ch, f, s) + track
    return x


def tracked_w(t, f, s, track):
    return sum(pdfmetrics.stringWidth(ch, f, s) + track for ch in t) - track


def tracked_centered(c, t, f, s, cx, y, track, fill):
    tracked(c, t, f, s, cx - tracked_w(t, f, s, track) / 2, y, track, fill)


def fit(t, f, target, cap, track_ratio=0.03, lo=10, hi=400):
    """Point size whose tracked width lands on `target`, never above `cap`.

    Width alone is not enough: Big Shoulders is condensed, so a short line like
    "$5 OFF" solves to a size whose caps are half the slide tall. `cap` holds
    the vertical rhythm steady and lets a short month's line run narrower."""
    for _ in range(40):
        mid = (lo + hi) / 2.0
        if tracked_w(t, f, mid, mid * track_ratio) < target:
            lo = mid
        else:
            hi = mid
    sz = min(lo, cap)
    return sz, sz * track_ratio


def dashed(c, x0, x1, y, col, w, dash):
    c.saveState(); c.setStrokeColor(col); c.setLineWidth(w)
    c.setDash(dash, dash * 1.6); c.line(x0, y, x1, y); c.restoreState()


def place(c, img, x, y, h):
    im = ImageReader(img)
    iw, ih = im.getSize()
    w = h * iw / ih
    c.drawImage(im, x, y, w, h, mask="auto")
    return w


def qr_block(c, x, y, side, pad):
    q = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M,
                      box_size=10, border=0)
    q.add_data(APP_URL); q.make(fit=True)
    img = q.make_image(fill_color="black", back_color="white").convert("RGB")
    c.setFillColor(WHITE)
    c.roundRect(x - pad, y - pad, side + pad * 2, side + pad * 2,
                pad * 0.7, stroke=0, fill=1)
    c.drawImage(ImageReader(img), x, y, side, side)


# ---------------------------------------------------------------- the receipt
def receipt(c, x, y, w, d, rot=-2.4):
    """The card, drawn in its own rotated frame. Internals scale off `w`, so
    the same drawing serves a 670pt card on the TV and a 440pt one at 1:1.

    The tear is cut by painting ground-coloured triangles over the bottom edge
    rather than building the outline as a path -- the ground is flat, so the
    cheap way is indistinguishable and survives the rotation."""
    u = w / 670.0
    h = 780 * u
    c.saveState()
    c.translate(x, y); c.rotate(rot)

    c.setFillColor(CREAM); c.rect(0, 0, w, h, stroke=0, fill=1)

    pad = 56 * u
    cxx = w / 2.0
    rx = w - pad

    tracked_centered(c, "SQUARE PEG PIZZERIA", "B", 26 * u, cxx, h - 80 * u, 3 * u, PAPER_INK)
    tracked_centered(c, "MEMBER CHECK  ·  %s" % d["month"], "M", 19 * u,
                     cxx, h - 112 * u, 2.4 * u, PAPER_MID)
    dashed(c, pad, rx, h - 144 * u, PAPER_MID, 1.4 * u, 5 * u)

    left(c, "Your table", "R", 30 * u, pad, h - 210 * u, PAPER_INK)
    right(c, "%d.00" % d["spend"], "R", 30 * u, rx, h - 210 * u, PAPER_INK)

    left(c, "Member reward", "R", 30 * u, pad, h - 268 * u, RED)
    right(c, "−%d.00" % d["save"], "R", 30 * u, rx, h - 268 * u, RED)

    c.setFillColor(PAPER_INK)
    c.rect(pad, h - 302 * u, rx - pad, 2 * u, stroke=0, fill=1)
    c.rect(pad, h - 308 * u, rx - pad, 2 * u, stroke=0, fill=1)

    left(c, "YOU PAY", "B", 40 * u, pad, h - 370 * u, PAPER_INK)
    right(c, "%d.00" % d["pay"], "B", 40 * u, rx, h - 370 * u, PAPER_INK)

    dashed(c, pad, rx, h - 418 * u, PAPER_MID, 1.4 * u, 5 * u)

    tracked_centered(c, d["days"] + "  ·  DINE IN", "B", 22 * u,
                     cxx, h - 468 * u, 2.6 * u, PAPER_INK)
    centered(c, "One use per member", "R", 21 * u, cxx, h - 502 * u, PAPER_MID)
    centered(c, "Not valid with other offers", "R", 21 * u, cxx, h - 530 * u, PAPER_MID)
    centered(c, "Tax & gratuity not included", "R", 21 * u, cxx, h - 558 * u, PAPER_MID)

    dashed(c, pad, rx, h - 596 * u, PAPER_MID, 1.4 * u, 5 * u)
    tracked_centered(c, "VALID THRU %s" % d["thru"], "B", 25 * u,
                     cxx, h - 644 * u, 3 * u, PAPER_INK)

    # the tear
    tooth = 26 * u
    depth = 22 * u
    c.setFillColor(INK)
    n = int(w / tooth) + 2
    for i in range(n):
        p = c.beginPath()
        p.moveTo(i * tooth, 0)
        p.lineTo(i * tooth + tooth / 2.0, depth)
        p.lineTo((i + 1) * tooth, 0)
        p.close(); c.drawPath(p, stroke=0, fill=1)

    c.restoreState()


# ---------------------------------------------------------------- the layouts
def draw(path, W, H, d):
    c = canvas.Canvas(str(path), pagesize=(W, H))
    square = W / float(H) < 1.4
    s = H / 1080.0

    c.setFillColor(INK); c.rect(0, 0, W, H, stroke=0, fill=1)
    c.setStrokeColor(INK_2); c.setLineWidth(2 * s)
    c.rect(26 * s, 26 * s, W - 52 * s, H - 52 * s, stroke=1, fill=0)

    offer = "$%d OFF" % d["save"]

    if not square:
        # ---------- wide: TV and Facebook ---------------------------------
        receipt(c, 150 * s, 160 * s, 640 * s, d)

        x = 940 * s
        col = W - x - 110 * s

        lw = place(c, SP_LOGO, x, H - 118 * s, 58 * s)
        tracked(c, d["month"], "B", 24 * s, x + lw + 34 * s, H - 98 * s, 4.6 * s, RED)

        tracked(c, "YOUR MEMBER REWARD", "B", 26 * s, x, H - 216 * s, 4.4 * s, MUTED)

        sz, tr = fit(offer, "D", min(col, 700 * s), 230 * s)
        tracked(c, offer, "D", sz, x, H - 450 * s, tr, CREAM)

        left(c, "when you spend $%d" % d["spend"], "S", 44 * s, x, H - 512 * s, CREAM)

        c.setFillColor(RED); c.rect(x, H - 566 * s, 120 * s, 5 * s, stroke=0, fill=1)

        left(c, "%s. Dine in. Rewards members only."
             % d["days"].title().replace(" – ", " to "),
             "R", 27 * s, x, H - 622 * s, MUTED)
        tracked(c, d["ends"], "B", 30 * s, x, H - 676 * s, 4 * s, RED)

        side, pad = 172 * s, 18 * s
        qx, qy = x, 150 * s
        qr_block(c, qx, qy, side, pad)

        tx = qx + side + pad + 46 * s
        left(c, "NOT A MEMBER YET?", "B", 38 * s, tx, qy + side - 36 * s, CREAM)
        left(c, "Scan to get the app. It’s free, and it’s", "R", 26 * s,
             tx, qy + side - 84 * s, MUTED)
        left(c, "the only place these rewards live.", "R", 26 * s,
             tx, qy + side - 118 * s, MUTED)

    else:
        # ---------- square: Instagram -------------------------------------
        # The receipt cannot sit beside a full offer column at 1:1, so the
        # offer stacks above it and the receipt and the sign-up share the
        # bottom half.
        x = 86 * s
        lw = place(c, SP_LOGO, x, H - 108 * s, 52 * s)
        tracked(c, d["month"], "B", 22 * s, x + lw + 30 * s, H - 90 * s, 4.4 * s, RED)

        tracked(c, "YOUR MEMBER REWARD", "B", 24 * s, x, H - 190 * s, 4.2 * s, MUTED)

        sz, tr = fit(offer, "D", W - 2 * x, 170 * s)
        tracked(c, offer, "D", sz, x, H - 352 * s, tr, CREAM)
        left(c, "when you spend $%d" % d["spend"], "S", 38 * s, x, H - 406 * s, CREAM)

        c.setFillColor(RED); c.rect(x, H - 450 * s, 110 * s, 5 * s, stroke=0, fill=1)
        left(c, "%s · Dine in · Rewards members only"
             % d["days"].title().replace(" – ", " to "),
             "R", 24 * s, x, H - 498 * s, MUTED)
        tracked(c, d["ends"], "B", 27 * s, x, H - 546 * s, 3.6 * s, RED)

        # 380, not 430: at 430 the card is 500pt tall and its top edge --
        # lifted further by the rotation -- covered the ENDS line above it.
        receipt(c, 96 * s, 56 * s, 380 * s, d)

        side, pad = 150 * s, 16 * s
        qx, qy = 600 * s, 268 * s
        qr_block(c, qx, qy, side, pad)

        left(c, "NOT A MEMBER YET?", "B", 30 * s, qx, qy - 54 * s, CREAM)
        left(c, "Scan to get the app. It’s free,", "R", 22 * s, qx, qy - 90 * s, MUTED)
        left(c, "and it’s the only place these", "R", 22 * s, qx, qy - 118 * s, MUTED)
        left(c, "rewards live.", "R", 22 * s, qx, qy - 146 * s, MUTED)

    c.setTitle("Square Peg — $%d off $%d, %s" % (d["save"], d["spend"], d["month_title"]))
    c.showPage(); c.save()


def main():
    on = sys.argv[1] if len(sys.argv) > 1 else dt.date.today().isoformat()
    d = parse(pick(on))
    OUT.mkdir(parents=True, exist_ok=True)
    print("%s: $%d off $%d, pay %d, %s"
          % (d["month_title"], d["save"], d["spend"], d["pay"], d["ends"].title()))
    for name, W, H in SIZES:
        stem = OUT / ("SquarePeg-Loyalty-%s-%s-%dx%d" % (d["stem"], name, W, H))
        draw(str(stem) + ".pdf", W, H, d)
        subprocess.run(["pdftoppm", "-r", "72", "-png", "-singlefile",
                        str(stem) + ".pdf", str(stem)], check=True)
        print("  wrote", stem.name + ".png")


if __name__ == "__main__":
    main()
