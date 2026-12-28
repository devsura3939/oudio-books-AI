# -*- coding: utf-8 -*-
"""
High-precision book page & camera image enhancement pipeline for OCR.
Provides:
- EXIF auto-orientation & smart resolution capping (max 2200px long edge) right at decode
- 2-page open-book spread gutter detection & safe splitting (with single-column guard)
- Adaptive local contrast / Sauvola-inspired spine shadow recovery (thin-stroke safe for Georgian)
- Page quality telemetry (sharpness, brightness, contrast, blur warning, skew, blank detection)
- Laplacian edge sharpness scoring + exposure-aware burst frame selection
- Fast projection-profile auto-deskew (corrects ±6° handheld camera tilt)
"""
import io
from typing import Any, Dict, List, Optional, Tuple, Union
import numpy as np
from PIL import Image, ImageFilter, ImageOps, ImageEnhance

DEFAULT_MAX_EDGE = 2200


def _ensure_pil_image(img: Union[Image.Image, bytes, bytearray]) -> Image.Image:
    if isinstance(img, (bytes, bytearray)):
        opened = Image.open(io.BytesIO(img))
        if opened.width * opened.height > 48_000_000:
            opened.close()
            raise ValueError("Image dimensions exceed the processing pixel limit")
        opened.load()
        return opened
    return img


def apply_exif_orientation(img: Union[Image.Image, bytes, bytearray]) -> Image.Image:
    """Apply EXIF orientation metadata so sideways/upside-down phone photos are upright."""
    pil_img = _ensure_pil_image(img)
    try:
        return ImageOps.exif_transpose(pil_img)
    except Exception:
        return pil_img


def clamp_image_dimensions(
    img: Union[Image.Image, bytes, bytearray],
    max_edge: int = DEFAULT_MAX_EDGE,
) -> Image.Image:
    """
    Cap image resolution so the longest edge never exceeds `max_edge` (default 2200px).
    Prevents 12MP–48MP smartphone photos from spiking RAM/CPU while retaining ~300-DPI glyph detail.
    """
    pil_img = _ensure_pil_image(img)
    if not max_edge or max_edge <= 0:
        return pil_img
    w, h = pil_img.size
    long_edge = max(w, h)
    if long_edge <= max_edge:
        return pil_img
    scale = float(max_edge) / float(long_edge)
    new_w = max(1, int(round(w * scale)))
    new_h = max(1, int(round(h * scale)))
    return pil_img.resize((new_w, new_h), resample=Image.Resampling.LANCZOS)


def decode_and_normalize_image(
    img: Union[Image.Image, bytes, bytearray],
    max_edge: int = DEFAULT_MAX_EDGE,
) -> Image.Image:
    """Decode bytes/Image, apply EXIF auto-orientation, and clamp dimensions right at decode."""
    oriented = apply_exif_orientation(img)
    return clamp_image_dimensions(oriented, max_edge=max_edge)


def score_image_sharpness(img: Union[Image.Image, bytes, bytearray]) -> float:
    pil_img = clamp_image_dimensions(apply_exif_orientation(img), max_edge=DEFAULT_MAX_EDGE)
    gray = pil_img.convert("L")
    arr = np.asarray(gray, dtype=np.float32)
    h, w = arr.shape
    if h < 3 or w < 3:
        return 0.0

    lap = (
        4 * arr[1:-1, 1:-1]
        - arr[:-2, 1:-1]
        - arr[2:, 1:-1]
        - arr[1:-1, :-2]
        - arr[1:-1, 2:]
    )
    return float(np.var(lap))


def is_blank_page_image(img: Union[Image.Image, bytes, bytearray]) -> bool:
    """Detect uniform blank book leaves cleanly using luminance variance and dark-ink coverage."""
    try:
        pil_img = _ensure_pil_image(img)
        gray = pil_img.convert("L")
        w, h = gray.size
        # Downsample large images for ~1ms check
        if max(w, h) > 640:
            scale = 640.0 / max(w, h)
            gray = gray.resize(
                (max(1, int(w * scale)), max(1, int(h * scale))),
                resample=Image.Resampling.BILINEAR,
            )
        arr = np.asarray(gray, dtype=np.float32)
        if arr.size < 64:
            return False
        h, w = arr.shape
        # Ignore border shadows, while retaining sparse ink such as a visible page number.
        margin_x, margin_y = max(1, w // 60), max(1, h // 60)
        core = arr[margin_y:h - margin_y, margin_x:w - margin_x]
        if not core.size:
            return False
        background = float(np.percentile(core, 90))
        if background < 135.0:
            return False
        ink_pixels = int(np.count_nonzero(core < background - 26.0))
        return ink_pixels < max(4, round(core.size * 0.00008)) and float(np.std(core)) < 9.0
    except Exception:
        return False


def count_text_line_bands(image: Image.Image) -> int:
    """Estimate visible lines from horizontal ink bands in a small, deskewed preview."""
    gray = image.convert("L")
    gray.thumbnail((800, 800), Image.Resampling.BOX)
    pixels = np.asarray(gray)
    height, width = pixels.shape
    if min(height, width) < 100:
        return 0
    inset = max(1, width // 20)
    core = pixels[:, inset:width - inset]
    threshold = min(160, float(np.percentile(core, 75)) - 40)
    if threshold <= 40:
        return 0
    ink = np.count_nonzero(core < threshold, axis=1)
    rows = np.flatnonzero((ink >= max(5, core.shape[1] * 0.008)) & (ink < core.shape[1] * 0.85))
    if rows.size == 0:
        return 0
    groups = np.split(rows, np.flatnonzero(np.diff(rows) > 4) + 1)
    return sum(points.size >= 2 and points[-1] - points[0] >= 2 for points in groups)


def estimate_skew_angle(gray_img: Image.Image, max_angle: float = 6.0) -> float:
    """
    Estimate slight page rotation (-max_angle..+max_angle degrees) via horizontal ink projection variance.
    Runs on a downsampled copy so execution stays ~15-25ms on ARM64 CPUs.
    """
    try:
        w, h = gray_img.size
        if min(w, h) < 120:
            return 0.0
        scale = min(1.0, 520.0 / max(w, h))
        small = gray_img.resize(
            (max(32, int(w * scale)), max(32, int(h * scale))),
            resample=Image.Resampling.BILINEAR,
        )
        arr = np.asarray(small, dtype=np.float32)
        if float(np.std(arr)) < 10.0:
            return 0.0
        # Threshold ink pixels relative to local page brightness
        thresh = min(195.0, max(75.0, float(np.mean(arr)) - 18.0))

        def _score(angle: float) -> float:
            rot = (
                small.rotate(-angle, resample=Image.Resampling.BILINEAR, fillcolor=255)
                if abs(angle) > 0.05
                else small
            )
            r_arr = np.asarray(rot, dtype=np.float32)
            ink = (r_arr < thresh).astype(np.float32)
            # Crop 8% margin to avoid border rotation fill artifacts
            my, mx = max(2, ink.shape[0] // 12), max(2, ink.shape[1] // 12)
            core = ink[my:-my, mx:-mx]
            if core.size == 0:
                return 0.0
            row_sums = core.sum(axis=1)
            return float(np.var(row_sums))

        best_angle = 0.0
        best_score = _score(0.0)
        # Coarse scan: step 1.5 deg
        for step_idx in range(-4, 5):
            ang = step_idx * 1.5
            if abs(ang) > max_angle or ang == 0.0:
                continue
            sc = _score(ang)
            if sc > best_score * 1.03:
                best_score = sc
                best_angle = ang

        # Fine scan around best_angle: step 0.5 deg
        center = best_angle
        for delta in (-1.0, -0.5, 0.5, 1.0):
            ang = center + delta
            if abs(ang) > max_angle:
                continue
            sc = _score(ang)
            if sc > best_score * 1.015:
                best_score = sc
                best_angle = ang

        return best_angle if abs(best_angle) >= 0.4 else 0.0
    except Exception:
        return 0.0


def deskew_image(gray_img: Image.Image) -> Image.Image:
    """Straighten skewed text lines on a greyscale book page photo."""
    angle = estimate_skew_angle(gray_img)
    if abs(angle) < 0.4:
        return gray_img
    return gray_img.rotate(-angle, resample=Image.Resampling.BICUBIC, fillcolor=255)


def select_best_burst_frame(frame_bytes_list: List[bytes]) -> Tuple[int, Image.Image, float]:
    best_idx = 0
    best_img = None
    best_rank = -1.0
    best_sharpness = 0.0

    for idx, b in enumerate(frame_bytes_list):
        try:
            img = decode_and_normalize_image(b, max_edge=DEFAULT_MAX_EDGE)
            score = score_image_sharpness(img)
            # Penalize severely under-exposed (<45) or blown-out (>242) frames
            gray_arr = np.asarray(img.convert("L"), dtype=np.float32)
            mean_luma = float(np.mean(gray_arr)) if gray_arr.size else 128.0
            exposure_factor = 1.0
            if mean_luma < 45.0:
                exposure_factor = max(0.35, mean_luma / 45.0)
            elif mean_luma > 242.0:
                exposure_factor = max(0.35, (255.0 - mean_luma) / 13.0)
            rank = score * exposure_factor
            if rank > best_rank:
                best_rank = rank
                best_sharpness = score
                best_img = img
                best_idx = idx
        except Exception as e:
            print(f"[image_processor] burst frame {idx} decode error: {e}")

    if best_img is None and frame_bytes_list:
        best_img = decode_and_normalize_image(frame_bytes_list[0], max_edge=DEFAULT_MAX_EDGE)
        best_sharpness = score_image_sharpness(best_img)

    return best_idx, best_img, best_sharpness


def flatten_illumination_homomorphic(gray_arr: np.ndarray, radius: int = 32) -> np.ndarray:
    pil_gray = Image.fromarray(np.clip(gray_arr, 0, 255).astype(np.uint8), mode="L")
    bg = pil_gray.filter(ImageFilter.BoxBlur(radius))
    bg_arr = np.asarray(bg, dtype=np.float32)
    bg_arr = np.maximum(bg_arr, 1.0)
    normalized = (gray_arr.astype(np.float32) / bg_arr) * 238.0
    return np.clip(normalized, 0, 255).astype(np.uint8)


def _estimate_paper_background(gray_arr: np.ndarray, radius: int) -> np.ndarray:
    """
    Estimate smooth local paper illumination envelope via downsampled MaxFilter + BoxBlur.
    Tracks steep dark spine shadows accurately without getting dragged down by dense ink strokes.
    """
    h, w = gray_arr.shape
    max_dim = max(w, h)
    u8 = np.clip(gray_arr, 0, 255).astype(np.uint8)
    pil_gray = Image.fromarray(u8, mode="L")

    ds = max(2, min(8, max_dim // 240)) if max_dim >= 320 else 1
    if ds > 1:
        sw = max(16, w // ds)
        sh = max(16, h // ds)
        small = pil_gray.resize((sw, sh), resample=Image.Resampling.BILINEAR)
    else:
        small = pil_gray

    # Morphological closing approximation: MaxFilter bridges ink strokes to recover local paper tone
    mf_size = 5 if max(small.size) < 320 else 7
    paper = small.filter(ImageFilter.MaxFilter(size=mf_size))
    blur_r = max(2, min(24, int(round(radius / max(1, ds)))))
    paper = paper.filter(ImageFilter.BoxBlur(blur_r))
    if ds > 1:
        paper = paper.resize((w, h), resample=Image.Resampling.BILINEAR)
    return np.asarray(paper, dtype=np.float32)


def _detect_shadow_gradient(gray_arr: np.ndarray) -> float:
    """Measure illumination unevenness across a 6x4 spatial background grid (0 = flat, >45 = heavy shadow)."""
    h, w = gray_arr.shape
    if h < 40 or w < 40:
        return 0.0
    rows, cols = 4, 6
    rh = max(1, h // rows)
    cw = max(1, w // cols)
    tile_bgs: List[float] = []
    for r in range(rows):
        for c in range(cols):
            tile = gray_arr[r * rh : (r + 1) * rh, c * cw : (c + 1) * cw]
            if tile.size >= 16:
                tile_bgs.append(float(np.percentile(tile, 85)))
    if len(tile_bgs) < 4:
        return 0.0
    return float(max(tile_bgs) - min(tile_bgs))


def recover_spine_shadow(
    gray_arr: np.ndarray,
    radius: Optional[int] = None,
    mode: str = "auto",
) -> np.ndarray:
    """
    Adaptive local contrast & Sauvola-inspired spine shadow recovery.
    Eliminates dark inner-spine book shadows and uneven desk lighting while preserving
    continuous grayscale anti-aliasing on thin Georgian diacritic/ascender strokes (ქ, ღ, ჭ, წ, ჰ).
    """
    arr = np.asarray(gray_arr, dtype=np.float32)
    if arr.ndim != 2 or arr.size < 64:
        return np.clip(arr, 0, 255).astype(np.uint8)

    h, w = arr.shape
    max_dim = max(w, h)
    eff_radius = radius if radius is not None else max(12, min(64, int(max_dim / 26)))
    eff_mode = (mode or "auto").strip().lower()

    # Uniform/blank page guard — avoid amplifying sensor noise
    if float(np.std(arr)) < 5.0:
        return np.clip(arr, 0, 255).astype(np.uint8)

    # 1. Paper-envelope background flattening (erases dark spine fold & lamp falloff cleanly)
    bg_paper = _estimate_paper_background(arr, radius=eff_radius)
    bg_safe = np.maximum(bg_paper, 20.0)
    norm = np.clip((arr / bg_safe) * 244.0, 0.0, 255.0)

    # 2. Soft Sauvola-inspired local contrast preservation (never hard 1-bit thresholding!)
    loc_r = max(6, min(28, int(max_dim / 64)))
    pil_norm = Image.fromarray(norm.astype(np.uint8), mode="L")
    mu = np.asarray(pil_norm.filter(ImageFilter.BoxBlur(loc_r)), dtype=np.float32)

    # Compute local variance using scaled float BoxBlur on normalized squared values
    sq_norm = np.clip((norm * norm) / 255.0, 0.0, 255.0).astype(np.uint8)
    mu_sq_scaled = np.asarray(
        Image.fromarray(sq_norm, mode="L").filter(ImageFilter.BoxBlur(loc_r)),
        dtype=np.float32,
    ) * 255.0
    sigma = np.sqrt(np.maximum(0.0, mu_sq_scaled - mu * mu))

    if eff_mode == "faint":
        k_val, darken_strength, bg_lift = 0.25, 0.30, 0.45
    elif eff_mode == "photo":
        k_val, darken_strength, bg_lift = 0.20, 0.24, 0.40
    else:
        k_val, darken_strength, bg_lift = 0.16, 0.16, 0.30

    # Sauvola threshold T = mu * (1 + k * (sigma / 128 - 1))
    sauvola_t = mu * (1.0 + k_val * (sigma / 128.0 - 1.0))

    # Softly deepen ink strokes below local threshold (protects thin Georgian strokes)
    ink_margin = np.maximum(0.0, sauvola_t - norm)
    ink_factor = np.minimum(1.0, ink_margin / np.maximum(sigma, 14.0))
    out = np.where(norm < sauvola_t, norm * (1.0 - darken_strength * ink_factor), norm)

    # Gently whiten clearly background paper pixels to remove show-through & grain
    is_paper = (norm >= sauvola_t) & (norm >= mu - 0.20 * sigma) & (norm > 165.0)
    out = np.where(is_paper, out + (248.0 - out) * bg_lift, out)

    return np.clip(out, 0, 255).astype(np.uint8)


def stretch_contrast_percentile(
    gray_arr: np.ndarray,
    low_pct: float = 1.0,
    high_pct: float = 98.5,
    stroke_gamma: float = 1.0,
) -> np.ndarray:
    """Clip extreme glare/shadow outliers while preserving faint serif & Georgian thin strokes."""
    lo = float(np.percentile(gray_arr, low_pct))
    hi = float(np.percentile(gray_arr, high_pct))
    if hi - lo < 18.0:
        return np.clip(gray_arr, 0, 255).astype(np.uint8)
    scaled = np.clip((gray_arr.astype(np.float32) - lo) * (255.0 / (hi - lo)), 0.0, 255.0)
    if stroke_gamma > 1.001:
        # Gamma > 1.0 keeps bright paper (~1.0) white while darkening thin mid-gray strokes
        scaled = 255.0 * np.power(scaled / 255.0, stroke_gamma)
    return np.clip(scaled, 0, 255).astype(np.uint8)


def detect_book_spread_gutter(
    img: Union[Image.Image, bytes, bytearray],
    min_aspect_ratio: float = 1.22,
) -> Optional[int]:
    """
    Detect the vertical binding gutter X-coordinate of a 2-page open-book spread.
    Uses vertical luminance valley + background-flattened ink projection void near horizontal midpoint.
    Strictly guarded so portrait pages, blank images, and single-column landscape images are NEVER split.
    Returns pixel X coordinate in the oriented image, or None if not a 2-page spread.
    """
    pil_img = apply_exif_orientation(img)
    w, h = pil_img.size
    if w < 400 or h < 200:
        return None
    if (float(w) / float(h)) < min_aspect_ratio:
        return None

    scale = min(1.0, 800.0 / float(w))
    sw = max(64, int(round(w * scale)))
    sh = max(64, int(round(h * scale)))
    small = pil_img.convert("L").resize((sw, sh), resample=Image.Resampling.BILINEAR)
    arr = np.asarray(small, dtype=np.float32)

    # Ignore top/bottom 8% outer desk/header margins
    y0 = max(1, int(0.08 * sh))
    y1 = min(sh - 1, int(0.92 * sh))
    core = arr[y0:y1, :]
    if core.shape[0] < 24:
        return None

    # Separate smooth spine shadow (low-freq) from printed text ink (high-freq)
    flat = flatten_illumination_homomorphic(core, radius=max(10, min(36, sw // 26))).astype(np.float32)
    p85 = float(np.percentile(flat, 85))
    ink_thresh = min(210.0, max(70.0, p85 - 32.0))
    ink = (flat < ink_thresh).astype(np.float32)

    col_ink = ink.mean(axis=0)
    col_luma = core.mean(axis=0)

    # Both left and right outer page regions must contain real printed ink
    l_end = int(0.38 * sw)
    r_start = int(0.62 * sw)
    left_outer_ink = float(col_ink[int(0.05 * sw) : l_end].mean())
    right_outer_ink = float(col_ink[r_start : int(0.95 * sw)].mean())
    if left_outer_ink < 0.004 or right_outer_ink < 0.004:
        return None
    balance = min(left_outer_ink, right_outer_ink) / max(left_outer_ink, right_outer_ink)
    if balance < 0.12:
        return None
    avg_page_ink = 0.5 * (left_outer_ink + right_outer_ink)

    # Identify active text rows so we can measure whether prose lines cross the center
    row_ink_counts = ink.sum(axis=1)
    active_rows = row_ink_counts >= max(4.0, 0.015 * sw)
    if int(active_rows.sum()) < 3:
        return None
    active_ink = ink[active_rows, :]

    # Smooth luminance profile for stable spine valley localization
    k_win = max(3, (sw // 120) | 1)
    kernel = np.ones(k_win, dtype=np.float32) / float(k_win)
    col_luma_smooth = np.convolve(col_luma, kernel, mode="same")

    left_paper = float(np.percentile(col_luma[int(0.08 * sw) : int(0.36 * sw)], 75))
    right_paper = float(np.percentile(col_luma[int(0.64 * sw) : int(0.92 * sw)], 75))
    paper_ref = min(left_paper, right_paper)

    # Precompute continuous low-ink void run width around each x
    low_ink_col = col_ink <= max(0.004, 0.10 * avg_page_ink)

    x_start = int(0.40 * sw)
    x_end = int(0.60 * sw)
    half_strip = max(3, int(round(0.014 * sw)))
    flank_inner = max(2, int(round(0.007 * sw)))
    flank_outer = max(6, int(round(0.032 * sw)))
    min_clean_void = max(6, int(round(0.024 * sw)))
    center_x = 0.5 * sw

    best_x: Optional[int] = None
    best_score = -1.0

    for x in range(x_start, x_end + 1):
        s_lo = max(0, x - half_strip)
        s_hi = min(sw, x + half_strip + 1)
        strip_ink = float(col_ink[s_lo:s_hi].mean())
        strip_crossing = float((active_ink[:, s_lo:s_hi].sum(axis=1) > 0).mean())

        # Flanking inner page margins on both sides of a sharp center spine crease
        li_lo = max(0, x - flank_outer)
        li_hi = max(li_lo + 1, x - flank_inner)
        ri_lo = min(sw - 1, x + flank_inner)
        ri_hi = min(sw, x + flank_outer)
        flank_ink = max(float(col_ink[li_lo:li_hi].mean()), float(col_ink[ri_lo:ri_hi].mean()))
        flank_crossing = max(
            float((active_ink[:, li_lo:li_hi].sum(axis=1) > 0).mean()),
            float((active_ink[:, ri_lo:ri_hi].sum(axis=1) > 0).mean()),
        )

        valley_depth = paper_ref - float(col_luma_smooth[x])

        # Path A: Pronounced dark spine shadow valley with non-crossing inner margins
        has_shadow_gutter = (
            valley_depth >= 18.0
            and (
                (strip_ink <= max(0.006, 0.15 * avg_page_ink) and strip_crossing <= 0.15)
                or (flank_ink <= max(0.006, 0.15 * avg_page_ink) and flank_crossing <= 0.15)
            )
        )

        # Path B: Flatbed / bright 2-page spread with wide clean inter-page ink void
        has_clean_gutter = False
        void_span = 0
        if strip_ink <= max(0.003, 0.08 * avg_page_ink) and strip_crossing <= 0.08:
            lx = x
            while lx > 0 and low_ink_col[lx - 1]:
                lx -= 1
            rx = x
            while rx < sw - 1 and low_ink_col[rx + 1]:
                rx += 1
            void_span = rx - lx + 1
            has_clean_gutter = void_span >= min_clean_void

        if not (has_shadow_gutter or has_clean_gutter):
            continue

        # Score favors deeper spine valley, cleaner void, and proximity to exact midpoint
        center_prox = 1.0 - abs(x - center_x) / (0.12 * sw)
        valley_bonus = max(0.0, valley_depth) / 100.0
        void_bonus = min(1.0, void_span / float(max(1, int(0.06 * sw))))
        clean_bonus = max(0.0, 1.0 - min(strip_crossing, flank_crossing) * 4.0)
        score = valley_bonus * 2.0 + void_bonus * 1.2 + clean_bonus + center_prox * 0.6
        if score > best_score:
            best_score = score
            best_x = x

    if best_x is None:
        return None
    gutter_full = int(round(best_x / scale))
    if gutter_full <= int(0.35 * w) or gutter_full >= int(0.65 * w):
        return None
    return gutter_full


def split_book_spread_if_needed(
    img: Union[Image.Image, bytes, bytearray],
    min_aspect_ratio: float = 1.22,
    margin_trim_px: int = 0,
) -> List[Image.Image]:
    """
    Split a detected 2-page open-book spread into [left_page, right_page].
    Returns [oriented_img] unchanged when the image is a single page or single-column landscape image.
    """
    oriented = apply_exif_orientation(img)
    gutter_x = detect_book_spread_gutter(oriented, min_aspect_ratio=min_aspect_ratio)
    if gutter_x is None:
        return [oriented]
    w, h = oriented.size
    trim = max(0, int(margin_trim_px))
    left_right = max(1, gutter_x - trim)
    right_left = min(w - 1, gutter_x + trim)
    left_page = oriented.crop((0, 0, left_right, h))
    right_page = oriented.crop((right_left, 0, w, h))
    return [left_page, right_page]


def analyze_page_quality(
    img: Union[Image.Image, bytes, bytearray],
    max_edge: int = DEFAULT_MAX_EDGE,
) -> Dict[str, Any]:
    """
    Compute page quality telemetry for scanner UI & adaptive backend enhancement:
    returns sharpness, brightness, contrast, blur warning, skew angle, blank-page detection,
    spine shadow detection, and recommended enhancement mode.
    """
    pil_img = decode_and_normalize_image(img, max_edge=max_edge)
    w, h = pil_img.size
    gray = pil_img.convert("L")
    arr = np.asarray(gray, dtype=np.float32)

    sharpness = score_image_sharpness(gray)
    brightness = float(np.mean(arr)) if arr.size else 0.0
    contrast = float(np.std(arr)) if arr.size else 0.0
    if arr.size >= 16:
        p2, p98 = np.percentile(arr, [2.0, 98.0])
        dynamic_range = float(p98 - p2)
    else:
        dynamic_range = 0.0

    is_blank = is_blank_page_image(gray)
    skew_angle = 0.0 if is_blank else float(estimate_skew_angle(gray))
    shadow_delta = 0.0 if is_blank else _detect_shadow_gradient(arr)
    has_spine_shadow = shadow_delta >= 42.0

    blur_warning = (not is_blank) and (sharpness < 85.0)
    exposure_warning: Optional[str] = None
    if brightness < 65.0:
        exposure_warning = "underexposed"
    elif brightness > 238.0 and not is_blank:
        exposure_warning = "overexposed"

    if has_spine_shadow or exposure_warning is not None:
        recommended_mode = "photo"
    elif (not is_blank) and (contrast < 32.0 or dynamic_range < 95.0):
        recommended_mode = "faint"
    else:
        recommended_mode = "auto"

    warnings: List[str] = []
    if is_blank:
        warnings.append("Page appears blank.")
    if blur_warning:
        warnings.append("Image looks blurry; hold steady or re-shoot for best OCR accuracy.")
    if exposure_warning == "underexposed":
        warnings.append("Page is dark / under-exposed; add lighting.")
    elif exposure_warning == "overexposed":
        warnings.append("Page has glare or over-exposure.")
    if has_spine_shadow:
        warnings.append("Uneven spine shadow detected; adaptive shadow recovery recommended.")
    if abs(skew_angle) >= 2.0:
        warnings.append(f"Page tilt detected ({skew_angle:+.1f}°); auto-deskew will straighten it.")

    # Composite quality score [0.0..1.0]
    if is_blank:
        quality_score = 0.0
    else:
        sharp_component = min(1.0, sharpness / 180.0)
        contrast_component = min(1.0, contrast / 45.0)
        exposure_penalty = 0.25 if exposure_warning else 0.0
        shadow_penalty = 0.12 if has_spine_shadow else 0.0
        skew_penalty = min(0.15, abs(skew_angle) / 30.0)
        quality_score = max(
            0.0,
            min(1.0, 0.55 * sharp_component + 0.45 * contrast_component - exposure_penalty - shadow_penalty - skew_penalty),
        )

    return {
        "width": int(w),
        "height": int(h),
        "sharpness": round(float(sharpness), 2),
        "brightness": round(float(brightness), 2),
        "contrast": round(float(contrast), 2),
        "dynamic_range": round(float(dynamic_range), 2),
        "skew_angle": round(float(skew_angle), 2),
        "is_blank": bool(is_blank),
        "blur_warning": bool(blur_warning),
        "exposure_warning": exposure_warning,
        "has_spine_shadow": bool(has_spine_shadow),
        "shadow_gradient": round(float(shadow_delta), 2),
        "recommended_mode": recommended_mode,
        "quality_score": round(float(quality_score), 3),
        "warnings": warnings,
    }


def enhance_page_image(
    img: Union[Image.Image, bytes, bytearray],
    target_dpi_dim: int = DEFAULT_MAX_EDGE,
    apply_unsharp: bool = True,
    apply_deskew: bool = True,
    max_edge: int = DEFAULT_MAX_EDGE,
    mode: str = "auto",
) -> Image.Image:
    """
    Full document enhancement pipeline:
    1. EXIF auto-orientation
    2. Smart dimension clamp (max_edge, default 2200px) BEFORE heavy pixel work
    3. Optional projection-profile auto-deskew
    4. Adaptive local contrast & Sauvola-inspired spine shadow recovery (mode='auto'|'faint'|'photo')
    5. Thin-stroke-safe percentile contrast normalization (protects Georgian ქ, ღ, ჭ, წ, ჰ)
    6. Bounded adaptive upscaling & crisp multi-scale unsharp mask
    """
    pil_img = apply_exif_orientation(img)
    pil_img = clamp_image_dimensions(pil_img, max_edge=max_edge)
    gray = pil_img.convert("L")
    if apply_deskew:
        gray = deskew_image(gray)

    w, h = gray.size
    max_dim = max(w, h)
    gray_arr = np.asarray(gray, dtype=np.float32)

    eff_mode = (mode or "auto").strip().lower()
    if eff_mode not in ("auto", "faint", "photo"):
        eff_mode = "auto"

    if eff_mode == "auto":
        shadow_delta = _detect_shadow_gradient(gray_arr)
        std_val = float(np.std(gray_arr)) if gray_arr.size else 0.0
        if shadow_delta >= 42.0:
            eff_mode = "photo"
        elif 5.0 <= std_val < 30.0:
            eff_mode = "faint"

    radius = max(12, min(64, int(max_dim / 28)))
    recovered_arr = recover_spine_shadow(gray_arr, radius=radius, mode=eff_mode)

    if eff_mode == "faint":
        stretched_arr = stretch_contrast_percentile(recovered_arr, low_pct=0.6, high_pct=97.5, stroke_gamma=1.18)
    elif eff_mode == "photo":
        stretched_arr = stretch_contrast_percentile(recovered_arr, low_pct=0.8, high_pct=98.2, stroke_gamma=1.10)
    else:
        stretched_arr = stretch_contrast_percentile(recovered_arr, low_pct=1.0, high_pct=98.5, stroke_gamma=1.06)

    enhanced = Image.fromarray(stretched_arr, mode="L")

    # Bounded adaptive upscaling: boosts small/cropped photos without triggering OOM spikes
    if max_dim < target_dpi_dim and max_dim > 0:
        scale = min(3.0, min(float(max_edge), float(target_dpi_dim)) / float(max_dim))
        if scale >= 1.25:
            new_w = max(1, int(round(w * scale)))
            new_h = max(1, int(round(h * scale)))
            enhanced = enhanced.resize((new_w, new_h), resample=Image.Resampling.BICUBIC)
    elif max_dim > max_edge:
        enhanced = clamp_image_dimensions(enhanced, max_edge=max_edge)

    if apply_unsharp:
        pct1 = 165 if eff_mode == "faint" else 145
        pct2 = 85 if eff_mode == "faint" else 70
        enhanced = enhanced.filter(ImageFilter.UnsharpMask(radius=1, percent=pct1, threshold=3))
        enhanced = enhanced.filter(ImageFilter.UnsharpMask(radius=2, percent=pct2, threshold=2))

    contrast_factor = 1.22 if eff_mode == "faint" else 1.15
    enhanced = ImageEnhance.Contrast(enhanced).enhance(contrast_factor)
    return enhanced


def image_to_jpeg_bytes(img: Image.Image, quality: int = 92) -> bytes:
    buf = io.BytesIO()
    out_img = img if img.mode in ("RGB", "L") else img.convert("RGB")
    out_img.save(buf, format="JPEG", quality=quality, optimize=True)
    return buf.getvalue()
