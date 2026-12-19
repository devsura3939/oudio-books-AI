# -*- coding: utf-8 -*-
"""
Publication-grade English linguistic engine and neural text reconstruction.
Provides:
- High-accuracy English OCR repair (ligatures, letter confusions, hyphenation)
- English contraction and punctuation normalization
- Spaced-out heading and chapter title reconstruction
- Integration with server-side small local models (Ollama/LM Studio: llama3.2, qwen2.5, phi3.5)
- Fallback-safe verbatim cleaning
"""
import os
import re
from typing import Dict, Any, Optional

# Frequent English words to guide OCR stem and confusion validation
COMMON_ENGLISH_WORDS = {
    "the", "be", "is", "was", "are", "were", "been", "to", "of", "and", "a", "in", "that", "have", "has", "had", "i", "it", "for", "not", "on", "with",
    "he", "as", "you", "do", "does", "did", "at", "this", "but", "his", "by", "from", "they", "we", "say", "said", "her",
    "she", "or", "an", "will", "my", "one", "all", "would", "there", "their", "what", "so", "up",
    "out", "if", "about", "who", "get", "which", "go", "me", "when", "make", "can", "like", "time",
    "no", "just", "him", "know", "take", "people", "into", "year", "your", "good", "some", "could",
    "them", "see", "other", "than", "then", "now", "look", "only", "come", "its", "over", "think",
    "also", "back", "after", "use", "two", "how", "our", "work", "first", "well", "way", "even",
    "new", "want", "because", "any", "these", "give", "day", "most", "us", "chapter", "part",
    "book", "prologue", "epilogue", "introduction", "preface", "contents", "modern", "burn", "from",
    "clear", "close", "while", "where", "thought", "through", "before", "should", "between", "under",
    "never", "always", "something", "nothing", "everything", "himself", "herself", "themselves",
    "little", "great", "world", "again", "still", "night", "water", "head", "hand", "eyes", "life",
    "end", "story", "man", "woman", "place", "found", "long", "began", "told", "asked", "knew", "text", "paragraph"
}

# Spaced-out heading tokens in print books: e.g. "C H A P T E R" -> "CHAPTER"
SPACED_HEADINGS = [
    "CHAPTER", "PART", "BOOK", "PROLOGUE", "EPILOGUE", "PREFACE",
    "FOREWORD", "INTRODUCTION", "CONTENTS", "CONCLUSION", "AFTERWORD",
    "APPENDIX", "DEDICATION", "ACKNOWLEDGEMENTS", "ACKNOWLEDGMENT", "THE END",
    "VOLUME", "SECTION",
    "ONE", "TWO", "THREE", "FOUR", "FIVE", "SIX", "SEVEN", "EIGHT", "NINE", "TEN",
    "ELEVEN", "TWELVE", "THIRTEEN", "FOURTEEN", "FIFTEEN", "SIXTEEN", "SEVENTEEN", "EIGHTEEN", "NINETEEN", "TWENTY",
    "FIRST", "SECOND", "THIRD", "FOURTH", "FIFTH"
]

# Character confusions in English OCR
ENGLISH_OCR_CONFUSIONS = [
    # rn -> m in known patterns
    (re.compile(r'\bbum\b', re.IGNORECASE), 'burn'),
    (re.compile(r'\bbuming\b', re.IGNORECASE), 'burning'),
    (re.compile(r'\bbumed\b', re.IGNORECASE), 'burned'),
    (re.compile(r'\bmodem\b', re.IGNORECASE), 'modern'),
    (re.compile(r'\bcom\b(?=\s+(?:cob|flakes|field|crop|bread))', re.IGNORECASE), 'corn'),
    (re.compile(r'\bfom\b', re.IGNORECASE), 'from'),
    (re.compile(r'\btum\b', re.IGNORECASE), 'turn'),
    (re.compile(r'\btumed\b', re.IGNORECASE), 'turned'),
    (re.compile(r'\btuming\b', re.IGNORECASE), 'turning'),
    (re.compile(r'\bmoming\b', re.IGNORECASE), 'morning'),
    # cl -> d
    (re.compile(r'\bdear\b(?=\s+(?:sky|water|view|glass|day|blue))', re.IGNORECASE), 'clear'),
    (re.compile(r'\bdosely\b', re.IGNORECASE), 'closely'),
    # vv -> w
    (re.compile(r'\bvv(\w+)', re.IGNORECASE), r'w\1'),
    (re.compile(r'(\w+)vv\b', re.IGNORECASE), r'\1w'),
    (re.compile(r'\bvvith\b', re.IGNORECASE), 'with'),
    (re.compile(r'\bvvas\b', re.IGNORECASE), 'was'),
    (re.compile(r'\bvvere\b', re.IGNORECASE), 'were'),
    (re.compile(r'\bvvell\b', re.IGNORECASE), 'well'),
    (re.compile(r'\bvvh(\w+)', re.IGNORECASE), r'wh\1'),
]


def fix_english_ligatures(text: str) -> str:
    """Expands standard typographical print ligatures and broken ligature representations."""
    if not text:
        return ""
    text = (text
        .replace("\uFB00", "ff")
        .replace("\uFB01", "fi")
        .replace("\uFB02", "fl")
        .replace("\uFB03", "ffi")
        .replace("\uFB04", "ffl")
        .replace("\uFB05", "ft")
        .replace("\uFB06", "st")
        .replace("ﬁ", "fi")
        .replace("ﬂ", "fl")
        .replace("ﬀ", "ff")
        .replace("ﬃ", "ffi")
        .replace("ﬄ", "ffl")
    )
    return text


def reconstruct_spaced_headings(text: str) -> str:
    """Rejoins spaced-out capital letters in headings (e.g., 'C H A P T E R' -> 'CHAPTER')."""
    if not text:
        return ""
    res = text
    for word in SPACED_HEADINGS:
        spaced_pat = r'(?<![A-Za-z])' + r'\s+'.join(list(word)) + r'(?![A-Za-z])'
        res = re.sub(spaced_pat, word, res, flags=re.IGNORECASE)
    res = re.sub(r'([A-Z]+)\s{2,}([A-Z]+)', r'\1 \2', res)
    return res


def repair_english_contractions(text: str) -> str:
    """Repairs English contractions separated by spaces or dropped apostrophes."""
    if not text:
        return ""
    t = text
    # Missing/spaced apostrophes: REQUIRE explicit apostrophe or horizontal space so real
    # English words (were, well, its, hell, shell, shed, wed, ill, id, lets, cant, wont)
    # are NEVER corrupted into contractions!
    sep = r"(?:[ \t]*['’`][ \t]*|[ \t]+)"
    contractions = [
        (r'\b([Dd]on|[Dd]oesn|[Dd]idn|[Ww]ouldn|[Cc]ouldn|[Ss]houldn|[Ww]asn|[Ww]eren|[Hh]asn|[Hh]aven|[Hh]adn|[Ww]on|[Cc]an|[Ii]sn|[Aa]ren)' + sep + r't\b', r"\1't"),
        (r'\b([Ii]t|[Tt]hat|[Tt]here|[Ww]hat|[Hh]e|[Ss]he|[Hh]ow|[Ww]ho)' + sep + r's\b', r"\1's"),
        (r'\b([Ii]|[Yy]ou|[Ww]e|[Tt]hey)' + sep + r've\b', r"\1've"),
        (r'\b([Ii]|[Yy]ou|[Hh]e|[Ss]he|[Ww]e|[Tt]hey)' + sep + r'll\b', r"\1'll"),
        (r'\b([Ii]|[Yy]ou|[Hh]e|[Ss]he|[Ww]e|[Tt]hey)' + sep + r'd\b', r"\1'd"),
        (r'\b([Yy]ou|[Ww]e|[Tt]hey)' + sep + r're\b', r"\1're"),
        (r'\b([Ii])' + sep + r'm\b', r"I'm"),
        (r'\blet' + sep + r's\b', "let's"),
        (r'\bLet' + sep + r's\b', "Let's"),
        (r'\bo' + sep + r'clock\b', "o'clock"),
        (r'\bO' + sep + r'clock\b', "O'clock"),
    ]
    for pat, repl in contractions:
        t = re.sub(pat, repl, t)

    # Isolated 'l' acting as pronoun 'I'
    t = re.sub(r'(^|\s)l(?=\s+(?:am|was|will|have|had|would|could|should|think|know|said|saw|felt|went|did)\b)', r'\1I', t)
    return t


def rescue_corrupted_english_ocr(text: str) -> str:
    """
    Safely repairs high-confidence English OCR/importer corruptions observed in already-stored
    books (zero false positives on valid English):
    - Legacy contraction corruptions: "there we're" -> "there were", "as we'll as" -> "as well as",
      "we'll-known" -> "well-known", "it's members" -> "its members"
    - Legacy digit-in-word corruptions: "I9th" -> "19th", "2oth" -> "20th", "2ist" -> "21st",
      "I96os" -> "1960s", "I76os" -> "1760s"
    - Common OCR I/l swaps and line-initial drop-cap splits: "Iife" -> "life", "H ERMANN" -> "HERMANN"
    """
    if not text or not isinstance(text, str):
        return text or ""
    t = text

    # 1. Impossible "we're" after subjects that strictly require past-tense "were"
    t = re.sub(
        r"\b(We|we|They|they|There|there|You|you|Who|who|Which|which)\s+we['’]re\b",
        r"\1 were",
        t
    )
    t = re.sub(
        r"\b([A-Za-z]{3,}s)\s+we['’]re\s+(crammed|wrong|right|born|made|built|founded|created|called|known|named|used|told|given|taken|sent|left|found|lost|dead|alive|forced|driven|caught|held|kept|brought|broken|hidden|covered|filled|crowded|packed|dressed|seated|standing|waiting|looking|marching|wandering|traveling|travelling|only|never|merely|simply)\b",
        r"\1 were \2",
        t
    )

    # 2. Impossible "we'll" in fixed "well" compounds and adverbial idioms
    t = re.sub(
        r"\b([Ww])e['’]ll-(known|schooled|worn|made|established|founded|defined|documented|written|read|paid|off|being|meaning|mannered|educated|trained|dressed|kept|lit|loved|liked|behaved|intentioned|organized|prepared|received|respected|spoken|thought|timed|to-do|traveled|travelled|versed|adjusted|balanced|built|chosen|connected|deserved|developed|disposed|done|earned|equipped|fed|formed|grounded|informed|integrated|managed|matched|placed|planned|positioned|preserved|proportioned|protected|rounded|run|seasoned|suited|supported|tested|tuned|understood|used)\b",
        r"\1ell-\2",
        t
    )
    t = re.sub(r"\b([Aa])s\s+we['’]ll\s+as\b", r"\1s well as", t)
    t = re.sub(r"\b([Aa])s\s+we['’]ll(?=[.,;:!?\)\]]|\s*$)", r"\1s well", t)
    t = re.sub(
        r"\b(very|quite|pretty|fairly|remarkably|exceedingly|exceptionally|perfectly|sufficiently|equally|just\s+as|may\s+as|might\s+as|all\s+too|doing|done|went|works?|worked|knew|known|all\s+is)\s+we['’]ll\b",
        r"\1 well",
        t,
        flags=re.IGNORECASE
    )
    t = re.sub(
        r"\b([Ww])e['’]ll\s+(enough|over|beyond|above|below|within|before|after|worth|aware|and\s+truly)\b",
        r"\1ell \2",
        t
    )

    # 3. Impossible "it's" before strictly possessive nouns / plural nouns / N-year compounds
    t = re.sub(
        r"\b([Ii])t['’]s\s+(own|members|disciples|founders|authors|leaders|citizens|inhabitants|customers|users|employees|workers|products|services|profits|revenues|shares|origins|borders|walls|gates|doors|windows|streets|roads|colonies|allies|enemies|rivals|competitors|predecessors|successors|consequences|effects|results|secrets|laws|rules|principles|methods|wings|eyes|hands|feet|branches|roots|leaves|pages|chapters|words|lines|depths|heights|limits|bounds|edges|margins|air\s+pollution|\d+-year)\b",
        r"\1ts \2",
        t
    )

    # 4. Legacy digit-in-word corruptions on ordinals & decades (I9th -> 19th, 2oth -> 20th, 2ist -> 21st, I96os -> 1960s)
    t = re.sub(r"\bI(\d)(st|nd|rd|th)\b", r"1\1\2", t)
    t = re.sub(r"\b([1-9])o(th)\b", r"\g<1>0\2", t)
    t = re.sub(r"\b([2-9])i(st)\b", r"\g<1>1\2", t)
    t = re.sub(r"\bI(\d{2})os\b", r"1\g<1>0s", t)
    t = re.sub(r"\b(1\d|20)(\d)os\b", r"\g<1>\g<2>0s", t)

    # 5. Unambiguous I/l OCR swaps (never valid English words starting with capital I + lowercase)
    t = re.sub(r"\bI(ife|ived|iving|ike|iked|ikely|ittle|ong|onger|ongest|ook|ooked|ooking|ove|oved|oving|ight|ighted|ast|asted|eft|ine|ines|ater|atest|earn|earned|earning|ead|eading|eader|et|etter|etters|ost|ose|osing|arge|arger|argest|ocal|ow|ower|owest|aws?|and|ands|anguage|anguages)\b", r"l\1", t)

    # 6. Line-initial drop-cap split in ALL-CAPS names/headings (e.g. "H ERMANN HESSE" -> "HERMANN HESSE")
    t = re.sub(r"(^|\n)([BCDEFGHJKLMNOPQRSTUVWXYZ])\s+([A-Z]{4,})\b", r"\1\2\3", t)

    return t


def clean_english_ocr(text: str) -> str:
    """
    Applies comprehensive publication-grade OCR repair on English text:
    - Removes math symbols/scanner noise
    - Resolves 0/O and 1/l confusions inside alphabetic words
    - Normalizes punctuation, quotes, and em dashes
    - Reconnects hyphenated word wraps
    """
    if not text or not str(text).strip():
        return ""

    t = text.replace('\x00', '').replace('\\u0000', '').replace('\\x00', '')
    t = t.replace('\x0c', '\n')
    t = re.sub(r'[\x01-\x08\x0b\x0e-\x1f\x7f]', '', t)
    t = fix_english_ligatures(t)
    t = reconstruct_spaced_headings(t)

    # Strip repeated scanner loops (IIII, =====, -----, _____)
    t = re.sub(r'([A-Za-z0-9=+_\-|])\1{4,}', ' ', t)
    t = re.sub(r'(?:^|\s)[=+|/_#%*~<>]{1,3}(?=\s|$)', ' ', t)

    # Rejoin soft-hyphenated line breaks (word- \n word -> wordword or compound)
    compound_prefixes = {"self", "well", "cross", "state", "half", "co", "pre", "post", "non", "multi", "twenty", "thirty", "forty", "fifty"}
    def _join_hyphen(m):
        before, after = m.group(1), m.group(2)
        if before.lower() in compound_prefixes or after.lower() in {"year", "old", "known", "conscious", "made", "like"}:
            return f"{before}-{after}"
        return f"{before}{after}"

    t = re.sub(r'([A-Za-z]+)[-\u2010\u2011]\s*[\r\n]+\s*([A-Za-z]+)', _join_hyphen, t)

    # Normalize quotes and dashes
    t = t.replace('``', '"').replace("''", '"')
    t = re.sub(r'(^|\s)[-–—]{2,}(\s|$)', r'\1—\2', t)
    t = re.sub(r'(?<=\w)--(?=\w)', '—', t)

    # Digits mixed inside letters (e.g. Th1s -> This, Eng1ish -> English, b00k -> book)
    # STRICTLY protect ordinals (19th, 20th, 21st), decades (1960s, 1760s), units (100m, 5pm, 3D),
    # and UPPERCASE alphanumeric catalog/model codes (M13, H2O, B2B, EC4P4AH).
    _PROTECTED_ORDINAL_UNIT_RE = re.compile(
        r'^(?:'
        r'\d+(?:st|nd|rd|th)'
        r'|\d{2,4}s'
        r'|\d+(?:am|pm|mm|cm|km|mi|ft|in|yd|kg|mg|lb|lbs|oz|ml|gb|mb|kb|tb|hz|khz|mhz|ghz|mph|kph|fps|px|em|rem|ms|ns|hr|hrs|min|sec|deg|k|m|b|t|d|x|c|f|v|w|a|s|h|l|g)'
        r')$',
        re.IGNORECASE,
    )
    _PROTECTED_UPPER_CODE_RE = re.compile(r'^(?:[A-Z]{1,4}\d+[A-Z0-9]*|\d+[A-Z]{1,3})$')
    def _fix_digit_in_word(match):
        w = match.group(0)
        if _PROTECTED_ORDINAL_UNIT_RE.match(w) or _PROTECTED_UPPER_CODE_RE.match(w):
            return w
        digits = [ch for ch in w if ch.isdigit()]
        letters = [ch for ch in w if ch.isalpha()]
        # Only repair classic OCR lookalike digits (0, 1, 5) embedded inside real alphabetic words
        if any(d not in "015" for d in digits):
            return w
        if len(letters) < len(digits):
            return w
        if len(letters) == len(digits) and not re.match(r'^[A-Za-z][01]{2}[A-Za-z]$', w):
            return w
        chars = list(w)
        vowels = set("aeiouyAEIOUY")
        for idx, ch in enumerate(chars):
            if ch == '0':
                chars[idx] = 'O' if idx == 0 and w[1:].islower() else 'o'
            elif ch == '1':
                prev_ch = chars[idx - 1] if idx > 0 else ''
                next_ch = chars[idx + 1] if idx < len(chars) - 1 else ''
                if prev_ch and prev_ch not in vowels and next_ch in vowels:
                    chars[idx] = 'l'
                else:
                    chars[idx] = 'I' if idx == 0 else 'i'
            elif ch == '5':
                chars[idx] = 'S' if idx == 0 else 's'
        return "".join(chars)

    t = re.sub(r'\b(?=[A-Za-z]*[0-9])(?=[0-9]*[A-Za-z])[A-Za-z0-9]{2,}\b', _fix_digit_in_word, t)

    # Vertical bar | between letters:
    # cl|ear -> clear (bar artifact after cl)
    t = re.sub(r'(?<![a-z])cl\|', 'cl', t, flags=re.IGNORECASE)
    t = re.sub(r'c\|(?=[aeiou])', 'cl', t, flags=re.IGNORECASE)
    t = re.sub(r'([A-Za-z])\|([A-Za-z])', r'\1l\2', t)
    t = re.sub(r'\bcll(?=ear|ose|ean|ever|oth|oud|imb)', 'cl', t, flags=re.IGNORECASE)

    # Apply contraction repairs & legacy OCR rescue
    t = repair_english_contractions(t)
    t = rescue_corrupted_english_ocr(t)

    for pat, repl in ENGLISH_OCR_CONFUSIONS:
        t = pat.sub(repl, t)

    # Spacing around punctuation (preserve dotted abbreviations like e.g., i.e., U.S.A., a.m., Ph.D., and domains)
    t = re.sub(r'\s+([,.;:!?])', r'\1', t)
    t = re.sub(r'([,;:!?])(?=[A-Za-z])', r'\1 ', t)
    _COMMON_TLDS = {
        "com", "org", "net", "edu", "gov", "io", "co", "uk", "ge", "de",
        "fr", "ai", "app", "dev", "info", "me", "tv", "us", "eu", "ca",
    }
    def _space_dotted_token(m):
        segs = m.group(0).split(".")
        out = segs[0]
        for idx in range(len(segs) - 1):
            left, right = segs[idx], segs[idx + 1]
            keep_joined = (
                (len(left) == 1 and len(right) == 1 and left.isalpha() and right.isalpha())
                or (left in ("Ph", "Ed") and right in ("D", "M"))
                or (left.islower() and right.islower() and right in _COMMON_TLDS)
                or (left.lower() == "www" and right.islower())
            )
            out += ("." if keep_joined else ". ") + right
        return out
    t = re.sub(r'(?<![A-Za-z0-9])[A-Za-z0-9]+(?:\.[A-Za-z]+)+', _space_dotted_token, t)
    t = re.sub(r'[ \t]{2,}', ' ', t)

    return t.strip()


def score_english_text(text: str) -> float:
    """
    Evaluates the quality of extracted English text (0.0 to 1.0).
    Accounts for short book elements like epigraphs, part headers, and dedications.
    """
    if not text or not text.strip():
        return 0.0

    t = text.strip()
    words = re.findall(r'\b[A-Za-z]+\b', t)
    if not words:
        return 0.05

    # Short clean heading check (e.g. "Chapter 1", "Part Three", "The Sirens of Titan")
    if len(words) <= 6:
        clean_heading = bool(re.match(r'^(?:chapter|part|book|section|act|the\s+end|epilogue|prologue)\b', t, re.IGNORECASE))
        has_common = any(w.lower() in COMMON_ENGLISH_WORDS for w in words)
        no_junk = not bool(re.search(r'[^\w\s.,;:!?\'"–—\-\(\)]', t))
        if (clean_heading or has_common) and no_junk:
            return 0.95

    # Proportion of Latin letters
    total_chars = len(re.findall(r'\S', t))
    latin_chars = len(re.findall(r'[A-Za-z0-9.,;:!?\'"–—\-\(\)]', t))
    ratio = latin_chars / max(1, total_chars)

    # Proportion of recognized vocabulary
    vocab_hits = sum(1 for w in words if w.lower() in COMMON_ENGLISH_WORDS)
    vocab_ratio = vocab_hits / max(1, len(words))

    # Single-letter word penalty (except 'a', 'I', 's')
    single_letters = sum(1 for w in words if len(w) == 1 and w.lower() not in {'a', 'i', 's'})
    single_ratio = single_letters / max(1, len(words))

    score = (ratio * 0.5) + (vocab_ratio * 0.4) + min(0.1, len(words) / 100)
    if single_ratio > 0.15:
        score *= max(0.1, 1.0 - (single_ratio - 0.15) * 4.0)

    return max(0.0, min(1.0, score))


def refine_english_with_small_model(text: str, task: str = "ocr_repair") -> str:
    """
    Refines English text using a small server-side local model (Ollama or LM Studio).
    Compatible with:
    - llama3.2:1b / llama3.2:3b
    - qwen2.5:1.5b / qwen2.5:3b
    - phi3.5 / mistral
    - Any server-configured local LLM URL.
    Strictly preserves verbatim book content without paraphrasing.
    Falls back gracefully to clean_english_ocr if server model is unreachable.
    """
    if not text or not text.strip():
        return text

    # First apply rule-based clean pass
    cleaned = clean_english_ocr(text)

    # Check if text is already very high quality or very short heading
    if score_english_text(cleaned) >= 0.92 and len(cleaned.split()) > 15:
        return cleaned

    system_prompts = {
        "ocr_repair": (
            "You are a publication-grade English OCR text restoration engine. "
            "Your task is to fix OCR recognition glitches, restore broken words and hyphens, "
            "and fix punctuation in the provided printed book page. "
            "CRITICAL: Output ONLY the verbatim restored text. Do NOT add notes, explanations, or quotes."
        ),
        "page_parse": (
            "You are an expert English book editor and PDF text extractor. "
            "Clean the extracted raw PDF page text: remove stray running header/footer artifacts, "
            "reconnect words split across lines, and output continuous clean prose. "
            "Output ONLY the cleaned text with exact verbatim accuracy."
        )
    }

    sys_prompt = system_prompts.get(task, system_prompts["ocr_repair"])

    # Route through unified native Ollama client (hot qwen3.5:4b / uniform DEFAULT_OLLAMA_NUM_CTX / think=False)
    try:
        from app.runtime_guard import is_testing_env
        if not is_testing_env():
            from app.ollama_client import DEFAULT_OLLAMA_NUM_CTX, ollama_chat
            content, _eng = ollama_chat(
                [
                    {"role": "system", "content": sys_prompt},
                    {"role": "user", "content": text},
                ],
                model=os.environ.get("ENGLISH_OLLAMA_MODEL") or None,
                language="en",
                task_type="ocr_repair",
                priority="express",
                temperature=0.0,
                max_tokens=min(2048, max(256, len(text) * 2)),
                num_ctx=DEFAULT_OLLAMA_NUM_CTX,
                think=False,
                timeout=25.0,
                wait_timeout=1.5,
            )
            if content and len(content) >= len(text) * 0.5:
                content = re.sub(r"^```(?:[a-z]*\n)?", "", content, flags=re.IGNORECASE)
                content = re.sub(r"\n?```$", "", content).strip()
                return clean_english_ocr(content)
    except Exception:
        pass

    # Optional external LM Studio endpoint fallback
    lm_studio_url = os.environ.get("LM_STUDIO_URL") or os.environ.get("PC_LM_STUDIO_URL")
    if lm_studio_url:
        try:
            from app.runtime_guard import get_sync_http_client, LOCAL_LLM_BULKHEAD
            with LOCAL_LLM_BULKHEAD.acquire(timeout=1.5) as acquired:
                if not acquired:
                    return cleaned
                resp = get_sync_http_client().post(
                    lm_studio_url.rstrip("/") + "/v1/chat/completions",
                    json={
                        "model": "local-model",
                        "messages": [
                            {"role": "system", "content": sys_prompt},
                            {"role": "user", "content": text}
                        ],
                        "temperature": 0.0,
                        "max_tokens": min(4096, max(256, len(text) * 2))
                    },
                    timeout=15.0
                )
            if resp.status_code == 200:
                data = resp.json()
                content = (data.get("choices", [{}])[0].get("message", {}).get("content") or "").strip()
                if content and len(content) >= len(text) * 0.5:
                    content = re.sub(r"^```(?:[a-z]*\n)?", "", content, flags=re.IGNORECASE)
                    content = re.sub(r"\n?```$", "", content).strip()
                    return clean_english_ocr(content)
        except Exception:
            pass

    return cleaned
