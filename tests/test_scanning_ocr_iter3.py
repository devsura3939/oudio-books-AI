# -*- coding: utf-8 -*-
"""
Iteration 3 Scanning, Image Preprocessing, PDF Extraction & Post-OCR Fidelity TDD Suite.
Covers:
- EXIF auto-orientation (Orientation 6/8/3)
- 12MP–48MP smart resolution capping (max long edge 2200px)
- 2-page open-book spread gutter detector & splitter (positive + negative guards)
- Adaptive local contrast / Sauvola-inspired spine-shadow recovery (auto/faint/photo modes)
- Page quality telemetry (sharpness, brightness, contrast, blur warning, skew, blank detection)
- PDF isolated page-number & running header/footer stripping (without touching numbers in prose)
- English + Georgian de-hyphenation (preserving compounds like servant-leader & ერთ-ერთი)
- Georgian Mkhedruli paragraph preservation & soft-wrap rejoining
- Low-text-density scanned-PDF page detection metadata (preserving BookData schema)
- Georgian-embedded Latin homoglyph repair (preserving real English words & abbreviations)
- OCR spacing, Georgian quotation marks, margin noise & duplicate seam line repair
- Deterministic OCR image-bytes SHA-256 bounded LRU cache (works without Redis)
- static/scanner.js Node syntax check + 2048px JPEG resize, AbortController, rAF, concurrency & memory cleanup invariants
"""

import io
import json
import os
import shutil
import subprocess
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFilter

from app.image_processor import (
    DEFAULT_MAX_EDGE,
    analyze_page_quality,
    apply_exif_orientation,
    clamp_image_dimensions,
    decode_and_normalize_image,
    detect_book_spread_gutter,
    enhance_page_image,
    recover_spine_shadow,
    split_book_spread_if_needed,
)
from app.pdf_processor import (
    clean_page_text,
    dehyphenate_line_breaks,
    detect_scanned_pdf_pages,
    extract_pdf_data,
    strip_running_headers_footers,
)
from app.transcription_engine import (
    OCR_CACHE_MAX_ENTRIES,
    clean_georgian_ocr_and_transcript,
    clean_ocr_text_artifacts,
    clear_ocr_cache,
    get_ocr_cache_stats,
    transcribe_image_bytes,
)

REPO_ROOT = Path(__file__).resolve().parent.parent


def _find_node_bin() -> str:
    preferred = Path(r"C:\Users\Anania Light Laptop\Downloads\Blue Ocean\.tools\node\node.exe")
    if preferred.exists():
        return str(preferred)
    found = shutil.which("node")
    assert found, "Node.js executable not found in PATH or expected tool path"
    return found


def _make_exif_rotated_jpeg(width: int, height: int, orientation: int) -> bytes:
    img = Image.new("RGB", (width, height), color=(245, 245, 245))
    draw = ImageDraw.Draw(img)
    # Draw distinct marker lines so orientation change is real
    for y in range(40, height - 40, 32):
        draw.rectangle([40, y, width - 40, y + 6], fill=(20, 20, 20))
    exif = Image.Exif()
    exif[274] = orientation  # Orientation tag
    buf = io.BytesIO()
    img.save(buf, format="JPEG", exif=exif.tobytes(), quality=90)
    return buf.getvalue()


# ---------------------------------------------------------------------------
# 1. Image Preprocessing: EXIF Auto-Orientation & 12MP Dimension Capping
# ---------------------------------------------------------------------------
def test_exif_auto_orientation_transposes_sideways_phone_photos():
    # Raw 600x400 landscape buffer tagged Orientation=6 (90° CW -> upright 400x600 portrait)
    jpeg_rot6 = _make_exif_rotated_jpeg(600, 400, orientation=6)
    raw = Image.open(io.BytesIO(jpeg_rot6))
    assert raw.size == (600, 400)

    oriented = apply_exif_orientation(jpeg_rot6)
    assert oriented.size == (400, 600), f"Orientation=6 must transpose 600x400 -> 400x600, got {oriented.size}"

    # Orientation=8 (270° CW -> upright 400x600 portrait)
    jpeg_rot8 = _make_exif_rotated_jpeg(600, 400, orientation=8)
    assert apply_exif_orientation(jpeg_rot8).size == (400, 600)

    # enhance_page_image must transpose BEFORE skew/OCR so output stays portrait (h > w)
    enhanced = enhance_page_image(jpeg_rot6, target_dpi_dim=800, max_edge=1200, apply_deskew=False)
    assert enhanced.height > enhanced.width, f"Enhanced image must be upright portrait, got {enhanced.size}"


def test_smart_dimension_capping_bounds_12mp_photos_to_2200px():
    assert DEFAULT_MAX_EDGE == 2200

    # 12MP landscape phone photo (4000x3000) -> clamped cleanly to 2200x1650
    big_landscape = Image.new("RGB", (4000, 3000), color=(235, 235, 235))
    clamped = clamp_image_dimensions(big_landscape)
    assert clamped.size == (2200, 1650)
    assert max(clamped.size) == 2200

    # 12MP portrait phone photo (3000x4000) -> clamped cleanly to 1650x2200
    big_portrait = Image.new("RGB", (3000, 4000), color=(235, 235, 235))
    clamped_p = clamp_image_dimensions(big_portrait)
    assert clamped_p.size == (1650, 2200)

    # Normal <= 2200px image is NOT downscaled
    normal = Image.new("RGB", (1400, 1800), color=(240, 240, 240))
    unchanged = clamp_image_dimensions(normal)
    assert unchanged.size == (1400, 1800)

    # Combined decode_and_normalize_image handles EXIF + clamp together
    big_sideways = _make_exif_rotated_jpeg(3200, 2400, orientation=6)
    norm = decode_and_normalize_image(big_sideways)
    assert norm.size == (1650, 2200)

    # enhance_page_image caps oversized input at default 2200px
    enhanced = enhance_page_image(big_landscape, apply_deskew=False, apply_unsharp=False)
    assert max(enhanced.size) <= 2200


# ---------------------------------------------------------------------------
# 2. 2-Page Open-Book Spread Gutter Detection & Splitting (Positive + Negative)
# ---------------------------------------------------------------------------
def _make_book_spread_image(with_spine_shadow: bool = True) -> Image.Image:
    w, h = 1400, 900
    arr = np.full((h, w), 242.0, dtype=np.float32)

    if with_spine_shadow:
        # Realistic dark curved book spine shadow centered at x = 700
        xs = np.arange(w, dtype=np.float32)
        shadow = 115.0 * np.exp(-0.5 * ((xs - 700.0) / 36.0) ** 2)
        arr = np.clip(arr - shadow[None, :], 25.0, 255.0)

    img = Image.fromarray(arr.astype(np.uint8), mode="L")
    draw = ImageDraw.Draw(img)
    # Left page printed lines (x = 90..580) & right page printed lines (x = 820..1310)
    for y in range(110, 790, 34):
        draw.rectangle([90, y, 580, y + 8], fill=22)
        draw.rectangle([820, y, 1310, y + 8], fill=22)
    return img


def test_book_spread_gutter_splits_shadowed_and_flatbed_spreads():
    # Positive 1: Open book camera photo with dark inner spine shadow
    shadowed = _make_book_spread_image(with_spine_shadow=True)
    gutter_x = detect_book_spread_gutter(shadowed)
    assert gutter_x is not None, "Must detect gutter on shadowed 2-page open book spread"
    assert 650 <= gutter_x <= 750, f"Expected gutter near 700, got {gutter_x}"

    pages = split_book_spread_if_needed(shadowed)
    assert len(pages) == 2
    assert pages[0].width >= 600 and pages[1].width >= 600
    assert pages[0].height == shadowed.height and pages[1].height == shadowed.height

    # Positive 2: Flatbed 2-page spread with clean white inter-page gutter
    flatbed = _make_book_spread_image(with_spine_shadow=False)
    gutter_flat = detect_book_spread_gutter(flatbed)
    assert gutter_flat is not None, "Must detect gutter on bright flatbed 2-page spread"
    assert 640 <= gutter_flat <= 760
    assert len(split_book_spread_if_needed(flatbed)) == 2


def test_book_spread_gutter_never_splits_single_column_landscape_or_portrait():
    # Negative Guard 1: Single-column wide landscape document with continuous prose across center
    single_col = Image.new("L", (1400, 900), color=244)
    draw = ImageDraw.Draw(single_col)
    for y in range(100, 800, 32):
        # Continuous wide lines spanning x=90..1310 right through the horizontal midpoint
        draw.rectangle([90, y, 1310, y + 7], fill=24)
    assert detect_book_spread_gutter(single_col) is None, "Single-column landscape page MUST NOT be split"
    assert len(split_book_spread_if_needed(single_col)) == 1

    # Negative Guard 2: Portrait single page
    portrait = Image.new("L", (800, 1200), color=244)
    pdraw = ImageDraw.Draw(portrait)
    for y in range(120, 1080, 32):
        pdraw.rectangle([60, y, 320, y + 7], fill=24)
        pdraw.rectangle([480, y, 740, y + 7], fill=24)
    assert detect_book_spread_gutter(portrait) is None, "Portrait page MUST NOT be split"
    assert len(split_book_spread_if_needed(portrait)) == 1

    # Negative Guard 3: Blank landscape sheet
    blank = Image.new("L", (1400, 900), color=248)
    assert detect_book_spread_gutter(blank) is None
    assert len(split_book_spread_if_needed(blank)) == 1


# ---------------------------------------------------------------------------
# 3. Spine Shadow Contrast Recovery & Georgian Thin-Stroke Preservation
# ---------------------------------------------------------------------------
def test_recover_spine_shadow_flattens_dark_spine_and_preserves_thin_strokes():
    w, h = 900, 600
    xs = np.linspace(0.0, 1.0, w, dtype=np.float32)
    # Steep inner-spine shadow on left (paper=55..110) rising to bright desk lighting on right (paper=238)
    bg_grad = 55.0 + 185.0 * np.power(xs, 0.75)
    arr = np.broadcast_to(bg_grad[None, :], (h, w)).copy()

    # Draw thin 2px dark strokes (like Georgian ascenders ქ, ღ, ჭ, წ, ჰ) inside BOTH shadowed & bright zones
    for y in range(80, 520, 40):
        # Shadowed spine-side thin stroke (ink = paper - 52)
        arr[y : y + 2, 45:190] = np.maximum(10.0, arr[y : y + 2, 45:190] - 52.0)
        # Bright-side thin stroke
        arr[y : y + 2, 650:820] = np.maximum(15.0, arr[y : y + 2, 650:820] - 180.0)

    before_bg_gap = float(np.percentile(arr[:, 700:850], 90) - np.percentile(arr[:, 30:140], 90))
    assert before_bg_gap > 110.0

    recovered = recover_spine_shadow(arr, mode="photo")
    after_bg_gap = abs(float(np.percentile(recovered[:, 700:850], 90) - np.percentile(recovered[:, 30:140], 90)))
    assert after_bg_gap < 28.0, f"Spine shadow gap must collapse sharply (before={before_bg_gap:.1f}, after={after_bg_gap:.1f})"

    # Thin strokes inside the formerly dark spine zone must stay crisp & clearly darker than local paper
    shadow_paper = float(np.percentile(recovered[70:530, 45:190], 90))
    shadow_stroke = float(np.percentile(recovered[80:82, 50:180], 25))
    assert shadow_paper - shadow_stroke >= 75.0, (
        f"Thin stroke in spine shadow must remain high-contrast (paper={shadow_paper:.1f}, stroke={shadow_stroke:.1f})"
    )

    # All three enhance_page_image modes (auto, faint, photo) execute cleanly
    pil_shadow = Image.fromarray(arr.astype(np.uint8), mode="L")
    for m in ("auto", "faint", "photo"):
        out = enhance_page_image(pil_shadow, target_dpi_dim=900, max_edge=1200, apply_deskew=False, mode=m)
        assert out.mode == "L"
        assert max(out.size) <= 1200


# ---------------------------------------------------------------------------
# 4. Page Quality Telemetry
# ---------------------------------------------------------------------------
def test_analyze_page_quality_metrics_blur_blank_skew_and_shadow():
    # Crisp printed page
    crisp = Image.new("L", (600, 800), color=245)
    draw = ImageDraw.Draw(crisp)
    for y in range(80, 720, 28):
        draw.rectangle([60, y, 540, y + 6], fill=20)

    q_crisp = analyze_page_quality(crisp)
    assert q_crisp["is_blank"] is False
    assert q_crisp["blur_warning"] is False
    assert q_crisp["sharpness"] >= 100.0
    assert q_crisp["brightness"] > 150.0
    assert q_crisp["contrast"] > 20.0
    assert q_crisp["quality_score"] >= 0.55

    # Heavily blurred photo -> blur_warning=True
    blurry = crisp.filter(ImageFilter.GaussianBlur(radius=4.5))
    q_blur = analyze_page_quality(blurry)
    assert q_blur["is_blank"] is False
    assert q_blur["blur_warning"] is True
    assert q_blur["sharpness"] < q_crisp["sharpness"]
    assert any("blur" in w.lower() for w in q_blur["warnings"])

    # Blank page
    blank = Image.new("L", (600, 800), color=250)
    q_blank = analyze_page_quality(blank)
    assert q_blank["is_blank"] is True
    assert q_blank["blur_warning"] is False
    assert q_blank["quality_score"] == 0.0

    # Skewed page (+3.5 deg)
    tilted = crisp.rotate(3.5, resample=Image.Resampling.BICUBIC, fillcolor=245)
    q_skew = analyze_page_quality(tilted)
    assert abs(q_skew["skew_angle"]) >= 2.0

    # Dark spine-shadowed page -> recommends mode="photo"
    xs = np.linspace(0.0, 1.0, 600, dtype=np.float32)
    grad = np.broadcast_to((65.0 + 175.0 * xs)[None, :], (800, 600)).astype(np.uint8)
    shadow_img = Image.fromarray(grad, mode="L")
    sdraw = ImageDraw.Draw(shadow_img)
    for y in range(100, 700, 32):
        sdraw.rectangle([50, y, 550, y + 6], fill=18)
    q_shadow = analyze_page_quality(shadow_img)
    assert q_shadow["has_spine_shadow"] is True
    assert q_shadow["recommended_mode"] == "photo"


# ---------------------------------------------------------------------------
# 5. PDF Header/Footer Stripping, EN+KA De-hyphenation, Reflow & Scanned Detection
# ---------------------------------------------------------------------------
def test_pdf_isolated_page_numbers_and_roman_numerals_preserve_prose_numbers():
    sample_page = (
        "xii\n"
        "Page 12 of 340\n"
        "In 1984, 12 ships sailed across the harbor toward pier 42.\n"
        "The captain counted 340 barrels on deck.\n"
        "— 12 —\n"
        "- 12 -"
    )
    cleaned = clean_page_text(sample_page)
    assert "Page 12 of 340" not in cleaned
    assert "— 12 —" not in cleaned
    assert "- 12 -" not in cleaned
    assert "xii" not in cleaned
    assert "In 1984, 12 ships sailed across the harbor toward pier 42." in cleaned
    assert "340 barrels" in cleaned

    # Middle-of-page Roman numeral section heading stays intact while top/bottom Roman footer is stripped
    with_mid_roman = (
        "Chapter 1\n\n"
        "I\n\n"
        "First section starts with 7 lanterns.\n\n"
        "II\n\n"
        "Second section continues with 9 steps.\n\n"
        "— xiv —"
    )
    cleaned_mid = clean_page_text(with_mid_roman)
    assert "— xiv —" not in cleaned_mid
    assert "\n\nI\n\n" in cleaned_mid
    assert "\n\nII\n\n" in cleaned_mid
    assert "7 lanterns" in cleaned_mid and "9 steps" in cleaned_mid

    # strip_running_headers_footers directly strips isolated headers/footers even on <4 pages
    short_pages = [
        "Page 1\nReal sentence with 50 words.\n- 1 -",
        "— iv —\nAnother sentence with 99 items.\nPage 2 of 10",
    ]
    stripped = strip_running_headers_footers(short_pages)
    assert "Page 1" not in stripped[0] and "- 1 -" not in stripped[0]
    assert "50 words" in stripped[0]
    assert "— iv —" not in stripped[1] and "Page 2 of 10" not in stripped[1]
    assert "99 items" in stripped[1]


def test_pdf_dehyphenation_english_and_georgian_preserves_compounds():
    raw_en = (
        "An inter-\nnational team built a servant-\nleader culture with high-\nlevel care "
        "and extraordinary re-\nconstruction."
    )
    out_en = dehyphenate_line_breaks(raw_en)
    assert "international" in out_en
    assert "reconstruction" in out_en
    assert "servant-leader" in out_en
    assert "high-level" in out_en

    raw_ka = (
        "საქარ-\nთველო არის ერთ-\nერთი უძველესი ქვეყანა, სადაც ვაჟა-\nფშაველა "
        "და სულხან-\nსაბა ქმნიდნენ განათ-\nლების მემკვიდრეობას და ნელ-\nნელა იზრდებოდნენ."
    )
    out_ka = clean_page_text(raw_ka)
    assert "საქართველო" in out_ka
    assert "განათლების" in out_ka
    assert "ერთ-ერთი" in out_ka, f"Georgian compound 'ერთ-ერთი' must retain hyphen: {out_ka}"
    assert "ვაჟა-ფშაველა" in out_ka
    assert "სულხან-საბა" in out_ka
    assert "ნელ-ნელა" in out_ka


def test_pdf_georgian_paragraph_preservation_and_soft_wrap_rejoining():
    raw_ka_page = (
        "— 18 —\n\n"
        "საქარ-\nთველოს ისტორია მდიდარია\n"
        "და მრავალსაუკუნოვანი კულტურით\n"
        "გამოირჩევა მსოფლიოში.\n\n"
        "მეორე აბზაცი ცალკე რჩება\n"
        "და რბილად ერთიანდება მომდევნო ხაზთან."
    )
    cleaned = clean_page_text(raw_ka_page)
    assert "— 18 —" not in cleaned
    paras = [p for p in cleaned.split("\n\n") if p.strip()]
    assert len(paras) == 2, f"Expected 2 Georgian paragraphs preserved, got {len(paras)}: {paras}"
    assert "საქართველოს ისტორია მდიდარია და მრავალსაუკუნოვანი კულტურით გამოირჩევა მსოფლიოში." == paras[0]
    assert "მეორე აბზაცი ცალკე რჩება და რბილად ერთიანდება მომდევნო ხაზთან." == paras[1]


def test_pdf_scanned_page_detection_metadata_keeps_bookdata_schema_intact(tmp_path, monkeypatch):
    import app.pdf_processor as pp

    pages_raw = [
        "Chapter 1",  # Short clean digital heading -> NOT scanned
        "This is a full digital text page with plenty of narrative prose for audio synthesis and reading.",
        "",  # Scanned image-only page (empty text stream) -> NEEDS OCR
        "   14   ",  # Scanned page with only a stray page number -> NEEDS OCR
        "Bad \ufffd\ufffd\ufffd\ufffd broken font encoding",  # Garbled CMap -> NEEDS OCR
    ]
    diag = detect_scanned_pdf_pages(pages_raw)
    assert diag["scanned_page_indices"] == [2, 3, 4]
    assert diag["needs_ocr_pages"] == [3, 4, 5]
    assert diag["is_primarily_scanned"] is True

    class FakePage:
        def __init__(self, text):
            self._text = text
        def extract_text(self):
            return self._text
        def get(self, _k, default=None):
            return default

    class FakeReader:
        def __init__(self, _path):
            self.metadata = {"/Title": "Hybrid Book", "/Author": "Test Author"}
            self.outline = []
            self.pages = [FakePage(t) for t in pages_raw]

    monkeypatch.setattr(pp, "PdfReader", FakeReader)
    book = extract_pdf_data(tmp_path / "hybrid.pdf")
    assert getattr(book, "scanned_page_indices") == [2, 3, 4]
    assert getattr(book, "needs_ocr_pages") == [3, 4, 5]
    # BookData Pydantic schema & JSON dump remain 100% untouched
    dumped = book.model_dump()
    assert "scanned_page_indices" not in dumped
    assert "needs_ocr_pages" not in dumped
    assert json.loads(book.model_dump_json())["title"] == "Hybrid Book"


# ---------------------------------------------------------------------------
# 6. Georgian + English Post-OCR Homoglyph, Margin-Noise, Quote & Seam Repair
# ---------------------------------------------------------------------------
def test_clean_ocr_text_artifacts_repairs_ka_homoglyphs_and_preserves_english():
    mixed = (
        "სaქართველო და ქალაქoბა მeგობრებთან ერთად საcხოვრებელ მoeდანზე.\n"
        "საქართველo, eნa, oჯახი, cხოვრება, aდამიანი და სoფeლი.\n"
        "In English, API, OCR, PDF, DNA, hello, 2026, cat, ocean, cafe, OpenAI, CEO, CEOში, e.g., i.e., and Google-ის stay exact!\n"
        "5 + 3 = 8. ჳ ჴ ჵ."
    )
    cleaned = clean_ocr_text_artifacts(mixed, lang="auto")
    assert "საქართველო" in cleaned
    assert "ქალაქობა" in cleaned
    assert "მეგობრებთან" in cleaned
    assert "საცხოვრებელ" in cleaned
    assert "მოედანზე" in cleaned
    # Word-edge (leading & trailing) Latin homoglyphs attached to Georgian words
    assert "საქართველო, ენა, ოჯახი, ცხოვრება, ადამიანი და სოფელი." in cleaned, f"Word-edge homoglyph repair failed: {cleaned}"
    # Pure English words, abbreviations, numbers, inflected proper nouns, acronyms, math & historical Georgian untouched!
    assert "In English, API, OCR, PDF, DNA, hello, 2026, cat, ocean, cafe, OpenAI, CEO, CEOში, e.g., i.e., and Google-ის stay exact!" in cleaned
    assert "5 + 3 = 8. ჳ ჴ ჵ." in cleaned


def test_clean_ocr_text_artifacts_fixes_spacing_quotes_margins_and_seam_duplicates():
    noisy = (
        "|\n"
        "|  ,, ქართული სიტყვა \" არის ძლიერი , მაგრამ ზუსტი !  |\n"
        "l   მეორე სტრიქონი გრძელდება აქ .   l\n"
        "მეორე სტრიქონი გრძელდება აქ.\n"
        "Chapter 1\n"
        "1. First numbered item stays intact."
    )
    cleaned = clean_ocr_text_artifacts(noisy, lang="ka")
    assert "„ქართული სიტყვა“ არის ძლიერი, მაგრამ ზუსტი!" in cleaned
    assert cleaned.count("მეორე სტრიქონი გრძელდება აქ.") == 1, f"Duplicate seam line must be collapsed: {cleaned}"
    assert "|" not in cleaned
    assert "Chapter 1" in cleaned
    assert "1. First numbered item stays intact." in cleaned

    # clean_georgian_ocr_and_transcript preserves ერთ-ერთი while joining საქარ-\nთველო
    ka_hyphen = "საქარ-\nთველო ერთ-\nერთი მთავარი ქვეყანაა ."
    ka_cleaned = clean_georgian_ocr_and_transcript(ka_hyphen)
    assert "საქართველო" in ka_cleaned
    assert "ერთ-ერთი" in ka_cleaned
    assert "ქვეყანაა." in ka_cleaned


# ---------------------------------------------------------------------------
# 7. Deterministic OCR Image-Bytes SHA-256 Bounded LRU Cache
# ---------------------------------------------------------------------------
def test_ocr_sha256_lru_cache_hit_and_eviction(monkeypatch):
    import app.transcription_engine as te

    clear_ocr_cache()

    def _make_text_jpeg(seed_y: int) -> bytes:
        img = Image.new("RGB", (320, 240), color=(248, 248, 248))
        draw = ImageDraw.Draw(img)
        for y in range(30 + seed_y, 210, 22):
            draw.rectangle([25, y, 295, y + 5], fill=(15, 15, 15))
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=88)
        return buf.getvalue()

    calls = {"count": 0}

    def fake_tess_ocr(_img, lang="eng"):
        calls["count"] += 1
        return "This is a clear printed English book page for cache verification."

    fake_tess = SimpleNamespace(image_to_string=fake_tess_ocr)
    monkeypatch.setattr(te, "genai", None)
    monkeypatch.setattr(te, "pytesseract", fake_tess)
    monkeypatch.setattr(te, "enhance_page_image", lambda im: im)
    monkeypatch.setattr(te, "refine_english_with_small_model", lambda text, task="ocr_repair": text)
    monkeypatch.setattr(te, "load_active_pack", lambda _l: {"enabled": False, "items": []})

    img_bytes = _make_text_jpeg(0)
    r1 = transcribe_image_bytes(img_bytes, language="en", force_engine="tesseract")
    assert r1["success"] is True
    assert r1["cached"] is False
    assert calls["count"] == 1

    # Second identical call hits SHA-256 LRU cache immediately (<5ms) with 0 extra OCR calls
    t0 = time.perf_counter()
    r2 = transcribe_image_bytes(img_bytes, language="en", force_engine="tesseract")
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert r2["success"] is True
    assert r2["cached"] is True
    assert r2["text"] == r1["text"]
    assert calls["count"] == 1, "Cache hit must NEVER re-invoke Tesseract/Vision LLM"
    assert elapsed_ms < 50.0

    stats = get_ocr_cache_stats()
    assert stats["hits"] == 1
    assert stats["misses"] == 1
    assert stats["size"] == 1
    assert stats["max_entries"] == OCR_CACHE_MAX_ENTRIES

    # Different language parameter must NOT reuse the English cache entry
    r3 = transcribe_image_bytes(img_bytes, language="ka", force_engine="tesseract")
    assert r3["cached"] is False
    assert calls["count"] == 2

    # Bounded LRU eviction check (never exceeds OCR_CACHE_MAX_ENTRIES)
    for i in range(OCR_CACHE_MAX_ENTRIES + 8):
        te._ocr_cache_put((f"hash_{i}", "en", "tesseract", "", ""), {"success": True, "text": f"page {i}", "engine": "tesseract-local"})
    assert get_ocr_cache_stats()["size"] == OCR_CACHE_MAX_ENTRIES
    clear_ocr_cache()


# ---------------------------------------------------------------------------
# 8. static/scanner.js Syntax + Resize, Concurrency, AbortController, rAF & Memory Invariants
# ---------------------------------------------------------------------------
def test_scanner_js_syntax_and_runtime_invariants():
    node_bin = _find_node_bin()
    scanner_path = REPO_ROOT / "static" / "scanner.js"

    # 1. Strict Node syntax check
    chk = subprocess.run([node_bin, "--check", str(scanner_path)], capture_output=True, text=True, check=False)
    assert chk.returncode == 0, f"node --check static/scanner.js failed: {chk.stderr}"

    # 2. Functional runtime verification in Node for resize/compression, AbortController, rAF, concurrency & memory cleanup
    probe_script = r"""
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const createdCanvases = [];
const revokedUrls = [];
let urlSeq = 0;
let bitmapClosed = 0;
let rafCalls = 0;
let cancelRafCalls = 0;
let lastOrientationOpt = null;

function makeMockCanvas() {
  const c = {
    width: 0,
    height: 0,
    lastQuality: null,
    lastMime: null,
    getContext() {
      return {
        fillStyle: '',
        imageSmoothingEnabled: true,
        imageSmoothingQuality: 'high',
        fillRect() {},
        save() {},
        translate() {},
        rotate() {},
        drawImage() {},
        restore() {},
        createImageData: (w, h) => ({ data: new Uint8ClampedArray(w * h * 4) }),
        putImageData() {},
        getImageData: (x, y, w, h) => ({ data: new Uint8ClampedArray(w * h * 4) }),
      };
    },
    toBlob(cb, mime, quality) {
      c.lastMime = mime;
      c.lastQuality = quality;
      cb({ size: 120000, type: mime });
    },
    toDataURL(mime, quality) {
      c.lastMime = mime;
      c.lastQuality = quality;
      return `data:${mime};base64,AAAA`;
    },
  };
  createdCanvases.push(c);
  return c;
}

const domMap = {
  scanBar: { style: {} },
  scanPct: { textContent: '' },
  scanStatus: { textContent: '' },
  scanLog: { children: [], scrollHeight: 100, scrollTop: 0, appendChild(n) { this.children.push(n); } },
  scanShell: { innerHTML: '' },
  scanModal: { classList: { add() {}, remove() {} } },
};

global.document = {
  getElementById: (id) => domMap[id] || null,
  createElement: (tag) => (tag === 'canvas' ? makeMockCanvas() : { className: '', textContent: '', style: {} }),
  createDocumentFragment: () => ({ children: [], appendChild(n) { this.children.push(n); } }),
  querySelector: () => null,
  head: { appendChild() {} },
  body: { appendChild() {} },
};
global.URL = {
  createObjectURL: () => `blob:mock-${++urlSeq}`,
  revokeObjectURL: (u) => revokedUrls.push(u),
};
global.createImageBitmap = async (_blob, opts) => {
  lastOrientationOpt = opts && opts.imageOrientation;
  return {
    width: 4000,
    height: 3000,
    close() { bitmapClosed++; },
  };
};
global.window = {
  createImageBitmap: global.createImageBitmap,
  addEventListener() {},
  EngbotCore: { cleanVerbatim: (t) => t, detectLanguage: () => 'en', providerOutputComplete: () => true },
};
global.localStorage = { getItem: () => '', setItem() {}, removeItem() {} };
global.location = { hostname: 'localhost', protocol: 'http:' };
const pendingRafs = new Map();
let rafSeq = 0;
global.requestAnimationFrame = (cb) => {
  rafCalls++;
  const id = ++rafSeq;
  pendingRafs.set(id, cb);
  return id;
};
global.cancelAnimationFrame = (id) => {
  cancelRafCalls++;
  pendingRafs.delete(id);
};

const scanner = require(path.resolve('static/scanner.js'));

(async () => {
  // 1. Constants & exports intact
  assert.equal(scanner._UPLOAD_MAX_EDGE, 2048);
  assert.equal(scanner._UPLOAD_JPEG_QUALITY, 0.88);
  assert.equal(scanner._CONCURRENCY, 2);
  for (const fn of ['open', 'close', 'render', 'runScan', 'stopScan', 'transcribeBlob', 'prepareUploadImage', 'parsePageViaServer', 'clearPages']) {
    assert.equal(typeof scanner[fn], 'function', `Missing export: ${fn}`);
  }

  // 2. prepareUploadImage caps 4000x3000 -> 2048x1536, EXIF-safe, JPEG 0.88, and frees canvas + bitmap
  const prepared = await scanner.prepareUploadImage({ size: 8_000_000 });
  assert.equal(lastOrientationOpt, 'from-image', 'Must preserve EXIF orientation via imageOrientation: from-image');
  assert.equal(prepared.width, 2048);
  assert.equal(prepared.height, 1536);
  assert.equal(prepared.quality, 0.88);
  assert.match(prepared.dataUrl, /^data:image\/jpeg;base64,/);
  assert.equal(bitmapClosed, 1, 'ImageBitmap must be closed in finally');
  assert.equal(createdCanvases.length, 1);
  assert.equal(createdCanvases[0].width, 0, 'Upload canvas width must be zeroed after encode');
  assert.equal(createdCanvases[0].height, 0, 'Upload canvas height must be zeroed after encode');

  // 3. AbortController cancellation via stopScan()
  const ac = new AbortController();
  scanner._state.abortController = ac;
  scanner._state.cancel = false;
  scanner.stopScan();
  assert.equal(scanner._state.cancel, true);
  assert.equal(ac.signal.aborted, true, 'stopScan must abort active AbortController');
  assert.equal(scanner._state.abortController, null);

  // 4. 50-page URL.createObjectURL revocation via clearPages() (zero leaked object URLs)
  for (let i = 0; i < 50; i++) {
    scanner._state.pages.push({ id: 'p_' + i, blob: {}, url: URL.createObjectURL({}), rotation: 0, text: '', status: 'queued' });
  }
  scanner.clearPages();
  assert.equal(scanner._state.pages.length, 0);
  assert.equal(revokedUrls.length, 50, 'All 50 object URLs must be revoked on clearPages');

  // 5. Source-level invariants: rAF progress scheduling + DocumentFragment + AbortSignal.any + /api/parse-page
  const src = fs.readFileSync(path.resolve('static/scanner.js'), 'utf8');
  assert.match(src, /requestAnimationFrame\(flushProgressDom\)/);
  assert.match(src, /createDocumentFragment/);
  assert.match(src, /AbortController/);
  assert.match(src, /\/api\/parse-page/);
  console.log('SCANNER_JS_INVARIANTS_OK');
})().catch((err) => {
  console.error(err);
  process.exit(1);
});
"""
    proc = subprocess.run(
        [node_bin, "-e", probe_script],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"scanner.js runtime invariants failed:\nSTDOUT: {proc.stdout}\nSTDERR: {proc.stderr}"
    assert "SCANNER_JS_INVARIANTS_OK" in proc.stdout
