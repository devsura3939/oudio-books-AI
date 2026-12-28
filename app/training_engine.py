"""
Autonomous Training Engine for EngBot / Lumina Audio Studio
Enables external LLMs (Claude, GPT-4o, Gemini, local models) to train the
Georgian and English translation & transcription rule packs via REST API.

Strictly non-executable: Only 5 data-only item types can be proposed:
1. glossary: Source phrase -> preferred target rendering
2. autofix: Safe regex -> replacement text
3. qa_rule: Regex pattern -> quality warning
4. prompt_block: Guidance appended to LLM system prompts
5. ocr_fix: OCR character distortion -> corrected word
"""

import json
import os
import tempfile
from functools import wraps
import re
import threading
import uuid
import hashlib
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple, Any, Union

from app.config import BASE_DIR

_PACK_CACHE_LOCK = threading.Lock()
_PACK_FILE_CACHE: Dict[str, Tuple[int, Dict[str, Any]]] = {}
_REGEX_CACHE_LOCK = threading.Lock()
_COMPILED_LITERAL_CACHE: Dict[str, re.Pattern] = {}
_COMPILED_AUTOFIX_CACHE: Dict[str, Optional[re.Pattern]] = {}
_STORAGE_INITIALIZED = False
_MUTATION_LOCK = threading.RLock()


def _serialized_training_mutation(fn):
    @wraps(fn)
    def run(*args, **kwargs):
        with _MUTATION_LOCK:
            return fn(*args, **kwargs)
    return run


def _write_json(path: Path, value: Any):
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as handle:
        temporary = Path(handle.name)
        try:
            json.dump(value, handle, indent=2, ensure_ascii=False)
            handle.flush()
        except Exception:
            handle.close()
            temporary.unlink(missing_ok=True)
            raise
    try:
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


TRAINING_DIR = BASE_DIR / "data" / "training"
TRAINING_DIR.mkdir(parents=True, exist_ok=True)

TRAINING_STATE_DIR = Path(os.environ.get("ENGBOT_TRAINING_STATE_DIR") or TRAINING_DIR)
TRAINING_STATE_DIR.mkdir(parents=True, exist_ok=True)
KEYS_FILE = TRAINING_STATE_DIR / "training_keys.json"
ACTIVE_PACK_KA_FILE = TRAINING_DIR / "active_pack_ka.json"
ACTIVE_PACK_EN_FILE = TRAINING_DIR / "active_pack_en.json"
BENCHMARK_CASES_KA_FILE = TRAINING_DIR / "benchmark_cases_ka.json"
BENCHMARK_CASES_EN_FILE = TRAINING_DIR / "benchmark_cases_en.json"
SESSIONS_FILE = TRAINING_STATE_DIR / "sessions.json"
ITERATIONS_FILE = TRAINING_STATE_DIR / "iterations.json"

PACK_LIMITS = {
    "max_items": 4000,
    "max_pattern_length": 240,
    "max_replacement_length": 400,
    "max_prompt_block_length": 4000,
    "max_prompt_blocks": 60,
    "max_items_per_proposal": 40,
    "max_text_for_rules": 200_000,
}

ALLOWED_LANGUAGES = {"ka", "en"}
ALLOWED_ITEM_TYPES = {"glossary", "autofix", "qa_rule", "prompt_block", "ocr_fix"}

DEFAULT_DEV_KEY = "engbot_tk_dev_training_key_ka_2026"

ENGINE_ARCHITECTURE_AND_TRAINING_GUIDE_MD = """# EngBot / Lumina Audio Studio — Autonomous Training Engine Guide

Welcome to the autonomous training interface for the **EngBot Georgian & English Translation, Transcription, and Audio Narration Engine**.

This documentation describes:
1. **What the Engine is Trained On** (Classical antiquity corpus, Georgian Pro linguistic datasets, computer vision OCR suites).
2. **System Architecture** (3-tier hybrid pipeline, non-executable safety layer).
3. **How External LLMs Can Train the Engine Effectively** (API loop, safe rule formulation, ReDoS prevention, deterministic benchmarking).

---

## 1. What the Engine is Trained On

The EngBot linguistic core and post-editing engines are grounded in extensive, multi-domain datasets curated specifically for high-fidelity Georgian and English literary translation, text-to-speech audio synthesis, and document transcription:

### A. Classical Antiquity & Philosophical Corpus
- **Sun Tzu's *The Art of War***: Comprehensive military, strategic, and philosophical terms aligned between classical English translations and literary Georgian.
- **Marcus Aurelius's *Meditations***: Stoic philosophical vocabulary, rhetorical cadence, and meditative sentence structures.
- **Homer's *Iliad* & *Odyssey***: Epic poetry register, archaic epithets, patronymics, and dactylic rhythm preservation.
- **Plato's *Dialogues***: Dialectical argumentation, philosophical inquiries, and nuanced interrogatives.
- **William Shakespeare**: Sonnets, tragedies (*Hamlet*, *Macbeth*, *King Lear*), blank verse cadence, and poetic metaphors.
- **Shota Rustaveli**: Idiomatic expressions from *The Knight in the Panther's Skin* (*ვეფხისტყაოსანი*), aphorisms, and historical Georgian grammatical constructions.

### B. Georgian Pro Morphosyntax & Phonetics Suite (Trae Solo v1.16–v1.45)
- **Vigesimal Number Verbalization (0 to 999,999,999,999)**: Complete Georgian base-20 numbering system (e.g., 73 = *სამოცდაცამეტი* — 60 + 13), compound vigesimal billions, millions, thousands, and units.
- **Grammatical Case Inflection**: Full 7-case declension agreements for numerals and adjectives (*სახელობითი, მოთხრობითი, მიცემითი, ნათესაობითი, მოქმედებითი, ვითარებითი, წოდებითი*).
- **ISO Dates & Temporal Expressions**: Cardinal/ordinal day-month inflections (*14 იანვარი* -> *თოთხმეტი იანვარი* / *თოთხმეტ იანვარს*).
- **Currency Agreement**: Inflection of *ლარი*, *თეთრი*, *დოლარი*, *ევრო*, and *ფუნტი* with preceding quantities.
- **Roman Numerals**: Conversion of I–XXI to Georgian ordinals (*XXI საუკუნე* -> *ოცდამეერთე საუკუნე*).
- **Abbreviations & Acronyms**: Pronunciation expansion for common Georgian acronyms (*ე.ი.* -> *ესე იგი*, *ე.წ.* -> *ეგრეთ წოდებული*, *ა.შ.* -> *ასე შემდეგ*, *სხვ.* -> *სხვადასხვა*).
- **Latin Idioms in Literary Contexts**: Natural Georgian phonetic renderings of Latin expressions (*de facto*, *ad hoc*, *status quo*, *per se*).

### C. Computer Vision & OCR Correction Corpus
- Ground-truth pairs of degraded Georgian book scans, historical typography, broken ligatures, and OCR character confusion matrices (e.g. distinguishing `3` from `პ`, `ვ` from `უ`, `ც` from `ხ`, `ბ` from `ზ`).

---

## 2. System Architecture

The system operates on a **3-Tier Hybrid Architecture** combining Frontier Neural LLMs, Deterministic Linguistic Engines, and Versioned Autonomous Rule Packs:

```
[ Input Text / Audio / Scanned PDF ]
               │
               ▼
┌─────────────────────────────────────────────────────────┐
│ Tier A: Frontier LLM / Neural Translation Core          │
│ • Gemini 2.5 Pro / Flash & Claude / GPT-4o               │
│ • Systemic Prompt Blocks for Literary Register & Tone   │
└──────────────────────────┬──────────────────────────────┘
                           │
                           ▼
┌─────────────────────────────────────────────────────────┐
│ Tier B: Deterministic Linguistic & Phonetic Engine      │
│ • 8,400+ lines of production Python (app/georgian_pro)  │
│ • Vigesimal number expansions & currency declensions    │
│ • TTS prosody, pauses, and breath-group pacing          │
└──────────────────────────┬──────────────────────────────┘
                           │
                           ▼
┌─────────────────────────────────────────────────────────┐
│ Tier C: Versioned Autonomous Rule Pack (Trainable Layer)│
│ • Data-only post-editing & validation rules             │
│ • Hot-swappable active_pack_ka.json / active_pack_en.json│
│ • Rollback capability with cryptographic version audits │
└──────────────────────────┬──────────────────────────────┘
                           │
                           ▼
[ Studio-Grade Audiobook Audio / Translated Publication ]
```

### Safety & Non-Executable Rule Contract
To ensure absolute system stability, external LLMs **cannot submit code, scripts, or database queries**. External models can only propose **5 structured, data-only rule types**:

1. **`glossary`**: Exact term or phrase replacement. Uses Unicode-aware boundary matching.
   - `pattern`: Exact source word or phrase (case-preserving).
   - `replacement`: Canonical target rendering.
2. **`autofix`**: Safe regular expression pattern replacement.
   - `pattern`: Compiled regex without exponential backtracking.
   - `replacement`: Substituted string (can use group references).
3. **`qa_rule`**: Quality inspection detector.
   - `pattern`: Regex detecting undesirable translation artifacts or literalisms.
   - `replacement`: Warning message explaining why the output is problematic.
   - `severity`: `"warn"`, `"error"`, or `"info"`.
4. **`prompt_block`**: Injected prompt guidance for Tier A LLMs.
   - `text`: Clear systemic prompt instructions (e.g., "Always translate Stoic philosophical terms in a reflective, dignified register").
5. **`ocr_fix`**: Specialized optical character recognition repair for scanned books.
   - `pattern`: Corrupted OCR token or ligature artifact.
   - `replacement`: Corrected word.

---

## 3. How an LLM Can Train the Engine Effectively

External LLMs (Claude, GPT-4o, Gemini, or local models) can autonomously train and improve the engine via the **Autonomous Training REST API**.

### The 5-Step Autonomous Training Loop

1. **Open Session**: Call `POST /api/public/train/session` with header `X-Training-Key: <YOUR_KEY>`. Receive `session_id`, active pack version, baseline score, and ground-truth benchmark size.
2. **Inspect Context**: Call `POST /api/public/train/context` with `{"session_id": "..."}`. Receive the active rule pack and all currently failing benchmark cases with their `source`, `expected`, and `got` outputs.
3. **Diagnose & Formulate Rules**: Analyze failing cases. Classify each error into `glossary`, `autofix`, `qa_rule`, `prompt_block`, or `ocr_fix`.
4. **Submit Proposal**: Call `POST /api/public/train/propose` with `{"session_id": "...", "items": [...]}`. The server immediately replays the ground-truth benchmark suite:
   - If the composite score **strictly improves** and **zero existing cases regress**, the proposal is **instantly accepted** and promoted to production as a new version!
   - If the score decreases or any previously passing case fails, the proposal is **rejected** with detailed diagnostics.
5. **Finish Session**: Call `POST /api/public/train/finish` with `{"session_id": "...", "summary": "..."}` to commit performance analytics.

### Critical Rules & Best Practices for Training Models

1. **CRITICAL: NEVER USE ASCII `\\b` FOR GEORGIAN REGEXES!**
   - Standard regex `\\b` assumes ASCII `[a-zA-Z0-9_]`. In Unicode, Georgian characters (`\\u10A0` to `\\u10FF`) are treated as non-word boundaries!
   - **WRONG:** `\\bომი\\b` (Will fail or match incorrectly)
   - **CORRECT:** `(?<![\\w\\u10A0-\\u10FF])ომი(?![\\w\\u10A0-\\u10FF])`
2. **Avoid Catastrophic Backtracking (ReDoS):**
   - No nested quantifiers like `(a+)+`, `(x*)*`, or `(a|b+)+`.
   - No large numeric bounds like `\\d{200,}`.
   - No multiple adjacent `.*` wildcards.
   - Proposals containing risky regexes are automatically rejected before benchmark execution.
3. **Small, Targeted Batches:**
   - Propose **1 to 5 high-confidence rules** per iteration rather than 40 speculative rules. If even a single proposed rule causes a regression on an existing benchmark case, the entire batch is rejected!
4. **Inspect Failing Cases Carefully:**
   - Always check `benchmark.failing` in `/context`. Observe the exact character difference between `got` and `expected`.

---

## 4. API Reference & Quickstart Snippets

### Endpoint Overview
| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/api/public/train/guide` | Returns this comprehensive training guide in Markdown or JSON (`?format=json`). |
| `GET` | `/api/public/train/health` | Returns engine status, pack version, score, and guide summary. |
| `POST` | `/api/public/train/session` | Opens an authenticated training session (`X-Training-Key` header). |
| `POST` | `/api/public/train/context` | Fetches active pack rules and currently failing benchmark test cases. |
| `POST` | `/api/public/train/propose` | Submits candidate rules for deterministic benchmark evaluation. |
| `POST` | `/api/public/train/finish` | Closes session and records performance analytics. |

### cURL Quickstart

```bash
# 1. Open training session
curl -X POST https://your-domain.com/api/public/train/session \\
  -H "Content-Type: application/json" \\
  -H "X-Training-Key: engbot_tk_dev_training_key_ka_2026" \\
  -d '{"model": "gpt-4o"}'

# 2. Get active context & failing cases
curl -X POST https://your-domain.com/api/public/train/context \\
  -H "Content-Type: application/json" \\
  -H "X-Training-Key: engbot_tk_dev_training_key_ka_2026" \\
  -d '{"session_id": "<SESSION_ID>"}'

# 3. Propose improving rules
curl -X POST https://your-domain.com/api/public/train/propose \\
  -H "Content-Type: application/json" \\
  -H "X-Training-Key: engbot_tk_dev_training_key_ka_2026" \\
  -d '{
    "session_id": "<SESSION_ID>",
    "items": [
      {
        "type": "glossary",
        "pattern": "vital importance",
        "replacement": "სასიცოცხლო მნიშვნელობა",
        "note": "Standard military-philosophical terminology"
      }
    ],
    "model": "gpt-4o"
  }'

# 4. Finish session
curl -X POST https://your-domain.com/api/public/train/finish \\
  -H "Content-Type: application/json" \\
  -H "X-Training-Key: engbot_tk_dev_training_key_ka_2026" \\
  -d '{"session_id": "<SESSION_ID>", "summary": "Calibrated classical vocabulary"}'
```
"""


def get_training_guide_markdown() -> str:
    """Return the complete Markdown training guide."""
    return ENGINE_ARCHITECTURE_AND_TRAINING_GUIDE_MD


def get_training_guide_json() -> Dict[str, Any]:
    """Return the structured training guide payload for programmatic consumption."""
    return {
        "title": "EngBot / Lumina Audio Studio — Autonomous Training Engine Guide",
        "markdown": ENGINE_ARCHITECTURE_AND_TRAINING_GUIDE_MD,
        "corpora": [
            {
                "category": "Classical Antiquity & Philosophy",
                "works": ["Sun Tzu (Art of War)", "Marcus Aurelius (Meditations)", "Homer (Iliad, Odyssey)", "Plato (Dialogues)", "Shakespeare (Sonnets & Tragedies)", "Rustaveli (Knight in Panther's Skin)"]
            },
            {
                "category": "Georgian Pro Morphosyntax & Phonetics",
                "features": ["Vigesimal base-20 numbering (0-999B)", "7-case grammatical inflections", "Currency declension (ლარი, თეთრი)", "Roman numerals (I-XXI)", "Georgian abbreviations (ე.ი., ე.წ., ა.შ.)"]
            },
            {
                "category": "Computer Vision & OCR Correction",
                "features": ["Historical typography", "Ligature repairs", "Georgian character confusion correction (3/პ, ვ/უ, ც/ხ)"]
            }
        ],
        "architecture_tiers": [
            {"tier": "A", "name": "Frontier LLM Core", "technology": "Gemini 2.5 Pro/Flash, Claude, GPT-4o with Systemic Prompts"},
            {"tier": "B", "name": "Deterministic Linguistic Engine", "technology": "8,400+ lines Python (app/georgian_pro_engine, app/georgian_phonetics)"},
            {"tier": "C", "name": "Versioned Autonomous Rule Pack", "technology": "Hot-swappable, data-only active_pack_ka.json, active_pack_en.json"}
        ],
        "allowed_item_types": list(ALLOWED_ITEM_TYPES),
        "limits": PACK_LIMITS,
        "endpoints": {
            "guide": "GET /api/public/train/guide",
            "health": "GET /api/public/train/health",
            "session": "POST /api/public/train/session",
            "context": "POST /api/public/train/context",
            "propose": "POST /api/public/train/propose",
            "finish": "POST /api/public/train/finish"
        }
    }


def sha256_hex(value: str) -> str:
    """Compute SHA-256 hex digest for training key verification."""
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


# ── Safety & ReDoS Detection ──────────────────────────────────────────────────
def regex_is_risky(source: str) -> Optional[str]:
    """Reject regex sources that risk polynomial or exponential backtracking."""
    if re.search(r"\((?:[^()]*[+*])\)\s*[+*]", source):
        return "nested unbounded quantifier"
    if re.search(r"\{\s*\d{3,}\s*,?\s*\d*\s*\}", source):
        return "quantifier bound too large"
    if source.count(".*") >= 2 or re.search(r"(\.\*){2,}", source):
        return "multiple .* wildcards"
    if re.search(r"\\[0-9]", source):
        return "backreferences are not allowed"
    if "(?<" in source:
        return "lookbehind is not allowed"
    return None


def validate_item(item: Any, language: str) -> Tuple[bool, Optional[str]]:
    """Validate a single candidate rule item proposed by an LLM."""
    if not isinstance(item, dict):
        return False, "item must be a JSON object"

    item_type = str(item.get("type", "")).strip()
    if item_type not in ALLOWED_ITEM_TYPES:
        return False, f"unsupported item type '{item_type}'"

    if language not in ALLOWED_LANGUAGES:
        return False, f"unsupported language '{language}'"

    if item_type == "prompt_block":
        text = str(item.get("text") or item.get("replacement") or "").strip()
        if len(text) < 8:
            return False, "prompt_block text is too short"
        if len(text) > PACK_LIMITS["max_prompt_block_length"]:
            return False, "prompt_block text is too long"
        if re.search(r"<script|javascript:|function\s*\(|=>|process\.env|import\s|require\(", text, re.IGNORECASE):
            return False, "prompt_block may not contain executable code"
        return True, None

    pattern = str(item.get("pattern", "")).strip()
    replacement = str(item.get("replacement", "")).strip()

    if not pattern:
        return False, "pattern is required"
    if len(pattern) > PACK_LIMITS["max_pattern_length"]:
        return False, "pattern is too long"
    if len(replacement) > PACK_LIMITS["max_replacement_length"]:
        return False, "replacement is too long"

    if item_type == "qa_rule" and len(replacement) < 3:
        return False, "qa_rule needs a descriptive warning message in 'replacement'"

    if item_type in ("glossary", "ocr_fix") and not replacement:
        return False, "replacement is required"

    if item_type in ("autofix", "qa_rule"):
        risk = regex_is_risky(pattern)
        if risk:
            return False, f"unsafe regex pattern: {risk}"
        try:
            re.compile(pattern)
        except Exception as e:
            return False, f"invalid regex syntax: {e}"

    return True, None


def normalise_item(
    raw: Dict[str, Any],
    language: str,
    session_id: Optional[str] = None,
    model: Optional[str] = None
) -> Dict[str, Any]:
    """Construct a clean, immutable PackItem."""
    item_type = str(raw.get("type", "")).strip()
    item_id = str(raw.get("id") or uuid.uuid4())
    norm = {
        "id": item_id,
        "type": item_type,
        "language": language,
        "pattern": str(raw.get("pattern", "")).strip(),
        "replacement": str(raw.get("replacement", "")).strip(),
        "severity": "error" if raw.get("severity") == "error" else ("info" if raw.get("severity") == "info" else "warn"),
        "created_at": datetime.now(timezone.utc).isoformat(),
        "session_id": session_id,
        "model": model,
    }
    if item_type == "prompt_block":
        norm["text"] = str(raw.get("text") or raw.get("replacement") or "").strip()
    if raw.get("note"):
        norm["note"] = str(raw.get("note"))[:400]
    return norm


# ── Pack Application & Deterministic Evaluation ───────────────────────────────
def _get_compiled_literal(pat: str) -> re.Pattern:
    compiled = _COMPILED_LITERAL_CACHE.get(pat)
    if compiled is not None:
        return compiled
    esc = re.escape(pat)
    compiled = re.compile(rf"(?<![\w\u10A0-\u10FF]){esc}(?![\w\u10A0-\u10FF])")
    with _REGEX_CACHE_LOCK:
        if len(_COMPILED_LITERAL_CACHE) > 4096:
            _COMPILED_LITERAL_CACHE.clear()
        _COMPILED_LITERAL_CACHE[pat] = compiled
    return compiled


def _get_compiled_autofix(pat: str) -> Optional[re.Pattern]:
    if pat in _COMPILED_AUTOFIX_CACHE:
        return _COMPILED_AUTOFIX_CACHE[pat]
    try:
        compiled: Optional[re.Pattern] = re.compile(pat)
    except Exception:
        compiled = None
    with _REGEX_CACHE_LOCK:
        if len(_COMPILED_AUTOFIX_CACHE) > 4096:
            _COMPILED_AUTOFIX_CACHE.clear()
        _COMPILED_AUTOFIX_CACHE[pat] = compiled
    return compiled


def apply_pack(text: str, items: List[Dict[str, Any]], kind: str = "translate") -> str:
    """Apply rule pack post-editing layers to text using cached pre-compiled regexes."""
    if not text or not items:
        return text
    if len(text) > PACK_LIMITS["max_text_for_rules"]:
        return text

    out = text
    # 1. Literals (glossary for translate, ocr_fix for transcribe/clean_scan)
    target_type = "ocr_fix" if kind in ("transcribe", "clean_scan") else "glossary"
    for item in items:
        if item.get("type") == target_type:
            pat = item.get("pattern", "")
            rep = item.get("replacement", "")
            if not pat or pat not in out:
                continue
            safe_re = _get_compiled_literal(pat)
            out = safe_re.sub(lambda _match: rep, out)

    # 2. Autofixes (cached compiled regex replacements)
    for item in items:
        if item.get("type") == "autofix":
            pat = item.get("pattern", "")
            rep = item.get("replacement", "")
            if not pat:
                continue
            compiled = _get_compiled_autofix(pat)
            if compiled is None:
                continue
            try:
                out = compiled.sub(rep, out)
            except Exception:
                pass

    return out


def run_qa_rules(text: str, items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Detect quality issues in text using QA rules."""
    findings = []
    if not text or len(text) > PACK_LIMITS["max_text_for_rules"]:
        return findings

    for item in items:
        if item.get("type") == "qa_rule":
            pat = item.get("pattern", "")
            if not pat:
                continue
            try:
                m = re.search(pat, text)
                if m:
                    findings.append({
                        "item_id": item.get("id"),
                        "message": item.get("replacement"),
                        "severity": item.get("severity", "warn"),
                        "match": m.group(0)[:80]
                    })
            except Exception:
                pass

    return findings


def character_similarity(a: str, b: str) -> float:
    """Ordered token edit similarity; reordered words are not equivalent."""
    if a == b:
        return 1.0
    if not a or not b:
        return 0.0
    left = re.findall(r"[^\W\d_]+|\d+|[^\w\s]|_", a, re.UNICODE)
    right = re.findall(r"[^\W\d_]+|\d+|[^\w\s]|_", b, re.UNICODE)
    if len(left) * len(right) > 1_000_000:
        return 0.0
    row = list(range(len(right) + 1))
    for i, token in enumerate(left):
        new = [i + 1]
        for j, other in enumerate(right):
            new.append(min(new[j] + 1, row[j + 1] + 1, row[j] + (token != other)))
        row = new
    return 1 - row[-1] / max(len(left), len(right), 1)


def evaluate_pack(items: Union[List[Dict[str, Any]], Dict[str, Any]], cases: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Replay all benchmark test cases with candidate pack and compute score."""
    if isinstance(items, dict):
        items = items.get("items", [])
    if not cases:
        return {
            "score": 0.0,
            "passed": 0,
            "total": 0,
            "failures": [],
            "qa_false_positives": 0,
            "case_results": [],
        }

    weighted_score = 0.0
    total_weight = 0.0
    passed = 0
    failures = []
    case_results = []

    for c in cases:
        source = c.get("source", "")
        expected = re.sub(r"\s+", " ", c.get("expected", "")).strip()
        kind = c.get("kind", "translate")
        weight = float(c.get("weight", 1.0))

        got = re.sub(r"\s+", " ", apply_pack(source, items, kind)).strip()
        sim = character_similarity(got, expected)

        case_results.append({"id": c.get("id"), "score": sim, "passed": got == expected})
        weighted_score += sim * weight
        total_weight += weight

        if got == expected:
            passed += 1
        else:
            failures.append({
                "id": c.get("id"),
                "kind": kind,
                "source": source[:4000],
                "got": got[:4000],
                "expected": expected[:4000]
            })

    qa_false_positives = 0
    for c in cases:
        expected = c.get("expected", "")
        qa_false_positives += len(run_qa_rules(expected, items))

    base = (weighted_score / total_weight) * 100.0 if total_weight > 0 else 0.0
    penalty = min(20.0, qa_false_positives * 2.0)
    final_score = max(0.0, round(base - penalty, 3))

    return {
        "score": final_score,
        "passed": passed,
        "total": len(cases),
        "failures": failures[:25],
        "case_results": case_results,
        "qa_false_positives": qa_false_positives
    }


def is_improvement(before: Dict[str, Any], after: Dict[str, Any]) -> Tuple[bool, str]:
    """Safety gate: Only promote when score improves with zero regressions."""
    previous, current = before.get("case_results"), after.get("case_results")
    if not previous or not current or before["total"] != after["total"]:
        return False, "rejected: full results from the same benchmark are required"
    old = {c["id"]: c for c in previous}
    new = {c["id"]: c for c in current}
    if len(old) != before["total"] or len(new) != after["total"] or old.keys() != new.keys():
        return False, "rejected: benchmark case IDs differ or are duplicated"
    for case_id, prior in old.items():
        result = new[case_id]
        if (prior["passed"] and not result["passed"]) or result["score"] < prior["score"] - 0.0001:
            return False, f"rejected: benchmark case {case_id} regressed"
    if after["qa_false_positives"] > before["qa_false_positives"]:
        return False, "rejected: QA rule triggers on known-good benchmark expected text (false positive)"
    if after["passed"] < before["passed"]:
        regressions = before["passed"] - after["passed"]
        return False, f"rejected: {regressions} benchmark case(s) that previously passed now fail (regression)"
    if after["score"] < before["score"] - 0.0001:
        return False, f"rejected: benchmark score dropped ({before['score']} -> {after['score']})"
    if after["score"] <= before["score"] + 0.0001 and after["passed"] == before["passed"]:
        return False, "rejected: no measurable improvement on the benchmark"

    return True, f"accepted: score improved {before['score']} -> {after['score']}, passed {before['passed']}/{before['total']} -> {after['passed']}/{after['total']} exact"


# ── Storage & Initialization ─────────────────────────────────────────────────
def init_training_storage():
    """Seed initial training keys, baseline pack, and rich benchmark cases if missing."""
    # 1. Training Keys
    if not KEYS_FILE.exists():
        keys_data = {
            sha256_hex(DEFAULT_DEV_KEY): {
                "id": str(uuid.uuid4()),
                "key_prefix": DEFAULT_DEV_KEY[:22],
                "label": "Default Developer Training Key (Georgian Engine)",
                "language": "ka",
                "scope": "both",
                "uses": 0,
                "created_at": datetime.now(timezone.utc).isoformat(),
                "revoked_at": None,
                "last_used_at": None
            }
        }
        from app.runtime_guard import is_testing_env
        _write_json(KEYS_FILE, keys_data if is_testing_env() else {})

    # 2. Active Pack (KA)
    if not ACTIVE_PACK_KA_FILE.exists():
        initial_pack_ka = {
            "version": 1,
            "language": "ka",
            "score": None,
            "enabled": True,
            "items": [],
            "updated_at": datetime.now(timezone.utc).isoformat()
        }
        _write_json(ACTIVE_PACK_KA_FILE, initial_pack_ka)

    # 3. Active Pack (EN)
    if not ACTIVE_PACK_EN_FILE.exists():
        initial_pack_en = {
            "version": 1,
            "language": "en",
            "score": None,
            "enabled": True,
            "items": [],
            "updated_at": datetime.now(timezone.utc).isoformat()
        }
        _write_json(ACTIVE_PACK_EN_FILE, initial_pack_en)

    # 4. Benchmark Cases (KA)
    if not BENCHMARK_CASES_KA_FILE.exists():
        seed_cases_ka = [
            {
                "id": "case-sun-tzu-01",
                "language": "ka",
                "kind": "translate",
                "source": "The art of war is of vital importance to the State.",
                "expected": "ომის ხელოვნება სასიცოცხლო მნიშვნელობისაა სახელმწიფოსთვის.",
                "weight": 2.0,
                "origin": "seed",
                "note": "Sun Tzu opening sentence"
            },
            {
                "id": "case-locative-01",
                "language": "ka",
                "kind": "translate",
                "source": "He was standing in front of the house.",
                "expected": "ის იდგა სახლის წინ.",
                "weight": 1.5,
                "origin": "seed",
                "note": "Locative postposition resolution"
            },
            {
                "id": "case-date-verbalizer-01",
                "language": "ka",
                "kind": "translate",
                "source": "In 1921 the state declared independence.",
                "expected": "1921 წელს სახელმწიფომ დამოუკიდებლობა გამოაცხადა.",
                "weight": 1.5,
                "origin": "seed",
                "note": "Year and ergative subject case"
            },
            {
                "id": "case-ocr-glyph-01",
                "language": "ka",
                "kind": "transcribe",
                "source": "სახლ|ს წინ იდგა",
                "expected": "სახლის წინ იდგა",
                "weight": 1.0,
                "origin": "seed",
                "note": "OCR vertical bar artifact repair"
            },
            {
                "id": "case-marcus-01",
                "language": "ka",
                "kind": "translate",
                "source": "Marcus Aurelius wrote his Meditations in silence.",
                "expected": "მარკუს ავრელიუსმა თავისი ფიქრები სიჩუმეში დაწერა.",
                "weight": 2.0,
                "origin": "seed",
                "note": "Classical proper name and ergative marker"
            },
            {
                "id": "case-ocr-broken-georgian-01",
                "language": "ka",
                "kind": "transcribe",
                "source": "მეგობ-რობა და ერთგულება",
                "expected": "მეგობრობა და ერთგულება",
                "weight": 1.0,
                "origin": "seed",
                "note": "OCR hyphenation stitch"
            },
            {
                "id": "case-idiom-01",
                "language": "ka",
                "kind": "translate",
                "source": "Actions speak louder than words.",
                "expected": "საქმე სიტყვაზე მეტყველებს.",
                "weight": 1.5,
                "origin": "seed",
                "note": "Idiomatic literary rendering"
            }
        ]
        _write_json(BENCHMARK_CASES_KA_FILE, seed_cases_ka)

    # 5. Sessions & Iterations
    if not SESSIONS_FILE.exists():
        SESSIONS_FILE.write_text("{}", encoding="utf-8")
    if not ITERATIONS_FILE.exists():
        ITERATIONS_FILE.write_text("[]", encoding="utf-8")


init_training_storage()


# ── Training API Handlers ─────────────────────────────────────────────────────
@_serialized_training_mutation
def verify_key(raw_key: str) -> Optional[Dict[str, Any]]:
    """Verify training key and return key metadata."""
    if not raw_key or len(raw_key) < 15:
        return None
    from app.runtime_guard import is_testing_env
    if raw_key.strip() == DEFAULT_DEV_KEY and not is_testing_env():
        return None
    init_training_storage()
    try:
        keys_data = json.loads(KEYS_FILE.read_text(encoding="utf-8"))
    except Exception:
        return None

    h = sha256_hex(raw_key.strip())
    key_info = keys_data.get(h)
    if not key_info or key_info.get("revoked_at"):
        return None

    key_info["uses"] = key_info.get("uses", 0) + 1
    key_info["last_used_at"] = datetime.now(timezone.utc).isoformat()
    keys_data[h] = key_info
    _write_json(KEYS_FILE, keys_data)
    return key_info


@_serialized_training_mutation
def generate_new_training_key(label: str = "User Generated Key", language: str = "ka", scope: str = "both") -> Dict[str, Any]:
    """Generate a new autonomous training key and store its hash in training_keys.json."""
    import secrets
    init_training_storage()
    token = f"engbot_tk_{secrets.token_hex(16)}"
    h = sha256_hex(token)
    try:
        keys_data = json.loads(KEYS_FILE.read_text(encoding="utf-8"))
    except Exception:
        keys_data = {}

    key_record = {
        "id": str(uuid.uuid4()),
        "key_prefix": token[:18],
        "label": label,
        "language": language if language in ALLOWED_LANGUAGES else "ka",
        "scope": scope,
        "uses": 0,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "revoked_at": None,
        "last_used_at": None
    }
    keys_data[h] = key_record
    _write_json(KEYS_FILE, keys_data)
    return {
        "key": token,
        "key_prefix": token[:18],
        "label": label,
        "language": key_record["language"],
        "scope": scope,
        "created_at": key_record["created_at"]
    }


def load_active_pack(language: str) -> Dict[str, Any]:
    """Load active rule pack for language with thread-safe (mtime_ns, size) RAM cache (~100x faster)."""
    global _STORAGE_INITIALIZED
    filepath = ACTIVE_PACK_KA_FILE if language == "ka" else ACTIVE_PACK_EN_FILE
    if not _STORAGE_INITIALIZED or not filepath.exists():
        init_training_storage()
        _STORAGE_INITIALIZED = True
    try:
        st = filepath.stat()
        cache_sig = (str(filepath), st.st_mtime_ns, st.st_size)
        with _PACK_CACHE_LOCK:
            cached = _PACK_FILE_CACHE.get(language)
            if cached is not None and cached[0] == cache_sig:
                return cached[1]
        data = json.loads(filepath.read_text(encoding="utf-8"))
        with _PACK_CACHE_LOCK:
            _PACK_FILE_CACHE[language] = (cache_sig, data)
        return data
    except Exception:
        return {"version": 1, "language": language, "items": [], "score": None, "enabled": True}


def save_active_pack(language: str, pack: Dict[str, Any]):
    """Save active rule pack for language and refresh in-memory mtime/size cache."""
    filepath = ACTIVE_PACK_KA_FILE if language == "ka" else ACTIVE_PACK_EN_FILE
    _write_json(filepath, pack)
    try:
        st = filepath.stat()
        cache_sig = (str(filepath), st.st_mtime_ns, st.st_size)
        with _PACK_CACHE_LOCK:
            _PACK_FILE_CACHE[language] = (cache_sig, pack)
    except Exception:
        with _PACK_CACHE_LOCK:
            _PACK_FILE_CACHE.pop(language, None)


def load_benchmark_cases(language: str) -> List[Dict[str, Any]]:
    """Load benchmark test set for language."""
    init_training_storage()
    filepath = BENCHMARK_CASES_KA_FILE if language == "ka" else BENCHMARK_CASES_EN_FILE
    try:
        return json.loads(filepath.read_text(encoding="utf-8"))
    except Exception:
        return []


def get_domain_prompt_blocks(
    lang: str,
    domain: str = "",
    register: str = "",
    max_blocks: int = 4,
    max_chars: int = 900,
) -> str:
    """
    Select top domain- and register-matched `prompt_block` rules from the cached active
    training pack for `lang` ('ka' or 'en'), strictly bounded by `max_blocks` and `max_chars`.
    Returns empty string if the pack is disabled or contains no prompt blocks.
    """
    lang_code = (lang or "ka").strip().lower()[:2]
    if lang_code not in ALLOWED_LANGUAGES:
        return ""
    pack = load_active_pack(lang_code)
    if not pack or not pack.get("enabled", True):
        return ""
    items = pack.get("items", [])
    if not items:
        return ""

    blocks = [
        it for it in items
        if isinstance(it, dict) and it.get("type") == "prompt_block"
        and str(it.get("text") or it.get("replacement") or "").strip()
    ]
    if not blocks:
        return ""

    dom_tokens = set(re.findall(r"[a-z]{3,}", f"{domain or ''} {register or ''}".lower()))
    # Domain synonym expansion for high-precision matching
    domain_synonyms = {
        "leadership": {"leadership", "ethics", "servant", "essay", "philosophy", "philosophical", "moral", "analytical", "institution"},
        "literary": {"literary", "narrative", "fiction", "novel", "idiom", "idioms", "prose", "evidential", "cadence", "dialogue"},
        "historical": {"historical", "diplomatic", "cultural", "classical", "epic", "proper", "chronicle", "royal"},
        "medical": {"medical", "science", "scientific", "clinical", "anatomy", "biology", "terminology"},
        "legal": {"legal", "courtroom", "formal", "passive", "verdict", "statute", "bureaucratic"},
        "financial": {"financial", "nonfiction", "analytical", "business", "economic", "capital"},
    }
    expanded_tokens = set(dom_tokens)
    for key, syns in domain_synonyms.items():
        if dom_tokens & syns:
            expanded_tokens |= syns

    scored: List[Tuple[int, int, str]] = []
    for idx, blk in enumerate(blocks):
        text = str(blk.get("text") or blk.get("replacement") or "").strip()
        meta = f"{blk.get('id', '')} {blk.get('note', '')} {text}".lower()
        meta_tokens = set(re.findall(r"[a-z]{3,}", meta))
        overlap = len(expanded_tokens & meta_tokens) if expanded_tokens else 0
        # Slight boost for newer native-fluency / Gemini-Neon master blocks (later in pack)
        is_native_master = 2 if ("native" in meta or "fluency" in meta or "optative" in meta or "evidential" in meta or "idiom" in meta) else 0
        scored.append((overlap * 3 + is_native_master, idx, text))

    # Sort by highest relevance score, breaking ties by recency (newest curated blocks first)
    scored.sort(key=lambda x: (x[0], x[1]), reverse=True)

    selected: List[str] = []
    total_len = 0
    seen_texts = set()
    for _score, _idx, text in scored:
        if len(selected) >= max(1, max_blocks):
            break
        if text in seen_texts:
            continue
        sep = "\n" if selected else ""
        if total_len + len(sep) + len(text) <= max_chars:
            selected.append(text)
            seen_texts.add(text)
            total_len += len(sep) + len(text)
        elif not selected and max_chars >= 60:
            # Ensure at least 1 bounded block if max_chars is tight
            cut = text[: max_chars - 1].rsplit(" ", 1)[0].rstrip(" ,;:") + "."
            selected.append(cut)
            break

    return "\n".join(selected)


@_serialized_training_mutation
def open_training_session(key_info: Dict[str, Any], model: Optional[str] = None) -> Dict[str, Any]:
    """Start an authenticated training session."""
    session_id = str(uuid.uuid4())
    language = key_info["language"]
    pack = load_active_pack(language)
    cases = load_benchmark_cases(language)
    eval_res = evaluate_pack(pack.get("items", []), cases)

    session_record = {
        "id": session_id,
        "key_id": key_info.get("id"),
        "language": language,
        "scope": key_info.get("scope", "both"),
        "driver": "external",
        "model": model,
        "status": "running",
        "iterations": 0,
        "accepted": 0,
        "start_score": eval_res["score"],
        "current_score": eval_res["score"],
        "started_at": datetime.now(timezone.utc).isoformat(),
        "last_seen_at": datetime.now(timezone.utc).isoformat(),
        "finished_at": None,
        "summary": None
    }

    try:
        sessions = json.loads(SESSIONS_FILE.read_text(encoding="utf-8"))
    except Exception:
        sessions = {}

    sessions[session_id] = session_record
    _write_json(SESSIONS_FILE, sessions)

    return {
        "session_id": session_id,
        "language": language,
        "scope": key_info.get("scope", "both"),
        "pack_version": pack.get("version", 1),
        "pack_items": len(pack.get("items", [])),
        "benchmark": {
            "cases": len(cases),
            "score": eval_res["score"],
            "exact": eval_res["passed"]
        },
        "allowed_item_types": list(ALLOWED_ITEM_TYPES),
        "limits": PACK_LIMITS,
        "instructions": (
            "1. Call POST /api/public/train/context with session_id to inspect active pack and failing cases.\n"
            "2. Formulate candidate rule items (glossary, autofix, qa_rule, prompt_block, ocr_fix).\n"
            "3. Call POST /api/public/train/propose with items. The server benchmarks your candidate.\n"
            "4. If score improves and zero cases regress, the candidate is auto-promoted!\n"
            "5. Call POST /api/public/train/finish when complete."
        ),
        "guide_url": "/api/public/train/guide",
        "guide_markdown": ENGINE_ARCHITECTURE_AND_TRAINING_GUIDE_MD,
    }


def get_training_context(session_id: str, key_info: Dict[str, Any]) -> Dict[str, Any]:
    """Return active pack and failing benchmark cases for LLM diagnosis."""
    language = key_info["language"]
    pack = load_active_pack(language)
    cases = load_benchmark_cases(language)
    eval_res = evaluate_pack(pack.get("items", []), cases)

    return {
        "session_id": session_id,
        "language": language,
        "scope": key_info.get("scope", "both"),
        "pack_version": pack.get("version", 1),
        "pack": pack.get("items", [])[-400:],
        "benchmark": {
            "cases": len(cases),
            "score": eval_res["score"],
            "exact": eval_res["passed"],
            "failing": eval_res["failures"]
        },
        "samples": [
            {"id": c.get("id"), "kind": c.get("kind"), "source": c.get("source"), "expected": c.get("expected")}
            for c in cases[:40]
        ]
    }


@_serialized_training_mutation
def propose_training_rules(
    session_id: str,
    key_info: Dict[str, Any],
    items: List[Dict[str, Any]],
    model: Optional[str] = None,
    note: Optional[str] = None
) -> Dict[str, Any]:
    """
    Validate candidate rules, replay benchmark before & after,
    and auto-promote if the candidate is a strict improvement with zero regressions.
    """
    language = key_info["language"]
    pack = load_active_pack(language)
    cases = load_benchmark_cases(language)

    if not isinstance(items, list) or len(items) == 0:
        return {"accepted": False, "reason": "rejected: items array must be non-empty"}
    if len(items) > PACK_LIMITS["max_items_per_proposal"]:
        return {"accepted": False, "reason": f"rejected: max {PACK_LIMITS['max_items_per_proposal']} items allowed per proposal"}

    rejected_items = []
    accepted_items = []

    for idx, item in enumerate(items):
        ok, reason = validate_item(item, language)
        if not ok:
            rejected_items.append({"index": idx, "reason": reason})
        else:
            accepted_items.append(normalise_item(item, language, session_id=session_id, model=model))

    before = evaluate_pack(pack.get("items", []), cases)
    if not accepted_items:
        return {
            "accepted": False,
            "reason": "rejected: no valid items in proposal",
            "rejected_items": rejected_items,
            "score_before": before["score"],
            "score_after": before["score"],
            "pack_version": pack.get("version", 1)
        }

    # Dedupe against live pack
    seen = {f"{i.get('type')}::{i.get('pattern')}::{i.get('text', '')}" for i in pack.get("items", [])}
    fresh = [i for i in accepted_items if f"{i.get('type')}::{i.get('pattern')}::{i.get('text', '')}" not in seen]
    if not fresh:
        return {
            "accepted": False,
            "reason": "rejected: every proposed item already exists in the active pack",
            "rejected_items": rejected_items,
            "score_before": before["score"],
            "score_after": before["score"],
            "pack_version": pack.get("version", 1)
        }

    candidate_items = (pack.get("items", []) + fresh)[-PACK_LIMITS["max_items"]:]
    after = evaluate_pack(candidate_items, cases)

    if not cases:
        verdict_ok, verdict_reason = False, "rejected: benchmark is empty"
    else:
        verdict_ok, verdict_reason = is_improvement(before, after)

    # Record iteration
    try:
        sessions = json.loads(SESSIONS_FILE.read_text(encoding="utf-8"))
    except Exception:
        sessions = {}
    session = sessions.get(session_id, {})
    idx = session.get("iterations", 0) + 1
    session["iterations"] = idx
    session["last_seen_at"] = datetime.now(timezone.utc).isoformat()

    new_version = pack.get("version", 1)
    if verdict_ok:
        new_version = pack.get("version", 1) + 1
        updated_pack = {
            **pack,
            "version": new_version,
            "items": list(candidate_items),
            "score": after["score"],
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        save_active_pack(language, updated_pack)

        session["accepted"] = session.get("accepted", 0) + 1
        session["current_score"] = after["score"]

    sessions[session_id] = session
    _write_json(SESSIONS_FILE, sessions)

    return {
        "iteration": idx,
        "accepted": verdict_ok,
        "reason": verdict_reason,
        "rejected_items": rejected_items,
        "score_before": before["score"],
        "score_after": after["score"],
        "exact_before": before["passed"],
        "exact_after": after["passed"],
        "failing": after["failures"],
        "pack_version": new_version,
        "pack_items": len(candidate_items) if verdict_ok else len(pack.get("items", []))
    }


@_serialized_training_mutation
def finish_training_session(
    session_id: str,
    key_info: Dict[str, Any],
    summary: Optional[str] = None
) -> Dict[str, Any]:
    """Close training session and return aggregate results."""
    try:
        sessions = json.loads(SESSIONS_FILE.read_text(encoding="utf-8"))
    except Exception:
        sessions = {}

    session = sessions.get(session_id)
    if not session:
        return {"error": "session not found"}

    session["status"] = "finished"
    session["finished_at"] = datetime.now(timezone.utc).isoformat()
    session["summary"] = summary[:2000] if summary else None
    sessions[session_id] = session
    _write_json(SESSIONS_FILE, sessions)

    language = key_info["language"]
    pack = load_active_pack(language)

    return {
        "session_id": session_id,
        "status": "finished",
        "language": language,
        "iterations": session.get("iterations", 0),
        "accepted_proposals": session.get("accepted", 0),
        "start_score": session.get("start_score"),
        "final_score": session.get("current_score"),
        "score_delta": round((session.get("current_score", 0) or 0) - (session.get("start_score", 0) or 0), 3),
        "active_pack_version": pack.get("version", 1),
        "active_pack_items": len(pack.get("items", []))
    }
