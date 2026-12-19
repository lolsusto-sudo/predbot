"""Player card images (FIFA-style) drawn with Pillow. No image assets needed."""
import io
import unicodedata

from PIL import Image, ImageDraw, ImageFont

W, H = 440, 620
SS = 2  # supersampling factor for smooth edges

_BOLD_FONTS = (
    "DejaVuSans-Bold.ttf", "arialbd.ttf", "Arial Bold.ttf", "Arial-BoldMT.ttf",
    "LiberationSans-Bold.ttf", "NotoSans-Bold.ttf", "Roboto-Bold.ttf", "segoeuib.ttf", "calibrib.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/Library/Fonts/Arial Bold.ttf", "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
)

# (gradient top, gradient bottom, accent, text)
THEMES = {
    "icon": ((14, 40, 90), (6, 16, 40), (90, 220, 255), (235, 250, 255)),   # 90+
    "gold": ((120, 92, 24), (48, 34, 8), (240, 200, 90), (255, 244, 214)),  # 80-89
    "silver": ((86, 92, 104), (30, 33, 40), (200, 208, 222), (240, 243, 248)),  # <80
}


def theme_for(ovr):
    return THEMES["icon" if ovr >= 90 else "gold" if ovr >= 80 else "silver"]


def _font(size):
    for name in _BOLD_FONTS:
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # very old Pillow
        return ImageFont.load_default()


def clean_name(name, fallback="PLAYER"):
    """Drop emoji / symbols the card font can't draw."""
    out = "".join(
        ch for ch in (name or "")
        if ord(ch) < 0x10000 and unicodedata.category(ch)[0] in "LNPZ" and ch.isprintable()
    )
    out = " ".join(out.split())
    return out or fallback


def _fit(draw, text, max_w, start, min_size=14):
    """Largest font size (<= start) at which text fits max_w."""
    size = start
    while size > min_size:
        if draw.textlength(text, font=_font(size)) <= max_w:
            return size
        size -= 2
    return min_size


def _shield(scale, inset=0.0):
    pts = [(70, 18), (W - 70, 18), (W - 16, 72), (W - 16, H - 150), (W // 2, H - 14), (16, H - 150), (16, 72)]
    if inset:
        cx, cy = W / 2, H / 2
        pts = [(cx + (x - cx) * (1 - inset), cy + (y - cy) * (1 - inset)) for x, y in pts]
    return [(x * scale, y * scale) for x, y in pts]


def _gradient(size, top, bottom):
    w, h = size
    img = Image.new("RGB", size)
    px = ImageDraw.Draw(img)
    for y in range(h):
        t = y / max(h - 1, 1)
        px.line([(0, y), (w, y)], fill=tuple(int(top[k] + (bottom[k] - top[k]) * t) for k in range(3)))
    return img


def render_card(name, club, ovr, avatar_bytes=None, subtitle="", stats=None, motm=False, league="APL"):
    """Return a PNG BytesIO. stats = up to 3 (label, value) pairs."""
    top, bottom, accent, text = theme_for(ovr)
    big = Image.new("RGBA", (W * SS, H * SS), (0, 0, 0, 0))

    mask = Image.new("L", big.size, 0)
    ImageDraw.Draw(mask).polygon(_shield(SS), fill=255)
    big.paste(_gradient(big.size, top, bottom), (0, 0), mask)

    d = ImageDraw.Draw(big)
    d.polygon(_shield(SS), outline=accent + (255,), width=6 * SS)
    d.polygon(_shield(SS, inset=0.04), outline=accent + (110,), width=2 * SS)

    # avatar
    cx, cy, r = W // 2 + 28, 240, 92
    box = (int((cx - r) * SS), int((cy - r) * SS), int((cx + r) * SS), int((cy + r) * SS))
    av = None
    if avatar_bytes:
        try:
            av = Image.open(io.BytesIO(avatar_bytes)).convert("RGBA").resize((box[2] - box[0],) * 2, Image.LANCZOS)
        except Exception:
            av = None
    if av is None:
        av = Image.new("RGBA", (box[2] - box[0],) * 2, accent + (255,))
        ImageDraw.Draw(av).text((av.width // 2, av.height // 2), clean_name(name)[:1].upper(),
                                font=_font(90 * SS), fill=top, anchor="mm")
    circle = Image.new("L", av.size, 0)
    ImageDraw.Draw(circle).ellipse((0, 0) + av.size, fill=255)
    big.paste(av, box[:2], circle)
    d.ellipse(box, outline=accent + (255,), width=5 * SS)

    # rating + club, top-left
    d.text((50 * SS, 80 * SS), str(ovr), font=_font(70 * SS), fill=accent + (255,), anchor="lm")
    d.text((52 * SS, 134 * SS), clean_name(club, "")[:6].upper(), font=_font(26 * SS), fill=text + (255,), anchor="lm")
    d.text((52 * SS, 160 * SS), "OVR", font=_font(18 * SS), fill=accent + (200,), anchor="lm")

    # name
    draw1 = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    nm = clean_name(name).upper()
    d.text((W // 2 * SS, 372 * SS), nm, font=_font(_fit(draw1, nm, 300, 36) * SS), fill=text + (255,), anchor="mm")

    # subtitle / MOTM pill
    label = "MAN OF THE MATCH" if motm else subtitle
    if label:
        lf = _font(18 * SS)
        tw = d.textlength(label, font=lf)
        if motm:
            pad = 16 * SS
            d.rounded_rectangle((W // 2 * SS - tw / 2 - pad, 400 * SS, W // 2 * SS + tw / 2 + pad, 432 * SS),
                                radius=16 * SS, fill=accent + (255,))
            d.text((W // 2 * SS, 416 * SS), label, font=lf, fill=top, anchor="mm")
        else:
            d.text((W // 2 * SS, 416 * SS), label, font=lf, fill=accent + (230,), anchor="mm")

    # stats row
    stats = (stats or [])[:3]
    if stats:
        col_w = 100
        start = W // 2 - col_w * len(stats) // 2 + col_w // 2
        for n, (lab, val) in enumerate(stats):
            x = (start + n * col_w) * SS
            d.text((x, 458 * SS), str(val), font=_font(30 * SS), fill=text + (255,), anchor="mm")
            d.text((x, 484 * SS), lab.upper(), font=_font(13 * SS), fill=accent + (220,), anchor="mm")

    d.text((W // 2 * SS, (H - 66) * SS), league.upper(), font=_font(22 * SS), fill=accent + (255,), anchor="mm")

    img = big.resize((W, H), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    buf.seek(0)
    return buf
