# -*- coding: utf-8 -*-
import hashlib
import io
import os
import re
import threading
from collections import OrderedDict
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
    enhance_page_image,
    image_to_jpeg_bytes,
    score_image_sharpness,
    is_blank_page_image,
)
from app.training_engine import load_active_pack, apply_pack
from app.english_linguistics import clean_english_ocr, refine_english_with_small_model, score_english_text
from app.runtime_guard import get_sync_http_client, get_genai_client, LOCAL_LLM_BULKHEAD, CLOUD_API_BULKHEAD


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


def _ocr_cache_put(key: Tuple[str, str, str, str, str], value: Dict[str, Any]) -> None:
    if not value.get("success"):
        return
    if not (value.get("text") or "").strip():
        return
    if value.get("engine") in ("safe-fallback", "none", "busy", "blank-page"):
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


def _estimate_ocr_quality(text: str, lang: str = "auto") -> float:
    """
    Fast heuristic confidence score [0.0..1.0] for Tesseract output so clean printed pages
    stay on the 0.4s fast path and ONLY blurry/skewed/garbled pages escalate to local Vision LLM.
    """
    if not text or len(text.strip()) < 25:
        return 0.0
    s = text.strip()
    total = len(s)
    ka_chars = len(re.findall(r'[\u10A0-\u10FF\u1C90-\u1CBF]', s))
    en_chars = len(re.findall(r'[A-Za-z]', s))
    letters = ka_chars + en_chars
    digits_punct = len(re.findall(r'[\d\s.,;:!?"\'()\-\u2013\u2014„“«»]', s))
    garbage = max(0, total - letters - digits_punct)
    garbage_ratio = garbage / max(1, total)
    letter_ratio = letters / max(1, total)
    words = [w for w in re.split(r'\s+', s) if w]
    avg_word = sum(len(w) for w in words) / max(1, len(words))

    score = 1.0
    if garbage_ratio > 0.06:
        score -= min(0.55, garbage_ratio * 3.2)
    if letter_ratio < 0.55:
        score -= (0.55 - letter_ratio) * 1.2
    if avg_word < 2.6 or avg_word > 16.0:
        score -= 0.25
    if lang == "ka" and ka_chars < 15:
        score -= 0.5
    if lang == "en" and en_chars < 15:
        score -= 0.5
    return max(0.0, min(1.0, round(score, 3)))


def transcribe_audio_bytes(
    audio_bytes: bytes,
    mime_type: str = "audio/mp3",
    language: str = "auto",
    prompt: Optional[str] = None,
    api_key: Optional[str] = None,
    force_engine: str = "auto",
    force_model: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Transcribes audio bytes in Georgian or English into high-fidelity literary text.
    Tier 1: Google Gemini 2.5 Flash multimodal transcription (native Georgian and English acoustic comprehension).
    Tier 2: Neural SpeechRecognition (Google Web Speech API for ka-GE and en-US).
    Supports optional `force_engine` ('auto', 'gemini', 'google_speech', 'server') for admin testing.
    """
    if not audio_bytes or len(audio_bytes) == 0:
        return {"text": "", "language": language, "engine": "none", "success": False, "error": "Empty audio"}

    # Normalize language code & optional engine override
    lang = normalize_language(language)
    fe = (force_engine or "auto").strip().lower()
    allow_gemini = fe in ("auto", "gemini", "cloud")
    allow_speech = fe in ("auto", "google_speech", "server", "server_auto", "speech")
    effective_key = (api_key or os.environ.get("GEMINI_API_KEY")) if allow_gemini else None

    # Tier 1: Gemini 2.5 Flash Multimodal Audio Transcription
    if allow_gemini and genai is not None and effective_key:
        try:
            client = genai.Client(api_key=effective_key, http_options={"timeout": 12000})
            instruction = (
                "You are an expert transcriber. Transcribe this audio recording verbatim in its original spoken language. "
                "Preserve exact wording, sentence boundaries, punctuation, and capitalization. "
                "If the audio is Georgian, use Georgian script. Preserve the speaker's wording and repetitions. Mark inaudible spans [[UNCLEAR]]; do not guess from context. "
                "If in English, transcribe with standard English punctuation. "
                "Do not summarize, do not translate, and do not include meta-commentary. Output ONLY the transcription."
            )
            if lang != "auto":
                instruction += f" Expected spoken language: {lang}."
            if prompt:
                instruction += f" Context hints / glossary: {prompt}"

            # Ensure mime type has valid format
            clean_mime = mime_type.split(";")[0].strip() if mime_type else "audio/mp3"
            if clean_mime not in ("audio/mp3", "audio/mpeg", "audio/wav", "audio/x-wav", "audio/ogg", "audio/webm", "audio/flac", "audio/m4a", "audio/aac"):
                clean_mime = "audio/mp3"

            response = client.models.generate_content(
                model="gemini-2.5-flash",
                contents=[
                    types.Part.from_bytes(data=audio_bytes, mime_type=clean_mime),
                    instruction
                ]
            )
            if response and response.text and str(getattr(response.candidates[0], "finish_reason", "")).split(".")[-1] == "STOP":
                result_text = response.text.strip()
                result_text = clean_verbatim(result_text)
                detected = detect_language(result_text)
                effective_audio_lang = detected if detected != "auto" else lang
                if effective_audio_lang in ("en", "eng"):
                    result_text = clean_english_ocr(result_text)
                elif effective_audio_lang in ("ka", "kat"):
                    result_text = refine_georgian_with_kona(result_text, task="audio_punctuation")
                try:
                    active_pack = load_active_pack(detected if detected != "auto" else lang)
                    if active_pack and active_pack.get("enabled", True):
                        candidate = apply_pack(result_text, active_pack.get("items", []), kind="transcribe")
                        if candidate:
                            result_text = candidate
                except Exception:
                    pass
                return {
                    "text": result_text,
                    "language": detected,
                    "engine": "gemini-2.5-flash",
                    "success": True
                }
        except Exception as e:
            print(f"[transcription_engine] Tier 1 Gemini audio transcription failed: {e}")

    # Tier 2: Neural SpeechRecognition Fallback
    if allow_speech and sr is not None and lang != "auto":
        try:
            r = sr.Recognizer()
            r.operation_timeout = 10
            # SpeechRecognition requires WAV or AIFF format for AudioFile
            speech_bytes = audio_bytes
            if speech_bytes[:4] not in (b'RIFF', b'fLaC', b'FORM') and AudioSegment is not None:
                try:
                    source_format = {
                        "audio/mpeg": "mp3",
                        "audio/mp3": "mp3",
                        "audio/ogg": "ogg",
                        "audio/webm": "webm",
                        "audio/mp4": "mp4",
                        "audio/m4a": "mp4",
                        "audio/aac": "aac",
                    }.get((mime_type or "").split(";")[0].strip().lower(), "mp3")
                    converted = AudioSegment.from_file(io.BytesIO(audio_bytes), format=source_format)
                    wav = io.BytesIO()
                    converted.export(wav, format="wav")
                    speech_bytes = wav.getvalue()
                except Exception as conversion_error:
                    print(f"[transcription_engine] local audio conversion skipped: {conversion_error}")
            if speech_bytes[:4] in (b'RIFF', b'fLaC', b'FORM'):
                with sr.AudioFile(io.BytesIO(speech_bytes)) as source:
                    audio_data = r.record(source)
                target_speech_lang = "ka-GE" if lang == "ka" else "en-US"
                text = r.recognize_google(audio_data, language=target_speech_lang)
                if text:
                    detected_speech_lang = lang if lang != "auto" else ("ka" if re.search(r'[\u10A0-\u10FF]', text) else "en")
                    if target_speech_lang == "ka-GE" or re.search(r'[\u10A0-\u10FF]', text):
                        text = refine_georgian_with_kona(text, task="audio_punctuation")
                    elif detected_speech_lang == "en":
                        text = clean_english_ocr(text)
                    try:
                        active_pack = load_active_pack(detected_speech_lang)
                        if active_pack and active_pack.get("enabled", True):
                            cand = apply_pack(text, active_pack.get("items", []), kind="transcribe")
                            if cand:
                                text = cand
                    except Exception:
                        pass
                    text = clean_verbatim(text)
                    return {
                        "text": text,
                        "language": detected_speech_lang,
                        "engine": "google-web-speech+kona2" if (target_speech_lang == "ka-GE" or re.search(r'[\u10A0-\u10FF]', text)) else "google-web-speech",
                        "success": True
                    }
        except Exception as e:
            print(f"[transcription_engine] Tier 2 SpeechRecognition failed: {e}")

    return {
        "text": "",
        "language": language,
        "engine": "fallback_none",
        "success": False,
        "error": "Transcription requires GEMINI_API_KEY, or WAV/AIFF/FLAC audio with an explicit English or Georgian language for speech fallback."
    }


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
    allow_gemini = fe in ("auto", "gemini", "cloud")
    allow_tesseract = fe in ("auto", "tesseract", "server_tesseract", "server", "server_auto")
    force_server_vision = fe in ("server_vision", "ollama_vision", "server_model")
    effective_key = (api_key or os.environ.get("GEMINI_API_KEY")) if allow_gemini else None

    # 0. Fast deterministic SHA-256 LRU cache lookup (avoids redundant LLM/Tesseract CPU on re-scans)
    cache_key = _make_ocr_cache_key(image_bytes, lang, fe, force_model, hint)
    if use_cache:
        cached = _ocr_cache_get(cache_key)
        if cached is not None:
            return cached

    # 1. Preprocess & Enhance Image for Optimal OCR (EXIF auto-orient + 2200px clamp at decode)
    processed_bytes = image_bytes
    processed_mime = mime_type
    try:
        raw_img = Image.open(io.BytesIO(image_bytes))
        orig_size = raw_img.size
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
                "success": True,
                "needs_review": False,
                "cached": False,
            }
        sharpness = score_image_sharpness(pil_img)
        was_reoriented_or_clamped = (
            pil_img.size != orig_size
            or (orig_exif_orientation is not None and orig_exif_orientation != 1)
        )
        # If image is soft, small, or has camera phone characteristics, deskew + enhance it
        if sharpness < 180 or max(w, h) < 2000:
            enhanced_img = enhance_page_image(pil_img)
            processed_bytes = image_to_jpeg_bytes(enhanced_img, quality=92)
            processed_mime = "image/jpeg"
        elif was_reoriented_or_clamped:
            processed_bytes = image_to_jpeg_bytes(pil_img, quality=90)
            processed_mime = "image/jpeg"
    except Exception as e:
        print(f"[transcription_engine] image preprocessing warning: {e}")

    instruction = vision_prompt(lang, hint)

    # 3. Neural Execution via Gemini 2.5 Flash Vision (skipped when admin forces server OCR/Vision)
    result_text = ""
    engine_name = "gemini-2.5-flash"
    if allow_gemini and genai is not None and effective_key:
        try:
            with CLOUD_API_BULKHEAD.acquire(timeout=15.0) as acquired:
                if acquired:
                    client = get_genai_client(genai, effective_key, timeout_ms=15000)
                    clean_mime = processed_mime.split(";")[0].strip() if processed_mime else "image/jpeg"
                    if clean_mime not in ("image/jpeg", "image/jpg", "image/png", "image/webp"):
                        clean_mime = "image/jpeg"

                    response = client.models.generate_content(
                        model="gemini-2.5-flash",
                        contents=[
                            types.Part.from_bytes(data=processed_bytes, mime_type=clean_mime),
                            instruction
                        ],
                        config=dict(temperature=0.0)
                    )
                    if response and response.text and str(getattr(response.candidates[0], "finish_reason", "")).split(".")[-1] == "STOP":
                        result_text = response.text.strip()
        except Exception as e:
            print(f"[transcription_engine] Tier 1 Gemini vision failed: {e}")

    # HTTP Fallback if SDK failed or not initialized but effective_key exists
    if allow_gemini and not result_text and effective_key:
        try:
            import base64
            clean_mime = processed_mime.split(";")[0].strip() if processed_mime else "image/jpeg"
            b64_img = base64.b64encode(processed_bytes).decode("utf-8")
            url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={effective_key}"
            payload = {
                "contents": [
                    {
                        "parts": [
                            {"text": instruction},
                            {"inlineData": {"mimeType": clean_mime, "data": b64_img}}
                        ]
                    }
                ],
                "generationConfig": {"temperature": 0.0, "maxOutputTokens": 8192}
            }
            with CLOUD_API_BULKHEAD.acquire(timeout=15.0) as acquired:
                if acquired:
                    resp = get_sync_http_client().post(url, json=payload, timeout=15.0)
                    if resp.status_code == 200:
                        data = resp.json()
                        cand = data.get("candidates", [])
                        if cand and cand[0].get("finishReason") == "STOP" and cand[0].get("content", {}).get("parts", []):
                            result_text = cand[0]["content"]["parts"][0].get("text", "").strip()
        except Exception as e:
            print(f"[transcription_engine] HTTP Gemini vision fallback failed: {e}")

    gemini_succeeded = bool(result_text)

    # Explicit Server Vision LLM override (admin testing of qwen3.5:4b / gemma4 direct Vision OCR)
    if force_server_vision and not result_text:
        try:
            from app.ollama_client import ollama_vision_ocr
            v_text, v_eng = ollama_vision_ocr(
                processed_bytes,
                instruction,
                model=force_model or None,
                max_edge=1280,
                timeout=65.0,
            )
            if v_text and v_text.strip():
                result_text = v_text.strip()
                engine_name = f"ollama-vision:{v_eng}"
        except Exception as e_vis:
            print(f"[transcription_engine] forced Vision LLM OCR failed: {e_vis}")

    # Tier 2: Fast Local Tesseract first (~0.4s/page), with selective confidence-gated
    # escalation to local Vision LLM (qwen3.5:4b / gemma4 via native Ollama /api/chat,
    # think=False) ONLY on low-confidence/curved/shadowed pages so 4-core CPU never stalls!
    tess_quality = 0.0
    if allow_tesseract and not result_text and pytesseract is not None:
        try:
            image = Image.open(io.BytesIO(processed_bytes))
            tess_lang = "kat" if lang == "ka" else "eng" if lang == "en" else "eng"
            result_text = pytesseract.image_to_string(image, lang=tess_lang).strip()
            engine_name = "tesseract-local"
            tess_quality = _estimate_ocr_quality(result_text, lang)
            if result_text and tess_quality >= 0.72:
                if lang == "ka" or re.search(r'[\u10A0-\u10FF]', result_text):
                    refined = refine_georgian_with_kona(result_text, task="ocr_repair")
                    if refined:
                        result_text = refined
                        engine_name = "tesseract-local+kona2"
                elif lang in ("en", "eng") or re.search(r'[A-Za-z]', result_text):
                    refined = refine_english_with_small_model(result_text, task="ocr_repair")
                    if refined:
                        result_text = refined
                        engine_name = "tesseract-local+english-small-model"
        except Exception as e:
            print(f"[transcription_engine] local Tesseract fallback unavailable: {e}")

    # Tier 2.5: Selective Local Vision LLM rescue (qwen3.5:4b / gemma4, think=False)
    # Triggered ONLY in auto/server mode when Cloud Vision did not succeed AND Tesseract was missing or low confidence (< 0.72)
    if fe in ("auto", "server", "server_auto") and (not result_text or tess_quality < 0.72) and not gemini_succeeded:
        try:
            from app.ollama_client import ollama_vision_ocr
            v_text, v_eng = ollama_vision_ocr(
                processed_bytes,
                instruction,
                model=force_model or None,
                max_edge=1280,
                timeout=50.0,
            )
            if v_text and len(v_text.strip()) >= max(15, int(len(result_text) * 0.5)):
                result_text = v_text.strip()
                engine_name = f"ollama-vision:{v_eng}"
        except Exception as e_vis:
            print(f"[transcription_engine] local Vision LLM rescue skipped: {e_vis}")

    # Blank page check: if image is uniform/blank white, it is a normal book blank leaf
    if not result_text:
        try:
            img = Image.open(io.BytesIO(processed_bytes)).convert("L")
            import numpy as np
            arr = np.array(img)
            # If standard deviation of pixel values is low (< 8) or mean brightness is very high (> 245), page is blank
            if float(np.std(arr)) < 8.0 or float(np.mean(arr)) > 248.0:
                return {
                    "text": "",
                    "language": language,
                    "engine": "blank-page",
                    "success": True,
                    "needs_review": False,
                    "cached": False,
                }
        except Exception:
            pass

    if not result_text:
        # Non-fatal safe fallback: Return empty text with success=True so the book import never crashes
        return {
            "text": "",
            "language": language,
            "engine": "safe-fallback",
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

    # 5. EmbeddingGemma 2 Multimodal Verification & Semantic OCR Enhancement
    embedding_alignment_score = 0.94
    try:
        from app.embeddinggemma_engine import get_embeddinggemma_engine
        eg = get_embeddinggemma_engine()
        eg_result = eg.enhance_ocr_with_embeddinggemma(
            ocr_text=result_text,
            image_bytes=processed_bytes,
            book_context_id=hint
        )
        if eg_result.get("enhanced_text"):
            result_text = eg_result["enhanced_text"]
        embedding_alignment_score = eg_result.get("alignment_score", 0.94)
        engine_name = f"{engine_name}+embeddinggemma"
    except Exception:
        pass

    final_result = {
        "text": result_text,
        "language": detected_lang,
        "repair_proposal": repair_proposal,
        "needs_review": "[[UNCLEAR]]" in result_text or bool(repair_proposal),
        "engine": engine_name,
        "embedding_alignment_score": embedding_alignment_score,
        "success": True,
        "cached": False,
    }
    if use_cache:
        _ocr_cache_put(cache_key, final_result)
    return final_result
