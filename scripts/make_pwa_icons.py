"""Generate PWA / home-screen icons from the Acoustic Prism emblem used in index.html.

Run:  .venv\\Scripts\\python.exe scripts\\make_pwa_icons.py
Outputs PNGs into static/icons/.
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

OUT = Path(__file__).resolve().parent.parent / "static" / "icons"
OUT.mkdir(parents=True, exist_ok=True)

SS = 4  # supersampling factor for smooth edges


def cubic(p0, p1, p2, p3, n=24):
    pts = []
    for i in range(1, n + 1):
        t = i / n
        u = 1 - t
        x = u**3 * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t**3 * p3[0]
        y = u**3 * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t**3 * p3[1]
        pts.append((x, y))
    return pts


def left_page():
    """Left book half, exact path from the in-app 32x32 emblem."""
    pts = [(4.5, 9.5)]
    pts += cubic((4.5, 9.5), (4.5, 7.2), (6.4, 5.3), (8.7, 5.3))
    pts.append((14.5, 5.3))
    pts += cubic((14.5, 5.3), (15.3, 5.3), (16, 6), (16, 6.8))
    pts.append((16, 25.6))
    pts += cubic((16, 25.6), (16, 25.6), (12.6, 23.4), (8.8, 23.4))
    pts.append((6.3, 23.4))
    pts += cubic((6.3, 23.4), (5.3, 23.4), (4.5, 22.6), (4.5, 21.6))
    pts.append((4.5, 9.5))
    return pts


def mirror(pts):
    return [(32 - x, y) for x, y in pts]


def lerp(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def gradient(size, c0, c1, c2=None, diagonal=True):
    img = Image.new("RGB", (size, size))
    px = img.load()
    for y in range(size):
        for x in range(size):
            t = ((x + y) / (2 * (size - 1))) if diagonal else (y / (size - 1))
            if c2 is None:
                px[x, y] = lerp(c0, c1, t)
            elif t < 0.52:
                px[x, y] = lerp(c0, c1, t / 0.52)
            else:
                px[x, y] = lerp(c1, c2, (t - 0.52) / 0.48)
    return img


TEAL, SKY, INDIGO = (46, 230, 197), (56, 189, 248), (129, 140, 248)
GOLD, ORANGE = (245, 196, 81), (251, 146, 60)


def render(size: int, *, maskable: bool, rounded: bool) -> Image.Image:
    big = size * SS
    # --- background
    bg = gradient(big, (22, 30, 49), (10, 14, 24), diagonal=True).convert("RGBA")
    canvas = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    mask = Image.new("L", (big, big), 0)
    md = ImageDraw.Draw(mask)
    if maskable or not rounded:
        md.rectangle([0, 0, big, big], fill=255)
    else:
        md.rounded_rectangle([0, 0, big - 1, big - 1], radius=int(big * 0.22), fill=255)
    canvas.paste(bg, (0, 0), mask)

    # soft teal crown wash
    glow = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse([big * 0.05, -big * 0.40, big * 0.95, big * 0.40], fill=(46, 230, 197, 70))
    glow = glow.filter(ImageFilter.GaussianBlur(radius=big * 0.09))
    canvas = Image.alpha_composite(canvas, Image.composite(glow, Image.new("RGBA", (big, big), (0, 0, 0, 0)), mask))

    # --- emblem (scaled to fit inside the maskable safe zone when needed)
    scale_frac = 0.54 if maskable else 0.66
    emblem_px = int(big * scale_frac)
    k = emblem_px / 32.0
    ox = (big - emblem_px) / 2
    oy = (big - emblem_px) / 2 + big * 0.01

    def to_px(pts):
        return [(ox + x * k, oy + y * k) for x, y in pts]

    lp = left_page()
    rp = mirror(lp)

    def fill_poly(pts, grad_img, alpha, stroke_w):
        # translucent fill
        layer = Image.new("L", (big, big), 0)
        ImageDraw.Draw(layer).polygon(to_px(pts), fill=int(255 * alpha))
        nonlocal canvas
        canvas.paste(grad_img.convert("RGBA"), (0, 0), layer)
        # gradient stroke
        stroke = Image.new("L", (big, big), 0)
        sd = ImageDraw.Draw(stroke)
        px_pts = to_px(pts)
        sd.line(px_pts + [px_pts[0]], fill=255, width=max(2, int(stroke_w * k)), joint="curve")
        canvas.paste(grad_img.convert("RGBA"), (0, 0), stroke)

    teal_grad = gradient(big, TEAL, SKY, INDIGO)
    gold_grad = gradient(big, GOLD, ORANGE)
    fill_poly(lp, teal_grad, 0.30, 1.9)
    fill_poly(rp, gold_grad, 0.22, 1.9)

    # spine (semi-transparent white, blended rather than overwritten)
    spine = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    ImageDraw.Draw(spine).line(
        [to_px([(16, 3.5)])[0], to_px([(16, 27.5)])[0]],
        fill=(255, 255, 255, 120),
        width=max(2, int(1.4 * k)),
    )
    canvas = Image.alpha_composite(canvas, spine)
    d = ImageDraw.Draw(canvas)
    # text ticks
    for (x, y0, y1) in ((10.2, 12.4, 17.0), (21.8, 11.4, 18.0)):
        a, b = to_px([(x, y0)])[0], to_px([(x, y1)])[0]
        tick = Image.new("L", (big, big), 0)
        ImageDraw.Draw(tick).line([a, b], fill=255, width=max(2, int(2 * k)))
        canvas.paste(teal_grad.convert("RGBA"), (0, 0), tick)
    # top dot
    cx, cy = to_px([(16, 5)])[0]
    r = 1.7 * k
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(*TEAL, 255))

    return canvas.resize((size, size), Image.LANCZOS)


def main() -> None:
    targets = [
        ("icon-192.png", 192, False, True),
        ("icon-512.png", 512, False, True),
        ("icon-maskable-192.png", 192, True, False),
        ("icon-maskable-512.png", 512, True, False),
        ("apple-touch-icon.png", 180, False, False),  # iOS rounds the corners itself
        ("favicon-32.png", 32, False, True),
    ]
    for name, size, maskable, rounded in targets:
        img = render(size, maskable=maskable, rounded=rounded)
        if name == "apple-touch-icon.png":
            img = img.convert("RGB")  # iOS dislikes alpha in touch icons
        img.save(OUT / name, optimize=True)
        print("wrote", OUT / name)


if __name__ == "__main__":
    main()
