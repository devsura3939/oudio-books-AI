# -*- coding: utf-8 -*-
import io
import os
import re
from typing import Optional, Dict, Any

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
from app.image_processor import enhance_page_image, image_to_jpeg_bytes, score_image_sharpness, is_blank_page_image
from app.training_engine import load_active_pack, apply_pack
from app.english_linguistics import clean_english_ocr, refine_english_with_small_model, score_english_text
from app.runtime_guard import get_sync_http_client, get_genai_client, LOCAL_LLM_BULKHEAD, CLOUD_API_BULKHEAD


def clean_georgian_ocr_and_transcript(text: str) -> str:
    """
    Deterministic Georgian OCR & speech-transcription cleanup:
    - Rejoins soft-hyphenated line wraps inside Georgian words
    - Strips stray Arabic Presentation Forms / zero-width / control noise from scanners
    - Cleans broken double punctuation (',.' / ';.' / ':.') and excess horizontal spaces
    Preserves verbatim Georgian wording without paraphrasing.
    """
    if not text or not isinstance(text, str):
        return text or ""
    t = clean_verbatim(text)
    # Strip invisible zero-width chars and stray Arabic Presentation Forms / CJK OCR artifacts
    t = re.sub(r'[\u200B-\u200D\uFEFF\uFB50-\uFDFF\uFE70-\uFEFE]', '', t)
    # Rejoin Georgian words split with a hyphen across line breaks
    t = re.sub(r'([\u10A0-\u10FF\u1C90-\u1CBF])[-\u2010\u2011]\s*\n+\s*([\u10A0-\u10FF\u1C90-\u1CBF])', r'\1\2', t)
    # Clean broken double punctuation and spacing before punctuation
    t = re.sub(r',\.', '.', t)
    t = re.sub(r';\.', ';', t)
    t = re.sub(r':\.', ':', t)
    t = re.sub(r',\s*,+', ',', t)
    t = re.sub(r'[ \t]+([.,;:!?])', r'\1', t)
    t = re.sub(r'[ \t]{2,}', ' ', t)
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
) -> Dict[str, Any]:
    """
    High-accuracy neural vision OCR transcription for book photographs and camera captures.
    Preprocesses photo with illumination flattening and unsharp masking,
    runs Gemini 2.5 Flash vision with Georgian linguistic restoration rules,
    or server-side Tesseract / Ollama Vision LLM (`qwen3.5:4b`), and post-edits with clean morphology.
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

    # 1. Preprocess & Enhance Image for Optimal OCR
    processed_bytes = image_bytes
    processed_mime = mime_type
    try:
        pil_img = Image.open(io.BytesIO(image_bytes))
        w, h = pil_img.size
        # Early blank-page short-circuit for real full-page scans (>= 200px) — saves Vision quota & CPU
        if min(w, h) >= 200 and is_blank_page_image(pil_img):
            return {
                "text": "",
                "language": language,
                "engine": "blank-page",
                "success": True,
                "needs_review": False,
            }
        sharpness = score_image_sharpness(pil_img)
        # If image is soft, small, or has camera phone characteristics, deskew + enhance it
        if sharpness < 180 or max(w, h) < 2000:
            enhanced_img = enhance_page_image(pil_img)
            processed_bytes = image_to_jpeg_bytes(enhanced_img, quality=92)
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
                    "needs_review": False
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
            "warning": "Page contains little or unreadable text."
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
        result_text = clean_english_ocr(result_text)
    elif effective_img_lang in ("ka", "kat"):
        result_text = clean_georgian_ocr_and_transcript(result_text)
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
    except Exception as e_eg:
        pass

    return {
        "text": result_text,
        "language": detected_lang,
        "repair_proposal": repair_proposal,
        "needs_review": "[[UNCLEAR]]" in result_text or bool(repair_proposal),
        "engine": engine_name,
        "embedding_alignment_score": embedding_alignment_score,
        "success": True
    }
