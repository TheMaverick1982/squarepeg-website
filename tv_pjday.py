"""PJ Day for the Kids — TV slide and social, for the nine Connecticut stores.

    python3 tv_pjday.py                          # placeholder QR, for proofing
    python3 tv_pjday.py "https://give.connecticutchildrens.org/..."   # the real team page

The team fundraising URL does not exist until someone registers Square Peg as a
team, so the URL is an argument rather than a constant: when it arrives this is
one command, not an edit.

Ground is a flannel plaid, drawn rather than photographed. Pajamas are the only
visual idea the day needs, and a plaid says it in the background without
spending any of the slide's attention. Connecticut Children's appears as text
only -- their logo usage rules are not published anywhere and we have not
cleared them, so nothing here reproduces their mark.

Out:  Claude outputs/pjday/SquarePeg-PJDay-{TV,Facebook,Instagram}.png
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
OUT = ROOT / "Claude outputs" / "pjday"

for alias, fn in [("D", "big-shoulders-display-latin-900-normal"),
                  ("B", "figtree-latin-800-normal"),
                  ("S", "figtree-latin-700-normal"),
                  ("M", "figtree-latin-600-normal"),
                  ("R", "figtree-latin-400-normal")]:
    pdfmetrics.registerFont(TTFont(alias, str(FONTS / f"{fn}.ttf")))

NAVY = HexColor("#141B34")
NAVY_2 = HexColor("#1E2748")
CREAM = HexColor("#FBF0E2")
RED = HexColor("#D50117")
GOLD = HexColor("#E8C65A")
MUTED = HexColor("#9AA3C0")
WHITE = HexColor("#FFFFFF")

FALLBACK_QR = "https://www.connecticutchildrensfoundation.org/pj-day"
SIZES = [("TV", 1920, 1080), ("Facebook", 1200, 630), ("Instagram", 1080, 1080)]


def left(c, t, f, s, x, y, fill):
    c.setFont(f, s); c.setFillColor(fill); c.drawString(x, y, t)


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


def fit(t, f, target, cap, track_ratio=0.03, lo=10, hi=400):
    for _ in range(40):
        mid = (lo + hi) / 2.0
        if tracked_w(t, f, mid, mid * track_ratio) < target:
            lo = mid
        else:
            hi = mid
    sz = min(lo, cap)
    return sz, sz * track_ratio


def wrap(t, f, s, width):
    out, line = [], ""
    for w in t.split():
        trial = (line + " " + w).strip()
        if pdfmetrics.stringWidth(trial, f, s) <= width:
            line = trial
        else:
            out.append(line); line = w
    if line:
        out.append(line)
    return out


def plaid(c, W, H, s):
    """Flannel. Wide bands both ways in a lighter navy, then a thin red pair
    offset from them -- the offset is what stops it reading as graph paper."""
    c.setFillColor(NAVY); c.rect(0, 0, W, H, stroke=0, fill=1)
    band = 132 * s
    c.saveState()
    c.setFillColor(NAVY_2); c.setFillAlpha(0.55)
    x = 0
    while x < W:
        c.rect(x, 0, 44 * s, H, stroke=0, fill=1); x += band
    y = 0
    while y < H:
        c.rect(0, y, W, 44 * s, stroke=0, fill=1); y += band
    c.setFillColor(RED); c.setFillAlpha(0.16)
    x = 78 * s
    while x < W:
        c.rect(x, 0, 5 * s, H, stroke=0, fill=1)
        c.rect(x + 14 * s, 0, 5 * s, H, stroke=0, fill=1)
        x += band
    y = 78 * s
    while y < H:
        c.rect(0, y, W, 5 * s, stroke=0, fill=1)
        c.rect(0, y + 14 * s, W, 5 * s, stroke=0, fill=1)
        y += band
    c.restoreState()


def veil(c, x, y, w, h, alpha=0.62):
    """The plaid is quiet but it is still pattern. Type sits on a panel of the
    base navy so nothing has to be read through a stripe."""
    c.saveState(); c.setFillColor(NAVY); c.setFillAlpha(alpha)
    c.rect(x, y, w, h, stroke=0, fill=1); c.restoreState()


def place(c, img, x, y, h):
    im = ImageReader(img)
    iw, ih = im.getSize()
    w = h * iw / ih
    c.drawImage(im, x, y, w, h, mask="auto")
    return w


def qr_block(c, url, x, y, side, pad):
    q = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M,
                      box_size=10, border=0)
    q.add_data(url); q.make(fit=True)
    img = q.make_image(fill_color="black", back_color="white").convert("RGB")
    c.setFillColor(WHITE)
    c.roundRect(x - pad, y - pad, side + pad * 2, side + pad * 2, pad * 0.7, stroke=0, fill=1)
    c.drawImage(ImageReader(img), x, y, side, side)


# Not "every dollar goes to" -- that reads as a cut of the food bill, and we
# are not giving one. Guests donate; the money never passes through us.
BODY = ("It’s PJ Day for the Kids. Donate if you’d like to, and it goes "
        "straight to Connecticut Children’s Center for Cancer & Blood "
        "Disorders — around 120 Connecticut kids are diagnosed with cancer "
        "there every year.")


def draw(path, W, H, url):
    c = canvas.Canvas(str(path), pagesize=(W, H))
    square = W / float(H) < 1.4
    s = H / 1080.0
    plaid(c, W, H, s)

    if not square:
        veil(c, 70 * s, 70 * s, W - 140 * s, H - 140 * s, 0.70)
        c.setStrokeColor(GOLD); c.setLineWidth(2 * s)
        c.rect(70 * s, 70 * s, W - 140 * s, H - 140 * s, stroke=1, fill=0)

        x = 150 * s
        col = 1000 * s
        lw = place(c, SP_LOGO, x, H - 196 * s, 56 * s)
        tracked(c, "FRIDAY, DECEMBER 11", "B", 25 * s, x + lw + 36 * s,
                H - 178 * s, 4.4 * s, GOLD)

        sz, tr = fit("WEAR YOUR PAJAMAS", "D", col, 150 * s)
        tracked(c, "WEAR YOUR PAJAMAS", "D", sz, x, H - 360 * s, tr, CREAM)
        tracked(c, "TO DINNER", "D", sz, x, H - 500 * s, tr, CREAM)

        c.setFillColor(RED); c.rect(x, H - 560 * s, 130 * s, 6 * s, stroke=0, fill=1)

        left(c, "Our staff will be in theirs.", "S", 40 * s, x, H - 632 * s, GOLD)

        yy = H - 700 * s
        for line in wrap(BODY, "R", 27 * s, col):
            left(c, line, "R", 27 * s, x, yy, MUTED); yy -= 38 * s

        side, pad = 230 * s, 20 * s
        qx, qy = W - 150 * s - side, 190 * s
        qr_block(c, url, qx, qy, side, pad)
        tracked_centered(c, "SCAN TO DONATE", "B", 26 * s, qx + side / 2,
                         qy - 56 * s, 4 * s, CREAM)
        centered(c, "Any amount. It all goes straight there.", "R", 22 * s,
                 qx + side / 2, qy - 90 * s, MUTED)

    else:
        veil(c, 56 * s, 56 * s, W - 112 * s, H - 112 * s, 0.70)
        c.setStrokeColor(GOLD); c.setLineWidth(2 * s)
        c.rect(56 * s, 56 * s, W - 112 * s, H - 112 * s, stroke=1, fill=0)

        # Laid out from the bottom up: the QR block and its caption are
        # fixed to the frame, the body sits above them, and the headline
        # takes what is left. Sized downward from the top, the body ran
        # straight through the QR card.
        cx = W / 2.0
        col = W - 260 * s
        place(c, SP_LOGO, cx - 62 * s, H - 165 * s, 48 * s)
        tracked_centered(c, "FRIDAY, DECEMBER 11", "B", 23 * s, cx,
                         H - 189 * s, 4.2 * s, GOLD)

        sz, tr = fit("WEAR YOUR", "D", col, 124 * s)
        for line, yy in [("WEAR YOUR", 318), ("PAJAMAS", 430), ("TO DINNER", 542)]:
            tracked_centered(c, line, "D", sz, cx, H - yy * s, tr, CREAM)

        c.setFillColor(RED); c.rect(cx - 65 * s, H - 602 * s, 130 * s, 6 * s, stroke=0, fill=1)
        centered(c, "Our staff will be in theirs.", "S", 33 * s, cx, H - 642 * s, GOLD)

        yy = H - 698 * s
        for line in wrap(BODY, "R", 23 * s, col - 40 * s):
            centered(c, line, "R", 23 * s, cx, yy, MUTED); yy -= 34 * s

        side, pad = 150 * s, 14 * s
        qx, qy = cx - side / 2, 126 * s
        qr_block(c, url, qx, qy, side, pad)
        tracked_centered(c, "SCAN TO DONATE", "B", 21 * s, cx, qy - 34 * s, 3.4 * s, CREAM)

    c.setTitle("Square Peg — PJ Day for the Kids, December 11")
    c.showPage(); c.save()


def main():
    url = sys.argv[1] if len(sys.argv) > 1 else FALLBACK_QR
    if url == FALLBACK_QR:
        print("!! PROOF ONLY -- QR points at the public PJ Day page, not a")
        print("!! Square Peg team page, so donations will not be credited to us.")
        print("!! Rerun with the team URL once the team is registered.\n")
    OUT.mkdir(parents=True, exist_ok=True)
    for name, W, H in SIZES:
        stem = OUT / ("SquarePeg-PJDay-%s-%dx%d" % (name, W, H))
        draw(str(stem) + ".pdf", W, H, url)
        subprocess.run(["pdftoppm", "-r", "72", "-png", "-singlefile",
                        str(stem) + ".pdf", str(stem)], check=True)
        print("wrote", stem.name + ".png")
    print("\nQR ->", url)


if __name__ == "__main__":
    main()
