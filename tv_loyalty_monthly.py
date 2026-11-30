"""The monthly loyalty deal slide — TV, Instagram and Facebook from one run.

Rebuild of the Canva slide that has been running each month, with one change
that matters: it reads the offer out of DEALS in data/content.py rather than
having the numbers typed in. The website and the TV screen are then the same
offer by construction, and next month is a rerun, not a redesign.

    python3 tv_loyalty_monthly.py              # the deal live today
    python3 tv_loyalty_monthly.py 2027-01-15   # whatever is live on that date

If nothing is live on the date, it takes the next deal that starts after it --
so this can be run on the 28th to prepare next month without editing anything.

Type sizes are not fixed. `fit()` solves for the size that makes each display
line land on a target width, so "$5 off $35" and "$10 off $45" both fill the
slide instead of one of them running short or off the edge.

Run:  python3 tv_loyalty_monthly.py
Out:  Claude outputs/loyalty/SquarePeg-Loyalty-<Month>-{TV,Instagram,Facebook}.png
"""
import re
import subprocess
import sys
import datetime as dt
from math import cos, sin, pi
from pathlib import Path

import qrcode
from PIL import Image, ImageDraw
from reportlab.pdfgen import canvas
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.lib.colors import HexColor

ROOT = Path(__file__).parent
sys.path.insert(0, str(ROOT))
from data.content import DEALS  # noqa: E402

FONTS = ROOT / "src" / "fonts-ttf"
IMG = ROOT / "assets" / "img-src"
OUT = ROOT / "Claude outputs" / "loyalty"

for alias, fn in [("D", "big-shoulders-display-latin-900-normal"),
                  ("B", "figtree-latin-800-normal"),
                  ("S", "figtree-latin-700-normal"),
                  ("M", "figtree-latin-600-normal"),
                  ("R", "figtree-latin-400-normal")]:
    pdfmetrics.registerFont(TTFont(alias, str(FONTS / f"{fn}.ttf")))

RED = HexColor("#CE2027")        # the ground, sampled off the slide in use
RED_D = HexColor("#B0171D")      # the asterisk, a shade down so it reads as texture
CREAM = HexColor("#FBF0E2")
GOLD = HexColor("#F5A623")
WHITE = HexColor("#FFFFFF")

APP_URL = "https://onelink.to/squarepeg-app"   # same onelink the printed slide uses
SIZES = [("TV", 1920, 1080), ("Facebook", 1200, 630), ("Instagram", 1080, 1080)]

MONTHS = ["Jan.", "Feb.", "Mar.", "Apr.", "May", "June",
          "July", "Aug.", "Sept.", "Oct.", "Nov.", "Dec."]


# ---------------------------------------------------------------- the offer
def pick(on):
    """The deal covering `on`, else the next one to start. Dates are plain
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
    save, spend = m.group(1), m.group(2)
    end = dt.date.fromisoformat(deal["expires"])
    # The day window is the first sentence of `detail` ("Monday-Friday, dine-in.").
    days = deal["detail"].split(",")[0].strip()
    return {
        "save": save,
        "spend": spend,
        "days": days.upper().replace("–", " – "),
        "expires": "Expires %s %d" % (MONTHS[end.month - 1], end.day),
        "terms": deal["detail"],
        "month": end.strftime("%B"),
        "stem": end.strftime("%b%Y"),
    }


# ---------------------------------------------------------------- type tools
def tracked(c, t, f, s, x, y, track, fill):
    """Glyph by glyph: Big Shoulders sets $ hard against the character before
    it, so "SPEND $35" collides when drawn as one string."""
    c.setFont(f, s); c.setFillColor(fill)
    for ch in t:
        c.drawString(x, y, ch); x += c.stringWidth(ch, f, s) + track
    return x


def tracked_w(t, f, s, track):
    return sum(pdfmetrics.stringWidth(ch, f, s) + track for ch in t) - track


def fit(t, f, target, cap, track_ratio=0.03, lo=10, hi=400):
    """Point size whose tracked width lands on `target`, never above `cap`.

    Width alone is not enough: Big Shoulders is condensed, so a short line like
    "GET $5 OFF" solves to a size whose caps are half the slide tall and crash
    into the line above. `cap` holds the vertical rhythm steady and lets a
    short month's line simply run narrower than a long one."""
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


def centered(c, t, f, s, cx, y, fill):
    c.setFont(f, s); c.setFillColor(fill); c.drawCentredString(cx, y, t)


def rule(c, x0, x1, y, col, w=2):
    c.setStrokeColor(col); c.setLineWidth(w); c.line(x0, y, x1, y)


# ---------------------------------------------------------------- decoration
def starburst(c, cx, cy, r_out, r_in, points, fill, rot=0.0):
    c.setFillColor(fill)
    p = c.beginPath()
    for i in range(points * 2):
        a = rot + i * pi / points
        r = r_out if i % 2 == 0 else r_in
        x, y = cx + r * cos(a), cy + r * sin(a)
        p.moveTo(x, y) if i == 0 else p.lineTo(x, y)
    p.close(); c.drawPath(p, stroke=0, fill=1)


def asterisk(c, cx, cy, r, w, fill):
    c.saveState(); c.setFillColor(fill); c.translate(cx, cy)
    for a in (90, 30, -30):
        c.saveState(); c.rotate(a)
        c.rect(-w / 2, -r, w, r * 2, stroke=0, fill=1)
        c.restoreState()
    c.restoreState()


def circle_crop(path, d):
    """Round crop with a soft edge -- a hard circle on a flat red ground shows
    its stair-steps on a TV at 10 feet."""
    im = Image.open(path).convert("RGB")
    side = min(im.size)
    im = im.crop(((im.width - side) // 2, (im.height - side) // 2,
                  (im.width - side) // 2 + side, (im.height - side) // 2 + side))
    im = im.resize((d * 4, d * 4), Image.LANCZOS)
    mask = Image.new("L", (d * 4, d * 4), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, d * 4 - 1, d * 4 - 1), fill=255)
    out = Image.new("RGBA", (d * 4, d * 4), (0, 0, 0, 0))
    out.paste(im, (0, 0), mask)
    return out.resize((d, d), Image.LANCZOS)


def place(c, img, cx, cy, w):
    im = ImageReader(img)
    iw, ih = im.getSize()
    h = w * ih / iw
    c.drawImage(im, cx - w / 2, cy - h / 2, w, h, mask="auto")
    return h


def qr_image(url):
    q = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M,
                      box_size=10, border=0)
    q.add_data(url); q.make(fit=True)
    return q.make_image(fill_color="black", back_color="white").convert("RGB")


# ---------------------------------------------------------------- the layouts
def draw(path, W, H, d):
    c = canvas.Canvas(str(path), pagesize=(W, H))
    c.setFillColor(RED); c.rect(0, 0, W, H, stroke=0, fill=1)
    square = W / float(H) < 1.4
    s = H / 1080.0 if not square else H / 1080.0

    pizza = Image.open(IMG / "pizza-cutout.webp")
    wings = circle_crop(IMG / "sp-wings.webp", 900)

    if not square:
        # ---------- wide: TV and Facebook ---------------------------------
        m = 70 * s                                   # side margin
        # top line
        ty = H - 56 * s
        left(c, "Square Peg — Loyalty Members Only", "M", 30 * s, m, ty - 10 * s, CREAM)
        lw = pdfmetrics.stringWidth("Square Peg — Loyalty Members Only", "M", 30 * s)
        rw = pdfmetrics.stringWidth(d["expires"], "M", 30 * s)
        left(c, d["expires"], "M", 30 * s, W - m - rw, ty - 10 * s, CREAM)
        rule(c, m + lw + 30 * s, W - m - rw - 50 * s, ty, CREAM, 1.6 * s)

        asterisk(c, m + 90 * s, H - 330 * s, 120 * s, 56 * s, RED_D)

        # Food, right. The cluster sits low enough that the starburst's top
        # spike clears the rule at the head of the slide -- at its first size
        # a point of it covered the E of "Expires".
        starburst(c, W - 340 * s, H - 340 * s, 262 * s, 148 * s, 11, GOLD, 0.18)
        place(c, pizza, W - 405 * s, H - 348 * s, 500 * s)
        place(c, wings, W - 205 * s, 400 * s, 320 * s)
        c.setStrokeColor(CREAM); c.setLineWidth(5 * s)
        c.circle(W - 205 * s, 400 * s, 162 * s, stroke=1, fill=0)

        x = m + 95 * s
        col = (W - 620 * s) - x                      # clear of the food column

        tracked(c, d["days"], "B", 36 * s, x, H - 230 * s, 7 * s, CREAM)

        sz, tr = fit("SPEND $%s" % d["spend"], "D", min(col, 980 * s), 205 * s)
        tracked(c, "SPEND $%s" % d["spend"], "D", sz, x, H - 430 * s, tr, CREAM)

        sz2, tr2 = fit("GET $%s OFF" % d["save"], "D", min(col + 60 * s, 1040 * s), 240 * s)
        tracked(c, "GET $%s OFF" % d["save"], "D", sz2, x, H - 660 * s, tr2, GOLD)

        # fine print
        fy = H - 745 * s
        lead = "All Loyalty Promos:"
        left(c, lead, "S", 27 * s, x, fy, CREAM)
        left(c, " Dine-in only. Not valid with any other offers. Tax and gratuity not included.",
             "R", 27 * s, x + pdfmetrics.stringWidth(lead, "S", 27 * s), fy, CREAM)

        # sign-up + QR, bottom centre-left
        qd = 180 * s
        qx, qy = x + 540 * s, 105 * s
        c.setFillColor(WHITE)
        c.rect(qx - 10 * s, qy - 10 * s, qd + 20 * s, qd + 20 * s, stroke=0, fill=1)
        c.drawImage(ImageReader(qr_image(APP_URL)), qx, qy, qd, qd)

        ay = qy + qd - 42 * s
        aw = pdfmetrics.stringWidth("NOT A LOYALTY MEMBER YET?", "B", 42 * s)
        left(c, "NOT A LOYALTY MEMBER YET?", "B", 42 * s, qx - 36 * s - aw, ay, CREAM)
        bw = pdfmetrics.stringWidth("Sign up — it’s free and unlocks these deals.", "S", 30 * s)
        left(c, "Sign up — it’s free and unlocks these deals.", "S", 30 * s,
             qx - 36 * s - bw, ay - 46 * s, CREAM)

        sx = qx + qd + 34 * s
        for i, line in enumerate(["Scan to", "Download &", "Start Saving!"]):
            left(c, line, "S", 38 * s, sx, qy + qd - 44 * s - i * 46 * s, CREAM)

        # bottom line
        by = 62 * s
        tail = "Dine in %s. One use per loyalty member." % d["days"].title().replace(" – ", "–")
        left(c, tail, "R", 26 * s, m, by - 9 * s, CREAM)
        tw = pdfmetrics.stringWidth(tail, "R", 26 * s)
        rule(c, m + tw + 28 * s, W - m, by, CREAM, 1.6 * s)

    else:
        # ---------- square: Instagram -------------------------------------
        # Not the wide layout scaled down. At 1:1 the food has to sit between
        # the headline and the sign-up block, and there is only about 300pt of
        # it -- so the starburst is smaller and turned a half-point (rot pi/22)
        # to put a valley at the top instead of a spike, because a spike there
        # ran straight up through the $ of the offer line.
        m = 64 * s
        cx = W / 2.0

        head = "LOYALTY MEMBERS ONLY  \u00b7  %s" % d["expires"].upper()
        hw = pdfmetrics.stringWidth(head, "B", 26 * s)
        centered(c, head, "B", 26 * s, cx, H - 66 * s, CREAM)
        rule(c, m, cx - hw / 2 - 24 * s, H - 57 * s, CREAM, 1.6 * s)
        rule(c, cx + hw / 2 + 24 * s, W - m, H - 57 * s, CREAM, 1.6 * s)

        asterisk(c, m + 30 * s, H - 250 * s, 80 * s, 37 * s, RED_D)

        t0 = d["days"]
        tracked(c, t0, "B", 31 * s,
                cx - tracked_w(t0, "B", 31 * s, 6 * s) / 2, H - 120 * s, 6 * s, CREAM)

        col = W - 2 * m - 20 * s
        t1 = "SPEND $%s" % d["spend"]
        sz, tr = fit(t1, "D", col * 0.84, 150 * s)
        tracked(c, t1, "D", sz, cx - tracked_w(t1, "D", sz, tr) / 2, H - 290 * s, tr, CREAM)

        t2 = "GET $%s OFF" % d["save"]
        sz2, tr2 = fit(t2, "D", col, 178 * s)
        tracked(c, t2, "D", sz2, cx - tracked_w(t2, "D", sz2, tr2) / 2, H - 495 * s, tr2, GOLD)

        starburst(c, cx - 5 * s, 385 * s, 175 * s, 99 * s, 11, GOLD, pi / 22)
        place(c, pizza, cx - 5 * s, 385 * s, 390 * s)
        place(c, wings, W - 140 * s, 350 * s, 196 * s)
        c.setStrokeColor(CREAM); c.setLineWidth(4 * s)
        c.circle(W - 140 * s, 350 * s, 99 * s, stroke=1, fill=0)

        centered(c, "Dine-in only. Not valid with any other offers.", "R", 23 * s,
                 cx, 210 * s, CREAM)
        centered(c, "Tax and gratuity not included. One use per loyalty member.", "R", 23 * s,
                 cx, 180 * s, CREAM)

        qd = 120 * s
        qx, qy = m, 40 * s
        c.setFillColor(WHITE)
        c.rect(qx - 8 * s, qy - 8 * s, qd + 16 * s, qd + 16 * s, stroke=0, fill=1)
        c.drawImage(ImageReader(qr_image(APP_URL)), qx, qy, qd, qd)

        sx = qx + qd + 26 * s
        left(c, "NOT A MEMBER YET?", "B", 33 * s, sx, 140 * s, CREAM)
        left(c, "Scan to download the app \u2014 it\u2019s", "R", 24 * s, sx, 106 * s, CREAM)
        left(c, "free and unlocks these deals.", "R", 24 * s, sx, 76 * s, CREAM)

    c.setTitle("Square Peg — $%s off $%s, %s" % (d["save"], d["spend"], d["month"]))
    c.showPage(); c.save()


def main():
    on = sys.argv[1] if len(sys.argv) > 1 else dt.date.today().isoformat()
    d = parse(pick(on))
    OUT.mkdir(parents=True, exist_ok=True)
    print("%s: $%s off $%s, %s" % (d["month"], d["save"], d["spend"], d["expires"]))
    for name, W, H in SIZES:
        stem = OUT / ("SquarePeg-Loyalty-%s-%s-%dx%d" % (d["stem"], name, W, H))
        draw(str(stem) + ".pdf", W, H, d)
        subprocess.run(["pdftoppm", "-r", "72", "-png", "-singlefile",
                        str(stem) + ".pdf", str(stem)], check=True)
        print("  wrote", stem.name + ".png")


if __name__ == "__main__":
    main()
