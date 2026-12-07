#!/usr/bin/env python3
"""
Square Peg Pizzeria static site builder.

  python3 build.py            -> production site in ./dist  (deploy this folder)
  python3 build.py --preview  -> single-file preview bundle in ./preview

Content lives in data/content.py. Styles in src/site.css. Behavior in src/site.js.
Photos: drop originals into assets/img-src/<name>.(webp|jpg|png) and rebuild.
"""
import json, os, re, shutil, sys, html, hashlib
from datetime import date, timedelta
from html import escape
from urllib.parse import quote_plus
from pathlib import Path
from jinja2 import Environment, DictLoader, select_autoescape
from PIL import Image

ROOT = Path(__file__).parent
sys.path.insert(0, str(ROOT / "data"))
from town_pages import TOWN_PAGES  # noqa
from content import EVENTS_BAND, GAME_DEAL, GAME_DEAL_SLUGS, PARTNERS, HALLOWEEN, HAPPY_HOUR, happy_hour_windows, DEALS, TOAST_ON_SUBDOMAIN, TOAST_SUBDOMAIN, TOAST_MAIN_DOMAIN, TOAST_HOST, TOAST_PATHS, SITE, LOCATIONS, REGIONS, DEAL, POINTS, APP_PERKS, SIGNATURES, REVIEWS, FUNDRAISER_FAQ, FUNDRAISER_NIGHT, CATERING_FAQ, CATERING, TRUCK, TRUCK_FAQ, EVENT_ROUTES, DAYS, SMS_TERMS, DICE, EMBEDS, LARGE_PARTY_FAQ, CONTACT_TOPICS, PIZZA_CLASS, TEAM_NIGHT, GIFT_BOUNCE, CORPORATE_SWITCH, CORPORATE_EVENTS, CORPORATE_EVENTS_FAQ, CORPORATE_GIFTS, CORPORATE_GIFTS_FAQ, ENTERTAINMENT, FRIENDSGIVING, VETERANS, PJDAY, PROMOS, MENU, GAME_DAY, EVENTS, HUSKY_CONTEST, ENT_DATES, LTO, LTO_MONTHS, PAIRING, LINKS, CALC, PIZZA_FAQ, PIZZA_TRIVIA, QUIZ, DATE_NIGHT, LAB_LIVE, TFT  # noqa
from play import CONFESSIONS, DEBATES, LAB, PLAY, WHEELS  # noqa: E402
from labs import BUILDERS, HUB as LAB_HUB, spec as lab_spec  # noqa: E402

# The Pizza Lab's pre-selected finish has to be one of the finishes on offer.
# If it isn't, no radio renders checked, the form submits with no finish at all,
# and nothing anywhere complains — the entries just quietly arrive incomplete.
assert LAB["finish_default"] in LAB["finish"], (
    f"LAB['finish_default'] is {LAB['finish_default']!r}, which is not in LAB['finish']"
)
# The corporate pages carry holiday wording until CORPORATE_SWITCH and evergreen
# wording after it. Once the date is past, the holiday copy is dead weight nobody
# will ever see again and the next December's needs a new date — so fail here
# rather than quietly shipping two versions of a page that only has one live.
# The bounce-back's four windows have to run in order, or the page can offer a
# credit that is already dead, or one you cannot earn yet.
assert (GIFT_BOUNCE["buy_from"] < GIFT_BOUNCE["buy_to"]
        < GIFT_BOUNCE["use_from"] < GIFT_BOUNCE["use_to"]), (
    "GIFT_BOUNCE windows overlap or run backwards: buy "
    f"{GIFT_BOUNCE['buy_from']}..{GIFT_BOUNCE['buy_to']}, use "
    f"{GIFT_BOUNCE['use_from']}..{GIFT_BOUNCE['use_to']}"
)
assert date.today().isoformat() <= CORPORATE_SWITCH, (
    f"CORPORATE_SWITCH is {CORPORATE_SWITCH}, which has passed. Roll it forward to "
    f"next year's and refresh the 'holiday' copy in CORPORATE_EVENTS and CORPORATE_GIFTS."
)
# Same trap, worse: lab-submit rejects anything not on these lists, so a value
# the page offers but the function doesn't know means a submission that fails
# with "that isn't a pizza we can make" for a pizza the visitor built correctly.
# Run `python3 scripts/sync_polls.py --allowlist` after editing any of them.

PREVIEW = "--preview" in sys.argv
STAGING = "--staging" in sys.argv   # team review deploy: hidden from Google
OUT = ROOT / ("preview" if PREVIEW else "dist-staging" if STAGING else "dist")
# How long analytics waits before loading itself when the visitor does nothing at
# all. Lower it to lose fewer three-second bounces; raise it for a better score.
TAG_DELAY = 5000
IMG_SRC = ROOT / "assets" / "img-src"
WIDTHS = [360, 480, 640, 800, 1200, 1600]
TODAY = date.today().isoformat()

# Hours-only rebuilds (the nightly Google hours sync on GitHub): reuse the images that are
# already built instead of re-encoding them, so the commit only touches pages.
REUSE = os.environ.get("SP_REUSE_ASSETS") == "1" and not PREVIEW
PREV = OUT.parent / (OUT.name + ".prev")

def reuse(path):
    if not REUSE:
        return False
    old = PREV / path.relative_to(OUT)
    # A zero-byte file means the previous encode failed part way. Treat it as missing
    # so the asset is rebuilt instead of being copied forward run after run.
    if not old.exists() or old.stat().st_size == 0:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(old, path)
    return True

# ---------------------------------------------------------------- hours from Google
# scripts/sync_google_hours.py writes data/hours_google.json from each location's
# Google Business Profile. When a location is in that file, its Google hours replace
# the hours typed into data/content.py (which stay as the fallback).
GOOGLE_HOURS_FILE = ROOT / "data" / "hours_google.json"
DOW_LONG = {"Mon": "Monday", "Tue": "Tuesday", "Wed": "Wednesday", "Thu": "Thursday", "Fri": "Friday", "Sat": "Saturday", "Sun": "Sunday"}

# ---------------------------------------------------------------- towns served
# data/service_areas.json (scripts/build_service_areas.py): towns within 15 miles of each store.
SERVICE_FILE = ROOT / "data" / "service_areas.json"
STATE_NAMES = {"CT": "Connecticut", "RI": "Rhode Island", "MA": "Massachusetts", "NY": "New York", "FL": "Florida"}
BANDS = [(5, "Under 5 miles"), (10, "5–10 miles"), (15.01, "10–15 miles")]

TOWN_COUNT = 0

def band(mi):
    return next(label for top, label in BANDS if mi < top)

def apply_service_areas():
    data = json.loads(SERVICE_FILE.read_text())["locations"] if SERVICE_FILE.exists() else {}
    for l in LOCATIONS:
        rows = data.get(l["slug"], [])
        l["areas"] = rows
        l["area_bands"] = [(label, [r for r in rows if band(r["mi"]) == label]) for _, label in BANDS]
        l["area_bands"] = [(label, rs) for label, rs in l["area_bands"] if rs]

def town_directory():
    """[(state name, [(town, st, [(loc, mi), ...nearest first]), ...]), ...]"""
    towns = {}
    for l in LOCATIONS:
        for r in l.get("areas", []):
            towns.setdefault((r["name"], r["state"]), []).append((l, r["mi"]))
        towns.setdefault((l["city"], l["state"]), []).insert(0, (l, 0.0))
    out = {}
    for (name, st), hits in towns.items():
        hits = sorted({id(h[0]): h for h in sorted(hits, key=lambda h: -h[1])}.values(), key=lambda h: h[1])
        out.setdefault(st, []).append((name, st, hits))
    order = ["CT", "RI", "MA", "NY", "FL"]
    return [(STATE_NAMES[st], sorted(out[st], key=lambda t: t[0])) for st in order if st in out]

def apply_google_hours():
    if not GOOGLE_HOURS_FILE.exists():
        return 0
    data = json.loads(GOOGLE_HOURS_FILE.read_text()).get("locations", {})
    n = 0
    for l in LOCATIONS:
        l.setdefault("special", {})
        l.setdefault("hours_source", "site")
        g = data.get(l["slug"])
        if not g or not g.get("hours") or set(g["hours"]) != set(DAYS):
            continue
        l["hours"] = {d: (tuple(g["hours"][d]) if g["hours"][d] else None) for d in DAYS}
        # Merge, never replace. The holidays typed into content.py are the
        # base; Google wins for any date it actually reports. Google's Places
        # API only exposes special days 7 days out, so a straight replace
        # would wipe Christmas off the page for all of November.
        l["special"] = {**(l.get("special") or {}),
                        **{k: (list(v) if v else None)
                           for k, v in sorted(g.get("special", {}).items()) if k >= TODAY}}
        l["hours_source"] = "google"
        n += 1
    return n

# ---------------------------------------------------------------- helpers
def url(path):
    """Internal link. Production = clean URLs. Preview = hash routes."""
    if PREVIEW:
        return "#" + path
    return path

def abs_url(path):
    return SITE["domain"].rstrip("/") + path

def tel(phone):
    return "+1" + re.sub(r"\D", "", phone)

def order_url(loc):
    return SITE["order_base"] + loc["toast"]

def maps_url(loc):
    q = f'Square Peg Pizzeria {loc["street"]} {loc["city"]} {loc["state"]} {loc["zip"]}'
    return "https://www.google.com/maps/search/?api=1&query=" + q.replace(" ", "+").replace(",", "")

def maps_embed(loc):
    q = f'Square Peg Pizzeria, {loc["street"]}, {loc["city"]}, {loc["state"]} {loc["zip"]}'
    from urllib.parse import quote_plus
    return "https://www.google.com/maps?output=embed&q=" + quote_plus(q)

def fmt_time(t):
    hh, mm = map(int, t.split(":"))
    if hh == 0 and mm == 0:
        return "12am"
    ap = "pm" if hh >= 12 else "am"
    h12 = hh % 12 or 12
    return f"{h12}{':%02d' % mm if mm else ''}{ap}"

def review_url(l):
    """Where 'Leave a review' goes.

    Prefer the store's own Google review link (the short g.page/r/.../review one from its
    Business Profile) — that opens the review box directly. Until those are filled in, fall
    back to a Maps lookup for the exact address, which opens the Google Maps app on a phone
    and puts the visitor one tap from Reviews.
    """
    own = (l.get("review_url") or "").strip()
    if own:
        return own
    q = quote_plus(f"Square Peg Pizzeria {l['street']} {l['city']} {l['state']} {l['zip']}")
    return f"https://www.google.com/maps/search/?api=1&query={q}"

def hours_rows(loc):
    """(day, full name, hours text, kitchen text or None).

    Several stores keep the bar open after the kitchen stops. Where loc["kitchen"] gives an
    earlier closing time for a day, that day gets a second line so nobody turns up at 10pm
    expecting food. Days without a kitchen entry close together and get no extra line.
    """
    rows = []
    names = {"Mon": "Monday", "Tue": "Tuesday", "Wed": "Wednesday", "Thu": "Thursday", "Fri": "Friday", "Sat": "Saturday", "Sun": "Sunday"}
    kitchen = loc.get("kitchen") or {}
    for d in DAYS:
        v = loc["hours"][d]
        k = kitchen.get(d)
        note = f"Kitchen closes {fmt_time(k)}" if (v and k and k != v[1]) else None
        rows.append((d, names[d], hours_text(v, " – "), note))
    return rows

def hours_text(v, sep="–"):
    if not v:
        return "Closed"
    if v[0] == "00:00" and v[1] == "00:00":
        return "Open 24 hours"
    return f"{fmt_time(v[0])}{sep}{fmt_time(v[1])}"

def special_rows(loc):
    """Holiday / special hours from Google, e.g. ('2026-11-26', 'Thu, Nov 26', 'Closed')."""
    out = []
    for iso, v in sorted((loc.get("special") or {}).items()):
        if iso < TODAY:
            continue
        dt = date.fromisoformat(iso)
        out.append((iso, f"{dt:%a}, {dt:%b} {dt.day}", hours_text(v, " – ")))
    return out

def hours_summary(loc):
    """Compact lines like 'Mon–Tue 11:30am–9pm'."""
    groups = []
    for d in DAYS:
        v = loc["hours"][d]
        if groups and groups[-1][2] == v:
            groups[-1][1] = d
        else:
            groups.append([d, d, v])
    lines = []
    for a, b, v in groups:
        label = a if a == b else f"{a}–{b}"
        lines.append(f"{label} {hours_text(v)}")
    return lines

# ---------------------------------------------------------------- images
IMG_META = {}

def build_images():
    dest = OUT / "img"
    dest.mkdir(parents=True, exist_ok=True)
    for src in sorted(IMG_SRC.glob("*")):
        if src.suffix.lower() not in (".webp", ".jpg", ".jpeg", ".png"):
            continue
        try:
            im = Image.open(src)
            im.load()
        except Exception:
            print("  ! skipping unreadable image", src.name)
            continue
        im = im.convert("RGBA") if im.mode in ("P", "LA") else im
        has_alpha = im.mode == "RGBA" and im.getextrema()[3][0] < 255
        if not has_alpha:
            im = im.convert("RGB")
        name = src.stem
        w, h = im.size
        widths = [x for x in WIDTHS if x < w] + [min(w, 2000)]
        widths = sorted(set(widths))
        if PREVIEW:
            widths = [x for x in widths if x <= 1200][-2:] or widths[:1]
        for x in widths:
            wp, ap = dest / f"{name}-{x}.webp", dest / f"{name}-{x}.avif"
            if reuse(wp) and reuse(ap):
                continue
            r = im.resize((x, round(h * x / w)), Image.LANCZOS) if x != w else im
            r.save(wp, "WEBP", quality=74, method=6)
            if not PREVIEW:
                r.save(ap, "AVIF", quality=50, speed=6)
        IMG_META[name] = {"w": w, "h": h, "widths": widths, "alpha": has_alpha}
    print(f"  images: {len(IMG_META)} processed")

# Photos for the email blasts. Mail clients can't be relied on for WebP or AVIF —
# Outlook on Windows renders neither, and that is a real slice of a catering list —
# so these are plain JPEG, one fixed file per image, at 1000px for a 500px email
# canvas. Not responsive: an email gets one URL and one file.
#
# (name, source photo, width, height, vertical focus 0=top 1=bottom[, format])
# Format defaults to jpg, which is right for photographs. Flat graphic art with
# hard edges wants "png": JPEG rings around white-on-black, and the ringing
# shows as grey haze where the art is supposed to blend into a black cell.
# /img/* is served immutable, so if a photo here is ever swapped, give it a new
# name rather than new bytes — Gmail's image proxy will hold the old one otherwise.
EMAIL_IMAGES = [
    ("catering-spread", "catering-table", 1000, 560, 0.50),
    ("fundraiser-team", "team-kids", 1000, 600, 0.58),
    # Holiday gift card bonus hero. Drawn, not photographed — the source is
    # already 1000x480, so this is a straight pass-through to JPEG.
    ("giftcard-bonus", "giftcard-email-hero", 1000, 480, 0.50),
    # Wide band of three pies for the monthly newsletter.
    ("three-pies", "sp-three-pies", 1000, 460, 0.50),
    # Decorative band for the top of the costume contest blast. PNG: white
    # ghosts and a web on pure black, which has to sit seamlessly on a #000000
    # table cell.
    ("halloween-band", "halloween-band", 1000, 200, 0.50, "png"),
    # Costume contest blast. Replaces the pizza wall shot there, because not
    # every location has the wall — and two kids in sheets beats any photo of
    # the wall anyway.
    ("halloween-ghosts", "halloween-ghosts", 1000, 690, 0.75),
    # Bolton welcome blast. The source is a square 600px, so this upscales --
    # acceptable because the email body is 500px wide and the file ships at
    # JPEG 78. Focus is high: the faces and the hands on the slices are in
    # the top half and a center crop cuts them off.
    ("friends-sharing", "friends-sharing", 1000, 760, 0.52),
    # November newsletter's limited-time block. The chicken vodka pie is the
    # month's hero on /monthly-specials/ too, so the email and the page open
    # on the same picture.
    ("lto-november", "lto-chicken-vodka", 1000, 560, 0.50),
    # December's three photographed specials, for the monthly newsletter. The
    # sources are 4:3 off a phone; 1000x600 is the 500px email column at 2x.
    ("lto-sweet-bird", "lto-sweet-bird", 1000, 600, 0.50),
    ("lto-rudolph", "lto-rudolph", 1000, 600, 0.52),
    ("lto-prosciutto-problems", "lto-prosciutto-problems", 1000, 600, 0.46),
    # Banners for the PJ Day and Golden Pie blasts. Both are drawn rather than
    # photographed -- see email_banners.py -- and already 1000x500, so these
    # are straight passes to JPEG.
    ("pjday", "pjday-email", 1000, 500, 0.50),
    ("goldenpie", "goldenpie-email", 1000, 500, 0.50),
    # Paint & Sip at Shelton, Nov 12. The artwork is Paintbar's and arrives
    # square; it goes into the email square and untouched rather than cropped
    # to a band, which would cost them their headline.
    ("paint-sip", "paint-sip-art", 1000, 1000, 0.50),
    # The three Shelton nights before Christmas. Typographic rather than a
    # photo: the three events have three pieces of artwork in three styles and
    # none of them crops to a 2:1 banner. Source: email_banner_shelton.py.
    ("shelton-december", "shelton-december-email", 1000, 500, 0.50),
    # Halloween-weekend $5 reward. Drawn, not photographed, and already at
    # 1000x560, so this is a straight pass-through to JPEG.
    ("halloween-reward", "halloween-reward", 1000, 560, 0.50),
    # Husky Bucks contest at Storrs, Nov 1 - Dec 11. Drawn rather than
    # photographed, already at 1000x560, so this is a straight pass to JPEG.
    ("husky-contest", "husky-contest-art", 1000, 560, 0.50),
    # Veterans Day and the holiday toy drive. Both drawn rather than
    # photographed and already at 1000x560, so straight passes to JPEG.
    ("veterans-day", "veterans-hero-art", 1000, 560, 0.50),
    ("toys-for-tots", "tft-hero-art", 1000, 560, 0.50),
    ("black-friday", "black-friday-hero-art", 1000, 560, 0.50),
]

def build_email_images():
    dest = OUT / "img" / "email"
    dest.mkdir(parents=True, exist_ok=True)
    for entry in EMAIL_IMAGES:
        name, photo, w, h, focus = entry[:5]
        fmt = entry[5] if len(entry) > 5 else "jpg"
        out = dest / f"{name}.{fmt}"
        if reuse(out):
            continue
        src = next((p for p in IMG_SRC.glob(photo + ".*")), None)
        if src is None:
            raise SystemExit(f"email image source missing: {photo}")
        im = Image.open(src).convert("RGB")
        sw, sh = im.size
        s = max(w / sw, h / sh)
        im = im.resize((round(sw * s), round(sh * s)), Image.LANCZOS)
        x = (im.width - w) // 2
        y = max(0, min(im.height - h, round((im.height - h) * focus)))
        crop = im.crop((x, y, x + w, y + h))
        if fmt == "png":
            crop.save(out, "PNG", optimize=True)
        else:
            crop.save(out, "JPEG", quality=78, optimize=True, progressive=True)
    # The header wordmark. Deliberately not an EMAIL_IMAGES entry: that path
    # does convert("RGB"), which flattens this logo's alpha onto black. Como's
    # own library has a different mark in this slot -- a black square reading
    # "Be Nice" -- so the newsletter serves the wordmark from here instead,
    # composited onto the header cell's own #F2F0ED.
    out = dest / "logo-wordmark.png"
    if not reuse(out):
        lg = Image.open(ROOT / "src" / "brand" / "logo-src.png").convert("RGBA")
        lg.thumbnail((480, 480), Image.LANCZOS)
        card = Image.new("RGB", lg.size, (242, 240, 237))
        card.paste(lg, (0, 0), lg)
        card.save(out, "PNG", optimize=True)

    print(f"  email images: {len(EMAIL_IMAGES) + 1}")

def build_brand():
    dest = OUT / "img"
    dest.mkdir(parents=True, exist_ok=True)
    src = Image.open(ROOT / "src" / "brand" / "logo-on-dark.png").convert("RGBA")
    orig = Image.open(ROOT / "src" / "brand" / "logo-src.png").convert("RGBA")
    # 360 is the size a 2.6x phone actually needs for the 135px header slot; without
    # it the browser jumps to 480. AVIF carries this logo's soft alpha edges in about
    # 60% of WebP's bytes, so it leads the picture element.
    for w in (160, 280, 360, 480):
        r = None
        if not reuse(dest / f"logo-on-dark-{w}.webp"):
            r = src.resize((w, round(src.height * w / src.width)), Image.LANCZOS)
            r.save(dest / f"logo-on-dark-{w}.webp", "WEBP", quality=72, method=6)
        if not PREVIEW and not reuse(dest / f"logo-on-dark-{w}.avif"):
            r = r or src.resize((w, round(src.height * w / src.width)), Image.LANCZOS)
            r.save(dest / f"logo-on-dark-{w}.avif", "AVIF", quality=50, speed=6)
    if not PREVIEW and not all(reuse(p) for p in (dest / "logo.png", OUT / "favicon-32.png", OUT / "apple-touch-icon.png", OUT / "icon-512.png")):
        orig.resize((1200, round(orig.height * 1200 / orig.width)), Image.LANCZOS).save(dest / "logo.png", optimize=True)
        fav = Image.open(ROOT / "src" / "brand" / "favicon-512.png")
        fav.resize((32, 32), Image.LANCZOS).save(OUT / "favicon-32.png")
        fav.resize((180, 180), Image.LANCZOS).convert("RGB").save(OUT / "apple-touch-icon.png")
        fav.save(OUT / "icon-512.png")
    return round(src.height * 160 / src.width) / 160

PLACEHOLDER = ("data:image/svg+xml," + re.sub(r"\s+", " ", """
<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 800 600'><defs><radialGradient id='g' cx='50%' cy='55%' r='60%'>
<stop offset='0' stop-color='%23e0321c'/><stop offset='.55' stop-color='%236b1a0e'/><stop offset='1' stop-color='%23141110'/></radialGradient></defs>
<rect width='800' height='600' fill='url(%23g)'/></svg>""").strip())

def img(name, alt, sizes="100vw", cls="", eager=False, ratio=None):
    m = IMG_META.get(name)
    loading = 'fetchpriority="high"' if eager else 'loading="lazy" decoding="async"'
    c = f' class="{cls}"' if cls else ""
    if not m:
        w, h = (1200, 900)
        return f'<img{c} src="{PLACEHOLDER}" alt="{html.escape(alt)}" width="{w}" height="{h}" {loading}>'
    base = "img/" if PREVIEW else "/img/"
    ws = m["widths"]
    webp = ", ".join(f"{base}{name}-{x}.webp {x}w" for x in ws)
    fallback = f"{base}{name}-{ws[min(len(ws)-1, 1)]}.webp"
    w, h = m["w"], m["h"]
    parts = ["<picture>"]
    if not PREVIEW:
        avif = ", ".join(f"{base}{name}-{x}.avif {x}w" for x in ws)
        parts.append(f'<source type="image/avif" srcset="{avif}" sizes="{sizes}">')
    parts.append(f'<source type="image/webp" srcset="{webp}" sizes="{sizes}">')
    parts.append(f'<img{c} src="{fallback}" alt="{html.escape(alt)}" width="{w}" height="{h}" {loading}>')
    parts.append("</picture>")
    return "".join(parts)

from PIL import ImageDraw, ImageFont

def _font(name, size):
    return ImageFont.truetype(str(ROOT / "src" / "fonts-ttf" / f"{name}.ttf"), size)

def _wrap(draw, text, font, width):
    words, lines, cur = text.split(), [], ""
    for w in words:
        t = (cur + " " + w).strip()
        if draw.textlength(t, font=font) <= width:
            cur = t
        else:
            if cur: lines.append(cur)
            cur = w
    if cur: lines.append(cur)
    return lines

def make_og(key, photo, eyebrow, headline, sub):
    """1200x630 branded social share image."""
    W, H = 1200, 630
    out_dir = OUT / "img" / "og"
    out_dir.mkdir(parents=True, exist_ok=True)
    if reuse(out_dir / f"{key}.jpg"):
        return abs_url(f"/img/og/{key}.jpg")
    canvas = Image.new("RGB", (W, H), (20, 17, 16))
    src_path = next((p for p in IMG_SRC.glob(photo + ".*")), None)
    if src_path:
        ph = Image.open(src_path).convert("RGB")
        tw, th = 760, H
        r = max(tw / ph.width, th / ph.height)
        ph = ph.resize((round(ph.width * r), round(ph.height * r)), Image.LANCZOS)
        left = (ph.width - tw) // 2; top = (ph.height - th) // 2
        canvas.paste(ph.crop((left, top, left + tw, top + th)), (W - tw, 0))
    fade = Image.new("L", (W, 1))
    for x in range(W):
        fade.putpixel((x, 0), 255 if x < 470 else max(0, int(255 * (1 - (x - 470) / 330))))
    canvas.paste(Image.new("RGB", (W, H), (20, 17, 16)), (0, 0), fade.resize((W, H)))
    d = ImageDraw.Draw(canvas)
    logo = Image.open(ROOT / "src" / "brand" / "logo-on-dark.png").convert("RGBA")
    lw = 250; logo = logo.resize((lw, round(logo.height * lw / logo.width)), Image.LANCZOS)
    canvas.paste(logo, (64, 52), logo)
    y = 52 + logo.height + 46
    ef = _font("figtree-latin-800-normal", 22)
    d.rectangle((64, y + 5, 78, y + 19), fill=(255, 181, 36))
    d.text((92, y), eyebrow.upper(), font=ef, fill=(255, 181, 36))
    y += 48
    size = 92
    while True:
        hf = _font("big-shoulders-display-latin-900-normal", size)
        lines = _wrap(d, headline.upper(), hf, 620)
        if len(lines) <= 3 or size <= 52: break
        size -= 6
    for ln in lines[:3]:
        d.text((64, y), ln, font=hf, fill=(255, 255, 255))
        y += int(size * 0.98)
    if sub:
        y += 14
        sf = _font("figtree-latin-700-normal", 26)
        for ln in _wrap(d, sub, sf, 620)[:2]:
            y += 8
            d.text((64, y), ln, font=sf, fill=(230, 221, 214))
            y += 30
    d.rectangle((0, H - 14, W, H), fill=(214, 27, 36))
    canvas.save(out_dir / f"{key}.jpg", "JPEG", quality=84, optimize=True, progressive=True)
    return abs_url(f"/img/og/{key}.jpg")

# filled in by build_brand(), which measures the wordmark
LOGO_RATIO = [0.339]


def logo_img(sizes, width, widths=(160, 280, 360, 480), cls="", lazy=False, alt="Square Peg Pizzeria", ratio=None):
    """The wordmark as a <picture>, so browsers that take AVIF get the small file.

    It is the one image on every page, so its bytes are worth the extra markup."""
    base = "img/" if PREVIEW else "/img/"
    h = round(width * (ratio if ratio is not None else LOGO_RATIO[0]))
    c = f' class="{cls}"' if cls else ""
    ld = ' loading="lazy" decoding="async"' if lazy else ""
    webp = ", ".join(f"{base}logo-on-dark-{w}.webp {w}w" for w in widths)
    fallback = f"{base}logo-on-dark-{widths[min(len(widths) - 1, 1)]}.webp"
    out = ["<picture>"]
    if not PREVIEW:
        avif = ", ".join(f"{base}logo-on-dark-{w}.avif {w}w" for w in widths)
        out.append(f'<source type="image/avif" srcset="{avif}" sizes="{sizes}">')
    out.append(f'<source type="image/webp" srcset="{webp}" sizes="{sizes}">')
    out.append(f'<img{c} src="{fallback}" width="{width}" height="{h}" alt="{html.escape(alt)}"{ld}>')
    out.append("</picture>")
    return "".join(out)


def has_img(name):
    """Is there really an image by this name? IMG_META is filled by the image
    build, so this is only true once the file exists in assets/img-src."""
    return bool(name) and name in IMG_META


def img_url(name, width=1200):
    m = IMG_META.get(name)
    if not m:
        return ""
    x = max([v for v in m["widths"] if v <= width] or m["widths"][:1])
    return abs_url(f"/img/{name}-{x}.webp")

def hero_picture(desk, mob, alt):
    """Art-directed hero: a full photo on desktop, a quiet fire texture on phones."""
    base = "img/" if PREVIEW else "/img/"
    md, mm = IMG_META.get(desk), IMG_META.get(mob)
    if not md or not mm:
        return img(mob, alt, cls="hero-img", eager=True)
    parts = ["<picture>"]
    for fmt in ([] if PREVIEW else ["avif"]) + ["webp"]:
        parts.append(f'<source media="(min-width:900px)" type="image/{fmt}" srcset="' + ", ".join(f"{base}{desk}-{x}.{fmt} {x}w" for x in md["widths"]) + '" sizes="56vw">')
        parts.append(f'<source type="image/{fmt}" srcset="' + ", ".join(f"{base}{mob}-{x}.{fmt} {x}w" for x in mm["widths"]) + '" sizes="100vw">')
    fb = mm["widths"][-1]
    parts.append(f'<img class="hero-img" src="{base}{mob}-{fb}.webp" alt="{html.escape(alt)}" width="{md["w"]}" height="{md["h"]}" fetchpriority="high">')
    parts.append("</picture>")
    return "".join(parts)

def preload(name, sizes="100vw"):
    m = IMG_META.get(name)
    if not m or PREVIEW:
        return ""
    ws = m["widths"]
    srcset = ", ".join(f"/img/{name}-{x}.avif {x}w" for x in ws)
    return f'<link rel="preload" as="image" type="image/avif" imagesrcset="{srcset}" imagesizes="{sizes}" fetchpriority="high">'

# ---------------------------------------------------------------- schema
def ld(obj):
    return '<script type="application/ld+json">' + json.dumps(obj, ensure_ascii=False, separators=(",", ":")) + "</script>"

def ld_raw(obj):
    """JSON for a page to read at runtime (not schema). Escaped so a '<' in the data
    can't close the script tag early."""
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")

ORG_ID = abs_url("/#org")

def org_schema():
    same = [u for u in (SITE["facebook"], SITE["instagram"]) if u]
    return {
        "@context": "https://schema.org",
        "@graph": [
            {"@type": "Organization", "@id": ORG_ID, "name": SITE["name"], "url": abs_url("/"), "email": SITE["email"],
             "founder": [{"@type": "Person", "name": n} for n in ("Jay Maffe", "Carla Boudreau", "Todd Boudreau")],
             "foundingDate": SITE["founded"], "sameAs": same,
             "logo": abs_url("/img/logo.png"), "image": abs_url("/img/logo.png"),
             "subOrganization": [{"@id": abs_url(f"/locations/{l['slug']}/#restaurant")} for l in LOCATIONS]},
            {"@type": "WebSite", "@id": abs_url("/#website"), "url": abs_url("/"), "name": SITE["name"], "publisher": {"@id": ORG_ID}},
        ] + [
            # A short Restaurant node per location, sharing the @id of the full node on that
            # location's own page, so the home page itself carries local-business markup instead
            # of only pointing at it. Same entity, partial description — what @id is for.
            {"@type": "Restaurant", "@id": abs_url(f"/locations/{l['slug']}/") + "#restaurant",
             "name": f"Square Peg Pizzeria {l['name']}", "url": abs_url(f"/locations/{l['slug']}/"),
             "telephone": tel(l["phone"]),
             "address": {"@type": "PostalAddress", "streetAddress": l["street"], "addressLocality": l["city"],
                         "addressRegion": l["state"], "postalCode": l["zip"], "addressCountry": "US"},
             "servesCuisine": ["Italian", "Pizza", "Italian-American", "American"], "priceRange": "$$",
             "parentOrganization": {"@id": ORG_ID}}
            for l in LOCATIONS
        ],
    }

def restaurant_schema(l):
    spec = []
    for d in DAYS:
        v = l["hours"][d]
        if not v:
            continue
        spec.append({"@type": "OpeningHoursSpecification",
                     "dayOfWeek": {"Mon": "Monday", "Tue": "Tuesday", "Wed": "Wednesday", "Thu": "Thursday", "Fri": "Friday", "Sat": "Saturday", "Sun": "Sunday"}[d],
                     "opens": v[0], "closes": "23:59" if v[1] == "00:00" else v[1]})
    special = []
    for iso, v in sorted((l.get("special") or {}).items()):
        if iso < TODAY:
            continue
        # Closed all day = opens and closes at 00:00 (Google's recommended markup)
        special.append({"@type": "OpeningHoursSpecification", "validFrom": iso, "validThrough": iso,
                        "opens": v[0] if v else "00:00", "closes": ("23:59" if v[1] == "00:00" else v[1]) if v else "00:00"})
    page = abs_url(f"/locations/{l['slug']}/")
    o = {
        "@type": "Restaurant", "@id": page + "#restaurant",
        "name": f"Square Peg Pizzeria {l['name']}",
        "url": page, "telephone": tel(l["phone"]),
        "address": {"@type": "PostalAddress", "streetAddress": l["street"], "addressLocality": l["city"], "addressRegion": l["state"], "postalCode": l["zip"], "addressCountry": "US"},
        "servesCuisine": ["Italian", "Pizza", "Italian-American", "American"], "priceRange": "$$",
        "hasMenu": order_url(l), "menu": order_url(l), "parentOrganization": {"@id": ORG_ID},
        "openingHoursSpecification": spec,
        **({"specialOpeningHoursSpecification": special} if special else {}),
        "hasMap": maps_url(l),
        "areaServed": [{"@type": "City", "name": f"{t}, {st}"} for t, st in dict.fromkeys(
                           [(l["city"], l["state"])] + [(t, l["state"]) for t in l["nearby"]] + [(r["name"], r["state"]) for r in l.get("areas", [])])]
                       + [{"@type": "GeoCircle", "geoMidpoint": {"@type": "GeoCoordinates", "latitude": l["lat"], "longitude": l["lng"]}, "geoRadius": "24140"}],
        "sameAs": l.get("same_as", []),
        "currenciesAccepted": "USD",
        "potentialAction": {"@type": "OrderAction", "target": {"@type": "EntryPoint", "urlTemplate": order_url(l), "actionPlatform": ["http://schema.org/DesktopWebPlatform", "http://schema.org/MobileWebPlatform"]}, "deliveryMethod": ["http://purl.org/goodrelations/v1#DeliveryModePickUp"]},
    }
    if img_url(l["photo"]):
        o["image"] = img_url(l["photo"])
    if l.get("geo_exact"):
        o["geo"] = {"@type": "GeoCoordinates", "latitude": l["lat"], "longitude": l["lng"]}
    return o

def breadcrumbs(items):
    return {"@type": "BreadcrumbList", "itemListElement": [
        {"@type": "ListItem", "position": i + 1, "name": n, "item": abs_url(p)} for i, (n, p) in enumerate(items)]}

def faq_schema(faqs):
    return {"@type": "FAQPage", "mainEntity": [
        {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in faqs]}

def graph(*nodes):
    return {"@context": "https://schema.org", "@graph": list(nodes)}

# ---------------------------------------------------------------- templates
# ---------------------------------------------------------------- Halloween art
# Drawn here rather than loaded as files: a handful of flat shapes that inherit
# currentColor, so one CSS rule tints them per section. All decorative, so all
# aria-hidden.
HW_ART = {
    "web": ('<svg class="hw-web" viewBox="0 0 100 100" fill="none" stroke="currentColor" '
            'stroke-width="1.4" aria-hidden="true"><path d="@@WEB@@"/></svg>'),

    "spider": ('<svg class="hw-spider-svg" viewBox="0 0 64 54" fill="none" aria-hidden="true">'
               '<g stroke="currentColor" stroke-width="2.6" stroke-linecap="round">'
               '<path d="M26 26 14 18 4 22"/><path d="M26 31 12 31 3 37"/>'
               '<path d="M26 36 13 43 6 51"/><path d="M27 22 20 12 22 4"/>'
               '<path d="M38 26 50 18 60 22"/><path d="M38 31 52 31 61 37"/>'
               '<path d="M38 36 51 43 58 51"/><path d="M37 22 44 12 42 4"/></g>'
               '<ellipse cx="32" cy="33" rx="11" ry="13" fill="currentColor"/>'
               '<circle cx="32" cy="19" r="7" fill="currentColor"/>'
               '<circle cx="29" cy="18" r="1.8" fill="#fff"/><circle cx="35" cy="18" r="1.8" fill="#fff"/>'
               '</svg>'),

    "ghost": ('<svg class="hw-ghost-svg" viewBox="0 0 100 110" aria-hidden="true">'
              '<path fill="currentColor" d="M50 6c22 0 38 16 38 38v54c-5 0-8-6-12-6s-6 6-11 6-7-6-11-6'
              '-6 6-10 6-6-6-10-6-7 6-12 6V44C22 22 28 6 50 6z"/>'
              '<ellipse cx="38" cy="44" rx="6" ry="8" fill="#17120F"/>'
              '<ellipse cx="62" cy="44" rx="6" ry="8" fill="#17120F"/>'
              '<ellipse cx="50" cy="64" rx="7" ry="9" fill="#17120F" opacity=".75"/></svg>'),

    "pumpkin": ('<svg class="hw-pumpkin-svg" viewBox="0 0 110 100" aria-hidden="true">'
                '<path d="M55 20c3-9 10-14 18-13-3 7-8 11-14 13" fill="#3F7A2E"/>'
                '<rect x="51" y="12" width="8" height="14" rx="3" fill="#3F7A2E"/>'
                '<ellipse cx="30" cy="62" rx="24" ry="33" fill="currentColor" opacity=".82"/>'
                '<ellipse cx="80" cy="62" rx="24" ry="33" fill="currentColor" opacity=".82"/>'
                '<ellipse cx="55" cy="62" rx="31" ry="35" fill="currentColor"/>'
                '<path d="M36 50l11 10H25zM74 50l11 10H63z" fill="#17120F"/>'
                '<path d="M33 74h44l-6 9h-8l-5-6-5 6h-8z" fill="#17120F"/></svg>'),

    "costumes": ('<svg class="hw-costumes" aria-hidden="true" preserveAspectRatio="none"><defs><pattern id="hw-cos" width="440" height="300" patternUnits="userSpaceOnUse"><g transform="translate(10 6) rotate(-11 50 50) scale(0.52)"><path d="M50 6c3 20 9 44 18 62H32c9-18 15-42 18-62zM10 70c0-6 18-10 40-10s40 4 40 10-18 10-40 10-40-4-40-10z" fill="currentColor" fill-rule="nonzero"/></g><g transform="translate(112 30) rotate(7 50 50) scale(0.46)"><path d="M50 6c20 0 34 15 34 36v50c-5 0-7-6-11-6s-5 6-10 6-6-6-10-6-5 6-10 6-6-6-10-6-6 6-11 6V42C22 21 30 6 50 6zM38 38a5 7 0 1 0 .1 0zM62 38a5 7 0 1 0 .1 0z" fill="currentColor" fill-rule="evenodd"/></g><g transform="translate(206 2) rotate(-5 50 50) scale(0.6)"><path d="M50 34c3 0 5 2 6 5 6-8 15-12 24-13-4 4-6 9-5 15 5-3 10-3 14 0-8 2-13 7-15 15-7-5-16-7-24-5-8-2-17 0-24 5-2-8-7-13-15-15 4-3 9-3 14 0-1-6 1-11-5-15 9 1 18 5 24 13 1-3 3-5 6-5z" fill="currentColor" fill-rule="nonzero"/></g><g transform="translate(302 28) rotate(9 50 50) scale(0.5)"><path d="M50 26c20 0 34 15 34 35S70 96 50 96 16 81 16 61s14-35 34-35zM46 14h8v14h-8zM50 20c3-8 9-12 16-11-3 6-7 10-12 12z" fill="currentColor" fill-rule="nonzero"/></g><g transform="translate(388 4) rotate(-6 50 50) scale(0.46)"><path d="M26 98V46c0-13 11-24 24-24s24 11 24 24v52zM16 92h68v10H16z" fill="currentColor" fill-rule="nonzero"/></g><g transform="translate(56 150) rotate(5 50 50) scale(0.5)"><path d="M34 24l-6-18 16 10zM66 24l6-18-16 10zM50 14c14 0 24 10 24 23 0 7-3 13-8 17 6 7 10 18 10 30 0 8-12 12-26 12s-26-4-26-12c0-12 4-23 10-30-5-4-8-10-8-17 0-13 10-23 24-23zM72 92c10-1 16-8 16-17 0-7-4-12-10-13v8c3 1 4 3 4 6 0 5-4 8-10 9z" fill="currentColor" fill-rule="nonzero"/></g><g transform="translate(158 170) rotate(-8 50 50) scale(0.44)"><path d="M50 8c21 0 36 15 36 35 0 12-5 19-10 24v13c0 5-4 8-9 8H33c-5 0-9-3-9-8V67C19 62 14 55 14 43 14 23 29 8 50 8zM36 38a8 9 0 1 0 .1 0zM64 38a8 9 0 1 0 .1 0zM50 54l-6 10h12z" fill="currentColor" fill-rule="evenodd"/></g><g transform="translate(252 158) rotate(4 50 50) scale(0.5)"><path d="M18 46h64c0 23-14 38-32 38S18 69 18 46zM10 38h80v10H10zM28 80l-8 14 7 4 8-14zM72 80l8 14-7 4-8-14z" fill="currentColor" fill-rule="nonzero"/></g><g transform="translate(348 150) rotate(16 50 50) scale(0.48)"><path d="M44 4h12v54H44zM28 58h44l9 38-7 2-7-28-3 30h-8l-4-30-4 30h-8l-3-30-7 28-7-2z" fill="currentColor" fill-rule="nonzero"/></g><g transform="translate(-34 164) rotate(-4 50 50) scale(0.4)"><path d="M50 6c20 0 34 15 34 36v50c-5 0-7-6-11-6s-5 6-10 6-6-6-10-6-5 6-10 6-6-6-10-6-6 6-11 6V42C22 21 30 6 50 6zM38 38a5 7 0 1 0 .1 0zM62 38a5 7 0 1 0 .1 0z" fill="currentColor" fill-rule="evenodd"/></g></pattern></defs><rect width="100%" height="100%" fill="url(#hw-cos)"/></svg>'),

    "bat": ('<svg class="hw-bat-svg" viewBox="0 0 120 56" aria-hidden="true">'
            '<path fill="currentColor" d="M60 12c4 0 7 3 8 7 7-9 17-14 28-15-5 5-7 11-6 18 5-3 11-3 16 0'
            '-9 2-15 8-18 17-8-6-18-8-28-6-10-2-20 0-28 6-3-9-9-15-18-17 5-3 11-3 16 0-1-7 1-13-6-18'
            ' 11 1 21 6 28 15 1-4 4-7 8-7z"/></svg>'),
}
HW_ART["web"] = HW_ART["web"].replace("@@WEB@@", "M0 0L100.0 0.0M0 0L95.1 30.9M0 0L80.9 58.8M0 0L58.8 80.9M0 0L30.9 95.1M0 0L0.0 100.0M26.0 0.0Q19.3 3.1 24.7 8.0M24.7 8.0Q17.4 8.9 21.0 15.3M21.0 15.3Q13.8 13.8 15.3 21.0M15.3 21.0Q8.9 17.4 8.0 24.7M8.0 24.7Q3.1 19.3 0.0 26.0M46.0 0.0Q34.2 5.4 43.7 14.2M43.7 14.2Q30.8 15.7 37.2 27.0M37.2 27.0Q24.5 24.5 27.0 37.2M27.0 37.2Q15.7 30.8 14.2 43.7M14.2 43.7Q5.4 34.2 0.0 46.0M66.0 0.0Q49.0 7.8 62.8 20.4M62.8 20.4Q44.2 22.5 53.4 38.8M53.4 38.8Q35.1 35.1 38.8 53.4M38.8 53.4Q22.5 44.2 20.4 62.8M20.4 62.8Q7.8 49.0 0.0 66.0M88.0 0.0Q65.4 10.4 83.7 27.2M83.7 27.2Q59.0 30.1 71.2 51.7M71.2 51.7Q46.8 46.8 51.7 71.2M51.7 71.2Q30.1 59.0 27.2 83.7M27.2 83.7Q10.4 65.4 0.0 88.0")

# The same pizza drawn on the class flyer, as inline SVG so the page and the
# print piece are recognisably one thing. Flat vector on purpose: it reads as
# drawn rather than generated, and it costs nothing to ship.
SPORTS_ART = {
    'baseball': '<svg viewBox="-106 -106 212 212" aria-hidden="true" focusable="false"><circle cx="0" cy="0" r="100" fill="#FFFFFF" stroke="#8A8275" stroke-width="5"/><path d="M-70 71C-36 34 -36 -34 -70 -71" fill="none" stroke="#D50117" stroke-width="5.5" stroke-linecap="round"/><path d="M-44.9 53.9L-64.9 42.9M-36 24.3L-56 13.3M-36 -13.3L-56 -24.3M-44.9 -42.9L-64.9 -53.9" stroke="#D50117" stroke-width="4.5" stroke-linecap="round" fill="none"/><path d="M70 71C36 34 36 -34 70 -71" fill="none" stroke="#D50117" stroke-width="5.5" stroke-linecap="round"/><path d="M44.9 53.9L64.9 42.9M36 24.3L56 13.3M36 -13.3L56 -24.3M44.9 -42.9L64.9 -53.9" stroke="#D50117" stroke-width="4.5" stroke-linecap="round" fill="none"/></svg>',
    'soccer': '<svg viewBox="-106 -106 212 212" aria-hidden="true" focusable="false"><defs><clipPath id="sp-soccer-clip"><circle cx="0" cy="0" r="97.5"/></clipPath></defs><circle cx="0" cy="0" r="100" fill="#FFFFFF" stroke="#8A8275" stroke-width="5"/><g clip-path="url(#sp-soccer-clip)" fill="#1F1A17"><polygon points="0,-33 -31.4,-10.2 -19.4,26.7 19.4,26.7 31.4,-10.2"/><polygon points="-22.3,-132.7 -36.1,-90.3 -0,-64 36.1,-90.3 22.3,-132.7"/><polygon points="-133.1,-19.8 -97,6.5 -60.9,-19.8 -74.7,-62.3 -119.3,-62.3"/><polygon points="-60,120.5 -23.8,94.3 -37.6,51.8 -82.3,51.8 -96.1,94.3"/><polygon points="96.1,94.3 82.3,51.8 37.6,51.8 23.8,94.3 60,120.5"/><polygon points="119.3,-62.3 74.7,-62.3 60.9,-19.8 97,6.5 133.1,-19.8"/><path d="M0 -31L0 -66M-29.5 -9.6L-62.8 -20.4M-18.2 25.1L-38.8 53.4M18.2 25.1L38.8 53.4M29.5 -9.6L62.8 -20.4" stroke="#1F1A17" stroke-width="8.5" fill="none"/></g></svg>',
    'basketball': '<svg viewBox="-106 -106 212 212" aria-hidden="true" focusable="false"><circle cx="0" cy="0" r="100" fill="#E2792A" stroke="#B4571A" stroke-width="5"/><path d="M0 -98L0 98M-98 0L98 0M-70 71C-24 34 -24 -34 -70 -71M70 71C24 34 24 -34 70 -71" fill="none" stroke="#1F1A17" stroke-width="5.8" stroke-linecap="round"/></svg>',
    'football': '<svg viewBox="-106 -81.6 212 163.2" aria-hidden="true" focusable="false"><path d="M-100 0C-45 -76.8 45 -76.8 100 0C45 76.8 -45 76.8 -100 0Z" fill="#8B4A2B" stroke="#5E2F19" stroke-width="5" stroke-linejoin="round"/><path d="M-56 -24L-56 24M56 -24L56 24" stroke="#FFFFFF" stroke-width="4.8" stroke-linecap="round" fill="none"/><path d="M-30 0L30 0M-21 -13.2L-21 13.2M-7 -13.2L-7 13.2M7 -13.2L7 13.2M21 -13.2L21 13.2" stroke="#FFFFFF" stroke-width="5.5" stroke-linecap="round" fill="none"/></svg>',
}

PIZZA_ART = {
    "wheel": '<svg viewBox="-4.1 -4.1 192.3 192.3" aria-hidden="true" focusable="false"><circle cx="92" cy="92" r="92" fill="#E8A33F"/><circle cx="92" cy="92" r="78.7" fill="#FBE6B8"/><g fill="none" stroke="#C9801F" stroke-linecap="round"><circle cx="92" cy="92" r="92" stroke-width="4.1"/><circle cx="92" cy="92" r="78.7" stroke-width="2.8"/><path d="M106.7 92L168.4 92M102.4 102.4L146 146M92 106.7L92 168.4M81.6 102.4L38 146M77.3 92L15.6 92M81.6 81.6L38 38M92 77.3L92 15.6M102.4 81.6L146 38" stroke-width="2"/></g><g fill="#D50117" stroke="#A80314" stroke-width="1.7"><circle cx="144.2" cy="103.1" r="10.6"/><circle cx="115.9" cy="139.7" r="10.6"/><circle cx="69.6" cy="140.4" r="10.6"/><circle cx="40.2" cy="104.7" r="10.6"/><circle cx="49.8" cy="59.4" r="10.6"/><circle cx="91.2" cy="38.6" r="10.6"/><circle cx="133.2" cy="58.1" r="10.6"/><circle cx="103" cy="111.1" r="9.5"/><circle cx="69.9" cy="92" r="9.5"/><circle cx="103" cy="72.9" r="9.5"/></g></svg>',
    "slice": '<svg viewBox="73 -11.2 154 172.5" aria-hidden="true" focusable="false"><path d="M150 150L206.5 34.1A129 129 0 0 0 93.5 34.1Z" fill="#FBE6B8" stroke="#C9801F" stroke-width="5.3" stroke-linejoin="round"/><path d="M210.8 25.3A138.8 138.8 0 0 0 89.2 25.3" fill="none" stroke="#E8A33F" stroke-width="22.5"/><path d="M215.8 15.2A150 150 0 0 0 84.2 15.2" fill="none" stroke="#C9801F" stroke-width="5.3"/><path d="M206.2 34.7A128.2 128.2 0 0 0 93.8 34.7" fill="none" stroke="#C9801F" stroke-width="5.3"/><g fill="#D50117" stroke="#A80314" stroke-width="2"><circle cx="148.2" cy="45" r="12.3"/><circle cx="168.6" cy="80.5" r="12.3"/><circle cx="131.8" cy="86.6" r="12.3"/></g></svg>',
}

ICONS = {
    "bag": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" aria-hidden="true"><path d="M5 8h14l-1 12H6L5 8Z"/><path d="M9 8V6a3 3 0 0 1 6 0v2"/></svg>',
    "phone": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" aria-hidden="true"><path d="M5 3h4l2 5-2.5 1.5a11 11 0 0 0 6 6L16 13l5 2v4a2 2 0 0 1-2 2A16 16 0 0 1 3 5a2 2 0 0 1 2-2"/></svg>',
    "pin": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" aria-hidden="true"><path d="M12 21s-7-6.2-7-12a7 7 0 0 1 14 0c0 5.8-7 12-7 12Z"/><circle cx="12" cy="9" r="2.5"/></svg>',
    "tag": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" aria-hidden="true"><path d="M3 12V3h9l9 9-9 9-9-9Z"/><circle cx="7.5" cy="7.5" r="1.5"/></svg>',
    "menu": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" aria-hidden="true"><path d="M3 6h18M3 12h18M3 18h18"/></svg>',
    "arrow": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" aria-hidden="true"><path d="M5 12h14M13 6l6 6-6 6"/></svg>',
    # Team Night: a stopwatch for the game, the jersey, and the discount.
    "tn_clock": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="13.6" r="7.8"/><path d="M12 13.6V9.4"/><path d="M9.4 2.4h5.2"/><path d="M12 2.4v3.4"/><path d="m18.9 6.4 1.7-1.7"/></svg>',
    "tn_kit": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M8.6 3 4 5.6l2.1 4.2 2-1.1V21h7.8V8.7l2 1.1L20 5.6 15.4 3l-1.6 1.5h-3.6L8.6 3Z"/></svg>',
    "tn_off": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M8.6 15.4 15.4 8.6"/><circle cx="9.3" cy="9.3" r="1.5"/><circle cx="14.7" cy="14.7" r="1.5"/></svg>',
    # A slice, for the step that used to be a percentage.
    "tn_slice": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 2.8 20.6 19a1 1 0 0 1-.9 1.5 42 42 0 0 1-15.4 0A1 1 0 0 1 3.4 19Z"/><circle cx="10" cy="12.4" r="1.15"/><circle cx="14.3" cy="15.2" r="1.15"/><circle cx="11.1" cy="17.4" r="1.15"/></svg>',
    # The four class steps: they make it, it fires, there's a drink and a
    # cookie, they leave with a certificate. Same 24x24 stroke set as the rest.
    "cls_make": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round" aria-hidden="true"><circle cx="7.6" cy="8.2" r="3.2"/><circle cx="16.4" cy="8.2" r="3.2"/><circle cx="12" cy="6.6" r="3.6"/><path d="M7.4 10.6V19h9.2v-8.4"/><path d="M7.4 15.6h9.2"/></svg>',
    "cls_fire": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round" aria-hidden="true"><path d="M12 2.8c2.6 3.3 5.7 5.2 5.7 9.3a5.7 5.7 0 0 1-11.4 0c0-1.9.9-3.4 2.1-4.6.3 1.5 1 2.3 2.1 2.5-.7-3.1.5-5.4 1.5-7.2Z"/></svg>',
    "cls_treat": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round" aria-hidden="true"><path d="M5.6 8h12.8l-1.3 11.4a1.9 1.9 0 0 1-1.9 1.6H8.8a1.9 1.9 0 0 1-1.9-1.6L5.6 8Z"/><path d="M4.6 8h14.8"/><path d="M10.4 8 13 2.9"/></svg>',
    "cls_cert": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="9" r="5.6"/><path d="M8.4 13.7 6.9 21.2l5.1-2.5 5.1 2.5-1.5-7.5"/></svg>',
    # The four Pizza Lab steps: build it, name it, everyone votes, the winner
    # gets made. Same 24x24 stroke style as the rest, so they sit with the set.
    "lab_build": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" aria-hidden="true"><circle cx="12" cy="12" r="9"/><circle cx="9.2" cy="10" r="1.3"/><circle cx="15" cy="9.4" r="1.3"/><circle cx="12.4" cy="15.2" r="1.3"/></svg>',
    "lab_name": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linejoin="round" aria-hidden="true"><path d="M4 20h4L19 9a2.8 2.8 0 0 0-4-4L4 16v4Z"/><path d="m14 6 4 4"/></svg>',
    "lab_win": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="9" r="5.6"/><path d="M8.6 13.8 7.4 21l4.6-2.3 4.6 2.3-1.2-7.2"/></svg>',
}

NAV = [("Menu", "MENU"), ("Locations", "/locations/"), ("Specials", "/promotions/"), ("Catering", "/catering/"),
       ("Entertainment", "/entertainment/")]
# The desktop "More" dropdown, grouped into columns. A flat list of eighteen links is
# a wall; the grouping mirrors the mobile drawer so the site reads the same either way.
# Game Day is injected into "Fun" by the template because it is season-gated.
MORE_GROUPS = [
    ("Eat", [("LTO Menu", "/monthly-specials/"), ("What\u2019s on the Menu", "/our-menu/"),
             ("Pairing Guide", "/pairing/"), ("Rewards & Monthly Deals", "/deals/")]),
    ("Plan", [("Large Parties", "/large-party-reservations/"), ("Private Events & Classes", "/private-events/"),
              ("Food Truck", "/food-truck/"), ("Tuesday Fundraisers", "/fundraisers/")]),
    # One entry for the Playground, not three: the hub links to the wheel and the
    # debate itself. The Pizza Lab is the exception — it has its own entry because
    # it is the one page we are actively promoting, and a submission is worth more
    # than a page view.
    # Halloween carries its own end date, like the gift card bonus below: the
    # item ships visible and the browser drops it from the menu once the date
    # passes. It was the one dated page in here without that, so the contest
    # retired from /links/ on the 1st and sat in the menu for another ten days.
    # Reading HALLOWEEN["ends"] means next year's dates bring it back by
    # themselves.
    ("Fun", [("Halloween", "/halloween/", None, HALLOWEEN["ends"]),
             ("Square Peg Labs", "/play/labs/"),
             ("The Playground", "/play/"), ("Roll the Dice", "/roll-the-dice/"),
             ("Date Night", "/date-night/"), ("What Pizza Are You?", "/what-pizza-are-you/"),
             ("Pizza Trivia", "/pizza-trivia/")]),
    # Nav items are (label, path) or (label, path, show_from, show_until). A dated
    # item ships visible and the browser hides it once the date passes, against
    # Eastern time — so the gift card bonus drops out of the menu on New Year's
    # Day without anyone rebuilding. The end date reads GIFT_BOUNCE, so unlike the
    # /links/ row there is no second copy of it to drift.
    ("Helpful", [("Pizza Calculator", "/pizza-calculator/"), ("Pizza FAQ", "/pizza-faq/"),
                 ("Gift Card Bonus", "/gift-card-bonus/", None, GIFT_BOUNCE["buy_to"]),
                 ("Gift Cards", "GIFT")]),
    ("Square Peg", [("Our Story", "/about/"), ("Careers", "/careers/"), ("Contact", "/contact/")]),
]
# Flat list kept for anything that still wants every "more" destination in one go.
MORE = [item for _, items in MORE_GROUPS for item in items]
DRAWER_EXTRA = []
DRAWER_GROUPS = [
    ("Eat", [("Menu", "MENU"), ("LTO Menu", "/monthly-specials/"), ("Pairing Guide", "/pairing/"), ("What’s on the Menu", "/our-menu/"), ("Locations", "/locations/"), ("Specials", "/promotions/"), ("Rewards & Deals", "/deals/")]),
    ("Plan", [("Catering", "/catering/"), ("Large Parties", "/large-party-reservations/"), ("Private Events & Classes", "/private-events/"), ("Food Truck", "/food-truck/"), ("Tuesday Fundraisers", "/fundraisers/")]),
    ("Fun", [("Entertainment", "/entertainment/"), ("Square Peg Labs", "/play/labs/"), ("The Playground", "/play/"), ("Roll the Dice", "/roll-the-dice/"), ("Gift Card Bonus", "/gift-card-bonus/", None, GIFT_BOUNCE["buy_to"]), ("Gift Cards", "GIFT")]),
    ("Square Peg", [("Our Story", "/about/"), ("Careers", "/careers/"), ("Contact", "/contact/")]),
]
DAY_NAMES = {"Mon": "Monday", "Tue": "Tuesday", "Wed": "Wednesday", "Thu": "Thursday", "Fri": "Friday", "Sat": "Saturday", "Sun": "Sunday"}

# Entertainment rows are (day, event, time) or (day, event, time, start date). Pad to four so
# every template can unpack the same shape.
ENTERTAINMENT = {slug: [tuple(r) + (None,) * (4 - len(r)) for r in rows] for slug, rows in ENTERTAINMENT.items()}

def ent_from(iso):
    """'2026-09-26' -> 'Sept 26', for the 'starts soon' badge."""
    if not iso:
        return ""
    d = date.fromisoformat(iso)
    return f'{["Jan", "Feb", "Mar", "Apr", "May", "June", "July", "Aug", "Sept", "Oct", "Nov", "Dec"][d.month - 1]} {d.day}'


_NUMS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"]

def _count(n):
    """Small numbers read better spelled out in share-card copy."""
    return _NUMS[n] if 0 <= n <= 10 else str(n)

def _qty(n, one, many):
    return f"{_count(n)} {one if n == 1 else many}"

_MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "June", "July", "Aug", "Sept", "Oct", "Nov", "Dec"]
_WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def ent_dated(loc):
    """One-off entertainment dates for a location, sorted, with a short label.

    Each card carries its own hide date, so a night that has passed drops off
    on its own while the later ones stay."""
    out = []
    for iso, what, when in sorted(ENT_DATES.get(loc["slug"], [])):
        d = date.fromisoformat(iso)
        out.append((iso, what, when,
                    f"{_WEEKDAYS[d.weekday()][:3]} {_MONTHS[d.month - 1]} {d.day}"))
    return out


def location_events(loc):
    """Ticketed events for one location, with the date pre-formatted for the card.

    The block hides itself in the browser the day after the event (see
    paintSeason in site.js), so nobody has to remember to pull it down."""
    out = []
    for e in EVENTS.get(loc["slug"], []):
        d = date.fromisoformat(e["date"])
        out.append(dict(e,
                        mon=_MONTHS[d.month - 1],
                        day=d.day,
                        weekday=_WEEKDAYS[d.weekday()],
                        long_date=f"{_WEEKDAYS[d.weekday()]}, {_MONTHS[d.month - 1]} {d.day}",
                        announce=e.get("announce", "2000-01-01")))
    return out

# The three photos the /what-you-did/ flyer promises. Real shots, evidence captions.
CAUGHT_SHOTS = [
    ("sp-pies-board", "Exhibit A", "The board",
     "Two of them. Side by side, in broad daylight. No attempt whatsoever to hide it."),
    ("sp-wings", "Exhibit B", "Garlic parm wings",
     "You told someone you were “just grabbing a salad.” The plate tells a different story."),
    ("sp-drinks", "Exhibit C", "Two o'clock",
     "Happy hour starts at 2pm most days. We are not saying the timing is related. We are showing it."),
]

# ---------------------------------------------------------------------------
# Veterans Day artwork. Stars and stripes as a motif, not a flag: a field of
# stars behind the type and a stripe rule under it. Drawing the flag itself
# and then printing an offer across it is the thing to avoid -- this reads as
# the colours without using the thing.
#
# The star path is generated from the geometry (outer radius 1, inner 0.382,
# first point at -90 degrees) rather than eyeballed, so the points are even.
# ---------------------------------------------------------------------------
VD_STAR = ("M0.000,-1.000L0.225,-0.309L0.951,-0.309L0.363,0.118L0.588,0.809"
           "L0.000,0.382L-0.588,0.809L-0.363,0.118L-0.951,-0.309L-0.225,-0.309Z")


def _vd_stars(uid):
    """A tiled star field. Two sizes at two opacities, so it reads as texture
    from across a room and as stars up close.

    The pattern id is a parameter because the page renders this twice -- once
    in the live half, once in the thank-you half. With one shared id the
    second svg's fill resolves to the first pattern, which sits inside a
    hidden element, and the stars simply do not paint.
    """
    g = "".join(
        f'<path d="{VD_STAR}" transform="translate({x} {y}) scale({sc})" opacity="{op}"/>'
        for x, y, sc, op in ((26, 26, 9, ".16"), (78, 78, 9, ".16"),
                             (78, 26, 5, ".09"), (26, 78, 5, ".09")))
    return (f'<svg class="vd-stars" aria-hidden="true" focusable="false" '
            f'xmlns="http://www.w3.org/2000/svg" preserveAspectRatio="xMidYMid slice">'
            f'<defs><pattern id="{uid}" width="104" height="104" '
            f'patternUnits="userSpaceOnUse"><g fill="#FFFFFF">{g}</g></pattern></defs>'
            f'<rect width="100%" height="100%" fill="url(#{uid})"/></svg>')


VD_ART = {
    "stars": _vd_stars("vdstarsA"),
    "stars_b": _vd_stars("vdstarsB"),
    # The stripe rule under the hero. Blocks rather than a gradient so it stays
    # crisp at any width, and only five of them -- thirteen at 16px tall comes
    # out as a pink smear.
    "stripes": (
        '<svg class="vd-stripes" aria-hidden="true" focusable="false" '
        'xmlns="http://www.w3.org/2000/svg" preserveAspectRatio="none" '
        'viewBox="0 0 10 5">'
        '<rect width="10" height="5" fill="#FFFFFF"/>'
        '<g fill="#D50117">'
        '<rect y="0" width="10" height="1"/>'
        '<rect y="2" width="10" height="1"/>'
        '<rect y="4" width="10" height="1"/>'
        '</g></svg>'
    ),
    # A single star for the thank-you card's eyebrow.
    "star": ('<svg class="vd-one" viewBox="-1.2 -1.2 2.4 2.4" aria-hidden="true" '
             'focusable="false" xmlns="http://www.w3.org/2000/svg">'
             f'<path d="{VD_STAR}" fill="currentColor"/></svg>'),
}


T = {}

T["head"] = """<title>{{ title }}</title>
{% if staging %}<meta name="robots" content="noindex, nofollow">{% endif %}<meta name="description" content="{{ desc }}">
{% if not preview %}<link rel="canonical" href="{{ canonical }}">
<meta property="og:type" content="website"><meta property="og:site_name" content="Square Peg Pizzeria"><meta property="og:locale" content="en_US">
<meta property="og:title" content="{{ title }}"><meta property="og:description" content="{{ desc }}">
<meta property="og:url" content="{{ canonical }}">{% if og_image %}<meta property="og:image" content="{{ og_image }}"><meta property="og:image:width" content="1200"><meta property="og:image:height" content="630"><meta property="og:image:alt" content="{{ og_alt }}">{% endif %}
<meta name="twitter:card" content="summary_large_image"><meta name="twitter:title" content="{{ title }}"><meta name="twitter:description" content="{{ desc }}">{% if og_image %}<meta name="twitter:image" content="{{ og_image }}">{% endif %}
<meta name="theme-color" content="#141110">
<link rel="icon" href="/favicon-32.png" sizes="32x32"><link rel="apple-touch-icon" href="/apple-touch-icon.png">{% endif %}
{% if preview %}<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Big+Shoulders+Display:wght@800;900&family=Figtree:wght@400;600;700;800&display=swap">{% else %}
<link rel="preload" href="/fonts/big-shoulders-display-latin-800-normal.woff2" as="font" type="font/woff2" crossorigin>
<link rel="preload" href="/fonts/figtree-latin-400-normal.woff2" as="font" type="font/woff2" crossorigin>{% endif %}
{{ preload_tag|safe }}
<style>{{ css|safe }}</style>
{{ schema|safe }}"""

T["header"] = """<a class="skip" href="#main">Skip to content</a>
<header class="site-header">
  <div class="wrap">
    <a class="logo" href="{{ u('/') }}" aria-label="Square Peg Pizzeria home">
      {{ logo_img("(min-width:980px) 153px, 135px", 160)|safe }}
    </a>
    <nav class="nav" aria-label="Main">{% for n, p in nav %}{% if p == 'MENU' %}<a href="{{ site.menu_url }}" data-open-picker="menu">{{ n }}</a>{% else %}<a href="{{ u(p) }}"{% if p == path %} aria-current="page"{% endif %}>{{ n }}</a>{% endif %}{% endfor %}
      <details class="more"><summary>More</summary><div class="more-menu more-mega">{% for group, items in more_groups %}<div class="more-col">
        <span class="more-h">{{ group }}</span>
        {% if group == 'Fun' %}<a class="nav-gd" href="{{ u('/game-day/') }}" data-season-from="{{ gd.season_from }}" data-season-to="{{ gd.season_to }}"{% if path == '/game-day/' %} aria-current="page"{% endif %}>Game Day</a>{% endif %}
        {% for n, p, sf, st in items %}{% set sa %}{% if sf %} data-season-from="{{ sf }}"{% endif %}{% if st %} data-season-to="{{ st }}"{% endif %}{% endset %}{% if p == 'GIFT' %}<a href="{{ site.gift_cards_url }}"{{ sa }} rel="noopener"{{ ext|safe }}>{{ n }}</a>{% else %}<a href="{{ u(p) }}"{{ sa }}{% if p == path %} aria-current="page"{% endif %}>{{ n }}</a>{% endif %}{% endfor %}
      </div>{% endfor %}</div></details></nav>
    <details class="more signin"><summary>Sign in</summary><div class="more-menu more-menu--right">
      <a href="{{ site.toast_account }}" rel="noopener"{{ ext|safe }}>Ordering account <span>Toast: saved cards &amp; past orders</span></a>
      <a href="{{ site.loyalty_signin }}" rel="noopener"{{ ext|safe }}>Rewards account <span>Points, offers &amp; rewards</span></a>
      <a href="{{ site.app_link }}" rel="noopener" data-track="app_click" data-src="signin"{{ ext|safe }}>Get the app <span>$5 off your first order</span></a>
    </div></details>
    <a class="btn btn--sm header-order" href="{{ u('/locations/') }}" data-open-picker="order">{{ icons.bag|safe }}Order<span class="for" data-for-loc></span></a>
    <button class="menu-toggle" type="button" aria-expanded="false" aria-controls="drawer" aria-label="Open menu">{{ icons.menu|safe }}</button>
  </div>
  <div class="drawer" id="drawer">
    <div class="wrap drawer-inner">
      <div class="drawer-cta">
        <a class="btn" href="{{ u('/locations/') }}" data-open-picker="order">{{ icons.bag|safe }}Order online</a>
        <a class="btn btn--ghost" href="{{ u('/locations/') }}" data-open-picker="call">{{ icons.phone|safe }}Call</a>
      </div>
      <nav aria-label="Mobile">
        {% for title, links in drawer_groups %}<div class="drawer-group"><p class="drawer-title">{{ title }}</p>
          {% for n, p, sf, st in links %}{% set sa %}{% if sf %} data-season-from="{{ sf }}"{% endif %}{% if st %} data-season-to="{{ st }}"{% endif %}{% endset %}{% if p == 'MENU' %}<a href="{{ site.menu_url }}" data-open-picker="menu">{{ n }}</a>{% elif p == 'GIFT' %}<a href="{{ site.gift_cards_url }}"{{ sa }} rel="noopener"{{ ext|safe }}>{{ n }}</a>{% else %}<a href="{{ u(p) }}"{{ sa }}{% if p == path %} aria-current="page"{% endif %}>{{ n }}</a>{% endif %}{% endfor %}{% if title == 'Fun' %}<a href="{{ u('/game-day/') }}" data-season-from="{{ gd.season_from }}" data-season-to="{{ gd.season_to }}"{% if path == '/game-day/' %} aria-current="page"{% endif %}>Game Day</a>{% endif %}
        </div>{% endfor %}
      </nav>
      <div class="drawer-group"><p class="drawer-title">Sign in</p>
        <a href="{{ site.toast_account }}" rel="noopener"{{ ext|safe }}>Ordering account (Toast)</a>
        <a href="{{ site.loyalty_signin }}" rel="noopener"{{ ext|safe }}>Rewards account</a>
      </div>
      <a class="drawer-app" href="{{ site.app_link }}" rel="noopener" data-track="app_click" data-src="drawer"{{ ext|safe }}><b>Get the Square Peg app</b><span>$5 off your next order + rewards every visit</span></a>
    </div>
  </div>
</header>"""

T["footer"] = """<section class="cta-band">
  <div class="wrap">
    <span class="eyebrow" style="color:#fff">Hungry yet?</span>
    <h2>The oven’s already hot.</h2>
    <div class="btn-row">
      <a class="btn" href="{{ u('/locations/') }}" data-open-picker="order">{{ icons.bag|safe }}Order pickup or delivery</a>
      <a class="btn btn--ghost" href="{{ u('/locations/') }}">Find a Square Peg</a>
    </div>
  </div>
</section>
<footer class="site-footer">
  <div class="wrap">
    <div class="foot-grid">
      <div>
        {{ logo_img("220px", 480, cls="foot-logo", lazy=True)|safe }}
        <p class="foot-title">10 Square Pegs</p>
        <div class="foot-locs">
          {% for l in locs %}<div><a href="{{ u('/locations/' ~ l.slug ~ '/') }}">{{ l.name }}</a><span>{{ l.street }}, {{ l.city }}, {{ l.state }}</span><a class="ph" href="tel:{{ tel(l.phone) }}">{{ l.phone }}</a></div>{% endfor %}
        </div>
      </div>
      <div class="foot-links">
        <a href="{{ site.menu_url }}" data-open-picker="menu">Order &amp; Live Menu</a><a href="{{ u('/our-menu/') }}">What’s on the Menu</a><a href="{{ u('/catering/') }}">Catering</a><a href="{{ u('/large-party-reservations/') }}">Large Parties</a><a href="{{ u('/food-truck/') }}">Food Truck</a>
        <a href="{{ u('/promotions/') }}">Specials</a><a href="{{ u('/deals/') }}">Rewards & Deals</a><a href="{{ u('/entertainment/') }}">Entertainment</a><a href="{{ u('/private-events/') }}">Private Events & Classes</a><a href="{{ u('/fundraisers/') }}">Tuesday Fundraisers</a><a href="{{ u('/about/') }}">Our Story</a><a href="{{ u('/contact/') }}">Contact</a><a href="{{ u('/areas-we-serve/') }}">Towns We Serve</a>
        <a href="{{ site.gift_cards_url }}" rel="noopener"{{ ext|safe }}>Gift Cards</a><a href="{{ u('/roll-the-dice/') }}">Roll the Dice</a><a href="{{ u('/careers/') }}">Careers</a><a href="{{ site.app_link }}" rel="noopener"{{ ext|safe }}>Get the App</a>
        {% if site.facebook %}<a href="{{ site.facebook }}" rel="noopener"{{ ext|safe }}>Facebook</a>{% endif %}
        {% if site.instagram %}<a href="{{ site.instagram }}" rel="noopener"{{ ext|safe }}>Instagram</a>{% endif %}
      </div>
    </div>
    <div class="be-nice" aria-hidden="true" data-text="Be Nice."></div>
    <div class="foot-base">
      <span>© {{ year }} Square Peg Pizzeria. Wood-fired in Connecticut & Delray Beach, FL.</span>
      <span><a href="{{ u('/privacy/') }}">Privacy Policy</a> · <a href="{{ u('/terms/') }}">Terms &amp; Conditions</a> · <a href="{{ u('/sms-terms/') }}">SMS Terms</a> · <a href="{{ site.loyalty_signin }}" rel="noopener"{{ ext|safe }}>Rewards sign-in</a></span>
    </div>
  </div>
</footer>
<nav class="mbar" aria-label="Quick actions">
  <a class="mbar-order" href="{{ u('/locations/') }}" data-open-picker="order">{{ icons.bag|safe }}<span>Order</span></a>
  <a id="mbar-call" href="{{ u('/locations/') }}" data-open-picker="call">{{ icons.phone|safe }}Call</a>
  <a href="{{ u('/locations/') }}">{{ icons.pin|safe }}Find us</a>
</nav>
<dialog class="sheet" id="picker" aria-labelledby="picker-title">
  <div class="sheet-inner">
    <div class="sheet-head"><h2 id="picker-title">Pick your Peg</h2><button class="sheet-close" type="button" data-close aria-label="Close">×</button></div>
    <div class="sheet-tools"><button class="geo-btn" id="geo-sheet" type="button">Use my location to sort nearest</button><span class="note" id="picker-sub">Pickup or delivery, chosen at checkout</span></div>
    <div class="sheet-list" id="picker-list"></div>
  </div>
</dialog>
<script type="application/json" id="sp-locs">{{ locs_json|safe }}</script>
<script type="application/json" id="sp-cfg">{{ cfg_json|safe }}</script>
<script type="application/json" id="sp-ent">{{ ent_json|safe }}</script>"""

T["loc_card"] = """<article class="loc-card" data-slug="{{ l.slug }}">
  <header><div><span class="tag">{{ l.tag }}</span><h3><a href="{{ u('/locations/' ~ l.slug ~ '/') }}">{{ l.name }}</a></h3></div><span class="status" data-status="{{ l.slug }}">{{ l.summary[0] }}</span></header>
  <address>{{ l.street }}<br>{{ l.city }}, {{ l.state }} {{ l.zip }}</address>
  {% if ent.get(l.slug) %}<div class="card-ent" aria-label="Weekly entertainment">{% for d, e, t, fr in ent[l.slug] %}<span class="ent-chip" data-ent-day="{{ d }}"{% if fr %} data-ent-from="{{ fr }}"{% endif %}><b>{{ d }}</b> {{ e }}{% if fr %} <i class="ent-soon">from {{ ent_from(fr) }}</i>{% endif %}</span>{% endfor %}</div>{% endif %}
  <div style="display:flex;justify-content:space-between;gap:8px;flex-wrap:wrap"><a class="phone" href="tel:{{ tel(l.phone) }}" data-track="call_click" data-loc="{{ l.slug }}">{{ l.phone }}</a><span class="dist"></span></div>
  <div class="btn-row">
    <a class="btn btn--sm" href="{{ order(l) }}" data-pick="{{ l.slug }}" data-track="order_click" data-src="loc-card" rel="noopener" aria-label="Order: Square Peg {{ l.short or l.name }}">{{ icons.bag|safe }}Order</a>
    <a class="btn btn--sm btn--ghost" href="{{ u('/locations/' ~ l.slug ~ '/') }}" aria-label="Hours & info: Square Peg {{ l.short or l.name }}">Hours & info</a>
  </div>
</article>"""

T["page"] = """{% if not preview %}<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
{% endif %}{% include "head" %}{% if not preview %}
{{ analytics|safe }}
</head><body>{% endif %}
{% if not bare %}{% include "header" %}{% endif %}
<main id="main">{{ body|safe }}</main>
{% if not bare %}{% include "footer" %}{% endif %}
{% if not preview %}<script src="/site.js?v={{ jsv }}" defer></script>{% if pagejs %}
<script src="/{{ pagejs }}?v={{ pagejsv }}" defer></script>{% endif %}
</body></html>{% endif %}"""

# ---------- HOME
T["home"] = """
<section class="hero on-dark">
  {{ hero_picture('margherita-board', 'oven-fire', 'A wood-fired margherita pizza fresh from the Square Peg oven')|safe }}
  <div class="wrap">
    <h1><span class="eyebrow h1-eyebrow"><span>Italian restaurant &amp; wood-fired pizza · CT &amp; Delray Beach, FL</span></span>Pizza worth <em>remembering.</em></h1>
    <p class="lede">Hand-stretched dough, a screaming-hot oven, and ten Square Pegs across Connecticut and Delray Beach. Order in under a minute.</p>
    <div class="hero-meta"><span>Pickup & delivery</span><span>12″ gluten-free crust</span><span>Catering for any crowd</span></div>
    <form class="quick" onsubmit="return false" aria-label="Quick order">
      <div class="stack" style="gap:8px">
        <label for="quick-loc">Order from</label>
        <select class="select" id="quick-loc" name="location">
          <option value="">Choose your Square Peg…</option>
          {% for r in regions %}<optgroup label="{{ r }}">{% for l in locs if l.region == r %}<option value="{{ l.slug }}">{{ l.name }} · {{ l.city }}, {{ l.state }}</option>{% endfor %}</optgroup>{% endfor %}
        </select>
        <div class="quick-status" id="quick-status"><button class="geo-btn" id="geo-quick" type="button">Find the one closest to me</button></div>
      </div>
      <div class="quick-actions">
        <a class="btn" id="quick-order" href="{{ u('/locations/') }}" data-open-picker="order" data-track="order_click" data-src="hero-quick" rel="noopener">{{ icons.bag|safe }}<span>Start my order</span></a>
        <a class="btn btn--line" id="quick-call" href="{{ u('/locations/') }}">{{ icons.phone|safe }}Call</a>
        <a class="btn btn--line" id="quick-info" href="{{ u('/locations/') }}">Hours</a>
      </div>
    </form>
  </div>
</section>

{% for d in deals %}<div class="ribbon" data-season-from="{{ d.starts }}" data-season-to="{{ d.expires }}" hidden><div class="wrap">
  <strong>{{ d.headline }}</strong><span>{{ d.eyebrow }} · Mon–Fri dine-in · {{ d.expires_label }}</span>
  <a href="{{ u('/deals/') }}">See all deals →</a>
</div></div>{% endfor %}

<!-- Holiday gift card bonus. The build stamps today's state so the band is
     right with JavaScript off and before site.js runs; site.js re-checks on
     every load against Eastern time, and the nightly hours-sync rebuild keeps
     the stamped state fresh. It appears on November 1 and retires January 1
     with nobody touching it. -->
<aside class="gcb" aria-label="Holiday gift card bonus" data-season-from="{{ gcb.buy_from }}" data-season-to="{{ gcb.buy_to }}"{{ ' hidden' if today < gcb.buy_from or today > gcb.buy_to }}>
  {{ img('giftcard-blade', '', cls='bg')|safe }}
  <div class="wrap gcb-inner">
    <div class="gcb-copy">
      <span class="gcb-tag">November &amp; December · In store</span>
      <h2>The gift card is for them.<em>The $20 is for you.</em></h2>
      <p>Every $100 in Square Peg gift cards comes with a $20 voucher &mdash; yours to spend {{ gcb.use_label }}.</p>
      <a class="btn btn--flame btn--sm" href="{{ u('/gift-card-bonus/') }}" data-track="promo_click" data-src="home-giftcard">See how it works</a>
    </div>
    {{ img('giftcard-cards', 'A $100 Square Peg gift card with a free $20 voucher behind it', sizes='(min-width:760px) 360px, 300px', cls='gcb-cards')|safe }}
  </div>
</aside>

<aside class="gd-strip" aria-label="Game day specials" data-season-from="{{ gd.season_from }}" data-season-to="{{ gd.season_to }}"><div class="wrap">
  <div class="gd-strip-copy">
    <span class="gd-strip-tag">Game day</span>
    <p><strong>Football season tastes better here.</strong> <span>$4 Green Tea shots, $7 cocktails and $4 Miller Lite during every game.</span></p>
  </div>
  <a class="btn btn--sm" href="{{ u('/game-day/') }}" data-track="game_day_click" data-src="home-strip">See game day specials</a>
</div></aside>

{% macro ev_band(b, gate) -%}
<aside class="ev-band" aria-label="Catering, parties and private events"
       data-season-from="{{ ev.from }}" data-season-to="{{ ev.to }}"{{ gate|safe }}>
  {{ img(b.art, '', cls='bg')|safe }}
  <div class="wrap ev-inner">
    <div class="ev-copy">
      <span class="ev-tag">{{ b.tag }}</span>
      <h2>{{ b.head }}<em>{{ b.head_em }}</em></h2>
      <p>{{ b.blurb }}</p>
      <div class="btn-row">
        <a class="btn btn--flame btn--sm" href="{{ u('/catering/') }}" data-track="catering_click" data-src="home-events-band">Plan catering</a>
        <a class="btn btn--ghost btn--sm" href="{{ u('/private-events/') }}" data-track="events_click" data-src="home-events-band">Host an event</a>
      </div>
    </div>
    {{ img('catering-table', 'A table of wood-fired pizzas on stands, ready for a party', sizes='(min-width:760px) 360px, 300px', cls='ev-shot')|safe }}
  </div>
</aside>
{%- endmacro %}
<!-- Two bands, one slot: the holiday one is hidden outside its dates and the
     evergreen one is hidden inside them, so exactly one is ever on screen.
     Checked in the browser every load, which is why nothing here needs
     editing on 1 January. -->
{{ ev_band(ev.holiday, ' hidden') }}
{{ ev_band(ev.evergreen, ' data-season-invert') }}

<aside class="loyalty-strip" aria-label="Square Peg Rewards"><div class="wrap">
  <div class="loyalty-copy">
    <!-- The $5 leads, because it is the only part of this a stranger has a
         reason to care about. "Welcome reward" was the vaguer way of saying
         the same thing; new members get $5 off their first order. -->
    <span class="loyalty-mark" aria-hidden="true">$5</span>
    <div class="loyalty-words">
      <span class="loyalty-tag">Square Peg Rewards</span>
      <p><strong>$5 off your first order.</strong>
        <span>Joining is free. Points every visit, members-only deals, and the
          reward comes off when your loyalty is applied &mdash; no app to open at the counter.</span></p>
    </div>
  </div>
  <div class="loyalty-actions">
    <a class="btn btn--flame btn--sm" href="{{ site.app_link }}" rel="noopener" data-track="app_click" data-src="home-loyalty">Get the app</a>
    <a class="btn btn--ghost btn--sm" href="{{ site.loyalty_signup }}" rel="noopener" data-track="loyalty_signup_click" data-src="home-loyalty">Sign up online</a>
  </div>
</div></aside>

<section class="section">
  <div class="wrap">
    <div class="section-head section-head--split">
      <div class="stack" style="gap:14px"><span class="eyebrow">The ones people drive for</span><h2>Signature pies</h2></div>
      <a class="link-arrow" href="{{ site.menu_url }}" data-open-picker="menu">See the full menu →</a>
    </div>
    <div class="sigs">
      {% for n, d, p in sigs %}<article class="sig">
        <div class="sig-photo">{{ img(p, n ~ ' pizza from Square Peg Pizzeria', sizes='(min-width:900px) 22vw, 63vw')|safe }}<span class="sig-size">12″ · 18″</span></div>
        <div class="sig-body"><h3>{{ n }}</h3><p>{{ d }}</p><a class="btn btn--sm" href="{{ u('/locations/') }}" data-open-picker="order" aria-label="Order this: {{ n }}">Order this</a></div>
      </article>{% endfor %}
    </div>
  </div>
</section>

<section class="section section--paper">
  <div class="wrap two-col more-than">
    <figure class="feature-photo">{{ img('table-spread', 'Meatballs, wings, Caesar salad and drinks on a Square Peg table', sizes='(min-width:960px) 540px, 100vw')|safe }}</figure>
    <div class="stack">
      <span class="eyebrow">More than pizza</span>
      <h2>Pasta, parm &amp; Italian-American favorites</h2>
      <p class="lede">Square Peg is a full Italian-American restaurant, with beer, wine and cocktails at nearly every location. Bring the whole crew for dinner, lunch or a weeknight takeout run.</p>
      <div>{% for n, d in pasta_items[:4] %}<div class="item"><h3>{{ n }}</h3><p>{{ d }}</p></div>{% endfor %}</div>
      <div class="btn-row"><a class="btn" href="{{ u('/our-menu/') }}">See what’s on the menu</a><a class="btn btn--line" href="{{ site.menu_url }}" data-open-picker="menu">Live menu &amp; prices</a></div>
    </div>
  </div>
</section>

<section class="section">
  <div class="wrap craft">
    <div class="craft-photo">{{ img('dough', 'A ball of fresh Square Peg pizza dough', sizes='(min-width:900px) 50vw, 100vw')|safe }}
      <div class="stamp">Never<br>frozen<small>Dough made fresh</small></div></div>
    <div class="stack">
      <span class="eyebrow">How we make it</span>
      <h2>Water. Flour. Time. Fire.</h2>
      <p class="prose" style="font-size:18px">Every dough ball is made from scratch — in our commissary kitchen for the Connecticut Pegs, and in-house at Delray Beach — then stretched by hand before it hits the wood-fired oven. We roast, simmer and season with purpose, and it’s worth it for the head-tilt, the smile and the “wow” after the first bite.</p>
      <div class="facts">
        <div class="fact"><b>12″ / 18″</b><span>Small & large pies</span></div>
        <div class="fact"><b>GF</b><span>12″ gluten-free crust</span></div>
        <div class="fact"><b>0</b><span>Frozen dough balls. Ever.</span></div>
        <div class="fact"><b>10</b><span>Square Pegs in CT & FL</span></div>
      </div>
      <div class="btn-row" style="margin-top:8px"><a class="btn" href="{{ u('/locations/') }}" data-open-picker="order">{{ icons.bag|safe }}Order now</a><a class="btn btn--line" href="{{ u('/about/') }}">Our story</a></div>
    </div>
  </div>
</section>

<section class="section section--dark on-dark" id="locations">
  <div class="wrap">
    <div class="section-head section-head--split">
      <div class="stack" style="gap:14px"><span class="eyebrow">Find your Peg</span><h2>10 locations.<br>One oven temp: hot.</h2></div>
      <button class="btn btn--flame" id="geo-grid" type="button" onclick="document.getElementById('geo-quick')&&document.getElementById('geo-quick').click()">{{ icons.pin|safe }}Sort by closest</button>
    </div>
    <div class="loc-grid loc-grid--all" id="loc-grid">
      {% for r in regions %}{% for l in locs if l.region == r %}{% include "loc_card" %}{% endfor %}{% endfor %}
      <div class="loc-card loc-cta"><span class="eyebrow">Can’t decide?</span><h3>Let us pick the closest Peg.</h3><p>Share your location and we’ll sort all ten by distance, with live open/closed status.</p><div class="btn-row"><button class="btn btn--flame" type="button" onclick="document.getElementById('geo-quick')&&document.getElementById('geo-quick').click()">{{ icons.pin|safe }}Find my closest</button><a class="btn btn--ghost" href="{{ u('/catering/') }}">Catering from any Peg</a></div></div>
    </div>
  </div>
</section>

<section class="section section--paper ent-band">
  <div class="wrap">
    <div class="section-head section-head--split"><div class="stack" style="gap:14px"><span class="eyebrow">Trivia · Bingo · DJ nights</span><h2>More than dinner. It’s a night out.</h2></div><a class="link-arrow" href="{{ u('/entertainment/') }}">Full weekly lineup →</a></div>
    <div class="tonight" data-tonight><p class="note">Loading tonight’s lineup…</p></div>
  </div>
</section>

<section class="section">
  <div class="wrap">
    <div class="section-head"><span class="eyebrow">Catering, big groups & the food truck</span><h2>You host. We’ll make the pizza.</h2></div>
    <div class="tiles tiles--3">
      <a class="tile on-dark" href="{{ u('/catering/') }}">{{ img('catering-table', 'A table of wood-fired pizzas on stands, ready for a party', sizes='(min-width:900px) 30vw, 95vw')|safe }}
        <div class="tile-body"><span class="eyebrow">Catering</span><h3 style="font-size:clamp(34px,4vw,48px)">Enough pizza for everyone. We promise.</h3><p>Tell us your headcount and date, and we’ll make sure there’s enough wood-fired pizza for everyone, ready when you pick it up.</p><span class="btn">Plan my catering {{ icons.arrow|safe }}</span></div></a>
      <a class="tile on-dark" href="{{ u('/large-party-reservations/') }}">{{ img('friends-holiday', 'A group of friends celebrating over pizza', sizes='(min-width:1000px) 33vw, 100vw')|safe }}
        <div class="tile-body"><span class="eyebrow">Large parties</span><h3 style="font-size:clamp(34px,4vw,48px)">Bring the whole crew.</h3><p>Birthdays, team dinners and reunions. We’ll save the tables and plan the food so it lands together.</p><span class="btn">Reserve for a group {{ icons.arrow|safe }}</span></div></a>
      <a class="tile on-dark" href="{{ u('/food-truck/') }}">{{ img('food-truck', 'The Square Peg Pizzeria wood-fired food truck', sizes='(min-width:900px) 30vw, 95vw')|safe }}
        <div class="tile-body"><span class="eyebrow">Food truck</span><h3 style="font-size:clamp(34px,4vw,48px)">We bring the oven to you.</h3><p>A wood-fired oven on wheels for backyard parties, weddings, schools and corporate events.</p><span class="btn">Book the truck {{ icons.arrow|safe }}</span></div></a>
    </div>
  </div>
</section>

<section class="section section--paper">
  <div class="wrap band">
    <div class="band-media">{{ img('team-kids', 'A youth sports team celebrating their fundraiser night at Square Peg', sizes='(min-width:900px) 35vw, 95vw')|safe }}<div class="band-num"><div class="big-num" aria-hidden="true">20<sup>%</sup></div><p>of food sales, back to your cause</p></div></div>
    <div class="stack">
      <span class="eyebrow">Tuesday Night Fundraisers</span>
      <h2>Turn Tuesday into a fundraiser.</h2>
      <ol class="steps">
        <li><div><b>Pick a Tuesday</b><span>One organization per night, per location.</span></div></li>
        <li><div><b>Bring your supporters</b><span>They dine in or pick up from 4pm to close and mention your group.</span></div></li>
        <li><div><b>Earn 20% back</b><span>We total it up and donate 20% of qualifying food sales.</span></div></li>
      </ol>
      <div class="btn-row"><a class="btn" href="{{ u('/fundraisers/') }}#apply">Request a Tuesday</a><a class="btn btn--line" href="{{ u('/fundraisers/') }}">How it works</a></div>
    </div>
  </div>
</section>

<section class="section">
  <div class="wrap">
    <div class="section-head"><span class="eyebrow">From our guests</span><h2>The head-tilt. The smile. The “wow.”</h2></div>
    <div class="reviews"><div class="review-photo">{{ img('kid-slice', 'A happy kid eating a slice of Square Peg pizza', sizes='(min-width:900px) 25vw, 100vw')|safe }}</div>{% for q, n in reviews %}<figure class="review"><blockquote>{{ q }}</blockquote><figcaption>{{ n }}</figcaption></figure>{% endfor %}</div>
  </div>
</section>

<section class="section section--dark on-dark">
  <div class="wrap app">
    <div class="app-phone-wrap">{{ img('app-phone', 'The Square Peg Pizzeria app on a phone', sizes='340px', cls='app-phone')|safe }}</div>
    <div class="app-copy">
      <span class="eyebrow">Be nice. Earn more.</span>
      <h2>Your neighborhood’s best pizza, in your pocket.</h2>
      <ul class="perks">{% for p in perks %}<li>{{ p }}</li>{% endfor %}</ul>
      <div class="btn-row"><a class="btn btn--flame" href="{{ site.app_link }}" rel="noopener" data-track="app_click" data-src="home"{{ ext|safe }}>Download the app</a><a class="btn btn--ghost" href="{{ u('/deals/') }}">How points work</a></div>
    </div>
      <div class="ladder app-ladder">{% for p in points[:4] %}<div class="rung"><b>{{ p[0] }}<small>PTS</small></b><span>{{ p[1] }}</span></div>{% endfor %}</div>
  </div>
</section>
"""

# ---------- LOCATIONS INDEX
T["locations"] = """
<section class="page-head on-dark">
  <div class="wrap">
    <nav class="crumbs" aria-label="Breadcrumb"><a href="{{ u('/') }}">Home</a><span aria-hidden="true">/</span><span>Locations</span></nav>
    <span class="eyebrow">Connecticut + Delray Beach, FL</span>
    <h1>Square Peg Pizzeria locations</h1>
    <p class="lede">Ten Italian-American restaurants with wood-fired ovens, all making their dough fresh from scratch. Find the closest one, check if it’s open, and order in a tap.</p>
    <div class="btn-row"><button class="btn btn--flame" type="button" id="geo-quick">{{ icons.pin|safe }}Sort by closest to me</button><a class="btn btn--ghost" href="{{ u('/locations/') }}" data-open-picker="order">{{ icons.bag|safe }}Order now</a></div>
  </div>
</section>
<section class="section section--dark on-dark" style="padding-top:32px">
  <div class="wrap">
    <h2 class="sr-only">All 10 Square Peg Pizzeria locations</h2>
    <div class="loc-grid loc-grid--all" id="loc-grid">
      {% for r in regions %}{% for l in locs if l.region == r %}{% include "loc_card" %}{% endfor %}{% endfor %}
      <div class="loc-card loc-cta"><span class="eyebrow">Can’t decide?</span><h3>Let us pick the closest Peg.</h3><p>Share your location and we’ll sort all ten by distance, with live open/closed status.</p><div class="btn-row"><button class="btn btn--flame" type="button" onclick="document.getElementById('geo-quick').click()">{{ icons.pin|safe }}Find my closest</button><a class="btn btn--ghost" href="{{ u('/areas-we-serve/') }}">Look up your town</a></div></div>
    </div>
    <p class="note" style="margin-top:20px;color:#e6ddd6">Serving {{ town_count }} towns across Connecticut, Rhode Island and South Florida. <a href="{{ u('/areas-we-serve/') }}" style="color:#fff">See every town we serve →</a></p>
  </div>
</section>
"""

# ---------- MENU OVERVIEW
T["our_menu"] = """
<section class="page-head on-dark">
  {{ img('table-spread', 'Pasta, meatballs, wings and salads at Square Peg Pizzeria', eager=True, cls='bg')|safe }}
  <div class="wrap">
    <nav class="crumbs" aria-label="Breadcrumb"><a href="{{ u('/') }}">Home</a><span aria-hidden="true">/</span><span>Menu</span></nav>
    <span class="eyebrow">Italian-American kitchen · wood-fired oven</span>
    <h1>Our menu</h1>
    <p class="lede">Wood-fired pizza, pasta, chicken parm, Italian subs, salads, wings, desserts, and beer, wine and cocktails. Dough and sauce made from scratch: our commissary kitchen supplies the Connecticut Pegs, and Delray Beach makes its own in-house.</p>
    <div class="btn-row"><a class="btn btn--flame" href="{{ site.menu_url }}" data-open-picker="menu">{{ icons.bag|safe }}Live menu &amp; prices for your Peg</a><a class="btn btn--ghost" href="{{ u('/catering/') }}">Catering menu</a></div>
  </div>
</section>
<section class="section section--paper">
  <div class="wrap">
    <div class="section-head"><span class="eyebrow">The pizza</span><h2>Wood-fired, three ways</h2></div>
    <div class="menu-styles">{% for n, d in menu.pizza_styles %}<div class="item"><h3>{{ n }}</h3><p>{{ d }}</p></div>{% endfor %}</div>
    <div class="menu-sigs">{% for n, d, p in sigs %}<div class="item"><h3>{{ n }}</h3><p>{{ d }}</p></div>{% endfor %}</div>
  </div>
</section>
{% for title, key, items in menu.sections %}<section class="section{% if loop.index is even %} section--paper{% endif %}" id="{{ key }}">
  <div class="wrap two-col">
    <div class="stack"><span class="eyebrow">{{ {'pasta': 'Italian classics', 'sandwiches': 'From the deli side', 'starters': 'For the table', 'salads': 'Fresh & crisp', 'kids': 'For the little ones', 'drinks': 'From the bar', 'desserts': 'Save room'}[key] }}</span><h2>{{ title }}</h2>
      {% if key == 'pasta' %}<p>Hearty Italian-American pasta dishes, finished to order. Most locations carry all six; a few carry a shorter list.</p>{% endif %}
      {% if key == 'drinks' %}<p>{{ menu.drinks_note }} Ask your server about seasonal cocktails and what’s on draft.</p>{% endif %}
      {% if key == 'kids' %}<p>Every Square Peg has a kids’ menu, plus room for big family tables. <a href="{{ u('/large-party-reservations/') }}">Reserve for a large party →</a></p>{% endif %}
    </div>
    <div>{% for n, d in items %}<div class="item"><h3>{{ n }}</h3><p>{{ d }}</p></div>{% endfor %}</div>
  </div>
</section>{% endfor %}
<section class="section section--dark on-dark">
  <div class="wrap">
    <div class="section-head"><span class="eyebrow">Only at certain locations</span><h2>Location specials</h2></div>
    <div class="menu-styles">{% for l in locs if l.menu_extra %}<div class="item"><h3><a href="{{ u('/locations/' ~ l.slug ~ '/') }}">{{ l.short or l.name }}</a></h3><p>{{ l.menu_extra|join('. ') }}.</p></div>{% endfor %}</div>
    <p class="note" style="margin-top:20px;color:#e6ddd6">{{ menu.note }}</p>
    <div class="btn-row" style="margin-top:18px"><a class="btn btn--flame" href="{{ site.menu_url }}" data-open-picker="menu">{{ icons.bag|safe }}Open my Peg’s menu</a><a class="btn btn--ghost" href="{{ u('/locations/') }}">Find a location</a></div>
  </div>
</section>
"""

# ---------- TOWNS WE SERVE
T["areas"] = """
<section class="page-head on-dark">
  <div class="wrap">
    <nav class="crumbs" aria-label="Breadcrumb"><a href="{{ u('/') }}">Home</a><span aria-hidden="true">/</span><a href="{{ u('/locations/') }}">Locations</a><span aria-hidden="true">/</span><span>Towns we serve</span></nav>
    <span class="eyebrow">Within 15 miles of a Square Peg</span>
    <h1>Towns we serve</h1>
    <p class="lede">{{ town_count }} towns in Connecticut, Rhode Island and South Florida are a short drive from one of our 10 Italian restaurants and wood-fired pizza kitchens. Find your town to see your closest Square Peg, then order ahead for pickup or check delivery at checkout.</p>
    <div class="town-search"><label for="town-filter" class="sr-only">Find your town</label><input id="town-filter" type="search" placeholder="Type your town, e.g. Manchester" autocomplete="address-level2"><button class="btn btn--flame" type="button" id="geo-quick">{{ icons.pin|safe }}Use my location</button></div>
  </div>
</section>
<section class="section section--paper">
  <div class="wrap">
    <p class="town-geo" id="town-geo" hidden></p>
    <p class="note town-empty" id="town-empty" hidden>No match. Try a nearby town, or <a href="{{ u('/locations/') }}">see all 10 locations</a>.</p>
    {% for state, rows in towns %}<div class="town-group">
      <h2>{{ state }}</h2>
      <ul class="town-list">{% for name, st, hits in rows %}<li data-town="{{ name|lower }}">
        <b>{{ name }}</b>
        <span>Closest: <a href="{{ u('/locations/' ~ hits[0][0].slug ~ '/') }}">Square Peg {{ hits[0][0].short or hits[0][0].name }}</a> · {{ 'in town' if hits[0][1] == 0 else band(hits[0][1])|lower }}</span>
        {% if hits|length > 1 %}<span class="also">Also near: {% for h in hits[1:3] %}<a href="{{ u('/locations/' ~ h[0].slug ~ '/') }}">{{ h[0].short or h[0].name }}</a>{% if not loop.last %}, {% endif %}{% endfor %}</span>{% endif %}
      </li>{% endfor %}</ul>
    </div>{% endfor %}
    <p class="note" style="margin-top:24px">Distances are straight-line from each restaurant, grouped as under 5, 5–10 and 10–15 miles.</p>
  </div>
</section>
<section class="section">
  <div class="wrap two-col">
    <div class="stack"><span class="eyebrow">Having a party?</span><h2>Catering &amp; the food truck</h2><p>Pick up a catering order from any Square Peg, or book our wood-fired food truck for backyard parties, weddings, schools and corporate events.</p>
      <div class="btn-row"><a class="btn" href="{{ u('/catering/') }}">Catering</a><a class="btn btn--line" href="{{ u('/food-truck/') }}">Food truck</a></div></div>
    <div class="stack"><span class="eyebrow">For your school or team</span><h2>Tuesday fundraisers</h2><p>Groups from all of these towns can earn 20% of food sales with a Tuesday Night Fundraiser at their closest Square Peg.</p>
      <div class="btn-row"><a class="btn" href="{{ u('/fundraisers/') }}">Request a Tuesday</a></div></div>
  </div>
</section>
"""

# ---------- LOCATION PAGE
T["location"] = """
<section class="page-head on-dark">
  {{ img(l.photo, 'Pizza at Square Peg Pizzeria ' ~ l.city, eager=True, cls='bg')|safe }}
  <div class="wrap loc-top">
    <nav class="crumbs" aria-label="Breadcrumb"><a href="{{ u('/') }}">Home</a><span aria-hidden="true">/</span><a href="{{ u('/locations/') }}">Locations</a><span aria-hidden="true">/</span><span>{{ l.name }}</span></nav>
    <span class="eyebrow">{{ l.tag }}</span>
    <h1>Square Peg Pizzeria {{ l.name }}<span class="h1-sub">Italian restaurant &amp; {% if lm.wood %}wood-fired {% endif %}pizza in {{ l.city }}, {{ l.state }}</span></h1>
    <p class="lede">{% if lm.wood %}Wood-fired pizza{% else %}Pizza{% endif %}, {{ lm.words[0] }}, {{ lm.words[1] }}, wings and more at {{ l.street }} in {{ l.city }}, {{ l.state }}. Dine in with family and friends, or order online for pickup or delivery.</p>
    <div class="loc-badges"><span class="status" data-status="{{ l.slug }}">{{ l.summary[0] }}</span>{% if l.get('husky_bucks') %}<span class="hb-badge">Husky Bucks accepted</span>{% endif %}</div>
    <div class="loc-actions">
      <a class="btn" href="{{ order(l) }}" data-pick="{{ l.slug }}" data-track="order_click" data-src="loc-hero" rel="noopener">{{ icons.bag|safe }}Order {{ l.short or l.name }} online</a>
      <a class="btn btn--ghost" href="tel:{{ tel(l.phone) }}" data-pick="{{ l.slug }}" data-track="call_click" data-loc="{{ l.slug }}">{{ icons.phone|safe }}<span class="narrow-only">Call</span><span class="wide-only">{{ l.phone }}</span></a>
      <a class="btn btn--ghost" href="{{ maps(l) }}" rel="noopener" data-track="directions_click" data-loc="{{ l.slug }}"{{ ext|safe }}>{{ icons.pin|safe }}Directions</a>
    </div>
  </div>
</section>

{% if l.get('bar', True) %}<aside class="hh-bar" aria-label="Happy hour at Square Peg {{ l.short or l.name }}"><div class="wrap">
  <span class="hh-tag">Happy hour</span>
  <p>{% for days, time in hh_when %}<b>{{ days }}, {{ time }}</b>{% if not loop.last %} &middot; {% endif %}{% endfor %}
  {% if hh %}<a href="#happy-hour">See the menu &rarr;</a>{% else %}<span>at the bar in {{ l.city }}. Ask your bartender what’s running.</span>{% endif %}</p>
</div></aside>{% endif %}
{% if l.sunday_ticket %}<section class="st-strip" aria-label="NFL Sunday Ticket at Square Peg {{ l.short or l.name }}" data-season-from="{{ gd.season_from }}" data-season-to="{{ gd.season_to }}" hidden>
  <div class="wrap">
    <figure class="st-strip-art">{{ img('sunday-ticket', 'NFL Sunday Ticket for Business from EverPass', sizes='180px')|safe }}</figure>
    <div class="st-strip-copy">
      <span class="eyebrow">Sundays here</span>
      <h2>NFL Sunday Ticket in {{ l.city }}</h2>
      <p>Every live out-of-market Sunday afternoon game is on our screens. Watch your team in {{ l.city }} even when the local channels aren’t carrying it — with a pie and a cold one in front of you.</p>
      <a class="link-arrow" href="{{ u('/game-day/') }}">Game day specials &amp; pizzas →</a>
    </div>
  </div>
</section>{% endif %}
{% for e in events %}<section class="section section--paper loc-event-wrap" aria-label="{{ e.title }} at Square Peg {{ l.short or l.name }}" data-season-from="{{ e.announce }}" data-season-to="{{ e.date }}" hidden>
  <div class="wrap">
    <article class="loc-event">
      <div class="loc-event-when">
        <span class="mo">{{ e.mon }}</span><b>{{ e.day }}</b><span class="dow">{{ e.weekday }}</span>
      </div>
      <div class="loc-event-body">
        <span class="eyebrow">{{ e.kicker or ('Ticketed event' if e.url else 'Event') }} · {{ l.city }}</span>
        <h2>{{ e.title }}</h2>
        <p>{{ e.blurb }}</p>
        <ul class="loc-event-meta">{% for m in e.meta %}<li>{{ m }}</li>{% endfor %}</ul>
        {% if e.host %}<p class="note">{{ e.host }}</p>{% endif %}
      </div>
      <div class="loc-event-cta">
        {% if e.url %}<a class="btn" href="{{ e.url }}" rel="noopener"{{ ext|safe }} data-track="event_ticket_click" data-src="{{ l.slug }}">{{ e.cta or 'Get tickets' }}</a>{% endif %}
        <span class="note">{{ e.long_date }} · {{ e.venue or ('Square Peg ' ~ (l.short or l.name)) }}</span>
      </div>
    </article>
  </div>
</section>{% endfor %}
{% if l.slug == hc.slug %}<section class="section section--paper hb-promo-wrap" aria-label="Husky Bucks gift card draw at Square Peg {{ l.short or l.name }}" data-season-from="{{ hc.starts }}" data-season-to="{{ hc.ends }}"{{ ' hidden' if today < hc.starts or today > hc.ends }}>
  <div class="wrap">
    <article class="hb-promo">
      <div class="hb-promo-art">
        {{ img('husky-bucks', 'UConn One Card Husky Bucks accepted here', sizes='150px', cls='hb-promo-badge')|safe }}
        {{ img('gift-card-25', 'A $25 Square Peg Pizzeria gift card', sizes='(min-width:760px) 260px, 200px', cls='hb-promo-card')|safe }}
      </div>
      <div class="hb-promo-body">
        <span class="eyebrow">{{ hc.window }} &middot; {{ l.city }}</span>
        <h2>Pay with Husky Bucks, win a gift card</h2>
        <p>Come in between {{ hc.window_long }} and pay with your Husky Bucks, and you&rsquo;re entered to win one of <b>two $25 Square Peg gift cards</b>. Dine in, take out, any order &mdash; paying with the card is the entry.</p>
        <ul class="loc-event-meta">
          <li>Two winners</li>
          <li>$25 each</li>
          <li>No form to fill in</li>
          <li>Every order is an entry</li>
        </ul>
        <p class="note">Two winners drawn after {{ hc.ends_long }} and announced on our Instagram and Facebook &mdash; nothing is collected at the register, so follow along there. Run by Square Peg Pizzeria; not sponsored, endorsed or administered by the University of Connecticut.</p>
      </div>
    </article>
  </div>
</section>{% endif %}
{% if ent.get(l.slug) or ent_dates %}<section class="ent-strip on-dark" aria-label="Entertainment at Square Peg {{ l.short or l.name }}">
  <div class="wrap">
    <div class="ent-strip-head"><span class="eyebrow">{% if ent.get(l.slug) %}Weekly entertainment{% else %}What's on{% endif %}</span><a href="{{ u('/entertainment/') }}">All locations →</a></div>
    {% if ent.get(l.slug) %}<div class="ent-cards">{% for d, e, t, fr in ent[l.slug] %}<div class="ent-card-sm" data-ent-day="{{ d }}"{% if fr %} data-ent-from="{{ fr }}"{% endif %}><span class="d">{{ day_names[d] }}</span><b>{{ e }}</b><span>{{ t }}{% if fr %} <i class="ent-soon">from {{ ent_from(fr) }}</i>{% endif %}</span></div>{% endfor %}</div>{% endif %}
    {% if ent_dates %}<div class="ent-dated" data-season-from="2000-01-01" data-season-to="{{ ent_dates[-1][0] }}" hidden>
      <span class="ent-dated-label">One night only</span>
      <div class="ent-cards">{% for iso, what, when, label in ent_dates %}<div class="ent-card-sm is-dated" data-season-from="2000-01-01" data-season-to="{{ iso }}" hidden><span class="d">{{ label }}</span><b>{{ what }}</b><span>{{ when }}</span></div>{% endfor %}</div>
    </div>{% endif %}
  </div>
</section>{% endif %}
{% if l.slug in gdeal_slugs %}__GAME_DEAL_BAND__{% endif %}
{% if hh %}<section class="section hh" id="happy-hour" aria-label="Happy hour menu at Square Peg {{ l.short or l.name }}">
  <div class="wrap">
    {% if hh.starts %}<p class="hh-soon" data-season-to="{{ hh.starts_eve }}" hidden><b>Starts {{ hh.starts_long }}</b> &mdash; our new happy hour menu in {{ l.city }}.</p>{% endif %}
    <div class="section-head">
      <span class="eyebrow">Happy hour</span>
      <h2>{{ hh.tagline }}</h2>
    </div>

    <div class="hh-when">
      {% for days, time in hh.hours %}<div class="hh-when-row"><span>{{ days }}</span><b>{{ time }}</b></div>{% endfor %}
      <p class="hh-note">{{ hh.note }}</p>
    </div>

    {% if hh.local %}<p class="hh-local"><span>Local on tap</span> {{ hh.local|join(' &middot; ')|safe }}</p>{% endif %}

    <div class="hh-cols">
      <div class="hh-col">
        <h3 class="hh-side">Drinks</h3>
        {% for head, blurb, items in hh.drinks %}{{ hh_group(head, blurb, items)|safe }}{% endfor %}
      </div>
      <div class="hh-col">
        <h3 class="hh-side">Bites</h3>
        {% for head, blurb, items in hh.food %}{{ hh_group(head, blurb, items)|safe }}{% endfor %}
      </div>
    </div>

    <p class="hh-foot">Happy hour pricing is dine-in only at Square Peg {{ l.short or l.name }}, {{ l.street }}. Prices and selection can change &mdash; ask your bartender what&rsquo;s pouring.</p>
  </div>
</section>{% endif %}
<section class="section section--paper">
  <div class="wrap info">
    <div class="info-card">
      <h2>Hours</h2>
      <table class="hours"><caption class="sr-only">Opening hours for Square Peg Pizzeria {{ l.name }}</caption>
        <tbody>{% for d, name, v, kit in rows %}<tr data-day="{{ d }}"><th scope="row">{{ name }}</th><td>{{ v }}{% if kit %}<span class="kitchen-note">{{ kit }}</span>{% endif %}</td></tr>{% endfor %}</tbody></table>
      {% if specials %}<div class="special-hours" role="note"><h3>Holiday &amp; special hours</h3><ul>{% for iso, label, v in specials %}<li data-date="{{ iso }}"><span>{{ label }}</span><b>{{ v }}</b></li>{% endfor %}</ul></div>{% endif %}
      {% if l.get('bar', True) %}<p class="hours-flag" data-season-from="{{ gd.season_from }}" data-season-to="{{ gd.season_to }}" hidden><b>Hours extended during football games.</b> We stay open while the game is on.</p>{% endif %}
      <p class="note">{% if l.hours_note %}{{ l.hours_note }} {% endif %}{% if l.hours_source == 'google' %}Hours update daily from our Google listing, including holidays.{% else %}Holiday hours may vary.{% endif %} Online ordering shows live availability.</p>
    </div>
    <div class="map">
      <div class="map-fallback"><span class="pin" aria-hidden="true"><span></span></span><b>{{ l.street }}, {{ l.city }}, {{ l.state }}</b><a class="btn btn--sm btn--ghost" href="{{ maps(l) }}" rel="noopener"{{ ext|safe }}>Open in Google Maps</a></div>
      <iframe src="{{ embed(l) }}" title="Map of Square Peg Pizzeria {{ l.name }}, {{ l.street }}, {{ l.city }}" loading="lazy" referrerpolicy="no-referrer-when-downgrade" allowfullscreen></iframe>
    </div>
    <div class="info-card">
      <h2>Find us</h2>
      <address>Square Peg Pizzeria {{ l.name }}<br>{{ l.street }}<br>{{ l.city }}, {{ l.state }} {{ l.zip }}</address>
      <a class="link-arrow" href="tel:{{ tel(l.phone) }}" style="justify-self:start">{{ l.phone }}</a>

      <div class="btn-row"><a class="btn btn--sm btn--line" href="{{ maps(l) }}" rel="noopener"{{ ext|safe }}>Get directions</a><a class="btn btn--sm btn--dark" href="{{ u('/catering/') }}?location={{ l.slug }}">Catering from {{ l.short or l.name }}</a><a class="btn btn--sm btn--dark" href="{{ u('/large-party-reservations/') }}?location={{ l.slug }}">Large party here</a></div>
    </div>
  </div>
  <div class="wrap">
    <aside class="review-cta">
      <div>
        <span class="eyebrow">Been in lately?</span>
        <p><strong>Tell people how we did.</strong> <span>A minute of your time helps neighbors find {{ l.short or l.name }} — good or bad, we read every one.</span></p>
      </div>
      <a class="btn btn--sm" href="{{ review(l) }}" rel="noopener"{{ ext|safe }} data-track="review_click" data-src="{{ l.slug }}">Leave a review</a>
    </aside>
  </div>
</section>

<section class="section">
  <div class="wrap two-col">
    <div class="stack local">
      <span class="eyebrow">About this Peg</span>
      <h2>Italian food &amp; {% if lm.wood %}wood-fired {% endif %}pizza in {{ l.city }}</h2>
      <p>{{ l.blurb }}</p>
      {% if l.get('husky_bucks') %}<div class="hb-row">
        {{ img('husky-bucks', 'UConn One Card Husky Bucks accepted here', sizes='150px')|safe }}
        <p><b>We take Husky Bucks.</b> Dine in or order ahead for pickup and pay with your UConn One Card, same as cash.</p>
      </div>{% endif %}
      {% if local_page %}<p class="local-link"><a class="link-arrow" href="{{ u('/' ~ local_page.slug ~ '/') }}">{{ local_page.h1 }}</a> &mdash; what&rsquo;s here for you if that&rsquo;s where you&rsquo;re coming from.</p>{% endif %}
      <p>Every pie starts with dough made fresh from scratch and never frozen. Choose a red or white {% if lm.detroit %}Neo-Neapolitan round or a crispy-edged Detroit-style pie{% else %}signature pie{% endif %}, build your own, or go gluten-free with our 12″ crust. Vegan cheese is available on any pizza.</p>
      <p>Not in a pizza mood? The kitchen turns out Italian-American comfort food too: {{ join_and(lm.words + lm.rest) }}.{% if lm.bar %} Pair it with a cocktail, a glass of wine or a cold beer.{% endif %}{% if lm.extra %} Also here: {{ lm.extra|join('; ')|lower }}.{% endif %}</p>
      <div><p class="note" style="font-weight:700;margin-bottom:6px">Close to</p><div class="chips">{% for n in l.nearby %}<span class="chip">{{ n }}</span>{% endfor %}</div></div>
    </div>
    <div class="stack">
      <span class="eyebrow">On the menu here</span>
      <div>
        {% for n, d, p in sigs[:2] %}<div class="item"><h3>{{ n }} pizza</h3><p>{{ d }}</p></div>{% endfor %}
        {% for n, d in pasta_items if n in lm.pastas %}{% if loop.index <= 3 %}<div class="item"><h3>{{ n }}</h3><p>{{ d }}</p></div>{% endif %}{% endfor %}
        <div class="item"><h3>{{ lm.parm[:1]|upper }}{{ lm.parm[1:] }}</h3><p>House-made pork meatballs{% if 'chicken' in lm.parm %} or crispy chicken{% endif %}, marinara and mozzarella on toasted bread.</p></div>
      </div>
      <a class="link-arrow" href="{{ u('/our-menu/') }}" style="justify-self:start">Pasta, parm, salads &amp; more →</a>
      <div class="btn-row"><a class="btn" href="{{ order(l) }}" data-pick="{{ l.slug }}" data-track="order_click" data-src="loc-menu" rel="noopener">{{ icons.bag|safe }}See live menu & order</a><a class="btn btn--line" href="tel:{{ tel(l.phone) }}" data-track="call_click" data-loc="{{ l.slug }}">{{ icons.phone|safe }}Call in an order</a></div>
    </div>
  </div>
</section>

{% if l.areas %}<section class="section section--paper" id="towns" aria-labelledby="towns-h">
  <div class="wrap">
    <div class="section-head"><span class="eyebrow">Towns we serve</span><h2 id="towns-h">Pizza, pasta &amp; Italian food near {{ l.nearby[:3]|join(', ') }} &amp; {{ l.areas|length - 3 }}+ more towns</h2>
      <p class="lede">Square Peg {{ l.short or l.name }} is a quick drive from these towns{% if l.state == 'CT' %} around {{ l.city }}{% endif %}. Order ahead for pickup, check delivery at checkout, or book catering and the food truck for your event.</p></div>
    <div class="area-bands">{% for label, rows in l.area_bands %}<div class="area-band"><h3>{{ label }}</h3><ul class="area-list">{% for r in rows %}<li>{{ r.name }}{% if r.state != l.state %}, {{ r.state }}{% endif %}</li>{% endfor %}</ul></div>{% endfor %}</div>
    <p class="note" style="margin-top:18px">Straight-line distance from {{ l.street }}, {{ l.city }}. <a href="{{ u('/areas-we-serve/') }}">Find the closest Square Peg to any town →</a></p>
  </div>
</section>{% endif %}

<section class="section">
  <div class="wrap">
    <div class="tiles">
      <a class="tile on-dark" href="{{ u('/fundraisers/') }}" style="min-height:360px">{{ img('team-kids', 'A youth team at a Square Peg Tuesday fundraiser', sizes='(min-width:900px) 50vw, 100vw')|safe }}
        <div class="tile-body"><span class="eyebrow">Tuesday fundraisers</span><h3 style="font-size:40px">20% back to your cause</h3><p>Book a Tuesday night at {{ l.short or l.name }} for your school, team or nonprofit.</p><span class="btn">Request a Tuesday {{ icons.arrow|safe }}</span></div></a>
      {% for d in deals %}<a class="tile on-dark" href="{{ u('/deals/') }}" style="min-height:360px" data-season-from="{{ d.starts }}" data-season-to="{{ d.expires }}" hidden>{{ img('pizza-boxes', 'Stacked Square Peg pizza boxes', sizes='(min-width:900px) 50vw, 100vw')|safe }}
        <div class="tile-body"><span class="eyebrow">{{ d.eyebrow }}</span><h3 style="font-size:40px">{{ d.headline }}</h3><p>Join free in the Square Peg app and start earning points on every visit.</p><span class="btn">See deals {{ icons.arrow|safe }}</span></div></a>{% endfor %}
    </div>
  </div>
</section>

<section class="section">
  <div class="wrap">
    <div class="section-head"><span class="eyebrow">Good to know</span><h2>{{ l.name }} FAQ</h2></div>
    <div class="faq">{% for q, a in faqs %}<details><summary>{{ q }}</summary><p>{{ a }}</p></details>{% endfor %}</div>
  </div>
</section>

{% if partners %}
<section class="section">
  <div class="wrap">
    <div class="section-head"><span class="eyebrow">In the neighborhood</span><h2>Our {{ l.city }} partners</h2></div>
    <div class="pt-strip">{% for p in partners %}
      <a class="pt-logo" href="{{ p.url }}" rel="noopener"{{ ext|safe }} data-track="partner_click" data-src="{{ l.slug }}" aria-label="{{ p.name }} — opens their website">
        {% if has_img(p.logo) %}{{ img(p.logo, p.name, sizes='220px')|safe }}{% else %}<span class="pt-wordmark">{{ p.name }}</span>{% endif %}
      </a>{% endfor %}
    </div>
    <p class="btn-row"><a class="btn btn--sm btn--line" href="{{ u('/partners/') }}">{{ icons.arrow|safe }}All our local partners</a></p>
  </div>
</section>
{% endif %}

<section class="section section--dark on-dark">
  <div class="wrap">
    <div class="section-head"><span class="eyebrow">Also nearby</span><h2>Other Square Pegs close to {{ l.city }}</h2></div>
    <div class="loc-grid">{% for l in near %}{% include "loc_card" %}{% endfor %}</div>
  </div>
</section>
"""

# ---------- CATERING
T["form_catering"] = """{% set fname = form_name|default('catering') %}<form class="form" name="{{ fname }}" method="POST" action="{{ u('/thanks/') }}" data-netlify="true" netlify-honeypot="company_website" id="{{ fid }}-form">
  <input type="hidden" name="form-name" value="{{ fname }}">
  <p class="sr-only"><label>Leave blank <input name="company_website"></label></p>
  <h2>{{ form_title }}</h2>
  <div class="field-row field-row--pair">
    <div class="field"><label for="{{ fid }}-first">First name</label><input id="{{ fid }}-first" name="first_name" autocomplete="given-name" required></div>
    <div class="field"><label for="{{ fid }}-last">Last name</label><input id="{{ fid }}-last" name="last_name" autocomplete="family-name" required></div>
  </div>
  <div class="field-row">
    <div class="field"><label for="{{ fid }}-email">Email</label><input id="{{ fid }}-email" type="email" name="email" autocomplete="email" required></div>
    <div class="field"><label for="{{ fid }}-phone">Phone</label><input id="{{ fid }}-phone" type="tel" name="phone" autocomplete="tel" required></div>
  </div>
  <div class="field-row">
    <div class="field"><label for="{{ fid }}-type">Event type</label><select id="{{ fid }}-type" name="event_type">{% for o in event_types %}<option{% if o == default_type %} selected{% endif %}>{{ o }}</option>{% endfor %}</select></div>
    <div class="field"><label for="{{ fid }}-loc">Closest location</label><select id="{{ fid }}-loc" name="location" required><option value="">Choose…</option>{% for l in locs %}<option value="{{ l.name }}">{{ l.name }}</option>{% endfor %}</select></div>
  </div>
  <div class="field-row">
    <div class="field"><label for="{{ fid }}-date">Date & time</label><input id="{{ fid }}-date" type="datetime-local" name="event_datetime" required></div>
    <div class="field"><label for="{{ fid }}-count">Number of guests</label><input id="{{ fid }}-count" type="number" min="1" name="guests" inputmode="numeric" required></div>
  </div>
  <div class="field"><label for="{{ fid }}-notes">Anything else?</label><textarea id="{{ fid }}-notes" name="notes" placeholder="Venue, dietary needs (gluten-free, vegan), budget…"></textarea></div>
  <button class="btn btn--block" type="submit" data-track="lead_submit" data-src="{{ fid }}">{{ submit }}</button>
  <small>We reply within one business day. Prefer to talk? Call the location closest to your event.</small>
</form>"""

T["booking_form"] = """{% set e = embeds.get(embed_key) %}{% if e %}<div class="form-embed" id="{{ fid }}-booking" style="--h-m:{{ e.mobile }}px;--h-d:{{ e.desktop }}px;--crop:{{ e.crop }}px">
  {% if pick %}<p class="embed-pick">Under <b>&ldquo;Where would you prefer your order?&rdquo;</b> choose <b>{{ pick }}</b>.</p>{% endif %}
  <div class="embed-frame"><iframe data-src="{{ e.src }}?embed=1" title="{{ e.title }}" loading="lazy" allow="clipboard-write"></iframe>
    <noscript><iframe src="{{ e.src }}?embed=1" title="{{ e.title }}" allow="clipboard-write"></iframe></noscript></div>
  <p class="embed-help">Trouble with the form? <a href="{{ e.src }}" rel="noopener" target="_blank">Open it in a new tab</a>, or call <a href="{{ u('/locations/') }}">any location</a>.</p>
</div>{% else %}{% include "form_catering" %}{% endif %}"""


# ---------------------------------------------------------------------------
# Friendsgiving. The whole page is gated: live from `starts`, gone after
# `ends`, with the free-fried-dough band closing earlier than the rest. Every
# state is stamped at build time and re-checked in the browser, so the page
# turns itself over at midnight Eastern with nobody pushing anything.
#
# No "wood-fired" anywhere -- this goes to all ten and Bolton has no wood oven.
# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# Veterans Day. Live until the 11th, gone the morning after. The thank-you
# outlives the offer: the page stays and says thank you rather than 404ing,
# because the link will be in a text and on a TV by then.
#
# Thank-you first, offer second, in that order on the page. Reversing them
# turns a day about service into a day about a coupon.
# ---------------------------------------------------------------------------

# The Golden Pie page. Deliberately NOT the house section rhythm -- this is a
# hunt, and a page that looks like the catering page would make it feel like
# paperwork.
#
# Nothing here states how often a card is placed. Brian's call, and the right
# one: a published cadence is a promise the stores would be held to on the week
# somebody forgets, and "you might find one" costs nothing to keep. Gold ground, a ticket drawn in CSS rather than shipped as an
# image, oversized numerals, and a marquee that is the only moving thing on
# the site. The rules live at the bottom because the card's QR is labelled
# THE RULES and lands here.
T["golden_pie"] = """
<section class="gp-hero">
  <div class="wrap">
    <span class="gp-kicker">Hidden in plain sight</span>
    <h1>The Golden&nbsp;Pie</h1>
    <p class="gp-lede">Next time you are in a Square Peg, keep your eyes open. There
      are gold cards hidden in our dining rooms. Find one and your next small cheese
      pizza is on us.</p>
    <div class="gp-ticket" aria-label="The Golden Pie card">
      <span class="gp-t-top">&#9733; THE GOLDEN PIE &#9733;</span>
      <b>YOU FOUND IT.</b>
      <span class="gp-t-bar">GOOD FOR ONE SMALL CHEESE PIZZA</span>
      <span class="gp-t-foot">Bring it back on your next visit. On us.</span>
    </div>
  </div>
</section>

<div class="gp-marquee" aria-hidden="true"><div class="gp-track">
  {% for i in range(8) %}<span>FIND IT</span><i>&#9733;</i><span>EAT FREE</span><i>&#9733;</i>{% endfor %}
</div></div>

<section class="section gp-how">
  <div class="wrap">
    <div class="gp-steps">
      <article><em>1</em><h2>We hide one</h2>
        <p>A gold card goes somewhere in the dining room. Not the kitchen, not behind
          the counter. Somewhere you could actually find it.</p></article>
      <article><em>2</em><h2>You find it</h2>
        <p>No digging through other people&rsquo;s tables, and no asking our team for
          hints &mdash; they are under strict instructions to be useless about this.</p></article>
      <article><em>3</em><h2>You eat free</h2>
        <p>Hand the card over on your next visit. One small cheese pizza, on the house,
          at any of our ten Square Pegs.</p></article>
    </div>
    <p class="gp-nudge">Found one? <b>Keep it.</b> It is only good on a future visit.</p>
  </div>
</section>

<section class="section gp-rules" id="rules">
  <div class="wrap">
    <div class="gp-rulecard">
      <span class="eyebrow">The rules</span>
      <h2>Short, as ever.</h2>
      <ul>
        <li>One per customer.</li>
        <li>Good for one 12-inch small cheese pizza on a future visit. No substitutions.</li>
        <li>Hand over the physical card. Photocopies and photos of it do not count.</li>
        <li>Not valid with any other offer, discount or loyalty reward.</li>
        <li>No cash value. Not transferable. Not for resale.</li>
        <li><b>No purchase necessary</b> to find a card or to claim it.</li>
        <li>Good at any Square Peg Pizzeria. Use by the date printed on the card.</li>
        <li>Employees and their immediate family are not eligible.</li>
        <li>We may end the promotion at any time.</li>
      </ul>
      <p class="btn-row"><a class="btn" href="{{ u('/locations/') }}">Find your Square Peg</a></p>
    </div>
  </div>
</section>
"""

T["pjday"] = """
<div data-season-from="{{ pj.starts }}" data-season-to="{{ pj.ends }}"{{ ' hidden' if today < pj.starts or today > pj.ends }}>

<section class="page-head on-dark">
  {{ img('friends-holiday', 'A full table at Square Peg Pizzeria', cls='bg', eager=True)|safe }}
  <div class="wrap">
    <nav class="crumbs" aria-label="Breadcrumb"><a href="{{ u('/') }}">Home</a><span aria-hidden="true">/</span><span>PJ Day</span></nav>
    <span class="eyebrow">{{ pj.long }} &middot; nine Connecticut restaurants</span>
    <h1>Wear your pajamas<br>to dinner</h1>
    <p class="lede">It is PJ Day for the Kids. Our staff will be working in theirs, and we would like you to turn up in yours. If you want to give, the code is up on our screens all day and it goes straight to {{ pj.charity }} {{ pj.fund }}.</p>
    <div class="btn-row">
      <a class="btn" href="{{ pj.donate }}" rel="noopener"{{ ext|safe }} data-track="pjday_donate" data-src="hero">Donate to CT Children’s</a>
      <a class="btn btn--ghost" href="{{ u('/locations/') }}">{{ icons.pin|safe }}Find a table</a>
    </div>
  </div>
</section>

<section class="section section--paper">
  <div class="wrap">
    <div class="section-head"><span class="eyebrow">What happens on the day</span><h2>Pajamas, pizza, and a code on the screen.</h2></div>
    <div class="dn-grid dn-grid--three">
      <article class="dn-card"><h3>Come as you are</h3><p>Pajamas, robe, slippers, the lot. Our whole team is in theirs from open to close, so you will not be the only one.</p></article>
      <article class="dn-card"><h3>Scan if you would like to</h3><p>The code is on our screens all day and goes straight to our fundraising page. A dollar is a real donation. So is twenty.</p></article>
      <article class="dn-card"><h3>Or just come and eat</h3><p>Nobody will chase you for money. Turning up in pajamas and filling the room is its own kind of help.</p></article>
    </div>
  </div>
</section>

<section class="section section--dark on-dark">
  <div class="wrap">
    <div class="section-head"><span class="eyebrow">Where the money goes</span><h2>{{ pj.charity }} {{ pj.fund }}.</h2></div>
    <p class="prose">{{ pj.kids_a_year|capitalize }} Connecticut children are diagnosed with cancer every year, and that center is where most of them are treated. PJ Day has raised {{ pj.raised }} for it.</p>
    <p class="prose" style="margin-top:14px">To be clear about what this is: we are not donating a share of the bill, and we never hold your money. Guests who want to give do so directly to {{ pj.charity }} Foundation through our team page, and those donations are tax deductible.</p>
    <div class="btn-row" style="margin-top:28px"><a class="btn" href="{{ pj.donate }}" rel="noopener"{{ ext|safe }} data-track="pjday_donate" data-src="body">Donate to CT Children’s</a></div>
  </div>
</section>

<section class="section">
  <div class="wrap">
    <div class="section-head"><span class="eyebrow">Where</span><h2>All nine Connecticut restaurants.</h2></div>
    <p class="prose">{{ pj.long }}, open to close.</p>
    <div class="pt-strip">{% for l in ct_locs %}<a class="pt-wordmark" href="{{ u('/locations/' ~ l.slug ~ '/') }}">{{ l.city }}</a>{% endfor %}</div>
    <p class="note">Our Delray Beach restaurant is sitting this one out &mdash; {{ pj.charity }} is a Connecticut hospital.</p>
  </div>
</section>

</div>

{# Between midnight on the 12th and the next rebuild the page still exists,
   so it says what happened rather than rendering empty. The rebuild removes
   the page entirely. No ask here -- Brian wanted it off the site, not
   converted into a standing donation page. #}
<div data-season-from="{{ pj.gone }}"{{ ' hidden' if today < pj.gone }}>
<section class="page-head on-dark">
  {{ img('friends-holiday', 'A full table at Square Peg Pizzeria', cls='bg')|safe }}
  <div class="wrap">
    <span class="eyebrow">PJ Day for the Kids</span>
    <h1>Thank you</h1>
    <p class="lede">PJ Day was {{ pj.short }}. Thank you to everyone who turned up in their pajamas.</p>
    <div class="btn-row"><a class="btn" href="{{ u('/') }}">Back to Square Peg</a></div>
  </div>
</section>
</div>"""

T["veterans"] = """{% macro feature(p, a, cap) %}<figure class="feature-photo">{{ img(p, a, sizes='(min-width:960px) 540px, 100vw')|safe }}{% if cap %}<figcaption>{{ cap }}</figcaption>{% endif %}</figure>{% endmacro %}
<div data-season-to="{{ vd.date }}"{{ ' hidden' if today > vd.date }}>

<section class="page-head vd-head on-dark">
  {{ vd_art.stars|safe }}
  <div class="wrap">
    <nav class="crumbs" aria-label="Breadcrumb"><a href="{{ u('/') }}">Home</a><span aria-hidden="true">/</span><span>Veterans Day</span></nav>
    <span class="eyebrow">{{ vd.long }}</span>
    <h1>Thank you for your service</h1>
    <p class="lede">On Veterans Day, lunch is on us. Every Square Peg gives {{ vd.offer }} to anyone who has served or is serving. It is a small thing against what you gave, and we are glad to do it.</p>
    <div class="btn-row"><a class="btn" href="{{ u('/locations/') }}">Find your closest Peg</a><a class="btn btn--ghost" href="{{ u('/our-menu/') }}">See the menu</a></div>
  </div>
</section>
{{ vd_art.stripes|safe }}

<section class="section vd-offer">
  <div class="wrap">
    <div class="vd-offer-in">
      <div class="vd-big"><b>{{ vd.hook_a }}<br>{{ vd.hook_b }}</b><span>Small cheese pizza<br>with any drink purchase</span></div>
      <div class="vd-say">
        <h2>Veterans and active-duty service members</h2>
        <p>Buy any drink on {{ vd.long }} and the small cheese pizza is on us. All day, not just lunchtime. Dine in or take out at any Square Peg. <b>Just let us know when you order.</b></p>
        <p class="note">Our founders are from these towns and so are the people who serve from them. This is not a promotion we run to sell pizza; it is the one day we would feel wrong not marking.</p>
      </div>
    </div>
  </div>
</section>

<section class="section section--paper">
  <div class="wrap two-col">
    <div class="stack">
      <span class="eyebrow">Bring the family</span>
      <h2>All ten locations, all day</h2>
      <p>Nine across Connecticut and one in Delray Beach, Florida. No reservation needed, though if you are bringing a group of ten or more we would rather know in advance so the table is ready.</p>
      <ul class="checks">
        <li>{{ vd.offer_cap }}, for you</li>
        <li>Dine in or take out, {{ vd.long }} only</li>
        <li>Just tell us when you order</li>
      </ul>
      <div class="btn-row"><a class="btn btn--line" href="{{ u('/large-party-reservations/') }}">Group of ten or more</a></div>
    </div>
    {{ feature('table-spread', 'A table of Square Peg food laid out for a group', 'Every Square Peg, all day') }}
  </div>
</section>

<section class="section">
  <div class="wrap">
    <p class="note vd-fine">Valid {{ vd.long }}, 2026 only. One free small cheese pizza with the purchase of any drink, for the veteran or active-duty service member. Dine in or take out, ordered in person &mdash; not valid on online orders or third-party delivery apps. Not combinable with any other offer, discount, promotion or reward. One per guest. No cash value.</p>
  </div>
</section>

</div>

<div data-season-from="{{ vd.gone }}"{{ ' hidden' if today < vd.gone }}>
<section class="page-head vd-head on-dark">
  {{ vd_art.stars_b|safe }}
  <div class="wrap">
    <span class="eyebrow vd-thanks">{{ vd_art.star|safe }} Veterans Day {{ vd.date[:4] }}</span>
    <h1>Thank you for your service</h1>
    <p class="lede">Veterans Day has passed, and so has the offer &mdash; but the thanks has not. To everyone who has served or is serving: there is a table for you at every Square Peg, any day of the year.</p>
    <div class="btn-row"><a class="btn" href="{{ u('/locations/') }}">Find your closest Peg</a><a class="btn btn--ghost" href="{{ u('/our-menu/') }}">See the menu</a></div>
  </div>
</section>
</div>
"""

T["friendsgiving"] = """{% macro feature(p, a, cap) %}<figure class="feature-photo">{{ img(p, a, sizes='(min-width:960px) 540px, 100vw')|safe }}{% if cap %}<figcaption>{{ cap }}</figcaption>{% endif %}</figure>{% endmacro %}
<div data-season-to="{{ fg.ends }}"{{ ' hidden' if today > fg.ends }}>

<section class="page-head on-dark">
  {{ img('friends-holiday', 'Friends sharing Square Peg pizza at a gathering', eager=True, cls='bg')|safe }}
  <div class="wrap">
    <nav class="crumbs" aria-label="Breadcrumb"><a href="{{ u('/') }}">Home</a><span aria-hidden="true">/</span><a href="{{ u('/catering/') }}">Catering</a><span aria-hidden="true">/</span><span>Friendsgiving</span></nav>
    <span class="eyebrow">{{ fg.window }} &middot; Pre-orders open now</span>
    <h1>Friendsgiving</h1>
    <p class="lede">The one you actually want to go to. Tell us the date between {{ fg.from_long }} and {{ fg.to_long }}, tell us roughly how many, and we&rsquo;ll have it boxed and ready at your closest Square Peg.</p>
    <div class="btn-row"><a class="btn" href="#order">Start your order</a><a class="btn btn--ghost" href="#what">What you get</a></div>
  </div>
</section>

<!-- The early-order treat. Closes a fortnight before the page does, so this
     band goes quiet on its own while the rest of the page keeps running.
     No start date on purpose: with one, any day before `starts` renders the
     hero with no offer under it at all. The treat is simply the page's first
     state, and the follow-up note takes over the day it closes -- so the page
     is right on every date, not only the ones we expected. -->
<section class="section fg-early" data-season-to="{{ fg.early_ends }}"{{ ' hidden' if today > fg.early_ends }}>
  <div class="wrap fg-early-in">
    <div>
      <span class="eyebrow">Order early</span>
      <h2>Free {{ fg.treat }} on orders placed by {{ fg.early_long }}</h2>
      <p>Get your Friendsgiving order in by {{ fg.early_long }} and we&rsquo;ll add a {{ fg.treat }} to it, on us. Just put <b>Friendsgiving</b> in the notes on the form so we know to add it.</p>
    </div>
    <figure class="fg-early-pic">{{ img('fried-dough', 'A plate of Square Peg fried dough dusted with sugar, with chocolate for dipping', sizes='(min-width:860px) 340px, 100vw')|safe }}</figure>
  </div>
</section>

<!-- After the treat closes: the window is still open, so say so rather than
     leaving a hole where the band was. -->
<section class="section section--paper fg-still" data-season-from="{{ fg.early_from }}" data-season-to="{{ fg.ends }}"{{ ' hidden' if today < fg.early_from or today > fg.ends }}>
  <div class="wrap">
    <p class="fg-still-note"><b>Pre-orders are still open</b> for {{ fg.from_long }} to {{ fg.to_long }}. The free {{ fg.treat }} closed after {{ fg.early_long }}, but the date is yours if it is free.</p>
  </div>
</section>

<section class="section" id="what">
  <div class="wrap two-col">
    <div class="stack">
      <span class="eyebrow">What you get</span>
      <h2>Enough food, ready when you said</h2>
      <p>Friendsgiving is our normal catering, pointed at one weekend. No set package to pick from and nothing you have to order in multiples &mdash; tell us what the room wants and we&rsquo;ll build it.</p>
      <ul class="checks">
        <li>Trays of pasta, wings, salads, sandwiches and dessert, plus pizza</li>
        <li>Boxed and ready for pickup at the time you agreed</li>
        <li>No minimum order, and no headcount we can&rsquo;t take on</li>
        <li>Gluten-free crust and vegan cheese on request</li>
        <li>Every Square Peg location, Delray Beach included</li>
      </ul>
      <p class="note">A person reads your request and calls you back to confirm the detail. No portal, no account.</p>
    </div>
    {{ feature('catering-table', 'A Square Peg catering spread laid out on a table', 'Pickup catering, every location') }}
  </div>
</section>

<section class="section section--paper" id="order">
  <div class="wrap">
    <div class="section-head">
      <span class="eyebrow">Pre-order</span>
      <h2>Tell us the date and the headcount</h2>
      <p>One form. Put <b>Friendsgiving</b> in the notes &mdash; it is how we spot the order, and up to {{ fg.early_long }} it is how you get the free {{ fg.treat }}.</p>
    </div>
    {% with form_title='Start your Friendsgiving order', fid='fg', embed_key='catering', submit='Send my request', default_type='Catering pickup', pick='Pick-up catering' %}{% include "booking_form" %}{% endwith %}
    <p class="note fg-fine">Free {{ fg.treat }} on Friendsgiving catering requests submitted by {{ fg.early_long }}, 2026, for pickup between {{ fg.from_long }} and {{ fg.to_long }}. Mention Friendsgiving in the notes on the form. One per order. Not combinable with any other offer, discount or promotion. No cash value.</p>
  </div>
</section>

</div>

<!-- From the day after it ends. Deleting the page would break every link we
     put in an email, a text and a TV slide, so it stays and tells the truth. -->
<div data-season-from="{{ fg.gone }}"{{ ' hidden' if today < fg.gone }}>
<section class="page-head on-dark">
  {{ img('friends-holiday', 'Friends sharing Square Peg pizza at a gathering', cls='bg')|safe }}
  <div class="wrap">
    <span class="eyebrow">That&rsquo;s a wrap</span>
    <h1>Friendsgiving is done for this year</h1>
    <p class="lede">Thanks to everyone who let us feed their table. Catering runs all year at every Square Peg &mdash; same form, same people, whatever you are hosting next.</p>
    <div class="btn-row"><a class="btn" href="{{ u('/catering/') }}">Catering</a><a class="btn btn--ghost" href="{{ u('/large-party-reservations/') }}">Large party reservations</a></div>
  </div>
</section>
</div>
"""
T["kids_class"] = """{% macro feature(p, a, cap) %}<figure class="feature-photo">{{ img(p, a, sizes='(min-width:960px) 540px, 100vw')|safe }}{% if cap %}<figcaption>{{ cap }}</figcaption>{% endif %}</figure>{% endmacro %}

<section class="page-head on-dark">
  {{ img('kid-slice', 'A young guest with a slice of Square Peg pizza', eager=True, cls='bg')|safe }}
  <div class="wrap">
    <nav class="crumbs" aria-label="Breadcrumb"><a href="{{ u('/') }}">Home</a><span aria-hidden="true">/</span><a href="{{ u('/private-events/') }}">Private Events &amp; Classes</a><span aria-hidden="true">/</span><span>Kids Pizza-Making Class</span></nav>
    <span class="eyebrow">Private class &middot; {{ pc.min_kids }} children or more</span>
    <h1>Kids pizza-making class</h1>
    <p class="lede">{{ pc.lede }}</p>
    <div class="btn-row"><a class="btn" href="#book">Book a class</a><a class="btn btn--ghost" href="#included">What&rsquo;s included</a></div>
  </div>
</section>

<section class="section section--paper section--pie" id="included">
  <span class="cls-pie cls-pie--a">{{ pizza_art.wheel|safe }}</span>
  <div class="wrap">
    <div class="section-head">
      <span class="eyebrow">{{ pc.price }} a child</span>
      <h2>What happens in the class</h2>
      <p>About an hour, start to finish. We provide the aprons and chef hats &mdash; you bring the children.</p>
    </div>
    <div class="cls-grid">
      {% set cls_ico = ['cls_make', 'cls_fire', 'cls_treat', 'cls_cert'] %}
      {% for head, body in pc.includes %}<article class="cls-card"><span class="cls-ico">{{ icons[cls_ico[loop.index0]]|safe }}<span class="cls-n">{{ loop.index }}</span></span><h3>{{ head }}</h3><p>{{ body }}</p></article>{% endfor %}
    </div>
  </div>
</section>

<section class="section section--pie">
  <span class="cls-pie cls-pie--b">{{ pizza_art.slice|safe }}</span>
  <span class="cls-pie cls-pie--c">{{ pizza_art.wheel|safe }}</span>
  <div class="wrap">
    <div class="section-head">
      <span class="eyebrow">Two ways to run it</span>
      <h2>The class, or the class plus the arcade.</h2>
    </div>
    <div class="cls-tiers">
      <article class="cls-tier">
        <span class="cls-tier-tag">The class</span>
        <p class="cls-price">{{ pc.price }}<span>{{ pc.price_note }}</span></p>
        <ul class="checks">{% for head, body in pc.includes %}<li>{{ head }}</li>{% endfor %}</ul>
      </article>
      <article class="cls-tier cls-tier--up">
        <span class="cls-tier-tag">{{ pc.upgrade_head }} &nbsp;&middot;&nbsp; +{{ pc.upgrade_delta }} a child</span>
        <p class="cls-price">{{ pc.upgrade_total }}<span>{{ pc.price_note }}</span></p>
        <p class="cls-up-body">Everything in the class, plus <strong>{{ pc.arcade_credit }} of arcade games</strong> for every child. {{ pc.upgrade_body }}</p>
        <p class="note">{{ pc.arcade_note }}</p>
      </article>
    </div>
  </div>
</section>

<section class="section section--paper" id="book">
  <div class="wrap two-col">
    <div class="stack">
      <span class="eyebrow">How booking works</span>
      <h2>Tell us the date and the headcount.</h2>
      <ol class="steps">
        {% for head, body in pc.steps %}<li><div><b>{{ head }}</b><span>{{ body }}</span></div></li>{% endfor %}
      </ol>
      <p class="cat-note"><b>{{ pc.min_kids }} children is the minimum.</b> Tell us roughly how many
        and which Square Peg you want, and we&rsquo;ll confirm the room and the time when we call.</p>
      {{ feature('kids-class', 'Two children in chef hats with the pizzas they topped at Square Peg', 'Aprons and chef hats provided') }}
    </div>

    {% with form_title='Book a class', fid='cls', embed_key='kids_class', submit='Send my request' %}{% include "booking_form" %}{% endwith %}
  </div>
</section>

<section class="section">
  <div class="wrap">
    <div class="section-head"><span class="eyebrow">Things to know</span><h2>The usual questions</h2></div>
    <div class="faq">
      {% for q, a in pc.faq %}<details><summary class="faq-h">{{ q }}</summary><p>{{ a }}</p></details>{% endfor %}
    </div>
  </div>
</section>

<section class="page-head on-dark">
  {{ img('oven-pizza', 'A pizza going into the Square Peg brick oven', cls='bg')|safe }}
  <div class="wrap">
    <span class="eyebrow">Hungry yet?</span>
    <h2>Let&rsquo;s get a date on the books.</h2>
    <div class="btn-row"><a class="btn" href="#book">Book a class</a><a class="btn btn--ghost" href="{{ u('/locations/') }}" data-open-picker="call">{{ icons.phone|safe }}Call a location</a></div>
  </div>
</section>
"""

T["team_night"] = """{% macro feature(p, a, cap) %}<figure class="feature-photo">{{ img(p, a, sizes='(min-width:960px) 540px, 100vw')|safe }}{% if cap %}<figcaption>{{ cap }}</figcaption>{% endif %}</figure>{% endmacro %}

<section class="page-head on-dark">
  {{ img('team-kids', 'A youth team outside Square Peg Pizzeria', eager=True, cls='bg')|safe }}
  <div class="wrap">
    <nav class="crumbs" aria-label="Breadcrumb"><a href="{{ u('/') }}">Home</a><span aria-hidden="true">/</span><span>Team Night</span></nav>
    <span class="eyebrow">Any team &middot; Any sport &middot; Any day</span>
    <h1>Team Night</h1>
    <p class="lede">{{ tn.lede }}</p>
    <div class="btn-row"><a class="btn" href="{{ u('/locations/') }}">{{ icons.pin|safe }}Find your Square Peg</a><a class="btn btn--ghost" href="#how">How it works</a></div>
  </div>
</section>

<section class="section section--paper section--pie" id="how">
  <span class="cls-pie tn-ball--a">{{ sports_art.baseball|safe }}</span>
  <div class="wrap">
    <div class="section-head">
      <span class="eyebrow">How it works</span>
      <h2>Three steps, and we only do the last one</h2>
      <p>No card, no code, no sign-up. Turn up in your uniform and tell your server.</p>
    </div>
    <div class="cls-grid">
      {% set tn_ico = ['tn_clock', 'tn_kit', 'tn_slice'] %}
      {% for head, body in tn.steps %}<article class="cls-card"><span class="cls-ico">{{ icons[tn_ico[loop.index0]]|safe }}<span class="cls-n">{{ loop.index }}</span></span><h3>{{ head }}</h3><p>{{ body }}</p></article>{% endfor %}
    </div>
  </div>
</section>

<section class="section section--pie">
  <span class="cls-pie tn-ball--b">{{ sports_art.football|safe }}</span>
  <div class="wrap">
    <div class="section-head">
      <span class="eyebrow">The deal</span>
      <h2>A large cheese pizza and a pitcher of soda, for the team.</h2>
    </div>
    <div class="cls-tiers">
      <article class="cls-tier">
        <span class="cls-tier-tag">In uniform, dine in</span>
        <p class="cls-price">{{ tn.deal_price }}<span>{{ tn.deal_sub }}</span></p>
        <ul class="checks">{% for r in tn.rules %}<li>{{ r }}</li>{% endfor %}</ul>
      </article>
      <article class="cls-tier cls-tier--up">
        <span class="cls-tier-tag">Coaches &amp; team parents</span>
        <p class="cls-up-body">Bringing the whole roster and the parents behind them? Give the location a ring before you come so we can push tables together and have the ovens ready. Twenty or more and we can hold a room.</p>
        <p class="note">No deposit, no minimum &mdash; just a heads up so nobody waits.</p>
        <div class="btn-row"><a class="btn" href="{{ u('/large-party-reservations/') }}">Large parties</a><a class="btn btn--ghost" href="{{ u('/contact/') }}?topic=Team+night">Send us a note</a></div>
      </article>
    </div>
  </div>
</section>

<section class="section section--paper section--pie">
  <span class="cls-pie tn-ball--c">{{ sports_art.soccer|safe }}</span>
  <span class="cls-pie tn-ball--d">{{ sports_art.basketball|safe }}</span>
  <div class="wrap">
    <div class="section-head">
      <span class="eyebrow">If you play it, it counts</span>
      <h2>Every sport, every league</h2>
      <p>Little league, travel, rec, school, club &mdash; and the adult leagues too.</p>
    </div>
    <ul class="tn-sports">{% for s in tn.sports %}<li>{{ s }}</li>{% endfor %}<li class="tn-sports-more">&hellip;and whatever we have missed</li></ul>
  </div>
</section>

<section class="section">
  <div class="wrap">
    <div class="section-head"><span class="eyebrow">Things to know</span><h2>The usual questions</h2></div>
    <div class="faq">
      {% for q, a in tn.faq %}<details><summary class="faq-h">{{ q }}</summary><p>{{ a }}</p></details>{% endfor %}
    </div>
  </div>
</section>

<section class="page-head on-dark">
  {{ img('oven-pizza', 'A pizza going into the Square Peg brick oven', cls='bg')|safe }}
  <div class="wrap">
    <span class="eyebrow">Good game</span>
    <h2>Come in hungry. Stay in your uniform.</h2>
    <div class="btn-row"><a class="btn" href="{{ u('/locations/') }}">{{ icons.pin|safe }}Find your Square Peg</a><a class="btn btn--ghost" href="{{ u('/our-menu/') }}">See the menu</a></div>
  </div>
</section>
"""

T["catering"] = """{% macro bento(items) %}<div class="bento">{% for p, a, cap in items %}<figure class="{{ 'b-main' if loop.first else 'b-side' }}">{{ img(p, a, sizes=('(min-width:800px) 60vw, 100vw' if loop.first else '(min-width:800px) 36vw, 50vw'))|safe }}{% if cap %}<figcaption>{{ cap }}</figcaption>{% endif %}</figure>{% endfor %}</div>{% endmacro %}
{% macro feature(p, a, cap) %}<figure class="feature-photo">{{ img(p, a, sizes='(min-width:960px) 540px, 100vw')|safe }}{% if cap %}<figcaption>{{ cap }}</figcaption>{% endif %}</figure>{% endmacro %}

<section class="page-head on-dark">
  {{ img('table-spread', 'A Square Peg catering spread', eager=True, cls='bg')|safe }}
  <div class="wrap">
    <nav class="crumbs" aria-label="Breadcrumb"><a href="{{ u('/') }}">Home</a><span aria-hidden="true">/</span><span>Catering</span></nav>
    <span class="eyebrow">Catering at all 10 locations</span>
    <h1>Pizza catering & events</h1>
    <p class="lede">Birthdays, office lunches, team banquets, graduations, holiday parties. Tell us roughly how many people and we’ll plan the order with you.</p>
    <div class="btn-row"><a class="btn" href="#quote">Get a catering quote</a><a class="btn btn--ghost" href="{{ u('/locations/') }}" data-open-picker="call">{{ icons.phone|safe }}Call a location</a></div>
  </div>
</section>
<section class="section section--paper" id="quote">
  <div class="wrap two-col">
    <div class="stack">
      <span class="eyebrow">Be at your own party</span>
      <h2>One less thing to worry about.</h2>
      <p class="prose">Hosting is enough work already. Order wood-fired pizza, wings, salads and desserts from us, pick it up hot from your closest Square Peg, and spend the party with your guests instead of in the kitchen.</p>
      <ul class="checks">
        <li>Trays of pasta, wings, salads, sandwiches &amp; dessert &mdash; plus wood-fired pizza</li>
        <li>Ready for pickup at your closest Square Peg</li>
        <li>No minimum order and no headcount we can&rsquo;t take on</li>
        <li>Gluten-free crust &amp; vegan cheese on request</li>
        <li>Available from every Square Peg location</li>
      </ul>
      {{ feature('friends-sharing', 'Friends sharing a Square Peg pizza', 'Wood-fired pies, sized for a crowd') }}
    </div>
    {% with form_title='Get a catering quote', fid='cat', embed_key='catering', submit='Send my request', default_type='Catering pickup', pick='Pick-up catering' %}{% include "booking_form" %}{% endwith %}
  </div>
</section>

<section class="section">
  <div class="wrap">
    <div class="section-head">
      <span class="eyebrow">Three steps</span>
      <h2>How catering works</h2>
      <p>No portal, no account, no guessing. A person calls you back.</p>
    </div>
    <ol class="steps steps--row">
      {% for head, body in cat.steps %}<li><div><b>{{ head }}</b><span>{{ body }}</span></div></li>{% endfor %}
    </ol>
    <p class="cat-note"><b>Give us {{ cat.lead_time }} where you can.</b> It isn&rsquo;t a rule &mdash;
      if your date is sooner than that, call and we&rsquo;ll tell you honestly whether we can do it
      justice. We&rsquo;d rather say no than hand you a rushed order.</p>
  </div>
</section>

<section class="section section--paper">
  <div class="wrap">
    <div class="section-head">
      <span class="eyebrow">The question everyone asks</span>
      <h2>How much food do I need?</h2>
      <p>Catering comes in trays. A <b>half tray feeds {{ cat.tray_half }}</b> and a
        <b>full tray feeds {{ cat.tray_full }}</b> &mdash; so the maths is mostly a
        question of how many dishes you want on the table, not how many trays.</p>
    </div>
    <div class="cat-table-wrap">
      <table class="cat-table">
        <thead><tr><th scope="col">Guests</th><th scope="col">Order</th><th scope="col">In practice</th></tr></thead>
        <tbody>{% for n, size, extra in cat.feeds %}<tr><th scope="row">{{ n }}</th><td><b>{{ size }}</b></td><td>{{ extra }}</td></tr>{% endfor %}</tbody>
      </table>
    </div>
    <p class="cat-note"><b>Adding pizza?</b> One 18&Prime; round feeds about three and a half
      adults, so fifty people is around fourteen pies. Make it one for every two and a
      half if it&rsquo;s teenagers or a game-day crowd.
      <a class="link-arrow" href="{{ u('/pizza-calculator/') }}">Run your own numbers</a></p>
  </div>
</section>

<section class="section">
  <div class="wrap two-col">
    <div class="stack">
      <span class="eyebrow">What it costs</span>
      <h2>About {{ cat.per_head }} a head.</h2>
      <p class="prose">{{ cat.per_head_note }} You&rsquo;ll get a real number before you commit
        to anything &mdash; our catering manager sends an estimate once they&rsquo;ve been
        through the menu with you.</p>
      <p class="prose">There&rsquo;s no minimum order and no headcount we won&rsquo;t take on with
        enough notice. Ten people in an office or a hundred at a graduation party,
        it&rsquo;s the same conversation.</p>
    </div>
    <div class="stack">
      <span class="eyebrow">What you can order</span>
      <h2>Beyond the pizza.</h2>
      <ul class="def-list">
        {% for name, note in cat.menu %}<li><b>{{ name }}</b><span>{{ note }}</span></li>{% endfor %}
      </ul>
      <p class="note"><b>Wing flavours:</b> {{ cat.wing_flavors }}.<br>
        Gluten-free 12&Prime; crust and vegan cheese on request &mdash; say so in the notes
        and we&rsquo;ll plan for it.</p>
    </div>
  </div>
</section>

<section class="section section--dark">
  <div class="wrap two-col">
    <div class="stack">
      <span class="eyebrow">Worth saying plainly</span>
      <h2>We don&rsquo;t deliver.</h2>
      <p class="prose">Every catering order is pickup, from whichever Square Peg you choose.
        No van, no chafing dishes, no setup crew &mdash; we&rsquo;d rather tell you that now than
        promise it and let you down on the day.</p>
      <p class="prose">What you get instead is the thing a host is actually anxious about:
        it&rsquo;s made fresh, it&rsquo;s boxed, and it&rsquo;s waiting at the time we agreed. Pull up,
        load up, go.</p>
    </div>
    <div class="stack">
      <span class="eyebrow">Unless you want the truck</span>
      <h2>The one that comes to you.</h2>
      <p class="prose">{{ cat.truck }} It runs a real wood-fired oven, so guests get pizza
        out of the fire rather than out of a box &mdash; parties, schools, corporate days
        and fundraisers.</p>
      <div class="btn-row"><a class="btn btn--line" href="{{ u('/food-truck/') }}">See the food truck</a></div>
    </div>
  </div>
</section>

<section class="section">
  <div class="wrap">
    <div class="section-head"><span class="eyebrow">Planning questions</span><h2>Catering FAQ</h2></div>
    <div class="faq">{% for q, a in faqs %}<details><summary>{{ q }}</summary><p>{{ a }}</p></details>{% endfor %}</div>
  </div>
</section>
"""

ced = 'data-season-to="' + CORPORATE_SWITCH + '"'          # holiday copy: runs until the switch
cev = ced + ' data-season-invert'                          # evergreen copy: runs after it
# The build also hides whichever one is out of season today, so the page is right
# before site.js runs and right for anyone with JS off. site.js then re-checks on
# every load, which is what carries the page over Jan 1 between builds.
CORP_SEASON = {"hol": ced + ("" if TODAY <= CORPORATE_SWITCH else " hidden"),
               "eve": cev + (" hidden" if TODAY <= CORPORATE_SWITCH else "")}

T["giftcard_bonus"] = """{% macro feature(p, a, cap) %}<figure class="feature-photo">{{ img(p, a, sizes='(min-width:960px) 540px, 100vw')|safe }}{% if cap %}<figcaption>{{ cap }}</figcaption>{% endif %}</figure>{% endmacro %}

<!-- The offer itself is gone on Jan 1. Everything below is wrapped so it goes
     as one piece rather than leaving a live-looking page with a dead date on
     it; the build hides whichever half is out of season today and site.js
     re-checks on every load, so this happens on the night without a rebuild. -->
<div data-season-to="{{ gb.buy_to }}"{{ ' hidden' if today > gb.buy_to }}>

<section class="page-head gb-head on-dark">
  {{ img('giftcard-hero', 'A $100 Square Peg gift card with a free $20 card behind it', eager=True, cls='bg')|safe }}
  <div class="wrap">
    <nav class="crumbs" aria-label="Breadcrumb"><a href="{{ u('/') }}">Home</a><span aria-hidden="true">/</span><span>Gift Card Bonus</span></nav>
    <span class="eyebrow">{{ gb.eyebrow }}</span>
    <h1>{{ gb.h1 }}</h1>
    <p class="lede">{{ gb.lede }}</p>
    <div class="btn-row"><a class="btn" href="{{ u('/locations/') }}">Find a Square Peg</a><a class="btn btn--ghost" href="{{ site.app_link }}" rel="noopener"{{ ext|safe }}>Get the app</a></div>
  </div>
</section>

<section class="section section--paper gb-status">
  <div class="wrap">
    <p class="gb-flag" data-season-to="{{ gb.buy_from_eve }}"{{ ' hidden' if today >= gb.buy_from }}>
      <b>Starts {{ gb.buy_from_long }}.</b> Buy between {{ gb.buy_label }} to earn it.</p>
    <p class="gb-flag is-on" data-season-from="{{ gb.buy_from }}" data-season-to="{{ gb.buy_to }}"{{ ' hidden' if not (gb.buy_from <= today <= gb.buy_to) }}>
      <b>Running now.</b> Buy {{ gb.spend }} in gift cards in store by {{ gb.buy_to_long }} and the {{ gb.reward }} is yours.</p>
  </div>
</section>

<section class="section">
  <div class="wrap two-col">
    <div class="stack">
      <span class="eyebrow">How it works</span>
      <h2>Three things, none of them complicated.</h2>
      <ol class="steps">{% for b, d in gb.steps %}<li><div><b>{{ b }}</b><span>{{ d }}</span></div></li>{% endfor %}</ol>
      <p class="prose">{{ gb.why }}</p>
    </div>
    <div class="stack">
      <div class="gb-card">
        <span class="gb-card-eyebrow">Buy in store</span>
        <span class="gb-card-n">{{ gb.spend }}</span>
        <span class="gb-card-when">in gift cards, {{ gb.buy_label }}</span>
        <span class="gb-card-arrow" aria-hidden="true">&darr;</span>
        <span class="gb-card-eyebrow">Every $100 you buy</span>
        <b class="gb-card-win">{{ gb.reward }} back</b>
        <span class="gb-card-when">Spend it {{ gb.use_label }}</span>
      </div>
      {{ feature('pizza-boxes', 'Stacked Square Peg pizza boxes ready to go', 'Worth coming back for in January') }}
    </div>
  </div>
</section>

<section class="section section--dark on-dark">
  <div class="wrap two-col">
    <div class="stack">
      <span class="eyebrow">{{ gb.join_head }}</span>
      <h2>Join free, start with $5 off.</h2>
      <p class="prose">{{ gb.join_body }}</p>
      <ul class="checks">{% for p in perks %}<li>{{ p }}</li>{% endfor %}</ul>
      <div class="btn-row"><a class="btn" href="{{ site.app_link }}" rel="noopener"{{ ext|safe }}>Get the app</a><a class="btn btn--ghost" href="{{ u('/deals/') }}">Deals &amp; rewards</a></div>
    </div>
    <div class="stack">
      <span class="eyebrow">Buying a lot of them?</span>
      <h2>Talk to us first.</h2>
      <p class="prose">Companies buying cards for clients or staff should call the location
        they&rsquo;ll collect from rather than working through the register one at a time.</p>
      <div class="btn-row"><a class="btn btn--ghost" href="{{ u('/locations/') }}" data-open-picker="call">{{ icons.phone|safe }}Call a location</a></div>
      <p class="prose">Just need a card today? <a href="{{ site.gift_cards_url }}" rel="noopener"{{ ext|safe }}>Buy one online</a> &mdash; though online cards don&rsquo;t earn the {{ gb.reward }}.</p>
    </div>
  </div>
</section>

<section class="section section--paper">
  <div class="wrap">
    <div class="section-head"><span class="eyebrow">The details</span><h2>What counts, and until when.</h2></div>
    <ul class="terms-list">{% for t in gb.terms %}<li>{{ t }}</li>{% endfor %}</ul>
  </div>
</section>

</div>

<!-- From Jan 1: the offer is gone, but anyone holding credit still needs the
     date it dies on, so this answers that one question and nothing else. -->
<div data-season-from="{{ gb.use_from }}"{{ ' hidden' if today < gb.use_from }}>
<section class="page-head gb-head on-dark">
  {{ img('giftcard-hero', 'A $100 Square Peg gift card with a free $20 card behind it', cls='bg')|safe }}
  <div class="wrap">
    <nav class="crumbs" aria-label="Breadcrumb"><a href="{{ u('/') }}">Home</a><span aria-hidden="true">/</span><span>Gift Card Bonus</span></nav>
    <span class="eyebrow">This promotion has closed</span>
    <h1>That one has finished.</h1>
    <p class="lede" data-season-to="{{ gb.use_to }}"{{ ' hidden' if today > gb.use_to }}>Vouchers earned in November and December are still good
      until {{ gb.use_to_long }}. Bring the voucher in &mdash; it doesn&rsquo;t carry over past that.</p>
    <p class="lede" data-season-from="{{ gb.use_to_next }}"{{ ' hidden' if today <= gb.use_to }}>There&rsquo;s usually something on. The app is where it shows up first.</p>
    <div class="btn-row"><a class="btn" href="{{ u('/deals/') }}">Deals &amp; rewards</a><a class="btn btn--ghost" href="{{ site.gift_cards_url }}" rel="noopener"{{ ext|safe }}>Gift cards</a></div>
  </div>
</section>
</div>
"""

T["corporate"] = """{% macro feature(p, a, cap) %}<figure class="feature-photo">{{ img(p, a, sizes='(min-width:960px) 540px, 100vw')|safe }}{% if cap %}<figcaption>{{ cap }}</figcaption>{% endif %}</figure>{% endmacro %}

<section class="page-head on-dark">
  {{ img('catering-table', 'A long table of wood-fired pizzas laid out for a group', eager=True, cls='bg')|safe }}
  <div class="wrap">
    <nav class="crumbs" aria-label="Breadcrumb"><a href="{{ u('/') }}">Home</a><span aria-hidden="true">/</span><span>Corporate Events</span></nav>
    <span class="eyebrow" {{ season.hol|safe }}>{{ ce.holiday.eyebrow }}</span>
    <span class="eyebrow" {{ season.eve|safe }}>{{ ce.evergreen.eyebrow }}</span>
    <h1 {{ season.hol|safe }}>{{ ce.holiday.h1 }}</h1>
    <h1 {{ season.eve|safe }}>{{ ce.evergreen.h1 }}</h1>
    <p class="lede" {{ season.hol|safe }}>{{ ce.holiday.lede }}</p>
    <p class="lede" {{ season.eve|safe }}>{{ ce.evergreen.lede }}</p>
    <div class="btn-row"><a class="btn" href="#party">Request a date</a><a class="btn btn--ghost" href="{{ u('/locations/') }}" data-open-picker="call">{{ icons.phone|safe }}Call a location</a></div>
  </div>
</section>

<section class="section section--paper">
  <div class="wrap">
    <div class="section-head">
      <span class="eyebrow">Two ways to do it</span>
      <h2>Not every night has to be a sit-down.</h2>
      <p>Pick the one that matches how your people actually move.</p>
    </div>
    <div class="route-grid route-grid--2">
      {% for when, name, blurb in ce.formats %}
      <article class="route-card"><span class="eyebrow">{{ when }}</span><h3>{{ name }}</h3><p>{{ blurb }}</p></article>
      {% endfor %}
    </div>
  </div>
</section>

<section class="section" id="party">
  <div class="wrap two-col">
    <div class="stack">
      <span class="eyebrow">What you hand over</span>
      <h2>You invite people. We do the rest.</h2>
      <ul class="checks">{% for h in ce.handled %}<li>{{ h }}</li>{% endfor %}</ul>
      <p class="prose">{{ ce.space }}</p>
      <p class="prose"><b>{{ ce.bar_note }}</b></p>
      {{ feature('table-spread', 'A table of shared plates and drinks at Square Peg', 'Planned ahead, so it lands together') }}
      <ol class="steps">{% for b, s in ce.steps %}<li><div><b>{{ b }}</b><span>{{ s }}</span></div></li>{% endfor %}</ol>
      <p class="prose" {{ season.hol|safe }}><b>{{ ce.holiday.kicker }}</b></p>
      <p class="prose" {{ season.eve|safe }}><b>{{ ce.evergreen.kicker }}</b></p>
    </div>
    {% with form_title='Request a corporate event', fid='corp', embed_key='large_party', form_name='large_party', submit='Send my request', default_type='Corporate / office' %}{% include "booking_form" %}{% endwith %}
  </div>
</section>

<section class="section section--dark on-dark">
  <div class="wrap two-col">
    <div class="stack">
      <span class="eyebrow">Or bring it to them</span>
      <h2>Feeding the office instead?</h2>
      <p class="prose">If it&rsquo;s at your place rather than ours, that&rsquo;s catering &mdash; trays of
        pasta, wings, salads and pizza, boxed and ready to collect at the time you agreed.
        Forty-eight hours&rsquo; notice and no minimum.</p>
      <div class="btn-row"><a class="btn" href="{{ u('/catering/') }}">Catering</a></div>
    </div>
    <div class="stack">
      <span class="eyebrow">Not a work thing</span>
      <h2>Just a big table?</h2>
      <p class="prose">Birthdays, team dinners, showers and reunions run through the same form
        without the corporate wrapper. Ten or more and we&rsquo;ll save the tables and plan the
        food with you.</p>
      <div class="btn-row"><a class="btn btn--ghost" href="{{ u('/large-party-reservations/') }}">Large parties</a></div>
    </div>
  </div>
</section>

<section class="section section--paper">
  <div class="wrap">
    <div class="section-head"><span class="eyebrow">Before you ask</span><h2>Questions we get</h2></div>
    <div class="faq">{% for q, a in event_faqs %}<details><summary>{{ q }}</summary><p>{{ a }}</p></details>{% endfor %}</div>
  </div>
</section>
"""

T["parties"] = """{% macro bento(items) %}<div class="bento">{% for p, a, cap in items %}<figure class="{{ 'b-main' if loop.first else 'b-side' }}">{{ img(p, a, sizes=('(min-width:800px) 60vw, 100vw' if loop.first else '(min-width:800px) 36vw, 50vw'))|safe }}{% if cap %}<figcaption>{{ cap }}</figcaption>{% endif %}</figure>{% endfor %}</div>{% endmacro %}
{% macro feature(p, a, cap) %}<figure class="feature-photo">{{ img(p, a, sizes='(min-width:960px) 540px, 100vw')|safe }}{% if cap %}<figcaption>{{ cap }}</figcaption>{% endif %}</figure>{% endmacro %}

<section class="page-head on-dark">
  {{ img('friends-holiday', 'A group celebrating together over pizza', eager=True, cls='bg')|safe }}
  <div class="wrap">
    <nav class="crumbs" aria-label="Breadcrumb"><a href="{{ u('/') }}">Home</a><span aria-hidden="true">/</span><span>Large Parties</span></nav>
    <span class="eyebrow">Group reservations at all 10 locations</span>
    <h1>Large party reservations</h1>
    <p class="lede">Birthdays, team dinners, showers, reunions and office nights out. Tell us how many are coming and we’ll save the tables and plan the food so it lands hot and together.</p>
    <div class="btn-row"><a class="btn" href="#reserve">Request a reservation</a><a class="btn btn--ghost" href="{{ u('/locations/') }}" data-open-picker="call">{{ icons.phone|safe }}Call a location</a></div>
  </div>
</section>
<section class="section section--paper" id="reserve">
  <div class="wrap two-col">
    <div class="stack">
      <span class="eyebrow">Bring the whole crew</span>
      <h2>Your group. Our tables.</h2>
      <p class="prose">Getting a big group to one place is the hard part. We’ll handle the rest: the tables, the timing and enough wood-fired pizza for everyone.</p>
      <ul class="checks">
        <li>Tables saved together for your group</li>
        <li>Food planned ahead so it hits the table together</li>
        <li>Birthdays, team dinners, showers, reunions, rehearsal dinners, office parties</li>
        <li>Available at every Square Peg (space varies by location)</li>
        <li>Gluten-free crust & vegan cheese on request</li>
      </ul>
      {{ feature('dining-room-kids', 'Families and friends dining together at Square Peg', 'Your tables, saved and ready') }}
      <ol class="steps">
        <li><div><b>Send your request</b><span>Date, time, location and headcount.</span></div></li>
        <li><div><b>We confirm the details</b><span>We’ll check space at your location and plan the food with you.</span></div></li>
        <li><div><b>Show up and celebrate</b><span>Your tables are ready when you walk in.</span></div></li>
      </ol>
    </div>
    {% with form_title='Request a large party reservation', fid='party', embed_key='large_party', form_name='large_party', submit='Send my request', default_type='Party at the restaurant' %}{% include "booking_form" %}{% endwith %}
  </div>
</section>
<section class="section">
  <div class="wrap">
    <div class="section-head">
      <span class="eyebrow">The simple rule</span>
      <h2>Ten or more? Send the form.</h2>
      <p>Below ten you can usually just walk in and we&rsquo;ll sort you out. At ten and
        above, tables have to be moved and the kitchen wants a heads-up &mdash; so a
        request beats turning up and hoping, especially on a Friday or Saturday.</p>
    </div>
    <div class="route-grid">
      {% for when, name, blurb, href in routes %}
      <a class="route" href="{{ u(href) }}">
        <span class="eyebrow">{{ when }}</span>
        <b>{{ name }}</b>
        <span class="route-blurb">{{ blurb }}</span>
      </a>{% endfor %}
    </div>
  </div>
</section>
<section class="section section--paper">
  <div class="wrap">
    <div class="section-head"><span class="eyebrow">Planning questions</span><h2>Large party FAQ</h2></div>
    <div class="faq">{% for q, a in faqs %}<details><summary>{{ q }}</summary><p>{{ a }}</p></details>{% endfor %}</div>
  </div>
</section>
"""

T["contact"] = """
<section class="page-head on-dark">
  <div class="wrap">
    <nav class="crumbs" aria-label="Breadcrumb"><a href="{{ u('/') }}">Home</a><span aria-hidden="true">/</span><span>Contact</span></nav>
    <span class="eyebrow">We’re here to help</span>
    <h1>Contact Square Peg Pizzeria</h1>
    <p class="lede">The fastest way to reach us is to call your location. For everything else, send a note below and the right person will get back to you.</p>
    <div class="btn-row"><a class="btn" href="{{ u('/locations/') }}" data-open-picker="call">{{ icons.phone|safe }}Call a location</a><a class="btn btn--ghost" href="mailto:{{ site.email }}">Email {{ site.email }}</a></div>
  </div>
</section>
<section class="section section--paper">
  <div class="wrap">
    <div class="section-head"><span class="eyebrow">Looking for something specific?</span><h2>Get to the right place</h2></div>
    <div class="quicklinks">
      <a href="{{ u('/locations/') }}" data-open-picker="order"><b>Place an order</b><span>Pickup or delivery from any location</span></a>
      <a href="{{ u('/catering/') }}"><b>Catering</b><span>Quotes for any size event</span></a>
      <a href="{{ u('/large-party-reservations/') }}"><b>Large parties</b><span>Reserve for a big group</span></a>
      <a href="{{ u('/food-truck/') }}"><b>Food truck</b><span>Book the wood-fired truck</span></a>
      <a href="{{ u('/fundraisers/') }}"><b>Fundraisers</b><span>Tuesday nights, 20% back</span></a>
      <a href="{{ u('/deals/') }}"><b>Rewards & app</b><span>Points, deals and sign-in</span></a>
      <a href="{{ site.gift_cards_url }}" rel="noopener"{{ ext|safe }}><b>Gift cards</b><span>Buy or check a balance</span></a>
      <a href="{{ u('/careers/') }}"><b>Jobs</b><span>Apply at any location</span></a>
    </div>
  </div>
</section>
<section class="section" id="message">
  <div class="wrap two-col">
    <div class="stack">
      <span class="eyebrow">Call your Square Peg</span>
      <h2>Locations & phone numbers</h2>
      <div class="contact-list">{% for l in locs %}<div class="contact-row"><div><a href="{{ u('/locations/' ~ l.slug ~ '/') }}"><b>{{ l.name }}</b></a><span>{{ l.street }}, {{ l.city }}, {{ l.state }} {{ l.zip }}</span></div><div class="contact-meta"><span class="status" data-status="{{ l.slug }}">{{ l.summary[0] }}</span><a class="btn btn--sm btn--line" href="tel:{{ tel(l.phone) }}" data-track="call_click" data-loc="{{ l.slug }}">{{ l.phone }}</a></div></div>{% endfor %}</div>
    </div>
    <form class="form" name="contact" method="POST" action="{{ u('/thanks/') }}" data-supabase="contact_messages" netlify-honeypot="company_website">
      <input type="hidden" name="form-name" value="contact">
      <div class="hp" aria-hidden="true"><label>Leave this field empty<input name="company_website" type="text" tabindex="-1" autocomplete="off"></label></div>
      <input type="hidden" name="form_loaded" value="">
      <h2>Send us a message</h2>
      <div class="field-row field-row--pair">
        <div class="field"><label for="ct-first">First name</label><input id="ct-first" name="first_name" autocomplete="given-name" maxlength="80" required></div>
        <div class="field"><label for="ct-last">Last name</label><input id="ct-last" name="last_name" autocomplete="family-name" maxlength="80"></div>
      </div>
      <div class="field-row">
        <div class="field"><label for="ct-email">Email</label><input id="ct-email" type="email" name="email" autocomplete="email" required></div>
        <div class="field"><label for="ct-phone">Phone</label><input id="ct-phone" type="tel" name="phone" autocomplete="tel"></div>
      </div>
      <div class="field-row">
        <div class="field"><label for="ct-topic">Topic</label><select id="ct-topic" name="event_type">{% for t in contact_topics %}<option>{{ t }}</option>{% endfor %}</select></div>
        <div class="field"><label for="ct-loc">Location</label><select id="ct-loc" name="location"><option value="">Not location-specific</option>{% for l in locs %}<option value="{{ l.name }}">{{ l.name }}</option>{% endfor %}</select></div>
      </div>
      <div class="field"><label for="ct-notes">Message</label><textarea id="ct-notes" name="notes" maxlength="3000" required></textarea></div>
      {% if site.turnstile_site_key and not preview %}<div class="cf-turnstile" data-sitekey="{{ site.turnstile_site_key }}" data-theme="light" data-size="flexible"></div>
      <script src="https://challenges.cloudflare.com/turnstile/v0/api.js" async defer></script>{% endif %}
      <button class="btn btn--block" type="submit" data-track="lead_submit" data-src="contact">Send message</button>
      <small>We reply within one business day. Need something right now? Call your location.</small>
    </form>
  </div>
</section>
"""

T["truck"] = """{% macro bento(items) %}<div class="bento">{% for p, a, cap in items %}<figure class="{{ 'b-main' if loop.first else 'b-side' }}">{{ img(p, a, sizes=('(min-width:800px) 60vw, 100vw' if loop.first else '(min-width:800px) 36vw, 50vw'))|safe }}{% if cap %}<figcaption>{{ cap }}</figcaption>{% endif %}</figure>{% endfor %}</div>{% endmacro %}
{% macro feature(p, a, cap) %}<figure class="feature-photo">{{ img(p, a, sizes='(min-width:960px) 540px, 100vw')|safe }}{% if cap %}<figcaption>{{ cap }}</figcaption>{% endif %}</figure>{% endmacro %}

<section class="page-head on-dark">
  {{ img('food-truck', 'The Square Peg Pizzeria food truck', eager=True, cls='bg')|safe }}
  <div class="wrap">
    <nav class="crumbs" aria-label="Breadcrumb"><a href="{{ u('/') }}">Home</a><span aria-hidden="true">/</span><span>Food Truck</span></nav>
    <span class="eyebrow">Let us bring the party to you</span>
    <h1>Wood-fired pizza food truck</h1>
    <p class="lede">A real wood-fired oven on wheels, cooking fresh pies on site for private parties, weddings, graduations, schools and corporate events across Connecticut.</p>
    <div class="btn-row"><a class="btn" href="#book">Check truck availability</a><a class="btn btn--ghost" href="{{ u('/catering/') }}">Prefer pick-up catering?</a></div>
  </div>
</section>
<section class="section">
  <div class="wrap">
    {{ bento([('truck-tent', 'The Square Peg food truck and tent set up at an event', 'Set up in your driveway, lot or lawn'), ('truck-menu', 'The food truck menu board at a private party', 'Custom menu boards'), ('kid-slice', 'A young guest enjoying a slice', 'Fresh from the oven, on site')]) }}
  </div>
</section>
<section class="section section--paper" id="book">
  <div class="wrap two-col">
    <div class="stack">
      <span class="eyebrow">How booking works</span>
      <h2>Tell us the when & where.</h2>
      <ol class="steps">
        {% for head, body in truck.steps %}<li><div><b>{{ head }}</b><span>{{ body }}</span></div></li>{% endfor %}
      </ol>
      <p class="note">Truck dates fill fast from {{ truck.season }}. Book early.</p>
      <p class="cat-note"><b>Packages start at 50 guests.</b> Under 50 we run a
        {{ truck.small_min }}-guest package with a {{ truck.small_charge }} minimum charge.
        We don&rsquo;t publish a travel radius &mdash; that depends on the date and the job, so
        tell us where you are and we&rsquo;ll give you a straight answer.</p>
    </div>
    {% with form_title='Book the food truck', fid='truck', embed_key='food_truck', submit='Check availability', default_type='Food truck', pick='Food truck private service' %}{% include "booking_form" %}{% endwith %}
  </div>
</section>

<section class="section">
  <div class="wrap">
    <div class="section-head">
      <span class="eyebrow">Truck or trays?</span>
      <h2>Which one do you actually want?</h2>
      <p>Most people come to us knowing they need food for a crowd and not much
        else. Both of these are good answers &mdash; they&rsquo;re just good at different things.</p>
    </div>
    <div class="cat-table-wrap">
      <table class="cat-table">
        <thead><tr><th scope="col"></th><th scope="col">Pick-up catering</th><th scope="col">The food truck</th></tr></thead>
        <tbody>{% for label, a, b in truck.vs %}<tr><th scope="row">{{ label }}</th><td>{{ a }}</td><td>{{ b }}</td></tr>{% endfor %}</tbody>
      </table>
    </div>
    <div class="btn-row"><a class="btn btn--line" href="{{ u('/catering/') }}">See pickup catering</a></div>
  </div>
</section>

<section class="section section--paper">
  <div class="wrap">
    <div class="section-head">
      <span class="eyebrow">What you get</span>
      <h2>The packages</h2>
      <p>Sized by how long the truck stays. Every one is an all-you-can-eat wood-fired
        pizza buffet with a salad; the longer packages add more to the table.</p>
    </div>
    <div class="cat-table-wrap">
      <table class="cat-table">
        <thead><tr><th scope="col">How long it stays</th><th scope="col">What&rsquo;s on it</th></tr></thead>
        <tbody>{% for length, what in truck.packages %}<tr><th scope="row">{{ length }}</th><td>{{ what }}</td></tr>{% endfor %}</tbody>
      </table>
    </div>
    <div class="two-col" style="margin-top:22px">
      <p class="cat-note"><b>Fewer than 50 guests?</b> {{ truck.small_party }}</p>
      <p class="cat-note"><b>Add to any package.</b> {{ truck.addons }} {{ truck.custom }}</p>
    </div>
    <p class="note" style="margin-top:18px">{{ truck.price_note }}</p>
  </div>
</section>

<section class="section">
  <div class="wrap two-col">
    <div class="stack">
      <span class="eyebrow">Where it goes</span>
      <h2>What the truck turns up to.</h2>
      <ul class="checks">{% for e in truck.events %}<li>{{ e }}</li>{% endfor %}</ul>
      <p class="prose">It&rsquo;s a genuine wood-fired oven, not a warming cabinet with a
        wrap on it. That means the pizza comes out of the fire about ninety seconds
        after it goes in, and your guests watch it happen &mdash; which for a lot of
        events is half the reason to book it.</p>
    </div>
    <div class="stack">
      <span class="eyebrow">Worth knowing</span>
      <h2>Before you book.</h2>
      <ul class="def-list">
        <li><b>Set packages, customizable</b><span>Four private-event packages by length,
          plus a smaller option under 50 guests. We build around them when you need
          something different.</span></li>
        <li><b>Summer books out</b><span>{{ truck.season }} is the busy stretch, and
          Saturdays go first. If you have a date, send it early.</span></li>
        <li><b>We need somewhere to park</b><span>Driveway, lot or lawn. We&rsquo;ll go
          through space and access with you before the day.</span></li>
        <li><b>Private events only</b><span>We don&rsquo;t vend to the public at festivals,
          markets or brewery events &mdash; every booking is a private party.</span></li>
        <li><b>One form for everything</b><span>The truck shares the catering form.
          Choose <i>Food truck private service</i> and we&rsquo;ll know.</span></li>
      </ul>
    </div>
  </div>
</section>

<section class="section section--paper">
  <div class="wrap">
    <div class="section-head"><span class="eyebrow">Before you ask</span><h2>Food truck FAQ</h2></div>
    <div class="faq">{% for q, a in faqs %}<details><summary>{{ q }}</summary><p>{{ a }}</p></details>{% endfor %}</div>
  </div>
</section>
"""

T["deals"] = """
<section class="page-head on-dark">
  {{ img('pizza-boxes', 'Square Peg pizza boxes', eager=True, cls='bg')|safe }}
  <div class="wrap">
    <nav class="crumbs" aria-label="Breadcrumb"><a href="{{ u('/') }}">Home</a><span aria-hidden="true">/</span><span>Deals & Rewards</span></nav>
    <span class="eyebrow">This month</span>
    <h1>Pizza deals & rewards</h1>
    <p class="lede">Monthly promos for members, points on every visit, and rewards you redeem right in the Square Peg app. Joining is free.</p>
    <div class="btn-row"><a class="btn btn--flame" href="{{ site.app_link }}" rel="noopener" data-track="app_click" data-src="deals-head"{{ ext|safe }}>Join free in the app</a><a class="btn btn--ghost" href="{{ site.loyalty_signin }}" rel="noopener"{{ ext|safe }}>Member sign-in</a></div>
  </div>
</section>
<section class="section">
  <div class="wrap two-col">
    <div>{% for d in deals %}
      <div class="form" style="gap:14px" data-season-from="{{ d.starts }}" data-season-to="{{ d.expires }}" hidden>
        <span class="eyebrow">{{ d.eyebrow }}</span>
        <h2 style="font-size:clamp(48px,7vw,80px)">{{ d.headline }}</h2>
        <p style="font-weight:700">{{ d.expires_label }}, 2026</p>
        <p class="note">{{ d.detail }}</p>
        <div class="btn-row"><a class="btn" href="{{ site.app_link }}" rel="noopener" data-track="app_click" data-src="deal-card"{{ ext|safe }}>Get the app to unlock</a></div>
      </div>{% endfor %}
    </div>
    <div class="stack">
      <span class="eyebrow">Not a member yet?</span>
      <h2>Be nice. Earn more.</h2>
      <ul class="perks">{% for p in perks %}<li>{{ p }}</li>{% endfor %}</ul>
      <p class="prose">Download the Square Peg app, create your free account, and you’re in. Points add up on every visit, and members get first dibs on flash promos.</p>
    </div>
  </div>
</section>
<section class="section section--dark on-dark">
  <div class="wrap">
    <div class="section-head"><span class="eyebrow">Points shop</span><h2>What your points get you</h2><p>Redeem in the app.</p></div>
    <div class="ladder">{% for p in points %}<div class="rung"><b>{{ p[0] }}<small>PTS</small></b><span>{{ p[1] }}</span>{% if p|length > 2 %}<em>{{ p[2] }}</em>{% endif %}</div>{% endfor %}</div>
    <div class="btn-row" style="margin-top:28px"><a class="btn btn--flame" href="{{ site.app_link }}" rel="noopener" data-track="app_click" data-src="points"{{ ext|safe }}>Start earning</a><a class="btn btn--ghost" href="{{ u('/locations/') }}" data-open-picker="order">Order now</a></div>
  </div>
</section>
"""

T["fundraisers"] = """
<section class="page-head on-dark">
  {{ img('dining-room-kids', 'Families dining in at Square Peg', eager=True, cls='bg')|safe }}
  <div class="wrap">
    <nav class="crumbs" aria-label="Breadcrumb"><a href="{{ u('/') }}">Home</a><span aria-hidden="true">/</span><span>Fundraisers</span></nav>
    <span class="eyebrow">Every Tuesday · 4pm to close</span>
    <h1>Tuesday Night Fundraisers</h1>
    <p class="lede">Partner with Square Peg and receive 20% of food sales from your supporters. Schools, teams, booster clubs, nonprofits: you promote, they order, we handle the rest.</p>
    <div class="btn-row"><a class="btn" href="#apply">Request a Tuesday</a></div>
  </div>
</section>
<section class="section section--paper">
  <div class="wrap band">
    <div><div class="big-num" aria-hidden="true">20<sup>%</sup></div><p class="note">of qualifying food sales, excluding tax & alcohol</p></div>
    <div class="stack">
      <h2>How it works</h2>
      <ol class="steps">
        <li><div><b>Pick a Tuesday</b><span>We partner with one local organization per Tuesday at each location.</span></div></li>
        <li><div><b>Bring your supporters</b><span>They dine in or pick up between 4pm and close and say who they’re supporting.</span></div></li>
        <li><div><b>Earn 20% back</b><span>We total qualifying food sales and donate 20% to your organization.</span></div></li>
      </ol>
      <p style="font-weight:800">Included: a custom digital flyer, social-ready graphics, server tracking & reporting, and a donation issued after the event.</p>
    </div>
  </div>
</section>
<section class="section" id="apply">
  <div class="wrap two-col">
    <div class="stack">
      <span class="eyebrow">Limited: one group per night</span>
      <h2>Request your Tuesday</h2>
      <p class="prose">Tuesdays book quickly. If your preferred date is taken, we’ll put you on our priority waiting list for the next opening.</p>
      <div class="faq" style="margin-top:12px">{% for q, a in faqs %}<details><summary>{{ q }}</summary><p>{{ a }}</p></details>{% endfor %}</div>
    </div>
    {% if embeds.fundraiser %}{% with e = embeds.fundraiser, fid = 'fundraiser' %}<div class="form-embed" id="fundraiser-booking" style="--h-m:{{ e.mobile }}px;--h-d:{{ e.desktop }}px;--crop:{{ e.crop }}px">
      <div class="embed-frame"><iframe data-src="{{ e.src }}?embed=1" title="{{ e.title }}" loading="lazy" allow="clipboard-write"></iframe>
    <noscript><iframe src="{{ e.src }}?embed=1" title="{{ e.title }}" allow="clipboard-write"></iframe></noscript></div>
      <p class="embed-help">Trouble with the form? <a href="{{ e.src }}" rel="noopener" target="_blank">Open it in a new tab</a>.</p>
    </div>{% endwith %}{% else %}
    <form class="form" name="fundraiser" method="POST" action="{{ u('/thanks/') }}" data-netlify="true" netlify-honeypot="company_website">
      <input type="hidden" name="form-name" value="fundraiser">
      <p class="sr-only"><label>Leave blank <input name="company_website"></label></p>
      <h2>Fundraiser request</h2>
      <div class="field"><label for="fr-org">Organization name</label><input id="fr-org" name="organization" required></div>
      <div class="field-row">
        <div class="field"><label for="fr-name">Your name</label><input id="fr-name" name="contact_name" autocomplete="name" required></div>
        <div class="field"><label for="fr-phone">Phone</label><input id="fr-phone" type="tel" name="phone" autocomplete="tel" required></div>
      </div>
      <div class="field"><label for="fr-email">Email</label><input id="fr-email" type="email" name="email" autocomplete="email" required></div>
      <div class="field-row">
        <div class="field"><label for="fr-loc">Location</label><select id="fr-loc" name="location" required><option value="">Choose…</option>{% for l in locs %}<option>{{ l.name }}</option>{% endfor %}</select></div>
        <div class="field"><label for="fr-date">Preferred Tuesday</label><input id="fr-date" type="date" name="preferred_date" required></div>
      </div>
      <div class="field"><label for="fr-notes">Tell us about your cause</label><textarea id="fr-notes" name="notes"></textarea></div>
      <button class="btn btn--block" type="submit" data-track="lead_submit" data-src="fundraiser">Request my Tuesday</button>
    </form>{% endif %}
  </div>
</section>
"""

T["about"] = """{% macro bento(items) %}<div class="bento">{% for p, a, cap in items %}<figure class="{{ 'b-main' if loop.first else 'b-side' }}">{{ img(p, a, sizes=('(min-width:800px) 60vw, 100vw' if loop.first else '(min-width:800px) 36vw, 50vw'))|safe }}{% if cap %}<figcaption>{{ cap }}</figcaption>{% endif %}</figure>{% endfor %}</div>{% endmacro %}
{% macro feature(p, a, cap) %}<figure class="feature-photo">{{ img(p, a, sizes='(min-width:960px) 540px, 100vw')|safe }}{% if cap %}<figcaption>{{ cap }}</figcaption>{% endif %}</figure>{% endmacro %}

<section class="page-head on-dark">
  {{ img('dough', 'Square Peg dough being made from scratch', eager=True, cls='bg')|safe }}
  <div class="wrap">
    <nav class="crumbs" aria-label="Breadcrumb"><a href="{{ u('/') }}">Home</a><span aria-hidden="true">/</span><span>Our Story</span></nav>
    <span class="eyebrow">Tradition-fueled · Community-driven · Fire-finished</span>
    <h1>The Square Peg Pizzeria story</h1>
    <p class="lede">Great restaurants aren’t built on flour and fire alone. They’re built on people, and on the reactions they feel the moment they walk through the door.</p>
  </div>
</section>
<section class="section">
  <div class="wrap two-col">
    <div class="prose">
      <p>Square Peg Pizzeria was started by UConn alumni who grew up in Hartford and came home to build the kind of place they’d want to hang out in. The first oven was lit in Glastonbury in 2020. Today there are ten Square Pegs, from Storrs Center to Shelton to Delray Beach, Florida.</p>
      <p class="pull">That moment is the product. The pizza is how we get there.</p>
      <p>Our team makes dough fresh from scratch: in our commissary kitchen for the Connecticut Pegs, and in-house at Delray Beach. It’s never frozen. It isn’t the easy way to do it, but it’s the way that gets the head-tilt, the smile and the “wow.”</p>
      <p>We roast, stretch, simmer, press and season with purpose, turning simple ingredients into something that feels familiar and still special. Water. Flour. Time. Heat. Hands that care.</p>
      <p>So this page isn’t really about us. It’s about the families, friends, neighbors and regulars who turn a pizza night into a shared memory: victory slices after long games, first dates, Tuesday fundraisers, and the table that keeps getting bigger.</p>
      <p style="font-weight:800">Whether you’re here for a quick bite, a family tradition, or the start of something new: your table is ready.</p>
      <div class="btn-row" style="margin-top:24px"><a class="btn" href="{{ u('/locations/') }}" data-open-picker="order">{{ icons.bag|safe }}Order now</a><a class="btn btn--line" href="{{ u('/careers/') }}">Join the crew</a></div>
    </div>
    <div>{{ bento([('margherita-board', 'A wood-fired margherita on a board', ''), ('team-kids', 'A local youth team celebrating at Square Peg', ''), ('table-spread', 'A table full of Square Peg favorites', '')]) }}</div>
  </div>
</section>
"""

T["dice"] = """
<section class="page-head on-dark">
  {{ img('table-spread', 'Appetizers on the table at Square Peg', eager=True, cls='bg')|safe }}
  <div class="wrap">
    <nav class="crumbs" aria-label="Breadcrumb"><a href="{{ u('/') }}">Home</a><span aria-hidden="true">/</span><span>Roll the Dice</span></nav>
    <span class="eyebrow">{{ dice.when }}</span>
    <h1>{{ dice.headline }}</h1>
    <p class="lede">Order any full-price appetizer at lunch, roll two dice at your table, and match them for free pizza. No app, no code, nothing to sign up for.</p>
    <div class="btn-row"><a class="btn" href="{{ u('/locations/') }}">{{ icons.pin|safe }}Find your Square Peg</a><a class="btn btn--ghost" href="#rules">The rules</a></div>
  </div>
</section>
<section class="section section--paper">
  <div class="wrap band">
    <div class="dice" aria-hidden="true"><span class="die"><i></i><i></i><i></i><i></i><i></i><i></i></span><span class="die"><i></i><i></i><i></i><i></i><i></i><i></i></span></div>
    <div class="stack">
      <h2>Two dice. Three outcomes.</h2>
      <ol class="steps">{% for a, b in dice.how %}<li><div><b>{{ a }}</b><span>{{ b }}</span></div></li>{% endfor %}</ol>
      <p style="font-weight:800">{{ dice.odds }} Better than most afternoons.</p>
    </div>
  </div>
</section>
<section class="section" id="rules">
  <div class="wrap prose"><h2 style="margin-bottom:18px">The rules, in plain English</h2><p>{{ dice.terms }}</p></div>
</section>
"""

T["sms"] = """
<section class="page-head on-dark"><div class="wrap">
  <nav class="crumbs" aria-label="Breadcrumb"><a href="{{ u('/') }}">Home</a><span aria-hidden="true">/</span><span>SMS Terms</span></nav>
  <span class="eyebrow">Text messages</span><h1>SMS terms</h1>
  <p class="lede">How the Square Peg Pizzeria text message program works.</p></div></section>
<section class="section"><div class="wrap prose">
  {% for h, t in sms %}<h2 style="font-size:28px;margin:28px 0 8px">{{ h }}</h2><p>{{ t }}</p>{% endfor %}
</div></section>
"""

T["promotions"] = """
<section class="page-head on-dark">
  {{ img('oven-pizza', 'A pizza baking in the wood-fired oven', eager=True, cls='bg')|safe }}
  <div class="wrap">
    <nav class="crumbs" aria-label="Breadcrumb"><a href="{{ u('/') }}">Home</a><span aria-hidden="true">/</span><span>Specials</span></nav>
    <span class="eyebrow">Your slice of rewards lives here</span>
    <h1>Specials & promotions</h1>
    <p class="lede">Daily specials, $10 lunches, app rewards and a thank-you for our local heroes. Here’s every way to get more out of your next Square Peg visit.</p>
    <div class="btn-row"><a class="btn btn--flame" href="{{ site.app_link }}" rel="noopener" data-track="app_click" data-src="promos-head"{{ ext|safe }}>Get the app</a><a class="btn btn--ghost" href="{{ u('/deals/') }}">This month’s deal</a></div>
  </div>
</section>
<nav class="menu-jump" aria-label="On this page"><div class="wrap"><a href="#daily">Daily specials</a><a href="#lunch">$10 lunch</a><a href="#app">App rewards</a><a href="#punch">Punch cards</a><a href="#heroes">Local heroes</a><a href="#gift">Gift cards</a></div></nav>
<section class="section" id="daily">
  <div class="wrap">
    <div class="section-head"><span class="eyebrow">After 5pm</span><h2>Daily specials</h2></div>
    <div class="deal-grid">{% for d, name, price, note in promos.daily %}<article class="deal-card" data-ent-day="{{ d[:3] }}"><span class="deal-day">{{ d }}</span><h3>{{ name }}</h3><b class="deal-price">{{ price }}</b><p>{{ note }}</p></article>{% endfor %}</div>
  </div>
</section>
<section class="section section--dark on-dark" id="lunch">
  <div class="wrap two-col">
    <div class="stack">
      <span class="eyebrow">Monday–Friday · 11am–2pm where open · dine-in</span>
      <h2>Lunch specials. Only $10.</h2>
      <p class="prose" style="color:#e6ddd6">Drink included. Clean. Fast. Tasty. That’s lunch done right.</p>
      <p class="note" style="color:#cfc6bf">{{ promos.lunch_note }}</p>
      <ul class="lunch-where">{% for w in lunch_where %}<li><a href="{{ u('/locations/' ~ w.slug ~ '/') }}">{{ w.name }}</a><span>{{ w.when }}, {{ w["from"] }}</span></li>{% endfor %}</ul>
      <div class="btn-row"><a class="btn" href="{{ u('/locations/') }}">{{ icons.pin|safe }}Find a Square Peg</a><a class="btn btn--ghost" href="{{ u('/roll-the-dice/') }}">Roll the dice at lunch</a></div>
    </div>
    <div class="lunch-list">{% for n, dsc in promos.lunch %}<div class="lunch-item"><b>{{ n }}</b><span>{{ dsc }}</span><em>$10</em></div>{% endfor %}</div>
  </div>
</section>
<section class="section" id="app">
  <div class="wrap">
    <div class="section-head"><span class="eyebrow">Inside the Square Peg app</span><h2>Be nice. Earn more.</h2><p>Get $5 off your next order, exclusive in-app deals, flash promos and rewards every time you visit.</p></div>
    <div class="deal-grid">{% for t, dsc in promos.app %}<article class="deal-card"><h3>{{ t }}</h3><p>{{ dsc }}</p></article>{% endfor %}</div>
    <ul class="perks perks--row">{% for pk in promos.app_perks %}<li>{{ pk }}</li>{% endfor %}</ul>
    <div class="btn-row"><a class="btn btn--dark" href="{{ site.app_link }}" rel="noopener" data-track="app_click" data-src="promos-app"{{ ext|safe }}>Download the app</a><a class="btn btn--line" href="{{ u('/deals/') }}">Points shop & monthly deal</a></div>
  </div>
</section>
<section class="section section--paper" id="punch">
  <div class="wrap">
    <div class="section-head"><span class="eyebrow">Digital punch cards, in the app</span><h2>Buy six. The next one’s on us.</h2></div>
    <div class="punch-grid">{% for t, when in promos.punch %}<article class="punch"><div class="holes" aria-hidden="true">{% for i in range(6) %}<i></i>{% endfor %}<i class="free">FREE</i></div><h3>{{ t }}</h3><p class="note">{{ when }}</p></article>{% endfor %}</div>
  </div>
</section>
<section class="section" id="heroes">
  <div class="wrap heroes">
    <div class="big-num" aria-hidden="true">15<sup>%</sup></div>
    <div class="stack"><span class="eyebrow">A salute to our local heroes</span><h2>15% off for those who serve.</h2><p class="prose">{{ promos.heroes }}</p></div>
  </div>
</section>
<section class="section section--dark on-dark" id="gift">
  <div class="wrap gift-band">
    <div class="stack"><span class="eyebrow">Gift cards</span><h2>Give the gift of pizza.</h2><p class="prose" style="color:#e6ddd6">Birthdays, teachers, coaches, thank-yous. Square Peg gift cards work at every location.</p></div>
    <a class="btn btn--flame" href="{{ site.gift_cards_url }}" rel="noopener" data-track="giftcard_click" data-src="promos"{{ ext|safe }}>Buy a gift card</a>
  </div>
</section>
"""

T["game_day"] = """
<section class="page-head on-dark gd-head">
  {{ img('oven-fire', 'Pizza in the wood-fired oven', eager=True, cls='bg')|safe }}
  <div class="wrap">
    <nav class="crumbs" aria-label="Breadcrumb"><a href="{{ u('/') }}">Home</a><span aria-hidden="true">/</span><a href="{{ u('/promotions/') }}">Specials</a><span aria-hidden="true">/</span><span>Game Day</span></nav>
    <span class="eyebrow">{{ gd.tagline }}</span>
    <h1>Game day <span class="gd-hot">specials</span></h1>
    <p class="lede">Food, drinks, football. Wood-fired pizza, cold drinks and every game on — all season long at nine Square Pegs.</p>
    <div class="btn-row"><a class="btn" href="#pizzas">See the game day pizzas</a><a class="btn btn--ghost" href="{{ u('/locations/') }}">Find your Peg</a></div>
  </div>
</section>

<div class="gd-off" data-season-from="{{ gd.season_from }}" data-season-to="{{ gd.season_to }}" data-season-invert hidden>
  <div class="wrap">
    <h2>Game day specials are back next season.</h2>
    <p>Our football specials run from September through the big game. In the meantime there’s still plenty on — daily specials, rewards and a wood-fired oven that never cools down.</p>
    <div class="btn-row"><a class="btn" href="{{ u('/promotions/') }}">See what’s on now</a><a class="btn btn--ghost" href="{{ u('/entertainment/') }}">Trivia, bingo &amp; DJ nights</a></div>
  </div>
</div>

<div data-season-from="{{ gd.season_from }}" data-season-to="{{ gd.season_to }}">
<section class="section section--dark on-dark gd-band-wrap">
  <div class="wrap">
    <div class="gd-band">{% for price, what, when, pic in gd.band %}<div class="gd-band-item">
      <div class="gd-band-text"><b>{{ price }}</b><span>{{ what }}</span><em>{{ when }}</em></div>
      <div class="gd-band-pic">{{ img(pic, what, sizes='110px')|safe }}</div>
    </div>{% endfor %}</div>
    <p class="note gd-band-note">Game day pricing runs while football is on. Ask your server what’s playing.</p>
  </div>
</section>

<nav class="menu-jump" aria-label="On this page"><div class="wrap"><a href="#cocktails">Cocktails</a><a href="#mocktails">Mocktails</a><a href="#pizzas">Game day pizzas</a><a href="#sunday-ticket">Sunday Ticket</a><a href="#where">Where</a></div></nav>

<section class="section" id="cocktails">
  <div class="wrap">
    <div class="section-head"><span class="eyebrow">{{ gd.cocktails_price }}</span><h2>Game day cocktails</h2></div>
    <div class="gd-grid">{% for name, style, parts, garnish in gd.cocktails %}<article class="gd-card">
      <header><h3>{{ name }}</h3>{% if style %}<span class="gd-style">{{ style }}</span>{% endif %}</header>
      <ul>{% for p in parts %}<li>{{ p }}</li>{% endfor %}</ul>
      <p class="gd-garnish">{{ garnish }}</p>
    </article>{% endfor %}</div>
  </div>
</section>

<section class="section section--paper" id="mocktails">
  <div class="wrap">
    <div class="section-head"><span class="eyebrow">{{ gd.mocktails_price }} · no alcohol</span><h2>Mocktails</h2></div>
    <div class="gd-grid gd-grid--two">{% for name, style, parts, garnish in gd.mocktails %}<article class="gd-card gd-card--zero">
      <header><h3>{{ name }}</h3>{% if style %}<span class="gd-style">{{ style }}</span>{% endif %}</header>
      <ul>{% for p in parts %}<li>{{ p }}</li>{% endfor %}</ul>
      <p class="gd-garnish">{{ garnish }}</p>
    </article>{% endfor %}</div>
  </div>
</section>

<section class="section section--dark on-dark" id="pizzas">
  <div class="wrap">
    <div class="section-head"><span class="eyebrow">{{ gd.pizza_price }} · same price on both</span><h2>Game day pizzas</h2></div>
    <div class="gd-pizzas">{% for name, pic, style, parts in gd.pizzas %}<article class="gd-pizza">
      <div class="gd-pizza-pic">{{ img(pic, name ~ ' — ' ~ style ~ ' pizza at Square Peg', sizes='(min-width:760px) 50vw, 100vw')|safe }}</div>
      <div class="gd-pizza-body">
        <span class="gd-pizza-kicker">{{ style }}</span>
        <h3>{{ name }}</h3>
        <p class="gd-pizza-parts">{{ parts|join(' · ') }}</p>
      </div>
    </article>{% endfor %}</div>
    <div class="btn-row gd-order"><a class="btn" href="{{ site.order_picker_toast }}" rel="noopener" data-track="order_click" data-src="game-day"{{ ext|safe }}>Order a game day pie</a><a class="btn btn--ghost" href="{{ u('/our-menu/') }}">See the full menu</a></div>
  </div>
</section>

<section class="section section--paper" id="sunday-ticket">
  <div class="wrap">
    <div class="section-head"><span class="eyebrow">Sundays start here</span><h2>NFL Sunday Ticket</h2></div>
    <div class="gd-st">
      <div class="gd-st-copy">
        <p class="lede">Every live out-of-market Sunday afternoon game, on our screens. Bring the crew, order a pie, and watch your team even when the local channels aren’t carrying them.</p>
        <p class="gd-st-at"><b>Watch it at:</b> {% for l in st_locs %}<a href="{{ u('/locations/' ~ l.slug ~ '/') }}">{{ l.short or l.name }}</a>{% if not loop.last %} · {% endif %}{% endfor %}</p>
        <p class="note">{{ gd.sunday_ticket_note }}</p>
        <div class="btn-row"><a class="btn" href="{{ u('/locations/') }}">Hours &amp; directions</a></div>
      </div>
      <figure class="gd-st-art">{{ img('sunday-ticket', 'NFL Sunday Ticket for Business from EverPass: watch every live out-of-market Sunday game here', sizes='(min-width:900px) 420px, 92vw')|safe }}</figure>
    </div>
  </div>
</section>

<section class="section" id="where">
  <div class="wrap">
    <div class="section-head"><span class="eyebrow">All games. All season long.</span><h2>Where to watch</h2></div>
    <p class="lede">Game day drinks are on at every Square Peg with a bar, and a full bar is coming soon to Bolton. Wherever you watch, the pizza is on.</p>
    <ul class="town-list gd-where">{% for l in gd_locs %}<li><a href="{{ u('/locations/' ~ l.slug ~ '/') }}"><b>{{ l.short or l.name }}</b><span>{{ l.city }}, {{ l.state }}{% if l.sunday_ticket %} · <em>Sunday Ticket</em>{% endif %}</span></a></li>{% endfor %}</ul>
    <p class="note">Please drink responsibly. Must be 21+ to order alcohol; ID required.</p>
  </div>
</section>
</div>
"""

# The trivia-and-bingo deal, in one place. It appears on the entertainment
# page and on every location page that runs a game, and a band written twice
# is a band that will say two different prices by March.
GAME_DEAL_BAND = """
{% if gdeal.live %}<section class="section tb-band" aria-label="Trivia and bingo deal">
  <div class="wrap">
    <div class="tb">
      <div class="tb-ball" aria-hidden="true"><span>{{ gdeal.number }}</span></div>
      <div class="tb-copy">
        <span class="eyebrow">{{ gdeal.eyebrow }}</span>
        <h2>{{ gdeal.head }}</h2>
        <ul class="tb-what">
          <li><svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">
            <path fill="currentColor" d="M12 22 L1 6 C5 1.5 19 1.5 23 6 Z"/>
            <path fill="none" stroke="#f4f2f0" stroke-width="1.7" stroke-linecap="round" d="M3 5.6 C6.5 2.2 17.5 2.2 21 5.6"/>
            <circle cx="8.2" cy="10.6" r="2.1" fill="#f4f2f0"/>
            <circle cx="15.3" cy="10.1" r="1.9" fill="#f4f2f0"/>
            <circle cx="11.8" cy="15.3" r="1.7" fill="#f4f2f0"/>
          </svg>{{ gdeal.what[0] }}</li>
          <li><svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">
            <path fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" d="M13.2 5 L16.2 1"/>
            <path fill="currentColor" d="M5.5 7 L18.5 7 L16.6 22 L7.4 22 Z"/>
            <rect x="4.3" y="3.9" width="15.4" height="3.1" fill="currentColor"/>
            <path fill="none" stroke="#f4f2f0" stroke-width="1.1" d="M5.7 6.5 L18.3 6.5"/>
          </svg>{{ gdeal.what[1] }}</li>
        </ul>
        <p class="note">{{ gdeal.deck }} {{ gdeal.fine }}</p>
      </div>
      <div class="tb-price"><b>{{ gdeal.price }}</b><span>both</span></div>
    </div>
  </div>
</section>{% endif %}
"""

T["entertainment"] = """
<section class="page-head on-dark">
  {{ img('friends-holiday', 'Friends enjoying a night out at Square Peg', eager=True, cls='bg')|safe }}
  <div class="wrap">
    <nav class="crumbs" aria-label="Breadcrumb"><a href="{{ u('/') }}">Home</a><span aria-hidden="true">/</span><span>Entertainment</span></nav>
    <span class="eyebrow">Trivia · Bingo · DJ nights</span>
    <h1>Trivia, bingo & live DJ nights</h1>
    <p class="lede">More than dinner. It’s a night out. Weekly entertainment at {{ ent_count }} Square Pegs, plus private celebrations any night of the week.</p>
    <div class="btn-row"><a class="btn" href="#lineup">See the weekly lineup</a><a class="btn btn--ghost" href="{{ u('/large-party-reservations/') }}">Reserve for a group</a></div>
  </div>
</section>
__GAME_DEAL_BAND__
{% if events_all %}<section class="section tix-band" id="tickets" data-season-from="2000-01-01" data-season-to="{{ events_all[-1].date }}" hidden>
  <div class="wrap">
    <div class="section-head"><span class="eyebrow">Coming up</span><h2>Special events</h2></div>
    <div class="ev-grid">{% for e in events_all %}<article class="ev-card" data-season-from="{{ e.announce }}" data-season-to="{{ e.date }}" hidden>
      <div class="ev-when"><span class="mo">{{ e.mon }}</span><b>{{ e.day }}</b><span class="dow">{{ e.weekday[:3] }}</span></div>
      <div class="ev-body">
        <h3>{{ e.title }}</h3>
        <p class="note">Square Peg {{ e.loc.short or e.loc.name }} · {{ e.loc.city }}, {{ e.loc.state }}</p>
        <ul class="ev-meta">{% for m in e.meta %}<li>{{ m }}</li>{% endfor %}</ul>
        {% if e.url %}<a class="link-arrow" href="{{ e.url }}" rel="noopener"{{ ext|safe }} data-track="event_ticket_click" data-src="{{ e.loc.slug }}-entertainment">{{ e.cta or 'Get tickets' }} →</a>{% endif %}
      </div>
    </article>{% endfor %}</div>
  </div>
</section>{% endif %}
<section class="section section--paper" id="tonight">
  <div class="wrap">
    <div class="section-head"><span class="eyebrow">Happening today</span><h2>Tonight at Square Peg</h2></div>
    <div class="tonight" data-tonight><p class="note">Loading tonight’s lineup…</p></div>
  </div>
</section>
<section class="section" id="lineup">
  <div class="wrap">
    <div class="section-head"><span class="eyebrow">Every week</span><h2>What’s happening at each Square Peg</h2></div>
    <div class="ent-grid">{% for slug in ent_slugs %}{% set l = loc_by_slug[slug] %}<article class="ent-card">
      <header><h3><a href="{{ u('/locations/' ~ slug ~ '/') }}">{{ l.short or l.name }}</a></h3><span class="note">{{ l.city }}, {{ l.state }}</span></header>
      {% for d, e, t, fr in ent.get(slug, []) %}<div class="ent-row" data-ent-day="{{ d }}"{% if fr %} data-ent-from="{{ fr }}"{% endif %}><b>{{ day_names[d] }}</b><span>{{ e }}{% if fr %} <i class="ent-soon">from {{ ent_from(fr) }}</i>{% endif %}</span><em>{{ t }}</em></div>{% endfor %}
      {% for iso, what, when, label in ent_dates_all.get(slug, []) %}<div class="ent-row is-dated" data-season-from="2000-01-01" data-season-to="{{ iso }}" hidden><b>{{ label }}</b><span>{{ what }} <i class="ent-once">one night</i></span><em>{{ when }}</em></div>{% endfor %}
      {% for e in events_by_slug.get(slug, []) %}<div class="ent-row is-ticketed" data-season-from="{{ e.announce }}" data-season-to="{{ e.date }}" hidden><b>{{ e.weekday[:3] }} {{ e.mon }} {{ e.day }}</b><span>{% if e.url %}<a href="{{ e.url }}" rel="noopener"{{ ext|safe }} data-track="event_ticket_click" data-src="{{ slug }}-lineup">{{ e.title }}</a> <i class="ent-ticket">tickets</i>{% else %}{{ e.title }} <i class="ent-once">one night</i>{% endif %}</span><em>{{ e.meta[0] }}</em></div>{% endfor %}
      <a class="btn btn--sm btn--line" href="{{ u('/locations/' ~ slug ~ '/') }}" aria-label="Hours & directions: Square Peg {{ l.short or l.name }}">Hours & directions</a>
    </article>{% endfor %}</div>
    <p class="note" style="margin-top:20px">Schedules can change for holidays and special events. Call your location to confirm.</p>
    <div class="class-band"><div><span class="eyebrow">Monthly</span><h3>Pizza-making classes</h3><p>Adult classes every month, plus kids’ classes for $10. Stretch, top and fire your own pie.</p></div><div class="btn-row"><a class="btn" href="{{ site.events_calendar_url }}" target="_blank" rel="noopener" data-track="classes_click" data-src="entertainment">See dates & get tickets</a><a class="btn btn--line" href="{{ u('/private-events/') }}#classes">About the classes</a></div></div>
  </div>
</section>
"""

T["caught"] = """
<section class="page-head on-dark caught-head">
  {{ img('sp-hero-board', 'Wood-fired pizzas on a board beside Square Peg Pizzeria boxes', eager=True, cls='bg')|safe }}
  <div class="wrap">
    <span class="eyebrow">The evidence</span>
    <h1>Fine. Here are<br>the photos.</h1>
    <p class="lede">Nobody cheated on anybody. There is no Kevin. But somebody around here has been settling for worse pizza, and we have reason to believe it&rsquo;s you.</p>
    <p class="caught-sub">You scanned it. Honestly? Respect.</p>
  </div>
</section>

<section class="section section--dark on-dark">
  <div class="wrap">
    <div class="section-head"><span class="eyebrow">Submitted into evidence</span><h2>What you did</h2></div>
    <div class="shots">
      {% for pic, ex, name, line in shots %}<figure class="shot">
        {{ img(pic, name ~ ' at Square Peg Pizzeria', sizes='(min-width:900px) 33vw, 100vw')|safe }}
        <figcaption><b>{{ ex }} &middot; {{ name }}</b><span>{{ line }}</span></figcaption>
      </figure>{% endfor %}
    </div>
    <p class="note caught-note">Every pie wood-fired, on dough made fresh from scratch. Never frozen. That&rsquo;s the whole case.</p>
  </div>
</section>

<section class="section section--paper" id="rewards">
  <div class="wrap two-col">
    <div class="stack">
      <span class="eyebrow">We&rsquo;re willing to move past this</span>
      <h2>Here&rsquo;s $5 to start over.</h2>
      <p class="prose">Join Square Peg Rewards and a <b>$5 welcome reward</b> lands in your account. It&rsquo;s free, it takes about a minute, and you earn points on every visit after that.</p>
      <ul class="checks">{% for perk in app_perks %}<li><div>{{ perk }}</div></li>{% endfor %}</ul>
      <div class="btn-row">
        <a class="btn" href="{{ site.loyalty_signup }}" rel="noopener"{{ ext|safe }} data-track="rewards_join" data-src="caught">Claim my $5</a>
        <a class="btn btn--line" href="{{ site.app_link }}" rel="noopener"{{ ext|safe }} data-track="app_click" data-src="caught">Get the app</a>
      </div>
      <p class="note">New members only. One welcome reward per person, because we&rsquo;ve been burned before.</p>
      <div class="already"><b>Already a member?</b> <span>Your points are sitting right there, quietly judging you.</span> <a class="link-arrow" href="{{ site.loyalty_signin }}" rel="noopener"{{ ext|safe }} data-track="rewards_signin" data-src="caught">Check your balance &rarr;</a></div>
    </div>
    <div class="stack">
      <div class="points-card">
        <span class="eyebrow">Then it keeps going</span>
        <ul class="points">{% for row in points[:5] %}<li><b>{{ row[0] }} pts</b><span>{{ row[1] }}</span></li>{% endfor %}</ul>
        <p class="note">Points on every order, in-store or online.</p>
      </div>
    </div>
  </div>
</section>

<section class="section">
  <div class="wrap">
    <div class="section-head"><span class="eyebrow">Ten locations</span><h2>Go make it right</h2></div>
    <p class="prose">Nine across Connecticut and one in Delray Beach, Florida. Pick the one closest to wherever you are being suspicious.</p>
    <div class="btn-row"><a class="btn" href="{{ u('/locations/') }}">{{ icons.pin|safe }}Find your Square Peg</a><a class="btn btn--line" href="{{ site.menu_url }}" data-open-picker="menu">See the menu</a></div>
    <p class="note caught-fine">No Kevins were harmed in the making of this flyer. Any resemblance to an actual Kevin is a coincidence and, frankly, his business.</p>
  </div>
</section>
"""

T["evidence"] = """
<section class="page-head on-dark ev-head">
  {{ img('sp-three-pies', 'Three wood-fired pizzas on a board at Square Peg Pizzeria', eager=True, cls='bg')|safe }}
  <div class="wrap">
    <span class="eyebrow">Case closed</span>
    <h1>Here&rsquo;s the<br>evidence.</h1>
    <p class="lede">Your motivation to cook is not coming back. It has been gone since about 5:30. We checked, and honestly we didn&rsquo;t look that hard, because the alternative is right here.</p>
    <div class="btn-row">
      <a class="btn" href="{{ site.order_picker_toast }}" rel="noopener"{{ ext|safe }} data-track="order_click" data-src="evidence">{{ icons.bag|safe }}Order now</a>
      <a class="btn btn--ghost" href="{{ u('/locations/') }}">{{ icons.pin|safe }}Find your Square Peg</a>
    </div>
  </div>
</section>

<section class="section section--dark on-dark">
  <div class="wrap">
    <div class="section-head"><span class="eyebrow">Exhibit one</span><h2>The pizza</h2></div>
    <p class="prose ev-sub">Dough made fresh from scratch, never frozen. Eighty seconds in a wood fire. Red or white, Neo-Neapolitan rounds or crispy-edged Detroit style, gluten-free 12&Prime; crust and vegan cheese on anything.</p>
    <div class="ev-pies">{% for n, d, pic in sigs %}<figure class="ev-pie">
      {{ img(pic, n ~ ' pizza at Square Peg Pizzeria', sizes='(min-width:900px) 25vw, 50vw')|safe }}
      <figcaption><b>{{ n }}</b><span>{{ d }}</span></figcaption>
    </figure>{% endfor %}</div>
  </div>
</section>

<section class="section section--paper">
  <div class="wrap">
    <div class="section-head"><span class="eyebrow">Exhibit two</span><h2>Everything else</h2></div>
    <p class="prose">Not in a pizza mood? Nobody has to know what you ordered.</p>
    <div class="ev-menu">{% for title, items in menu_bits %}<div class="ev-col">
      <h3>{{ title }}</h3>
      <ul>{% for n, d in items %}<li><b>{{ n }}</b><span>{{ d }}</span></li>{% endfor %}</ul>
    </div>{% endfor %}</div>
    <div class="btn-row ev-order">
      <a class="btn" href="{{ site.order_picker_toast }}" rel="noopener"{{ ext|safe }} data-track="order_click" data-src="evidence-menu">{{ icons.bag|safe }}Start an order</a>
      <a class="btn btn--line" href="{{ u('/our-menu/') }}">See the full menu</a>
    </div>
  </div>
</section>

<section class="section section--dark on-dark">
  <div class="wrap two-col">
    <div class="stack">
      <span class="eyebrow">While you&rsquo;re not cooking</span>
      <h2>Get $5 for showing up.</h2>
      <p class="prose" style="color:#e6ddd6">Join Square Peg Rewards and a <b>$5 welcome reward</b> lands in your account. Free, takes a minute, and you earn points every visit after that.</p>
      <div class="btn-row">
        <a class="btn" href="{{ site.loyalty_signup }}" rel="noopener"{{ ext|safe }} data-track="rewards_join" data-src="evidence">Claim my $5</a>
        <a class="btn btn--ghost" href="{{ site.app_link }}" rel="noopener"{{ ext|safe }} data-track="app_click" data-src="evidence">Get the app</a>
      </div>
      <p class="note" style="color:#cfc6bf">Already a member? <a href="{{ site.loyalty_signin }}" rel="noopener"{{ ext|safe }} data-track="rewards_signin" data-src="evidence">Check your balance &rarr;</a></p>
    </div>
    <div class="stack">
      <div class="ev-box">
        <span class="eyebrow">Ten locations</span>
        <h3>Pickup, delivery or a table</h3>
        <p>Nine across Connecticut and one in Delray Beach, Florida. Order online, or come sit down and let someone else do the dishes too.</p>
        <div class="btn-row"><a class="btn btn--sm" href="{{ u('/locations/') }}">{{ icons.pin|safe }}Find the closest one</a></div>
      </div>
    </div>
  </div>
  <div class="wrap"><p class="note ev-fine">No motivation was recovered in the making of this page. We&rsquo;re not looking for it either.</p></div>
</section>
"""

T["links"] = """
<section class="linkpage">
  <div class="wrap">
    <a class="link-logo" href="{{ u('/') }}" aria-label="Square Peg Pizzeria home">
      {{ logo_img("260px", 280, widths=(280, 360, 480))|safe }}
    </a>
    <p class="link-lede">Wood-fired pizza, ten locations, dough made fresh from scratch.<br>Everything you might be looking for is right here.</p>

    {# A dated row ships VISIBLE and is hidden by JS once the date passes, rather
       than shipping hidden and being revealed. This page is the Instagram bio
       destination: a link that needs JavaScript to appear is a link that doesn't
       work when JavaScript fails, which is the one thing this page cannot do.
       The cost is a brief flash of a finished campaign the morning after it
       ends, which is the cheaper mistake. #}
    <ul class="link-list">{% for label, dest, sub, hot, show_from, show_until in links_rows %}
      <li{% if show_from %} data-season-from="{{ show_from }}"{% endif %}{% if show_until %} data-season-to="{{ show_until }}"{% endif %}><a class="link-row{{ ' is-hot' if hot }}"
             href="{% if dest == 'ORDER' %}{{ site.order_picker_toast }}{% elif dest == 'GIFT' %}{{ site.gift_cards_url }}{% elif dest.startswith('http') %}{{ dest }}{% else %}{{ u(dest) }}{% endif %}"
             {% if dest in ('ORDER', 'GIFT') or dest.startswith('http') %}rel="noopener"{{ ext|safe }}{% endif %}
             data-track="link_click" data-src="{{ label|lower|replace(' ', '-') }}">
        <span class="link-label">{{ label }}</span>
        {% if sub %}<span class="link-sub">{{ sub }}</span>{% endif %}
        <span class="link-arrow" aria-hidden="true">{{ icons.arrow|safe }}</span>
      </a></li>{% endfor %}
    </ul>

    <div class="link-social">
      <a href="{{ site.facebook }}" rel="noopener"{{ ext|safe }}>Facebook</a>
      <a href="{{ site.instagram }}" rel="noopener"{{ ext|safe }}>Instagram</a>
      <a href="{{ u('/contact/') }}">Contact</a>
    </div>
    <p class="link-foot">Be Nice. &mdash; Square Peg Pizzeria</p>
  </div>
</section>
"""

T["townpage"] = """
<section class="page-head on-dark">
  {{ img(tp.hero, tp.h1 ~ ' at Square Peg Pizzeria', eager=True, cls='bg')|safe }}
  <div class="wrap">
    <nav class="crumbs" aria-label="Breadcrumb"><a href="{{ u('/') }}">Home</a><span aria-hidden="true">/</span><a href="{{ u('/locations/') }}">Locations</a><span aria-hidden="true">/</span><span>{{ tp.h1 }}</span></nav>
    <span class="eyebrow">{{ tp.eyebrow }}</span>
    <h1>{{ tp.h1 }}</h1>
    <p class="lede">{{ tp.lede|safe }}</p>
    <div class="btn-row">
      <a class="btn" href="{{ order(store) }}" rel="noopener"{{ ext|safe }} data-track="order_click" data-src="{{ tp.slug }}">{{ icons.bag|safe }}Order from {{ store.name }}</a>
      <a class="btn btn--ghost" href="tel:{{ store.tel }}" data-track="call_click" data-src="{{ tp.slug }}">{{ icons.phone|safe }}{{ store.phone }}</a>
    </div>
  </div>
</section>

<section class="section section--paper">
  <div class="wrap">
    <div class="loc-strip">
      <div><span class="eyebrow">Where</span><p><b>{{ store.street }}</b><br>{{ store.city }}, {{ store.state }} {{ store.zip }}</p></div>
      <div><span class="eyebrow">Open now?</span><p><span class="status" data-status="{{ store.slug }}">Hours</span></p></div>
      <div><span class="eyebrow">The full page</span><p><a class="link-arrow" href="{{ u('/locations/' ~ store.slug ~ '/') }}">{{ store.name }} hours, menu &amp; directions</a></p></div>
    </div>
  </div>
</section>

{% for sec in tp.sections %}
<section class="section{{ ' section--paper' if loop.index0 % 2 else '' }}">
  <div class="wrap{{ ' two-col' if sec.img else '' }}"{% if sec.img %} style="align-items:center"{% endif %}>
    <div class="stack">
      <div class="section-head"><span class="eyebrow">{{ sec.eyebrow|safe }}</span><h2>{{ sec.head|safe }}</h2></div>
      <div class="prose-block">{% for para in sec.paras %}<p>{{ para|safe }}</p>{% endfor %}</div>
      {% if sec.ctas %}<div class="btn-row">{% for label, href in sec.ctas %}<a class="btn{{ ' btn--line' if not loop.first else '' }}" href="{{ u(href) }}">{{ label }}</a>{% endfor %}</div>{% endif %}
    </div>
    {% if sec.img %}<figure class="feature-photo tp-art">{{ img(sec.img[0], sec.img[1], sizes='(min-width:960px) 380px, 70vw')|safe }}</figure>{% endif %}
  </div>
</section>
{% endfor %}

<section class="section">
  <div class="wrap">
    <div class="section-head"><span class="eyebrow">Asked and answered</span><h2>{{ tp.h1 }}: the questions</h2></div>
    <div class="faq">{% for q, a in tp.faq %}<details><summary>{{ q|safe }}</summary><p>{{ a|safe }}</p></details>{% endfor %}</div>
  </div>
</section>

<section class="section section--paper">
  <div class="wrap cta-foot">
    <h2>Eat at {{ store.name }}.</h2>
    <p class="prose">{{ store.street }}, {{ store.city }}, {{ store.state }} {{ store.zip }} &middot; {{ store.phone }}</p>
    <div class="btn-row">
      <a class="btn" href="{{ order(store) }}" rel="noopener"{{ ext|safe }} data-track="order_click" data-src="{{ tp.slug }}-foot">{{ icons.bag|safe }}Order from {{ store.name }}</a>
      <a class="btn btn--line" href="{{ u('/locations/' ~ store.slug ~ '/') }}">Hours &amp; directions</a>
      <a class="btn btn--line" href="{{ u('/our-menu/') }}">See the menu</a>
    </div>
  </div>
</section>
"""

T["tft"] = """
<section class="page-head on-dark tft-head">
  {{ img('kid-slice', 'A boy grinning over a slice of Square Peg pizza', eager=True, cls='bg')|safe }}
  <div class="wrap">
    <nav class="crumbs" aria-label="Breadcrumb"><a href="{{ u('/') }}">Home</a><span aria-hidden="true">/</span><span>Toys for Tots</span></nav>
    <span class="eyebrow">{{ tft.eyebrow }}{% if tft.window %} &middot; {{ tft.window }}{% endif %}</span>
    <h1>{{ tft.h1 }}</h1>
    <p class="lede">{{ tft.lede }}</p>
    <div class="btn-row">
      <a class="btn" href="#drop-off">{{ icons.pin|safe }}See the drop-off list</a>
      <a class="btn btn--ghost" href="{{ tft.org_url }}" rel="noopener nofollow" target="_blank">About Toys for Tots</a>
    </div>
  </div>
</section>

{# ---- PLACEHOLDER: the collection dates -------------------------------- #}
{% if tft.window %}
<section class="section section--paper">
  <div class="wrap">
    <div class="section-head">
      <span class="eyebrow">When</span>
      <h2>{{ tft.window }}</h2>
      <p>{{ tft.window_note }}</p>
    </div>
  </div>
</section>
{% else %}
<section class="section section--paper">
  <div class="wrap"><div class="tft-todo">
    <span>Placeholder &mdash; collection dates</span>
    <b>Dates to come</b>
    <p>Set <code>TFT["window"]</code> in data/content.py, e.g. &ldquo;November 14 &ndash; December 15&rdquo;.
      This block becomes the real dates and this placeholder disappears.</p>
  </div></div>
</section>
{% endif %}

<section class="section tft-steps">
  <div class="wrap">
    <div class="section-head">
      <span class="eyebrow">Three things, and that&rsquo;s it</span>
      <h2>How it works</h2>
    </div>
    <ol class="steps steps--row">
      {% for head, body in tft.steps %}<li><div><b>{{ head }}</b><span>{{ body }}</span></div></li>{% endfor %}
    </ol>
  </div>
</section>

{# ---- PLACEHOLDER: what a guest gets for bringing a toy ----------------- #}
{% if tft.offer_head and tft.offer_body %}
<section class="section section--dark tft-offer">
  <div class="wrap cta-foot">
    <span class="eyebrow">Bring a toy, get this</span>
    <h2>{{ tft.offer_head }}</h2>
    <p class="lede">{{ tft.offer_body }}</p>
    {% if tft.offer_fine %}<p class="note">{{ tft.offer_fine }}</p>{% endif %}
  </div>
</section>
{% else %}
<section class="section">
  <div class="wrap"><div class="tft-todo">
    <span>Placeholder &mdash; the promotion</span>
    <b>Offer to come</b>
    <p>Set <code>TFT["offer_head"]</code>, <code>offer_body</code> and optionally
      <code>offer_fine</code>. Until all of it is filled in this placeholder shows
      instead, so a half-written offer can never go live.</p>
  </div></div>
</section>
{% endif %}

<section class="section section--paper">
  <div class="wrap two-col">
    <div class="stack">
      <span class="eyebrow">Yes please</span>
      <h2>What to bring</h2>
      <ul class="checks">{% for i in tft.yes %}<li>{{ i }}</li>{% endfor %}</ul>
    </div>
    <div class="stack">
      <span class="eyebrow">Can&rsquo;t accept</span>
      <h2>What we can&rsquo;t take</h2>
      <ul class="checks checks--no">{% for i in tft.no %}<li>{{ i }}</li>{% endfor %}</ul>
      <p class="note">Not us being difficult &mdash; these are the program&rsquo;s own
        rules, and anything outside them can&rsquo;t be handed on.</p>
    </div>
  </div>
</section>

<section class="section section--paper" id="giving">
  <div class="wrap">
    <div class="section-head">
      <span class="eyebrow">{{ tft.giving.name }} &middot; {{ tft.giving.when }}</span>
      <p class="tft-state" data-season-to="{{ tft.giving.eve }}"{{ ' hidden' if today > tft.giving.eve }}>Starts {{ tft.giving.starts_long }}</p>
      <p class="tft-state" data-season-from="{{ tft.giving.starts }}" data-season-to="{{ tft.giving.ends }}"{{ ' hidden' if today < tft.giving.starts or today > tft.giving.ends }}>On now &mdash; through Thanksgiving</p>
      <p class="tft-state" data-season-from="{{ tft.giving.after }}"{{ ' hidden' if today < tft.giving.after }}>That&rsquo;s a wrap. Thank you.</p>
      <h2>{{ tft.giving.head }}</h2>
      <p>{{ tft.giving.lede }}</p>
    </div>
    <ul class="checks">{% for i in tft.giving.yes %}<li>{{ i }}</li>{% endfor %}</ul>
    <p class="note">{{ tft.giving.note }}</p>
  </div>
</section>

<section class="section" id="drop-off">
  <div class="wrap">
    <div class="section-head">
      <span class="eyebrow">{{ tft.locations|length }} Connecticut locations</span>
      <h2>Where to drop off</h2>
      <p>Toys, and food through November, at every Square Peg in Connecticut.
        Opening hours are on each location&rsquo;s page. <b>Delray Beach collects for
        {{ tft.delray.org }} instead</b> &mdash; see below.</p>
    </div>
    <ul class="tft-locs">
      {% for l in locs if l.name in tft.locations %}<li>
        <a href="{{ u('/locations/' ~ l.slug ~ '/') }}"><b>{{ l.name }}</b></a>
        <address>{{ l.street }}<br>{{ l.city }}, {{ l.state }} {{ l.zip }}</address>
        <a class="phone" href="tel:{{ tel(l.phone) }}" data-track="call_click" data-loc="{{ l.slug }}">{{ l.phone }}</a>
      </li>{% endfor %}
    </ul>

    <aside class="tft-delray" data-season-to="{{ tft.delray.deadline }}"{{ ' hidden' if today > tft.delray.deadline }}>
      <span class="eyebrow">{{ tft.delray.loc }} &middot; a different drive</span>
      <h3>{{ tft.delray.org }} {{ tft.delray.campaign }}</h3>
      <p>Our Florida Peg collects for <b>{{ tft.delray.org }}</b> rather than Toys for Tots
        &mdash; their {{ tft.delray.sub }} for {{ tft.delray.who }}.
        {{ tft.delray.takes }}, by <b>{{ tft.delray.deadline_long }}</b>. {{ tft.delray.ages }}.</p>
      <div class="btn-row">
        <a class="btn btn--line" href="{{ tft.delray.list_url }}" rel="noopener"{{ ext|safe }}>See their gift list</a>
        <a class="btn btn--line" href="{{ u('/locations/delray-beach-fl/') }}">Square Peg {{ tft.delray.loc }}</a>
      </div>
      <p class="note">{{ tft.delray.sponsor }}.</p>
    </aside>
  </div>
</section>

<section class="section section--paper">
  <div class="wrap cta-foot">
    <span class="eyebrow">The program</span>
    <h2>Where the toys actually go.</h2>
    <p class="lede">Toys collected at our Connecticut locations go to local Marine
      Toys for Tots coordinators and are distributed to families in the same
      community. To read about the program or find the campaign nearest you:</p>
    <div class="btn-row">
      <a class="btn" href="{{ tft.chapter_url }}" rel="noopener nofollow" target="_blank">Find your local campaign</a>
      <a class="btn btn--line" href="{{ tft.org_url }}" rel="noopener nofollow" target="_blank">toysfortots.org</a>
    </div>
    <p class="note">{{ tft.credit }}</p>
  </div>
</section>

<section class="section">
  <div class="wrap">
    <div class="join-bar">
      <div>
        <span class="eyebrow">Square Peg Rewards</span>
        <b>{{ tft.rewards_head }}</b>
        <p>{{ tft.rewards_body }}</p>
      </div>
      <a class="btn" href="{{ site.app_link }}" rel="noopener"{{ ext|safe }}>{{ tft.rewards_cta }}</a>
    </div>
  </div>
</section>
"""


T["fundraiser_night"] = """
<section class="page-head on-dark">
  {{ img('team-kids', 'A group celebrating a Tuesday fundraiser at Square Peg', eager=True, cls='bg')|safe }}
  <div class="wrap">
    <nav class="crumbs" aria-label="Breadcrumb"><a href="{{ u('/') }}">Home</a><span aria-hidden="true">/</span><a href="{{ u('/fundraisers/') }}">Fundraisers</a><span aria-hidden="true">/</span><span>Fundraiser night</span></nav>
    <span class="eyebrow">Tuesdays &middot; {{ fn.window }}</span>
    <h1>Fundraiser night at Square Peg</h1>
    <p class="lede">Somebody sent you here because their group has a Tuesday with us.
      Here&rsquo;s the whole thing: order from Square Peg that day &mdash; dine in or pick
      it up &mdash; mention them, and <b>{{ fn.share }} of what you spend on food goes
      back to them</b>.</p>
    <div class="btn-row">
      <a class="btn" href="{{ u('/locations/') }}" data-open-picker="order">{{ icons.pin|safe }}Find your Square Peg</a>
      <a class="btn btn--ghost" href="{{ u('/our-menu/') }}">See the menu</a>
    </div>
  </div>
</section>

<section class="section section--paper">
  <div class="wrap">
    <div class="section-head">
      <span class="eyebrow">Three things, and that&rsquo;s it</span>
      <h2>What to do on the night</h2>
    </div>
    <ol class="steps steps--row">
      {% for head, body in fn.steps %}<li><div><b>{{ head }}</b><span>{{ body }}</span></div></li>{% endfor %}
    </ol>
  </div>
</section>

<section class="section">
  <div class="wrap two-col">
    <div class="stack">
      <span class="eyebrow">Counts towards the total</span>
      <h2>What raises money</h2>
      <ul class="checks">{% for i in fn.counts %}<li>{{ i }}</li>{% endfor %}</ul>
    </div>
    <div class="stack">
      <span class="eyebrow">Doesn&rsquo;t count</span>
      <h2>What doesn&rsquo;t</h2>
      <ul class="checks checks--no">{% for i in fn.excluded %}<li>{{ i }}</li>{% endfor %}</ul>
      <p class="note">None of this is us being difficult &mdash; it&rsquo;s how the night gets
        counted fairly at the end. The short version: dine in or pick up, and say the name.</p>
    </div>
  </div>
</section>

<section class="section section--paper">
  <div class="wrap">
    <div class="section-head"><span class="eyebrow">Before you come</span><h2>Questions</h2></div>
    <div class="faq">{% for q, a in fn.faq %}<details><summary>{{ q }}</summary><p>{{ a }}</p></details>{% endfor %}</div>
  </div>
</section>

<section class="section">
  <div class="wrap cta-foot">
    <span class="eyebrow">Run a group yourself?</span>
    <h2>Book your own Tuesday.</h2>
    <p class="prose">Schools, teams, clubs and nonprofits can claim a Tuesday at any
      Square Peg. We handle the tracking and send the donation after the night.</p>
    <div class="btn-row">
      <a class="btn" href="{{ u('/fundraisers/') }}">How fundraisers work</a>
      <a class="btn btn--line" href="{{ u('/locations/') }}">Find a Square Peg</a>
    </div>
  </div>
</section>
"""

T["pizzafaq"] = """
<section class="page-head on-dark">
  {{ img('oven-pizza', 'A pizza coming out of the wood-fired oven', eager=True, cls='bg')|safe }}
  <div class="wrap">
    <nav class="crumbs" aria-label="Breadcrumb"><a href="{{ u('/') }}">Home</a><span aria-hidden="true">/</span><span>Pizza FAQ</span></nav>
    <span class="eyebrow">Straight answers</span>
    <h1>Pizza questions,<br>answered properly</h1>
    <p class="lede">Slice counts, reheating, gluten-free, how much to order. Answered by the people who make it, not scraped off another pizzeria&rsquo;s site.</p>
  </div>
</section>

<section class="section section--paper">
  <div class="wrap">
    <nav class="faq-jump" aria-label="Jump to a section">{% for group, items in faq_groups %}<a href="#{{ group|lower|replace(' ', '-')|replace('&', 'and') }}">{{ group }}</a>{% endfor %}</nav>
  </div>
</section>

{% for group, items in faq_groups %}
<section class="section {{ 'section--dark on-dark' if loop.index is odd else 'section--paper' }}" id="{{ group|lower|replace(' ', '-')|replace('&', 'and') }}">
  <div class="wrap">
    <div class="section-head"><span class="eyebrow">{{ loop.index }} of {{ loop.length }}</span><h2>{{ group }}</h2></div>
    <div class="faq-list">{% for q, a in items %}
      <details class="faq-item"{% if loop.first %} open{% endif %}>
        <summary><h3>{{ q }}</h3><span class="faq-mark" aria-hidden="true"></span></summary>
        <div class="faq-body"><p>{{ a|safe }}</p></div>
      </details>{% endfor %}
    </div>
  </div>
</section>
{% endfor %}

<section class="section section--paper">
  <div class="wrap cta-foot">
    <h2>Still working out how much to order?</h2>
    <div class="btn-row">
      <a class="btn" href="{{ u('/pizza-calculator/') }}">Use the pizza calculator</a>
      <a class="btn btn--line" href="{{ site.order_picker_toast }}" rel="noopener"{{ ext|safe }} data-track="order_click" data-src="faq">{{ icons.bag|safe }}Order online</a>
    </div>
  </div>
</section>
"""

T["trivia"] = """
<section class="page-head on-dark">
  {{ img('dough', 'Dough being made by hand at Square Peg', eager=True, cls='bg')|safe }}
  <div class="wrap">
    <nav class="crumbs" aria-label="Breadcrumb"><a href="{{ u('/') }}">Home</a><span aria-hidden="true">/</span><span>Pizza trivia</span></nav>
    <span class="eyebrow">Pizza trivia</span>
    <h1>Things that are<br>true about pizza</h1>
    <p class="lede">And three things everyone repeats that aren&rsquo;t. We checked before printing them, which is more than the internet usually manages.</p>
  </div>
</section>

<section class="section">
  <div class="wrap">
    <div class="section-head"><span class="eyebrow">Verified</span><h2>Actually true</h2></div>
    <div class="triv-grid">{% for head, body, ok in trivia.facts %}
      <article class="triv-card"><span class="triv-tag triv-true">True</span><h3>{{ head }}</h3><p>{{ body }}</p></article>{% endfor %}
    </div>
  </div>
</section>

<section class="section section--paper">
  <div class="wrap">
    <div class="section-head"><span class="eyebrow">Hold on</span><h2>Three myths worth retiring</h2></div>
    <div class="triv-grid">{% for head, body in trivia.myths %}
      <article class="triv-card triv-card--myth"><span class="triv-tag triv-myth">Myth</span><h3>{{ head }}</h3><p>{{ body }}</p></article>{% endfor %}
    </div>
  </div>
</section>

<section class="section section--dark on-dark">
  <div class="wrap cta-foot">
    <h2>Settle it over a pizza.</h2>
    <p class="prose">Bingo and trivia nights run at most of our locations &mdash; and yes, pizza questions come up.</p>
    <div class="btn-row">
      <a class="btn" href="{{ u('/entertainment/') }}">See what&rsquo;s on</a>
      <a class="btn btn--ghost" href="{{ u('/what-pizza-are-you/') }}">What pizza are you?</a>
    </div>
  </div>
</section>
"""

T["datenight"] = """
<section class="page-head on-dark">
  {{ img('friends-sharing', 'Sharing a wood-fired pizza at Square Peg', eager=True, cls='bg')|safe }}
  <div class="wrap">
    <nav class="crumbs" aria-label="Breadcrumb"><a href="{{ u('/') }}">Home</a><span aria-hidden="true">/</span><span>Date night</span></nav>
    <span class="eyebrow">Date night</span>
    <h1>A good night out,<br>without the production</h1>
    <p class="lede">{{ datenight.lede }}</p>
    <div class="btn-row">
      <a class="btn" href="{{ u('/locations/') }}">{{ icons.pin|safe }}Find a table</a>
      <a class="btn btn--ghost" href="{{ u('/pairing/') }}">What should we drink?</a>
    </div>
  </div>
</section>

<section class="section section--paper">
  <div class="wrap">
    <div class="section-head"><span class="eyebrow">Why here</span><h2>Four reasons it works</h2></div>
    <div class="dn-grid">{% for head, body in datenight.reasons %}
      <article class="dn-card"><h3>{{ head }}</h3><p>{{ body }}</p></article>{% endfor %}
    </div>
  </div>
</section>

<section class="section">
  <div class="wrap">
    <div class="section-head"><span class="eyebrow">How to order</span><h2>A night, in four moves</h2></div>
    <ol class="dn-steps">{% for label, body in datenight.order %}
      <li><b>{{ label }}</b><span>{{ body|safe }}</span></li>{% endfor %}
    </ol>
  </div>
</section>

<section class="section section--paper">
  <div class="wrap">
    <div class="section-head"><span class="eyebrow">Worth timing</span><h2>Nights that are already good</h2></div>
    <div class="dn-grid">
      {% for d, name, price, note in promos.daily %}<article class="dn-card dn-card--deal"><span class="eyebrow">{{ d }}</span><h3>{{ name }}</h3><b class="dn-price">{{ price }}</b><p>{{ note }}</p></article>{% endfor %}
      <article class="dn-card dn-card--deal"><span class="eyebrow">{{ promos.happy_hour.days }}</span><h3>Happy hour</h3><b class="dn-price">{{ promos.happy_hour.time }}</b><p>At every location with a bar &mdash; from 4pm where we open at 4pm. Bolton doesn&rsquo;t have one yet.</p></article>
    </div>
    <p class="note" style="margin-top:18px">Live music, trivia and bingo run most weeks too &mdash; the <a href="{{ u('/entertainment/') }}">entertainment page</a> has the current lineup by location.</p>
  </div>
</section>

<section class="section section--dark on-dark">
  <div class="wrap cta-foot">
    <h2>Pick a night.</h2>
    <div class="btn-row">
      <a class="btn" href="{{ u('/locations/') }}">{{ icons.pin|safe }}Find your Square Peg</a>
      <a class="btn btn--ghost" href="{{ u('/large-party-reservations/') }}">Bringing more than two?</a>
    </div>
  </div>
</section>
"""

T["quiz"] = """
<section class="page-head on-dark">
  {{ img('sp-three-pies', 'Three Square Peg pizzas on a board', eager=True, cls='bg')|safe }}
  <div class="wrap">
    <nav class="crumbs" aria-label="Breadcrumb"><a href="{{ u('/') }}">Home</a><span aria-hidden="true">/</span><span>What pizza are you?</span></nav>
    <span class="eyebrow">Six questions</span>
    <h1>What pizza<br>are you?</h1>
    <p class="lede">Entirely unscientific. Takes about thirty seconds, and the answer is something you can actually order.</p>
  </div>
</section>

<section class="section section--paper">
  <div class="wrap">
    <div id="quiz" class="quiz" data-order="{{ site.order_picker_toast }}" data-total="{{ quiz.questions|length }}">
      <noscript><p class="note">This one needs JavaScript. The <a href="{{ u('/our-menu/') }}">menu</a> works fine without it.</p></noscript>
    </div>
    <script type="application/json" id="quiz-cfg">{{ quiz_json|safe }}</script>
  </div>
</section>

<section class="section">
  <div class="wrap cta-foot">
    <h2>Or skip the quiz.</h2>
    <div class="btn-row">
      <a class="btn" href="{{ site.order_picker_toast }}" rel="noopener"{{ ext|safe }} data-track="order_click" data-src="quiz">{{ icons.bag|safe }}Order online</a>
      <a class="btn btn--line" href="{{ u('/our-menu/') }}">See the whole menu</a>
    </div>
  </div>
</section>
"""

T["calculator"] = """
<section class="page-head on-dark">
  {{ img('pizza-boxes', 'Stacked Square Peg pizza boxes', eager=True, cls='bg')|safe }}
  <div class="wrap">
    <nav class="crumbs" aria-label="Breadcrumb"><a href="{{ u('/') }}">Home</a><span aria-hidden="true">/</span><span>Pizza calculator</span></nav>
    <span class="eyebrow">Stop guessing</span>
    <h1>How many pizzas<br>do I need?</h1>
    <p class="lede">Tell us who&rsquo;s eating. We&rsquo;ll tell you what to order &mdash; based on how much pizza is actually on the pie, not a flat slices-per-person rule.</p>
  </div>
</section>

<section class="section section--paper">
  <div class="wrap">
    <form class="calc" id="pizza-calc" novalidate>
      <div class="calc-grid">
        <label class="calc-f"><span>Adults</span>
          <input type="number" id="calc-adults" min="0" max="400" step="1" value="4" inputmode="numeric"></label>
        <label class="calc-f"><span>Kids</span>
          <input type="number" id="calc-kids" min="0" max="400" step="1" value="0" inputmode="numeric"></label>
        <label class="calc-f"><span>Appetite</span>
          <select id="calc-appetite">{% for key, label, area in calc.appetites %}<option value="{{ area }}"{{ ' selected' if key == 'normal' }}>{{ label }}</option>{% endfor %}</select></label>
      </div>
      <label class="calc-check"><input type="checkbox" id="calc-sides"><span>We&rsquo;re also getting appetizers, wings or salads</span></label>
    </form>

    {#- A real answer for the default inputs, so the page works without JS and so the
        answer styles are in the stylesheet the page inlines. JS replaces it on input. -#}
    {% set need = 4 * calc.appetites[1][2] %}
    {% set larges = (need / calc.sizes[0][3])|round(0, 'ceil')|int %}
    <output class="calc-out" id="calc-out" for="pizza-calc" aria-live="polite">
      <div class="calc-answer"><span class="calc-eyebrow">Order about</span>
        <b class="calc-big">{{ larges }} large pizza{{ '' if larges == 1 else 's' }}</b>
        <span class="calc-sub">{{ larges * calc.sizes[0][2] }} slices for 4 people</span></div>
      <p class="calc-detail">Tighter option: <b>{{ larges - 1 }} large + 1 small</b>.</p>
    </output>

    <div class="btn-row calc-cta">
      <a class="btn" href="{{ site.order_picker_toast }}" rel="noopener"{{ ext|safe }} data-track="order_click" data-src="calculator">{{ icons.bag|safe }}Order online</a>
      <a class="btn btn--line" href="{{ u('/catering/') }}">Feeding a crowd? See catering</a>
    </div>
  </div>
</section>

<section class="section">
  <div class="wrap">
    <div class="section-head"><span class="eyebrow">The sizes</span><h2>What you&rsquo;re actually ordering</h2></div>
    <div class="calc-table" role="table" aria-label="Pizza sizes and slice counts">
      <div class="calc-row calc-head" role="row"><span role="columnheader">Size</span><span role="columnheader">Slices</span><span role="columnheader">Feeds</span></div>
      {% for label, dim, slices, area in calc.sizes %}<div class="calc-row" role="row">
        <span role="cell"><b>{{ label }}</b></span>
        <span role="cell">{{ slices }}</span>
        <span role="cell">{{ (area / 70)|round(1) }}&ndash;{{ (area / 48)|round(1) }} adults</span>
      </div>{% endfor %}
    </div>
    <p class="note" style="margin-top:16px">Feeds assumes pizza is the whole meal. With appetizers on the table, each pie stretches about 20% further.</p>
  </div>
</section>

<section class="section section--paper">
  <div class="wrap">
    <div class="section-head"><span class="eyebrow">Worth knowing</span><h2>Four things that change the answer</h2></div>
    <div class="calc-notes">{% for head, body in calc.notes %}
      <article><h3>{{ head }}</h3><p>{{ body }}</p></article>{% endfor %}
    </div>
  </div>
</section>

<section class="section section--dark on-dark">
  <div class="wrap cta-foot">
    <h2>Got your number?</h2>
    <p class="prose">Order online for pickup or delivery, or book catering for {{ calc.catering_threshold }} or more.</p>
    <div class="btn-row">
      <a class="btn" href="{{ site.order_picker_toast }}" rel="noopener"{{ ext|safe }} data-track="order_click" data-src="calculator-foot">{{ icons.bag|safe }}Order online</a>
      <a class="btn btn--ghost" href="{{ u('/locations/') }}">{{ icons.pin|safe }}Find a location</a>
    </div>
  </div>
</section>

<script type="application/json" id="calc-cfg">{{ calc_json|safe }}</script>
"""

# ---------- THE PLAYGROUND
# The interactive pages. Their behaviour lives in src/play.js, which loads only
# on these pages — site.js is on every page on the site and stays lean.

T["play"] = """
<section class="page-head on-dark">
  {{ img('oven-fire', 'The wood-fired oven at Square Peg Pizzeria', eager=True, cls='bg')|safe }}
  <div class="wrap">
    <nav class="crumbs" aria-label="Breadcrumb"><a href="{{ u('/') }}">Home</a><span aria-hidden="true">/</span><span>Playground</span></nav>
    <h1><span class="eyebrow h1-eyebrow"><span>{{ play.eyebrow }}</span></span>{{ play.h1 }}</h1>
    <p class="lede">{{ play.lede }}</p>
  </div>
</section>

<section class="section">
  <div class="wrap">
    <div class="prose-block">{% for para in play.intro %}<p class="prose">{{ para }}</p>{% endfor %}</div>
    <div class="route-grid play-grid">
      <a class="route" href="{{ u('/play/wheel/') }}">
        <span class="eyebrow">Can&rsquo;t decide</span>
        <b>Spin the pizza wheel</b>
        <span>Four wheels, one answer. Then a button that orders it.</span>
      </a>
      <a class="route" href="{{ u('/play/debate/') }}">
        <span class="eyebrow">Settle it</span>
        <b>The Great Pizza Debate</b>
        <span>{{ debates|length }} arguments our dining rooms have been having for
          twenty years, with live results.</span>
      </a>
      <a class="route" href="{{ u('/play/confessions/') }}">
        <span class="eyebrow">Anonymous</span>
        <b>The confession booth</b>
        <span>Tick what you&rsquo;ve done. Find out how alone you really are.</span>
      </a>
      {% if lab_live %}<a class="route" href="{{ u('/play/labs/') }}">
        <span class="eyebrow">Build one</span>
        <b>Square Peg Labs</b>
        <span>Invent a pizza, a pasta, a sub, a salad or a drink from our own
          ingredients. We put the ones we like best on the menu.</span>
      </a>{% endif %}
    </div>
  </div>
</section>

<section class="section section--paper">
  <div class="wrap two-col">
    <div class="stack">
      <span class="eyebrow">While you&rsquo;re here</span>
      <h2>The useful ones.</h2>
      <p class="prose">These started as jokes too, and then people kept using them.</p>
      <ul class="hw-list">
        <li><b><a href="{{ u('/what-pizza-are-you/') }}">What pizza are you?</a></b><span>Six
          questions, one answer you can actually order.</span></li>
        <li><b><a href="{{ u('/pizza-calculator/') }}">The pizza calculator</a></b><span>How
          many pies for your party, based on what is actually on a 12&Prime; and an 18&Prime;.</span></li>
        <li><b><a href="{{ u('/pairing/') }}">Ask Sal what to drink</a></b><span>Tell him
          what&rsquo;s on the table and get one answer, not a wine list.</span></li>
      </ul>
    </div>
    <div class="stack">
      <span class="eyebrow">No catch</span>
      <h2>Nothing to sign up for.</h2>
      <p class="prose">No email, no account, no download. We count votes and
        nothing else &mdash; no names, no profiles, no way back to you. The whole
        point is that it takes ten seconds.</p>
      <p class="prose">If you want the thing that does pay you back, that&rsquo;s the
        app &mdash; rewards every visit, and {{ app_perks[0]|lower }} to start.</p>
      <div class="btn-row">
        <a class="btn" href="{{ site.order_picker_toast }}" rel="noopener"{{ ext|safe }} data-track="order_click" data-src="play-hub">{{ icons.bag|safe }}Order online</a>
        <a class="btn btn--line" href="{{ site.app_link }}" rel="noopener"{{ ext|safe }} data-track="app_click" data-src="play-hub">Get the app</a>
      </div>
    </div>
  </div>
</section>
"""

T["wheel"] = """
<section class="page-head on-dark">
  {{ img('pizza-boxes', 'Square Peg pizza boxes ready to go', eager=True, cls='bg')|safe }}
  <div class="wrap">
    <nav class="crumbs" aria-label="Breadcrumb"><a href="{{ u('/') }}">Home</a><span aria-hidden="true">/</span><a href="{{ u('/play/') }}">Playground</a><span aria-hidden="true">/</span><span>The wheel</span></nav>
    <h1><span class="eyebrow h1-eyebrow"><span>The pizza decision wheel</span></span>Can&rsquo;t decide? Let fate do it.</h1>
    <p class="lede">Four wheels for the four arguments. Spin it, accept the
      result, order the thing. The universe has spoken and it is not taking
      questions.</p>
  </div>
</section>

<section class="section">
  <div class="wrap">
    <div class="wheel-app" id="wheel-app" data-order="{{ site.order_picker_toast }}">
      <div class="wheel-tabs" role="tablist" aria-label="Choose a wheel">{% for w in wheels %}
        <button type="button" role="tab" class="wheel-tab{% if loop.first %} is-on{% endif %}"
          data-wheel="{{ w.slug }}" id="tab-{{ w.slug }}" aria-selected="{{ 'true' if loop.first else 'false' }}"
          aria-controls="panel-wheel">{{ w.short }}</button>{% endfor %}
      </div>

      <div class="wheel-stage" id="panel-wheel" role="tabpanel" aria-labelledby="tab-{{ wheels[0].slug }}">
        <div class="wheel-wrap">
          <div class="wheel-pin" aria-hidden="true"></div>
          <div class="wheel-disc" id="wheel-disc"></div>
        </div>
        <div class="wheel-side">
          <h2 class="wheel-q" id="wheel-q">{{ wheels[0].name }}</h2>
          <p class="wheel-prompt" id="wheel-prompt">{{ wheels[0].prompt }}</p>
          <div class="wheel-out" id="wheel-out" aria-live="polite"></div>
          <div class="btn-row">
            <button type="button" class="btn" id="wheel-spin">Spin the wheel</button>
            <a class="btn btn--line" id="wheel-order" href="{{ site.order_picker_toast }}" rel="noopener"{{ ext|safe }}
               data-track="order_click" data-src="wheel" hidden>Order this</a>
          </div>
        </div>
      </div>
    </div>

    <noscript><p class="note">The wheel needs JavaScript. The lists it picks from
      are below, so you can still let fate decide the old-fashioned way.</p></noscript>
  </div>
</section>

<section class="section section--paper">
  <div class="wrap">
    <div class="section-head">
      <span class="eyebrow">What&rsquo;s on the wheels</span>
      <h2>Everything it can land on</h2>
    </div>
    <div class="route-grid">{% for w in wheels %}
      <div class="prose-block">
        <h3>{{ w.name }}</h3>
        <ul class="hw-list">{% for label, blurb in w['items'] %}
          <li><b>{{ label }}</b><span>{{ blurb }}</span></li>{% endfor %}
        </ul>
      </div>{% endfor %}
    </div>
  </div>
</section>

<section class="section section--dark on-dark">
  <div class="wrap cta-foot">
    <h2>Decided?</h2>
    <p class="prose">Ten Square Pegs across Connecticut and Delray Beach.</p>
    <div class="btn-row">
      <a class="btn" href="{{ site.order_picker_toast }}" rel="noopener"{{ ext|safe }} data-track="order_click" data-src="wheel-foot">{{ icons.bag|safe }}Order online</a>
      <a class="btn btn--ghost" href="{{ u('/play/') }}">More from the Playground</a>
    </div>
  </div>
</section>

<script type="application/json" id="wheel-cfg">{{ wheel_json|safe }}</script>
"""

T["debate_index"] = """
<section class="page-head on-dark">
  {{ img('friends-sharing', 'Friends sharing pizza at Square Peg', eager=True, cls='bg')|safe }}
  <div class="wrap">
    <nav class="crumbs" aria-label="Breadcrumb"><a href="{{ u('/') }}">Home</a><span aria-hidden="true">/</span><a href="{{ u('/play/') }}">Playground</a><span aria-hidden="true">/</span><span>The Great Pizza Debate</span></nav>
    <h1><span class="eyebrow h1-eyebrow"><span>The Great Pizza Debate</span></span>Settle the arguments that have divided families for generations.</h1>
    <p class="lede">{{ debates|length }} questions our dining rooms have been
      arguing about for twenty years. Vote, see where everyone else landed, and
      read why we think one side has it.</p>
  </div>
</section>

<section class="section">
  <div class="wrap">
    <div class="route-grid" id="debate-cards" data-endpoint="{{ site.vote_endpoint }}">{% for d in debates %}
      <a class="route" href="{{ u('/play/debate/' + d.slug + '/') }}"
         data-poll="debate:{{ d.slug }}" data-labels='{{ dict(d.options)|tojson }}'>
        <span class="eyebrow">{{ tally_line(d) }}</span>
        <b>{{ d.q }}</b>
        <span>{{ d.options[0][1] }} &nbsp;vs&nbsp; {{ d.options[1][1] }}</span>
      </a>{% endfor %}
    </div>
  </div>
</section>

<section class="section section--paper">
  <div class="wrap two-col">
    <div class="stack">
      <span class="eyebrow">How this works</span>
      <h2>One vote, then the numbers.</h2>
      <p class="prose">No sign-up and nothing saved to your name. We count the
        vote and nothing else &mdash; there is no row in our database with you in
        it, and no way back from a tally to a person.</p>
      <p class="prose">One vote per browser, which is about as far as anyone
        should go to police an argument about pineapple.</p>
    </div>
    <div class="stack">
      <span class="eyebrow">Where the numbers come from</span>
      <h2>Real votes, no padding.</h2>
      <p class="prose">We didn&rsquo;t seed these with made-up results to make the
        page look busy. Early on the counts will be small, and the page will
        say so rather than dress it up.</p>
      <div class="btn-row">
        <a class="btn btn--line" href="{{ u('/play/') }}">Back to the Playground</a>
      </div>
    </div>
  </div>
</section>
"""

T["debate"] = """
<section class="page-head on-dark">
  {{ img(hero_img, 'Wood-fired pizza at Square Peg Pizzeria', eager=True, cls='bg')|safe }}
  <div class="wrap">
    <nav class="crumbs" aria-label="Breadcrumb"><a href="{{ u('/') }}">Home</a><span aria-hidden="true">/</span><a href="{{ u('/play/') }}">Playground</a><span aria-hidden="true">/</span><a href="{{ u('/play/debate/') }}">The Debate</a><span aria-hidden="true">/</span><span>{{ d.q }}</span></nav>
    <h1><span class="eyebrow h1-eyebrow"><span>The Great Pizza Debate</span></span>{{ d.q }}</h1>
  </div>
</section>

<section class="section">
  <div class="wrap">
    <div class="poll" id="poll" data-poll="debate:{{ d.slug }}" data-endpoint="{{ site.vote_endpoint }}"
         data-counts='{{ tally.counts|tojson }}'>
      <div class="poll-vote" id="poll-vote">
        <p class="poll-ask" id="poll-ask">Cast your vote</p>
        <div class="btn-row">{% for key, label in d.options %}
          <button type="button" class="btn poll-btn" data-option="{{ key }}">{{ label }}</button>{% endfor %}
        </div>
      </div>
      <div class="poll-results" id="poll-results">
        <p class="poll-ask" id="poll-said">{{ tally_sentence }}</p>
        <ul class="bars">{% for key, label in d.options %}
          <li data-option="{{ key }}">
            <span class="bar-label">{{ label }}</span>
            <span class="bar"><i style="width:{{ tally.pct[key] if tally.total else 0 }}%"></i></span>
            <b class="bar-pct">{{ (tally.pct[key]|string + "%") if tally.total else "\u2014" }}</b>
          </li>{% endfor %}
        </ul>
      </div>
    </div>
  </div>
</section>

<section class="section section--paper">
  <div class="wrap two-col">
    <div class="stack">
      <span class="eyebrow">{{ d.take }}</span>
      <h2>The actual answer.</h2>
      {% for para in d.prose %}<p class="prose">{{ para|safe }}</p>{% endfor %}
    </div>
    <div class="stack">
      <span class="eyebrow">Keep going</span>
      <h2>The other arguments.</h2>
      <ul class="hw-list">{% for o in others %}
        <li><b><a href="{{ u('/play/debate/' + o.slug + '/') }}">{{ o.q }}</a></b></li>{% endfor %}
      </ul>
      <div class="btn-row">
        <a class="btn" href="{{ site.order_picker_toast }}" rel="noopener"{{ ext|safe }} data-track="order_click" data-src="debate">{{ icons.bag|safe }}Order a pizza instead</a>
      </div>
    </div>
  </div>
</section>
"""

T["confessions"] = """
<section class="page-head on-dark">
  {{ img('pizza-boxes', 'An open Square Peg pizza box', eager=True, cls='bg')|safe }}
  <div class="wrap">
    <nav class="crumbs" aria-label="Breadcrumb"><a href="{{ u('/') }}">Home</a><span aria-hidden="true">/</span><a href="{{ u('/play/') }}">Playground</a><span aria-hidden="true">/</span><span>Confession booth</span></nav>
    <h1><span class="eyebrow h1-eyebrow"><span>{{ conf.eyebrow }}</span></span>{{ conf.h1 }}</h1>
    <p class="lede">{{ conf.lede }}</p>
  </div>
</section>

<section class="section">
  <div class="wrap">
    <form class="conf" id="conf" data-poll="confession" data-endpoint="{{ site.vote_endpoint }}" onsubmit="return false">
      <ul class="conf-list">{% for key, text in conf['items'] %}
        <li data-option="{{ key }}">
          <label><input type="checkbox" name="c" value="{{ key }}"> <span>{{ text }}</span></label>
          <span class="conf-pct" data-pct>{% if tallies.confession and tallies.confession.get(key) %}{{ pct_of(key) }}% have{% endif %}</span>
        </li>{% endfor %}
      </ul>
      <div class="btn-row">
        <button type="button" class="btn" id="conf-go">Confess</button>
        <span class="note" id="conf-note">{{ conf.note }}</span>
      </div>
      <div class="conf-verdict" id="conf-verdict" aria-live="polite" hidden></div>
    </form>
  </div>
</section>

<section class="section section--paper">
  <div class="wrap two-col">
    <div class="stack">
      <span class="eyebrow">Why there&rsquo;s no text box</span>
      <h2>We wrote them all ourselves.</h2>
      <p class="prose">The obvious version of this page lets anyone type
        anything and publishes it. We thought about it and decided against it,
        for a boring reason: a word filter catches swearing and misses
        everything that actually matters &mdash; somebody&rsquo;s name, somebody&rsquo;s
        phone number, a thing about a competitor that isn&rsquo;t true.</p>
      <p class="prose">So it&rsquo;s a list. Less chaotic, still honest, and nothing
        appears here that one of us didn&rsquo;t write.</p>
    </div>
    <div class="stack">
      <span class="eyebrow">Keep going</span>
      <h2>Still here?</h2>
      <ul class="hw-list">
        <li><b><a href="{{ u('/play/debate/') }}">The Great Pizza Debate</a></b><span>Pineapple,
          ranch, folding. Pick a side.</span></li>
        <li><b><a href="{{ u('/play/wheel/') }}">The pizza wheel</a></b><span>For when
          the table can&rsquo;t agree.</span></li>
      </ul>
      <div class="btn-row">
        <a class="btn" href="{{ site.order_picker_toast }}" rel="noopener"{{ ext|safe }} data-track="order_click" data-src="confessions">{{ icons.bag|safe }}Order online</a>
      </div>
    </div>
  </div>
</section>
"""

# The Pizza Lab is NOT linked anywhere on the site and carries noindex until the
# kitchen has signed off on the ingredient list and agreed to actually run the
# winner as an LTO. Brian is sharing the URL with them first. Flip LAB_LIVE in
# data/content.py to put it in the nav, the hub and the sitemap.
T["labs"] = """
<section class="page-head on-dark">
  {{ img('sp-pies-board', 'Square Peg pizzas on the board', eager=True, cls='bg')|safe }}
  <div class="wrap">
    <h1><span class="eyebrow h1-eyebrow"><span>{{ hub.eyebrow }}</span></span>{{ hub.h1 }}</h1>
    <p class="lede">{{ hub.lede }}</p>
  </div>
</section>

<!-- One page, five benches. The tab row carries the benches that are live; a
     bench that is not live is still in the page and still reachable by its own
     hash (/play/labs/#bar), which is how a new one gets reviewed before it is
     listed. Panels after the first ship hidden so there is no flash of all
     five while the page settles. -->
{% for lab in labs_all %}
<div class="lab-panel" data-tab="{{ lab.tab }}"{% if not loop.first %} hidden{% endif %}>

<section class="section">
  <div class="wrap">
    <ol class="how-steps">{% for icon, head, body in lab.how %}
      <li>
        <span class="how-ico" aria-hidden="true">{{ icons[icon]|safe }}</span>
        <span class="how-n">Step {{ loop.index }}</span>
        <b>{{ head }}</b>
        <span class="how-body">{{ body }}</span>
      </li>{% endfor %}
    </ol>
  </div>
</section>

{% if labs_live|length > 1 %}
<section class="section section--tabrow section--paper">
  <div class="wrap">
    <div class="lab-pick">
      <span class="eyebrow">{{ labs_live|length }} of them, not one</span>
      <p>{{ labs_live|map(attribute='short')|list|join(', ') }} &mdash; every one of them is a
        thing you can put on our menu. Take your pick.</p>
    </div>
    <nav class="lab-tabs" aria-label="Square Peg Labs">{% for o in labs_live %}
      <a class="lab-tab" href="#{{ o.tab }}">{{ o.short }}</a>{% endfor %}
    </nav>
  </div>
</section>
{% endif %}

<!-- The prize, between the picker and the builder. It used to live only in
     "What happens next", below the form, where someone deciding whether the
     form is worth filling in had already scrolled past it. The reason to
     build one belongs ABOVE the thing you are asking them to build. -->
<section class="section lab-prize">
  <div class="wrap">
    <span class="eyebrow">If we pick yours</span>
    <h2>It goes on the menu. Then you come down and try it on us.</h2>
    {#- The Drink lab builds cocktails, and a free drink is not ours to give.
        Said here, on the band that makes the promise, rather than buried in
        the rules where someone could reasonably miss it. -#}
    <p class="lab-prize-note">We can&rsquo;t give away alcohol, so the free item is food only.
      A winning drink still goes on the menu.</p>
  </div>
</section>

<section class="section section--paper">
  <div class="wrap">
    <div class="section-head">
      <span class="eyebrow">Build it</span>
      <h2>Your {{ lab.unit }}</h2>
      <!-- Not "the winner": there is no contest and no public vote. We read the
           entries and we pick one. Any word that implies otherwise has to go. -->
      <p>Everything on these lists is something we already stock, so the one we
        pick is a {{ lab.unit }} we can actually make on a Friday night.</p>
      {% if lab.note %}<p class="note">{{ lab.note }}</p>{% endif %}
      {% if not lab.post %}<p class="note">Build one now &mdash; this one opens for submissions shortly, and the lists are final.</p>{% endif %}
    </div>

    <form class="lab lab-grid" data-bench="{{ lab.slug }}" data-endpoint="{{ lab.post }}" onsubmit="return false">
      <script type="application/json" class="lab-spec">{{ lab.json|safe }}</script>
      <div class="lab-fields">{% for g in lab.groups %}
      <fieldset class="lab-set">
        <legend>{{ g.legend }}{% if g.pick == 'many' %} <span class="lab-count" data-count="{{ g.key }}">0 of {{ g.max }}</span>{% endif %}</legend>
        {%- if g.hint %}
        <p class="lab-hint">{{ g.hint }}</p>
        {%- endif %}
        {%- if g.sections %}{% for sub, opts in g.sections %}
        <p class="lab-sub">{{ sub }}</p>
        <div class="lab-chips">{% for x in opts %}
          <label class="lab-chip"><input type="{{ 'checkbox' if g.pick == 'many' else 'radio' }}" name="{{ g.key }}" value="{{ x }}"{% if g.default and x == g.default %} checked{% endif %}><span>{{ x }}</span></label>{% endfor %}
        </div>{% endfor %}
        {%- else %}
        <div class="lab-chips">{% for x in g.options %}
          <label class="lab-chip"><input type="{{ 'checkbox' if g.pick == 'many' else 'radio' }}" name="{{ g.key }}" value="{{ x }}"{% if g.pick == 'one' and not g.required and ((g.default and x == g.default) or (not g.default and loop.first)) %} checked{% endif %}><span>{{ x }}</span></label>{% endfor %}
        </div>
        {%- endif %}
      </fieldset>{% endfor %}

      <fieldset class="lab-set">
        <legend>Name it</legend>
        <input class="lab-name" name="name" type="text" maxlength="40"
               placeholder="{{ lab.placeholder }}" autocomplete="off">
        {#- Name and email are required now. The whole promise is that we
            invite the winner in, and an entry nobody can be reached on is an
            entry that cannot be picked. The reason sits in the label, not in
            fine print underneath, because that is where it gets read. -#}
        <label class="lab-by"><span>Your name &mdash; how we&rsquo;d credit you on the menu</span>
          <input name="by" type="text" maxlength="40" placeholder="Sarah M." autocomplete="name" required></label>
        <label class="lab-by"><span>Your email &mdash; so we can tell you if we pick it</span>
          <input name="email" type="email" maxlength="120" placeholder="you@example.com" autocomplete="email" inputmode="email" required></label>
        <p class="lab-hint lab-hint--under">We only use your email to tell you about your entry. Nothing else.</p>
        <label class="lab-by"><span>Your home Square Peg &mdash; the one you eat at most</span>
          <select name="location">
            <option value="">Pick one (optional)</option>{% for l in locs %}
            <option value="{{ l.name }}">{{ l.name }}</option>{% endfor %}
          </select></label>
      </fieldset>
      </div>

      <aside class="lab-side">
        <div class="lab-card">
          <span class="lab-card-tag">Limited time special</span>
          <div class="lab-preview" aria-live="polite"></div>
          <button type="button" class="btn lab-submit">Submit my {{ lab.unit }}</button>
          <span class="note lab-note">One entry per person a month.</span>
        </div>
      </aside>
    </form>
  </div>
</section>

<section class="section">
  <div class="wrap two-col">
    <div class="stack">
      <span class="eyebrow">The rules</span>
      <h2>Short list.</h2>
      <ul class="hw-list">{% for r in lab.rules %}<li><span>{{ r }}</span></li>{% endfor %}</ul>
    </div>
    <div class="stack">
      <span class="eyebrow">What happens next</span>
      <h2>Then we go and read them.</h2>
      {% for para in lab.next %}<p class="prose">{{ para }}</p>{% endfor %}
    </div>
  </div>
</section>

</div>
{% endfor %}
"""

T["partners"] = """
<section class="page-head on-dark">
  {{ img('sp-hero-board', 'Square Peg pizzas on the board', eager=True, cls='bg')|safe }}
  <div class="wrap">
    <nav class="crumbs" aria-label="Breadcrumb"><a href="{{ u('/') }}">Home</a><span aria-hidden="true">/</span><span>Partners</span></nav>
    <h1><span class="eyebrow h1-eyebrow"><span>Local partners</span></span>The people down the road from us.</h1>
  </div>
</section>

<section class="section section--paper">
  <div class="wrap">
    {# Alphabetical by town, so a new partner lands in the right place on its
       own rather than wherever its location happens to sit in LOCATIONS. #}
    {% for l in locs|sort(attribute='city') %}{% if pt.get(l.slug) %}
    <div class="pt-block">
      <div class="section-head">
        <span class="eyebrow">{{ l.city }}, {{ l.state }}</span>
        <h2>Square Peg {{ l.short or l.name }}</h2>
      </div>
      <div class="pt-grid">{% for p in pt[l.slug] %}
        <article class="pt-card">
          {# With no logo file yet the tile would just repeat the heading under
             it, so the card drops the tile rather than saying the name twice.
             The strip on the store page keeps its wordmark tile -- there is no
             heading there to repeat. #}
          {% if has_img(p.logo) %}<a class="pt-card-logo" href="{{ p.url }}" rel="noopener"{{ ext|safe }} data-track="partner_click" data-src="{{ l.slug }}-partners" aria-label="{{ p.name }} — opens their website">{{ img(p.logo, p.name, sizes='260px')|safe }}</a>{% endif %}
          <div class="pt-card-body">
            <h3>{{ p.name }}</h3>
            <p class="note">{{ p.what }} · {{ p.where }}</p>
            <p class="prose">{{ p.blurb }}</p>
            {# Optional on every partner. A perk the reader can actually use is
               worth more than another line of description, so it gets its own
               block rather than a clause at the end of the blurb. #}
            {% if p.offer %}<p class="pt-offer"><b>{{ p.offer }}</b>{% if p.code %}<span>Use code <code>{{ p.code }}</code> at checkout</span>{% endif %}</p>{% endif %}
            <p class="btn-row"><a class="link-arrow" href="{{ p.url }}" rel="noopener"{{ ext|safe }} data-track="partner_click" data-src="{{ l.slug }}-partners">Visit {{ p.name }} →</a></p>
          </div>
        </article>{% endfor %}
      </div>
    </div>
    {% endif %}{% endfor %}
  </div>
</section>

<section class="section" id="join">
  <div class="wrap two-col">
    <div class="stack">
      <span class="eyebrow">Run a business near one of ours?</span>
      <h2>Let&rsquo;s trade.</h2>
      <p class="prose">Tell us where you are and what you do. It goes straight to the person who
        sets these up, not to a general inbox.</p>
    </div>
    {# Same pipeline as the contact form -- same table, same notifier. The topic
       is fixed in a hidden field so these land on Brian's desk through
       BY_TOPIC rather than needing a second form and a second address. No
       address is printed on the page: it would be scraped inside a week. #}
    <form class="form" name="contact" method="POST" action="{{ u('/thanks/') }}" data-supabase="contact_messages" netlify-honeypot="company_website">
      <input type="hidden" name="form-name" value="contact">
      <div class="hp" aria-hidden="true"><label>Leave this field empty<input name="company_website" type="text" tabindex="-1" autocomplete="off"></label></div>
      <input type="hidden" name="form_loaded" value="">
      <input type="hidden" name="event_type" value="Cross-promotion partner">
      <h2>Cross-promote with us</h2>
      <div class="field-row field-row--pair">
        <div class="field"><label for="pt-first">First name</label><input id="pt-first" name="first_name" autocomplete="given-name" maxlength="80" required></div>
        <div class="field"><label for="pt-last">Last name</label><input id="pt-last" name="last_name" autocomplete="family-name" maxlength="80"></div>
      </div>
      <div class="field-row">
        <div class="field"><label for="pt-email">Email</label><input id="pt-email" type="email" name="email" autocomplete="email" required></div>
        <div class="field"><label for="pt-phone">Phone</label><input id="pt-phone" type="tel" name="phone" autocomplete="tel"></div>
      </div>
      <div class="field"><label for="pt-loc">Which Square Peg are you near?</label><select id="pt-loc" name="location" required><option value="">Choose&hellip;</option>{% for l in locs %}<option value="{{ l.name }}">{{ l.name }}</option>{% endfor %}</select></div>
      <div class="field"><label for="pt-notes">Your business</label><textarea id="pt-notes" name="notes" maxlength="3000" required placeholder="What you do, your website, and what you could put in front of your customers."></textarea></div>
      {% if site.turnstile_site_key and not preview %}<div class="cf-turnstile" data-sitekey="{{ site.turnstile_site_key }}" data-theme="light" data-size="flexible"></div>
      <script src="https://challenges.cloudflare.com/turnstile/v0/api.js" async defer></script>{% endif %}
      <button class="btn btn--block" type="submit" data-track="lead_submit" data-src="partners">Send it over</button>
      <small>Two partners per restaurant, so we do not take everyone &mdash; but we read every one.</small>
    </form>
  </div>
</section>
"""

T["halloween"] = """
<section class="page-head on-dark hw-head">
  {{ img('oven-fire', 'Pizza in the wood-fired oven at Square Peg', eager=True, cls='bg')|safe }}
  <span class="hw-web-wrap hw-web-l">{{ hwart.web|safe }}</span>
  <span class="hw-web-wrap hw-web-r">{{ hwart.web|safe }}</span>
  <span class="hw-bat hw-bat-1">{{ hwart.bat|safe }}</span>
  <span class="hw-bat hw-bat-2">{{ hwart.bat|safe }}</span>
  <div class="wrap">
    <nav class="crumbs" aria-label="Breadcrumb"><a href="{{ u('/') }}">Home</a><span aria-hidden="true">/</span><span>Halloween</span></nav>

    <p class="hw-state hw-soon" data-season-to="{{ hw.eve }}" hidden>Starts {{ hw.starts_long }}</p>
    <p class="hw-state hw-now" data-season-from="{{ hw.starts }}" data-season-to="{{ hw.ends }}" hidden>On now &mdash; through Halloween</p>
    <p class="hw-state hw-done" data-season-from="{{ hw.after }}" hidden>That&rsquo;s a wrap. Winners being picked now.</p>

    <h1><span class="eyebrow h1-eyebrow"><span>{{ hw.when }}</span></span>{{ hw.name }}!</h1>
    <p class="lede">{{ hw.lede }}</p>
    <div class="btn-row">
      <a class="btn" href="#enter">{{ icons.arrow|safe }}How to enter</a>
      <a class="btn btn--ghost" href="{{ u('/locations/') }}">{{ icons.pin|safe }}Find your Peg</a>
    </div>
  </div>
</section>

<section class="section hw-three">
  <div class="wrap">
    <div class="hw-grid">
      <article class="hw-card">
        <span class="hw-art">{{ hwart.ghost|safe }}</span>
        <span class="hw-num">01</span>
        <h2>Come in costume</h2>
        <p>Any of the six days, not just Halloween. Kids, grown-ups, whole families in a group costume.</p>
      </article>
      <article class="hw-card">
        <span class="hw-art">{{ hwart.pumpkin|safe }}</span>
        <span class="hw-num">02</span>
        <h2>{{ hw.kids.price }} kids meals</h2>
        <p>{{ hw.kids.line }}</p>
        <a class="hw-jump" href="#kids">See the menu {{ icons.arrow|safe }}</a>
      </article>
      <article class="hw-card">
        <span class="hw-art">{{ hwart.bat|safe }}</span>
        <span class="hw-num">03</span>
        <h2>Win {{ hw.prize }}</h2>
        <p>Best costume at every location takes a {{ hw.prize }} &mdash; {{ hw.prize_extra }}.</p>
      </article>
    </div>
  </div>
</section>

<section class="section section--paper hw-spidered" id="enter">
  {{ hwart.costumes|safe }}
  <span class="hw-spider" aria-hidden="true"><i class="hw-thread"></i>{{ hwart.spider|safe }}</span>
  <div class="wrap">
    <div class="hw-head-row">
      <div class="section-head">
        <span class="eyebrow">The costume contest</span>
        <h2>Three steps. None of them hard.</h2>
        <p>{{ hw.winners }} {{ hw.judged }}</p>
      </div>
      <figure class="hw-gc">
        {{ img('gift-card-25', 'A $25 Square Peg Pizzeria gift card', sizes='(min-width:900px) 32vw, 70vw')|safe }}
        <figcaption>What the best costume at your Square Peg takes home.</figcaption>
      </figure>
    </div>
    <ol class="hw-steps">
      {% for head, body in hw.enter %}<li><b>{{ head }}</b><span>{{ body }}</span></li>{% endfor %}
    </ol>
    <p class="hw-tag">Tag it <b>{{ hw.hashtag }}</b></p>
  </div>
</section>

<section class="section section--dark on-dark hw-wall">
  <div class="wrap two-col">
    <div class="stack">
      <span class="eyebrow">The photo op</span>
      <h2>A wall of cheese pizza. In every location.</h2>
      <p>Eight feet of molten mozzarella mid-stretch. It is, objectively, the best thing in the building to stand in front of in a costume.</p>
      <p>Ask anyone working and they&rsquo;ll take the picture for you &mdash; then post it and tag us.</p>
      <div class="btn-row"><a class="btn" href="{{ u('/locations/') }}">{{ icons.pin|safe }}Find your closest Peg</a></div>
    </div>
    <div class="hw-wall-stage">
      <span class="hw-lurk hw-lurk-ghost">{{ hwart.ghost|safe }}</span>
      <span class="hw-lurk hw-lurk-bat">{{ hwart.bat|safe }}</span>
      <span class="hw-lurk hw-lurk-web">{{ hwart.web|safe }}</span>
      <span class="hw-lurk hw-lurk-pumpkin">{{ hwart.pumpkin|safe }}</span>
      <div class="hw-wall-img">{{ img('pizza-wall', 'The pizza wall photo backdrop at Square Peg Pizzeria', sizes='(min-width:900px) 46vw, 100vw')|safe }}</div>
    </div>
  </div>
</section>

<section class="section">
  <div class="wrap">
    <div class="hw-two">
      <article class="hw-panel" id="kids">
        <span class="eyebrow">All six days</span>
        <h2>Kids eat for {{ hw.kids.price }}</h2>
        <p>{{ hw.kids.note }}</p>
        {% for group, items in hw.kids.get('menu', []) %}<h3 class="hw-sub">{{ group }}</h3>
        <ul class="hw-menu">{% for i in items %}<li><span class="hw-dish">{{ i }}</span><span class="hw-dots"></span><span class="hw-price">{{ hw.kids.price }}</span></li>{% endfor %}</ul>{% endfor %}
        {% if hw.drinks.kids %}<h3 class="hw-sub">To drink</h3>
        <ul class="hw-list">{% for n, d in hw.drinks.kids %}<li><b>{{ n }}</b><span>{{ d }}</span></li>{% endfor %}</ul>{% endif %}
        <p class="note">Dine-in, all six days. Drinks priced as usual.</p>
      </article>
      <article class="hw-panel">
        <span class="eyebrow">For the grown-ups</span>
        <h2>Adult drinks, in costume</h2>
        <p>{{ hw.drinks.note }}</p>
        {% if hw.drinks.adults %}<h3 class="hw-sub">Cocktails</h3>
        <ul class="hw-list">{% for n, d in hw.drinks.adults %}<li><span class="hw-row"><span class="hw-dish">{{ n }}</span><span class="hw-dots"></span><span class="hw-price">{{ hw.drinks.adults_price }}</span></span><span>{{ d }}</span></li>{% endfor %}</ul>{% endif %}
        <p class="note">21 and over. At locations with a bar &mdash; Bolton doesn&rsquo;t have one yet.</p>
      </article>
    </div>
  </div>
</section>

<section class="section section--paper">
  <div class="wrap cta-foot">
    <h2>See you in costume.</h2>
    <p class="prose">{{ hw.when }}, at all ten Square Pegs.</p>
    <div class="btn-row">
      <a class="btn" href="{{ site.order_picker_toast }}" rel="noopener"{{ ext|safe }} data-track="order_click" data-src="halloween">{{ icons.bag|safe }}Order online</a>
      <a class="btn btn--line" href="{{ u('/locations/') }}">{{ icons.pin|safe }}Find your Peg</a>
      <a class="btn btn--line" href="{{ u('/monthly-specials/') }}">This month&rsquo;s menu</a>
    </div>
  </div>
</section>

<section class="section hw-rules">
  <span class="hw-web-wrap hw-web-rules">{{ hwart.web|safe }}</span>
  <div class="wrap">
    <h2>The fine print</h2>
    <ul>{% for r in hw.rules %}<li>{{ r }}</li>{% endfor %}</ul>
  </div>
</section>
"""

T["pairing"] = """
<section class="page-head on-dark">
  {{ img('pie-spicy-margherita', 'A Square Peg pizza fresh from the wood-fired oven', eager=True, cls='bg')|safe }}
  <div class="wrap">
    <nav class="crumbs" aria-label="Breadcrumb"><a href="{{ u('/') }}">Home</a><span aria-hidden="true">/</span><span>Pairing guide</span></nav>
    <span class="eyebrow">Ask Sal</span>
    <h1>What should I<br>drink with this?</h1>
    <p class="lede">{{ pairing.lede }}</p>
  </div>
</section>

<section class="section section--paper pair-wrap">
  <div class="wrap">
    <div class="pair-intro">
      <figure class="pair-sal">{{ img('sal-pairing-guide', 'Sal, the Square Peg Pizzeria pairing guide', sizes='(min-width:900px) 300px, 150px')|safe }}</figure>
      <div class="pair-intro-copy">
        <span class="eyebrow">Meet Sal</span>
        <h2>He knows what goes with what.</h2>
        <p class="prose">No account, no app, no waiting on a sommelier. Tell him what you&rsquo;re eating and he&rsquo;ll tell you what to drink &mdash; and why that one.</p>
        <p class="pair-cue"><span>Ask him right here</span>
          <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M12 4v14m0 0l-6-6m6 6l6-6" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/></svg>
        </p>
      </div>
    </div>
    <div id="embedded-widget-container" class="pair-widget" style="height:600px;width:100%;margin:0 auto"></div>
    <noscript><p class="note">Sal needs JavaScript to run. The pairings below work either way &mdash; or just ask your server, they know.</p></noscript>
    <p class="note pair-note">Sal is an assistant, not a sommelier with a tasting note for every bottle. Pours vary by location; your server has the current list.</p>
  </div>
</section>

<section class="section">
  <div class="wrap">
    <div class="section-head"><span class="eyebrow">Try asking</span><h2>However you&rsquo;d say it out loud</h2></div>
    <ul class="pair-asks">{% for a in pairing.asks %}<li>{{ a }}</li>{% endfor %}</ul>
  </div>
</section>

<section class="section section--paper">
  <div class="wrap">
    <div class="section-head"><span class="eyebrow">House rules</span><h2>Six pairings we stand behind</h2></div>
    <p class="prose">You don&rsquo;t need an app to get these right. This is most of what we&rsquo;d tell you at the table anyway.</p>
    <div class="pair-grid">{% for dish, drink, why in pairing.classics %}
      <article class="pair-card">
        <h3>{{ dish }}</h3>
        <b class="pair-drink">{{ drink }}</b>
        <p>{{ why }}</p>
      </article>{% endfor %}
    </div>
  </div>
</section>

<section class="section section--dark on-dark">
  <div class="wrap">
    <div class="section-head"><span class="eyebrow">How it works</span><h2>Three steps, no account</h2></div>
    <ol class="pair-steps">{% for t, d in pairing.steps %}<li><b>{{ t }}</b><span>{{ d }}</span></li>{% endfor %}</ol>
  </div>
</section>

<section class="section section--paper">
  <div class="wrap cta-foot">
    <h2>Found your drink?</h2>
    <p class="prose">Everything on the bar is better with something out of the oven next to it.</p>
    <div class="btn-row">
      <a class="btn" href="{{ site.order_picker_toast }}" rel="noopener"{{ ext|safe }} data-track="order_click" data-src="pairing">{{ icons.bag|safe }}Order online</a>
      <a class="btn btn--line" href="{{ u('/locations/') }}">{{ icons.pin|safe }}Find a table</a>
      <a class="btn btn--line" href="{{ u('/monthly-specials/') }}">This month&rsquo;s specials</a>
    </div>
  </div>
</section>

<script src="{{ site.chat_src }}" data-widget-id="{{ pairing.widget_id }}" data-embed-mode="embedded" data-embed-target="embedded-widget-container" defer></script>
"""

T["lto"] = """{#
  One block per month, each gated to its own dates and stamped hidden at build
  time for the months that are not today's. October runs to the 31st and
  November opens on the 1st, so loading next month early cannot take this one
  down early. After the last month ends, the fallback card takes over.
#}
{% for m in ltos %}
<div data-season-from="{{ m.starts }}" data-season-to="{{ m.ends }}"{{ ' hidden' if today < m.starts or today > m.ends }}>
<section class="page-head on-dark lto-head">
  {{ img(m.hero, m.month ~ ' specials at Square Peg Pizzeria', eager=(today >= m.starts and today <= m.ends), cls='bg')|safe }}
  <div class="wrap">
    <nav class="crumbs" aria-label="Breadcrumb"><a href="{{ u('/') }}">Home</a><span aria-hidden="true">/</span><span>Monthly specials</span></nav>
    <span class="eyebrow">{{ m.month }} {{ m.year }} &middot; limited time</span>
    <h1>{{ m.month }}<br>specials</h1>
    <p class="lede">{{ m.blurb }}</p>
    <div class="btn-row">
      <a class="btn" href="{{ site.order_picker_toast }}" rel="noopener"{{ ext|safe }} data-track="order_click" data-src="lto">{{ icons.bag|safe }}Order online</a>
      <a class="btn btn--ghost" href="{{ u('/locations/') }}">{{ icons.pin|safe }}Find a table</a>
    </div>
  </div>
</section>

{% for title, items in m.sections %}
<section class="section {{ 'section--dark on-dark' if loop.index is odd else 'section--paper' }}">
  <div class="wrap">
    <div class="section-head"><span class="eyebrow">{{ m.month }} only</span><h2>{{ title }}</h2></div>
    <div class="lto-grid{{ ' lto-grid--two' if items|length > 1 else '' }}">{% for name, price, pic, desc, avail in items %}<article class="lto-item{{ ' lto-item--nopic' if not pic }}">
      {% if pic %}<div class="lto-pic">{{ img(pic, name ~ ' at Square Peg Pizzeria', sizes='(min-width:900px) 50vw, 100vw')|safe }}</div>{% endif %}
      <div class="lto-body">
        {% if avail %}<span class="lto-avail">{{ avail }}</span>{% endif %}
        <h3>{{ name }}</h3>
        <span class="lto-price">{{ price }}</span>
        <p>{{ desc }}</p>
      </div>
    </article>{% endfor %}</div>
  </div>
</section>
{% endfor %}

<section class="section section--dark on-dark">
  <div class="wrap">
    <div class="section-head"><span class="eyebrow">{{ m.month }} only &middot; at the bar</span><h2>Cocktails</h2></div>
    <div class="lto-drinks">{% for name, price, desc in m.cocktails %}<article class="lto-drink">
      <h3>{{ name }}</h3><span class="lto-price">{{ price }}</span><p>{{ desc }}</p>
    </article>{% endfor %}</div>
    <p class="note lto-note">Cocktails at locations with a full bar.</p>
  </div>
</section>

{# December's whole story is that customers wrote the menu, and the page said
   so in the blurb without giving anyone a way to act on it. Any month whose
   items came from Labs sets labs=True and gets this band. #}
{% if m.labs %}
<section class="section section--paper lto-labs">
  <div class="wrap">
    <div class="section-head"><span class="eyebrow">Square Peg Labs</span><h2>Next month&rsquo;s could be yours.</h2></div>
    <p class="prose">Build a pizza, a sandwich, a dessert or a drink out of our actual ingredients. We read every one. If we pick yours it goes on the menu at all ten restaurants &mdash; and you come in and eat that dish on us.</p>
    <div class="btn-row"><a class="btn" href="{{ u('/play/labs/') }}" data-track="labs_click" data-src="lto">Build yours</a></div>
  </div>
</section>
{% endif %}

<section class="section lto-cta">
  <div class="wrap">
    <h2>Gone on the <em>{{ m.ends[-2:]|int }}{{ 'st' if m.ends[-2:]|int in [1,21,31] else 'nd' if m.ends[-2:]|int in [2,22] else 'rd' if m.ends[-2:]|int in [3,23] else 'th' }}</em>.</h2>
    <p>Ten Square Pegs across Connecticut and Delray Beach. Order it, or come sit down and have the whole thing.</p>
    <div class="btn-row">
      <a class="btn" href="{{ site.order_picker_toast }}" rel="noopener"{{ ext|safe }} data-track="order_click" data-src="lto-footer">{{ icons.bag|safe }}Order online</a>
      <a class="btn btn--line" href="{{ u('/locations/') }}">{{ icons.pin|safe }}Find your Square Peg</a>
    </div>
  </div>
</section>
</div>
{% endfor %}

{# After the last loaded month ends. Keeps a stale menu off a live page if an
   update ever runs late, and still converts. #}
<div data-season-from="{{ ltos[-1].gone }}"{{ ' hidden' if today < ltos[-1].gone }}>
  <section class="page-head on-dark lto-head">
    {{ img(ltos[-1].hero, 'A Square Peg pizza', cls='bg')|safe }}
    <div class="wrap">
      <nav class="crumbs" aria-label="Breadcrumb"><a href="{{ u('/') }}">Home</a><span aria-hidden="true">/</span><span>Monthly specials</span></nav>
      <span class="eyebrow">Between menus</span>
      <h1>Monthly<br>specials</h1>
      <p class="lede">A new limited-time menu lands at the start of every month.</p>
    </div>
  </section>
  <section class="section section--paper">
    <div class="wrap lto-gone">
      <span class="eyebrow">Between menus</span>
      <h2>Next month&rsquo;s specials are on the way.</h2>
      <p class="prose">{{ ltos[-1].month }}&rsquo;s run has ended. The new menu lands in a few days &mdash; in the meantime, the full menu is very much open.</p>
      <div class="btn-row"><a class="btn" href="{{ site.order_picker_toast }}" rel="noopener"{{ ext|safe }} data-track="order_click" data-src="lto-gone">{{ icons.bag|safe }}Order online</a><a class="btn btn--line" href="{{ u('/our-menu/') }}">See the full menu</a></div>
    </div>
  </section>
</div>
"""

T["private_events"] = """{% macro bento(items) %}<div class="bento">{% for p, a, cap in items %}<figure class="{{ 'b-main' if loop.first else 'b-side' }}">{{ img(p, a, sizes=('(min-width:800px) 60vw, 100vw' if loop.first else '(min-width:800px) 36vw, 50vw'))|safe }}{% if cap %}<figcaption>{{ cap }}</figcaption>{% endif %}</figure>{% endfor %}</div>{% endmacro %}
{% macro feature(p, a, cap) %}<figure class="feature-photo">{{ img(p, a, sizes='(min-width:960px) 540px, 100vw')|safe }}{% if cap %}<figcaption>{{ cap }}</figcaption>{% endif %}</figure>{% endmacro %}

<section class="page-head on-dark">
  {{ img('table-spread', 'A table full of Square Peg pizzas and appetizers', eager=True, cls='bg')|safe }}
  <div class="wrap">
    <nav class="crumbs" aria-label="Breadcrumb"><a href="{{ u('/') }}">Home</a><span aria-hidden="true">/</span><span>Private Events & Classes</span></nav>
    <span class="eyebrow">Private events · Pizza-making classes</span>
    <h1>Plan your next event with us</h1>
    <p class="lede">From small gatherings to larger celebrations, we offer flexible options, great food and seamless service to make your event effortless and memorable.</p>
    <div class="btn-row"><a class="btn" href="{{ u('/large-party-reservations/') }}">Book now</a><a class="btn btn--ghost" href="#classes">Pizza-making classes</a></div>
  </div>
</section>
<section class="section section--paper">
  <div class="wrap">
    <div class="section-head">
      <span class="eyebrow">Pick your kind of party</span>
      <h2>Four ways to celebrate</h2>
      <p>The one you want usually comes down to a single question: do you want to be
        somewhere else, or do you want us somewhere else? Ten or more at our tables is a
        large party. Food at your place is catering, which you collect. The truck is the
        only one where we turn up. And if the point of the night is raising money, a
        Tuesday fundraiser beats all three.</p>
    </div>
    <div class="tiles tiles--3">
      <a class="tile on-dark" href="{{ u('/large-party-reservations/') }}">{{ img('dining-room-kids', 'A group celebrating at Square Peg', sizes='(min-width:1000px) 33vw, 100vw')|safe }}<div class="tile-body"><span class="eyebrow">At the restaurant</span><h3>Large party reservations</h3><p>Birthdays, team dinners, showers and reunions.</p><span class="btn">Request a date {{ icons.arrow|safe }}</span></div></a>
      <a class="tile on-dark" href="{{ u('/catering/') }}">{{ img('pizza-boxes', 'Stacked Square Peg pizza boxes', sizes='(min-width:1000px) 33vw, 100vw')|safe }}<div class="tile-body"><span class="eyebrow">At your place</span><h3>Catering</h3><p>Wood-fired pizza for any headcount, ready for pickup.</p><span class="btn">Get a quote {{ icons.arrow|safe }}</span></div></a>
      <a class="tile on-dark" href="{{ u('/food-truck/') }}">{{ img('truck-tent', 'The Square Peg food truck at an event', sizes='(min-width:1000px) 33vw, 100vw')|safe }}<div class="tile-body"><span class="eyebrow">Anywhere</span><h3>The food truck</h3><p>A wood-fired oven on wheels at your event.</p><span class="btn">Book the truck {{ icons.arrow|safe }}</span></div></a>
      <a class="tile on-dark" href="{{ u('/fundraisers/') }}">{{ img('team-kids', 'A youth team at a Square Peg Tuesday fundraiser', sizes='(min-width:1000px) 33vw, 100vw')|safe }}<div class="tile-body"><span class="eyebrow">For your cause</span><h3>Tuesday fundraisers</h3><p>20% of food sales back to your school, team or cause.</p><span class="btn">Pick a Tuesday {{ icons.arrow|safe }}</span></div></a>
    </div>
  </div>
</section>
<section class="section" id="classes">
  <div class="wrap two-col" style="align-items:center">
    {{ feature('dough', 'A ball of fresh pizza dough ready to stretch', 'Everyone’s a chef here') }}
    <div class="stack">
      <span class="eyebrow">Monthly · adults & kids</span>
      <h2>Pizza-making classes</h2>
      <p class="prose">Square Peg believes everyone is a chef, and we want to bring your inner chef to life. Every month we host adult pizza-making classes, plus kids’ pizza-making classes for <strong>$10</strong>.</p>
      <ul class="checks"><li>Stretch, top and fire your own pie</li><li>Adult classes every month</li><li>Kids’ classes are $10</li></ul>
      <p class="cat-note"><b>Booking a party instead?</b> A private kids class runs on your own
        date for a group of {{ pc.min_kids }} or more &mdash; {{ pc.price }} a child, with the
        arcade as an optional extra. <a href="{{ u('/kids-pizza-class/') }}">See the private kids class</a>.</p>
      <div class="btn-row"><a class="btn" href="{{ site.events_calendar_url or u('/entertainment/') }}"{% if site.events_calendar_url %} target="_blank" rel="noopener" data-track="classes_click" data-src="private-events"{% endif %}>See dates & get tickets</a>{% if site.instagram %}<a class="btn btn--line" href="{{ site.instagram }}" rel="noopener"{{ ext|safe }}>Follow on Instagram</a>{% endif %}</div>
    </div>
  </div>
</section>
"""

T["careers"] = """
<section class="page-head on-dark">
  {{ img('oven-fire', 'The fire inside a Square Peg wood-fired oven', eager=True, cls='bg')|safe }}
  <div class="wrap">
    <nav class="crumbs" aria-label="Breadcrumb"><a href="{{ u('/') }}">Home</a><span aria-hidden="true">/</span><span>Careers</span></nav>
    <span class="eyebrow">Now hiring at every location</span>
    <h1>Join the Square Peg crew</h1>
    <p class="lede">We hire for attitude and instinct, and we’ll teach you the rest. Managers, servers, bartenders, kitchen and pizza cooks: start anywhere, grow everywhere.</p>
    <div class="btn-row"><a class="btn" href="#apply">See open roles</a></div>
  </div>
</section>
<section class="section section--paper" id="apply">
  <div class="wrap">
    <div class="section-head"><span class="eyebrow">Pick your location & position when you apply</span><h2>Open positions</h2></div>
    <div class="careers-embed"><iframe id="wingman-careers" src="{{ site.careers_embed_src }}" title="Careers at Square Peg Pizzeria: we're hiring" loading="lazy"></iframe></div>
    <p class="note" style="margin-top:14px">Trouble loading? <a href="{{ site.careers_external }}" rel="noopener" target="_blank">Open the careers page</a>.</p>
  </div>
</section>
"""

T["simple"] = """
<section class="page-head on-dark"><div class="wrap"><span class="eyebrow">{{ eyebrow }}</span><h1>{{ h1 }}</h1><p class="lede">{{ lede }}</p>
<div class="btn-row"><a class="btn" href="{{ u('/locations/') }}" data-open-picker="order">{{ icons.bag|safe }}Order now</a><a class="btn btn--ghost" href="{{ u('/') }}">Back to home</a></div></div></section>
{% if prose %}<section class="section"><div class="wrap prose">{{ prose|safe }}</div></section>{% endif %}
"""

env = Environment(loader=DictLoader(T), autoescape=select_autoescape(default_for_string=True, default=True))

# ---------------------------------------------------------------- build
PASTA_NAMES = [n for n, _ in dict((k, v) for _, k, v in MENU["sections"])["pasta"]]

def gift_bounce():
    """The bounce-back, with the edge dates the page gates itself on: the day
    before buying opens and the day after spending closes, plus the long-form
    dates for the status strip. Derived rather than typed twice, because a hand
    written "Oct 31" that disagrees with buy_from is exactly the bug nobody sees
    until the promotion is live."""
    g = dict(GIFT_BOUNCE)
    bf, bt = date.fromisoformat(g["buy_from"]), date.fromisoformat(g["buy_to"])
    uf, ut = date.fromisoformat(g["use_from"]), date.fromisoformat(g["use_to"])
    g["buy_from_eve"] = (bf - timedelta(days=1)).isoformat()
    g["use_to_next"] = (ut + timedelta(days=1)).isoformat()
    for k, d in (("buy_from_long", bf), ("buy_to_long", bt),
                 ("use_from_long", uf), ("use_to_long", ut)):
        g[k] = f"{d.strftime('%B')} {d.day}"
    return g


def halloween():
    """Halloween week with the dates the page gates itself on: the day before it
    starts, and the day after it ends."""
    hw = dict(HALLOWEEN)
    a = date.fromisoformat(hw["starts"])
    b = date.fromisoformat(hw["ends"])
    hw["eve"] = (a - timedelta(days=1)).isoformat()
    hw["after"] = (b + timedelta(days=1)).isoformat()
    hw["starts_long"] = f"{a.strftime('%A')}, {a.strftime('%B')} {a.day}"
    return hw


def hh_group(head, blurb, items):
    """One happy hour group: heading, optional blurb, then name / price / detail rows."""
    rows = []
    for name, price, detail, tag in items:
        badge = f'<span class="hh-badge">{escape(tag)}</span>' if tag else ""
        rows.append(
            f'<li class="hh-item"><div class="hh-line"><span class="hh-name">{escape(name)}{badge}</span>'
            f'<span class="hh-dot" aria-hidden="true"></span>'
            f'<span class="hh-price">{escape(price)}</span></div>'
            f'<p class="hh-desc">{escape(detail)}</p></li>')
    lede = f'<p class="hh-blurb">{escape(blurb)}</p>' if blurb else ""
    return (f'<div class="hh-group"><h4>{escape(head)}</h4>{lede}'
            f'<ul class="hh-list">{"".join(rows)}</ul></div>')


def happy_hour(l):
    """Happy hour for one location, or None. Adds the display + gating dates for
    the "starts <date>" flag, which hides itself the day the menu goes live."""
    hh = HAPPY_HOUR.get(l["slug"])
    if not hh:
        return None
    hh = dict(hh)
    hh["hours"] = happy_hour_windows(l)
    if hh.get("starts"):
        d = date.fromisoformat(hh["starts"])
        hh["starts_long"] = f"{d.strftime('%A')}, {d.strftime('%B')} {d.day}"
        hh["starts_eve"] = (d - timedelta(days=1)).isoformat()
    return hh


LUNCH_END = "14:00"   # the $10 lunch runs until 2pm


def lunch_windows():
    """Which locations can actually serve the $10 lunch, worked out from their own
    opening times rather than typed by hand, so changing hours updates the list.

    A store qualifies on a weekday when it opens before 2pm; the window starts at
    11am or at opening, whichever is later."""
    def mins(t):
        hh, mm = map(int, t.split(":"))
        return hh * 60 + mm

    out = []
    for l in LOCATIONS:
        days = []
        for d in DAYS[:5]:
            v = l["hours"].get(d)
            if v and mins(v[0]) < mins(LUNCH_END):
                days.append((d, v[0] if mins(v[0]) > mins("11:00") else "11:00"))
        if not days:
            continue
        # "Mon-Fri" when it is every weekday, otherwise name the days
        names = [d for d, _ in days]
        if names == DAYS[:5]:
            when = "Monday\u2013Friday"
        elif len(names) == 1:
            when = DAY_NAMES[names[0]] + " only"
        elif names == DAYS[:5][DAYS[:5].index(names[0]):]:
            when = f"{DAY_NAMES[names[0]]}\u2013Friday"
        else:
            when = ", ".join(DAY_NAMES[d] for d in names)
        # Lead with the latest opening so nobody turns up to a locked door, then
        # name the days that open earlier.
        by_start = {}
        for d, st in days:
            by_start.setdefault(st, []).append(d)
        starts = sorted(by_start, key=mins)
        frm = f"from {fmt_time(starts[-1])}"
        for st in starts[:-1]:
            ds = ", ".join(DAY_NAMES[d] for d in by_start[st])
            frm += f" ({fmt_time(st)} {ds})"
        out.append({"name": l.get("short") or l["name"], "slug": l["slug"],
                    "when": when, "from": frm,
                    "all_week": names == DAYS[:5]})
    return out


for _k, _v in T.items():
    if "__GAME_DEAL_BAND__" in _v:
        T[_k] = _v.replace("__GAME_DEAL_BAND__", GAME_DEAL_BAND)


def loc_menu(l):
    pastas = l.get("pastas") or PASTA_NAMES
    words = [("eggplant parm" if p == "The Bella Parmigiana" else p.lower()) for p in pastas]
    kids, salads = l.get("kids_menu", True), l.get("salads", True)
    parm = l.get("parm_line", "chicken and meatball parm sandwiches")
    wood = l.get("wood", True)
    rest = [parm] + (["salads"] if salads else []) + [("wood-fired wings" if wood else "wings")] + (["a kids’ menu"] if kids else [])
    return {"pastas": pastas, "words": words, "extra": l.get("menu_extra", []), "detroit": l.get("detroit", True), "bar": l.get("bar", True),
            "kids": kids, "rest": rest, "parm": parm, "wood": wood}

def join_and(items):
    items = list(items)
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]

def location_faqs(l):
    name = (l.get("short") or l["name"])
    lines = "; ".join(hours_summary(l))
    return [
        (f"What are Square Peg {name}’s hours?", f"{lines}. " + ("Holiday hours are posted on this page as soon as they change." if l.get("hours_source") == "google" else "Holiday hours may vary; online ordering always shows live availability.")),
        (f"Is Square Peg {name} an Italian restaurant?",
         f"Yes. Along with {'wood-fired ' if l.get('wood', True) else ''}pizza, Square Peg {name} serves Italian-American favorites like {join_and(loc_menu(l)['words'][:4])}, plus {join_and([r for r in loc_menu(l)['rest'] if 'kids' not in r] + ['desserts'])}."),
    ] + ([
        (f"Is Square Peg {name} a good restaurant for families?",
         f"Yes. There’s a kids’ menu (pasta, spaghetti and meatballs, chicken fingers, mac and cheese), room for big groups, and large party reservations for birthdays and team dinners."),
    ] if loc_menu(l)["kids"] else []) + ([
        (f"Does Square Peg {name} serve beer, wine and cocktails?",
         f"Yes. Square Peg {name} serves beer, wine and cocktails with dine-in meals, so it works for date nights, game nights and dinner with friends."),
    ] if loc_menu(l)["bar"] else []) + [
        (f"Can I order online from Square Peg {name}?", f"Yes. Tap “Order {name} online” to order for pickup, or choose delivery at checkout where it’s available."),
        ("Do you have gluten-free or vegan options?", "Yes. We offer a 12″ gluten-free crust, and vegan cheese can be added to any pizza."),
        (f"Does Square Peg {name} do catering?", f"Yes. {name} caters birthdays, office lunches, team events and more. Send a quick request on our catering page, or call {l['phone']}."),
        (f"Is Square Peg {name} close to {l['nearby'][0]} and {l['nearby'][1]}?", f"Yes. Square Peg {name} at {l['street']} in {l['city']} is a short drive from {', '.join(l['nearby'][:-1])} and {l['nearby'][-1]}. Order ahead online for pickup, or check delivery availability at checkout."),
        ("Can our group host a fundraiser here?", "Yes. Every Tuesday from 4pm to close, one organization earns 20% of food sales from its supporters — dine in or pickup."),
    ]

PRIVACY_TEXT = """<p class="note">Last updated: April 13, 2026</p>
<h2>Who we are</h2>
<p>Square Peg Pizzeria operates restaurants, catering, and food truck services across Connecticut and Florida. This Privacy Policy explains how we collect, use, and protect your personal information when you interact with our website, contact forms, rewards program, or SMS messaging service.</p>
<h2>What information we collect</h2>
<p>We may collect the following personal information:</p>
<ul><li>Name</li><li>Email address</li><li>Phone number</li><li>Location preference (which restaurant location you are associated with)</li><li>Messages or inquiries you submit through our contact form</li><li>Order and transaction history when you order through our platform</li></ul>
<h2>How we use your information</h2>
<p>We use your personal information to:</p>
<ul><li>Respond to your inquiries and customer service requests</li><li>Process online orders and catering bookings</li><li>Administer our loyalty and rewards program</li><li>Send you SMS messages you have explicitly opted into, including promotions, event announcements, order confirmations, and loyalty rewards updates</li><li>Send you email communications you have opted into</li><li>Improve our services and website experience</li></ul>
<h2>SMS messaging</h2>
<p>If you opt into our SMS program, the following terms apply:</p>
<ul><li><strong>Program:</strong> Square Peg Pizzeria SMS Alerts</li><li><strong>Message Type:</strong> Promotions &amp; deals, event announcements, order confirmations, loyalty &amp; rewards updates</li><li><strong>Frequency:</strong> Message frequency varies. You may receive up to 8 messages per month.</li><li><strong>Rates:</strong> Message and data rates may apply. Check with your mobile carrier.</li><li><strong>Opt-Out:</strong> Reply STOP, CANCEL, END, QUIT, or UNSUBSCRIBE at any time to opt out. You will receive one final confirmation message and no further messages.</li><li><strong>Help:</strong> Reply HELP for assistance, or contact us at <a href="mailto:info@squarepegpizzeria.com">info@squarepegpizzeria.com</a> or (860) 286-0415.</li></ul>
<h2>Data sharing</h2>
<p>We do not sell your personal information to third parties.</p>
<p>No mobile information will be shared with third parties or affiliates for marketing or promotional purposes.</p>
<p>SMS opt-in data and consent will not be shared with any third party under any circumstances.</p>
<p>We may share your information with service providers who assist us in operating our website and fulfilling orders, solely for that purpose and under strict confidentiality obligations.</p>
<h2>Data retention</h2>
<p>We retain your personal information for as long as necessary to provide our services and comply with legal obligations. You may request deletion of your data at any time.</p>
<h2>Your rights</h2>
<p>You have the right to:</p>
<ul><li>Access the personal information we hold about you</li><li>Request correction of inaccurate information</li><li>Request deletion of your personal information</li><li>Opt out of SMS messages at any time by replying STOP</li><li>Opt out of marketing emails by clicking the unsubscribe link in any email</li></ul>
<h2>How to contact us</h2>
<p>To exercise any of your rights, or if you have questions about this Privacy Policy, contact us at:</p>
<p><strong>Business:</strong> Square Peg Pizzeria<br><strong>Email:</strong> <a href="mailto:info@squarepegpizzeria.com">info@squarepegpizzeria.com</a><br><strong>Phone:</strong> (860) 286-0415<br><strong>Website:</strong> <a href="https://squarepegpizzeria.com">https://squarepegpizzeria.com</a></p>
<h2>Changes to this policy</h2>
<p>We may update this Privacy Policy from time to time. The date at the top of this page reflects the most recent revision. Continued use of our services after any update constitutes your acceptance of the revised policy.</p>"""
TERMS_TEXT = """<p class="note">Last updated: April 13, 2026</p>
<p>These Terms &amp; Conditions govern your use of the Square Peg Pizzeria website and SMS messaging program. By using our website or opting into our SMS program, you agree to these terms.</p>
<h2>SMS messaging program</h2>
<h3>Enrollment</h3>
<p>By providing your phone number and checking the opt-in box on any of our forms, you consent to receive recurring automated text messages from Square Peg Pizzeria. Your consent is not a condition of any purchase.</p>
<h3>Message types</h3>
<p>Messages may include: promotional offers and deals, event and entertainment announcements, order confirmations and updates, loyalty and rewards program notifications.</p>
<h3>Message frequency</h3>
<p>Message frequency varies. You may receive up to 8 messages per month.</p>
<h3>Charges</h3>
<p>Message and data rates may apply. Square Peg Pizzeria does not charge for SMS messages, but your mobile carrier’s standard messaging rates may apply.</p>
<h3>How to opt out</h3>
<p>Reply STOP, CANCEL, END, QUIT, or UNSUBSCRIBE at any time to opt out of all future messages. You will receive one confirmation message and will receive no further messages from this program.</p>
<h3>How to get help</h3>
<p>Reply HELP to any message. You may also contact us at <a href="mailto:info@squarepegpizzeria.com">info@squarepegpizzeria.com</a> or call us at (860) 286-0415.</p>
<h3>Supported carriers</h3>
<p>Service is available on all major US carriers including AT&amp;T, Verizon, T-Mobile, Sprint, Boost, Cricket, MetroPCS, US Cellular, and others. Carrier support may vary.</p>
<h2>Website use</h2>
<p>The Square Peg Pizzeria website is provided for informational and ordering purposes. We reserve the right to update or modify the website and its content at any time without notice.</p>
<h2>Intellectual property</h2>
<p>All content on this website, including text, images, logos, and graphics, is the property of Square Peg Pizzeria and may not be reproduced without written permission.</p>
<h2>Limitation of liability</h2>
<p>Square Peg Pizzeria is not liable for any indirect, incidental, or consequential damages arising from your use of our website or SMS program.</p>
<h2>Changes to these terms</h2>
<p>We may update these Terms &amp; Conditions at any time. The date at the top of this page reflects the most recent update. Continued use of our website or SMS program constitutes acceptance of any updated terms.</p>
<h2>Contact us</h2>
<p>Questions about these terms? Contact us at <a href="mailto:info@squarepegpizzeria.com">info@squarepegpizzeria.com</a> or (860) 286-0415.</p>
<p><strong>Business:</strong> Square Peg Pizzeria<br><strong>Website:</strong> <a href="https://squarepegpizzeria.com">https://squarepegpizzeria.com</a><br><strong>Email:</strong> <a href="mailto:info@squarepegpizzeria.com">info@squarepegpizzeria.com</a><br><strong>Phone:</strong> (860) 286-0415</p>"""

def main():
    if PREV.exists():
        shutil.rmtree(PREV)
    if OUT.exists():
        if REUSE:
            OUT.rename(PREV)
        else:
            shutil.rmtree(OUT)
    OUT.mkdir(parents=True)
    g = apply_google_hours()
    print("  toast: " + (f"order/menu links -> {TOAST_SUBDOMAIN} (launch mode)" if TOAST_ON_SUBDOMAIN
                         else f"order/menu links -> {TOAST_MAIN_DOMAIN} (pre-launch). Set TOAST_ON_SUBDOMAIN = True in data/content.py on launch day."))
    apply_service_areas()
    global TOWN_COUNT
    TOWN_COUNT = sum(len(rows) for _, rows in town_directory())
    print(f"  hours: {g} of {len(LOCATIONS)} locations from Google" if g else "  hours: from data/content.py")
    build_images()
    build_email_images()
    logo_ratio = build_brand()
    LOGO_RATIO[0] = logo_ratio
    css = (ROOT / "src" / "site.css").read_text()
    if not PREVIEW:
        faces = [("Big Shoulders Display", "big-shoulders-display", w) for w in (800, 900)] + [("Figtree", "figtree", w) for w in (400, 600, 700, 800)]
        css = "".join(f'@font-face{{font-family:"{f}";font-style:normal;font-weight:{w};font-display:swap;src:url(/fonts/{slug}-latin-{w}-normal.woff2) format("woff2")}}' for f, slug, w in faces) + css
        shutil.copytree(ROOT / "src" / "fonts", OUT / "fonts")
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    css = re.sub(r"\s*\n\s*", "", css)
    js = (ROOT / "src" / "site.js").read_text()
    jsv = hashlib.md5(js.encode()).hexdigest()[:8]
    # The Playground bundle. Loaded only on /play/ pages, so the wheel and the
    # poll code never reach a visitor who came for a phone number.
    playjs = (ROOT / "src" / "play.js").read_text()
    playjsv = hashlib.md5(playjs.encode()).hexdigest()[:8]

    for l in LOCATIONS:
        l["summary"] = hours_summary(l)
        l.setdefault("short", None)
    locs_json = json.dumps([{
        "slug": l["slug"], "name": l["name"], "short": l.get("short") or l["name"], "street": l["street"], "city": l["city"], "state": l["state"],
        "phone": l["phone"], "tel": tel(l["phone"]), "order": order_url(l), "url": url(f"/locations/{l['slug']}/"),
        "lat": l["lat"], "lng": l["lng"], "hours": l["hours"], "special": l.get("special") or {}, "region": l["region"]} for l in LOCATIONS], separators=(",", ":"))
    cfg_json = json.dumps({"chatSrc": "" if PREVIEW else SITE["chat_src"], "chatId": SITE["chat_widget_id"], "locationsUrl": url("/locations/"),
                           "supabaseUrl": SITE.get("supabase_url", ""), "supabaseKey": SITE.get("supabase_anon_key", ""), "thanksUrl": url("/thanks/"),
                           "contactEndpoint": "" if PREVIEW else SITE.get("contact_endpoint", "")})

    # gtag.js is about a megabyte of JavaScript and costs roughly a second of
    # main-thread time on a mid-range phone — it was the whole gap between the
    # desktop and mobile PageSpeed scores. The stub and the dataLayer queue stay
    # inline, so gtag() calls from site.js are recorded from the first paint; only
    # the download waits, for the first sign of a real visitor or TAG_DELAY,
    # whichever comes first. gtag.js replays the queue when it lands, so nothing
    # queued is lost — only a visitor who leaves within TAG_DELAY without
    # touching the page goes uncounted.
    analytics = ""
    tags = []
    if SITE["ga4_id"]:
        analytics += ('<script>window.dataLayer=window.dataLayer||[];'
                      'function gtag(){dataLayer.push(arguments)}'
                      'gtag("js",new Date());'
                      f'gtag("config","{SITE["ga4_id"]}");</script>')
        tags.append(f'https://www.googletagmanager.com/gtag/js?id={SITE["ga4_id"]}')
    if SITE["meta_pixel_id"]:
        analytics += ("<script>!function(f,b,e,v,n,t,s){if(f.fbq)return;n=f.fbq=function(){n.callMethod?n.callMethod.apply(n,arguments):n.queue.push(arguments)};"
                      "if(!f._fbq)f._fbq=n;n.push=n;n.loaded=!0;n.version='2.0';n.queue=[]}(window,document,'script');"
                      f"fbq('init','{SITE['meta_pixel_id']}');fbq('track','PageView');</script>")
        tags.append("https://connect.facebook.net/en_US/fbevents.js")
    if tags:
        analytics += ("<script>(function(){var T=" + json.dumps(tags) + ",d=0,"
                      "E=['pointerdown','keydown','touchstart','scroll','mousemove'];"
                      "function go(){if(d)return;d=1;clearTimeout(t);"
                      "E.forEach(function(e){removeEventListener(e,go)});"
                      "T.forEach(function(u){var s=document.createElement('script');"
                      "s.async=!0;s.src=u;document.head.appendChild(s)})}"
                      f"var t=setTimeout(go,{TAG_DELAY});"
                      "E.forEach(function(e){addEventListener(e,go,{passive:!0})});"
                      "})();</script>")

    base_ctx = dict(
        u=url, tel=tel, order=order_url, hero_picture=hero_picture, drawer_extra=DRAWER_EXTRA, drawer_groups=[(g, [(tuple(i) + (None, None))[:4] for i in items]) for g, items in DRAWER_GROUPS], gcb=GIFT_BOUNCE, more=MORE, review=review_url, gd=GAME_DAY, gd_locs=[l for l in LOCATIONS if l.get('bar', True)], st_locs=[l for l in LOCATIONS if l.get('sunday_ticket')], ent=ENTERTAINMENT, hc=HUSKY_CONTEST, fg=FRIENDSGIVING, vd=VETERANS, vd_art=VD_ART, ent_from=ent_from, ent_dates_all={l['slug']: ent_dated(l) for l in LOCATIONS if ENT_DATES.get(l['slug'])}, events_all=sorted(([dict(e, loc=l) for l in LOCATIONS for e in location_events(l)]), key=lambda e: e['date']), events_by_slug={l['slug']: location_events(l) for l in LOCATIONS if EVENTS.get(l['slug'])}, ent_slugs=[l['slug'] for l in LOCATIONS if ENTERTAINMENT.get(l['slug']) or ENT_DATES.get(l['slug']) or EVENTS.get(l['slug'])],  ent_count=["no", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"][len(ENTERTAINMENT)], day_names=DAY_NAMES, promos=PROMOS, loc_by_slug={l["slug"]: l for l in LOCATIONS}, embeds=EMBEDS, contact_topics=CONTACT_TOPICS, season=CORP_SEASON, today=TODAY, ce=CORPORATE_EVENTS, cg=CORPORATE_GIFTS, maps=maps_url, embed=maps_embed, img=img, icons=ICONS, pizza_art=PIZZA_ART, sports_art=SPORTS_ART, nav=NAV,
        site=dict(SITE, toast_account=TOAST_HOST + SITE["toast_account_path"]), ev=EVENTS_BAND, gdeal=GAME_DEAL, gdeal_slugs=GAME_DEAL_SLUGS, locs=LOCATIONS, regions=REGIONS, more_groups=[(g, [(tuple(i) + (None, None))[:4] for i in items]) for g, items in MORE_GROUPS], deal=DEAL, deals=DEALS, pairing=PAIRING, links_rows=[(tuple(r) + (None, None))[:6] for r in LINKS], calc=CALC, faq_groups=PIZZA_FAQ, trivia=PIZZA_TRIVIA, quiz=QUIZ, datenight=DATE_NIGHT, points=POINTS, perks=APP_PERKS,
        sigs=SIGNATURES, reviews=REVIEWS, preview=PREVIEW, logo_img=logo_img, css=css, jsv=jsv, locs_json=locs_json, cfg_json=cfg_json,
        year=date.today().year, analytics=analytics, ent_json=json.dumps({l["slug"]: {"name": l.get("short") or l["name"], "url": url(f"/locations/{l['slug']}/"), "events": ENTERTAINMENT.get(l["slug"], []), "dates": ENT_DATES.get(l["slug"], [])} for l in LOCATIONS if ENTERTAINMENT.get(l["slug"]) or ENT_DATES.get(l["slug"])}, separators=(",", ":")), logo_ratio=logo_ratio, imgbase="img/" if PREVIEW else "/img/",
        has_img=has_img, ext=' target="_blank"' if PREVIEW else "", staging=STAGING, band=band, town_count=TOWN_COUNT, pasta_items=dict((k, v) for _, k, v in MENU["sections"])["pasta"], join_and=join_and, hh_group=hh_group, hwart=HW_ART, lunch_where=lunch_windows(),
        event_types=["Catering pickup", "Food truck", "Party at the restaurant", "Corporate / office", "School or team event", "Wedding or large event"],
        pagejs="", pagejsv=playjsv, play=PLAY, wheels=WHEELS, debates=DEBATES, conf=CONFESSIONS,
        lab=LAB, lab_live=LAB_LIVE, tft=TFT, app_perks=APP_PERKS, tallies=TALLIES,
        tally_line=tally_line,
    )

    pages = []  # (path, title, desc, body_template, extra ctx, schema, og, hero)

    pages.append(("/", "Square Peg Pizzeria | Italian Restaurant & Wood-Fired Pizza",
                  "Wood-fired pizza, pasta and Italian-American favorites at 10 Square Peg restaurants in CT and Delray Beach, FL. Order pickup, delivery or catering.",
                  "home", {}, org_schema(), "margherita-board", None))
    pages.append(("/locations/", "Italian Restaurants & Pizza Near You | Square Peg Pizzeria",
                  "Square Peg Pizzeria restaurants in Glastonbury, East Hartford, Vernon, Bolton, Storrs, Preston, Plainville, Berlin, Shelton, CT and Delray Beach, FL.",
                  "locations", {}, graph(breadcrumbs([("Home", "/"), ("Locations", "/locations/")]),
                  {"@type": "ItemList", "name": "Square Peg Pizzeria locations", "itemListElement": [
                      {"@type": "ListItem", "position": i + 1, "url": abs_url(f"/locations/{l['slug']}/"), "name": f"Square Peg Pizzeria {l.get('short') or l['name']}"} for i, l in enumerate(LOCATIONS)]}), "margherita-board", None))

    for l in LOCATIONS:
        name = l.get("short") or l["name"]
        others = sorted([o for o in LOCATIONS if o is not l], key=lambda o: (o["lat"] - l["lat"]) ** 2 + (o["lng"] - l["lng"]) ** 2)[:3]
        faqs = location_faqs(l)
        schema = graph(restaurant_schema(l), breadcrumbs([("Home", "/"), ("Locations", "/locations/"), (l["name"], f"/locations/{l['slug']}/")]), faq_schema(faqs))
        title = f"Italian Restaurant & Pizza in {l['city']}, {l['state']} | Square Peg"
        oven = "wood-fired " if l.get("wood", True) else ""
        desc = f"Italian restaurant and {oven}pizza at {l['street']}, {l['city']}, {l['state']}: pasta, chicken parm, wings and kids' meals. Hours, {l['phone']}, order online."
        pages.append((f"/locations/{l['slug']}/", title, desc, "location",
                      dict(l=l, lm=loc_menu(l), hh=happy_hour(l), hh_when=happy_hour_windows(l), rows=hours_rows(l), specials=special_rows(l), near=others, faqs=faqs, events=location_events(l), ent_dates=ent_dated(l), partners=PARTNERS.get(l['slug'], []),
                           local_page=next((t for t in TOWN_PAGES if t["store"] == l["slug"]), None)), schema, l["photo"], l["photo"]))

    menu_schema = {"@type": "Menu", "@id": abs_url("/our-menu/#menu"), "name": "Square Peg Pizzeria menu", "url": abs_url("/our-menu/"),
                   "inLanguage": "en", "hasMenuSection": [
                       {"@type": "MenuSection", "name": "Wood-fired pizza", "hasMenuItem": [{"@type": "MenuItem", "name": n, "description": d} for n, d, _ in SIGNATURES]}] + [
                       {"@type": "MenuSection", "name": t, "hasMenuItem": [{"@type": "MenuItem", "name": n, "description": d} for n, d in items]} for t, _, items in MENU["sections"]]}
    pages.append(("/our-menu/", "Menu: Pasta, Chicken Parm & Wood-Fired Pizza | Square Peg",
                  "The Square Peg Pizzeria menu: wood-fired and Detroit-style pizza, pasta alla vodka, chicken parmesan, Italian subs, wings, kids' meals, beer, wine and cocktails.",
                  "our_menu", dict(menu=MENU), graph(menu_schema, breadcrumbs([("Home", "/"), ("Menu", "/our-menu/")])), "table-spread", "table-spread"))
    dir_towns = town_directory()
    pages.append(("/areas-we-serve/", "Towns We Serve in CT, RI & South FL | Square Peg Pizzeria",
                  f"Find the closest Square Peg Pizzeria to your town. {TOWN_COUNT} towns in Connecticut, Rhode Island and South Florida are within 15 miles of one of our kitchens.",
                  "areas", dict(towns=dir_towns), graph(breadcrumbs([("Home", "/"), ("Locations", "/locations/"), ("Towns we serve", "/areas-we-serve/")])), "oven-pizza", None))
    pages.append(("/catering/", "Pizza Catering in Connecticut | Square Peg Pizzeria",
                  "Wood-fired pizza catering for parties, offices, schools and events from all 10 Square Peg Pizzeria locations. Get a quote in 60 seconds.",
                  "catering", dict(faqs=CATERING_FAQ, cat=CATERING), graph(faq_schema(CATERING_FAQ), breadcrumbs([("Home", "/"), ("Catering", "/catering/")])), "table-spread", "table-spread"))
    pages.append(("/large-party-reservations/", "Large Party & Group Reservations | Square Peg Pizzeria",
                  "Reserve for a big group at any Square Peg Pizzeria in CT or Delray Beach, FL. Birthdays, team dinners, showers and reunions with wood-fired pizza.",
                  "parties", dict(faqs=LARGE_PARTY_FAQ, routes=EVENT_ROUTES), graph(faq_schema(LARGE_PARTY_FAQ), breadcrumbs([("Home", "/"), ("Large Parties", "/large-party-reservations/")])), "friends-holiday", "friends-holiday"))
    pages.append(("/gift-card-bonus/", "Buy $100 in Gift Cards, Get $20 Free | Square Peg Pizzeria",
                  "Every $100 in Square Peg Pizzeria gift cards bought in store during November or December comes with a $20 voucher, good January 1 through February 13. Open to everyone.",
                  "giftcard_bonus", dict(gb=gift_bounce()), graph(breadcrumbs([("Home", "/"), ("Gift Card Bonus", "/gift-card-bonus/")])),
                  "giftcard-og", "giftcard-hero"))
    pages.append(("/corporate/", "Corporate Holiday Parties & Client Events | Square Peg Pizzeria",
                  "Host your company holiday party, client appreciation night or team dinner at any of 10 Square Peg Pizzeria locations. A room or a reserved section, food planned ahead, and a tab you cap.",
                  "corporate", dict(event_faqs=CORPORATE_EVENTS_FAQ),
                  graph(faq_schema(CORPORATE_EVENTS_FAQ),
                        breadcrumbs([("Home", "/"), ("Corporate Events", "/corporate/")])),
                  "catering-table", "catering-table"))
    pages.append(("/contact/", "Contact Us | Square Peg Pizzeria",
                  "Contact Square Peg Pizzeria: phone numbers for all 10 locations, email, and a message form for catering, large parties, gift cards, jobs and more.",
                  "contact", {}, graph({"@type": "ContactPage", "url": abs_url("/contact/"), "name": "Contact Square Peg Pizzeria",
                                        "about": {"@id": ORG_ID}},
                                       {"@type": "Organization", "@id": ORG_ID, "name": SITE["name"], "email": SITE["email"],
                                        "contactPoint": [{"@type": "ContactPoint", "contactType": "customer service", "email": SITE["email"], "areaServed": ["US-CT", "US-FL"], "availableLanguage": "en"}]},
                                       breadcrumbs([("Home", "/"), ("Contact", "/contact/")])), None, None))
    pages.append(("/promotions/", "Pizza Specials, $10 Lunch & App Rewards | Square Peg Pizzeria",
                  "Square Peg Pizzeria specials: Tuesday pasta night, $1 wings Wednesday, half-price wine Friday, $10 weekday lunch, app rewards, punch cards and 15% off for heroes.",
                  "promotions", {}, graph(breadcrumbs([("Home", "/"), ("Specials", "/promotions/")])), "oven-pizza", "oven-pizza"))
    pages.append(("/game-day/", "Game Day Specials | Square Peg Pizzeria",
                  "Football season at Square Peg: $4 Green Tea shots, $7 game day cocktails, $4 Miller Lite and two game day pizzas at nine Connecticut and Florida locations.",
                  "game_day", {}, graph(breadcrumbs([("Home", "/"), ("Specials", "/promotions/"), ("Game Day", "/game-day/")])), "oven-fire", "oven-fire"))
    pages.append(("/entertainment/", "Trivia, Bingo & DJ Nights | Square Peg Pizzeria",
                  "Weekly trivia, bingo and DJ nights at Square Peg Pizzeria in Plainville, Shelton, East Hartford, Glastonbury, Preston, Storrs and Delray Beach.",
                  "entertainment", {}, graph(breadcrumbs([("Home", "/"), ("Entertainment", "/entertainment/")])), "friends-holiday", "friends-holiday"))
    pages.append(("/private-events/", "Private Events & Pizza-Making Classes | Square Peg Pizzeria",
                  "Plan a private event at Square Peg Pizzeria, and join our monthly pizza-making classes for adults plus kids' classes from " + PIZZA_CLASS["price"] + " a child. Parties, catering and the food truck.",
                  "private_events", dict(routes=EVENT_ROUTES, pc=PIZZA_CLASS), graph(breadcrumbs([("Home", "/"), ("Private Events & Classes", "/private-events/")])), "table-spread", "table-spread"))
    pages.append(("/kids-pizza-class/", "Kids Pizza-Making Class | Square Peg Pizzeria",
                  "Book a private kids pizza-making class at Square Peg Pizzeria. Children make their own "
                  "pizza with one of our chefs and it is cooked in our brick oven. "
                  + PIZZA_CLASS["price"] + " a child, minimum "
                  + str(PIZZA_CLASS["min_kids"]) + " children, with the arcade as an optional extra.",
                  "kids_class", dict(pc=PIZZA_CLASS),
                  graph(breadcrumbs([("Home", "/"), ("Private Events & Classes", "/private-events/"),
                                     ("Kids Pizza-Making Class", "/kids-pizza-class/")])),
                  "kid-slice", "kid-slice"))
    pages.append(("/team-night/", "Team Night | Square Peg Pizzeria",
                  "Any team, any sport: play your game, come into Square Peg Pizzeria in "
                  "uniform and the team gets a large cheese pizza and a pitcher of "
                  "soda. "
                  "Dine in, any day, at every location.",
                  "team_night", dict(tn=TEAM_NIGHT),
                  graph(breadcrumbs([("Home", "/"), ("Team Night", "/team-night/")])),
                  "team-kids", "team-kids"))
    pages.append(("/careers/", "Careers: Now Hiring | Square Peg Pizzeria",
                  "Join the Square Peg Pizzeria crew. Now hiring managers, servers, bartenders, kitchen staff and pizza cooks at locations across Connecticut and Delray Beach, FL.",
                  "careers", {}, graph(breadcrumbs([("Home", "/"), ("Careers", "/careers/")])), "oven-fire", "oven-fire"))
    # The local pages. Each one is hand-written in data/town_pages.py and only
    # exists because it says something its location page can't — Husky Bucks,
    # the casinos, the Boca drive. Never generate these per town.
    for tp in TOWN_PAGES:
        store = next(l for l in LOCATIONS if l["slug"] == tp["store"])
        pages.append((f"/{tp['slug']}/", tp["title"], tp["desc"], "townpage",
                      dict(tp=tp, store=store),
                      graph(faq_schema([(re.sub(r"<[^>]+>", "", q), re.sub(r"<[^>]+>", "", a))
                                        for q, a in tp["faq"]]),
                            breadcrumbs([("Home", "/"), ("Locations", "/locations/"),
                                         (tp["h1"], f"/{tp['slug']}/")])),
                      tp["hero"], tp["hero"]))
    pages.append(("/toys-for-tots/", "Toys for Tots Drop-Off | Square Peg Pizzeria",
                  "Drop a new, unwrapped toy at any Square Peg Pizzeria for Toys "
                  "for Tots, collected December 3 — and non-perishable food for "
                  "a local food bank through November.",
                  "tft", dict(tft=TFT),
                  graph(breadcrumbs([("Home", "/"), ("Toys for Tots", "/toys-for-tots/")])),
                  "kid-slice", "kid-slice"))
    pages.append(("/fundraiser-night/", "Fundraiser Night at Square Peg | How It Works for Guests",
                  "Supporting a school, team or nonprofit at Square Peg Pizzeria? Order on "
                  "their Tuesday — dine in or pickup — mention the group, and 20% goes "
                  "back to them.",
                  "fundraiser_night", dict(fn=FUNDRAISER_NIGHT),
                  graph(faq_schema(FUNDRAISER_NIGHT["faq"]),
                        breadcrumbs([("Home", "/"), ("Fundraisers", "/fundraisers/"),
                                     ("Fundraiser night", "/fundraiser-night/")])),
                  "team-kids", "team-kids"))
    pages.append(("/food-truck/", "Wood-Fired Pizza Food Truck for Events in CT | Square Peg",
                  "Book the Square Peg Pizzeria wood-fired pizza food truck for private parties, weddings, graduations, schools and corporate events in Connecticut.",
                  "truck", dict(truck=TRUCK, faqs=TRUCK_FAQ), graph(faq_schema(TRUCK_FAQ), breadcrumbs([("Home", "/"), ("Food Truck", "/food-truck/")])), "food-truck", "food-truck"))
    pages.append(("/deals/", "Pizza Deals & Rewards | Square Peg Pizzeria",
                  "Square Peg Pizzeria deals and rewards: a members-only dine-in offer every month, points on every visit, and rewards you redeem in the app. Joining is free.",
                  "deals", {}, graph(breadcrumbs([("Home", "/"), ("Deals & Rewards", "/deals/")])), "pizza-boxes", "pizza-boxes"))
    pages.append(("/fundraisers/", "Tuesday Night Restaurant Fundraisers | Square Peg Pizzeria",
                  "Earn 20% of food sales for your school, team or nonprofit with a Square Peg Pizzeria Tuesday Night Fundraiser. Dine in or pickup. Request your date.",
                  "fundraisers", dict(faqs=FUNDRAISER_FAQ), graph(faq_schema(FUNDRAISER_FAQ), breadcrumbs([("Home", "/"), ("Fundraisers", "/fundraisers/")])), "team-kids", "dining-room-kids"))
    pages.append(("/about/", "Our Story | Square Peg Pizzeria",
                  "Square Peg Pizzeria was started by UConn alumni in Glastonbury in 2020. Dough made fresh from scratch, never frozen, and a whole lot of Be Nice.",
                  "about", {}, graph(breadcrumbs([("Home", "/"), ("Our Story", "/about/")])), "dough", "dough"))
    hw = halloween()
    pages.append(("/halloween/",
                  f"{hw['name']}: Halloween at Square Peg Pizzeria",
                  f"{hw['when']}. Come in costume, {hw['kids']['price']} kids meals all week, and a "
                  f"costume contest at every Square Peg — best costume wins a {hw['prize']}.",
                  "halloween", dict(hw=hw),
                  graph(breadcrumbs([("Home", "/"), (hw["name"], "/halloween/")]),
                        {"@type": "Event", "name": f"{hw['name']} at Square Peg Pizzeria",
                         "startDate": hw["starts"], "endDate": hw["ends"],
                         "eventAttendanceMode": "https://schema.org/OfflineEventAttendanceMode",
                         "eventStatus": "https://schema.org/EventScheduled",
                         "description": hw["lede"],
                         "image": img_url("sp-three-pies", 1200),
                         "location": [{"@type": "Restaurant", "name": f"Square Peg Pizzeria {l['name']}",
                                       "address": {"@type": "PostalAddress", "streetAddress": l["street"],
                                                   "addressLocality": l["city"], "addressRegion": l["state"],
                                                   "postalCode": l["zip"], "addressCountry": "US"}}
                                      for l in LOCATIONS],
                         "organizer": {"@type": "Organization", "name": "Square Peg Pizzeria",
                                       "url": abs_url("/")}}),
                  "sp-three-pies", "oven-fire"))

    pages.append(("/roll-the-dice/", "Roll the Dice: Win Free Pizza at Lunch | Square Peg Pizzeria",
                  "Order any appetizer Monday–Thursday before 4pm at Square Peg Pizzeria, roll two dice, and win a free small cheese pizza or a $20 gift card.",
                  "dice", dict(dice=DICE), graph(breadcrumbs([("Home", "/"), ("Roll the Dice", "/roll-the-dice/")])), "table-spread", "table-spread"))
    pages.append(("/what-you-did/", "Square Peg Rewards: $5 Welcome Reward | Square Peg Pizzeria",
                  "Join Square Peg Rewards free and get a $5 welcome reward, points on every visit and members-only deals at all ten Square Peg Pizzeria locations.",
                  "caught", dict(shots=CAUGHT_SHOTS, app_perks=APP_PERKS, points=POINTS),
                  graph(breadcrumbs([("Home", "/"), ("Square Peg Rewards", "/what-you-did/")])), "sp-hero-board", "sp-hero-board"))
    _m = dict((k, v) for _, k, v in MENU["sections"])
    evidence_menu = [("Pasta", _m["pasta"][:4]), ("Parm & subs", _m["sandwiches"][:4]), ("Starters & wings", _m["starters"][:4])]
    pages.append(("/evidence/", "Order Square Peg Pizzeria | Wood-Fired Pizza, Pasta & Subs",
                  "Wood-fired pizza, pasta, parm subs and wings from Square Peg Pizzeria. Order online for pickup or delivery from ten locations in Connecticut and Delray Beach, FL.",
                  "evidence", dict(sigs=SIGNATURES, menu_bits=evidence_menu),
                  graph(breadcrumbs([("Home", "/"), ("Order", "/evidence/")])), "sp-three-pies", "sp-three-pies"))
    pages.append(("/links/", "Square Peg Pizzeria | All Our Links",
                  "Order online, find a location, see this month's specials, book catering or a fundraiser, and join the Square Peg Pizzeria rewards app.",
                  "links", {}, "", "margherita-board", "margherita-board"))
    pages.append(("/pizza-faq/", "Pizza FAQ: Slices, Reheating, Sizes & More | Square Peg Pizzeria",
                  "How many slices in a large pizza, how to reheat wood-fired pizza without ruining it, and how much to order. Answered by Square Peg Pizzeria.",
                  "pizzafaq", {}, graph(faq_schema([(q, re.sub(r"<[^>]+>", "", a)) for _, items in PIZZA_FAQ for q, a in items]),
                                        breadcrumbs([("Home", "/"), ("Pizza FAQ", "/pizza-faq/")])),
                  "oven-pizza", "oven-pizza"))
    pages.append(("/pizza-trivia/", "Pizza Trivia: Facts, Myths & History | Square Peg Pizzeria",
                  "Pizza facts worth knowing and three myths worth retiring, including the truth about Queen Margherita. From the wood-fired ovens at Square Peg Pizzeria.",
                  "trivia", {}, graph(breadcrumbs([("Home", "/"), ("Pizza trivia", "/pizza-trivia/")])),
                  "dough", "dough"))
    pages.append(("/date-night/", "Date Night Ideas in CT & Delray Beach | Square Peg",
                  "A good date night without the production. Wood-fired pizza, a proper bar, happy hour every day and half-price bottles on Fridays, at ten Square Pegs.",
                  "datenight", {}, graph(breadcrumbs([("Home", "/"), ("Date night", "/date-night/")])),
                  "friends-sharing", "friends-sharing"))
    pages.append(("/what-pizza-are-you/", "Quiz: What Pizza Are You? | Square Peg Pizzeria",
                  "Six questions, one answer you can actually order. Take the Square Peg Pizzeria pizza personality quiz and find the pie that matches you.",
                  "quiz", dict(quiz_json=ld_raw(dict(QUIZ, photos={k: img_url(v[1], 800).replace(SITE["domain"], "") for k, v in QUIZ["results"].items()}))),
                  graph(breadcrumbs([("Home", "/"), ("What pizza are you?", "/what-pizza-are-you/")])),
                  "sp-three-pies", "sp-three-pies"))
    pages.append(("/pizza-calculator/", "Pizza Calculator: How Many Pizzas? | Square Peg Pizzeria",
                  "How many pizzas for your party? Enter adults and kids and get the answer, based on what is actually on a 12-inch and an 18-inch pie.",
                  "calculator", dict(calc_json=ld_raw(CALC)), graph(breadcrumbs([("Home", "/"), ("Pizza calculator", "/pizza-calculator/")])),
                  "pizza-boxes", "pizza-boxes"))
    pages.append(("/pairing/", "What to Drink With Pizza | Ask Sal | Square Peg Pizzeria",
                  "Tell Sal what you're ordering and get a drink that actually fits. Plus six pizza and drink pairings worth knowing, from the team at Square Peg Pizzeria.",
                  "pairing", {}, graph(breadcrumbs([("Home", "/"), ("Pairing guide", "/pairing/")])),
                  "pie-spicy-margherita", "pie-spicy-margherita"))
    pages.append(("/monthly-specials/", f"{LTO['month']} Specials | Square Peg Pizzeria",
                  # Built from the month's actual sections. The old line promised
                  # "pizzas, starters, dessert and cocktails" every month, which
                  # was wrong as soon as a month ran no starters -- December does
                  # a sandwich, two pizzas and a dessert and no starter at all.
                  f"Square Peg Pizzeria's {LTO['month']} {LTO['year']} limited-time menu: "
                  + ", ".join(t.lower() for t, _ in LTO["sections"])
                  + (" and seasonal cocktails" if LTO.get("cocktails") else "")
                  + ". Order online or dine in at ten locations.",
                  "lto", dict(lto=LTO, ltos=LTO_MONTHS),
                  graph(breadcrumbs([("Home", "/"), ("Monthly specials", "/monthly-specials/")])),
                  LTO["hero"], LTO["hero"]))
    pages.append(("/golden-pie/", "The Golden Pie | Square Peg Pizzeria",
                  "There are gold cards hidden in Square Peg dining rooms. Find one "
                  "and your next small cheese pizza is on us. Here are the rules.",
                  "golden_pie", {},
                  graph(breadcrumbs([("Home", "/"), ("The Golden Pie", "/golden-pie/")])),
                  "table-spread", "table-spread"))
    # Off the site the day after. TODAY is stamped at build time and the
    # nightly hours sync rebuilds, so this stops emitting the page on the 12th.
    # The client-side gate empties it at midnight in the visitor's own
    # timezone; this removes it.
    if TODAY <= PJDAY["ends"]:
        pages.append(("/pj-day/", "PJ Day for the Kids | Square Peg Pizzeria",
                      f"Wear your pajamas to Square Peg on {PJDAY['long']}, 2026. Our "
                      f"staff will be in theirs. Scan the code on our screens if "
                      f"you would like to give, and it goes straight to Connecticut "
                      f"Children's "
                      f"Center for Cancer & Blood Disorders. Nine Connecticut "
                      f"restaurants.",
                      "pjday",
                      dict(pj=PJDAY, ct_locs=[l for l in LOCATIONS if l.get("state") == "CT"]),
                      graph(breadcrumbs([("Home", "/"), ("PJ Day", "/pj-day/")])),
                      "friends-holiday", "friends-holiday"))
    pages.append(("/veterans-day/", "Veterans Day: Free Lunch | Square Peg Pizzeria",
                  f"Thank you for your service. On {VETERANS['long']}, 2026, Square Peg "
                  f"Pizzeria gives veterans and active-duty service members "
                  f"{VETERANS['offer']}, at all ten locations. Dine in or take out.",
                  "veterans", {},
                  graph(breadcrumbs([("Home", "/"), ("Veterans Day", "/veterans-day/")])),
                  "table-spread", "table-spread"))
    pages.append(("/friendsgiving/", "Friendsgiving Catering | Square Peg Pizzeria",
                  f"Pre-order Friendsgiving catering from Square Peg Pizzeria for "
                  f"{FRIENDSGIVING['from_long']}\u2013{FRIENDSGIVING['to_long']}, 2026. "
                  f"Trays, pizza and dessert, boxed for pickup at all ten locations. "
                  f"Order by {FRIENDSGIVING['early_long']} for a free "
                  f"{FRIENDSGIVING['treat']}.",
                  "friendsgiving", {},
                  graph(breadcrumbs([("Home", "/"), ("Catering", "/catering/"),
                                     ("Friendsgiving", "/friendsgiving/")])),
                  "friends-holiday", "friends-holiday"))
    pages.append(("/sms-terms/", "SMS Terms | Square Peg Pizzeria", "Terms for the Square Peg Pizzeria text message program: message frequency, carrier costs, how to opt out at any time, and where to get help.",
                  "sms", dict(sms=SMS_TERMS), None, None, None))
    # ---- The Playground
    pages.append(("/play/", "The Square Peg Playground | Pizza Games & Debates",
                  "A pizza decision wheel, the arguments that divide every table, and an "
                  "anonymous confession booth. No sign-up, no email. From Square Peg Pizzeria.",
                  "play", dict(pagejs="play.js"),
                  graph(breadcrumbs([("Home", "/"), ("Playground", "/play/")])),
                  "oven-fire", "oven-fire"))
    pages.append(("/play/wheel/", "Pizza Decision Wheel: What Should I Order? | Square Peg",
                  "Can't decide what to eat? Spin the Square Peg pizza wheel and let fate "
                  "pick dinner. Four wheels, real menu items, and a button that orders it.",
                  "wheel", dict(pagejs="play.js", wheel_json=ld_raw([
                      dict(slug=w["slug"], name=w["name"], prompt=w["prompt"], items=w["items"]) for w in WHEELS])),
                  graph(breadcrumbs([("Home", "/"), ("Playground", "/play/"), ("The wheel", "/play/wheel/")])),
                  "pizza-boxes", "pizza-boxes"))
    pages.append(("/play/debate/", "The Great Pizza Debate: Vote on Pizza's Biggest Arguments | Square Peg",
                  "Pineapple, ranch, folding, cold leftovers. Vote on the arguments that "
                  "divide every table and see how Connecticut and Florida disagree.",
                  "debate_index", dict(pagejs="play.js"),
                  graph(breadcrumbs([("Home", "/"), ("Playground", "/play/"), ("The Debate", "/play/debate/")])),
                  "friends-sharing", "friends-sharing"))
    for d in DEBATES:
        t = tally(d)
        pages.append((f"/play/debate/{d['slug']}/", d["title"], d["desc"], "debate",
                      dict(pagejs="play.js", d=d, tally=t, tally_sentence=tally_sentence(t),
                           others=[o for o in DEBATES if o["slug"] != d["slug"]][:5],
                           hero_img="friends-sharing"),
                      graph(breadcrumbs([("Home", "/"), ("Playground", "/play/"),
                                         ("The Debate", "/play/debate/"), (d["q"], f"/play/debate/{d['slug']}/")]),
                            debate_schema(d, t)),
                      "friends-sharing", "friends-sharing"))
    pages.append(("/play/confessions/", "The Pizza Confession Booth | Square Peg Pizzeria",
                  "Fifteen things people do to pizza and will not admit to. Tick the ones "
                  "you've done, anonymously, and find out how alone you really are.",
                  "confessions", dict(pagejs="play.js", pct_of=conf_pct),
                  graph(breadcrumbs([("Home", "/"), ("Playground", "/play/"), ("Confession booth", "/play/confessions/")])),
                  "pizza-boxes", "pizza-boxes"))
    # Every bench on one page. They used to be a page each, which meant a
    # reload to go from pizza to pasta and five URLs to promote; the tab row
    # swaps them in place now. The old URLs 301 here (see redirect_map) and
    # land on the right bench by hash, so anything already shared still works.
    # LAB_LIVE still gates the whole page (see data/content.py), and a bench
    # that is not live stays out of the tab row while remaining reachable at
    # its own hash for review.
    _labs_all = [dict(b, tab=b["slug"].replace("-lab", ""),
                      json=json.dumps(lab_spec(b), separators=(",", ":")),
                      post=SITE["lab_endpoint"] if b["endpoint"] else "")
                 for b in BUILDERS]
    _labs_live = [o for o in _labs_all if o["live"]]
    pages.append(("/play/labs/", "Square Peg Labs | Square Peg Pizzeria",
                  LAB_HUB["meta"], "labs",
                  dict(pagejs="play.js", hub=LAB_HUB,
                       labs_all=_labs_all, labs_live=_labs_live), None,
                  "sp-pies-board", "sp-pies-board"))

    pages.append(("/partners/", "Local Partners | Square Peg Pizzeria",
                  "The nearby businesses each Square Peg Pizzeria partners with — we promote "
                  "them on our screens, they put us in front of their people, and no money "
                  "changes hands either way.", "partners",
                  dict(pt=PARTNERS), None, "sp-hero-board", "sp-hero-board"))

    pages.append(("/thanks/", "Thank You | Square Peg Pizzeria", "Thanks for reaching out to Square Peg Pizzeria.", "simple",
                  dict(eyebrow="Request received", h1="Thank you!", lede="We got your request and will get back to you within one business day. While you wait, there’s pizza.", prose=""), None, None, None))
    pages.append(("/privacy/", "Privacy Policy | Square Peg Pizzeria", "How Square Peg Pizzeria collects, uses and protects the information you share on this website, in our rewards program and by text.", "simple",
                  dict(eyebrow="Privacy", h1="Privacy policy", lede="What we collect, how we use it, and the choices you have.",
                       prose=PRIVACY_TEXT), None, None, None))
    pages.append(("/terms/", "Terms & Conditions | Square Peg Pizzeria", "The terms for using the Square Peg Pizzeria website, our offers, promotions and rewards program, gift cards, and our text message program.", "simple",
                  dict(eyebrow="Terms", h1="Terms & conditions", lede="The rules for using this website, our offers and our text messages.",
                       prose=TERMS_TEXT), None, None, None))
    pages.append(("/404.html", "Page Not Found | Square Peg Pizzeria", "That page doesn’t exist.", "simple",
                  dict(eyebrow="404", h1="This page is a square peg.", lede="It doesn’t fit anywhere. Let’s get you back to the pizza."), None, None, None))

    rendered = []
    for path, title, desc, tpl, extra, schema, og, hero in pages:
        ctx = dict(base_ctx, **extra)
        ctx["path"] = path
        body = env.get_template(tpl).render(**ctx)
        og_url, og_alt = "", ""
        if not PREVIEW and path not in ("/404.html", "/thanks/"):
            h1m = re.search(r"<h1[^>]*>(.*?)</h1>", body, re.S)
            h1_html = re.sub(r'<span class="(?:eyebrow h1-eyebrow|h1-sub)">.*?</span></?span>|<span class="(?:eyebrow h1-eyebrow|h1-sub)">.*?</span>', "", h1m.group(1) if h1m else title, flags=re.S)
            head_txt = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", h1_html)).split())
            ebm = re.search(r'<span class="eyebrow">(.*?)</span>', body, re.S)
            eyebrow = " ".join(html.unescape(re.sub(r"<[^>]+>", "", ebm.group(1))).split()) if ebm else "Square Peg Pizzeria"
            sub = ""
            if path.startswith("/locations/") and "l" in extra:
                l = extra["l"]; eyebrow = f"Wood-fired pizza · {l['city']}, {l['state']}"; sub = f"{l['street']}, {l['city']} · {l['phone']}"
            if path == "/":
                head_txt, eyebrow, sub = "Pizza worth remembering.", "Wood-fired pizza · CT & Delray Beach", "10 locations · Order pickup or delivery"
            if path == "/monthly-specials/":
                y, mo, dy = LTO["ends"].split("-")
                head_txt = f"{LTO['month']} Limited Time Menu"
                eyebrow = f"Limited time · through {_MONTHS[int(mo) - 1]} {int(dy)}"
                nf = sum(len(i) for _, i in LTO["sections"])
                nd = len(LTO["cocktails"])
                sub = _qty(nf, "dish", "dishes").capitalize()
                if nd:
                    sub += " and " + _qty(nd, "cocktail", "cocktails")
                sub += f", only in {LTO['month']}."
            key = "home" if path == "/" else path.strip("/").replace("/", "-")
            # Month-stamped so each month's card gets a fresh URL — Facebook and
            # LinkedIn cache share images by URL and will not re-scrape the old one.
            if path == "/monthly-specials/":
                key += "-" + LTO["ends"][:7]
            og_url = make_og(key, og or "margherita-board", eyebrow, head_txt, sub)
            og_alt = head_txt if "Square Peg" in head_txt else f"{head_txt} | Square Peg Pizzeria"
        ctx.update(bare=(path == "/links/"), title=title, desc=desc, body=body, canonical=abs_url(path if path != "/404.html" else "/"),
                   og_image=og_url, og_alt=og_alt, schema=ld(schema) if schema else "",
                   preload_tag="")
        if path == "/" and not PREVIEW and IMG_META.get("margherita-board") and IMG_META.get("oven-fire"):
            md, mm = IMG_META["margherita-board"], IMG_META["oven-fire"]
            ctx["preload_tag"] = ('<link rel="preload" as="image" type="image/avif" media="(min-width:900px)" imagesizes="56vw" fetchpriority="high" imagesrcset="' + ", ".join(f"/img/margherita-board-{x}.avif {x}w" for x in md["widths"]) + '">'
                                  '<link rel="preload" as="image" type="image/avif" media="(max-width:899px)" imagesizes="100vw" fetchpriority="high" imagesrcset="' + ", ".join(f"/img/oven-fire-{x}.avif {x}w" for x in mm["widths"]) + '">')
        elif hero:
            ctx["preload_tag"] = preload(hero, "100vw")
        rendered.append((path, title, desc, body, ctx))
        if not PREVIEW:
            doc = env.get_template("page").render(**ctx)
            full_css = ctx["css"]
            slim = purge_css(full_css, doc, path)
            doc = doc.replace("<style>" + full_css + "</style>", "<style>" + slim + "</style>", 1)
            doc = external_new_tab(doc)
            if path == "/404.html":
                doc = doc.replace('<meta name="description"', '<meta name="robots" content="noindex"><meta name="description"', 1)
            if path in UNLISTED:
                doc = doc.replace('<meta name="description"', '<meta name="robots" content="noindex"><meta name="description"', 1)
            dest = OUT / (path.lstrip("/") if path.endswith(".html") else path.lstrip("/") + "index.html")
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(doc)

    if PREVIEW:
        build_preview(rendered, base_ctx, js)
    else:
        import subprocess
        try:
            terser = os.environ.get("TERSER") or shutil.which("terser") or "/tmp/fs/node_modules/.bin/terser"
            for src, name in ((js, "site.js"), (playjs, "play.js")):
                mini = subprocess.run([terser, "-c", "-m"], input=src, capture_output=True, text=True, timeout=60)
                (OUT / name).write_text(mini.stdout if mini.returncode == 0 and mini.stdout.strip() else src)
        except Exception:
            (OUT / "site.js").write_text(js)
            (OUT / "play.js").write_text(playjs)
        write_extras([p for p in pages if p[0] not in UNLISTED and p[0] != "/404.html"])
    if PREV.exists():
        shutil.rmtree(PREV)
    print(f"  pages: {len(rendered)} -> {OUT}")

# Google uses <lastmod> only where it looks consistently accurate, and stamping
# every page with the build date on every build is exactly how a sitemap teaches
# it to stop looking. This keeps a small ledger of when each page's content last
# genuinely changed, so a date in the sitemap means something.

# ---------- Playground vote tallies
#
# Fetched into data/poll_tallies.json by scripts/sync_polls.py and refreshed
# nightly by a GitHub Action. They are rendered into the HTML at build time on
# purpose: a debate page whose results only appear after a fetch is, to a
# crawler, a page with no results on it, and the whole reason these pages are
# worth having is that they carry real numbers. The browser updates them live
# after someone votes — that part is for the visitor.

# Pages that exist but are not for search engines: thank-you and utility pages,
# plus anything still behind a launch flag. One list so the noindex meta and the
# sitemap can never disagree about what is hidden — a page left out of the
# sitemap but still indexable is the failure mode this prevents.
#   /fundraiser-night/ — the page an approved group sends to its own supporters.
#     It goes out in the confirmation email after a Tuesday is booked, and it is
#     not something a stranger should land on from a search: out of context it
#     reads like an offer anyone can turn up and claim, when it only applies to
#     one group, at one location, on one night.
UNLISTED = {"/thanks/", "/what-you-did/", "/evidence/", "/links/", "/fundraiser-night/",
            "/corporate/", "/gift-card-bonus/", "/kids-pizza-class/",
            "/team-night/", "/friendsgiving/", "/veterans-day/",
            "/pj-day/",
            # Not ready to go live: the card has to be printed and placed first,
            # and a page promising a hunt that is not running yet is worse than
            # no page. Remove from this set to launch it.
            "/golden-pie/"}
# A bench with no deployed backend cannot take entries, so it stays off the
# tab row until it can -- that is the `live` flag in data/labs.py, and it is
# now the only thing it gates, because there is one page rather than five.
if not LAB_LIVE:
    UNLISTED.add("/play/labs/")

# Out of the sitemap and the internal link lists once the contest is over. The
# URL still works, so anything already shared keeps resolving and the page
# explains that the contest has wrapped.
if TODAY > HALLOWEEN["ends"]:
    UNLISTED.add("/halloween/")

# The Toys for Tots page carries two deliberate placeholders. Launching with
# either still empty would publish a page telling the public "dates to come",
# so the flag alone is not enough — the content has to be there too.
_tft_unknown = [n for n in TFT["locations"]
                if n not in {l["name"] for l in LOCATIONS}]
if _tft_unknown:
    raise SystemExit(
        "Refusing to build: TFT['locations'] names no such Square Peg: "
        + ", ".join(_tft_unknown))
_tft_missing = [n for n, v in (("window", TFT["window"]),
                               ("offer_head", TFT["offer_head"]),
                               ("offer_body", TFT["offer_body"])) if not v.strip()]
if TFT["live"] and _tft_missing:
    raise SystemExit(
        "Refusing to build: TFT['live'] is True but these are still empty: "
        + ", ".join(_tft_missing)
        + ".\nFill them in data/content.py, or set TFT['live'] = False to keep "
          "the page unlisted while you work on it.")
if not TFT["live"]:
    UNLISTED.add("/toys-for-tots/")

TALLIES_FILE = ROOT / "data" / "poll_tallies.json"
try:
    TALLIES = json.loads(TALLIES_FILE.read_text()) if TALLIES_FILE.exists() else {}
except json.JSONDecodeError:
    TALLIES = {}

# Below this, percentages are noise and we say the real thing instead.
MIN_VOTES = 25


def tally(d):
    """Counts and percentages for one debate. Zeroes when nobody has voted."""
    rows = TALLIES.get("debate:" + d["slug"], {})
    keys = [k for k, _ in d["options"]]
    counts = {k: int(rows.get(k, {}).get("all", 0)) for k in keys}
    total = sum(counts.values())
    pct = {k: (round(counts[k] * 100 / total) if total else 0) for k in keys}
    # Make the two halves add to 100 even after rounding.
    if total and sum(pct.values()) != 100:
        pct[max(keys, key=lambda k: counts[k])] += 100 - sum(pct.values())

    return dict(counts=counts, total=total, pct=pct)


def tally_sentence(t):
    if not t["total"]:
        # Evergreen on purpose. The baked tallies are never refreshed now, so
        # this is the line a crawler sees forever — "no votes yet" would be
        # wrong the moment somebody votes, and nobody would ever notice.
        return "Cast your vote to see where everyone else landed."
    if t["total"] == 1:
        return "One vote so far. Yours."
    if t["total"] < MIN_VOTES:
        return f"{t['total']} votes so far \u2014 early days, so take the split lightly."
    return f"{t['total']:,} votes so far."


def conf_pct(key):
    """What share of the people who confessed ticked this one.

    The denominator is the most-ticked confession rather than the number of
    visitors, because we never count visitors — only ticks. So it reads as
    "of the people who owned up, this many owned up to this"."""
    rows = TALLIES.get("confession", {})
    if not rows:
        return 0
    top = max(int(v.get("all", 0)) for v in rows.values()) or 1
    return round(int(rows.get(key, {}).get("all", 0)) * 100 / top)


def debate_schema(d, t):
    """Marked up as a QAPage. The question is genuinely a question people ask,
    and our answer is the written take rather than the vote."""
    return {
        "@type": "QAPage",
        "mainEntity": {
            "@type": "Question",
            "name": d["q"],
            "text": d["q"],
            "answerCount": 1,
            "acceptedAnswer": {
                "@type": "Answer",
                "text": " ".join(re.sub(r"<[^>]+>", "", x) for x in d["prose"]),
                "url": abs_url(f"/play/debate/{d['slug']}/"),
            },
        },
    }


def tally_line(d):
    """The one-line summary on the debate index card."""
    t = tally(d)
    if not t["total"]:
        return "Have your say"
    if t["total"] < MIN_VOTES:
        # Must match line() in src/play.js, which relabels these cards live —
        # otherwise the wording changes a second after load for no visible reason.
        return f"{t['total']} vote{'' if t['total'] == 1 else 's'} so far"
    top = max(t["pct"], key=lambda k: t["pct"][k])
    label = dict(d["options"])[top].rstrip(".")
    return f"{t['pct'][top]}% say \u201c{label}\u201d"

LASTMOD_FILE = ROOT / "data" / "lastmod.json"


def content_fingerprint(html):
    """Hash what a reader would notice changing.

    The inlined stylesheet and the cache-busting query on site.js are stripped
    first: a CSS tweak or a JS rebuild is not a change to this page's content,
    and letting either in would mark all 41 pages modified over a one-line fix."""
    h = re.sub(r"(?is)<style>.*?</style>", "", html)
    h = re.sub(r"site\.js\?v=[0-9a-f]+", "site.js", h)
    return hashlib.md5(h.encode("utf-8")).hexdigest()


def lastmod_dates(pages):
    """path -> the date its content last changed, persisted across builds."""
    try:
        ledger = json.loads(LASTMOD_FILE.read_text())
    except Exception:
        ledger = {}
    out, changed = {}, 0
    for path, *_ in pages:
        rel = path.lstrip("/") or "index.html"
        f = OUT / (rel if rel.endswith(".html") else rel + "/index.html")
        try:
            fp = content_fingerprint(f.read_text(encoding="utf-8"))
        except Exception:
            out[path] = TODAY
            continue
        prev = ledger.get(path)
        if prev and prev.get("hash") == fp:
            out[path] = prev["date"]
        else:
            out[path] = TODAY
            changed += 1
        ledger[path] = {"hash": fp, "date": out[path]}
    if not PREVIEW and not STAGING:
        LASTMOD_FILE.write_text(json.dumps(ledger, indent=1, sort_keys=True))
        print(f"  sitemap: {changed} of {len(pages)} pages changed today")
    return out


def write_extras(pages):
    mod = lastmod_dates(pages)
    urls = "".join(f"<url><loc>{abs_url(p[0])}</loc><lastmod>{mod.get(p[0], TODAY)}</lastmod></url>" for p in pages)
    (OUT / "sitemap.xml").write_text(f'<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>')
    bots = ["Googlebot", "Bingbot", "Applebot", "Google-Extended", "Applebot-Extended", "GPTBot", "OAI-SearchBot", "ChatGPT-User",
            "ClaudeBot", "Claude-SearchBot", "Claude-User", "PerplexityBot", "Perplexity-User", "CCBot", "Amazonbot", "DuckAssistBot"]
    robots = "# Search engines and AI assistants are welcome to read this site.\n"
    # /thanks/ is kept out of search by its own noindex tag, not by robots.txt. Blocking it here
    # too would stop Google reading that tag, which is how a "blocked" URL ends up indexed anyway
    # and shows up in Search Console as "Blocked by robots.txt".
    robots += "".join(f"User-agent: {b}\n" for b in bots) + "Allow: /\n\n"
    robots += "User-agent: *\nAllow: /\n\n" + f"Sitemap: {abs_url('/sitemap.xml')}\n"
    (OUT / "robots.txt").write_text(robots)
    order = SITE["order_base"]
    # Old Toast-site URLs -> new pages, and old ordering links -> the Toast ordering subdomain.
    (OUT / "_redirects").write_text(redirects_file())
    (OUT / "llms.txt").write_text(llms_txt())
    (OUT / "vercel.json").write_text(json.dumps(vercel_config(), indent=2))
    if STAGING:
        (OUT / "robots.txt").write_text("# Team review copy. Not for search engines.\nUser-agent: *\nDisallow: /\n")
    with open(ROOT / "REDIRECTS.csv", "w") as f:
        f.write("old_url,new_url,status\n")
        for a, b in redirect_map():
            f.write(f"{SITE['domain']}{a},{b if b.startswith('http') else SITE['domain'] + b},301\n")
    (OUT / "_headers").write_text("\n".join([
        "/*",
        "  X-Content-Type-Options: nosniff",
        "  Referrer-Policy: strict-origin-when-cross-origin",
        "  Permissions-Policy: geolocation=(self), camera=(), microphone=()",
        "  X-Frame-Options: SAMEORIGIN",
        "  Cross-Origin-Opener-Policy: same-origin-allow-popups",
        "  Strict-Transport-Security: max-age=63072000; includeSubDomains; preload",
        f"  Content-Security-Policy: {CSP_ENFORCED}",
        f"  Content-Security-Policy-Report-Only: {CSP_FULL}",
        "/img/*",
        "  Cache-Control: public, max-age=31536000, immutable",
        "/fonts/*",
        "  Cache-Control: public, max-age=31536000, immutable",
        "/site.js",
        "  Cache-Control: public, max-age=31536000, immutable",
        "/play.js",
        "  Cache-Control: public, max-age=31536000, immutable",
        "/*.html",
        "  Cache-Control: public, max-age=0, must-revalidate",
        "",
    ]))
    (OUT / "netlify.toml").write_text('[build]\n  publish = "."\n\n[build.processing.html]\n  pretty_urls = true\n')

CSP_ENFORCED = "frame-ancestors 'self'; base-uri 'self'; object-src 'none'; upgrade-insecure-requests"
# Everything the pages actually load: our own files, the Vendasta chat, analytics (when switched on),
# the Connect/Wingman form frames, Google Maps frames and Supabase for the contact form.
CSP_FULL = "; ".join([
    "default-src 'self'",
    "base-uri 'self'",
    "object-src 'none'",
    "frame-ancestors 'self'",
    "form-action 'self'",
    "img-src 'self' data: https:",
    "font-src 'self' data:",
    "style-src 'self' 'unsafe-inline'",
    "script-src 'self' 'unsafe-inline' https://challenges.cloudflare.com https://cdn.apigateway.co https://*.apigateway.co https://www.googletagmanager.com https://connect.facebook.net",
    "connect-src 'self' https://*.supabase.co https://*.functions.supabase.co https://challenges.cloudflare.com https://*.apigateway.co https://www.google-analytics.com https://*.analytics.google.com https://connect.facebook.net https://www.facebook.com",
    "frame-src https://challenges.cloudflare.com https://connect.squarepegpizzeria.com https://www.joinwingman.app https://www.google.com https://maps.google.com https://*.apigateway.co",
    "upgrade-insecure-requests",
])

ORDER_HOST = TOAST_SUBDOMAIN   # redirects from old main-domain Toast URLs always go here

def redirect_map():
    """Every URL in the old Toast sitemap -> its new home. 301 = permanent (passes SEO value)."""
    m = [
        # Old Toast website pages -> new pages
        ("/events-catering", "/catering/"), ("/catering-0", "/catering/"), ("/catering-5", "/catering/"),
        ("/catering-6", "/catering/"), ("/catering-booking", "/catering/"), ("/catering-form-test", "/catering/"),
        ("/party-requests", "/large-party-reservations/"),
        ("/tuesday-charity-night", "/fundraisers/"), ("/tuesday-charity-signup", "/fundraisers/#apply"),
        ("/monthly-deals", "/deals/"), ("/reward-program", "/deals/"),
        ("/gallery", "/about/"),
        ("/privacy-policy", "/privacy/"),
        # Toast-powered pages -> Toast on the order subdomain (same paths, so every deep link keeps working)
        ("/order", ORDER_HOST + "/order"), ("/order/*", ORDER_HOST + "/order/:splat"),
        ("/menu", ORDER_HOST + "/menu"),
        ("/account/*", ORDER_HOST + "/account/:splat"), ("/checkout/*", ORDER_HOST + "/checkout/:splat"),
        ("/cart/*", ORDER_HOST + "/cart/:splat"), ("/confirm/*", ORDER_HOST + "/confirm/:splat"),
    ]
    # Redirects that already exist on the old Toast site (Toast > Website > Path redirects), pointed straight at their new homes
    m += [("/party-request", "/large-party-reservations/"), ("/popmenu-order", ORDER_HOST + "/menu"),
          ("/events/*", "/entertainment/")]
    for l in LOCATIONS:
        town = l["city"].lower().replace(" ", "-")
        # /menu-<town> is what the old site's press coverage links to — CT Insider's
        # Storrs piece (DR 80) points at /menu-storrs. Sending it off to Toast hands
        # that link's value to Toast's domain, so it lands on our own location page,
        # which carries the order button anyway.
        m.append((f"/menu-{town}", f"/locations/{l['slug']}/"))
        # Old deep menu URLs: /menu/<toast slug>/group_.../item-... . Those exact paths 404 on the
        # subdomain now, so land the guest on that store's ordering page rather than a dead end.
        m.append((f"/menu/{l['toast']}", ORDER_HOST + "/order/" + l["toast"]))
        m.append((f"/menu/{l['toast']}/*", ORDER_HOST + "/order/" + l["toast"]))
    gc = SITE["gift_cards_url"]
    target = gc if not gc.startswith((SITE["domain"], ORDER_HOST)) else ORDER_HOST + TOAST_PATHS["gift_cards"]
    m += [("/gift-card", target), ("/gift-cards", target)]
    # Older (Popmenu-era) URLs still in Google's index, e.g. www.squarepegpizzeria.com/popmenu-digital-gift-cards
    m += [("/popmenu-digital-gift-cards", target),
          ("/menus", ORDER_HOST + "/menu"), ("/menus/*", ORDER_HOST + "/menu"), ("/dishes/*", ORDER_HOST + "/menu"),
          # Old Toast item pages, e.g. /items/bud-heavy?location=glastonbury — no way to map the
          # store from a static rule, so the menu picker is the honest landing place.
          ("/items", ORDER_HOST + "/menu"), ("/items/*", ORDER_HOST + "/menu"),
          # anything under /menu/ we haven't matched above
          ("/menu/*", ORDER_HOST + "/menu"),
          ("/food-trucks", "/food-truck/"),
          # The labs used to be a page each. One page now, so the old URLs land
          # on the right bench rather than a 404 -- /play/pizza-lab/ above all,
          # which is indexed and has been shared.
          ("/play/pizza-lab", "/play/labs/#pizza"),
          ("/play/pasta-lab", "/play/labs/#pasta"),
          ("/play/sandwich-lab", "/play/labs/#sandwich"),
          ("/play/salad-lab", "/play/labs/#salad"),
          ("/play/bar-lab", "/play/labs/#bar"),
          ("/reviews", "/about/"), ("/jobs", "/careers/")]
    return m

def redirects_file():
    lines = ["# Square Peg Pizzeria redirects (Netlify format). All permanent (301).",
             "# Pages that exist on the new site (/about, /contact, /entertainment, /food-truck, /locations, /private-events, /promotions, /roll-the-dice, /sms-terms) keep their URLs; no redirect needed.", ""]
    for a, b in redirect_map():
        lines.append(f"{a:<28} {b:<60} 301")
    return "\n".join(lines) + "\n"

def vercel_config():
    """Vercel equivalent of _redirects + _headers."""
    redirects = []
    for a, b in redirect_map():
        dst = b.replace(":splat", ":path*")
        if a.endswith("/*"):
            base = a[:-2]
            # /order/anything, plus the trailing-slash form. trailingSlash is on, so Vercel 308s
            # /order/foo to /order/foo/ BEFORE redirects run; without the twin that lands on a 404.
            for src in (base + "/:path*", base + "/:path*/"):
                redirects.append({"source": src, "destination": dst, "permanent": True})
            continue
        # match both /old-page and /old-page/ (Vercel adds the slash before redirects run)
        for src in (a, a + "/"):
            redirects.append({"source": src, "destination": dst, "permanent": True})
    headers = [
        {"source": "/(.*)", "headers": [
            {"key": "X-Content-Type-Options", "value": "nosniff"},
            {"key": "Referrer-Policy", "value": "strict-origin-when-cross-origin"},
            {"key": "Permissions-Policy", "value": "geolocation=(self), camera=(), microphone=()"},
            {"key": "X-Frame-Options", "value": "SAMEORIGIN"},
            {"key": "Content-Security-Policy", "value": CSP_ENFORCED},
            # Full policy in report-only mode first: check the browser console for blocks, then
            # move this value into Content-Security-Policy above (see SECURITY_AND_BACKUPS.md).
            {"key": "Content-Security-Policy-Report-Only", "value": CSP_FULL},
            {"key": "Cross-Origin-Opener-Policy", "value": "same-origin-allow-popups"},
            {"key": "Strict-Transport-Security", "value": "max-age=31536000; includeSubDomains"}]
            + ([{"key": "X-Robots-Tag", "value": "noindex, nofollow"}] if STAGING else [])},
        {"source": "/img/(.*)", "headers": [{"key": "Cache-Control", "value": "public, max-age=31536000, immutable"}]},
        {"source": "/fonts/(.*)", "headers": [{"key": "Cache-Control", "value": "public, max-age=31536000, immutable"}]},
        # site.js is requested as /site.js?v=<hash of its contents>, so a new build
        # is a new URL and the old one can be cached as long as the browser likes.
        {"source": "/site.js", "headers": [{"key": "Cache-Control", "value": "public, max-age=31536000, immutable"}]},
        {"source": "/play.js", "headers": [{"key": "Cache-Control", "value": "public, max-age=31536000, immutable"}]},
    ]
    return {"$schema": "https://openapi.vercel.sh/vercel.json", "trailingSlash": True, "cleanUrls": False,
            "redirects": redirects, "headers": headers}

def llms_txt():
    out = ["# Square Peg Pizzeria", "", "> Wood-fired pizza made fresh from scratch, with 10 locations in Connecticut and Delray Beach, Florida. Online ordering for pickup and delivery, catering, a wood-fired food truck, Tuesday night fundraisers, and a rewards app.", "",
           "## Locations"]
    for l in LOCATIONS:
        out.append(f"- [{l['name']}]({abs_url('/locations/' + l['slug'] + '/')}): {l['street']}, {l['city']}, {l['state']} {l['zip']} · {l['phone']} · order: {order_url(l)}")
        if l.get("areas"):
            out.append(f"  - Nearby towns (within 15 miles): {', '.join(r['name'] + ('' if r['state'] == l['state'] else ', ' + r['state']) for r in l['areas'])}")
    out += ["", "## Menu (Italian-American restaurant + wood-fired pizza)",
            "- Pizza: " + "; ".join(f"{n} ({d})" for n, d in MENU["pizza_styles"])]
    for t, _, items in MENU["sections"]:
        out.append(f"- {t}: " + ", ".join(n for n, _ in items))
    out += [f"- Full overview: {abs_url('/our-menu/')}. Live menus and prices: each location's order link above.", ""]
    out += ["## Pages",
            f"- [Catering]({abs_url('/catering/')})", f"- [Large party reservations]({abs_url('/large-party-reservations/')})", f"- [Contact]({abs_url('/contact/')})", f"- [Food truck]({abs_url('/food-truck/')})", f"- [Deals & rewards]({abs_url('/deals/')})",
            f"- [Tuesday fundraisers]({abs_url('/fundraisers/')})", f"- [Our story]({abs_url('/about/')})", f"- [Towns we serve]({abs_url('/areas-we-serve/')}): every town within 15 miles and its closest Square Peg", ""]
    return "\n".join(out)

SAFE_CLASSES = {"open", "is-past", "menu-open", "is-open", "is-closed", "is-soon", "is-today", "is-near", "is-pref", "is-sized",
                "pick", "pick-name", "pick-addr", "pick-meta", "pick-call", "tonight-card", "note", "status", "btn", "btn--sm", "sp-embed", "today",
                # injected by the quiz and the pizza calculator after load
                "quiz-prog", "quiz-bar", "quiz-q", "quiz-opts", "quiz-opt", "quiz-back",
                "quiz-result", "quiz-eyebrow", "quiz-pic", "btn--line", "btn-row",
                "calc-answer", "calc-eyebrow", "calc-big", "calc-sub", "calc-detail", "calc-empty"}

# Injected by src/play.js, which loads only on /play/ pages. Kept separate from
# SAFE_CLASSES because the stylesheet is inlined into every page: holding these
# globally would put the wheel's CSS into all 52 pages to serve 11 of them.
PLAY_CLASSES = {"is-on", "is-in", "is-mine", "is-done", "is-off",
                "wheel-lab", "is-flip", "wheel-win-eyebrow", "lab-done"}

def split_rules(css):
    """Top-level CSS blocks: plain rules, @media blocks (split further), and other @-rules kept as-is."""
    out, i, n = [], 0, len(css)
    while i < n:
        j = css.find("{", i)
        if j < 0:
            break
        head = css[i:j].strip()
        depth, k = 1, j + 1
        while k < n and depth:
            if css[k] == "{": depth += 1
            elif css[k] == "}": depth -= 1
            k += 1
        body = css[j + 1:k - 1]
        out.append((head, body))
        i = k
    return out

def purge_css(css, page_html, path=""):
    classes = set(re.findall(r'class="([^"]*)"', page_html))
    tokens = set(" ".join(classes).split()) | SAFE_CLASSES
    if path.startswith("/play/"):
        tokens |= PLAY_CLASSES
    ids = set(re.findall(r'id="([^"]+)"', page_html))
    def keep_selector(sel):
        need_c = re.findall(r"\.([a-zA-Z0-9_-]+)", sel)
        need_i = re.findall(r"#([a-zA-Z0-9_-]+)", sel)
        return all(c in tokens for c in need_c) and all(i in ids for i in need_i)
    def process(block):
        res = []
        for head, body in split_rules(block):
            if head.startswith("@media") or head.startswith("@supports"):
                inner = process(body)
                if inner:
                    res.append(head + "{" + inner + "}")
            elif head.startswith("@"):
                res.append(head + "{" + body + "}")
            else:
                sels = [x for x in head.split(",") if keep_selector(x)]
                if sels:
                    res.append(",".join(sels) + "{" + body + "}")
        return "".join(res)
    return process(css)

def external_new_tab(doc):
    """Every link that leaves squarepegpizzeria.com opens in a new tab."""
    def fix(m):
        tag = m.group(0)
        href = re.search(r'href="([^"]+)"', tag).group(1)
        if not href.startswith("http"):
            return tag
        host = re.sub(r"^https?://", "", href).split("/")[0].lower()
        if host in ("squarepegpizzeria.com", "www.squarepegpizzeria.com") and not re.search(r"/(order|menu|gift-cards?)(/|$)", href):
            return tag
        if "target=" not in tag:
            tag = tag[:-1] + ' target="_blank">'
        if "rel=" not in tag:
            tag = tag[:-1] + ' rel="noopener">'
        return tag
    return re.sub(r'<a\s[^>]*href="[^"]+"[^>]*>', fix, doc)

def build_preview(rendered, ctx, js):
    """One self-contained page: every route is a section, switched by the URL hash."""
    home = rendered[0][4]
    sections = []
    titles = {}
    for path, title, desc, body, _ in rendered:
        if path == "/404.html":
            continue
        sections.append(f'<div class="route" data-route="{path}"{"" if path == "/" else " hidden"}>{body}</div>')
        titles[path] = title
    header = env.get_template("header").render(**dict(ctx, path="/"))
    footer = env.get_template("footer").render(**ctx)
    router = """
<script>
(function(){
  var titles=%s;
  function go(){
    var h=location.hash.replace(/^#/,'')||'/';
    var anchor='';
    if(h.indexOf('#')>-1){anchor=h.split('#')[1];h=h.split('#')[0];}
    h=h.split('?')[0];
    if(h.charAt(0)!=='/'){var el=document.getElementById(h);if(el)el.scrollIntoView();return;}
    var found=false;
    document.querySelectorAll('.route').forEach(function(r){var on=r.getAttribute('data-route')===h;r.hidden=!on;if(on)found=true;});
    if(!found){document.querySelector('.route[data-route="/"]').hidden=false;h='/';}
    document.title=titles[h]||titles['/'];
    document.querySelectorAll('.nav a').forEach(function(a){a.toggleAttribute('aria-current',a.getAttribute('href')==='#'+h)});
    var d=document.getElementById('drawer');if(d)d.classList.remove('open');
    if(anchor){var t=document.getElementById(anchor);if(t){t.scrollIntoView();return;}}
    window.scrollTo(0,0);
  }
  document.addEventListener('click',function(e){
    var a=e.target.closest&&e.target.closest('a[href^="#"]');if(!a)return;
    var href=a.getAttribute('href');
    if(href.charAt(1)!=='/'){ // in-page anchor: keep current route
      e.preventDefault();var t=document.getElementById(href.slice(1));if(t)t.scrollIntoView({behavior:'smooth'});
    }
  });
  addEventListener('hashchange',go);go();
})();
</script>""" % json.dumps(titles)
    # rewrite "/page/#anchor" style links produced by u()+'#x'
    head = env.get_template("head").render(**home)
    head = re.sub(r"<title>.*?</title>", "<title>Square Peg Site Preview</title>", head, count=1)
    doc = (head + header +
           '<main id="main">' + "".join(sections) + "</main>" + footer +
           "<script>" + js + "</script>" + router)
    doc = doc.replace(' data-supabase="contact_messages"', '')
    doc = doc.replace('<form class="form" name=', '<form class="form" onsubmit="event.preventDefault();location.hash=\'/thanks/\'" name=')
    (OUT / "square-peg-site.html").write_text(external_new_tab(doc))

if __name__ == "__main__":
    main()
