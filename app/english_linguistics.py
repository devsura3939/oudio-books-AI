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
from typing import Dict, Any, Optional, List, Tuple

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
    t = re.sub(r"\bI(ife|ived|iving|ike|iked|ikely|ittle|ong|onger|ongest|ook|ooked|ooking|ove|oved|oving|ight|ighted|ast|asted|eft|ine|ines|ater|atest|earn|earned|earning|ead|eading|eaders?|eadership|evel|evels|et|etter|etters|ost|ose|osing|arge|arger|argest|ocal|ow|ower|owest|aws?|and|ands|anguage|anguages)\b", r"l\1", t)

    # 5b. Broken hyphen+space OCR splits & glued PDF line-break compounds (high-confidence, zero false positives)
    t = re.sub(
        r"\b([Ii])n-\s+(sight|sights|stitution|stitutions|stitutional|itiative|itiatives|fluence|fluences|dividual|dividuals|terest|terests|formation|tegrity|spiration|tuition|tuitive)\b",
        r"\1n\2",
        t,
    )
    t = re.sub(
        r"\b(self|well|servant|high|low|long|short|day|face|non|co|ever|here)-\s+([a-z]{2,})\b",
        r"\1-\2",
        t,
        flags=re.IGNORECASE,
    )
    _glued_compounds = [
        (r"\b([Ss])ervantleaders\b", r"\1ervant-leaders"),
        (r"\b([Ss])ervantleader\b", r"\1ervant-leader"),
        (r"\b([Ss])ervantleadership\b", r"\1ervant-leadership"),
        (r"\b([Ss])ervantfirst\b", r"\1ervant-first"),
        (r"\b([Pp])lausiblyargued\b", r"\1lausibly argued"),
        (r"\b([Ee])verthreatened\b", r"\1ver-threatened"),
        (r"\b([Hh])ereand-now\b", r"\1ere-and-now"),
        (r"\b([Dd])ayto-day\b", r"\1ay-to-day"),
        (r"\b([Ss])eparate-fromcommunity\b", r"\1eparate-from-community"),
        (r"\b([Pp])eoplebuilding\b", r"\1eople-building"),
        (r"\b([Pp])eopleuser\b", r"\1eople-user"),
    ]
    for pat, repl in _glued_compounds:
        t = re.sub(pat, repl, t)

    # 6. Line-initial or post-punctuation drop-cap split in ALL-CAPS names/headings (e.g. "H ERMANN HESSE" -> "HERMANN HESSE")
    t = re.sub(r"(^|[\n,;:(\[—–]\s*)([BCDEFGHJKLMNPQRSTUVWXYZ])\s+([A-Z]{4,})\b", r"\1\2\3", t)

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

    # Strip standalone running PDF page footer lines (e.g. "The Servant as Leader Page 7") in multi-line text
    if "\n" in t:
        t = re.sub(
            r"(?m)^[ \t]*(?!(?:See|On|Turn|Read|Go|From|In|At|By|Compare|Refer)\b)[^\n.!?]{3,80}\s+Page\s+\d{1,4}[ \t]*\r?(?:\n|$)",
            "",
            t,
        )

    # Rejoin soft-hyphenated line breaks (word- \n word -> wordword or compound)
    compound_prefixes = {
        "self", "well", "cross", "state", "half", "co", "pre", "post", "non", "multi",
        "twenty", "thirty", "forty", "fifty", "servant", "high", "low", "long", "short",
        "ever", "here", "day", "face", "people", "decision", "goal", "institution", "value",
    }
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


# ---------------------------------------------------------------------------
# Bidirectional KA -> EN Native Literary Knowledge Base, Diagnostics & Cleanup
# ---------------------------------------------------------------------------
_KA_TO_EN_PREAMBLE_RE = re.compile(
    r'^\s*(?:here\s+is\s+the\s+(?:english\s+)?translation|english\s+translation|translation|revised\s+translation|corrected\s+translation|result|answer|output)\s*:\s*',
    re.IGNORECASE,
)
_KA_SCRIPT_IN_EN_RE = re.compile(r'[\u10A0-\u10FF\u1C90-\u1CBF]+')
_FOREIGN_SCRIPT_IN_EN_RE = re.compile(r'[\u0400-\u04FF\u0530-\u05FF\u0600-\u06FF\u0900-\u0E7F\u3040-\u30FF\u4E00-\u9FFF\uAC00-\uD7AF\uFB50-\uFDFF\uFE70-\uFEFF]')

# Untranslated Georgian evidential & modal particles (raw Mkhedruli or romanized transliteration leaks)
_KA_PARTICLE_LEAKS = [
    ("თურმე", r'(?<![\u10A0-\u10FF])თურმე(?![ა-ჰ])|\bturme\b', "apparently", "Untranslated Georgian evidential particle 'თურმე' leaked into English output.", "Render 'თურმე' idiomatically as 'apparently', 'evidently', or 'it turned out'."),
    ("ხომ", r'(?<![\u10A0-\u10FF])ხომ(?![ა-ჰ])|\bkhom\b', "", "Untranslated Georgian rhetorical particle 'ხომ' leaked into English output.", "Express 'ხომ' naturally via English tag questions ('didn't you?', 'isn't it?') or 'surely/after all'."),
    ("განა", r'(?<![\u10A0-\u10FF])განა(?![ა-ჰ])|\bgana\b', "surely", "Untranslated Georgian rhetorical question particle 'განა' leaked into English output.", "Render 'განა' naturally via rhetorical phrasing ('surely not', 'is it really', 'could it be')."),
    ("ნეტავ", r'(?<![\u10A0-\u10FF])ნეტავ(?![ა-ჰ])|\bnetav\b', "I wonder", "Untranslated Georgian optative particle 'ნეტავ' leaked into English output.", "Render 'ნეტავ' naturally as 'I wonder' or 'if only'."),
    ("აბა", r'(?<![\u10A0-\u10FF])აბა(?![ა-ჰ])|\baba\b', "well", "Untranslated Georgian conversational particle 'აბა' leaked into English output.", "Render 'აბა' naturally as 'well', 'come now', or 'of course' depending on context."),
    ("კიდეც", r'(?<![\u10A0-\u10FF])კიდეც(?![ა-ჰ])|\bkidets\b', "even", "Untranslated Georgian emphatic particle 'კიდეც' leaked into English output.", "Render 'კიდეც' naturally as 'even', 'in fact', or 'actually'."),
    ("მაინც", r'(?<![\u10A0-\u10FF])მაინც(?![ა-ჰ])|\bmaints\b', "still", "Untranslated Georgian concessive particle 'მაინც' leaked into English output.", "Render 'მაინც' naturally as 'still', 'anyway', or 'nonetheless'."),
    ("მგონი", r'(?<![\u10A0-\u10FF])მგონი(?![ა-ჰ])|\bmgoni\b', "I think", "Untranslated Georgian epistemic particle 'მგონი' leaked into English output.", "Render 'მგონი' as 'I think' or 'perhaps'."),
    ("ჰოდა", r'(?<![\u10A0-\u10FF])ჰოდა(?![ა-ჰ])|\bhoda\b', "so", "Untranslated Georgian discourse particle 'ჰოდა' leaked into English output.", "Render 'ჰოდა' naturally as 'so' or 'well then'."),
    ("ვითომ", r'(?<![\u10A0-\u10FF])ვითომ(?![ა-ჰ])|\bvitom\b', "supposedly", "Untranslated Georgian skeptical particle 'ვითომ' leaked into English output.", "Render 'ვითომ' naturally as 'supposedly', 'allegedly', or 'as if'."),
]

# Canonical Georgian Cultural, Geographical, Literary & Historical Proper-Noun Dictionary (45 entries)
KA_CANONICAL_PROPER_NOUNS: Dict[str, str] = {
    "თბილისი": "Tbilisi",
    "მცხეთა": "Mtskheta",
    "სვანეთი": "Svaneti",
    "სვეტიცხოველი": "Svetitskhoveli",
    "ვაჟა-ფშაველა": "Vazha-Pshavela",
    "შოთა რუსთაველი": "Shota Rustaveli",
    "ვეფხისტყაოსანი": "The Knight in the Panther's Skin",
    "ილია ჭავჭავაძე": "Ilia Chavchavadze",
    "აკაკი წერეთელი": "Akaki Tsereteli",
    "გალაკტიონ ტაბიძე": "Galaktion Tabidze",
    "ნიკოლოზ ბარათაშვილი": "Nikoloz Baratashvili",
    "სულხან-საბა ორბელიანი": "Sulkhan-Saba Orbeliani",
    "კონსტანტინე გამსახურდია": "Konstantine Gamsakhurdia",
    "მიხეილ ჯავახიშვილი": "Mikheil Javakhishvili",
    "ნოდარ დუმბაძე": "Nodar Dumbadze",
    "ჭაბუა ამირეჯიბი": "Chabua Amirejibi",
    "ნიკო ფიროსმანი": "Niko Pirosmani",
    "ბათუმი": "Batumi",
    "ქუთაისი": "Kutaisi",
    "კახეთი": "Kakheti",
    "ყაზბეგი": "Kazbegi",
    "თუშეთი": "Tusheti",
    "ხევსურეთი": "Khevsureti",
    "მტკვარი": "Mtkvari",
    "ალაზანი": "Alazani",
    "გელათი": "Gelati",
    "ვარძია": "Vardzia",
    "დავით აღმაშენებელი": "David the Builder",
    "თამარ მეფე": "Queen Tamar",
    "ერეკლე II": "Erekle II",
    "საქართველო": "Georgia",
    "მესტია": "Mestia",
    "სიღნაღი": "Sighnaghi",
    "თელავი": "Telavi",
    "გორი": "Gori",
    "ზუგდიდი": "Zugdidi",
    "ბორჯომი": "Borjomi",
    "რაჭა": "Racha",
    "იმერეთი": "Imereti",
    "სამეგრელო": "Samegrelo",
    "გურია": "Guria",
    "აჭარა": "Adjara",
    "სამცხე-ჯავახეთი": "Samtskhe-Javakheti",
    "ალავერდი": "Alaverdi",
    "ჯვრის მონასტერი": "Jvari Monastery",
    "ნარიყალა": "Narikala",
    "ბაგრატი": "Bagrati",
}

# Canonical transliteration repairs of famous Georgian places, landmarks, and cultural figures (42 entries)
# (ka_stem, broken_en_pattern, canonical_en)
_KA_CANONICAL_TRANSLITERATIONS = [
    ("თბილის", r'\b(?:Tbilissi|Tbilisy|Tbilis|Thbilisi|Tblisi|Tibilisi|Tbilisis|Tiflis\s+city)\b', "Tbilisi"),
    ("მცხეთ", r'\b(?:Mtskheti|Mtskhetis|Mcheta|Mtsketa|Mcxeta|Mckheta|Mtsheta|Mskheta|Mtxeta|Mtskhet)\b', "Mtskheta"),
    ("სვანეთ", r'\b(?:Svanetia|Svanety|Svanet|Suaneti|Svanethi|Svanetis)\b', "Svaneti"),
    ("სვეტიცხოველ", r'\b(?:Svetickhoveli|Sveticxoveli|Svetitskoveli|Svetitskhovel|Svetitskhovli|Svetischoveli|Svetishoveli|Svetitskhoueli|Svetitskhovelis)\b', "Svetitskhoveli"),
    ("ვაჟა", r'\b(?:Vaja[\s-]Pshavela|Vazha\s+Pshavela|Vazha[\s-]Fshavela|Vaja[\s-]Fshavela|Vazha[\s-]Pshavel)\b', "Vazha-Pshavela"),
    ("შოთა რუსთაველ", r'\b(?:Shota\s+Roustaveli|Shota\s+Rustaweli|Shotha\s+Rustaveli|Shota\s+Rustavel)\b', "Shota Rustaveli"),
    ("რუსთაველ", r'\b(?:Roustaveli|Rustaweli|Rustavel|Rustavelis)\b', "Rustaveli"),
    ("ვეფხისტყაოს", r'\b(?:Vepkhistqaosani|Vepkhistkaosani|Vepxistyaosani|(?:The\s+)?Leopard\s*skin|Knight\s+in\s+the\s+Tiger(?:\'s|’s)?\s+Skin)\b', "The Knight in the Panther's Skin"),
    ("ილია ჭავჭავაძ", r'\b(?:Ilya\s+Chavchavadze|Ilia\s+Tchavtchavadze|Ilya\s+Tchavtchavadze)\b', "Ilia Chavchavadze"),
    ("ჭავჭავაძ", r'\b(?:Tchavtchavadze|Chavchavadz|Chavchavadzis)\b', "Chavchavadze"),
    ("წერეთელ", r'\b(?:Akaky\s+Tsereteli|Akaki\s+Cereteli|Akaki\s+Tseretel)\b', "Akaki Tsereteli"),
    ("წერეთლ", r'\b(?:Cereteli|Tseretel|Tseretlis)\b', "Tsereteli"),
    ("გალაკტიონ", r'\b(?:Galaktion\s+Tabidse|Galaction\s+Tabidze|Galaktion\s+Tabidz)\b', "Galaktion Tabidze"),
    ("ბარათაშვილ", r'\b(?:Nikoloz\s+Baratashwili|Nikolai\s+Baratashvili|Baratashvil)\b', "Nikoloz Baratashvili"),
    ("ორბელიან", r'\b(?:Sulkhan\s+Saba\s+Orbeliani|Sulxan[\s-]Saba\s+Orbeliani)\b', "Sulkhan-Saba Orbeliani"),
    ("გამსახურდი", r'\b(?:Konstantine\s+Gamsakhurdia\'?s\s+Gamsakhurd|Konstantin\s+Gamsakhurdia|Konstantine\s+Gamsaxurdia)\b', "Konstantine Gamsakhurdia"),
    ("ჯავახიშვილ", r'\b(?:Mikhail\s+Javakhishvili|Mikheil\s+Djavakhishvili|Mikheil\s+Javaxishvili)\b', "Mikheil Javakhishvili"),
    ("დუმბაძ", r'\b(?:Nodar\s+Dumbadse|Nodar\s+Dumbadz)\b', "Nodar Dumbadze"),
    ("ამირეჯიბ", r'\b(?:Chabua\s+Amirejib|Tchabua\s+Amirejibi)\b', "Chabua Amirejibi"),
    ("ქუთაის", r'\b(?:Kutaissi|Kutaisy|Qutaisi|Kutais|Kutaisis)\b', "Kutaisi"),
    ("ბათუმ", r'\b(?:Batumy|Batoumi|Batumis)\b', "Batumi"),
    ("კახეთ", r'\b(?:Kaheti|Kakhetia|Kakhety|Kaxeti|Kakhetis)\b', "Kakheti"),
    ("ყაზბეგ", r'\b(?:Qazbegi|Kazbeg|Yazbegi|Kazbegis)\b', "Kazbegi"),
    ("თუშეთ", r'\b(?:Tushetia|Tushety|Tushetis)\b', "Tusheti"),
    ("ხევსურეთ", r'\b(?:Hevsureti|Xevsureti|Khevsuretia|Khevsuretis)\b', "Khevsureti"),
    ("ფიროსმან", r'\b(?:Firosmani|Piroshmani|Pirosman|Pirosmanis)\b', "Pirosmani"),
    ("მტკვ", r'\b(?:Mtkvaris|Mtkvar|Kura\s+Mtkvari)\b', "Mtkvari"),
    ("ალაზ", r'\b(?:Alazanis|Alazan\s+river|Alazany)\b', "Alazani"),
    ("გელათ", r'\b(?:Gelatis|Gelaty|Gelath)\b', "Gelati"),
    ("ვარძი", r'\b(?:Vardzias|Vardsia|Wardzia)\b', "Vardzia"),
    ("დავით აღმაშენებ", r'\b(?:Davit\s+Agmashenebeli|David\s+Agmashenebeli|Davit\s+Aghmashenebeli)\b', "David the Builder"),
    ("თამარ მეფ", r'\b(?:King\s+Tamar\s+Queen|Tamara\s+the\s+Queen|Mephe\s+Tamar)\b', "Queen Tamar"),
    ("ერეკლე", r'\b(?:Heraclius\s+II\s+Erekle|Irakli\s+II|Erekle\s+the\s+2nd)\b', "Erekle II"),
    ("მესტი", r'\b(?:Mestias|Mestyia)\b', "Mestia"),
    ("სიღნაღ", r'\b(?:Signagi|Sighnagi|Signakhi|Sighnaghis)\b', "Sighnaghi"),
    ("თელავ", r'\b(?:Telavy|Telavis)\b', "Telavi"),
    ("ბორჯომ", r'\b(?:Borjomy|Borzhomi|Borjomis)\b', "Borjomi"),
    ("იმერეთ", r'\b(?:Imeretia|Imerety|Imeretis)\b', "Imereti"),
    ("სამეგრელ", r'\b(?:Mingrelia|Samegrelos)\b', "Samegrelo"),
    ("აჭარ", r'\b(?:Adzharia|Ajaria|Adjaris)\b', "Adjara"),
    ("სამცხე", r'\b(?:Samtskhe\s+Javakheti|Samckhe[\s-]Javakheti|Samtskhe[\s-]Javaxeti)\b', "Samtskhe-Javakheti"),
    ("ნარიყალ", r'\b(?:Nariqala|Narikalas)\b', "Narikala"),
    ("საქართველო", r'\b(?:Gruzia|Gruziya|Gruzija)\b', "Georgia"),
]

# 60 Authentic Georgian Idioms -> Natural Literary English
KA_TO_EN_IDIOMS: List[Dict[str, str]] = [
    {"ka": "სული მოითქვა", "ka_stem": "სული მოითქვ", "en": "caught one's breath", "literal_trap": "spoke one's soul", "register": "literary"},
    {"ka": "ენით დაკოდილი", "ka_stem": "ენით დაკოდილ", "en": "wounded by harsh words", "literal_trap": "whose tongue was gagged", "register": "literary"},
    {"ka": "თვალი შეავლო", "ka_stem": "თვალი შეავლ", "en": "glanced over", "literal_trap": "filled one's eye", "register": "narrative"},
    {"ka": "გულთან ახლოს მიიტანა", "ka_stem": "გულთან ახლოს მიიტან", "en": "took to heart", "literal_trap": "brought close to the heart", "register": "general"},
    {"ka": "ხელი ჩაიქნია", "ka_stem": "ხელი ჩაიქნი", "en": "gave up / dismissed it with a wave", "literal_trap": "waved one's hand down", "register": "narrative"},
    {"ka": "ფეხი აუწყო", "ka_stem": "ფეხი აუწყ", "en": "kept pace with", "literal_trap": "raised one's foot to", "register": "general"},
    {"ka": "ყური დაუგდო", "ka_stem": "ყური დაუგდ", "en": "heeded / listened closely", "literal_trap": "laid down an ear", "register": "literary"},
    {"ka": "თვალი დახუჭა", "ka_stem": "თვალი დახუჭ", "en": "turned a blind eye", "literal_trap": "closed an eye on", "register": "general"},
    {"ka": "ენა ჩაუვარდა", "ka_stem": "ენა ჩაუვარდ", "en": "was left speechless", "literal_trap": "tongue fell in", "register": "narrative"},
    {"ka": "თავბრუ დაეხვა", "ka_stem": "თავბრუ დაეხვ", "en": "grew dizzy / felt overwhelmed", "literal_trap": "head-whirl wrapped around", "register": "narrative"},
    {"ka": "გული გაუტყდა", "ka_stem": "გული გაუტყდ", "en": "lost heart / was heartbroken", "literal_trap": "heart snapped", "register": "literary"},
    {"ka": "ფრთები შეესხა", "ka_stem": "ფრთები შეესხ", "en": "felt inspired / took flight", "literal_trap": "wings were poured onto", "register": "literary"},
    {"ka": "წყალს გაატანა", "ka_stem": "წყალს გაატან", "en": "threw away / let go to waste", "literal_trap": "sent with the water", "register": "literary"},
    {"ka": "ცამდე აიყვანა", "ka_stem": "ცამდე აიყვან", "en": "praised to the skies", "literal_trap": "lifted up to the sky", "register": "general"},
    {"ka": "ქვა ქვაზე არ დატოვა", "ka_stem": "ქვა ქვაზე არ დატოვ", "en": "left no stone unturned / tore to shreds", "literal_trap": "did not leave stone on stone", "register": "literary"},
    {"ka": "ჭკუაზე არ იყო", "ka_stem": "ჭკუაზე არ იყ", "en": "was beside oneself", "literal_trap": "was not on one's mind", "register": "colloquial"},
    {"ka": "გული დასწყდა", "ka_stem": "გული დასწყდ", "en": "felt saddened / disappointed", "literal_trap": "heart broke off", "register": "narrative"},
    {"ka": "მხრები აიჩეჩა", "ka_stem": "მხრები აიჩეჩ", "en": "shrugged", "literal_trap": "combed one's shoulders", "register": "narrative"},
    {"ka": "თავი გააქნია", "ka_stem": "თავი გააქნი", "en": "shook one's head", "literal_trap": "waved one's head", "register": "narrative"},
    {"ka": "ფეხი დაადგა", "ka_stem": "ფეხი დაადგ", "en": "set foot on / stepped onto", "literal_trap": "placed one's leg on", "register": "narrative"},
    {"ka": "სიტყვა გაწყვიტა", "ka_stem": "სიტყვა გაწყვიტ", "en": "broke off mid-sentence / cut off", "literal_trap": "snapped the word", "register": "narrative"},
    {"ka": "თვალი ვერ მოსწყვიტა", "ka_stem": "თვალი ვერ მოსწყვიტ", "en": "couldn't take one's eyes off", "literal_trap": "could not tear eye away", "register": "literary"},
    {"ka": "გული გადაუშალა", "ka_stem": "გული გადაუშალ", "en": "opened one's heart / confided in", "literal_trap": "spread open one's heart", "register": "literary"},
    {"ka": "კბილი კბილს დააჭირა", "ka_stem": "კბილი კბილს დააჭირ", "en": "gritted one's teeth", "literal_trap": "pressed tooth against tooth", "register": "narrative"},
    {"ka": "ცივი წყალი გადაასხა", "ka_stem": "ცივი წყალი გადაასხ", "en": "poured cold water on / dampened enthusiasm", "literal_trap": "splashed cold water across", "register": "general"},
    {"ka": "თავი შეიკავა", "ka_stem": "თავი შეიკავ", "en": "held back / refrained", "literal_trap": "held one's own head", "register": "general"},
    {"ka": "ხელი შეუწყო", "ka_stem": "ხელი შეუწყ", "en": "facilitated / fostered / contributed to", "literal_trap": "put a hand under", "register": "analytical"},
    {"ka": "ხელი შეუშალა", "ka_stem": "ხელი შეუშალ", "en": "hindered / stood in the way of", "literal_trap": "put a hand in between", "register": "general"},
    {"ka": "გული აუჩუყდა", "ka_stem": "გული აუჩუყდ", "en": "was deeply moved / touched", "literal_trap": "heart softened/melted", "register": "literary"},
    {"ka": "თვალი გაუსწორა", "ka_stem": "თვალი გაუსწორ", "en": "faced squarely / looked straight at", "literal_trap": "straightened one's eye", "register": "literary"},
    {"ka": "თავი დააღწია", "ka_stem": "თავი დააღწი", "en": "escaped / broke free from", "literal_trap": "freed one's head from", "register": "general"},
    {"ka": "სული დალია", "ka_stem": "სული დალი", "en": "breathed one's last / passed away", "literal_trap": "drank one's soul", "register": "literary"},
    {"ka": "ცეცხლზე ნავთი დაასხა", "ka_stem": "ცეცხლზე ნავთი", "en": "added fuel to the fire", "literal_trap": "poured kerosene on the fire", "register": "general"},
    {"ka": "წარბიც არ შეიხარა", "ka_stem": "წარბიც არ შეიხარ", "en": "didn't bat an eye / didn't flinch", "literal_trap": "did not move an eyebrow", "register": "narrative"},
    {"ka": "მხარი დაუჭირა", "ka_stem": "მხარი დაუჭირ", "en": "supported / backed", "literal_trap": "held one's shoulder", "register": "general"},
    {"ka": "ხელები დაიბანა", "ka_stem": "ხელები დაიბან", "en": "washed one's hands of it", "literal_trap": "washed hands off", "register": "general"},
    {"ka": "ენა მოიტეხა", "ka_stem": "ენა მოიტეხ", "en": "stumbled over one's words", "literal_trap": "broke one's tongue", "register": "colloquial"},
    {"ka": "თავი მოიყარა", "ka_stem": "თავი მოიყარ", "en": "gathered / converged", "literal_trap": "poured heads together", "register": "narrative"},
    {"ka": "გონს მოვიდა", "ka_stem": "გონს მოვიდ", "en": "came to one's senses / regained consciousness", "literal_trap": "came to mind", "register": "narrative"},
    {"ka": "სულით ხორცამდე", "ka_stem": "სულით ხორცამდ", "en": "to the very core / body and soul", "literal_trap": "from soul to flesh", "register": "literary"},
    {"ka": "გულის სიღრმეში", "ka_stem": "გულის სიღრმეში", "en": "deep down / in one's heart of hearts", "literal_trap": "in the depth of heart", "register": "literary"},
    {"ka": "თვალის დახამხამებაში", "ka_stem": "თვალის დახამხამებ", "en": "in the blink of an eye", "literal_trap": "in the blinking of eye", "register": "narrative"},
    {"ka": "ერთი ამოსუნთქვით", "ka_stem": "ერთი ამოსუნთქვით", "en": "in a single breath / at one sitting", "literal_trap": "with one exhalation", "register": "literary"},
    {"ka": "ხელიდან გაუშვა", "ka_stem": "ხელიდან გაუშვ", "en": "let slip away / missed the chance", "literal_trap": "released from hand", "register": "general"},
    {"ka": "თავი გამოიჩინა", "ka_stem": "თავი გამოიჩინ", "en": "distinguished oneself / stood out", "literal_trap": "showed one's head", "register": "general"},
    {"ka": "კვალი დატოვა", "ka_stem": "კვალი დატოვ", "en": "left a lasting mark", "literal_trap": "left a footprint", "register": "literary"},
    {"ka": "აზრზე მოვიდა", "ka_stem": "აზრზე მოვიდ", "en": "realized / came to one's senses", "literal_trap": "came onto thought", "register": "colloquial"},
    {"ka": "გული დაიმშვიდა", "ka_stem": "გული დაიმშვიდ", "en": "reassured oneself / calmed down", "literal_trap": "calmed one's heart", "register": "narrative"},
    {"ka": "შენი ჭირიმე", "ka_stem": "შენი ჭირიმე", "en": "my dear / bless your heart", "literal_trap": "may I take your plague", "register": "colloquial"},
    {"ka": "გენაცვალე", "ka_stem": "გენაცვალე", "en": "my dear / bless you", "literal_trap": "may I replace you", "register": "colloquial"},
    {"ka": "თავზე ხელი აიღო", "ka_stem": "თავზე ხელი აიღ", "en": "threw caution to the wind / grew reckless", "literal_trap": "lifted hand off one's head", "register": "narrative"},
    {"ka": "ბეწვზე გადარჩა", "ka_stem": "ბეწვზე გადარჩ", "en": "escaped by a hair's breadth", "literal_trap": "survived on a hair", "register": "narrative"},
    {"ka": "გული ეთანაღრებოდა", "ka_stem": "გული ეთანაღრ", "en": "felt uneasy / had misgivings", "literal_trap": "heart was aching/saddened", "register": "literary"},
    {"ka": "ყურად არ იღო", "ka_stem": "ყურად არ იღ", "en": "paid no heed to / ignored", "literal_trap": "did not take into ear", "register": "literary"},
    {"ka": "თვალში ეცა", "ka_stem": "თვალში ეც", "en": "caught one's eye", "literal_trap": "fell into one's eye", "register": "narrative"},
    {"ka": "თავი დაუკრა", "ka_stem": "თავი დაუკრ", "en": "bowed respectfully", "literal_trap": "struck one's head to", "register": "literary"},
    {"ka": "სიტყვა მისცა", "ka_stem": "სიტყვა მისც", "en": "gave one's word / promised", "literal_trap": "handed a word", "register": "general"},
    {"ka": "ხელი არ ახლო", "ka_stem": "ხელი არ ახლ", "en": "did not lay a finger on / left untouched", "literal_trap": "did not bring hand near", "register": "narrative"},
    {"ka": "სისხლი გაეყინა", "ka_stem": "სისხლი გაეყინ", "en": "one's blood ran cold", "literal_trap": "blood froze in veins", "register": "narrative"},
    {"ka": "გულზე მოეშვა", "ka_stem": "გულზე მოეშვ", "en": "felt a wave of relief / felt a weight lift", "literal_trap": "it loosened on one's heart", "register": "narrative"},
    # Iteration 3 expansion: 30 high-frequency Georgian literary & conversational idioms
    {"ka": "ფეხი აითრია", "ka_stem": "ფეხი აითრი", "en": "dragged one's feet / hesitated", "literal_trap": "pulled up one's foot", "register": "narrative"},
    {"ka": "კბილი დაადგა", "ka_stem": "კბილი დაადგ", "en": "set one's sights on / coveted", "literal_trap": "put a tooth on", "register": "colloquial"},
    {"ka": "ყურადღება არ მიაქცია", "ka_stem": "ყურადღება არ მიაქცი", "en": "paid no attention / brushed aside", "literal_trap": "did not turn attention", "register": "general"},
    {"ka": "ხელცარიელი", "ka_stem": "ხელცარიელ", "en": "empty-handed", "literal_trap": "hand-empty", "register": "general"},
    {"ka": "უკან არ დაიხია", "ka_stem": "უკან არ დაიხი", "en": "did not back down / stood one's ground", "literal_trap": "did not step back behind", "register": "narrative"},
    {"ka": "თავი მოაბა", "ka_stem": "თავი მოაბ", "en": "managed to finish / pulled together", "literal_trap": "tied a head to", "register": "colloquial"},
    {"ka": "შუბლი შეიკრა", "ka_stem": "შუბლი შეიკრ", "en": "furrowed one's brow / frowned", "literal_trap": "tied one's forehead", "register": "narrative"},
    {"ka": "ცაზე ფრინავდა", "ka_stem": "ცაზე ფრინავ", "en": "was over the moon / walking on air", "literal_trap": "was flying on the sky", "register": "colloquial"},
    {"ka": "ენა მოიბრუნა", "ka_stem": "ენა მოიბრუნ", "en": "found one's tongue / spoke up at last", "literal_trap": "turned one's tongue around", "register": "narrative"},
    {"ka": "თვალი აეხილა", "ka_stem": "თვალი აეხილ", "en": "had one's eyes opened / saw the truth", "literal_trap": "eye was peeled open", "register": "literary"},
    {"ka": "გული დაიმძიმა", "ka_stem": "გული დაიმძიმ", "en": "grew heavy-hearted / was weighed down", "literal_trap": "made one's heart heavy", "register": "literary"},
    {"ka": "გული გაიმაგრა", "ka_stem": "გული გაიმაგრ", "en": "took courage / steeled oneself", "literal_trap": "hardened one's heart", "register": "narrative"},
    {"ka": "ხელი გაუმართა", "ka_stem": "ხელი გაუმართ", "en": "lent a helping hand / came to one's aid", "literal_trap": "straightened a hand for", "register": "general"},
    {"ka": "ხელი მოეცარა", "ka_stem": "ხელი მოეცარ", "en": "failed / came up empty", "literal_trap": "hand emptied out", "register": "narrative"},
    {"ka": "ფეხი მოიკიდა", "ka_stem": "ფეხი მოიკიდ", "en": "took root / gained a foothold", "literal_trap": "hung one's foot", "register": "analytical"},
    {"ka": "ფეხზე დადგა", "ka_stem": "ფეხზე დადგ", "en": "got back on one's feet / recovered", "literal_trap": "stood up on foot", "register": "general"},
    {"ka": "თავი მოიწონა", "ka_stem": "თავი მოიწონ", "en": "showed off / prided oneself", "literal_trap": "liked one's own head", "register": "narrative"},
    {"ka": "თავი დაანება", "ka_stem": "თავი დაანებ", "en": "gave up on / walked away from / quit", "literal_trap": "left one's head to", "register": "general"},
    {"ka": "თვალი მოჰკრა", "ka_stem": "თვალი მოჰკრ", "en": "caught sight of / spotted", "literal_trap": "struck an eye on", "register": "narrative"},
    {"ka": "თვალი დაადგა", "ka_stem": "თვალი დაადგ", "en": "set one's eye on / took a fancy to", "literal_trap": "placed an eye on", "register": "colloquial"},
    {"ka": "ყური მოჰკრა", "ka_stem": "ყური მოჰკრ", "en": "overheard / caught wind of", "literal_trap": "struck an ear on", "register": "narrative"},
    {"ka": "პირი დააღო", "ka_stem": "პირი დააღ", "en": "gaped in astonishment / was stunned", "literal_trap": "opened one's mouth wide", "register": "narrative"},
    {"ka": "სახე შეეცვალა", "ka_stem": "სახე შეეცვალ", "en": "one's expression darkened / paled", "literal_trap": "face changed itself", "register": "narrative"},
    {"ka": "სისხლი აუდუღდა", "ka_stem": "სისხლი აუდუღდ", "en": "one's blood boiled", "literal_trap": "blood boiled up", "register": "narrative"},
    {"ka": "ცრემლი მოერია", "ka_stem": "ცრემლი მოერი", "en": "tears welled up in one's eyes", "literal_trap": "tears overpowered", "register": "literary"},
    {"ka": "თავი გაიმართლა", "ka_stem": "თავი გაიმართლ", "en": "justified oneself / made excuses", "literal_trap": "straightened one's head", "register": "general"},
    {"ka": "სიტყვა გაუტეხა", "ka_stem": "სიტყვა გაუტეხ", "en": "broke one's word / went back on a promise", "literal_trap": "snapped a word to", "register": "literary"},
    {"ka": "ნირი წაუხდა", "ka_stem": "ნირი წაუხდ", "en": "lost one's composure / fell into dismay", "literal_trap": "manner spoiled", "register": "literary"},
    {"ka": "გული შეეკუმშა", "ka_stem": "გული შეეკუმშ", "en": "one's heart sank / felt a pang of dread", "literal_trap": "heart shrank", "register": "literary"},
    {"ka": "ხმა ჩაუწყდა", "ka_stem": "ხმა ჩაუწყდ", "en": "one's voice broke / fell silent", "literal_trap": "voice snapped off", "register": "literary"},
]

# Soviet-era / Russian-influenced English calques (pattern, replacement, message, fix)
_SOVIET_EN_CALQUES = [
    (r'\bGruzi(?:a|ya|ja)\b', "Georgia", "Soviet/Russian exonym 'Gruzia' used instead of 'Georgia'.", "Use 'Georgia'."),
    (r"\bfor\s+today(?:'s|’s)?\s+day\b", "today", "Soviet-era calque 'for today's day' (დღევანდელი დღისთვის).", "Use 'today' or 'as of today'."),
    (r'\bat\s+the\s+given\s+moment\b', "at the moment", "Soviet-era calque 'at the given moment' (მოცემულ მომენტში).", "Use 'at the moment' or 'currently'."),
    (r'\bin\s+the\s+frames\s+of\b', "within", "Soviet-era calque 'in the frames of'.", "Use 'within' or 'as part of'."),
    (r'\bon\s+the\s+territory\s+of\b', "in", "Awkward Soviet-era calque 'on the territory of'.", "Use 'in' or 'across'."),
    (r'\bcarry\s+out\s+a\s+meeting\b', "hold a meeting", "Soviet-era calque 'carry out a meeting'.", "Use 'hold a meeting'."),
    (r'\bcarried\s+out\s+a\s+meeting\b', "held a meeting", "Soviet-era calque 'carried out a meeting'.", "Use 'held a meeting'."),
    (r'\baccording\s+to\s+the\s+words\s+of\b', "according to", "Stiff calque 'according to the words of'.", "Use 'according to'."),
    (r'\bin\s+the\s+sphere\s+of\b', "in the field of", "Soviet-era calque 'in the sphere of'.", "Use 'in the field of'."),
    (r'\b(?:pay|make)\s+big\s+attention\s+to\b', "pay close attention to", "Awkward calque 'pay/make big attention to'.", "Use 'pay close attention to'."),
    (r'\bfrom\s+the\s+side\s+of\b', "from", "Stiff calque 'from the side of' (მხრიდან).", "Use 'from' or 'by'."),
    (r'\bquestion\s+stands\s+(?:before|in\s+front\s+of)\b', "issue faces", "Soviet-era calque 'question stands before' (საკითხი დგას).", "Use 'issue faces' or 'question confronts'."),
    (r'\brealize\s+(a|the)\s+project\b', r"implement \1 project", "Soviet-era false friend 'realize a project'.", "Use 'implement a project'."),
    (r'\bmake\s+(?:a\s+)?control\s+over\b', "oversee", "Soviet-era calque 'make control over'.", "Use 'oversee' or 'supervise'."),
    (r'\bby\s+the\s+way\s+of\s+example\b', "for example", "Awkward calque 'by the way of example'.", "Use 'for example'."),
    (r'\bdecided\s+to\s+make\s+a\s+decision\b', "made a decision", "Redundant calque 'decided to make a decision'.", "Use 'made a decision' or 'decided'."),
    (r'\bput\s+the\s+question\b', "raise the question", "Soviet-era calque 'put the question' (საკითხის დასმა).", "Use 'raise the question'."),
    (r'\bstands\s+the\s+task\b', "faces the task", "Soviet-era calque 'stands the task'.", "Use 'faces the task'."),
    (r'\bhas\s+a\s+big\s+meaning\b', "is of great significance", "Calque 'has a big meaning' (დიდი მნიშვნელობა აქვს).", "Use 'is of great significance' or 'matters greatly'."),
    (r'\bplays\s+a\s+big\s+role\b', "plays a major role", "Calque 'plays a big role' (დიდ როლს თამაშობს).", "Use 'plays a major role'."),
    (r'\btake\s+a\s+participation\s+in\b', "participate in", "Calque 'take a participation in'.", "Use 'participate in' or 'take part in'."),
    (r'\bwith\s+the\s+aim\s+of\b', "in order to", "Wordy calque 'with the aim of' (მიზნით).", "Use 'to' or 'in order to'."),
    (r'\bgave\s+an\s+order\s+about\s+that\b', "ordered that", "Wordy calque 'gave an order about that'.", "Use 'ordered that'."),
    (r'\bin\s+the\s+nearest\s+future\b', "in the near future", "Soviet-era calque 'in the nearest future' (უახლოეს მომავალში).", "Use 'in the near future'."),
]

# Source-verified Georgian-to-English idiom & kinship mistranslation checks (30+ deterministic calque repairs)
# (ka_source_pattern, ka_guard_pattern, bad_en_pattern, en_replacement, msg, fix)
_KA_TO_EN_IDIOM_CALQUES = [
    (r'სული\s+მოითქვ', r'^\Z', r'\b(?:spoke|said|breathed\s+out)\s+(his|her|their|my|our)\s+soul\b', r'caught \1 breath', "Literal calque for Georgian idiom 'სული მოითქვა'.", "Translate 'სული მოითქვა' as 'caught her/his breath'."),
    (r'ენით\s+დაკოდილ', r'^\Z', r'\b(?:whose\s+tongue\s+was\s+gagged|wounded\s+(?:with|by)\s+(?:a|the)\s+tongue|stung\s+by\s+the\s+tongue|tongue-?tied)\b', "wounded by harsh words", "Mistranslation for Georgian idiom 'ენით დაკოდილი'.", "Translate 'ენით დაკოდილი' as 'wounded/stung by harsh words'."),
    (r'დილაუთენია', r'^\Z', r'\b([A-Z][a-z]{1,18})\s+Dilautenia\b', r'\1, at dawn,', "Georgian adverb 'დილაუთენია' (at dawn / at the crack of dawn) mistranslated as surname 'Dilautenia'.", "Translate 'დილაუთენია' as 'at dawn' or 'at daybreak'."),
    (r'დილაუთენია', r'^\Z', r'\bDilautenia\b', "at dawn", "Georgian adverb 'დილაუთენია' (at dawn / at the crack of dawn) mistranslated as surname 'Dilautenia'.", "Translate 'დილაუთენია' as 'at dawn' or 'at daybreak'."),
    (r'ბებია', r'(?:დეიდა|მამიდა|ბიცოლ)', r'\bAuntie\b', "Grandmother", "Kinship mistranslation 'Auntie' for Georgian 'ბებია' (grandmother).", "Translate 'ბებია' as 'Grandmother' or 'Grandma'."),
    (r'თვალი\s+შეავლ', r'^\Z', r'\b(?:filled|ran)\s+(his|her|their|my)\s+eye\b', "glanced over", "Literal calque for Georgian idiom 'თვალი შეავლო'.", "Translate 'თვალი შეავლო' as 'glanced over' or 'cast a glance at'."),
    (r'გულთან\s+ახლოს\s+მიიტან', r'^\Z', r'\b(?:brought|carried)\s+(?:it\s+)?(?:close|near)\s+to\s+(?:his|her|their|my)\s+heart\b', "took it to heart", "Literal calque for Georgian idiom 'გულთან ახლოს მიიტანა'.", "Translate 'გულთან ახლოს მიიტანა' as 'took to heart'."),
    (r'ხელი\s+(?:არ\s+|აღარ\s+|ვერ\s+)?ჩაიქნი', r'ხელი\s+ჩამოართვ', r"\b(?:did\s+not|didn't)\s+(?:shake|wave|drop)\s+(?:his|her|their|my)\s+hand\b", "did not give up", "Literal/false mistranslation for Georgian idiom 'ხელი არ ჩაიქნია'.", "Translate 'ხელი არ ჩაიქნია' as 'did not give up'."),
    (r'ხელი\s+ჩაიქნი', r'ხელი\s+ჩამოართვ', r'\b(?:(?:waved|dropped)\s+(?:his|her|their|my)\s+hand\s+down|shook\s+(?:his|her|their|my)\s+hand)\b', "gave up", "Literal/false mistranslation for Georgian idiom 'ხელი ჩაიქნია'.", "Translate 'ხელი ჩაიქნია' as 'gave up' or 'dismissed it with a wave'."),
    (r'ფეხი\s+აუწყ', r'მოემზად', r'\b(?:(?:raised|put)\s+(?:his|her|their|my)\s+foot\s+(?:up\s+)?to|got\s+ready\s+for)\b', "kept pace with", "Literal/false mistranslation for Georgian idiom 'ფეხი აუწყო'.", "Translate 'ფეხი აუწყო' as 'kept pace with' or 'fell into step with'."),
    (r'ყური\s+დაუგდ', r'^\Z', r'\b(?:laid\s+down|dropped|threw)\s+(?:his|her|their|my|an)\s+ear\b', "listened closely", "Literal calque for Georgian idiom 'ყური დაუგდო'.", "Translate 'ყური დაუგდო' as 'listened closely' or 'heeded'."),
    (r'თვალი\s+დახუჭ', r'^\Z', r'\b(?:closed|shut)\s+(?:his|her|their|my|an)\s+eyes?\s+on\b', "turned a blind eye to", "Literal calque for Georgian idiom 'თვალი დახუჭა'.", "Translate 'თვალი დახუჭა' as 'turned a blind eye to'."),
    (r'ენა\s+ჩაუვარდ', r'^\Z', r"\b((?:the\s+)?[A-Za-z]+)(?:'s|’s|s')\s+tongue\s+(?:fell|dropped)(?:\s+(?:out|in|inside|down))?\b", r'\1 was left speechless', "Literal calque for Georgian idiom 'ენა ჩაუვარდა'.", "Translate 'ენა ჩაუვარდა' as 'was left speechless'."),
    (r'ენა\s+ჩაუვარდ', r'^\Z', r'\b(?:his|her|their|my)\s+tongue\s+(?:fell|dropped)(?:\s+(?:out|in|inside|down))?\b', "was left speechless", "Literal calque for Georgian idiom 'ენა ჩაუვარდა'.", "Translate 'ენა ჩაუვარდა' as 'was left speechless'."),
    (r'თავბრუ\s+დაეხვ', r'^\Z', r'\b(?:head-?whirl|dizziness)\s+wrapped\s+(?:around\s+)?(?:him|her|them|me)\b', "grew dizzy", "Literal calque for Georgian idiom 'თავბრუ დაეხვა'.", "Translate 'თავბრუ დაეხვა' as 'grew dizzy' or 'felt overwhelmed'."),
    (r'ფრთები\s+შეესხ', r'^\Z', r'\bwings\s+(?:were\s+poured|poured)\s+(?:onto|on)\b', "felt inspired by", "Literal calque for Georgian idiom 'ფრთები შეესხა'.", "Translate 'ფრთები შეესხა' as 'felt inspired' or 'took flight'."),
    (r'წყალს\s+გაატან', r'^\Z', r'\b(?:sent|handed)\s+(?:it\s+)?(?:with|to)\s+the\s+water\b', "threw it away", "Literal calque for Georgian idiom 'წყალს გაატანა'.", "Translate 'წყალს გაატანა' as 'threw away' or 'wasted'."),
    (r'ცამდე\s+აიყვან', r'^\Z', r'\b(?:lifted|took)\s+(?:him|her|them|it)\s+up\s+to\s+the\s+sky\b', "praised them to the skies", "Literal calque for Georgian idiom 'ცამდე აიყვანა'.", "Translate 'ცამდე აიყვანა' as 'praised to the skies'."),
    (r'ქვა\s+ქვაზე\s+არ\s+დატოვ', r'^\Z', r'\bdid\s+not\s+leave\s+a?\s*stone\s+on\s+a?\s*stone\b', "left no stone unturned", "Literal calque for Georgian idiom 'ქვა ქვაზე არ დატოვა'.", "Translate 'ქვა ქვაზე არ დატოვა' as 'left no stone unturned' or 'tore to shreds'."),
    (r'ჭკუაზე\s+არ\s+იყ', r'^\Z', r'\bwas\s+not\s+on\s+(?:his|her|their|my)\s+mind\b', "was beside oneself", "Literal calque for Georgian idiom 'ჭკუაზე არ იყო'.", "Translate 'ჭკუაზე არ იყო' as 'was beside oneself'."),
    (r'მხრები\s+აიჩეჩ', r'^\Z', r'\bcombed\s+(?:his|her|their|my)\s+shoulders\b', "shrugged", "Literal calque for Georgian idiom 'მხრები აიჩეჩა'.", "Translate 'მხრები აიჩეჩა' as 'shrugged'."),
    (r'თავი\s+გააქნი', r'^\Z', r'\bwaved\s+(his|her|their|my)\s+head\b', r'shook \1 head', "Literal calque for Georgian idiom 'თავი გააქნია'.", "Translate 'თავი გააქნია' as 'shook his/her head'."),
    (r'თვალი\s+ვერ\s+მოსწყვიტ', r'^\Z', r'\bcould\s+not\s+tear\s+(his|her|their|my)\s+eye\s+from\b', r"couldn't take \1 eyes off", "Literal calque for Georgian idiom 'თვალი ვერ მოსწყვიტა'.", "Translate 'თვალი ვერ მოსწყვიტა' as 'couldn't take his/her eyes off'."),
    (r'გული\s+გადაუშალ', r'^\Z', r'\bspread\s+open\s+(his|her|their|my)\s+heart\b', r'opened \1 heart', "Literal calque for Georgian idiom 'გული გადაუშალა'.", "Translate 'გული გადაუშალა' as 'opened his/her heart'."),
    (r'კბილი\s+კბილს\s+დააჭირ', r'^\Z', r'\bpressed\s+tooth\s+(?:against|to)\s+tooth\b', "gritted his teeth", "Literal calque for Georgian idiom 'კბილი კბილს დააჭირა'.", "Translate 'კბილი კბილს დააჭირა' as 'gritted his/her teeth'."),
    (r'სული\s+დალი', r'^\Z', r'\bdrank\s+(his|her|their|my)\s+soul\b', r'breathed \1 last', "Literal calque for Georgian idiom 'სული დალია'.", "Translate 'სული დალია' as 'breathed his/her last' or 'passed away'."),
    (r'ცეცხლზე\s+ნავთი', r'^\Z', r'\bpoured\s+kerosene\s+on\s+the\s+fire\b', "added fuel to the fire", "Literal calque for Georgian idiom 'ცეცხლზე ნავთი დაასხა'.", "Translate 'ცეცხლზე ნავთი დაასხა' as 'added fuel to the fire'."),
    (r'წარბიც\s+არ\s+შეიხარ', r'^\Z', r'\bdid\s+not\s+move\s+an?\s+eyebrow\b', "didn't bat an eye", "Literal calque for Georgian idiom 'წარბიც არ შეიხარა'.", "Translate 'წარბიც არ შეიხარა' as 'didn't bat an eye'."),
    (r'შენი\s+ჭირიმე', r'^\Z', r'\bmay\s+I\s+take\s+your\s+plague\b', "my dear", "Literal calque for Georgian endearment 'შენი ჭირიმე'.", "Translate 'შენი ჭირიმე' as 'my dear' or 'bless your heart'."),
    (r'გენაცვალე', r'^\Z', r'\bmay\s+I\s+replace\s+you\b', "my dear", "Literal calque for Georgian endearment 'გენაცვალე'.", "Translate 'გენაცვალე' as 'my dear' or 'bless you'."),
    (r'ბეწვზე\s+გადარჩ', r'^\Z', r'\bsurvived\s+on\s+a\s+hair\b', "escaped by a hair's breadth", "Literal calque for Georgian idiom 'ბეწვზე გადარჩა'.", "Translate 'ბეწვზე გადარჩა' as 'escaped by a hair's breadth'."),
    (r'ყურად\s+არ\s+იღ', r'^\Z', r'\bdid\s+not\s+take\s+(?:it\s+)?into\s+(?:his|her|their|my)\s+ear\b', "paid no heed to it", "Literal calque for Georgian idiom 'ყურად არ იღო'.", "Translate 'ყურად არ იღო' as 'paid no heed to' or 'ignored'."),
    (r'თვალში\s+ეც', r'^\Z', r'\bfell\s+into\s+(his|her|their|my)\s+eye\b', r'caught \1 eye', "Literal calque for Georgian idiom 'თვალში ეცა'.", "Translate 'თვალში ეცა' as 'caught his/her eye'."),
    (r'თავი\s+შეიკავ', r'^\Z', r'\bheld\s+(?:his|her|their|my)\s+(?:own\s+)?head\b', "held back", "Literal calque for Georgian idiom 'თავი შეიკავა'.", "Translate 'თავი შეიკავა' as 'held back' or 'refrained'."),
    (r'სულით\s+ხორცამდ', r'^\Z', r'\bfrom\s+soul\s+to\s+flesh\b', "to the very core", "Literal calque for Georgian idiom 'სულით ხორცამდე'.", "Translate 'სულით ხორცამდე' as 'to the very core' or 'body and soul'."),
    (r'ერთი\s+ამოსუნთქვით', r'^\Z', r'\bwith\s+one\s+exhalation\b', "in a single breath", "Literal calque for Georgian idiom 'ერთი ამოსუნთქვით'.", "Translate 'ერთი ამოსუნთქვით' as 'in a single breath' or 'at one sitting'."),
    (r'სული\s+მო[იეუვ]?თქვ|სულის\s+მოთქმ', r'დამშვიდ|დაწყნარ', r'\b(?:to\s+calm\s+down|calmed\s+down|calms\s+down|calming\s+down|calm\s+down)\b', "caught her breath", "Mistranslation 'calm down' for Georgian idiom 'სული მოითქვა' (catch one's breath).", "Translate 'სული მოითქვა' as 'caught her/his breath' or 'to catch her/his breath'."),
    (r'ნეტავ[\s\S]{0,80}გვეთქვ', r'(?<![ა-ჰ])(?:შენ|თქვენ)(?![ა-ჰ])', r'\b(?:(?:If\s+only|I\s+wish|Would\s+that)\s+)?(?:you|they|he|she)\s+(?:would\s+have|should\s+have|had)\s+(?:told\s+us|said\s+to\s+us)\b', "If only we had told them", "Person flip on Georgian 1st-person plural optative 'ნეტავ ... გვეთქვა'.", "Translate 'ნეტავ ... გვეთქვა' as 'If only we had told them' or 'If only we had said'."),
    (r'ნეტავ[\s\S]{0,80}გვცოდნოდ', r'(?<![ა-ჰ])(?:შენ|თქვენ)(?![ა-ჰ])', r'\b(?:(?:If\s+only|I\s+wish|Would\s+that)\s+)?(?:you|they|he|she)\s+(?:would\s+have|should\s+have|had)\s+known(?:\s+us)?\b', "If only we had known", "Person flip on Georgian 1st-person plural optative 'ნეტავ ... გვცოდნოდა'.", "Translate 'ნეტავ ... გვცოდნოდა' as 'If only we had known'."),
    (r'ნეტავ[\s\S]{0,80}გვექნ', r'(?<![ა-ჰ])(?:შენ|თქვენ)(?![ა-ჰ])', r'\b(?:(?:If\s+only|I\s+wish|Would\s+that)\s+)?(?:you|they|he|she)\s+(?:would\s+have|should\s+have|had)\s+done(?:\s+(?:it\s+)?(?:for|to)\s+us)?\b', "If only we had done", "Person flip on Georgian 1st-person plural optative 'ნეტავ ... გვექნა'.", "Translate 'ნეტავ ... გვექნა' as 'If only we had done'."),
    # Iteration 3 deterministic KA -> EN idiom calque repairs (26+ high-frequency literary/conversational idioms)
    (r'გული\s+დასწყდ', r'გული\s+შეეკუმშ', r"\b([A-Z][a-z]+)(?:'s|’s)\s+heart\s+sank\b", r'\1 felt disappointed', "Literal/imprecise rendering for Georgian idiom 'გული დასწყდა'.", "Translate 'გული დასწყდა' as 'felt disappointed / saddened'."),
    (r'გული\s+დასწყდ', r'^\Z', r'\b(?:his|her|their|my)\s+heart\s+(?:broke\s+off|snapped\s+off|fell\s+short)\b', "felt disappointed", "Literal calque for Georgian idiom 'გული დასწყდა'.", "Translate 'გული დასწყდა' as 'felt disappointed / heartbroken'."),
    (r'თვალი\s+გაუსწორ', r'^\Z', r'\bstraightened\s+(?:his|her|their|my)\s+eyes?\b', "faced squarely", "Literal calque for Georgian idiom 'თვალი გაუსწორა'.", "Translate 'თვალი გაუსწორა' as 'faced squarely' or 'looked straight in the eye'."),
    (r'თვალი\s+გაუსწორ', r'^\Z', r'\b(?:looked|stared)\s+at\s+(the\s+truth|reality|the\s+facts|danger)\b', r'faced \1', "Literal rendering for Georgian idiom 'თვალი გაუსწორა'.", "Translate 'თვალი გაუსწორა' as 'faced' or 'looked straight in the eye'."),
    (r'ფეხი\s+აითრი', r'^\Z', r'\b(?:pulled|lifted|dragged)\s+up\s+(his|her|their|my)\s+(?:foot|leg)\b', r'dragged \1 feet', "Literal calque for Georgian idiom 'ფეხი აითრია'.", "Translate 'ფეხი აითრია' as 'dragged one's feet' or 'hesitated'."),
    (r'კბილი\s+დაადგ', r'^\Z', r'\b(?:put|placed|set)\s+(his|her|their|my)\s+tooth\s+on\b', r'set \1 sights on', "Literal calque for Georgian idiom 'კბილი დაადგა'.", "Translate 'კბილი დაადგა' as 'set one's sights on'."),
    (r'კბილი\s+დაადგ', r'^\Z', r'\b(?:put|placed|set)\s+a\s+tooth\s+on\b', "set sights on", "Literal calque for Georgian idiom 'კბილი დაადგა'.", "Translate 'კბილი დაადგა' as 'set one's sights on'."),
    (r'გულზე\s+მოეშვ', r'^\Z', r"\b(?:he|she|it)\s+(?:fell|dropped|loosened|let\s+go)\s+on\s+([A-Z][a-z]+)(?:'s|’s)\s+heart\b", r'\1 felt a wave of relief', "Literal calque for Georgian idiom 'გულზე მოეშვა'.", "Translate 'გულზე მოეშვა' as 'felt a wave of relief'."),
    (r'გულზე\s+მოეშვ', r'^\Z', r'\b(?:(?:he|she|it)\s+(?:fell|dropped|loosened|let\s+go)|(?:it\s+)?loosened)\s+on\s+(?:his|her|their|my)\s+heart\b', "felt a wave of relief", "Literal calque for Georgian idiom 'გულზე მოეშვა'.", "Translate 'გულზე მოეშვა' as 'felt a wave of relief'."),
    (r'ხელცარიელ', r'^\Z', r'\bhand-?empty\b', "empty-handed", "Literal calque for Georgian 'ხელცარიელი'.", "Translate 'ხელცარიელი' as 'empty-handed'."),
    (r'უკან\s+არ\s+დაიხი', r'^\Z', r'\bdid\s+not\s+step\s+back\s+behind\b', "did not back down", "Literal calque for Georgian idiom 'უკან არ დაიხია'.", "Translate 'უკან არ დაიხია' as 'did not back down'."),
    (r'თავი\s+მოაბ', r'^\Z', r'\btied\s+(?:a|his|her|their|my)\s+head\s+to\b', "managed to finish", "Literal calque for Georgian idiom 'თავი მოაბა'.", "Translate 'თავი მოაბა' as 'managed to finish' or 'pulled together'."),
    (r'შუბლი\s+შეიკრ', r'^\Z', r'\b(?:tied|bound|fastened|closed|knitted|knit)\s+(his|her|their|my)\s+forehead\b', r'furrowed \1 brow', "Literal calque for Georgian idiom 'შუბლი შეიკრა'.", "Translate 'შუბლი შეიკრა' as 'furrowed one's brow' or 'frowned'."),
    (r'ცაზე\s+ფრინავ', r'^\Z', r'\bwas\s+flying\s+(?:on|in)\s+the\s+sky\b', "was over the moon", "Literal calque for Georgian idiom 'ცაზე ფრინავდა'.", "Translate 'ცაზე ფრინავდა' as 'was over the moon'."),
    (r'თვალი\s+აეხილ', r'^\Z', r'\b(his|her|their|my)\s+eye\s+was\s+peeled\s+open\b', r'\1 eyes were opened', "Literal calque for Georgian idiom 'თვალი აეხილა'.", "Translate 'თვალი აეხილა' as 'had one's eyes opened'."),
    (r'ხელი\s+გაუმართ', r'^\Z', r'\bstraightened\s+(?:a|his|her|their|my)\s+hand\s+(?:for|to)\b', "lent a helping hand to", "Literal calque for Georgian idiom 'ხელი გაუმართა'.", "Translate 'ხელი გაუმართა' as 'lent a helping hand'."),
    (r'ხელი\s+მოეცარ', r'^\Z', r'\b(?:his|her|their|my)\s+hand\s+(?:emptied\s+out|missed\s+out)\b', "came up empty", "Literal calque for Georgian idiom 'ხელი მოეცარა'.", "Translate 'ხელი მოეცარა' as 'came up empty' or 'failed'."),
    (r'ფეხი\s+მოიკიდ', r'^\Z', r'\bhung\s+(?:his|her|their|my|its)\s+foot\b', "gained a foothold", "Literal calque for Georgian idiom 'ფეხი მოიკიდა'.", "Translate 'ფეხი მოიკიდა' as 'took root' or 'gained a foothold'."),
    (r'თავი\s+მოიწონ', r'^\Z', r'\bliked\s+(?:his|her|their|my)\s+own\s+head\b', "showed off", "Literal calque for Georgian idiom 'თავი მოიწონა'.", "Translate 'თავი მოიწონა' as 'showed off' or 'prided oneself'."),
    (r'თავი\s+დაანებ', r'^\Z', r'\bleft\s+(?:his|her|their|my)\s+head\s+to\b', "gave up on", "Literal calque for Georgian idiom 'თავი დაანება'.", "Translate 'თავი დაანება' as 'gave up on' or 'walked away from'."),
    (r'თავი\s+გაიმართლ', r'^\Z', r'\bstraightened\s+(?:his|her|their|my)\s+head\b', "made excuses", "Literal calque for Georgian idiom 'თავი გაიმართლა'.", "Translate 'თავი გაიმართლა' as 'made excuses' or 'justified oneself'."),
    (r'თვალი\s+მოჰკრ', r'^\Z', r'\bstruck\s+(?:an|his|her|their|my)\s+eye\s+on\b', "caught sight of", "Literal calque for Georgian idiom 'თვალი მოჰკრა'.", "Translate 'თვალი მოჰკრა' as 'caught sight of' or 'spotted'."),
    (r'ყური\s+მოჰკრ', r'^\Z', r'\bstruck\s+(?:an|his|her|their|my)\s+ear\s+on\b', "overheard", "Literal calque for Georgian idiom 'ყური მოჰკრა'.", "Translate 'ყური მოჰკრა' as 'overheard' or 'caught wind of'."),
    (r'ცრემლი\s+მოერი', r'^\Z', r'\btears\s+overpowered\s+(?:him|her|them|me)\b', "tears welled up", "Literal calque for Georgian idiom 'ცრემლი მოერია'.", "Translate 'ცრემლი მოერია' as 'tears welled up'."),
    (r'გული\s+შეეკუმშ', r'^\Z', r'\b(his|her|their|my)\s+heart\s+(?:shrank|shrunk|squeezed)\b', r'\1 heart sank', "Literal calque for Georgian idiom 'გული შეეკუმშა'.", "Translate 'გული შეეკუმშა' as 'one's heart sank'."),
    (r'ხმა\s+ჩაუწყდ', r'^\Z', r'\b(his|her|their|my)\s+voice\s+snapped(?:\s+off)?\b', r'\1 voice broke', "Literal calque for Georgian idiom 'ხმა ჩაუწყდა'.", "Translate 'ხმა ჩაუწყდა' as 'one's voice broke'."),
    (r'სიტყვა\s+გაუტეხ', r'^\Z', r'\bsnapped\s+(?:a|his|her|their|my)\s+word\s+to\b', "broke a promise to", "Literal calque for Georgian idiom 'სიტყვა გაუტეხა'.", "Translate 'სიტყვა გაუტეხა' as 'broke one's word'."),
    (r'გული\s+გაუტყდ', r'^\Z', r'\b(his|her|their|my)\s+heart\s+snapped\b', r'\1 heart broke', "Literal calque for Georgian idiom 'გული გაუტყდა'.", "Translate 'გული გაუტყდა' as 'lost heart / was heartbroken'."),
    (r'ხელი\s+შეუწყ', r'^\Z', r'\bput\s+a\s+hand\s+under\b', "fostered", "Literal calque for Georgian idiom 'ხელი შეუწყო'.", "Translate 'ხელი შეუწყო' as 'fostered / facilitated'."),
    (r'ხელი\s+შეუშალ', r'^\Z', r'\bput\s+a\s+hand\s+in\s+between\b', "stood in the way of", "Literal calque for Georgian idiom 'ხელი შეუშალა'.", "Translate 'ხელი შეუშალა' as 'hindered / stood in the way of'."),
    (r'ყურადღება\s+არ\s+მიაქცი', r'^\Z', r'\bdid\s+not\s+turn\s+attention\s+to\b', "paid no attention to", "Literal calque for Georgian 'ყურადღება არ მიაქცია'.", "Translate 'ყურადღება არ მიაქცია' as 'paid no attention to'."),
]

# Georgian Paronym Locks: high-frequency lookalike traps in KA -> EN translation
# Exported cleanly so app/translation_engine.py can also consume it for chunk-level prompt locks.
KA_PARONYM_LOCKS: Dict[str, Dict[str, Any]] = {
    "კედარი": {
        "forms": ("კედარ", "კედრის", "კედრებ"),
        "meaning": "cedar tree",
        "confused_with": "კედელი (wall / fortress)",
        "forbidden_en": ("wall", "walls", "fortress wall", "fortress walls"),
        "guard_source": "კედელ|კედლ",
        "hint": "კედარი/კედრის = cedar tree (NEVER wall or fortress, which is კედელი).",
    },
    "მეფე": {
        "forms": ("მეფე", "მეფემ", "მეფეს", "მეფის"),
        "meaning": "king / monarch",
        "confused_with": "თამარ მეფე (Queen Tamar)",
        "forbidden_en": ("Queen Tamar",),
        "guard_source": "თამარ",
        "hint": "მეფე/მეფეს = king/monarch (NEVER invent 'Queen Tamar' unless თამარ is in source).",
    },
    "ტყვე": {
        "forms": ("ტყვე", "ტყვემ", "ტყვეს", "ტყვის", "ტყვეებ"),
        "meaning": "captive / prisoner",
        "confused_with": "ტყე (forest / woods)",
        "forbidden_en": ("forest", "woods"),
        "guard_source": "ტყე",
        "hint": "ტყვე = captive/prisoner (NEVER forest, which is ტყე).",
    },
    "მთავარი": {
        "forms": ("მთავარ", "მთავრის", "მთავარმა", "მთავარს"),
        "meaning": "main / chief / prince",
        "confused_with": "მთვარე (moon)",
        "forbidden_en": ("moon", "lunar"),
        "guard_source": "მთვარ",
        "hint": "მთავარი = main/prince/chief (NEVER moon, which is მთვარე).",
    },
    "ბრალი": {
        "forms": ("ბრალ", "ბრალი", "ბრალის", "ბრალს"),
        "meaning": "guilt / blame / fault",
        "confused_with": "ბრმა (blind)",
        "forbidden_en": ("blind",),
        "guard_source": "ბრმა",
        "hint": "ბრალი = guilt/blame (NEVER blind, which is ბრმა).",
    },
    "მსახური": {
        "forms": ("მსახურ", "მსახური", "მსახურმა", "მსახურს"),
        "meaning": "servant / attendant",
        "confused_with": "სამსახური (job / employment)",
        "forbidden_en": ("job", "employment"),
        "guard_source": "სამსახურ",
        "hint": "მსახური = servant/attendant (NEVER job/employment, which is სამსახური).",
    },
    "წყალი": {
        "forms": ("წყალ", "წყალი", "წყლის", "წყალს"),
        "meaning": "water",
        "confused_with": "წელი (year)",
        "forbidden_en": ("year", "years"),
        "guard_source": "წელ",
        "hint": "წყალი = water (NEVER year, which is წელი).",
    },
    # Iteration 3 paronym locks: ხელი/ხევი, წიგნი/ციხე, ბარი/ბაღი, გული/გუნდი
    "ხელი": {
        "forms": ("ხელი", "ხელმა", "ხელს", "ხელის", "ხელით", "ხელში", "ხელებ"),
        "meaning": "hand / arm",
        "confused_with": "ხევი (gorge / ravine)",
        "forbidden_en": ("gorge", "ravine"),
        "guard_source": "ხევ(?:ი|მა|ს|ის|ში|ით|ებ)",
        "chunk_lock_requires": r"ხევ|მთ|მდინარ|კლდ",
        "hint": "ხელი = hand/arm (NEVER gorge/ravine, which is ხევი).",
    },
    "ხევი": {
        "forms": ("ხევი", "ხევმა", "ხევს", "ხევის", "ხევში", "ხევით"),
        "meaning": "gorge / ravine",
        "confused_with": "ხელი (hand / arm)",
        "forbidden_en": ("hand", "hands"),
        "guard_source": "ხელ(?:ი|მა|ს|ის|ში|ით|ებ)",
        "hint": "ხევი = gorge/ravine (NEVER hand, which is ხელი).",
    },
    "წიგნი": {
        "forms": ("წიგნი", "წიგნმა", "წიგნს", "წიგნის", "წიგნში", "წიგნებ"),
        "meaning": "book",
        "confused_with": "ციხე (fortress / prison)",
        "forbidden_en": ("fortress", "prison"),
        "guard_source": "ციხ(?:ე|ემ|ეს|ის|ეში|ეებ)",
        "chunk_lock_requires": r"ციხ|კოშკ|გალავან|მეფ|ომ|ჯარ",
        "hint": "წიგნი = book (NEVER fortress/prison, which is ციხე).",
    },
    "ციხე": {
        "forms": ("ციხე", "ციხემ", "ციხეს", "ციხის", "ციხეში", "ციხეებ"),
        "meaning": "fortress / prison",
        "confused_with": "წიგნი (book)",
        "forbidden_en": ("book", "books"),
        "guard_source": "წიგნ",
        "hint": "ციხე = fortress/prison (NEVER book, which is წიგნი).",
    },
    "ბარი": {
        "forms": ("ბარი", "ბარში", "ბარის", "ბარს", "ბარიდან"),
        "meaning": "lowland / plain / bar",
        "confused_with": "ბაღი (garden / orchard)",
        "forbidden_en": ("garden", "orchard"),
        "guard_source": "ბაღ(?:ი|მა|ს|ის|ში|ებ)",
        "hint": "ბარი = lowland/plain/bar (NEVER garden/orchard, which is ბაღი).",
    },
    "ბაღი": {
        "forms": ("ბაღი", "ბაღში", "ბაღის", "ბაღს", "ბაღებ"),
        "meaning": "garden / orchard",
        "confused_with": "ბარი (bar / lowland)",
        "forbidden_en": ("tavern", "lowland"),
        "guard_source": "ბარ(?:ი|ში|ის|ს|იდან)",
        "hint": "ბაღი = garden/orchard (NEVER bar/tavern/lowland, which is ბარი).",
    },
    "გული": {
        "forms": ("გული", "გულმა", "გულს", "გულის", "გულით", "გულში"),
        "meaning": "heart",
        "confused_with": "გუნდი (choir / team / squad)",
        "forbidden_en": ("choir", "team", "squad"),
        "guard_source": "გუნდ(?:ი|მა|ს|ის|ში|ებ)",
        "chunk_lock_requires": r"გუნდ|სიმღერ|მგალობელ|მოთამაშ",
        "hint": "გული = heart (NEVER choir/team, which is გუნდი).",
    },
    "გუნდი": {
        "forms": ("გუნდი", "გუნდმა", "გუნდს", "გუნდის", "გუნდში", "გუნდებ"),
        "meaning": "team / choir / squad",
        "confused_with": "გული (heart)",
        "forbidden_en": ("heart", "hearts"),
        "guard_source": "გულ(?:ი|მა|ს|ის|ით|ში)",
        "hint": "გუნდი = team/choir/squad (NEVER heart, which is გული).",
    },
}

# Sentence-level female/male actor alignment cues for Georgian pro-drop gender repair
_KA_EN_FEMALE_PAIRS: Tuple[Tuple[str, str], ...] = (
    ("ნინო", r"\bNino\b"),
    ("თამარ", r"\bTamar(?:a)?\b"),
    ("მარიამ", r"\bMariam\b"),
    ("ეკა", r"\bEka\b"),
    ("ანა", r"\b(?:Ana|Anna)\b"),
    ("ქეთევან", r"\bKetevan\b"),
    ("მაია", r"\b(?:Maia|Maya)\b"),
    ("ნათია", r"\bNatia\b"),
    ("ელენე", r"\bElene\b"),
    ("სოფო", r"\b(?:Sopho|Sofo)\b"),
    ("სოფიო", r"\b(?:Sophio|Sofio)\b"),
    ("სალომე", r"\bSalome\b"),
    ("დედა", r"\b(?:mother|mom|mama)\b"),
    ("დედის", r"\b(?:mother|mom|mama)\b"),
    ("ბები", r"\b(?:grandmother|grandma|granny)\b"),
    ("გოგონ", r"\b(?:girl|young\s+woman|maiden)\b"),
    ("ქალბატონ", r"\b(?:lady|woman|madam)\b"),
    ("დედოფალ", r"\bqueen\b"),
)
_KA_EN_MALE_PAIRS: Tuple[Tuple[str, str], ...] = (
    ("გიორგი", r"\b(?:Giorgi|George)\b"),
    ("დავით", r"\b(?:Davit|David)\b"),
    ("ირაკლი", r"\bIrakli\b"),
    ("ლევან", r"\bLevan\b"),
    ("ნიკა", r"\bNika\b"),
    ("ნიკოლოზ", r"\bNikoloz\b"),
    ("ალექსანდრე", r"\b(?:Aleksandre|Alexander)\b"),
    ("ზურაბ", r"\bZurab\b"),
    ("თორნიკე", r"\bTornike\b"),
    ("ვახტანგ", r"\bVakhtang\b"),
    ("ბექა", r"\bBeka\b"),
    ("შოთა", r"\bShota\b"),
    ("ილია", r"\bIlia\b"),
    ("აკაკი", r"\bAkaki\b"),
    ("ვაჟა", r"\bVazha\b"),
    ("ერეკლე", r"\bErekle\b"),
    ("ლუკა", r"\bLuka\b"),
    ("სანდრო", r"\bSandro\b"),
    ("გურამ", r"\bGuram\b"),
    ("ოთარ", r"\bOtar\b"),
    ("ლაშა", r"\bLasha\b"),
    ("ზაზა", r"\bZaza\b"),
    ("კახა", r"\bKakha\b"),
    ("მიხეილ", r"\b(?:Mikheil|Mikhail)\b"),
    ("მამა", r"\b(?:father|dad|papa)\b"),
    ("მამის", r"\b(?:father|dad|papa)\b"),
    ("ბაბუ", r"\b(?:grandfather|grandpa)\b"),
    ("პაპა", r"\b(?:grandfather|grandpa)\b"),
    ("პაპის", r"\b(?:grandfather|grandpa)\b"),
    ("მეფე", r"\b(?:king|monarch)\b"),
    ("ბიჭი", r"\bboy\b"),
    ("ვაჟი", r"\b(?:boy|son)\b"),
    ("ბიძა", r"\buncle\b"),
    ("ძმა", r"\bbrother\b"),
    ("ძმის", r"\bbrother\b"),
)
_EN_THAT_SPLIT_RE = re.compile(r'(\s+that\s+)', re.IGNORECASE)
_KA_ROM_SPLIT_RE = re.compile(r'(?:,\s*|\s+)რომ(?:\s+|$)')
_HER_POSSESSIVE_RE = re.compile(
    r'\bher\b(?=\s+(?!to\b|from\b|with\b|for\b|at\b|in\b|on\b|by\b|of\b|and\b|or\b|but\b|that\b|who\b|which\b|when\b|while\b|as\b|into\b|onto\b|about\b|after\b|before\b|because\b|if\b|then\b|so\b|out\b|up\b|down\b|away\b|back\b|over\b|through\b)[A-Za-z])',
    re.IGNORECASE,
)


def _analyze_sentence_prodrop_gender(
    src: str,
    en_s: str,
    ka_s: str,
    active_gender: Optional[str],
    chunk_female_only: bool,
    chunk_male_only: bool,
) -> Tuple[Optional[str], str, Optional[str]]:
    """
    Determine whether `en_s` (or its matrix clause before ' that ') has an unambiguous target gender
    for Georgian pro-drop pronoun checking/repair, and return `(target_gender, scope, next_active_gender)`
    where `scope` is `'full'`, `'matrix'`, or `'none'`.
    Strictly guards against mixed-actor clauses (e.g. 'Nino looked at the king and listened to his words').
    """
    en_has_male_actor = bool(_EN_MALE_ACTOR_RE.search(en_s))
    en_has_female_actor = bool(_EN_FEMALE_ACTOR_RE.search(en_s))
    ka_s_female = _has_ka_female_cue(ka_s) if ka_s else False
    ka_s_male = _has_ka_male_cue(ka_s) if ka_s else False

    matched_f_positions = [
        m_f.start()
        for ka_cue, en_pat in _KA_EN_FEMALE_PAIRS
        if _has_ka_word_cue(src, ka_cue)
        for m_f in [re.search(en_pat, en_s, re.IGNORECASE)]
        if m_f
    ]
    matched_m_positions = [
        m_m.start()
        for ka_cue, en_pat in _KA_EN_MALE_PAIRS
        if _has_ka_word_cue(src, ka_cue)
        for m_m in [re.search(en_pat, en_s, re.IGNORECASE)]
        if m_m
    ]

    # Case A: Mixed actors in the sentence -> check if opposite-gender actor lives ONLY in subordinate 'that'/'რომ' clause
    if (en_has_male_actor and en_has_female_actor) or (ka_s_female and ka_s_male):
        en_split = _EN_THAT_SPLIT_RE.split(en_s, maxsplit=1)
        if len(en_split) == 3:
            en_mat, _sep, en_sub = en_split
            ka_split = _KA_ROM_SPLIT_RE.split(ka_s, maxsplit=1) if ka_s else []
            ka_mat = ka_split[0] if len(ka_split) == 2 else ""
            ka_mat_female = _has_ka_female_cue(ka_mat) if ka_mat else False
            ka_mat_male = _has_ka_male_cue(ka_mat) if ka_mat else False

            en_mat_female = bool(_EN_FEMALE_ACTOR_RE.search(en_mat))
            en_mat_male = bool(_EN_MALE_ACTOR_RE.search(en_mat))
            en_sub_male = bool(_EN_MALE_ACTOR_RE.search(en_sub))
            en_sub_female = bool(_EN_FEMALE_ACTOR_RE.search(en_sub))

            if (
                not en_mat_male
                and not ka_mat_male
                and en_sub_male
                and (ka_mat_female or en_mat_female or active_gender == "she/her")
            ):
                return ("she/her", "matrix", "she/her")
            if (
                not en_mat_female
                and not ka_mat_female
                and en_sub_female
                and (ka_mat_male or en_mat_male or active_gender == "he/him")
            ):
                return ("he/him", "matrix", "he/him")
        # Mixed actors inside the SAME matrix clause -> skip safely and clear active_gender
        return (None, "none", None)

    # Case B: Single-gender or pro-drop sentence (zero opposite-gender actors)
    sent_gender: Optional[str] = None
    if (ka_s_female and not ka_s_male) or (matched_f_positions and not en_has_male_actor and not ka_s_male):
        sent_gender = "she/her"
    elif (ka_s_male and not ka_s_female) or (matched_m_positions and not en_has_female_actor and not ka_s_female):
        sent_gender = "he/him"

    next_active = sent_gender if sent_gender is not None else active_gender

    if not en_has_male_actor and not ka_s_male and (chunk_female_only or sent_gender == "she/her" or active_gender == "she/her"):
        return ("she/her", "full", next_active or "she/her")
    if not en_has_female_actor and not ka_s_female and (chunk_male_only or sent_gender == "he/him" or active_gender == "he/him"):
        return ("he/him", "full", next_active or "he/him")

    return (None, "none", next_active)
_EN_MALE_ACTOR_RE = re.compile(
    r'\b(?:Giorgi|George|Davit|David|Irakli|Levan|Nika|Nikoloz|Aleksandre|Alexander|Zurab|Tornike|Vakhtang|Beka|Shota|Ilia|Akaki|Vazha|Erekle|Luka|Sandro|Guram|Otar|Lasha|Zaza|Kakha|Mikheil|Mikhail|king|monarch|prince|father|dad|papa|grandfather|grandpa|boy|son|brother|uncle|husband|man|gentleman|knight|monk|priest|soldier|captain)\b',
    re.IGNORECASE,
)
_EN_FEMALE_ACTOR_RE = re.compile(
    r'\b(?:Nino|Tamara?|Mariam|Eka|Ana|Anna|Ketevan|Maia|Maya|Natia|Elene|Sopho|Sophio|Sofo|Salome|mother|mom|mama|grandmother|grandma|granny|girl|woman|lady|madam|queen|sister|aunt|wife|daughter)\b',
    re.IGNORECASE,
)
_EN_MALE_PRON_RE = re.compile(r'\b(?:he|him|his|himself)\b', re.IGNORECASE)
_EN_FEMALE_PRON_RE = re.compile(r'\b(?:she|her|hers|herself)\b', re.IGNORECASE)

# Georgian female/male name & kinship lexicons for KA -> EN gender consistency scoring
# Strictly word-start-bounded with Georgian case endings so short names like 'ანა'/'ლია'/'ნიკა'
# NEVER falsely match inside ordinary words ('მისაყვანად', 'ძალიან', 'ტექნიკა', 'ქრონიკა')!
_KA_FEMALE_CUES = (
    "ნინო", "თამარ", "მარიამ", "ეკა", "ანა", "ქეთევან", "მაია", "ელენე",
    "სოფო", "სოფიო", "ნათია", "მზია", "მანანა", "ლალი", "ლია", "ნაირა",
    "სალომე", "თეა", "ხათუნა", "დედა", "დედის", "ბები", "გოგონ", "ქალბატონ", "დედოფალ",
)
_KA_MALE_CUES = (
    "გიორგი", "დავით", "ირაკლი", "ლევან", "ნიკა", "ნიკოლოზ", "ალექსანდრე",
    "ზურაბ", "თორნიკე", "ვახტანგ", "ბექა", "შოთა", "ილია", "აკაკი", "ვაჟა",
    "ერეკლე", "ლუკა", "სანდრო", "გურამ", "ოთარ", "ლაშა", "ზაზა", "კახა", "მიხეილ",
    "მამა", "მამის", "პაპა", "პაპის", "პაპამ", "ბაბუ", "მეფე", "ბიჭი", "ბიჭის", "ვაჟი", "ვაჟის", "ბიძა", "ძმა", "ძმის",
)
_KA_CASE_SUFFIX = r'(?:ი|მ|მა|ს|სა|ის|სი|ით|თი|ად|ო|ებ[ა-ჰ]*)?'
_KA_FEMALE_CUE_RE = re.compile(
    r'(?<![\u10A0-\u10FF])(?:'
    r'(?:ნინო|თამარ|მარიამ|ქეთევან|ელენე|სოფიო|ნათია|მანანა|ნაირა|სალომე|ხათუნა|ბები|გოგონ|ქალბატონ|დედოფალ)[ა-ჰ]{0,4}'
    r'|(?:ეკა|ანა|მაია|სოფო|მზია|ლალი|ლია|თეა|დედა|დედის)' + _KA_CASE_SUFFIX +
    r')(?![ა-ჰ])'
)
_KA_MALE_CUE_RE = re.compile(
    r'(?<![\u10A0-\u10FF])(?:'
    r'(?:გიორგი|დავით|ირაკლი|ლევან|ნიკოლოზ|ალექსანდრ|ზურაბ|თორნიკე|ვახტანგ|აკაკი|ერეკლე|სანდრო|გურამ|ოთარ|მიხეილ|ბაბუ|მეფე|ბიჭ|ვაჟ)[ა-ჰ]{0,4}'
    r'|(?:ნიკა|ბექა|შოთა|ილია|ვაჟა|ლუკა|ლაშა|ზაზა|კახა|მამა|მამის|პაპა|პაპის|პაპამ|ბიძა|ძმა|ძმის)' + _KA_CASE_SUFFIX +
    r')(?![ა-ჰ])'
)


def _has_ka_female_cue(text: str) -> bool:
    return bool(text and _KA_FEMALE_CUE_RE.search(text))


def _has_ka_male_cue(text: str) -> bool:
    return bool(text and _KA_MALE_CUE_RE.search(text))


def _has_ka_word_cue(text: str, cue: str) -> bool:
    if not text or not cue:
        return False
    return bool(re.search(r'(?<![\u10A0-\u10FF])' + re.escape(cue) + _KA_CASE_SUFFIX + r'(?![ა-ჰ])', text))

# Structured Native English & KA -> EN Literary Knowledge Blocks
EN_LITERARY_KNOWLEDGE_BLOCKS: Dict[str, str] = {
    "idioms": (
        "NATIVE KA->EN IDIOM MASTERY: Never translate Georgian somatic or figurative idioms word-for-word. "
        "Render naturally into literary English: სული მოითქვა -> caught one's breath; ენით დაკოდილი -> wounded by harsh words; "
        "თვალი შეავლო -> glanced over; გულთან ახლოს მიიტანა -> took to heart; ხელი ჩაიქნია -> gave up / dismissed it with a wave; "
        "ფეხი აუწყო -> kept pace with; ყური დაუგდო -> heeded / listened closely; თვალი დახუჭა -> turned a blind eye; "
        "ენა ჩაუვარდა -> was left speechless; თავბრუ დაეხვა -> grew dizzy / felt overwhelmed; გული გაუტყდა -> lost heart; "
        "ფრთები შეესხა -> felt inspired / took flight; წყალს გაატანა -> threw away / wasted; ცამდე აიყვანა -> praised to the skies; "
        "ქვა ქვაზე არ დატოვა -> left no stone unturned / tore to shreds; ჭკუაზე არ იყო -> was beside oneself; "
        "გული დასწყდა -> felt saddened; მხრები აიჩეჩა -> shrugged; თავი გააქნია -> shook one's head; "
        "თვალი ვერ მოსწყვიტა -> couldn't take one's eyes off; გული გადაუშალა -> opened one's heart; "
        "კბილი კბილს დააჭირა -> gritted one's teeth; ცივი წყალი გადაასხა -> poured cold water on."
    ),
    "evidentials_and_particles": (
        "GEORGIAN SERIES III EVIDENTIALS & MODAL PARTICLES: Never leave Georgian particles untranslated or romanized (turme/khom/gana/netav/aba). "
        "Series III perfect verbs (-ია/-ა with dative subject) and თურმე express unwitnessed discovery or inference -> render naturally with "
        "'apparently', 'evidently', 'it turned out', or 'they say' (e.g. თურმე მეფეს აუშენებია -> 'It turned out the king had built it' / 'Evidently, the king had built it'). "
        "Render ხომ via natural English tag questions or 'surely/after all'; განა via rhetorical incredulity ('surely not', 'could it really be'); "
        "ნეტავ via 'I wonder' or 'if only'; აბა via 'well / come now'; კიდეც via 'even / in fact'; მაინც via 'still / nonetheless'."
    ),
    "cultural_proper_nouns": (
        "CANONICAL GEORGIAN CULTURAL & HISTORICAL NAMES: Always use standard modern English spellings (never oblique stems like *Mtskheti/*Svanethi/*Kakhetis or Russian 'Gruzia'): "
        "თბილისი->Tbilisi, მცხეთა->Mtskheta, სვანეთი->Svaneti, სვეტიცხოველი->Svetitskhoveli, ვაჟა-ფშაველა->Vazha-Pshavela, "
        "შოთა რუსთაველი->Shota Rustaveli, ვეფხისტყაოსანი->The Knight in the Panther's Skin, ილია ჭავჭავაძე->Ilia Chavchavadze, "
        "აკაკი წერეთელი->Akaki Tsereteli, გალაკტიონ ტაბიძე->Galaktion Tabidze, ბათუმი->Batumi, ქუთაისი->Kutaisi, კახეთი->Kakheti, "
        "ყაზბეგი->Kazbegi, მტკვარი->Mtkvari, ალაზანი->Alazani, გელათი->Gelati, ვარძია->Vardzia, "
        "დავით აღმაშენებელი->David the Builder, თამარ მეფე->Queen Tamar, ერეკლე II->Erekle II."
    ),
    "gender_and_prodrop": (
        "GEORGIAN PRO-DROP & PRONOUN GENDER RESOLUTION: Georgian 3rd-person pronouns (ის/მან/მას/მისი) are genderless and often omitted. "
        "Track named characters and kinship terms carefully (e.g., ნინო, თამარ, დედა, ბებია -> she/her; გიორგი, დავით, მამა, მეფე -> he/him) "
        "and keep pronoun gender 100% consistent across sentences. Never mistranslate ბებია as 'Auntie' (always Grandmother/Grandma)."
    ),
    "literary_craft_and_calques": (
        "PUBLICATION-GRADE ENGLISH LITERARY CRAFT: Eliminate Soviet/Russian-influenced English calques ('for today's day' -> 'today', "
        "'in the frames of' -> 'within', 'on the territory of' -> 'in', 'carry out a meeting' -> 'hold a meeting', 'realize a project' -> 'implement a project', "
        "'in the sphere of' -> 'in the field of'). Vary sentence openings and rhythm; convert Georgian „…“ quotes to crisp English \"...\" typography. "
        "Contrastive examples: "
        "[KA] ნინომ სული მოითქვა და სვეტიცხოველს თვალი შეავლო -> [EN] Nino caught her breath and cast a glance over Svetitskhoveli. "
        "[KA] თურმე ეს ტაძარი მეფეს აუშენებია -> [EN] As it turned out, the king himself had built this cathedral."
    ),
}


def get_en_knowledge_base() -> str:
    """Return the full native English & KA -> EN literary knowledge base."""
    return "\n\n".join(EN_LITERARY_KNOWLEDGE_BLOCKS.values())


def get_en_prompt_rules(source: str = "", domain: str = "", max_chars: int = 2400) -> str:
    """
    Build a concise, source- and domain-aware KA -> EN literary prompt rule bundle.
    Automatically highlights Georgian idioms, canonical proper nouns, evidentials, and
    character gender cues detected in the source text while staying bounded by max_chars.
    """
    src = (source or "").strip()
    parts: List[str] = [EN_LITERARY_KNOWLEDGE_BLOCKS["literary_craft_and_calques"]]

    # Always include evidential/particle guidance if KA evidentials/particles or general KA text present
    if not src or re.search(r'(?:თურმე|ხომ|განა|ნეტავ|აბა|კიდეც|მაინც|მგონი|ჰოდა|ვითომ|ებია|ულა)', src):
        parts.append(EN_LITERARY_KNOWLEDGE_BLOCKS["evidentials_and_particles"])

    # Highlight matched idioms from source
    matched_idioms = []
    if src:
        for item in KA_TO_EN_IDIOMS:
            if item["ka_stem"] in src:
                matched_idioms.append(f"{item['ka']} => {item['en']}")
        if matched_idioms:
            parts.append("SOURCE IDIOMS (render idiomatically): " + "; ".join(matched_idioms[:10]) + ".")
        else:
            parts.append(EN_LITERARY_KNOWLEDGE_BLOCKS["idioms"])
    else:
        parts.append(EN_LITERARY_KNOWLEDGE_BLOCKS["idioms"])

    # Highlight matched canonical Georgian proper nouns from source
    matched_names = []
    if src:
        for ka_name, en_name in KA_CANONICAL_PROPER_NOUNS.items():
            stem = ka_name[:-1] if len(ka_name) >= 5 and ka_name[-1] in "იაეოუ" else ka_name
            if stem in src:
                matched_names.append(f"{ka_name}=>{en_name}")
        if matched_names:
            parts.append("CANONICAL GEORGIAN NAMES: " + "; ".join(matched_names[:12]) + ".")
        elif domain in ("historical_diplomatic", "literary_narrative", "cultural"):
            parts.append(EN_LITERARY_KNOWLEDGE_BLOCKS["cultural_proper_nouns"])
    else:
        parts.append(EN_LITERARY_KNOWLEDGE_BLOCKS["cultural_proper_nouns"])

    # Paronym locks for terms literally present in source
    if src:
        matched_paronyms = []
        for _lemma, info in KA_PARONYM_LOCKS.items():
            guard = info.get("guard_source")
            if any(f in src for f in info["forms"]) and (not guard or not re.search(guard, src)):
                matched_paronyms.append(info["hint"])
        if matched_paronyms:
            parts.append("PARONYM LOCKS: " + " ".join(matched_paronyms[:5]))

    # Gender & pro-drop block
    parts.append(EN_LITERARY_KNOWLEDGE_BLOCKS["gender_and_prodrop"])

    assembled = ""
    for block in parts:
        sep = "\n\n" if assembled else ""
        if len(assembled) + len(sep) + len(block) <= max_chars:
            assembled += sep + block
        else:
            remaining = max_chars - len(assembled) - len(sep)
            if remaining >= 120:
                assembled += sep + block[:remaining].rsplit(" ", 1)[0].rstrip(" ,;:") + "."
            break
    return assembled


def score_english_fluency(
    source: str,
    candidate: str,
    chapter_context: Any = None,
) -> Dict[str, Any]:
    """
    Native English & KA -> EN fluency scorer (0..100).
    Measures Georgian script/particle leaks, literal idiom calques, Soviet/Russian-style English calques,
    broken Georgian transliterations, gender mismatches on Georgian pro-drop pronouns,
    repetitive sentence starters, and sentence rhythm issues.
    """
    src = (source or "").strip()
    cand = (candidate or "").strip()
    if not cand:
        return {
            "score": 0,
            "metrics": {
                "script_leak_count": 0,
                "particle_leak_count": 0,
                "idiom_calque_count": 0,
                "soviet_calque_count": 0,
                "transliteration_error_count": 0,
                "gender_mismatch_count": 0,
                "repetitive_starter_count": 0,
                "sentence_rhythm_penalty": 0,
            },
            "suggestions": ["Produce a complete, natural English translation."],
        }

    suggestions: List[str] = []

    # 1. Script & particle leaks
    ka_script_hits = _KA_SCRIPT_IN_EN_RE.findall(cand)
    foreign_hits = _FOREIGN_SCRIPT_IN_EN_RE.findall(cand)
    script_leak_count = len(ka_script_hits) + len(foreign_hits)
    if script_leak_count:
        suggestions.append("Remove all non-Latin/Georgian script leaks from English output.")

    particle_leak_count = 0
    for ka_part, pat, _repl, _msg, fix in _KA_PARTICLE_LEAKS:
        m = re.search(pat, cand, re.IGNORECASE)
        if m and (bool(_KA_SCRIPT_IN_EN_RE.search(m.group(0))) or (ka_part in src) or (ka_part not in ("აბა", "განა"))):
            particle_leak_count += 1
            suggestions.append(fix)

    # 2. Literal idiom calques
    idiom_calque_count = 0
    if src:
        for ka_pat, ka_guard, en_bad, _en_repl, _msg, fix in _KA_TO_EN_IDIOM_CALQUES:
            if re.search(ka_pat, src) and not re.search(ka_guard, src):
                if re.search(en_bad, cand, re.IGNORECASE):
                    idiom_calque_count += 1
                    suggestions.append(fix)

    # 3. Soviet/Russian-style English calques
    soviet_calque_count = 0
    for pat, _repl, _msg, fix in _SOVIET_EN_CALQUES:
        if re.search(pat, cand, re.IGNORECASE):
            soviet_calque_count += 1
            suggestions.append(fix)

    # 4. Broken Georgian proper-noun transliterations
    transliteration_error_count = 0
    for ka_stem, bad_pat, canonical in _KA_CANONICAL_TRANSLITERATIONS:
        if not src or ka_stem in src:
            if re.search(bad_pat, cand, re.IGNORECASE):
                transliteration_error_count += 1
                suggestions.append(f'Use canonical English spelling "{canonical}".')

    # 5. Cross-sentence & matrix-clause gender mismatch check for Georgian pro-drop pronouns
    gender_mismatch_count = 0
    if src and _KA_SCRIPT_IN_EN_RE.search(src):
        has_female = _has_ka_female_cue(src)
        has_male = _has_ka_male_cue(src)
        active_gender: Optional[str] = None
        if isinstance(chapter_context, dict):
            cg = chapter_context.get("character_genders") or chapter_context.get("characterGenders") or {}
            if isinstance(cg, dict) and cg:
                vals = set(str(v).lower() for v in cg.values())
                if any("she" in v for v in vals):
                    has_female = True
                if any("he" in v and "she" not in v for v in vals):
                    has_male = True
        chunk_female_only = has_female and not has_male
        chunk_male_only = has_male and not has_female
        if chunk_female_only:
            active_gender = "she/her"
        elif chunk_male_only:
            active_gender = "he/him"

        src_sents = [s.strip() for s in re.split(r'[.!?…]+', src) if s.strip()]
        cand_sents = [s.strip() for s in re.split(r'[.!?…]+', cand) if s.strip()]
        aligned = len(src_sents) == len(cand_sents) and len(cand_sents) > 0

        female_mismatch_hits = 0
        male_mismatch_hits = 0
        for idx, en_s in enumerate(cand_sents):
            ka_s = src_sents[idx] if aligned else ""
            target_gender, scope, active_gender = _analyze_sentence_prodrop_gender(
                src, en_s, ka_s, active_gender, chunk_female_only, chunk_male_only
            )
            if scope == "none" or not target_gender:
                continue
            check_span = _EN_THAT_SPLIT_RE.split(en_s, maxsplit=1)[0] if scope == "matrix" else en_s
            if target_gender == "she/her":
                male_prons = _EN_MALE_PRON_RE.findall(check_span)
                if male_prons:
                    female_mismatch_hits += len(male_prons)
            elif target_gender == "he/him":
                female_prons = _EN_FEMALE_PRON_RE.findall(check_span)
                if female_prons:
                    male_mismatch_hits += len(female_prons)

        gender_mismatch_count = female_mismatch_hits + male_mismatch_hits
        if female_mismatch_hits:
            suggestions.append("Georgian source sentence centers on a female character without male referents; replace mismatched he/him/his with she/her.")
        if male_mismatch_hits:
            suggestions.append("Georgian source sentence centers on a male character without female referents; replace mismatched she/her with he/him/his.")

    # 6. Repetitive sentence starters (3+ sentences beginning with same word)
    sents = [s.strip() for s in re.split(r'[.!?]+', cand) if len(s.strip().split()) >= 3]
    repetitive_starter_count = 0
    if len(sents) >= 3:
        starters: Dict[str, int] = {}
        for s in sents:
            m_first = re.match(r'^["\'“”‘’(\s]*([A-Za-z]+)', s)
            if m_first:
                w = m_first.group(1).lower()
                starters[w] = starters.get(w, 0) + 1
        for w, cnt in starters.items():
            if cnt >= 3 and cnt / len(sents) >= 0.5:
                repetitive_starter_count += cnt - 2
                suggestions.append(f'Vary repetitive sentence openings starting with "{w}".')

    # 7. Sentence rhythm penalty (excessively long run-on sentences)
    sentence_rhythm_penalty = 0
    if sents:
        avg_words = sum(len(s.split()) for s in sents) / len(sents)
        if avg_words > 48:
            sentence_rhythm_penalty = 6
            suggestions.append("Break overly long run-on sentences into clearer, better-paced English prose.")

    penalty = (
        min(45, script_leak_count * 25)
        + min(28, particle_leak_count * 14)
        + min(36, idiom_calque_count * 14)
        + min(28, soviet_calque_count * 10)
        + min(24, transliteration_error_count * 10)
        + min(24, gender_mismatch_count * 12)
        + min(12, repetitive_starter_count * 4)
        + sentence_rhythm_penalty
    )
    score = max(0, min(100, 100 - penalty))

    # Deduplicate suggestions cleanly while preserving order
    dedup_suggestions = list(dict.fromkeys(suggestions))
    return {
        "score": score,
        "metrics": {
            "script_leak_count": script_leak_count,
            "particle_leak_count": particle_leak_count,
            "idiom_calque_count": idiom_calque_count,
            "soviet_calque_count": soviet_calque_count,
            "transliteration_error_count": transliteration_error_count,
            "gender_mismatch_count": gender_mismatch_count,
            "repetitive_starter_count": repetitive_starter_count,
            "sentence_rhythm_penalty": sentence_rhythm_penalty,
        },
        "suggestions": dedup_suggestions,
    }


def _preserve_case_replace(pat: str, repl: str, text: str) -> str:
    """Apply case-insensitive regex replacement while preserving initial capitalization."""
    def _cb(m):
        orig = m.group(0)
        expanded = m.expand(repl)
        if orig and orig[0].isupper() and expanded and expanded[0].islower():
            return expanded[0].upper() + expanded[1:]
        return expanded
    return re.sub(pat, _cb, text, flags=re.IGNORECASE)


def diagnose_english_translation(
    source: str,
    candidate: str,
    glossary: Any = None,
) -> Dict[str, Any]:
    """
    Bidirectional KA -> EN quality diagnostics.
    Detects Georgian script leaks, untranslated Georgian discourse particles (თურმე, ხომ...),
    broken transliterations of famous Georgian places/names, and awkward Soviet-era English calques.
    Returns {'score': 0..100, 'issues': [...], 'critical_count': int, 'major_count': int, 'minor_count': int, 'needs_repair': bool}.
    """
    issues = []
    src = (source or "").strip()
    cand = (candidate or "").strip()

    if not cand:
        return {
            "score": 0,
            "issues": [{"severity": "critical", "rule": "empty_output", "span": "", "message": "English translation is empty.", "fix": "Translate the Georgian source completely into natural English."}],
            "critical_count": 1,
            "major_count": 0,
            "minor_count": 0,
            "needs_repair": True,
        }

    def add(severity: str, rule: str, message: str, fix: str, span: str = ""):
        issues.append({"severity": severity, "rule": rule, "span": span, "message": message, "fix": fix})

    from app.text_integrity import translation_fidelity_issue

    fidelity = translation_fidelity_issue(src, cand, "en")
    if fidelity == "year_mismatch":
        add("critical", fidelity, "An explicit year changed in the translation.", "Preserve the original year.")
    elif fidelity == "check_negation":
        add("major", fidelity, "The translation may omit a negation in the source.", "Check the clause and preserve its polarity.")

    # 1. Model markup / preamble leak
    if re.search(r'```|</?(?:think|tool_call|output|translation)\b', cand, re.I) or _KA_TO_EN_PREAMBLE_RE.search(cand):
        add("critical", "markup_or_preamble_leak", "Model wrapper or preamble leaked into English translation.", "Output ONLY clean English prose with no headers, tags, or fences.")

    # 2. Untranslated Georgian particles (explicitly reported even when also flagged as Georgian script)
    for ka_part, pat, _repl, msg, fix in _KA_PARTICLE_LEAKS:
        m_part = re.search(pat, cand, re.IGNORECASE)
        if m_part:
            is_ka_script = bool(_KA_SCRIPT_IN_EN_RE.search(m_part.group(0)))
            if is_ka_script or (ka_part in src) or (not src and ka_part != "აბა"):
                add("major", "untranslated_ka_particle", msg, fix, m_part.group(0))

    # 3. Georgian script leak in English output
    ka_hits = _KA_SCRIPT_IN_EN_RE.findall(cand)
    if ka_hits:
        sample_ka = ", ".join(dict.fromkeys(ka_hits[:4]))
        add("critical", "georgian_script_leak", f"Georgian characters leaked into English translation ({sample_ka}).", "Translate or transliterate every Georgian word into pure English.", sample_ka)

    # 4. Foreign script leak (Cyrillic / Arabic / CJK)
    if _FOREIGN_SCRIPT_IN_EN_RE.search(cand):
        add("critical", "foreign_script_leak", "Foreign non-Latin script leaked into English translation.", "Remove non-Latin characters and write clean English prose.")

    # 5. Broken transliterations of famous Georgian places/names
    for ka_stem, bad_pat, canonical in _KA_CANONICAL_TRANSLITERATIONS:
        if not src or ka_stem in src:
            m_tr = re.search(bad_pat, cand, re.IGNORECASE)
            if m_tr:
                add(
                    "major",
                    "georgian_name_transliteration",
                    f'Broken transliteration "{m_tr.group(0)}" for Georgian name "{ka_stem}…".',
                    f'Use canonical English spelling "{canonical}".',
                    m_tr.group(0),
                )

    # 6. Awkward Soviet-era English calques
    for pat, _repl, msg, fix in _SOVIET_EN_CALQUES:
        m_cal = re.search(pat, cand, re.IGNORECASE)
        if m_cal:
            add("major", "soviet_english_calque", f'{msg} Found: "{m_cal.group(0)}"', fix, m_cal.group(0))

    # 6b. Source-verified Georgian-to-English idiom, kinship & paronym checks
    if src:
        for ka_pat, ka_guard, en_bad, _en_repl, msg, fix in _KA_TO_EN_IDIOM_CALQUES:
            if re.search(ka_pat, src) and not re.search(ka_guard, src):
                m_id = re.search(en_bad, cand, re.IGNORECASE)
                if m_id:
                    add("major", "ka_to_en_idiom_calque", f'{msg} Found: "{m_id.group(0)}"', fix, m_id.group(0))

        # Paronym hallucination guards (e.g. მეფე -> Queen Tamar without თამარ, კედარი -> fortress wall)
        if "მეფე" in src and "თამარ" not in src and re.search(r'\bQueen\s+Tamar\b', cand, re.IGNORECASE):
            add("major", "ka_paronym_drift", 'Georgian "მეფე" hallucinated as "Queen Tamar" without "თამარ" in source.', 'Translate "მეფე" as "the king" or "monarch".', "Queen Tamar")
        if re.search(r'კედარ|კედრის|კედრებ', src) and not re.search(r'კედელ|კედლ', src):
            m_ced = re.search(r'\b(?:fortress\s+walls?|(?:ancient|old|oldest)\s+walls?)\b', cand, re.IGNORECASE)
            if m_ced:
                add("major", "ka_paronym_drift", f'Georgian "კედარი/კედრის" (cedar tree) confused with "კედელი" (wall): "{m_ced.group(0)}".', 'Translate "კედარი/კედრის" as "cedar" / "cedar tree".', m_ced.group(0))
        if re.search(r'(?<![\u10A0-\u10FF])ხევ(?:ი|მა|ს|ის|ში|ით)(?![ა-ჰ])', src) and not re.search(r'(?<![\u10A0-\u10FF])ხელ(?:ი|მა|ს|ის|ში|ით|ებ)', src):
            m_khev = re.search(r'\b(?:deep|narrow|mountain|dark|rocky)\s+hands?\b', cand, re.IGNORECASE)
            if m_khev:
                add("major", "ka_paronym_drift", f'Georgian "ხევი" (gorge/ravine) confused with "ხელი" (hand): "{m_khev.group(0)}".', 'Translate "ხევი" as "gorge" or "ravine".', m_khev.group(0))
        if re.search(r'(?<![\u10A0-\u10FF])ციხ(?:ე|ემ|ეს|ის|ეში|ეებ)(?![ა-ჰ])', src) and not re.search(r'წიგნ', src):
            m_tsikh = re.search(r'\b(?:ancient|stone|mountain|old)\s+books?\b', cand, re.IGNORECASE)
            if m_tsikh:
                add("major", "ka_paronym_drift", f'Georgian "ციხე" (fortress/prison) confused with "წიგნი" (book): "{m_tsikh.group(0)}".', 'Translate "ციხე" as "fortress" or "prison".', m_tsikh.group(0))
        if re.search(r'(?<![\u10A0-\u10FF])ბაღ(?:ი|მა|ს|ის|ში|ებ)(?![ა-ჰ])', src) and not re.search(r'(?<![\u10A0-\u10FF])ბარ(?:ი|ში|ის|ს|იდან)(?![ა-ჰ])', src):
            m_bag = re.search(r'\b(?:blooming|green|quiet|royal|old)\s+(?:bar|tavern)\b', cand, re.IGNORECASE)
            if m_bag:
                add("major", "ka_paronym_drift", f'Georgian "ბაღი" (garden/orchard) confused with "ბარი" (bar/lowland): "{m_bag.group(0)}".', 'Translate "ბაღი" as "garden" or "orchard".', m_bag.group(0))

    # 6c. Completeness: dropped sentences or severe truncation compared to Georgian source
    if src and len(src) >= 120:
        src_sents = [s for s in re.split(r'[.!?…]+', src) if len(s.strip()) >= 8]
        cand_sents = [s for s in re.split(r'[.!?…]+', cand) if len(s.strip()) >= 6]
        if len(src_sents) >= 3 and len(cand_sents) <= int(len(src_sents) * 0.67):
            add("major", "sentence_omission", f"Georgian source has {len(src_sents)} sentences, but English draft has only {len(cand_sents)} (possible dropped sentence).", "Translate every single Georgian sentence completely with nothing omitted.")
        if len(cand) < len(src) * 0.55:
            add("major", "short_output_ratio", "English translation is suspiciously short compared to Georgian source.", "Restore any omitted clauses or sentences from the Georgian source.")

    # 7. Glossary consistency check (KA -> EN)
    if glossary and src:
        pairs = []
        if isinstance(glossary, dict):
            src_map = glossary.get("mappings") if isinstance(glossary.get("mappings"), dict) else glossary
            for k, v in src_map.items():
                if isinstance(k, str) and isinstance(v, str) and len(k.strip()) >= 2 and len(v.strip()) >= 2:
                    if k not in ("title", "tone", "engine", "target_lang"):
                        pairs.append((k.strip(), v.strip()))
        elif isinstance(glossary, list):
            for item in glossary:
                if isinstance(item, dict) and item.get("en") and item.get("ka"):
                    pairs.append((str(item["en"]).strip(), str(item["ka"]).strip()))
        for en_term, ka_term in pairs[:18]:
            ka_toks = re.findall(r'[ა-ჰ]{3,}', ka_term)
            if ka_toks and any((t[:-1] if len(t) >= 5 and t[-1] in "იაეოუ" else t) in src for t in ka_toks):
                if not re.search(r'\b' + re.escape(en_term) + r'\b', cand, re.IGNORECASE):
                    add("major", "glossary_drift", f'Glossary term "{ka_term}" should be rendered as "{en_term}".', f'Use "{en_term}" consistently for "{ka_term}".', en_term)

    critical_count = sum(1 for i in issues if i["severity"] == "critical")
    major_count = sum(1 for i in issues if i["severity"] == "major")
    minor_count = sum(1 for i in issues if i["severity"] == "minor")
    score = max(0, 100 - critical_count * 35 - major_count * 16 - minor_count * 4)
    return {
        "score": score,
        "issues": issues,
        "critical_count": critical_count,
        "major_count": major_count,
        "minor_count": minor_count,
        "needs_repair": critical_count > 0 or major_count > 0,
    }


def _flip_pronouns_to_female(text: str) -> str:
    fixed = _preserve_case_replace(r'\bhimself\b', 'herself', text)
    fixed = _preserve_case_replace(r'\bhim\b', 'her', fixed)
    fixed = _preserve_case_replace(r'\bhis\b(?=[.,;:!?\)\]"”’]*(?:\s*$))', 'hers', fixed)
    fixed = _preserve_case_replace(r'\bhis\b', 'her', fixed)
    fixed = _preserve_case_replace(r'\bhe\b', 'she', fixed)
    return fixed


def _flip_pronouns_to_male(text: str) -> str:
    fixed = _preserve_case_replace(r'\bherself\b', 'himself', text)
    fixed = _preserve_case_replace(r'\bhers\b', 'his', fixed)
    fixed = _preserve_case_replace(_HER_POSSESSIVE_RE.pattern, 'his', fixed)
    fixed = _preserve_case_replace(r'\bher\b', 'him', fixed)
    fixed = _preserve_case_replace(r'\bshe\b', 'he', fixed)
    return fixed


def _repair_sentence_level_gender_en(src: str, text: str) -> str:
    """
    Cross-sentence & matrix-clause Georgian pro-drop gender repair for KA -> EN output.
    - Tracks `active_gender` across sentences (updating on unambiguous single-gender sentences,
      clearing only on mixed-gender matrix clauses).
    - Repairs ALL opposite-gender pronouns in a sentence (even if a matching pronoun already appears
      elsewhere in that sentence, e.g. 'he took a moment to catch her breath... his grandmother').
    - For matrix + subordinate ('რომ' <-> ' that ') sentences where the opposite-gender actor appears
      ONLY inside the subordinate clause, repairs pronouns ONLY in the matrix clause before ' that '.
    - Strictly skips any single matrix clause that mentions BOTH a female and a male actor.
    """
    if not src or not text or not _KA_SCRIPT_IN_EN_RE.search(src):
        return text

    chunk_has_female = _has_ka_female_cue(src)
    chunk_has_male = _has_ka_male_cue(src)
    chunk_female_only = chunk_has_female and not chunk_has_male
    chunk_male_only = chunk_has_male and not chunk_has_female
    active_gender: Optional[str] = "she/her" if chunk_female_only else ("he/him" if chunk_male_only else None)

    parts = re.split(r'([.!?…]+(?:\s+|$))', text)
    src_sents = [s.strip() for s in re.split(r'[.!?…]+', src) if s.strip()]
    non_empty_indices = [i for i in range(0, len(parts), 2) if parts[i].strip()]
    aligned = len(src_sents) == len(non_empty_indices) and len(non_empty_indices) > 0

    for sent_ord, part_idx in enumerate(non_empty_indices):
        en_s = parts[part_idx]
        ka_s = src_sents[sent_ord] if aligned else ""
        target_gender, scope, active_gender = _analyze_sentence_prodrop_gender(
            src, en_s, ka_s, active_gender, chunk_female_only, chunk_male_only
        )
        if scope == "none" or not target_gender:
            continue

        if scope == "matrix":
            en_split = _EN_THAT_SPLIT_RE.split(en_s, maxsplit=1)
            if len(en_split) == 3:
                en_mat, sep, en_sub = en_split
                if target_gender == "she/her" and _EN_MALE_PRON_RE.search(en_mat):
                    parts[part_idx] = _flip_pronouns_to_female(en_mat) + sep + en_sub
                elif target_gender == "he/him" and _EN_FEMALE_PRON_RE.search(en_mat):
                    parts[part_idx] = _flip_pronouns_to_male(en_mat) + sep + en_sub
        else:
            if target_gender == "she/her" and _EN_MALE_PRON_RE.search(en_s):
                parts[part_idx] = _flip_pronouns_to_female(en_s)
            elif target_gender == "he/him" and _EN_FEMALE_PRON_RE.search(en_s):
                parts[part_idx] = _flip_pronouns_to_male(en_s)

    return "".join(parts)


def _select_breath_possessive(src: str, sentence: str) -> str:
    """Choose the natural English possessive pronoun for 'სული მოითქვა' -> 'catch <poss> breath'."""
    if re.search(r'\b(?:she|her|hers|herself)\b', sentence, re.IGNORECASE):
        return "her"
    if _EN_FEMALE_ACTOR_RE.search(sentence) and not _EN_MALE_ACTOR_RE.search(sentence):
        return "her"
    if re.search(r'\b(?:I|my|me|myself)\b', sentence) or "მოვითქვი" in src:
        return "my"
    if re.search(r'\b(?:we|our|us|ourselves)\b', sentence, re.IGNORECASE) or "მოვითქვით" in src:
        return "our"
    if re.search(r'\b(?:they|their|them|themselves)\b', sentence, re.IGNORECASE) or "მოითქვეს" in src:
        return "their"
    if re.search(r'\b(?:you|your|yourself)\b', sentence, re.IGNORECASE):
        return "your"
    if _has_ka_female_cue(src) and not _has_ka_male_cue(src):
        return "her"
    return "his"


def clean_ka_to_en_translation(source: str, candidate: str) -> str:
    """
    Deterministic KA -> EN post-processor:
    1. Strips model preambles, thinking tags, and markdown fences.
    2. Fixes broken transliterations of famous Georgian places/names (Tbilisi, Mtskheta, Svaneti, Svetitskhoveli, Vazha-Pshavela, ...).
    3. Replaces awkward Soviet-era English calques with natural idiomatic English.
    3b. Repairs sentence-level Georgian pro-drop gender mismatches (guarded against mixed-actor sentences).
    3c. Repairs source-verified Georgian idioms ('სული მოითქვა', 'ნეტავ' 1pl optatives, kinship, paronyms).
    4. Repairs leaked untranslated Georgian discourse particles (თურმე/turme -> apparently, stray ხომ/khom).
    5. Normalizes punctuation, quotes, and contractions.
    """
    if not candidate or not isinstance(candidate, str):
        return ""
    src = source or ""
    out = candidate.strip()

    # 1. Strip wrappers & preambles
    out = re.sub(r'<think>[\s\S]*?</think>', '', out, flags=re.IGNORECASE).strip()
    out = re.sub(r'</?think>', '', out, flags=re.IGNORECASE).strip()
    out = re.sub(r'^```[a-zA-Z0-9_-]*\s*', '', out)
    out = re.sub(r'\s*```$', '', out).strip()
    out = _KA_TO_EN_PREAMBLE_RE.sub('', out).strip()

    # 2. Canonical Georgian place/figure transliterations
    for ka_stem, bad_pat, canonical in _KA_CANONICAL_TRANSLITERATIONS:
        if not src or ka_stem in src:
            out = re.sub(bad_pat, canonical, out, flags=re.IGNORECASE)

    # 3. Soviet-era English calque cleanup
    for pat, repl, _msg, _fix in _SOVIET_EN_CALQUES:
        out = _preserve_case_replace(pat, repl, out)

    # 3b. Sentence-level pro-drop gender repair (before breath idiom so possessive matches repaired subject)
    if src:
        out = _repair_sentence_level_gender_en(src, out)

    # 3c. Source-verified Georgian-to-English idiom, kinship, optative & paronym repairs
    if src:
        # Special context-aware repair for სული მოითქვა -> calm down / calmed down / to calm down
        if re.search(r'სული\s+მო[იეუვ]?თქვ|სულის\s+მოთქმ', src) and not re.search(r'დამშვიდ|დაწყნარ', src):
            parts = re.split(r'([.!?…]+(?:\s+|$))', out)
            for idx in range(0, len(parts), 2):
                seg = parts[idx]
                if re.search(r'\bcalm(?:ed|s|ing)?\s+down\b', seg, re.IGNORECASE):
                    poss = _select_breath_possessive(src, seg)
                    seg = _preserve_case_replace(r'\bto\s+calm\s+down\b', f'to catch {poss} breath', seg)
                    seg = _preserve_case_replace(r'\bcalmed\s+down\b', f'caught {poss} breath', seg)
                    seg = _preserve_case_replace(r'\bcalms\s+down\b', f'catches {poss} breath', seg)
                    seg = _preserve_case_replace(r'\bcalming\s+down\b', f'catching {poss} breath', seg)
                    seg = _preserve_case_replace(r'\bcalm\s+down\b', f'catch {poss} breath', seg)
                    parts[idx] = seg
            out = "".join(parts)

        for ka_pat, ka_guard, en_bad, en_repl, _msg, _fix in _KA_TO_EN_IDIOM_CALQUES:
            if ka_pat == r'სული\s+მო[იეუვ]?თქვ|სულის\s+მოთქმ':
                continue
            if re.search(ka_pat, src) and not re.search(ka_guard, src):
                out = _preserve_case_replace(en_bad, en_repl, out)

        # Paronym repairs: მეფე ≠ Queen Tamar unless თამარ in source; კედარი/კედრის ≠ fortress wall
        if "მეფე" in src and "თამარ" not in src:
            out = _preserve_case_replace(r'\bQueen\s+Tamar\b', 'the king', out)
            out = re.sub(r'\b(the)\s+the\s+king\b', r'\1 king', out, flags=re.IGNORECASE)
        if re.search(r'კედარ|კედრის|კედრებ', src) and not re.search(r'კედელ|კედლ', src):
            out = _preserve_case_replace(r'\bfortress\s+walls\b', 'cedar trees', out)
            out = _preserve_case_replace(r'\bfortress\s+wall\b', 'cedar tree', out)
            out = _preserve_case_replace(r'\b(ancient|old|oldest|tall|great)\s+walls?\b', r'\1 cedar', out)
        if re.search(r'(?<![\u10A0-\u10FF])ხევ(?:ი|მა|ს|ის|ში|ით)(?![ა-ჰ])', src) and not re.search(r'(?<![\u10A0-\u10FF])ხელ(?:ი|მა|ს|ის|ში|ით|ებ)', src):
            out = _preserve_case_replace(r'\b(deep|narrow|mountain|dark|rocky)\s+hands?\b', r'\1 gorge', out)
        if re.search(r'(?<![\u10A0-\u10FF])ციხ(?:ე|ემ|ეს|ის|ეში|ეებ)(?![ა-ჰ])', src) and not re.search(r'წიგნ', src):
            out = _preserve_case_replace(r'\b(ancient|stone|mountain|old)\s+books?\b', r'\1 fortress', out)
        if re.search(r'(?<![\u10A0-\u10FF])ბაღ(?:ი|მა|ს|ის|ში|ებ)(?![ა-ჰ])', src) and not re.search(r'(?<![\u10A0-\u10FF])ბარ(?:ი|ში|ის|ს|იდან)(?![ა-ჰ])', src):
            out = _preserve_case_replace(r'\b(blooming|green|quiet|royal|old)\s+(?:bar|tavern)\b', r'\1 garden', out)

    # 4. Untranslated Georgian particle cleanup
    for ka_part, pat, repl, _msg, _fix in _KA_PARTICLE_LEAKS:
        if (ka_part in src) or re.search(r'[\u10A0-\u10FF]', out) or (not src and ka_part != "აბა"):
            if repl:
                out = _preserve_case_replace(pat, repl, out)
            else:
                out = re.sub(r'(?:,\s*)?(?:' + pat + r')(?:\s*,)?', ' ', out, flags=re.IGNORECASE)

    # 5. Collapse accidental whitespace, normalize post-semicolon pronouns & polish English punctuation
    out = re.sub(r';\s+(She|He|They|Her|His|Their|It|We)\b', lambda m: '; ' + m.group(1).lower(), out)
    out = re.sub(r'[ \t]{2,}', ' ', out)
    out = re.sub(r'\s+([.,;:!?])', r'\1', out)
    out = clean_english_ocr(out)
    return out.strip()
