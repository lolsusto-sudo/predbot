"""Player card images (FUT-style) drawn with Pillow. No image assets needed.

OVR 75-79 -> silver card, 80-89 -> gold card, 90-98 -> blue card.
"""

import functools
import io
import math
import random
import unicodedata

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageOps

W, H = 440, 620   # design size: every coordinate below is in these units
S = 3             # internal render scale (smooth edges)
OUT = 1.5         # final PNG size = W*OUT x H*OUT

_BOLD_FONTS = (
    "DejaVuSansCondensed-Bold.ttf", "DejaVuSans-Bold.ttf", "arialbd.ttf", "Arial Bold.ttf", "Arial-BoldMT.ttf",
    "LiberationSans-Bold.ttf", "NotoSans-Bold.ttf", "Roboto-Bold.ttf", "segoeuib.ttf", "calibrib.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSansCondensed-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/Library/Fonts/Arial Bold.ttf", "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
)

# text / accent / ring colours, border bands (depth_from, depth_to, colour) and the y of the "horizon" per card
THEMES = {
    "silver": dict(
        shape="scoop", horizon=318,
        text=(28, 31, 38), accent=(78, 84, 96), ring=(46, 50, 58), ring_in=(255, 255, 255),
        pill_text=(244, 246, 250), shadow=((255, 255, 255, 170), 1.2),
        bands=[(0, 2.5, (128, 134, 146)), (2.5, 4.5, (252, 252, 254))]),
    "gold": dict(
        shape="crown", horizon=336,
        text=(40, 28, 6), accent=(96, 68, 14), ring=(40, 28, 6), ring_in=(255, 236, 170),
        pill_text=(252, 236, 176), shadow=((255, 240, 180, 150), 1.2),
        bands=[(0, 2, (246, 218, 128)), (2, 7, (14, 14, 18)), (7, 8.5, (246, 218, 128))]),
    "blue": dict(
        shape="crown", horizon=318,
        text=(252, 232, 166), accent=(238, 198, 100), ring=(238, 198, 100), ring_in=(10, 26, 120),
        pill_text=(12, 28, 120), shadow=((0, 4, 40, 190), 2),
        bands=[(0, 3, (242, 204, 108)), (3, 4.5, (12, 16, 50)), (4.5, 6, (200, 164, 74))]),
}


def theme_key(ovr):
    return "blue" if ovr >= 90 else "gold" if ovr >= 80 else "silver"


@functools.lru_cache(maxsize=None)
def _font(size):
    size = int(size)
    for name in _BOLD_FONTS:
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # very old Pillow
        return ImageFont.load_default()


_MEASURE = ImageDraw.Draw(Image.new("L", (1, 1)))


def clean_name(name, fallback="PLAYER"):
    """Drop emoji / symbols the card font can't draw."""
    out = "".join(
        ch for ch in (name or "")
        if ord(ch) < 0x10000 and unicodedata.category(ch)[0] in "LNPZ" and ch.isprintable()
    )
    out = " ".join(out.split())
    return out or fallback


def _fit(text, max_w, start, min_size=12):
    """Largest font size (<= start) at which text fits max_w (design units)."""
    size = start
    while size > min_size:
        if _MEASURE.textlength(text, font=_font(size)) <= max_w:
            return size
        size -= 1
    return min_size


# ───────────── shapes ─────────────
def _quad(p0, c, p1, n=16):
    out = []
    for i in range(1, n + 1):
        t = i / n
        u = 1 - t
        out.append((u * u * p0[0] + 2 * u * t * c[0] + t * t * p1[0],
                    u * u * p0[1] + 2 * u * t * c[1] + t * t * p1[1]))
    return out


def _shield(style):
    L, R, M = 18, W - 18, W / 2
    pts = [(L, 536), (L, 112)]
    if style == "scoop":       # silver: flat top, concave corners
        T = 60
        pts += _quad((L, 112), (L + 54, 112), (L + 54, T))
        pts += [(R - 54, T)] + _quad((R - 54, T), (R - 54, 112), (R, 112))
    else:                      # gold / blue: sloped shoulders and a small crest
        pts += _quad((L, 112), (L, 92), (L + 28, 84))
        pts += [(176, 36)]
        pts += _quad((176, 36), (198, 36), (202, 22))
        pts += _quad((202, 22), (M, 2), (W - 202, 22))
        pts += _quad((W - 202, 22), (W - 198, 36), (W - 176, 36))
        pts += [(R - 28, 84)] + _quad((R - 28, 84), (R, 92), (R, 112))
    pts += [(R, 536)]
    pts += _quad((R, 536), (R - 92, 585), (M, 606))
    pts += _quad((M, 606), (L + 92, 585), (L, 536))
    return pts


def _stroke(pts, width, size):
    m = Image.new("L", size, 0)
    ImageDraw.Draw(m).line(pts + [pts[0]], fill=255, width=max(1, int(width)), joint="curve")
    return m


# ───────────── backgrounds (all return an RGB image of w x h render pixels) ─────────────
def _vgrad(w, h, stops):
    """Vertical multi-stop gradient. stops = [(0..1, (r, g, b)), ...] ending at 1.0."""
    img = Image.new("RGB", (w, h), stops[0][1])
    for (p0, c0), (p1, c1) in zip(stops, stops[1:]):
        y0, y1 = int(p0 * h), int(p1 * h)
        if y1 <= y0:
            continue
        g = Image.linear_gradient("L").resize((w, y1 - y0), Image.BILINEAR)
        img.paste(ImageOps.colorize(g, c0, c1), (0, y0))
    return img


def _beams(w, h, angle, segs):
    """Parallel metallic bands rising to the right. segs = (from, to, colour_a, colour_b), offsets in design px."""
    n = int(math.hypot(w, h)) + 8
    mid = n // 2
    layer = Image.new("RGB", (n, n), segs[0][2])
    for a, b, ca, cb in segs:
        y0, y1 = mid + int(a * S), mid + int(b * S)
        if y1 > y0:
            g = Image.linear_gradient("L").resize((n, y1 - y0), Image.BILINEAR)
            layer.paste(ImageOps.colorize(g, ca, cb), (0, y0))
    last_y = mid + int(segs[-1][1] * S)
    if last_y < n:
        layer.paste(segs[-1][3], (0, last_y, n, n))
    layer = layer.rotate(angle, resample=Image.BICUBIC)
    ox, oy = (n - w) // 2, (n - h) // 2
    return layer.crop((ox, oy, ox + w, oy + h))


def _bg_silver(w, h, hz, rng):
    segs = [
        (-420, -250, (226, 228, 232), (210, 213, 219)),
        (-250, -176, (210, 213, 219), (250, 251, 252)),
        (-176, -118, (250, 251, 252), (230, 233, 237)),
        (-118, -108, (108, 112, 120), (150, 154, 162)),
        (-108, -100, (244, 245, 247), (244, 245, 247)),
        (-100, -42, (255, 255, 255), (206, 210, 217)),
        (-42, -35, (100, 104, 112), (140, 144, 152)),
        (-35, 12, (226, 229, 234), (184, 188, 196)),
        (12, 18, (250, 251, 252), (250, 251, 252)),
        (18, 92, (196, 200, 207), (160, 164, 173)),
        (92, 98, (238, 240, 243), (238, 240, 243)),
        (98, 210, (188, 192, 200), (226, 228, 233)),
        (210, 430, (226, 228, 233), (240, 241, 244)),
    ]
    img = _beams(w, h, 34, segs)
    lower = _vgrad(w, h, [(0, (244, 245, 248)), (1, (194, 198, 206))])
    lower = Image.blend(lower, img, 0.26)
    img.paste(lower.crop((0, hz, w, h)), (0, hz))

    d = ImageDraw.Draw(img, "RGBA")
    # soft light just under the horizon
    glow = ImageOps.invert(Image.linear_gradient("L")).resize((w, 46 * S), Image.BILINEAR).point(lambda v: v * 120 // 255)
    img.paste((255, 255, 255), (0, hz), glow)
    d.rectangle((0, hz - S, w, hz + S), fill=(255, 255, 255, 230))
    d.rectangle((0, hz - 3 * S, w, hz - S), fill=(120, 124, 132, 40))
    # faint triangle pattern, like the template
    step = 25
    row, y = 0, 410
    while y < 560:
        x = step / 2 if row % 2 else 0
        while x < W:
            if rng.random() < 0.38:
                cx, cy, s = x + rng.uniform(-4, 4), y + rng.uniform(-4, 4), rng.uniform(3.2, 5)
                tri = [((cx - s) * S, (cy - s * .7) * S), ((cx + s) * S, (cy - s * .7) * S), (cx * S, (cy + s) * S)]
                d.polygon(tri, fill=(255, 255, 255, 170) if rng.random() < .6 else (110, 114, 122, 40))
            x += step
        y += step * .78
        row += 1
    return img


def _bg_gold(w, h, hz, rng):
    img = _vgrad(w, h, [(0, (204, 160, 60)), (hz / h, (238, 202, 108)), (1, (206, 166, 66))])
    glow = Image.new("L", (w, h), 0)
    ImageDraw.Draw(glow).ellipse((140 * S, -30 * S, 520 * S, 290 * S), fill=130)
    img.paste((255, 242, 182), (0, 0), glow.filter(ImageFilter.GaussianBlur(46 * S)))

    d = ImageDraw.Draw(img, "RGBA")
    fx, fy, R = -50 * S, hz - 6 * S, 3 * w
    N = 110
    angs = [math.radians(112 * (k / N) ** 1.75) for k in range(N + 1)]
    for k in range(N):
        a0, a1 = angs[k], angs[k + 1]
        lum = 0.5 + 0.5 * math.sin((k + .5) / N * math.pi * 1.25 + .3)
        fill = (255, 238, 168, int(26 + 70 * lum)) if k % 2 else (112, 78, 8, int(10 + 34 * (1 - lum)))
        d.polygon([(fx, fy), (fx + R * math.cos(a0), fy - R * math.sin(a0)),
                   (fx + R * math.cos(a1), fy - R * math.sin(a1))], fill=fill)
        if k % 3 == 0:
            d.line([(fx, fy), (fx + R * math.cos(a0), fy - R * math.sin(a0))], fill=(255, 247, 205, 120), width=max(1, S // 2))

    # flat lower plane with soft sweeps
    low = _vgrad(w, h, [(0, (226, 188, 86)), (1, (208, 168, 66))])
    ld = ImageDraw.Draw(low, "RGBA")
    for _ in range(7):
        x, wd = rng.uniform(-80, 420), rng.uniform(40, 120)
        col = (255, 244, 190, 38) if rng.random() < .6 else (130, 92, 14, 26)
        ld.polygon([(x * S, hz), ((x + wd) * S, hz), ((x + wd - 190) * S, h), ((x - 190) * S, h)], fill=col)
    low = low.filter(ImageFilter.GaussianBlur(5 * S))
    img.paste(low.crop((0, hz, w, h)), (0, hz))

    glow2 = ImageOps.invert(Image.linear_gradient("L")).resize((w, 40 * S), Image.BILINEAR).point(lambda v: v * 110 // 255)
    img.paste((255, 246, 200), (0, hz), glow2)
    d = ImageDraw.Draw(img, "RGBA")
    d.rectangle((0, hz - S, w, hz + S), fill=(255, 246, 200, 240))
    d.rectangle((0, hz + S, w, hz + 2 * S), fill=(140, 100, 20, 70))
    return img


def _ball(img, hz, cx, cy, r, rng):
    w, h = img.size
    layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    d.ellipse(((cx - r) * S, (cy - r) * S, (cx + r) * S, (cy + r) * S), fill=(236, 242, 255, 255))
    for yy in range(int(cy - r), int(cy + r), 5):          # halftone shading, darker bottom-left
        for xx in range(int(cx - r), int(cx + r), 5):
            if (xx - cx) ** 2 + (yy - cy) ** 2 > r * r:
                continue
            shade = min(1.0, max(0.0, ((cx - xx) * .6 + (yy - cy) * .8) / r * .55 + .38))
            rad = 2.3 * shade
            if rad > .45:
                d.ellipse(((xx - rad) * S, (yy - rad) * S, (xx + rad) * S, (yy + rad) * S), fill=(14, 34, 128, 255))
    seams = [
        _quad((cx - r, cy - 36), (cx - 20, cy - r - 10), (cx + r, cy - 50), 24),
        _quad((cx - r, cy + 40), (cx + 10, cy - 50), (cx + r, cy + 34), 24),
        _quad((cx - 26, cy - r), (cx + 46, cy), (cx - 34, cy + r), 24),
    ]
    for pts in seams:
        d.line([(x * S, y * S) for x, y in pts], fill=(12, 28, 112, 255), width=int(10 * S), joint="curve")
    cm = Image.new("L", (w, h), 0)
    ImageDraw.Draw(cm).ellipse(((cx - r) * S, (cy - r) * S, (cx + r) * S, (cy + r) * S), fill=255)
    alpha = ImageChops.multiply(layer.getchannel("A"), cm)
    ImageDraw.Draw(alpha).rectangle((0, hz, w, h), fill=0)
    img.paste(layer.convert("RGB"), (0, 0), alpha)


def _bg_blue(w, h, hz, rng):
    img = _vgrad(w, h, [(0, (32, 68, 228)), (hz / h, (14, 34, 158)), (hz / h + 0.0001, (12, 30, 138)), (1, (3, 8, 58))])
    d = ImageDraw.Draw(img, "RGBA")
    # halftone dots
    step, top = 7, 10
    for yy in range(top, int(hz / S), step):
        k = 1 - yy / (hz / S)
        for xx in range(10, W, step):
            x = xx + (step / 2 if (yy // step) % 2 else 0)
            r = .4 + 2.1 * k * (.65 + .35 * math.sin(x / 38))
            d.ellipse(((x - r) * S, (yy - r) * S, (x + r) * S, (yy + r) * S), fill=(124, 164, 255, 100))
    # grunge splatter
    for _ in range(34):
        x, y = rng.uniform(20, 420), rng.uniform(20, hz / S)
        for _ in range(rng.randint(5, 14)):
            rr, dx, dy = rng.choice([1, 1.5, 2, 3, 4.5]), rng.gauss(0, 15), rng.gauss(0, 15)
            d.ellipse(((x + dx - rr) * S, (y + dy - rr) * S, (x + dx + rr) * S, (y + dy + rr) * S),
                      fill=(5, 14, 82, rng.randint(70, 150)))
    for _ in range(170):
        x, y = rng.uniform(20, 420), rng.uniform(20, hz / S)
        d.ellipse(((x - .8) * S, (y - .8) * S, (x + .8) * S, (y + .8) * S), fill=(150, 185, 255, 110))
    _ball(img, hz, 352, 226, 106, rng)
    # darker panel behind the left column, fade into the horizon
    panel = Image.new("L", (w, h), 0)
    ImageDraw.Draw(panel).rectangle((50 * S, 30 * S, 152 * S, hz), fill=80)
    img.paste((3, 8, 60), (0, 0), panel.filter(ImageFilter.GaussianBlur(10 * S)))
    fade = Image.linear_gradient("L").resize((w, 90 * S), Image.BILINEAR).point(lambda v: v * 150 // 255)
    img.paste((6, 16, 96), (0, hz - 90 * S), fade)
    # lower panel
    low = _vgrad(w, h, [(0, (14, 34, 150)), (1, (3, 8, 58))])
    img.paste(low.crop((0, hz, w, h)), (0, hz))
    d = ImageDraw.Draw(img, "RGBA")
    d.rectangle((0, hz, w, hz + 7 * S), fill=(70, 110, 255, 60))
    d.rectangle((0, hz - S, w, hz + S), fill=(130, 170, 255, 150))
    return img


_BACKGROUNDS = {"silver": _bg_silver, "gold": _bg_gold, "blue": _bg_blue}


# ───────────── drawing helpers ─────────────
def _text(d, x, y, txt, size, fill, shadow=None, anchor="mm"):
    f = _font(size * S)
    if shadow:
        col, dy = shadow
        d.text((x * S, (y + dy) * S), txt, font=f, fill=col, anchor=anchor)
    d.text((x * S, y * S), txt, font=f, fill=tuple(fill) + (255,), anchor=anchor)


def _hline(d, x0, x1, y, color, alpha=210, width=1.6):
    d.line((x0 * S, y * S, x1 * S, y * S), fill=tuple(color) + (alpha,), width=max(1, int(width * S)))


def render_card(name, club, ovr, avatar_bytes=None, subtitle="", stats=None, motm=False, league="APL"):
    """Return a PNG BytesIO. stats = up to 3 (label, value) pairs."""
    key = theme_key(ovr)
    th = THEMES[key]
    w, h = W * S, H * S
    hz = int(th["horizon"] * S)
    text, accent, shadow = th["text"], th["accent"], th["shadow"]

    pts = [(x * S, y * S) for x, y in _shield(th["shape"])]
    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).polygon(pts, fill=255)

    img = _BACKGROUNDS[key](w, h, hz, random.Random(7))   # fixed seed: same texture every time

    # border bands
    for d0, d1, colour in th["bands"]:
        band = _stroke(pts, 2 * d1 * S, (w, h))
        if d0:
            band = ImageChops.subtract(band, _stroke(pts, 2 * d0 * S, (w, h)))
        img.paste(colour, (0, 0), ImageChops.multiply(band, mask))

    # avatar
    cx, cy, r = 268, 196, 98
    D = int(2 * r * S)
    box = (int((cx - r) * S), int((cy - r) * S))
    sh = Image.new("L", (w, h), 0)
    ImageDraw.Draw(sh).ellipse((box[0], box[1] + 10 * S, box[0] + D, box[1] + D + 10 * S), fill=150)
    img.paste((0, 0, 0), (0, 0), sh.filter(ImageFilter.GaussianBlur(10 * S)))
    av = None
    if avatar_bytes:
        try:
            av = ImageOps.fit(Image.open(io.BytesIO(avatar_bytes)).convert("RGB"), (D, D), Image.LANCZOS)
        except Exception:
            av = None
    if av is None:
        av = Image.new("RGB", (D, D), accent)
        ImageDraw.Draw(av).text((D // 2, D // 2), clean_name(name)[:1].upper(), font=_font(90 * S),
                                fill=th["ring_in"], anchor="mm")
    circle = Image.new("L", (D, D), 0)
    ImageDraw.Draw(circle).ellipse((0, 0, D - 1, D - 1), fill=255)
    img.paste(av, box, circle)

    d = ImageDraw.Draw(img, "RGBA")
    d.ellipse((box[0], box[1], box[0] + D, box[1] + D), outline=th["ring"], width=5 * S)
    d.ellipse((box[0] + 5 * S, box[1] + 5 * S, box[0] + D - 5 * S, box[1] + D - 5 * S), outline=th["ring_in"], width=2 * S)

    # left column: rating, OVR, club code between two lines
    lx = 104
    _text(d, lx, 124, str(ovr), 66, text, shadow)
    _text(d, lx, 164, "OVR", 15, accent)
    _hline(d, lx - 38, lx + 38, 181, text)
    code = clean_name(club, "").upper()[:6]
    _text(d, lx, 207, code, _fit(code, 78, 27), text, shadow)
    _hline(d, lx - 38, lx + 38, 233, text)

    # name + line
    nm = clean_name(name).upper()
    _text(d, W / 2, 347, nm, _fit(nm, 330, 42), text, shadow)
    _hline(d, 70, W - 70, 372, text)

    # subtitle / MOTM pill
    label = "MAN OF THE MATCH" if motm else subtitle
    if label:
        f = _font(15 * S)
        tw = d.textlength(label, font=f)
        if motm:
            pad = 16 * S
            d.rounded_rectangle((W / 2 * S - tw / 2 - pad, 382 * S, W / 2 * S + tw / 2 + pad, 408 * S),
                                radius=13 * S, fill=accent + (255,))
            d.text((W / 2 * S, 395 * S), label, font=f, fill=th["pill_text"] + (255,), anchor="mm")
        else:
            _text(d, W / 2, 395, label, 15, accent)

    # stats row
    stats = (stats or [])[:3]
    if stats:
        col_w = 108
        sy = 442 if label else 426
        left = W / 2 - col_w * len(stats) / 2
        for n, (lab, val) in enumerate(stats):
            x = left + col_w * n + col_w / 2
            _text(d, x, sy, str(val), 32, text, shadow)
            _text(d, x, sy + 27, lab.upper(), 12, accent)
            if n:
                d.line(((left + col_w * n) * S, (sy - 22) * S, (left + col_w * n) * S, (sy + 38) * S),
                       fill=tuple(text) + (110,), width=S)

    # league name at the bottom
    _hline(d, W / 2 - 34, W / 2 + 34, 528, text, 170, 1.4)
    lg = clean_name(league, "").upper()
    _text(d, W / 2, 556, lg, _fit(lg, 150, 22), text, shadow)

    out = img.convert("RGBA")
    out.putalpha(mask)
    out = out.resize((int(W * OUT), int(H * OUT)), Image.LANCZOS)
    buf = io.BytesIO()
    out.save(buf, "PNG")
    buf.seek(0)
    return buf
