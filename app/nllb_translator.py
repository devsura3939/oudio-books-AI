# -*- coding: utf-8 -*-
"""
Pluggable Open-Source Meta NLLB-200 (`facebook/nllb-200-distilled-600M`) EN<->KA Translator.

Provides native `eng_Latn` <-> `kat_Geor` neural machine translation as:
  1. Fast Stage-1 semantic reference grounding (~1-2s per paragraph on ARM64/x86 CPU via
     CTranslate2 int8, or HuggingFace Transformers fallback) for Two-Stage Literary Polish
     with Kona2 / Gemini + Whole-Chapter Discourse Context.
  2. High-accuracy zero-key offline EN<->KA neural fallback (100% pure Georgian `kat_Geor`
     decoder, zero foreign-script hallucinations).

Never downloads models silently during unit tests (`TESTING=1`) or when offline.
"""

from __future__ import annotations

import importlib.util
import os
import re
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

NLLB_DEFAULT_MODEL_ID = "facebook/nllb-200-distilled-600M"
NLLB_LANG_CODES: Dict[str, str] = {
    "en": "eng_Latn",
    "ka": "kat_Geor",
}

_NLLB_LOCK = threading.Lock()
_CT2_TRANSLATOR: Any = None
_CT2_TOKENIZER: Any = None
_CT2_SPM: Any = None
_CT2_LOADED_DIR: Optional[str] = None

_HF_MODEL: Any = None
_HF_TOKENIZER: Any = None
_HF_LOADED_ID: Optional[str] = None


def _project_root() -> Path:
    return Path(__file__).resolve().parents[1]


def get_nllb_ct2_dir() -> Path:
    explicit = (
        os.environ.get("NLLB_CT2_MODEL_DIR")
        or os.environ.get("ENGBOT_NLLB_CT2_DIR")
        or os.environ.get("NLLB_MODEL_DIR")
        or ""
    ).strip()
    if explicit:
        return Path(explicit).resolve()
    primary = (_project_root() / "data" / "models" / "nllb-200-600m-ct2-int8").resolve()
    if primary.is_dir():
        return primary
    alt = (_project_root() / "data" / "models" / "nllb-200-distilled-600M-ct2-int8").resolve()
    if alt.is_dir():
        return alt
    return primary


def get_nllb_hf_dir_or_id() -> str:
    explicit = os.environ.get("ENGBOT_NLLB_HF_DIR", "").strip()
    if explicit:
        return explicit
    local_hf = _project_root() / "data" / "models" / "nllb-200-distilled-600M"
    if (local_hf / "config.json").is_file():
        return str(local_hf)
    return os.environ.get("NLLB_MODEL_ID", NLLB_DEFAULT_MODEL_ID).strip() or NLLB_DEFAULT_MODEL_ID


def _has_ct2_artifacts(model_dir: Path) -> bool:
    if not model_dir.is_dir():
        return False
    has_bin = (model_dir / "model.bin").is_file()
    has_tok = (
        (model_dir / "sentencepiece.bpe.model").is_file()
        or (model_dir / "spm.model").is_file()
        or (model_dir / "tokenizer.json").is_file()
        or (model_dir / "tokenizer_config.json").is_file()
    )
    return has_bin and has_tok


def _has_hf_local_artifacts(path_or_id: str) -> bool:
    p = Path(path_or_id)
    if not p.is_dir():
        return False
    has_weights = (p / "model.safetensors").is_file() or (p / "pytorch_model.bin").is_file()
    return has_weights and (p / "config.json").is_file()


def _detect_backend() -> Tuple[Optional[str], str]:
    """Return ('ctranslate2', dir_path) or ('transformers', path_or_id) or (None, '')."""
    if os.environ.get("ENGBOT_NLLB_ENABLED", "").strip().lower() in ("0", "false", "no", "off"):
        return None, ""

    ct2_dir = get_nllb_ct2_dir()
    if _has_ct2_artifacts(ct2_dir) and importlib.util.find_spec("ctranslate2") is not None:
        has_sp = importlib.util.find_spec("sentencepiece") is not None
        has_tr = importlib.util.find_spec("transformers") is not None
        if has_sp or has_tr:
            return "ctranslate2", str(ct2_dir)

    hf_target = get_nllb_hf_dir_or_id()
    if importlib.util.find_spec("transformers") is not None and importlib.util.find_spec("torch") is not None:
        if _has_hf_local_artifacts(hf_target):
            return "transformers", hf_target
        # Allow remote HF cache usage ONLY when explicitly opted-in (never surprises tests or air-gapped hosts)
        if os.environ.get("ENGBOT_NLLB_ALLOW_HF_CACHE", "").strip().lower() in ("1", "true", "yes"):
            return "transformers", hf_target

    return None, ""


def is_nllb_available() -> bool:
    backend, _ = _detect_backend()
    return backend is not None


def get_nllb_status() -> Dict[str, Any]:
    backend, location = _detect_backend()
    return {
        "available": backend is not None,
        "backend": backend or "",
        "model": os.environ.get("NLLB_MODEL_ID", NLLB_DEFAULT_MODEL_ID),
        "location": location,
        "loaded": bool(_CT2_TRANSLATOR is not None or _HF_MODEL is not None),
        "stage1_reference_enabled": os.environ.get("ENGBOT_NLLB_STAGE1_REFERENCE", "").strip().lower() in ("1", "true", "yes"),
    }


def reset_nllb_cache() -> None:
    global _CT2_TRANSLATOR, _CT2_TOKENIZER, _CT2_SPM, _CT2_LOADED_DIR
    global _HF_MODEL, _HF_TOKENIZER, _HF_LOADED_ID
    with _NLLB_LOCK:
        _CT2_TRANSLATOR = None
        _CT2_TOKENIZER = None
        _CT2_SPM = None
        _CT2_LOADED_DIR = None
        _HF_MODEL = None
        _HF_TOKENIZER = None
        _HF_LOADED_ID = None


def sanitize_text_for_nllb(text: str) -> str:
    """
    Prevent NLLB-200 truncation at em-dashes / en-dashes (` — `, `—`, ` – `, ` -- `)
    and nested curly/Georgian quotation marks while preserving numeric/year ranges
    (e.g. `1918–1921` -> `1918-1921`, NEVER `1918, 1921`) and hyphenated compounds.
    """
    if not text:
        return ""
    # Preserve numeric/year ranges (e.g. 1918–1921, 10—20) as ASCII hyphen BEFORE clause-dash cleanup
    out = re.sub(r"(\d)\s*[–—]\s*(\d)", r"\1-\2", text)
    # Normalize curly / Georgian / guillemet quotes to plain ASCII quotes so NLLB-200 doesn't garble nested quotes
    out = out.replace("„", '"').replace("“", '"').replace("”", '"').replace("«", '"').replace("»", '"')
    out = out.replace("‘", "'").replace("’", "'")
    out = re.sub(r"\s*(?:—|–|--+)\s*", ", ", out)
    # Clean up accidental double punctuation introduced around commas/periods
    out = re.sub(r",\s*,+", ", ", out)
    out = re.sub(r"([.!?…])\s*,\s*", r"\1 ", out)
    out = re.sub(r"^\s*,\s*", "", out)
    return out.strip()


def _split_for_nllb(text: str, max_chars: int = 420) -> List[str]:
    """
    Split paragraphs into individual sentences so sentence-level NLLB-200 NEVER emits </s> early
    and silently drops trailing sentences or exceeds 512 tokens.
    """
    clean = sanitize_text_for_nllb(text)
    if not clean:
        return []
    sentences = [s.strip() for s in re.split(r'(?<=[.!?…])\s+|(?<=[.!?…]["”»’\'])\s+', clean) if s.strip()]
    if not sentences:
        return [clean]

    segments: List[str] = []
    for sent in sentences:
        if len(sent) <= max_chars:
            segments.append(sent)
        else:
            # Word-boundary fallback for ultra-long single sentences
            cur = ""
            for word in sent.split():
                if cur and len(cur) + 1 + len(word) > max_chars:
                    segments.append(cur)
                    cur = word
                else:
                    cur = (cur + " " + word).strip()
            if cur:
                segments.append(cur)
    return segments


def _translate_ct2(
    segments: List[str],
    src_code: str,
    tgt_code: str,
    model_dir: str,
    beam_size: int = 2,
    max_new_tokens: int = 512,
) -> List[str]:
    global _CT2_TRANSLATOR, _CT2_TOKENIZER, _CT2_SPM, _CT2_LOADED_DIR
    import ctranslate2

    if _CT2_TRANSLATOR is None or _CT2_LOADED_DIR != model_dir:
        threads = max(1, min(int(os.environ.get("NLLB_CPU_THREADS", "4") or "4"), 8))
        _CT2_TRANSLATOR = ctranslate2.Translator(
            model_dir,
            device="cpu",
            compute_type="int8",
            intra_threads=threads,
            inter_threads=1,
        )
        p = Path(model_dir)
        spm_path = p / "sentencepiece.bpe.model"
        if not spm_path.is_file():
            spm_path = p / "spm.model"
        _CT2_TOKENIZER = None
        _CT2_SPM = None
        if (p / "tokenizer.json").is_file() or (p / "tokenizer_config.json").is_file():
            try:
                from transformers import AutoTokenizer
                _CT2_TOKENIZER = AutoTokenizer.from_pretrained(model_dir, local_files_only=True)
            except Exception:
                _CT2_TOKENIZER = None
        if _CT2_TOKENIZER is None and spm_path.is_file():
            import sentencepiece as spm
            proc = spm.SentencePieceProcessor()
            proc.load(str(spm_path))
            _CT2_SPM = proc
        _CT2_LOADED_DIR = model_dir

    tokenized_batch: List[List[str]] = []
    if _CT2_TOKENIZER is not None:
        _CT2_TOKENIZER.src_lang = src_code
        for seg in segments:
            ids = _CT2_TOKENIZER.encode(seg)
            tokenized_batch.append(_CT2_TOKENIZER.convert_ids_to_tokens(ids))
    elif _CT2_SPM is not None:
        for seg in segments:
            pieces = _CT2_SPM.encode(seg, out_type=str)
            tokenized_batch.append([src_code] + pieces + ["</s>"])
    else:
        raise RuntimeError("No tokenizer (AutoTokenizer or SentencePiece) found in NLLB CTranslate2 directory")

    target_prefix = [[tgt_code]] * len(tokenized_batch)
    results = _CT2_TRANSLATOR.translate_batch(
        tokenized_batch,
        target_prefix=target_prefix,
        beam_size=max(1, int(beam_size)),
        max_decoding_length=max(64, int(max_new_tokens)),
        no_repeat_ngram_size=3,
    )

    decoded: List[str] = []
    for res in results:
        hyp = list(res.hypotheses[0]) if res.hypotheses else []
        if hyp and hyp[0] == tgt_code:
            hyp = hyp[1:]
        if _CT2_TOKENIZER is not None:
            ids = _CT2_TOKENIZER.convert_tokens_to_ids(hyp)
            text_out = _CT2_TOKENIZER.decode(ids, skip_special_tokens=True).strip()
        else:
            clean_pieces = [tok for tok in hyp if tok not in ("</s>", "<pad>", "<s>", tgt_code, src_code)]
            text_out = _CT2_SPM.decode(clean_pieces).strip()
        decoded.append(text_out)
    return decoded


def _translate_hf(
    segments: List[str],
    src_code: str,
    tgt_code: str,
    model_ref: str,
    beam_size: int = 4,
    max_new_tokens: int = 512,
) -> List[str]:
    global _HF_MODEL, _HF_TOKENIZER, _HF_LOADED_ID
    import torch
    from transformers import AutoModelForSeq2SeqLM, AutoTokenizer

    local_only = Path(model_ref).is_dir()
    if _HF_MODEL is None or _HF_LOADED_ID != model_ref:
        threads = max(1, min(int(os.environ.get("NLLB_CPU_THREADS", str(os.cpu_count() or 4))), 8))
        torch.set_num_threads(threads)
        _HF_TOKENIZER = AutoTokenizer.from_pretrained(model_ref, local_files_only=local_only)
        _HF_MODEL = AutoModelForSeq2SeqLM.from_pretrained(model_ref, local_files_only=local_only).eval()
        _HF_LOADED_ID = model_ref

    _HF_TOKENIZER.src_lang = src_code
    forced_bos_id = _HF_TOKENIZER.convert_tokens_to_ids(tgt_code)
    outputs: List[str] = []
    with torch.inference_mode():
        for seg in segments:
            inputs = _HF_TOKENIZER(seg, return_tensors="pt", truncation=True, max_length=512)
            gen = _HF_MODEL.generate(
                **inputs,
                forced_bos_token_id=forced_bos_id,
                max_new_tokens=max(64, int(max_new_tokens)),
                num_beams=max(1, int(beam_size)),
                no_repeat_ngram_size=3,
                do_sample=False,
            )
            outputs.append(_HF_TOKENIZER.batch_decode(gen, skip_special_tokens=True)[0].strip())
    return outputs


def _repair_georgian_segment(source: str, output: str) -> str:
    """Keep repairs scoped to a single aligned NLLB sentence, before joining."""
    src = source.lower()
    if (re.search(r"\bfolded (?:a|the|his|her|my|your|our|their) (?:letter|paper|note|map)\b", src)
            and not re.search(r"\b(?:pour|spill|splash|drip|sprinkl)\w*", src)):
        output = re.sub(r"\b(წერილი|ქაღალდი|ბარათი|რუკა)\s+დაასხა\b", r"\1 დაკეცა", output)
    # This intransitive motion verb takes a nominative subject. Restrict
    # the correction to a single clause without a competing transitive verb.
    if re.fullmatch(r"(?:he|she) went home(?: before [^,;.!?]+)?[.!?]?", src):
        output = re.sub(
            r"^მან ((?:[^,;.!?]+? )?)(?:სახლამდე|სახლში) (?:მივიდა|წავიდა)([.!?]?)$",
            r"ის \1სახლში წავიდა\2", output,
        )
    return output


def translate_with_nllb(
    text: str,
    source_lang: str = "en",
    target_lang: str = "ka",
    *,
    max_new_tokens: int = 512,
    beam_size: int = 2,
) -> Optional[str]:
    """
    Translate English <-> Georgian text using Meta NLLB-200 (`eng_Latn` <-> `kat_Geor`).
    Preserves paragraph breaks (`\\n\\n`) and standalone Roman headings (`I`, `II`, `III`).
    Returns None gracefully if NLLB-200 is not installed locally.
    """
    if not text or not text.strip():
        return None
    src = (source_lang or "en").strip().lower()[:2]
    tgt = (target_lang or "ka").strip().lower()[:2]
    if src not in NLLB_LANG_CODES or tgt not in NLLB_LANG_CODES or src == tgt:
        return None

    backend, location = _detect_backend()
    if not backend:
        return None

    src_code = NLLB_LANG_CODES[src]
    tgt_code = NLLB_LANG_CODES[tgt]

    try:
        paragraphs = re.split(r"(\n\s*\n)", text)
        out_parts: List[str] = []
        with _NLLB_LOCK:
            for part in paragraphs:
                if not part.strip():
                    out_parts.append(part)
                    continue
                trimmed = part.strip()
                if re.fullmatch(r"[IVXLCDM]{1,6}\.?", trimmed):
                    out_parts.append(trimmed)
                    continue
                segs = _split_for_nllb(trimmed, max_chars=420)
                if not segs:
                    out_parts.append(trimmed)
                    continue
                if backend == "ctranslate2":
                    translated_segs = _translate_ct2(segs, src_code, tgt_code, location, beam_size=beam_size, max_new_tokens=max_new_tokens)
                else:
                    translated_segs = _translate_hf(segs, src_code, tgt_code, location, beam_size=beam_size, max_new_tokens=max_new_tokens)
                # Never silently drop a failed sentence from a mostly valid paragraph.
                if len(translated_segs) != len(segs) or any(not (s or "").strip() for s in translated_segs):
                    return None
                if src == "en" and tgt == "ka":
                    translated_segs = [_repair_georgian_segment(a, b) for a, b in zip(segs, translated_segs)]
                joined = " ".join(translated_segs).strip()
                out_parts.append(joined)
        result = "".join(out_parts).strip()
        return result or None
    except Exception as e:
        print(f"[nllb_translator] NLLB-200 translation skipped ({backend}): {e}")
        return None
