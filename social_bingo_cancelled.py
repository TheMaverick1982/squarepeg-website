"""A cancellation notice for one night of Bingo at one location.

Built to be readable in a feed at thumbnail size, because the only job is
stopping somebody who was about to drive over. So: the word nobody can miss,
the night it applies to, and when it is back. No photograph, nothing clever.

Takes the location and the dates as arguments so the next cancellation does
not need a new file:

    python3 social_bingo_cancelled.py --loc plainville-ct --event Bingo \
        --date 2026-12-07 --back 2026-12-14 --time 6pm

Out:  Claude outputs/notices/SquarePeg-<Loc>-<Event>-Cancelled-<date>-square.png
      ...-story.png   (1080x1920, for stories)
"""
import argparse
import datetime as dt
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
sys.path.insert(0, str(ROOT / "data"))
from content import LOCATIONS  # noqa: E402

FONTS = ROOT / "src" / "fonts-ttf"
LOGO = ROOT / "src" / "brand" / "logo-src.png"
OUT = ROOT / "Claude outputs" / "notices"

for alias, fn in [("D", "big-shoulders-display-latin-900-normal"),
                  ("B", "figtree-latin-800-normal"),
                  ("S", "figtree-latin-700-normal"),
                  ("M", "figtree-latin-600-normal"),
                  ("R", "figtree-latin-400-normal")]:
    pdfmetrics.registerFont(TTFont(alias, str(FONTS / f"{fn}.ttf")))

CREAM = HexColor("#FBF0E2")
INK = HexColor("#15181C")
RED = HexColor("#D50117")
MUTED = HexColor("#6E6A64")
LINE = HexColor("#DCD3C4")


def tracked_w(t, f, s, track):
    return sum(pdfmetrics.stringWidth(ch, f, s) + track for ch in t) - track


def tracked(c, t, f, s, x, y, track, fill):
    c.setFont(f, s); c.setFillColor(fill)
    for ch in t:
        c.drawString(x, y, ch); x += c.stringWidth(ch, f, s) + track


def tracked_centred(c, t, f, s, cx, y, track, fill):
    tracked(c, t, f, s, cx - tracked_w(t, f, s, track) / 2, y, track, fill)


def centred(c, t, f, s, cx, y, fill):
    c.setFont(f, s); c.setFillColor(fill); c.drawCentredString(cx, y, t)


def fit(t, f, target, cap, track_ratio=0.03, lo=10, hi=500):
    for _ in range(44):
        mid = (lo + hi) / 2.0
        if tracked_w(t, f, mid, mid * track_ratio) < target:
            lo = mid
        else:
            hi = mid
    sz = min(lo, cap)
    return sz, sz * track_ratio


def long_date(d):
    return "%s, %s %d" % (d.strftime("%A"), d.strftime("%B"), d.day)


def cap(f, size):
    """Cap height in points. Stacking display lines off the nominal font size
    is what put NO BINGO through TONIGHT the first time -- Big Shoulders has a
    cap height around 0.73em, so a gap sized from the point size is too small."""
    return pdfmetrics.getFont(f).face.capHeight / 1000.0 * size


def card(c, W, H, loc, event, when, back, time_label):
    """Laid out as measured blocks inside a content box, not off a cursor.

    The square and the story share this function, so every vertical position
    is derived from the real height of the type above it and the block is
    centred in whatever room the format leaves."""
    cx = W / 2.0
    c.setFillColor(CREAM); c.rect(0, 0, W, H, stroke=0, fill=1)
    c.setStrokeColor(RED); c.setLineWidth(W * 0.012)
    m = W * 0.045
    c.rect(m, m, W - 2 * m, H - 2 * m, stroke=1, fill=0)

    im = ImageReader(Image.open(LOGO))
    iw, ih = im.getSize()
    lh = W * 0.095
    logo_y = H - m - W * 0.052 - lh
    c.drawImage(im, cx - (lh * iw / ih) / 2, logo_y, lh * iw / ih, lh, mask="auto")

    col = W - 2 * m - W * 0.11
    head1 = "NO %s" % event.upper()
    head2 = "TONIGHT"
    # One size for both lines, so the block reads as a single shape.
    s1, _ = fit(head1, "D", col, W * 0.168)
    s2, _ = fit(head2, "D", col, W * 0.168)
    ds = min(s1, s2)
    tr = ds * 0.03
    dcap = cap("D", ds)
    lead = dcap * 1.12

    eyebrow_s = W * 0.026
    date_s, back_s, note_s = W * 0.040, W * 0.032, W * 0.029

    # Heights of every block, then the gaps, then one centring offset.
    h_eyebrow = cap("B", eyebrow_s)
    h_head = dcap + lead
    h_rule = W * 0.0022
    h_tail = cap("S", date_s) + W * 0.052 + cap("M", back_s) + W * 0.040 + cap("R", note_s)
    g1, g2, g3 = W * 0.055, W * 0.052, W * 0.050
    total = h_eyebrow + g1 + h_head + g2 + h_rule + g3 + h_tail

    top_limit = logo_y - W * 0.050
    bot_limit = m + W * 0.085                       # clear of the url line
    y = bot_limit + (top_limit - bot_limit + total) / 2.0   # baseline of the eyebrow

    y -= h_eyebrow
    tracked_centred(c, loc.upper(), "B", eyebrow_s, cx, y, W * 0.006, MUTED)

    y -= g1 + dcap
    tracked_centred(c, head1, "D", ds, cx, y, tr, RED)
    y -= lead
    tracked_centred(c, head2, "D", ds, cx, y, tr, INK)

    y -= g2
    c.setStrokeColor(LINE); c.setLineWidth(h_rule)
    c.line(cx - W * 0.13, y, cx + W * 0.13, y)

    y -= g3 + cap("S", date_s)
    centred(c, long_date(when), "S", date_s, cx, y, INK)
    y -= W * 0.052
    # Named with its date, not just its weekday: this goes out ON the weekday
    # it names, so "back Monday" reads as tonight to half the people seeing it.
    centred(c, "%s is back %s %d at %s." % (event, back.strftime("%A, %B"),
                                            back.day, time_label),
            "M", back_s, cx, y, MUTED)
    y -= W * 0.040
    centred(c, "The kitchen and bar are open as usual.", "R", note_s, cx, y, MUTED)

    centred(c, "squarepegpizzeria.com", "M", W * 0.026, cx, m + W * 0.040, MUTED)


def render(name, W, H, draw):
    OUT.mkdir(parents=True, exist_ok=True)
    pdf = OUT / (name + ".pdf")
    c = canvas.Canvas(str(pdf), pagesize=(W, H))
    draw(c, W, H)
    c.showPage(); c.save()
    stem = str(pdf)[:-4]
    subprocess.run(["pdftoppm", "-r", "72", "-png", "-singlefile", str(pdf), stem],
                   check=True)
    png = Path(stem + ".png")
    pdf.unlink()
    print("   %-52s %s" % (png.name, Image.open(png).size))
    return png


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--loc", required=True)
    ap.add_argument("--event", required=True)
    ap.add_argument("--date", required=True)
    ap.add_argument("--back", required=True)
    ap.add_argument("--time", required=True)
    a = ap.parse_args()

    loc = next((l for l in LOCATIONS if l["slug"] == a.loc), None)
    if not loc:
        sys.exit("unknown location %r" % a.loc)
    when = dt.date.fromisoformat(a.date)
    back = dt.date.fromisoformat(a.back)
    short = loc.get("short") or loc["name"]

    print("%s -- no %s on %s, back %s" % (short, a.event, long_date(when), long_date(back)))
    base = "SquarePeg-%s-%s-Cancelled-%s" % (short.replace(" ", ""), a.event, a.date)
    render(base + "-square", 1080, 1080,
           lambda c, W, H: card(c, W, H, short, a.event, when, back, a.time))
    render(base + "-story", 1080, 1920,
           lambda c, W, H: card(c, W, H, short, a.event, when, back, a.time))


if __name__ == "__main__":
    main()
