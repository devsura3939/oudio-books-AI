# -*- coding: utf-8 -*-
"""
High-precision book page & camera image enhancement pipeline for OCR.
Provides:
- Laplacian edge sharpness scoring + exposure-aware burst frame selection
- Fast projection-profile auto-deskew (corrects ±6° handheld camera tilt)
- Homomorphic illumination flattening (removes spine & lighting shadows)
- Adaptive percentile contrast normalization & bounded super-resolution upscaling
- Blank-page detection to skip empty book leaves before expensive Vision/OCR calls
"""
import io
from typing import List, Tuple
import numpy as np
from PIL import Image, ImageFilter, ImageOps, ImageEnhance


def score_image_sharpness(img) -> float:
    if isinstance(img, (bytes, bytearray)):
        img = Image.open(io.BytesIO(img))
    gray = img.convert("L")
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


def is_blank_page_image(img) -> bool:
    """Detect uniform blank book leaves cleanly using luminance variance and dark-ink coverage."""
    try:
        if isinstance(img, (bytes, bytearray)):
            img = Image.open(io.BytesIO(img))
        gray = img.convert("L")
        w, h = gray.size
        # Downsample large images for ~1ms check
        if max(w, h) > 640:
            scale = 640.0 / max(w, h)
            gray = gray.resize((max(1, int(w * scale)), max(1, int(h * scale))), resample=Image.Resampling.BILINEAR)
        arr = np.asarray(gray, dtype=np.float32)
        if arr.size < 64:
            return False
        std_val = float(np.std(arr))
        mean_val = float(np.mean(arr))
        if std_val < 7.5 or mean_val > 248.0:
            return True
        # Check whether meaningful dark ink exists relative to page background
        p90 = float(np.percentile(arr, 90))
        ink_ratio = float(np.mean(arr < max(40.0, p90 - 45.0)))
        return std_val < 11.0 and ink_ratio < 0.002
    except Exception:
        return False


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
            rot = small.rotate(-angle, resample=Image.Resampling.BILINEAR, fillcolor=255) if abs(angle) > 0.05 else small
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
            img = Image.open(io.BytesIO(b))
            img.load()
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
        best_img = Image.open(io.BytesIO(frame_bytes_list[0]))
        best_img.load()
        best_sharpness = score_image_sharpness(best_img)

    return best_idx, best_img, best_sharpness


def flatten_illumination_homomorphic(gray_arr: np.ndarray, radius: int = 32) -> np.ndarray:
    pil_gray = Image.fromarray(np.clip(gray_arr, 0, 255).astype(np.uint8), mode="L")
    bg = pil_gray.filter(ImageFilter.BoxBlur(radius))
    bg_arr = np.asarray(bg, dtype=np.float32)
    bg_arr = np.maximum(bg_arr, 1.0)
    normalized = (gray_arr.astype(np.float32) / bg_arr) * 238.0
    return np.clip(normalized, 0, 255).astype(np.uint8)


def stretch_contrast_percentile(gray_arr: np.ndarray, low_pct: float = 1.0, high_pct: float = 98.5) -> np.ndarray:
    """Clip extreme glare/shadow outliers while preserving faint serif strokes."""
    lo = float(np.percentile(gray_arr, low_pct))
    hi = float(np.percentile(gray_arr, high_pct))
    if hi - lo < 18.0:
        return gray_arr.astype(np.uint8)
    scaled = (gray_arr.astype(np.float32) - lo) * (255.0 / (hi - lo))
    return np.clip(scaled, 0, 255).astype(np.uint8)


def enhance_page_image(
    img: Image.Image,
    target_dpi_dim: int = 2400,
    apply_unsharp: bool = True,
    apply_deskew: bool = True,
    max_edge: int = 2600,
) -> Image.Image:
    img = ImageOps.exif_transpose(img)
    gray = img.convert("L")
    if apply_deskew:
        gray = deskew_image(gray)

    w, h = gray.size
    max_dim = max(w, h)

    radius = max(12, min(64, int(max_dim / 32)))
    gray_arr = np.asarray(gray, dtype=np.float32)
    flattened_arr = flatten_illumination_homomorphic(gray_arr, radius=radius)
    stretched_arr = stretch_contrast_percentile(flattened_arr)
    enhanced = Image.fromarray(stretched_arr, mode="L")

    # Bounded adaptive upscaling: boosts small/cropped photos without triggering OOM spikes
    if max_dim < target_dpi_dim and max_dim > 0:
        scale = min(3.0, min(float(max_edge), float(target_dpi_dim)) / float(max_dim))
        if scale >= 1.25:
            new_w = max(1, int(round(w * scale)))
            new_h = max(1, int(round(h * scale)))
            enhanced = enhanced.resize((new_w, new_h), resample=Image.Resampling.BICUBIC)
    elif max_dim > max_edge:
        scale = float(max_edge) / float(max_dim)
        enhanced = enhanced.resize(
            (max(1, int(round(w * scale))), max(1, int(round(h * scale)))),
            resample=Image.Resampling.LANCZOS,
        )

    if apply_unsharp:
        enhanced = enhanced.filter(ImageFilter.UnsharpMask(radius=1, percent=145, threshold=3))
        enhanced = enhanced.filter(ImageFilter.UnsharpMask(radius=2, percent=70, threshold=2))

    contrast = ImageEnhance.Contrast(enhanced)
    enhanced = contrast.enhance(1.15)

    return enhanced


def image_to_jpeg_bytes(img: Image.Image, quality: int = 92) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=quality, optimize=True)
    return buf.getvalue()
