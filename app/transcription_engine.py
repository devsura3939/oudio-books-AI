# -*- coding: utf-8 -*-
import hashlib
import io
import os
import re
import threading
from collections import OrderedDict
from contextlib import nullcontext
from typing import Optional, Dict, Any, Tuple

try:
    from google import genai
    from google.genai import types
except ImportError:
    genai = None
    types = None

try:
    import speech_recognition as sr
except ImportError:
    sr = None

try:
    from pydub import AudioSegment
except ImportError:
    AudioSegment = None

try:
    import pytesseract
except ImportError:
    pytesseract = None

from PIL import Image
from app.text_integrity import clean_verbatim, normalize_language, detect_language, vision_prompt
from app.image_processor import (
    DEFAULT_MAX_EDGE,
    apply_exif_orientation,
    clamp_image_dimensions,
    count_text_line_bands,
    enhance_page_image,
    image_to_jpeg_bytes,
    score_image_sharpness,
    is_blank_page_image,
)
from app.training_engine import load_active_pack, apply_pack
from app.english_linguistics import clean_english_ocr, score_english_text
from app.runtime_guard import (
    CLOUD_API_BULKHEAD, FFMPEG_BULKHEAD, GEMINI_CIRCUIT_BREAKER,
    get_sync_http_client, get_genai_client,
)


# ---------------------------------------------------------------------------
# Fast Deterministic OCR Image-Bytes SHA-256 Bounded LRU Cache (works without Redis)
# ---------------------------------------------------------------------------
OCR_CACHE_MAX_ENTRIES = 128
_OCR_LRU_CACHE: "OrderedDict[Tuple[str, str, str, str, str], Dict[str, Any]]" = OrderedDict()
_OCR_CACHE_LOCK = threading.Lock()
_OCR_CACHE_STATS: Dict[str, int] = {"hits": 0, "misses": 0}


def clear_ocr_cache() -> None:
    """Clear the in-process OCR SHA-256 LRU cache and reset counters."""
    with _OCR_CACHE_LOCK:
        _OCR_LRU_CACHE.clear()
        _OCR_CACHE_STATS["hits"] = 0
        _OCR_CACHE_STATS["misses"] = 0


def get_ocr_cache_stats() -> Dict[str, int]:
    """Return telemetry for the deterministic OCR SHA-256 LRU cache."""
    with _OCR_CACHE_LOCK:
        return {
            "size": len(_OCR_LRU_CACHE),
            "max_entries": OCR_CACHE_MAX_ENTRIES,
            "hits": _OCR_CACHE_STATS["hits"],
            "misses": _OCR_CACHE_STATS["misses"],
        }


def _make_ocr_cache_key(
    image_bytes: bytes,
    lang: str,
    force_engine: str,
    force_model: Optional[str],
    hint: Optional[str],
) -> Tuple[str, str, str, str, str]:
    digest = hashlib.sha256(image_bytes).hexdigest()
    return (
        digest,
        lang,
        force_engine,
        (force_model or "").strip().lower(),
        (hint or "").strip(),
    )


def _ocr_cache_get(key: Tuple[str, str, str, str, str]) -> Optional[Dict[str, Any]]:
    with _OCR_CACHE_LOCK:
        entry = _OCR_LRU_CACHE.get(key)
        if entry is None:
            _OCR_CACHE_STATS["misses"] += 1
            return None
        _OCR_LRU_CACHE.move_to_end(key)
        _OCR_CACHE_STATS["hits"] += 1
        out = dict(entry)
        out["cached"] = True
        return out


def is_cacheable_ocr(value: Any) -> bool:
    """Cache usable visual evidence, with review suggestions kept alongside it."""
    return (
        isinstance(value, dict)
        and bool(value.get("success") and str(value.get("text") or "").strip())
        and value.get("engine") not in ("safe-fallback", "none", "busy", "blank-page")
        and value.get("status") != "needs_rescan"
    )


def _ocr_cache_put(key: Tuple[str, str, str, str, str], value: Dict[str, Any]) -> None:
    if not is_cacheable_ocr(value):
        return
    stored = dict(value)
    stored["cached"] = False
    with _OCR_CACHE_LOCK:
        _OCR_LRU_CACHE[key] = stored
        _OCR_LRU_CACHE.move_to_end(key)
        while len(_OCR_LRU_CACHE) > OCR_CACHE_MAX_ENTRIES:
            _OCR_LRU_CACHE.popitem(last=False)


# ---------------------------------------------------------------------------
# Georgian + English Post-OCR Glyph, Homoglyph & Artifact Repair
# ---------------------------------------------------------------------------
_KA_EMBEDDED_HOMOGLYPH_MAP = {
    "a": "ა", "A": "ა",
    "o": "ო", "O": "ო",
    "e": "ე", "E": "ე",
    "c": "ც", "C": "ც",
    # Visually identical Cyrillic lookalikes flanked by Mkhedruli
    "\u0430": "ა", "\u0410": "ა",
    "\u043E": "ო", "\u041E": "ო",
    "\u0435": "ე", "\u0415": "ე",
    "\u0441": "ც", "\u0421": "ც",
}
_KA_EMBEDDED_HOMOGLYPH_RE = re.compile(
    r'(?<=[\u10D0-\u10FA])([aoecAOEC\u0430\u0410\u043E\u041E\u0435\u0415\u0441\u0421]{1,2})(?=[\u10D0-\u10FA])'
)
_KA_MIXED_TOKEN_RE = re.compile(
    r'(?<![A-Za-z\u10A0-\u10FF\u1C90-\u1CBF\u0400-\u04FF])'
    r'[A-Za-z\u10D0-\u10FA\u0400-\u04FF]{2,}'
    r'(?![A-Za-z\u10A0-\u10FF\u1C90-\u1CBF\u0400-\u04FF])'
)
_KA_PIPE_IN_WORD_RE = re.compile(r'(?<=[\u10D0-\u10FA])\|(?=[\u10D0-\u10FA])')


def _repair_ka_homoglyph_token(m: re.Match) -> str:
    """
    Convert leading, interior, AND trailing Latin/Cyrillic homoglyphs (a/o/e/c) attached
    to a Georgian Mkhedruli word (e.g. 'საქართველo' -> 'საქართველო', 'eნa' -> 'ენა').
    Strictly leaves pure English words, acronyms ('API', 'OCR', 'CEO', 'CEOში'), and
    tokens with non-homoglyph Latin letters ('Oracleში', 'Google-ის') completely untouched.
    """
    tok = m.group(0)
    has_ka = False
    has_homoglyph = False
    for ch in tok:
        if "\u10D0" <= ch <= "\u10FA":
            has_ka = True
        elif ch in _KA_EMBEDDED_HOMOGLYPH_MAP:
            has_homoglyph = True
        else:
            # Any non-Mkhedruli, non-homoglyph letter (b/d/f/g/h/i/j/k/l/m/n/p/q/r/s/t/u/v/w/x/y/z) -> abort token repair
            return tok
    if not (has_ka and has_homoglyph):
        return tok
    # Guard uppercase Latin acronyms attached without hyphen (e.g. 'CEOში', 'EAში')
    if re.search(r'[A-Z]{2,}', tok):
        return tok
    return "".join(_KA_EMBEDDED_HOMOGLYPH_MAP.get(ch, ch) for ch in tok)

_KA_COMPOUND_HYPHEN_PAIRS = (
    ("ერთ", "ერთ"),
    ("ვაჟა", "ფშაველ"),
    ("სულხან", "საბ"),
    ("სამცხე", "ჯავახეთ"),
    ("დედ", "მამ"),
    ("და", "ძმ"),
    ("ცოლ", "ქმ"),
    ("ქალ", "ვაჟ"),
    ("დიდ", "პატარ"),
    ("მთა", "ბარ"),
    ("დღე", "ღამ"),
    ("სახლ", "კარ"),
    ("წერა", "კითხვ"),
    ("ჭექა", "ქუხილ"),
    ("ბედ", "იღბ"),
    ("აქა", "იქ"),
    ("აქეთ", "იქით"),
    ("თავ", "თავ"),
    ("ნელ", "ნელ"),
    ("ცალ", "ცალ"),
    ("გზა", "კვალ"),
    ("სახელ", "გვარ"),
)


def _rejoin_ka_hyphen(m: re.Match) -> str:
    left, right = m.group(1), m.group(2)
    if right in ("ო", "მეთქი", "თქო"):
        return f"{left}-{right}"
    for p_left, p_right in _KA_COMPOUND_HYPHEN_PAIRS:
        if left == p_left and right.startswith(p_right):
            return f"{left}-{right}"
    if 3 <= len(left) <= 6 and (right == left or right.startswith(left)):
        return f"{left}-{right}"
    return f"{left}{right}"


def clean_ocr_text_artifacts(text: str, lang: str = "auto") -> str:
    """
    Deterministic Georgian + English post-OCR glyph, homoglyph, margin-noise & seam repair:
    - Repairs Latin/Cyrillic homoglyphs embedded strictly INSIDE Georgian Mkhedruli words
      (a->ა, o->ო, e->ე, c->ც ONLY when flanked by Mkhedruli letters — never touching English words!)
    - Repairs stray pipe '|' / 'l' / '1' OCR noise at page margins
    - Fixes OCR spacing before punctuation (, . ; : ? !) and broken Georgian quotation marks
    - Deduplicates repeated scan lines at page seams
    Preserves verbatim content, real English words, operators (e.g. '5 + 3 = 8.'), and historical Georgian.
    """
    if not text or not isinstance(text, str):
        return text or ""

    t = clean_verbatim(text)
    if not t:
        return ""

    # 1. Strip invisible zero-width chars and stray Arabic Presentation Forms
    t = re.sub(r'[\u200B-\u200D\uFEFF\uFB50-\uFDFF\uFE70-\uFEFE]', '', t)

    # 2. Repair Latin/Cyrillic homoglyphs attached to (leading/interior/trailing) Georgian Mkhedruli words
    if re.search(r'[\u10D0-\u10FA]', t):
        t = _KA_MIXED_TOKEN_RE.sub(_repair_ka_homoglyph_token, t)
        t = _KA_EMBEDDED_HOMOGLYPH_RE.sub(
            lambda m: "".join(_KA_EMBEDDED_HOMOGLYPH_MAP.get(ch, ch) for ch in m.group(1)),
            t,
        )
        t = _KA_PIPE_IN_WORD_RE.sub("ი", t)

    # 3. Strip stray pipe '|' / 'l' / '1' OCR noise at page margins & deduplicate seam lines
    raw_lines = t.splitlines()
    cleaned_lines = []
    prev_norm_line = ""
    prev_was_blank = False

    for line in raw_lines:
        if not line.strip():
            cleaned_lines.append("")
            prev_was_blank = True
            continue

        s = line
        # Drop pure vertical-bar / broken-border margin artifact lines
        if re.fullmatch(r'[ \t]*[|¦]+[ \t]*', s):
            continue

        # Leading margin scan-border artifacts: "| Text", "|| საქართველო", "l   Text", "1   საქართველო", "l საქართველო"
        s = re.sub(r'^[ \t]*[|¦]{1,3}[ \t]+', '', s)
        s = re.sub(r'^[ \t]*[l1][ \t]{2,}(?=[A-Z\u10A0-\u10FF\u1C90-\u1CBF])', '', s)
        s = re.sub(r'^[ \t]*l[ \t]+(?=[\u10A0-\u10FF\u1C90-\u1CBF])', '', s)

        # Trailing margin scan-border artifacts: "text. |", "text   l", "text   1", "ქართული l"
        s = re.sub(r'[ \t]+[|¦]{1,3}[ \t]*$', '', s)
        s = re.sub(r'(?<=\S)[ \t]{2,}[l1][ \t]*$', '', s)
        s = re.sub(r'(?<=[\u10A0-\u10FF\u1C90-\u1CBF.,;:!?])[ \t]+l[ \t]*$', '', s)

        # Normalize per-line punctuation spacing BEFORE seam deduplication so "აქ ." matches "აქ."
        s = re.sub(r'[ \t]+([,.;:!?])', r'\1', s)
        s = re.sub(r'[ \t]{2,}', ' ', s)
        s = s.strip()
        if not s:
            continue

        # Deduplicate repeated scan lines at page seams (protect short refrains < 12 chars)
        norm_line = re.sub(r'\s+', ' ', s).casefold()
        if prev_norm_line and norm_line == prev_norm_line:
            if (not prev_was_blank and len(norm_line) >= 12) or (prev_was_blank and len(norm_line) >= 24):
                # Also drop the extra blank line if it sat only between the duplicate seam lines
                if prev_was_blank and cleaned_lines and cleaned_lines[-1] == "":
                    cleaned_lines.pop()
                prev_was_blank = False
                continue

        cleaned_lines.append(s)
        prev_norm_line = norm_line
        prev_was_blank = False

    t = "\n".join(cleaned_lines)
    t = re.sub(r'\n{3,}', '\n\n', t)

    # 4. Fix broken Georgian quotation marks when Georgian prose is present
    has_ka = bool(re.search(r'[\u10A0-\u10FF\u1C90-\u1CBF]', t))
    if has_ka and (normalize_language(lang) == "ka" or detect_language(t) == "ka"):
        # Double-comma OCR opener: ,,სიტყვა“ or ,,სიტყვა" -> „სიტყვა“
        t = re.sub(r'(^|[\s(\[])(?:,,)[ \t]*([\u10A0-\u10FF\u1C90-\u1CBF])', r'\1„\2', t)
        # Close unmatched Georgian opening quote when OCR produced straight/right quote BEFORE trimming inner spaces
        t = re.sub(r'„([^„“"\n]{1,240})["”](?=[\s)\].,!?;:]|$)', r'„\1“', t)
        # Normalize guillemets around Georgian spans
        t = re.sub(r'«[ \t]*([\u10A0-\u10FF\u1C90-\u1CBF][^«»\n]{0,240}?)[ \t]*»', r'„\1“', t)
        # Stray horizontal space immediately inside Georgian quotes
        t = re.sub(r'„[ \t]+', '„', t)
        t = re.sub(r'[ \t]+“', '“', t)

    # 5. Clean OCR spacing artifacts before punctuation & collapse excess horizontal spaces
    t = re.sub(r',\.', '.', t)
    t = re.sub(r';\.', ';', t)
    t = re.sub(r':\.', ':', t)
    t = re.sub(r',\s*,+', ',', t)
    t = re.sub(r'[ \t]+([,.;:!?])', r'\1', t)
    t = re.sub(r'[ \t]{2,}', ' ', t)
    return t.strip()


def clean_georgian_ocr_and_transcript(text: str) -> str:
    """
    Deterministic Georgian OCR & speech-transcription cleanup:
    - Rejoins soft-hyphenated line wraps inside Georgian words (preserving compounds like ერთ-ერთი)
    - Repairs Latin/Cyrillic homoglyphs embedded inside Georgian words & margin/quote artifacts
    - Strips stray Arabic Presentation Forms / zero-width / control noise from scanners
    - Cleans broken double punctuation (',.' / ';.' / ':.') and excess horizontal spaces
    Preserves verbatim Georgian wording without paraphrasing.
    """
    if not text or not isinstance(text, str):
        return text or ""
    t = clean_verbatim(text)
    # Strip invisible zero-width chars and stray Arabic Presentation Forms / CJK OCR artifacts
    t = re.sub(r'[\u200B-\u200D\uFEFF\uFB50-\uFDFF\uFE70-\uFEFE]', '', t)
    # Rejoin Georgian words split with a hyphen across line breaks (preserving compounds like ერთ-ერთი)
    t = re.sub(
        r'([\u10A0-\u10FF\u1C90-\u1CBF]+)[-\u00AD\u2010\u2011][ \t]*\n+[ \t]*([\u10A0-\u10FF\u1C90-\u1CBF]+)',
        _rejoin_ka_hyphen,
        t,
    )
    t = clean_ocr_text_artifacts(t, lang="ka")
    return t.strip()


def refine_georgian_with_kona(text: str, task: str = "audio_punctuation") -> str:
    """
    Natively refines Georgian text using server-side tbilisi-ai-lab/kona2-small-3.8B:
    - 'audio_punctuation': Restores punctuation, capitalization, and sentence breaks from raw speech recognition.
    - 'ocr_repair': Repairs OCR character confusions (გ/ვ, ც/ძ/წ) and rejoins line breaks/hyphens.
    Preserves exact verbatim content. Gracefully falls back to deterministic cleanup if Kona2 is unreachable.
    """
    if not text or not text.strip():
        return text
    if not re.search(r'[\u10A0-\u10FF]', text):
        return text

    cleaned_in = clean_georgian_ocr_and_transcript(text)

    system_prompts = {
        "audio_punctuation": (
            "შენ ხარ ქართული მეტყველების ტრანსკრიფციის რედაქტორი. დაუსვი სასვენი ნიშნები (წერტილი, მძიმე, კითხვის ნიშანი, ბრჭყალები „“), "
            "გაასწორე სიტყვების შეერთება-გაყოფა, ოღონდ არ შეცვალო ნათქვამი სიტყვები. გამოიტანე მხოლოდ გასწორებული ტექსტი."
        ),
        "ocr_repair": (
            "შენ ხარ ქართული ნაბეჭდი წიგნების OCR რედაქტორი. შეასწორე ოპტიკური ამოცნობის ხარვეზები: "
            "გააერთიანე სტრიქონის ბოლოში გადატანილი სიტყვები (დეფისები), გაასწორე OCR-ის მიერ არეული ასოები (გ/ვ, ც/ძ/წ, თ/ტ, კ/ქ) და სასვენი ნიშნები. "
            "არ შეცვალო წიგნის დედანი და არ გაურიო ლათინური ან კირილიცის ასოები. გამოიტანე მხოლოდ გასწორებული ტექსტი."
        ),
    }
    sys_prompt = system_prompts.get(task, system_prompts["audio_punctuation"])
    try:
        from app.runtime_guard import is_testing_env
        if not is_testing_env():
            from app.ollama_client import DEFAULT_OLLAMA_NUM_CTX, ollama_chat
            cand, _ = ollama_chat(
                [
                    {"role": "system", "content": sys_prompt},
                    {"role": "user", "content": cleaned_in},
                ],
                language="ka",
                task_type="ocr_repair",
                priority="express",
                temperature=0.1,
                max_tokens=min(1536, max(256, len(cleaned_in) * 2)),
                num_ctx=DEFAULT_OLLAMA_NUM_CTX,
                think=False,
                timeout=35.0,
                wait_timeout=2.0,
            )
            if cand and re.search(r'[\u10A0-\u10FF]', cand):
                return clean_georgian_ocr_and_transcript(cand)
    except Exception as e:
        print(f"[transcription_engine] kona2 refinement skipped: {e}")
    return cleaned_in


def _media_text(text: str) -> str:
    """Unwrap only a surrounding fence and recognize the provider's empty sentinel."""
    result = clean_verbatim(text or "")
    fence = re.fullmatch(r"```[\w-]*\n(.*?)\n?```", result, re.S)
    if fence:
        result = fence.group(1).strip()
    if re.fullmatch(r"(?:\[\[NO_(?:TEXT|SPEECH)\]\]|\s*\[\[UNCLEAR\]\]\s*)", result, re.I):
        return ""
    return result


def _gemini_media(data: bytes, mime_type: str, prompt: str, key: Optional[str], model: str) -> str:
    """Choose one transport per attempt. Reuse clients and share quota backoff."""
    if not key or GEMINI_CIRCUIT_BREAKER.is_open(key, model):
        return ""
    try:
        with CLOUD_API_BULKHEAD.acquire(timeout=2.0) as acquired:
            if not acquired:
                return ""
            if genai is not None and types is not None:
                response = get_genai_client(genai, key, timeout_ms=15000).models.generate_content(
                    model=model,
                    contents=[types.Part.from_bytes(data=data, mime_type=mime_type), prompt],
                    config={"temperature": 0.0, "max_output_tokens": 8192},
                )
                candidates = getattr(response, "candidates", None) or []
                if not candidates or str(getattr(candidates[0], "finish_reason", "")).split(".")[-1] != "STOP":
                    return ""
                return _media_text(getattr(response, "text", "") or "")

            import base64
            response = get_sync_http_client().post(
                f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                headers={"x-goog-api-key": key},
                json={
                    "contents": [{"parts": [
                        {"text": prompt},
                        {"inlineData": {"mimeType": mime_type, "data": base64.b64encode(data).decode("ascii")}},
                    ]}],
                    "generationConfig": {"temperature": 0.0, "maxOutputTokens": 8192},
                },
                timeout=15.0,
            )
            if response.status_code != 200:
                GEMINI_CIRCUIT_BREAKER.record_failure(key, model, status_code=response.status_code,
                                                      response_text=getattr(response, "text", ""))
                return ""
            candidates = response.json().get("candidates") or []
            if candidates and candidates[0].get("finishReason") == "STOP":
                parts = candidates[0].get("content", {}).get("parts", [])
                return _media_text("".join(part.get("text", "") for part in parts if not part.get("thought")))
    except Exception as error:
        GEMINI_CIRCUIT_BREAKER.record_failure(key, model, error=error)
        # Provider exceptions may include request URLs or payload details.
        print(f"[transcription_engine] Gemini media request failed ({type(error).__name__})")
    return ""


def _estimate_ocr_quality(text: str, lang: str = "auto") -> float:
    """Measure script, readable words and OCR noise. This is a routing heuristic."""
    text = _media_text(text)
    if not text:
        return 0.0
    if re.fullmatch(r"(?:[0-9]{1,5}|[IVXLCDM]{1,8})[.]?", text):
        return 0.92
    letters = [char for char in text if char.isalpha()]
    if not letters:
        return 0.0
    georgian = sum(bool(re.fullmatch(r"[\u10A0-\u10FF\u1C90-\u1CBF]", char)) for char in letters)
    latin = sum(char.isascii() for char in letters)
    supported = (georgian if lang == "ka" else latin if lang == "en" else georgian + latin) / len(letters)
    junk = len(re.findall(r"[^\w\s.,:;!?\"'()\[\]„“”«»\-—–…+=$%&/]", text))
    words = re.findall(r"[^\W\d_]+", text, re.UNICODE)
    one_letter = sum(len(word) == 1 and word.lower() not in ("i", "a") for word in words)
    vowel_less_ka = sum(bool(re.search(r"[ა-ჰ]", word)) and not re.search(r"[აეიოუ]", word) for word in words)
    repeated = max((len(re.findall(r"[^\W\d_]+", match.group(0))) for match in
                    re.finditer(r"\b([^\W\d_]+)(?:\s+\1){3,}\b", text, re.I)), default=0)
    score = supported - min(0.40, junk / max(10, len(text)) * 3)
    score -= min(0.45, (one_letter + vowel_less_ka) / max(1, len(words)))
    if repeated:
        score -= 0.35
    if "[[UNCLEAR]]" in text or "\ufffd" in text:
        score -= 0.18
    if lang != "ka" and latin > georgian and len(words) >= 8:
        score = min(score, 0.45 + 0.55 * score_english_text(text))
    return round(max(0.0, min(1.0, score)), 3)


def _audio_result(raw: str, lang: str, engine: str, *, polish: bool = False) -> Dict[str, Any]:
    raw = _media_text(raw)
    detected = detect_language(raw)
    text = raw
    if polish and 24 <= len(raw) <= 1200 and lang == detected == "ka" and not re.search(r"[.!?჻…]", raw):
        candidate = refine_georgian_with_kona(raw, task="audio_punctuation")
        # Contractions, hyphenated words, numbers and repetitions are part of the transcript.
        signature = lambda value: re.findall(r"\w+(?:['’-]\w+)*", value.casefold().replace("’", "'"))
        number_tokens = lambda value: re.findall(r"\d+(?:[.,:]\d+)*", value)
        if signature(raw) == signature(candidate) and number_tokens(raw) == number_tokens(candidate):
            text = candidate
            if text != raw:
                engine += "+punctuation"
    warning = None
    if "[[UNCLEAR]]" in text:
        warning = "Some speech was unclear. Review the marked spans."
    elif lang != "auto" and detected != "auto" and lang != detected:
        warning = "The recognized script differs from the requested language."
    return {"text": text, "raw_text": raw, "language": detected if detected != "auto" else lang,
            "engine": engine, "success": bool(text), "needs_review": bool(warning), "warning": warning}


def transcribe_audio_bytes(
    audio_bytes: bytes,
    mime_type: str = "audio/mp3",
    language: str = "auto",
    prompt: Optional[str] = None,
    api_key: Optional[str] = None,
    force_engine: str = "auto",
    force_model: Optional[str] = None,
    decode_slot_held: bool = False,
) -> Dict[str, Any]:
    """Transcribe spoken words without using editorial or OCR rules to change them."""
    if not audio_bytes:
        return {"text": "", "language": language, "engine": "none", "success": False, "error": "Empty audio"}

    lang = normalize_language(language)
    route = (force_engine or "auto").strip().lower()
    mime = (mime_type or "audio/mpeg").split(";")[0].strip().lower()
    mime = {"audio/mp3": "audio/mpeg", "audio/x-wav": "audio/wav", "audio/m4a": "audio/mp4", "video/webm": "audio/webm"}.get(mime, mime)
    decode_formats = {"audio/mpeg": "mp3", "audio/ogg": "ogg", "audio/webm": "webm",
                      "audio/mp4": "mp4", "audio/aac": "aac"}
    if audio_bytes.startswith(b"RIFF") and audio_bytes[8:12] == b"WAVE":
        mime = "audio/wav"
    elif audio_bytes.startswith(b"OggS"):
        mime = "audio/ogg"
    elif audio_bytes.startswith(b"fLaC"):
        mime = "audio/flac"
    elif audio_bytes.startswith(b"FORM") and audio_bytes[8:12] in (b"AIFF", b"AIFC"):
        mime = "audio/aiff"
    elif audio_bytes.startswith(b"\x1a\x45\xdf\xa3"):
        mime = "audio/webm"
    elif audio_bytes.startswith(b"ID3"):
        mime = "audio/mpeg"
    elif audio_bytes[4:8] == b"ftyp":
        mime = "audio/mp4"

    model = str(force_model or "").strip()
    if not re.fullmatch(r"gemini-[a-z0-9.-]{1,60}", model):
        model = "gemini-2.5-flash"
    if route in ("auto", "gemini", "cloud") and mime in (*decode_formats, "audio/wav", "audio/flac"):
        key = api_key or os.environ.get("GEMINI_API_KEY")
        instruction = (
            "Transcribe this recording verbatim in the original spoken language, using Georgian script for Georgian. "
            "Keep repetitions, wording and numbers. Mark inaudible spans [[UNCLEAR]]. "
            "Return [[NO_SPEECH]] if there is no intelligible speech. Never translate, summarize or add commentary."
        )
        if lang != "auto":
            instruction += f" Expected spoken language: {lang}."
        if prompt:
            instruction += f" Optional context for spelling only. Use it only when supported by the audio: {str(prompt)[:800]}"
        result = _gemini_media(audio_bytes, mime, instruction, key, model)
        if result:
            return _audio_result(result, lang, model)

    if route in ("auto", "google_speech", "server", "server_auto", "speech") and sr is not None and lang != "auto":
        try:
            if mime not in ("audio/wav", "audio/flac", "audio/aiff"):
                if AudioSegment is None or mime not in decode_formats:
                    raise ValueError("Unsupported audio format")
                slot = nullcontext(True) if decode_slot_held else FFMPEG_BULKHEAD.acquire(timeout=2.0)
                with slot as acquired:
                    if not acquired:
                        return {"text": "", "language": lang, "engine": "busy", "success": False,
                                "error": "Audio decoding is busy. Retry shortly.", "_http_status": 503}
                    converted = AudioSegment.from_file(io.BytesIO(audio_bytes), format=decode_formats[mime],
                                                       duration=56)
                    wav = io.BytesIO()
                    converted.export(wav, format="wav")
                    speech_bytes = wav.getvalue()
            else:
                speech_bytes = audio_bytes
            recognizer = sr.Recognizer()
            recognizer.operation_timeout = 10
            with sr.AudioFile(io.BytesIO(speech_bytes)) as source:
                if source.DURATION > 55:
                    return {"text": "", "language": lang, "engine": "google-web-speech", "success": False,
                            "error": "Speech fallback supports up to 55 seconds. Use Gemini or split the recording."}
                audio_data = recognizer.record(source)
            text = recognizer.recognize_google(audio_data, language="ka-GE" if lang == "ka" else "en-US")
            if _media_text(text):
                return _audio_result(text, lang, "google-web-speech", polish=True)
        except Exception as error:
            print(f"[transcription_engine] Speech fallback failed ({type(error).__name__})")

    return {"text": "", "language": lang, "engine": "fallback_none", "success": False,
            "error": "No complete transcript was returned. Check the audio and provider, or select English or Georgian for speech fallback."}


def transcribe_audio_file(
    file_path: str,
    language: str = "auto",
    prompt: Optional[str] = None,
    api_key: Optional[str] = None
) -> Dict[str, Any]:
    """Transcribes a local audio file on disk."""
    if not os.path.exists(file_path):
        return {"text": "", "language": language, "engine": "none", "success": False, "error": f"File not found: {file_path}"}

    ext = os.path.splitext(file_path)[1].lower()
    mime_map = {
        ".mp3": "audio/mp3",
        ".wav": "audio/wav",
        ".ogg": "audio/ogg",
        ".webm": "audio/webm",
        ".m4a": "audio/m4a",
        ".flac": "audio/flac",
        ".aac": "audio/aac"
    }
    mime = mime_map.get(ext, "audio/mp3")

    with open(file_path, "rb") as f:
        audio_bytes = f.read()

    return transcribe_audio_bytes(audio_bytes, mime_type=mime, language=language, prompt=prompt, api_key=api_key)


def transcribe_image_bytes(
    image_bytes: bytes,
    mime_type: str = "image/jpeg",
    language: str = "auto",
    hint: Optional[str] = None,
    api_key: Optional[str] = None,
    force_engine: str = "auto",
    force_model: Optional[str] = None,
    use_cache: bool = True,
    force_refresh: bool = False,
) -> Dict[str, Any]:
    """
    High-accuracy neural vision OCR transcription for book photographs and camera captures.
    - Instant (<1ms) SHA-256 bounded LRU cache for repeated page scans (works without Redis)
    - EXIF auto-orientation & 2200px smart resolution clamp right at decode
    - Adaptive spine-shadow recovery & unsharp masking
    - Gemini 2.5 Flash vision, local Tesseract + Kona2/Small-Model, or Ollama Vision LLM (`qwen3.5:4b`)
    - Post-OCR Georgian+English homoglyph, margin-noise, quotation & seam cleanup
    Supports optional `force_engine` ('auto', 'gemini', 'server_vision', 'tesseract', 'server') and `force_model`.
    """
    if not image_bytes or len(image_bytes) == 0:
        return {"text": "", "language": language, "engine": "none", "success": False, "error": "Empty image bytes"}

    lang = normalize_language(language)
    fe = (force_engine or "auto").strip().lower()
    allow_gemini = fe in ("auto", "vision_auto", "gemini", "cloud")
    allow_tesseract = fe in ("auto", "tesseract", "server_tesseract", "server", "server_auto")
    force_server_vision = fe in ("server_vision", "ollama_vision", "server_model")
    effective_key = (api_key or os.environ.get("GEMINI_API_KEY")) if allow_gemini else None

    # 0. Fast deterministic SHA-256 LRU cache lookup (avoids redundant LLM/Tesseract CPU on re-scans)
    cache_route = fe + ":cloud" if effective_key else fe
    cache_key = _make_ocr_cache_key(image_bytes, lang, cache_route, force_model, hint)
    if use_cache and not force_refresh:
        cached = _ocr_cache_get(cache_key)
        if cached is not None:
            return cached

    # 1. Preprocess & Enhance Image for Optimal OCR (EXIF auto-orient + 2200px clamp at decode)
    processed_bytes = image_bytes
    processed_mime = mime_type
    expected_lines = 0
    try:
        raw_img = Image.open(io.BytesIO(image_bytes))
        orig_size = raw_img.size
        if orig_size[0] * orig_size[1] > 48_000_000:
            return {"success": False, "text": "", "language": lang,
                    "error": "Image dimensions exceed the OCR pixel limit"}
        orig_exif_orientation = None
        try:
            orig_exif_orientation = raw_img.getexif().get(274)
        except Exception:
            pass
        pil_img = apply_exif_orientation(raw_img)
        pil_img = clamp_image_dimensions(pil_img, max_edge=DEFAULT_MAX_EDGE)
        w, h = pil_img.size
        # Early blank-page short-circuit for real full-page scans (>= 200px) — saves Vision quota & CPU
        if min(w, h) >= 200 and is_blank_page_image(pil_img):
            return {
                "text": "",
                "language": language,
                "engine": "blank-page",
                "status": "blank",
                "success": True,
                "needs_review": False,
                "cached": False,
            }
        sharpness = score_image_sharpness(pil_img)
        was_reoriented_or_clamped = (
            pil_img.size != orig_size
            or (orig_exif_orientation is not None and orig_exif_orientation != 1)
        )
        # Apply enhancement once, then estimate coverage from the same page geometry.
        page_image = pil_img
        if sharpness < 180 or max(w, h) < 2000:
            page_image = enhance_page_image(pil_img)
            processed_bytes = image_to_jpeg_bytes(page_image, quality=92)
            processed_mime = "image/jpeg"
        elif was_reoriented_or_clamped:
            processed_bytes = image_to_jpeg_bytes(page_image, quality=90)
            processed_mime = "image/jpeg"
        if fe in ("auto", "vision_auto", "server", "server_auto"):
            expected_lines = count_text_line_bands(page_image)
    except Image.DecompressionBombError:
        return {"success": False, "text": "", "language": lang,
                "error": "Image dimensions exceed the OCR pixel limit"}
    except (OSError, ValueError):
        return {"success": False, "text": "", "language": lang,
                "error": "Unsupported or damaged image"}

    instruction = vision_prompt(lang, str(hint or "")[:800])
    result_text = ""
    engine_name = "none"
    best_score = 0.0

    def consider(raw_text: str, engine: str):
        nonlocal result_text, engine_name, best_score
        candidate = _media_text(raw_text)
        if not candidate:
            return
        score = _estimate_ocr_quality(candidate, lang)
        if expected_lines >= 8:
            lines = sum(bool(line.strip()) for line in candidate.splitlines())
            words = len(re.findall(r"\w+", candidate))
            inferred_lines = max(lines, words / 6)
            score *= max(0.48, min(1.0, inferred_lines / (expected_lines * 0.65)))
        if result_text:
            # A cleaner excerpt does not replace a fuller draft. Preserve clear
            # numeric evidence unless a user reviews the competing transcription.
            prev_words = re.findall(r"\w+", result_text)
            new_words = re.findall(r"\w+", candidate)
            if len(prev_words) >= 8 and len(new_words) < 0.8 * len(prev_words):
                return
            if best_score >= 0.65 and sorted(re.findall(r"\d+", result_text)) != sorted(re.findall(r"\d+", candidate)):
                return
            if score < best_score + 0.04:
                return
        result_text, engine_name, best_score = candidate, engine, score

    # One fast local pass. Georgian and English share the automatic scan route.
    if allow_tesseract and pytesseract is not None:
        try:
            with Image.open(io.BytesIO(processed_bytes)) as image:
                tess_lang = {"ka": "kat", "en": "eng"}.get(lang, "kat+eng")
                tess_options = {"timeout": 8} if hasattr(pytesseract, "Output") else {}
                consider(pytesseract.image_to_string(image, lang=tess_lang, **tess_options), "tesseract-local")
        except Exception as error:
            print(f"[transcription_engine] Tesseract unavailable ({type(error).__name__})")

    if allow_gemini and (fe != "auto" or best_score < 0.84):
        model = str(force_model or "").strip()
        if not re.fullmatch(r"gemini-[a-z0-9.-]{1,60}", model):
            model = "gemini-2.5-flash"
        consider(_gemini_media(processed_bytes, processed_mime, instruction, effective_key, model), model)

    if force_server_vision or (fe in ("auto", "vision_auto", "server", "server_auto") and best_score < 0.72):
        try:
            from app.ollama_client import ollama_vision_ocr
            vision_text, vision_model = ollama_vision_ocr(
                processed_bytes, instruction, model=force_model or None,
                max_edge=1280, timeout=55.0 if force_server_vision else 24.0,
            )
            consider(vision_text, f"ollama-vision:{vision_model}")
        except Exception as error:
            print(f"[transcription_engine] local vision unavailable ({type(error).__name__})")

    if not result_text:
        # Non-fatal safe fallback: Return empty text with success=True so the book import never crashes
        return {
            "text": "",
            "language": language,
            "engine": "safe-fallback",
            "status": "unreadable",
            "success": True,
            "needs_review": True,
            "warning": "Page contains little or unreadable text.",
            "cached": False,
        }

    # 4. Clean formatting and apply Georgian / English linguistic restoration & active rule pack
    if result_text == "[[NO_TEXT]]":
        result_text = ""
    result_text = re.sub(r"^```(?:[a-z]*\n)?", "", result_text, flags=re.IGNORECASE)
    result_text = re.sub(r"\n?```$", "", result_text).strip()

    result_text = clean_verbatim(result_text)
    result_text_before_cleanup = result_text
    detected_lang = detect_language(result_text)
    effective_img_lang = detected_lang if detected_lang != "auto" else lang
    if effective_img_lang in ("en", "eng"):
        result_text = clean_ocr_text_artifacts(result_text, lang="en")
        result_text = clean_english_ocr(result_text)
    elif effective_img_lang in ("ka", "kat"):
        result_text = clean_georgian_ocr_and_transcript(result_text)
    else:
        result_text = clean_ocr_text_artifacts(result_text, lang="auto")

    # Trained editorial rules are suggestions, never destructive OCR post-processing.
    repair_proposal = None
    try:
        active_pack = load_active_pack(detected_lang if detected_lang != "auto" else lang)
        if active_pack.get("enabled", True):
            candidate = apply_pack(result_text, active_pack.get("items", []), kind="transcribe")
            if candidate != result_text:
                repair_proposal = {"text": candidate, "source": result_text, "status": "needs_review"}
    except Exception:
        pass

    status = "needs_rescan" if best_score < 0.55 else "needs_review" if (
        best_score < 0.82 or "[[UNCLEAR]]" in result_text or repair_proposal
    ) else "recognized"
    final_result = {
        "text": result_text,
        "language": detected_lang,
        "repair_proposal": repair_proposal,
        "needs_review": status != "recognized",
        "status": status,
        "quality_score": best_score,
        "raw_text": result_text_before_cleanup,
        "engine": engine_name,
        "embedding_alignment_score": None,
        "success": True,
        "cached": False,
    }
    if use_cache:
        _ocr_cache_put(cache_key, final_result)
    return final_result
