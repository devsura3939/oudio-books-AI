"""Generate crisp, studio-grade PWA / phone home-screen icons for EngBot.

Uses high-resolution supersampling + OpenCV anti-aliased polylines/ellipses (LINE_AA)
so every curve and stroke is razor-sharp with zero miter/notch artifacts.

Run:  .venv\\Scripts\\python.exe scripts\\make_pwa_icons.py
Outputs PNGs into static/icons/.
"""
from __future__ import annotations

from pathlib import Path
import numpy as np
import cv2
from PIL import Image, ImageDraw, ImageFilter

OUT = Path(__file__).resolve().parent.parent / "static" / "icons"
OUT.mkdir(parents=True, exist_ok=True)


def cubic(p0, p1, p2, p3, n=48):
    pts = []
    for i in range(1, n + 1):
        t = i / n
        u = 1.0 - t
        x = u**3 * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t**3 * p3[0]
        y = u**3 * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t**3 * p3[1]
        pts.append((x, y))
    return pts


def left_page():
    """Left book half matching the in-app Acoustic Prism 32x32 emblem."""
    pts = [(4.2, 9.6)]
    pts += cubic((4.2, 9.6), (4.2, 7.0), (6.3, 5.2), (8.9, 5.2))
    pts.append((14.3, 5.2))
    pts += cubic((14.3, 5.2), (15.3, 5.2), (16.0, 6.0), (16.0, 7.0))
    pts.append((16.0, 25.4))
    pts += cubic((16.0, 25.4), (14.4, 24.1), (12.2, 23.4), (8.9, 23.4))
    pts.append((6.2, 23.4))
    pts += cubic((6.2, 23.4), (4.2, 23.4), (4.2, 22.0), (4.2, 20.8))
    return pts


def mirror(pts):
    return [(32.0 - x, y) for x, y in pts]


def make_gradient_rgb(size: int, c0, c1, c2=None) -> np.ndarray:
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32)
    t = (xx + yy) / (2.0 * max(1, size - 1))
    a = np.array(c0, dtype=np.float32)
    b = np.array(c1, dtype=np.float32)
    if c2 is None:
        rgb = a * (1.0 - t[..., None]) + b * t[..., None]
    else:
        c = np.array(c2, dtype=np.float32)
        t1 = np.clip(t / 0.52, 0.0, 1.0)[..., None]
        t2 = np.clip((t - 0.52) / 0.48, 0.0, 1.0)[..., None]
        rgb = np.where(t[..., None] < 0.52, a * (1.0 - t1) + b * t1, b * (1.0 - t2) + c * t2)
    return np.clip(rgb, 0, 255).astype(np.uint8)


def alpha_blend_mask(canvas: np.ndarray, color_rgb: np.ndarray, mask_u8: np.ndarray, opacity: float = 1.0) -> np.ndarray:
    a = (mask_u8.astype(np.float32) / 255.0) * opacity
    a3 = a[..., None]
    out_rgb = canvas[..., :3].astype(np.float32) * (1.0 - a3) + color_rgb.astype(np.float32) * a3
    out_a = np.clip(canvas[..., 3].astype(np.float32) + a * (255.0 - canvas[..., 3].astype(np.float32)), 0, 255)
    res = np.empty_like(canvas)
    res[..., :3] = np.clip(out_rgb, 0, 255).astype(np.uint8)
    res[..., 3] = out_a.astype(np.uint8)
    return res


def draw_aa_pill(mask: np.ndarray, x: float, y0: float, y1: float, thickness: int) -> None:
    cv2.line(mask, (int(round(x)), int(round(y0))), (int(round(x)), int(round(y1))), 255, thickness, cv2.LINE_AA)


def render(size: int, *, maskable: bool, rounded: bool) -> Image.Image:
    big = max(1024, size * 4)

    # Rich deep-space gradient backdrop
    bg_rgb = make_gradient_rgb(big, (22, 33, 58), (11, 16, 30), (6, 9, 18))
    canvas = np.zeros((big, big, 4), dtype=np.uint8)
    canvas[..., :3] = bg_rgb
    canvas[..., 3] = 255

    # Soft luminous ambient aurora washes (teal crown + warm gold base)
    yy, xx = np.mgrid[0:big, 0:big].astype(np.float32) / big
    teal_glow = np.exp(-(((xx - 0.36) / 0.45) ** 2 + ((yy - 0.14) / 0.36) ** 2))
    gold_glow = np.exp(-(((xx - 0.72) / 0.48) ** 2 + ((yy - 0.84) / 0.40) ** 2))
    canvas = alpha_blend_mask(
        canvas,
        np.full((big, big, 3), (46, 230, 197), dtype=np.uint8),
        np.clip(teal_glow * 255, 0, 255).astype(np.uint8),
        opacity=0.22,
    )
    canvas = alpha_blend_mask(
        canvas,
        np.full((big, big, 3), (245, 196, 81), dtype=np.uint8),
        np.clip(gold_glow * 255, 0, 255).astype(np.uint8),
        opacity=0.14,
    )

    # Subtle inner glass rim for polished app-icon depth (skip on maskable so Android masks cleanly)
    if not maskable:
        rim = Image.new("L", (big, big), 0)
        rd = ImageDraw.Draw(rim)
        pad = int(big * 0.025)
        rad = int(big * 0.20) if rounded else int(big * 0.14)
        rd.rounded_rectangle([pad, pad, big - pad, big - pad], radius=rad, outline=255, width=max(3, big // 160))
        canvas = alpha_blend_mask(canvas, np.full((big, big, 3), (255, 255, 255), dtype=np.uint8), np.array(rim), opacity=0.14)

    # Acoustic Prism Emblem — sized cleanly inside Android's 64% adaptive-icon safe circle
    scale_frac = 0.56 if maskable else 0.70
    emblem_px = big * scale_frac
    k = emblem_px / 32.0
    ox = (big - emblem_px) / 2.0
    oy = (big - emblem_px) / 2.0 + big * 0.012

    def to_cv(pts):
        return np.array([[int(round(ox + x * k)), int(round(oy + y * k))] for x, y in pts], dtype=np.int32)

    lp = to_cv(left_page())
    rp = to_cv(mirror(left_page()))

    teal_grad = make_gradient_rgb(big, (46, 230, 197), (56, 189, 248), (129, 140, 248))
    gold_grad = make_gradient_rgb(big, (250, 204, 85), (251, 146, 60))

    # Soft shadow behind emblem for crisp pop on light & dark phone wallpapers
    shadow_mask = np.zeros((big, big), dtype=np.uint8)
    cv2.fillPoly(shadow_mask, [lp + [0, int(0.9 * k)], rp + [0, int(0.9 * k)]], 255, cv2.LINE_AA)
    shadow_blur = np.array(Image.fromarray(shadow_mask).filter(ImageFilter.GaussianBlur(radius=big * 0.028)))
    canvas = alpha_blend_mask(canvas, np.zeros((big, big, 3), dtype=np.uint8), shadow_blur, opacity=0.45)

    # Translucent glowing book pages
    stroke_w = max(6, int(round(1.95 * k)))
    for poly, grad, fill_alpha in ((lp, teal_grad, 0.26), (rp, gold_grad, 0.22)):
        fill_m = np.zeros((big, big), dtype=np.uint8)
        cv2.fillPoly(fill_m, [poly], 255, cv2.LINE_AA)
        canvas = alpha_blend_mask(canvas, grad, fill_m, opacity=fill_alpha)

        stroke_m = np.zeros((big, big), dtype=np.uint8)
        cv2.polylines(stroke_m, [poly], isClosed=True, color=255, thickness=stroke_w, lineType=cv2.LINE_AA)
        canvas = alpha_blend_mask(canvas, grad, stroke_m, opacity=0.98)

    # Glowing audio waveform bars inside the open pages (unmistakably "Audiobook" at a glance)
    bar_w = max(5, int(round(1.55 * k)))
    left_bars = np.zeros((big, big), dtype=np.uint8)
    draw_aa_pill(left_bars, ox + 8.0 * k, oy + 13.6 * k, oy + 16.4 * k, bar_w)
    draw_aa_pill(left_bars, ox + 10.7 * k, oy + 11.4 * k, oy + 18.6 * k, bar_w)
    draw_aa_pill(left_bars, ox + 13.3 * k, oy + 13.2 * k, oy + 16.8 * k, bar_w)
    canvas = alpha_blend_mask(canvas, teal_grad, left_bars, opacity=0.95)

    right_bars = np.zeros((big, big), dtype=np.uint8)
    draw_aa_pill(right_bars, ox + 18.7 * k, oy + 12.8 * k, oy + 17.2 * k, bar_w)
    draw_aa_pill(right_bars, ox + 21.3 * k, oy + 10.9 * k, oy + 19.1 * k, bar_w)
    draw_aa_pill(right_bars, ox + 24.0 * k, oy + 13.4 * k, oy + 16.6 * k, bar_w)
    canvas = alpha_blend_mask(canvas, gold_grad, right_bars, opacity=0.95)

    # Center luminous book spine
    spine_m = np.zeros((big, big), dtype=np.uint8)
    draw_aa_pill(spine_m, ox + 16.0 * k, oy + 4.8 * k, oy + 26.8 * k, max(4, int(round(1.25 * k))))
    canvas = alpha_blend_mask(canvas, np.full((big, big, 3), (240, 248, 255), dtype=np.uint8), spine_m, opacity=0.68)

    # Crown Acoustic Prism jewel dot with soft halo
    dot_x, dot_y = int(round(ox + 16.0 * k)), int(round(oy + 5.0 * k))
    halo_m = np.zeros((big, big), dtype=np.uint8)
    cv2.circle(halo_m, (dot_x, dot_y), int(round(3.6 * k)), 255, -1, cv2.LINE_AA)
    halo_blur = np.array(Image.fromarray(halo_m).filter(ImageFilter.GaussianBlur(radius=1.6 * k)))
    canvas = alpha_blend_mask(canvas, np.full((big, big, 3), (46, 230, 197), dtype=np.uint8), halo_blur, opacity=0.55)

    dot_m = np.zeros((big, big), dtype=np.uint8)
    cv2.circle(dot_m, (dot_x, dot_y), int(round(1.85 * k)), 255, -1, cv2.LINE_AA)
    canvas = alpha_blend_mask(canvas, np.full((big, big, 3), (74, 245, 212), dtype=np.uint8), dot_m, opacity=1.0)

    img = Image.fromarray(canvas, mode="RGBA")

    # Apply smooth rounded corners ONLY for non-maskable browser favicon / preview card icons
    if rounded and not maskable:
        clip = Image.new("L", (big, big), 0)
        ImageDraw.Draw(clip).rounded_rectangle([0, 0, big - 1, big - 1], radius=int(big * 0.22), fill=255)
        out = Image.new("RGBA", (big, big), (0, 0, 0, 0))
        out.paste(img, (0, 0), clip)
        img = out

    return img.resize((size, size), Image.LANCZOS)


def main() -> None:
    targets = [
        ("icon-192.png", 192, False, True),
        ("icon-512.png", 512, False, True),
        ("icon-maskable-192.png", 192, True, False),
        ("icon-maskable-512.png", 512, True, False),
        ("apple-touch-icon.png", 180, False, False),  # Opaque RGB; iOS applies its own squircle mask
        ("favicon-32.png", 32, False, True),
    ]
    for name, size, maskable, rounded in targets:
        img = render(size, maskable=maskable, rounded=rounded)
        if name in ("apple-touch-icon.png", "icon-maskable-192.png", "icon-maskable-512.png"):
            img = img.convert("RGB")
        img.save(OUT / name, optimize=True)
        print("wrote", OUT / name)


if __name__ == "__main__":
    main()
