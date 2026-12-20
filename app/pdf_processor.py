import re
import uuid
from typing import List, Dict, Tuple, Optional, Any
from pathlib import Path
from pypdf import PdfReader

from app.models import Chapter, BookData
from app.text_integrity import reflow_narrative_paragraphs

CHAPTER_PATTERNS = [
    re.compile(r'^\s*(chapter\s+(?:[0-9]+|[ivxlcdm]+|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty(?:-[a-z]+)?))\b\s*[:.\-–—]?\s*(.*)$', re.IGNORECASE),
    re.compile(r'^\s*(c\s+h\s+a\s+p\s+t\s+e\s+r\s+(?:[0-9]+|[ivxlcdm]+))\b\s*[:.\-–—]?\s*(.*)$', re.IGNORECASE),
    re.compile(r'^\s*(part\s+(?:[0-9]+|[ivxlcdm]+|one|two|three|four|five|six|seven|eight|nine|ten))\b\s*[:.\-–—]?\s*(.*)$', re.IGNORECASE),
    re.compile(r'^\s*(p\s+a\s+r\s+t\s+(?:[0-9]+|[ivxlcdm]+))\b\s*[:.\-–—]?\s*(.*)$', re.IGNORECASE),
    re.compile(r'^\s*(book\s+(?:[0-9]+|[ivxlcdm]+|one|two|three|four|five))\b\s*[:.\-–—]?\s*(.*)$', re.IGNORECASE),
    re.compile(r'^\s*(act\s+(?:[0-9]+|[ivxlcdm]+))\s*[:.\-–—]?\s*(.*)$', re.IGNORECASE),
    re.compile(r'^\s*(prologue|epilogue|introduction|preface|foreword|conclusion|afterword)\b\s*[:.\-–—]?\s*(.*)$', re.IGNORECASE),
    re.compile(r'^\s*(თავი\s+(?:[0-9]+|[ა-ჰ]+|პირველი|მეორე|მესამე|მეოთხე|მეხუთე|მეექვსე|მეშვიდე|მერვე|მეცხრე|მეათე))\s*[:.\-–—]?\s*(.*)$'),
    re.compile(r'^\s*(ნაწილი\s+(?:[0-9]+|[ა-ჰ]+|პირველი|მეორე|მესამე|მეოთხე|მეხუთე))\s*[:.\-–—]?\s*(.*)$'),
    re.compile(r'^\s*(წიგნი\s+(?:[0-9]+|[ა-ჰ]+))\s*[:.\-–—]?\s*(.*)$'),
    re.compile(r'^\s*(შესავალი|წინასიტყვაობა|ბოლოსიტყვაობა|დასკვნა|დანართი|პროლოგი|ეპილოგი)\b\s*[:.\-–—]?\s*(.*)$'),
]

# Isolated numeric page headers/footers: "12", "Page 12", "Page 12 of 340", "- 12 -", "— 12 —", "გვ. 12", "[12]"
# Strictly full-line anchored so numbers inside prose ("In 1984, 12 ships sailed") are NEVER touched.
PAGE_NUMBER_PATTERN = re.compile(
    r'^\s*(?:[-–—|•·\[\(]\s*)?(?:(?:page|p\.|pp\.|გვ\.|გვერდი)\s*)?\d{1,4}(?:\s*(?:of|/)\s*\d{1,4})?(?:\s*[-–—|•·\]\)])?\s*$',
    re.IGNORECASE,
)

# Standalone Roman numeral header/footer matcher (applied ONLY at top/bottom page edges so body Roman headings survive)
_ROMAN_NUMERAL_CORE = r'(?:c{0,3}(?:xc|xl|l?x{0,3})(?:ix|iv|v?i{0,3}))'
_ROMAN_PAGE_NUMBER_RE = re.compile(
    r'^\s*(?P<prefix>[-–—|•·\[\(]\s*|page\s+|p\.\s*)?(?P<num>' + _ROMAN_NUMERAL_CORE + r')(?P<suffix>\s*[-–—|•·\]\)])?\s*$',
    re.IGNORECASE,
)

HYPHENATED_LINE_BREAK = re.compile(
    r'([A-Za-z\u10A0-\u10FF\u1C90-\u1CBF]+)[-\u00AD\u2010\u2011][ \t]*\r?\n[ \t]*([A-Za-z\u10A0-\u10FF\u1C90-\u1CBF]+)'
)
TOC_DOTTED_LINE_RE = re.compile(r'\.{3,}\s*\d+\s*$|…\s*\d+\s*$')

_EN_COMPOUND_HYPHEN_PREFIXES = {
    "self", "well", "cross", "state", "half", "co", "pre", "post", "non", "multi",
    "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety",
    "servant", "high", "low", "long", "short", "ever", "here", "day", "face",
    "people", "decision", "goal", "institution", "value", "from", "to", "as",
    "open", "real", "full", "part", "world", "first", "second", "third", "step",
    "end", "up", "anti", "mid", "mother", "father", "brother", "sister",
}
_EN_COMPOUND_HYPHEN_SUFFIXES = {
    "year", "old", "known", "conscious", "made", "like", "leader", "leaders",
    "leadership", "first", "building", "user", "now", "day", "face", "time",
    "term", "level", "rate", "scale", "wide", "based", "driven", "oriented",
    "source", "class", "hand", "date", "law", "free", "friendly", "ready",
}

# Authentic Georgian hyphenated compounds (exact pair prefixes) preserved across line breaks
_KA_COMPOUND_PAIRS = (
    ("ერთ", "ერთ"),
    ("ვაჟა", "ფშაველ"),
    ("სულხან", "საბ"),
    ("სამცხე", "ჯავახეთ"),
    ("რაჭა", "ლეჩხუმ"),
    ("ქვემო", "ქართლ"),
    ("შიდა", "ქართლ"),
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
    ("თან", "თან"),
    ("ხან", "ხან"),
    ("დრო", "დრო"),
    ("სხვა", "სხვა"),
    ("უფრო", "უფრო"),
    ("რაღაც", "რაღაც"),
    ("გზა", "კვალ"),
    ("სახელ", "გვარ"),
    ("მისვლა", "მოსვლ"),
    ("ჩრდილო", "აღმოსავლ"),
    ("ჩრდილო", "დასავლ"),
    ("სამხრეთ", "აღმოსავლ"),
    ("სამხრეთ", "დასავლ"),
    ("აღმოსავლეთ", "დასავლ"),
    ("ქართულ", "ინგლის"),
    ("ინგლისურ", "ქართულ"),
    ("რუსულ", "ქართულ"),
    ("სამეცნიერო", "კვლევ"),
    ("საზოგადოებრივ", "პოლიტიკ"),
    ("ისტორიულ", "კულტურ"),
    ("მეცნიერულ", "ტექნიკ"),
    ("სოციალურ", "ეკონომიკ"),
    ("სასწავლო", "სამეცნიერ"),
)
_KA_QUOTATIVE_CLITICS = {"ო", "მეთქი", "თქო"}
_KA_CHAR_RE = re.compile(r'[\u10A0-\u10FF\u1C90-\u1CBF]')
_ABBREV_END_RE = re.compile(
    r'\b(?:Mr|Mrs|Ms|Dr|Prof|Gen|Col|Capt|Lt|Sr|Jr|St|Rev|Hon|No|Vol|Ch|pp?|e\.g|i\.e|vs|etc|ე\.ი|ე\.წ|ა\.შ|სხვ)\.$',
    re.IGNORECASE,
)

ACAD_NUSX_MAP = str.maketrans({
    "a": "ა", "b": "ბ", "g": "გ", "d": "დ", "e": "ე", "v": "ვ", "z": "ზ",
    "T": "თ", "i": "ი", "k": "კ", "l": "ლ", "m": "მ", "n": "ნ", "o": "ო",
    "p": "პ", "J": "ჟ", "r": "რ", "s": "ს", "t": "ტ", "u": "უ", "f": "ფ",
    "q": "ქ", "R": "ღ", "y": "ყ", "S": "შ", "C": "ჩ", "c": "ც", "Z": "ძ",
    "w": "წ", "W": "ჭ", "x": "ხ", "j": "ჯ", "h": "ჰ",
})
ACAD_NUSX_FONT_RE = re.compile(r'acad|litnusx|acadnusx|acadmtavr|geo[_ -]?(?:times|arial|sylfaen|nusx)|bpg[_ -]?nusx|nusx', re.IGNORECASE)
_ACAD_MIDWORD_RE = re.compile(r'[a-z][TRSCZWJ][a-z]')


def is_acadnusx_font(font_name: Optional[str]) -> bool:
    return bool(font_name and ACAD_NUSX_FONT_RE.search(str(font_name)))


def decode_acadnusx(text: str) -> str:
    """Deterministically convert legacy 8-bit Georgian AcadNusx / LitNusx ASCII text into UTF-8 Mkhedruli."""
    if not text:
        return ""
    return text.translate(ACAD_NUSX_MAP)


def looks_like_acadnusx(text: str) -> bool:
    """Detect unmistakable AcadNusx text (mid-word Georgian shift-consonants like 'saqarTvelo', 'qarTuli') with zero Unicode Mkhedruli."""
    if not text or len(text) < 20:
        return False
    if re.search(r'[\u10A0-\u10FF]', text):
        return False
    hits = _ACAD_MIDWORD_RE.findall(text)
    if len(hits) >= 4:
        return True
    if len(hits) >= 2 and re.search(r'\b(?:saqarTvelo|qarTuli|Tbilisi|Cven|romel|magram|aris|iyos|wigni)\b', text):
        return True
    return False


def _page_uses_acadnusx_font(page: Any) -> bool:
    try:
        resources = page.get("/Resources") or {}
        if hasattr(resources, "get_object"):
            resources = resources.get_object()
        fonts = resources.get("/Font") or {}
        if hasattr(fonts, "get_object"):
            fonts = fonts.get_object()
        if isinstance(fonts, dict):
            for fref in fonts.values():
                fobj = fref.get_object() if hasattr(fref, "get_object") else fref
                if isinstance(fobj, dict):
                    base_font = str(fobj.get("/BaseFont") or "")
                    if is_acadnusx_font(base_font):
                        return True
    except Exception:
        pass
    return False


def is_isolated_page_number_line(line: str, is_edge: bool = False) -> bool:
    """
    Detect isolated page-number headers/footers ('Page 12', 'Page 12 of 340', '- 12 -', '— 12 —',
    and top/bottom standalone Roman numerals like 'iv', 'XII', '— xiv —') without ever matching numbers in prose.
    """
    s = (line or "").strip()
    if not s or len(s) > 32:
        return False
    if PAGE_NUMBER_PATTERN.match(s):
        return True
    if is_edge:
        m = _ROMAN_PAGE_NUMBER_RE.match(s)
        if m:
            num = m.group("num") or ""
            if num:
                # Decorated ("- iv -", "Page XII"), lowercase ("i", "iv", "xii"), or >= 2 Roman numerals ("II", "XIV")
                has_decor = bool((m.group("prefix") or "").strip() or (m.group("suffix") or "").strip())
                if has_decor or num.islower() or len(num) >= 2:
                    return True
    return False


def _is_georgian_hyphen_compound(left: str, right: str) -> bool:
    """Return True when a hyphen between two Georgian tokens represents a real compound (e.g. ერთ-ერთი)."""
    if right in _KA_QUOTATIVE_CLITICS:
        return True
    for p_left, p_right in _KA_COMPOUND_PAIRS:
        if left == p_left and right.startswith(p_right):
            return True
    # Georgian reduplicative compounds (e.g. ერთ-ერთი, ნელ-ნელა, ცალ-ცალკე, თავ-თავისი, ძველ-ძველი)
    if 3 <= len(left) <= 6 and (right == left or right.startswith(left)):
        return True
    return False


def dehyphenate_line_breaks(text: str) -> str:
    """
    De-hyphenate line-broken English AND Georgian words cleanly:
    - 'inter-\\nnational' -> 'international', 'საქარ-\\nთველო' -> 'საქართველო'
    - Preserves genuine compounds: 'servant-\\nleader' -> 'servant-leader', 'ერთ-\\nერთი' -> 'ერთ-ერთი'
    """
    if not text:
        return ""

    def _rejoin(m: re.Match) -> str:
        left, right = m.group(1), m.group(2)
        left_is_ka = bool(_KA_CHAR_RE.search(left))
        right_is_ka = bool(_KA_CHAR_RE.search(right))
        if left_is_ka and right_is_ka:
            if _is_georgian_hyphen_compound(left, right):
                return f"{left}-{right}"
            return f"{left}{right}"
        if not left_is_ka and not right_is_ka:
            if left.lower() in _EN_COMPOUND_HYPHEN_PREFIXES or right.lower() in _EN_COMPOUND_HYPHEN_SUFFIXES:
                return f"{left}-{right}"
            return f"{left}{right}"
        # Mixed-script hyphenation (e.g. Google-\nის -> Google-ის): preserve hyphen
        return f"{left}-{right}"

    return HYPHENATED_LINE_BREAK.sub(_rejoin, text)


def _is_heading_or_title_line(s: str) -> bool:
    if not s:
        return False
    for pat in CHAPTER_PATTERNS:
        if pat.match(s):
            return True
    if len(s) <= 8 and re.fullmatch(r'[IVXLCDM]{1,6}\.?', s):
        return True
    # Short ALL-CAPS English heading/title (not a prose sentence)
    if 3 <= len(s) <= 60 and s.isupper() and not re.search(r'[.!?…]$', s) and re.search(r'[A-Z]', s):
        return True
    return False


def _rejoin_soft_wrapped_paragraphs(text: str) -> str:
    """
    Preserve genuine paragraph breaks (blank lines, headings, dialogue starts, short paragraph-ending lines)
    while smoothly rejoining soft-wrapped lines inside English and Georgian Mkhedruli paragraphs.
    """
    if not text or "\n" not in text:
        return text

    raw_blocks = re.split(r'\n[ \t]*\n+', text)
    out_paragraphs: List[str] = []

    for block in raw_blocks:
        lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
        if not lines:
            continue
        if len(lines) == 1:
            out_paragraphs.append(lines[0])
            continue

        block_max_len = max(len(ln) for ln in lines)
        cur = ""
        prev_raw_len = 0

        for ln in lines:
            is_head = _is_heading_or_title_line(ln)
            is_dialogue = bool(re.match(r'^(?:[—–\u2014\u2013]\s*|-\s+)', ln))

            if not cur:
                cur = ln
                prev_raw_len = len(ln)
                continue

            if is_head or is_dialogue or _is_heading_or_title_line(cur):
                out_paragraphs.append(cur)
                cur = ln
                prev_raw_len = len(ln)
                continue

            prev_ends_terminal = bool(re.search(r'[.!?…჻]["\'”’»“\])}]?\s*$', cur)) and not bool(_ABBREV_END_RE.search(cur))
            next_starts_lower_en = bool(re.match(r'^[a-z,;:]', ln))

            # If previous line ended a sentence AND was visibly shorter than the wrapped column width,
            # treat it as the end of a paragraph even when the PDF omitted a blank line.
            is_short_para_end = (
                prev_ends_terminal
                and not next_starts_lower_en
                and block_max_len >= 52
                and prev_raw_len < int(block_max_len * 0.68)
            )
            if is_short_para_end:
                out_paragraphs.append(cur)
                cur = ln
                prev_raw_len = len(ln)
            else:
                cur = cur + " " + ln
                prev_raw_len = len(ln)

        if cur:
            out_paragraphs.append(cur)

    return "\n\n".join(out_paragraphs)


def _strip_isolated_page_numbers_from_page(page_text: str) -> str:
    if not page_text or not page_text.strip():
        return page_text
    raw_lines = page_text.splitlines()
    non_empty_indices = [i for i, ln in enumerate(raw_lines) if ln.strip()]
    if not non_empty_indices:
        return ""
    # Top 2 and bottom 2 non-empty lines qualify as page edges for standalone Roman numerals
    edge_indices = set(non_empty_indices[:2] + non_empty_indices[-2:])
    has_body = len(non_empty_indices) >= 2
    out_lines: List[str] = []
    for idx, ln in enumerate(raw_lines):
        s = ln.strip()
        if not s:
            out_lines.append("")
            continue
        is_edge = has_body and (idx in edge_indices)
        if is_isolated_page_number_line(s, is_edge=is_edge):
            continue
        out_lines.append(ln)
    return "\n".join(out_lines).strip()


def strip_running_headers_footers(page_texts: List[str]) -> List[str]:
    """
    Remove:
    1. Isolated page-number headers/footers ('Page 12', 'Page 12 of 340', '- 12 -', '— 12 —',
       and top/bottom standalone Roman numerals) without touching numbers inside prose.
    2. Repeated running headers/footers (book title, author name, section header) that appear
       in the top 2 or bottom 2 lines across >= 3 pages (and >= 25% of pages).
    """
    pre_cleaned = [_strip_isolated_page_numbers_from_page(p) if (p and p.strip()) else p for p in page_texts]
    non_empty = [p for p in pre_cleaned if p and p.strip()]
    if len(non_empty) < 4:
        return pre_cleaned

    def _norm_edge(s: str) -> str:
        # Normalize varying page numbers so "The Servant as Leader Page 2..28" collapses to one running footer key
        t_norm = re.sub(r'\s+', ' ', s).strip().lower()
        t_norm = re.sub(r'\b\d+\b', '#', t_norm)
        t_norm = re.sub(r'\bpage\s+[ivxlcdm]+\b', 'page #', t_norm)
        return t_norm

    edge_counts: Dict[str, int] = {}
    for p in non_empty:
        lines = [ln.strip() for ln in p.splitlines() if ln.strip()]
        if len(lines) < 3:
            continue
        candidates = set(lines[:2] + lines[-2:])
        for cand in candidates:
            if len(cand) <= 90 and not re.search(r'[.!?…]$', cand):
                norm = _norm_edge(cand)
                edge_counts[norm] = edge_counts.get(norm, 0) + 1

    min_hits = max(3, int(len(non_empty) * 0.25))
    repeated = {k for k, cnt in edge_counts.items() if cnt >= min_hits}
    if not repeated:
        return pre_cleaned

    cleaned_pages: List[str] = []
    for p in pre_cleaned:
        if not p or not p.strip():
            cleaned_pages.append(p)
            continue
        raw_lines = p.splitlines()
        # Only strip matching lines near top (first 2 non-empty) or bottom (last 2 non-empty)
        non_empty_indices = [i for i, ln in enumerate(raw_lines) if ln.strip()]
        edge_indices = set(non_empty_indices[:2] + non_empty_indices[-2:])
        out_lines = []
        for idx, ln in enumerate(raw_lines):
            if idx in edge_indices:
                norm = _norm_edge(ln)
                if norm in repeated:
                    continue
            out_lines.append(ln)
        cleaned_pages.append("\n".join(out_lines).strip())
    return cleaned_pages


def _split_text_cleanly(text: str, target_words: int = 1800) -> List[str]:
    """
    Subdivide oversized chapters strictly on paragraph or sentence boundaries
    so audiobook chapters never cut a sentence in half.
    """
    paragraphs = [p.strip() for p in re.split(r'\n\s*\n', text) if p.strip()]
    if not paragraphs:
        return [text]

    parts: List[str] = []
    cur_paras: List[str] = []
    cur_words = 0

    def _flush():
        nonlocal cur_paras, cur_words
        if cur_paras:
            parts.append("\n\n".join(cur_paras).strip())
            cur_paras = []
            cur_words = 0

    for para in paragraphs:
        p_words = len(para.split())
        if cur_words > 0 and cur_words + p_words > target_words:
            _flush()
        if p_words > target_words:
            # Split single huge paragraph on sentence boundaries
            sentences = re.split(r'(?<=[.!?…])\s+', para)
            s_buf: List[str] = []
            s_words = 0
            for sent in sentences:
                sw = len(sent.split())
                if s_words > 0 and s_words + sw > target_words:
                    cur_paras.append(" ".join(s_buf))
                    cur_words += s_words
                    _flush()
                    s_buf = [sent]
                    s_words = sw
                else:
                    s_buf.append(sent)
                    s_words += sw
            if s_buf:
                cur_paras.append(" ".join(s_buf))
                cur_words += s_words
        else:
            cur_paras.append(para)
            cur_words += p_words

    _flush()
    return parts or [text]


def detect_scanned_pdf_pages(
    page_texts: List[str],
    min_chars: int = 35,
    min_alnum_chars: int = 20,
) -> Dict[str, Any]:
    """
    Identify low-text-density or garbled-encoding PDF pages that require OCR fallback.
    Protects short digital headings ('Chapter 1', 'PART TWO', 'THE END', 'თავი 1') from false positives.
    Returns 0-based `scanned_page_indices` and 1-based `needs_ocr_pages`.
    """
    scanned_indices: List[int] = []
    for idx, raw in enumerate(page_texts):
        s = (raw or "").strip()
        if not s:
            scanned_indices.append(idx)
            continue

        # Garbled PDF CMap / replacement-character flood strictly needs OCR
        repl_count = s.count("\ufffd")
        if repl_count >= 3 or (len(s) > 0 and repl_count / len(s) > 0.15):
            scanned_indices.append(idx)
            continue

        # Protect clean digital headings/title pages from false OCR trigger
        lines = [ln.strip() for ln in s.splitlines() if ln.strip()]
        if len(lines) <= 3 and any(
            _is_heading_or_title_line(ln) or re.fullmatch(r'(?:the\s+end|finis|დასასრული)', ln, re.IGNORECASE)
            for ln in lines
        ):
            continue

        alnum_chars = len(re.findall(r'[A-Za-z0-9\u10A0-\u10FF\u1C90-\u1CBF]', s))
        if len(s) < min_chars and alnum_chars < min_alnum_chars:
            scanned_indices.append(idx)

    total = len(page_texts)
    ratio = round(len(scanned_indices) / max(1, total), 3)
    return {
        "scanned_page_indices": scanned_indices,
        "needs_ocr_pages": [i + 1 for i in scanned_indices],
        "total_pages": total,
        "scanned_ratio": ratio,
        "is_primarily_scanned": total > 0 and ratio >= 0.5,
    }


def clean_page_text(text: str, rejoin_lines: bool = True) -> str:
    """Clean common PDF extraction artifacts from a single page's text using language-aware linguistics."""
    if not text:
        return ""

    text = text.replace("\r\n", "\n").replace("\r", "\n")
    ka_count = len(re.findall(r'[\u10A0-\u10FF\u1C90-\u1CBF]', text))
    en_count = len(re.findall(r'[A-Za-z]', text))
    is_ka_page = ka_count > en_count and ka_count >= 5

    from app.english_linguistics import clean_english_ocr, reconstruct_spaced_headings
    if not is_ka_page:
        # Run spaced-heading reconstruction per line so \n\n paragraph breaks after headings/Roman numerals never collapse
        text = "\n".join(reconstruct_spaced_headings(ln) if ln.strip() else "" for ln in text.splitlines())

    # 1. Strip isolated page-number headers/footers & top/bottom standalone Roman numerals BEFORE de-hyphenation
    lines = text.splitlines()
    non_empty_indices = [i for i, ln in enumerate(lines) if ln.strip()]
    edge_indices = set(non_empty_indices[:2] + non_empty_indices[-2:])
    has_body = len(non_empty_indices) >= 2

    cleaned_lines: List[str] = []
    for idx, line in enumerate(lines):
        stripped = line.strip()
        if not stripped:
            cleaned_lines.append("")
            continue
        is_edge = has_body and (idx in edge_indices)
        if is_isolated_page_number_line(stripped, is_edge=is_edge):
            continue
        cleaned_line = re.sub(r'[ \t]+', ' ', stripped)
        cleaned_lines.append(cleaned_line)

    result = "\n".join(cleaned_lines)
    result = re.sub(r'\n{3,}', '\n\n', result).strip()

    # 2. De-hyphenate line-broken English & Georgian words while preserving real hyphenated compounds
    result = dehyphenate_line_breaks(result)

    # 3. Preserve genuine paragraph breaks while smoothly rejoining soft-wrapped lines inside paragraphs
    if rejoin_lines:
        result = _rejoin_soft_wrapped_paragraphs(result)

    # 4. Language-specific deterministic OCR & typography polish (per-paragraph so \n\n breaks stay intact)
    if is_ka_page:
        from app.transcription_engine import clean_georgian_ocr_and_transcript
        result = clean_georgian_ocr_and_transcript(result)
    else:
        paras = [p for p in re.split(r'\n[ \t]*\n+', result) if p.strip()]
        if len(paras) > 1:
            cleaned_paras = [clean_english_ocr(p) for p in paras]
            result = "\n\n".join(p for p in cleaned_paras if p)
        else:
            result = clean_english_ocr(result)
    return result.strip()


def _extract_outline_items(reader: PdfReader, outline: Any) -> List[Tuple[str, int]]:
    """Flatten and resolve pypdf outline / bookmarks hierarchy into (title, page_number)."""
    items = []
    if not outline:
        return items

    for item in outline:
        if isinstance(item, list):
            items.extend(_extract_outline_items(reader, item))
        else:
            try:
                title = str(getattr(item, 'title', '')).strip()
                if title:
                    pno = reader.get_destination_page_number(item)
                    if pno is not None:
                        items.append((title, pno + 1))
            except Exception:
                pass
    return items


def extract_pdf_data(pdf_path: Path) -> BookData:
    """Extract chapters, metadata, and clean text from PDF using pypdf."""
    reader = PdfReader(str(pdf_path))
    total_pages = len(reader.pages)

    meta = reader.metadata or {}
    title = meta.get("/Title") or meta.get("title") or pdf_path.stem.replace("_", " ").replace("-", " ").title()
    author = meta.get("/Author") or meta.get("author") or "Unknown Author"

    raw_page_texts: List[str] = []
    for page in reader.pages:
        try:
            raw_text = page.extract_text() or ""
            if raw_text and not re.search(r'[\u10A0-\u10FF]', raw_text):
                if _page_uses_acadnusx_font(page) or looks_like_acadnusx(raw_text):
                    raw_text = decode_acadnusx(raw_text)
            raw_page_texts.append(raw_text)
        except Exception:
            raw_page_texts.append("")

    # Detect low-text-density / scanned pages before cleanup alters emptiness
    scan_diag = detect_scanned_pdf_pages(raw_page_texts)

    # Remove repeated running headers/footers & isolated page numbers across pages BEFORE line reflow
    stripped_pages = strip_running_headers_footers(raw_page_texts)
    page_texts: List[str] = [clean_page_text(p) for p in stripped_pages]

    # Auto-detect language from extracted PDF text distributed across non-empty pages
    non_empty_pages = [p for p in page_texts if p and p.strip()]
    if len(non_empty_pages) > 40:
        step = (len(non_empty_pages) - 1) / 39.0
        sampled_pages = [non_empty_pages[round(i * step)] for i in range(40)]
    else:
        sampled_pages = non_empty_pages
    sample_text = " ".join(p[:400] for p in sampled_pages)
    ka_chars = len(re.findall(r'[\u10A0-\u10FF\u1C90-\u1CBF]', sample_text))
    en_chars = len(re.findall(r'[A-Za-z]', sample_text))
    is_ka = ka_chars > en_chars and ka_chars >= 10
    book_lang = "ka" if is_ka else "en"
    if is_ka and (not author or author == "Unknown Author"):
        author = "ქართული გამოცემა"

    chapters: List[Chapter] = []

    # 1. Try Document Bookmarks / Outline
    try:
        raw_outline = reader.outline
        flat_outline = _extract_outline_items(reader, raw_outline)

        # Deduplicate same-page outline entries (e.g. "Part I" + "Chapter 1" on page 1)
        # so no page is ever extracted twice into separate chapters.
        by_page: Dict[int, str] = {}
        for o_title, o_page in flat_outline:
            if 1 <= o_page <= total_pages and o_title:
                if o_page not in by_page:
                    by_page[o_page] = o_title
                else:
                    existing_title = by_page[o_page]
                    if re.match(r'^(?:part|book|volume|ნაწილი|ტომი)\b', existing_title, re.IGNORECASE) and o_title != existing_title:
                        by_page[o_page] = f"{existing_title} — {o_title}"
                    else:
                        by_page[o_page] = o_title

        valid_outline = sorted(((t, p) for p, t in by_page.items()), key=lambda x: x[1])

        if valid_outline:
            for i, (chap_title, start_page) in enumerate(valid_outline):
                end_page = valid_outline[i + 1][1] - 1 if i + 1 < len(valid_outline) else total_pages
                if end_page < start_page:
                    end_page = start_page

                chap_texts = []
                for pno in range(start_page - 1, min(end_page, total_pages)):
                    if pno < len(page_texts) and page_texts[pno]:
                        chap_texts.append(page_texts[pno])

                full_chap_text = reflow_narrative_paragraphs("\n\n".join(chap_texts)).strip()
                words = len(full_chap_text.split())
                est_duration = (words / 150.0) * 60.0

                chapters.append(Chapter(
                    id=i + 1,
                    title=chap_title,
                    start_page=start_page,
                    end_page=end_page,
                    text=full_chap_text,
                    text_ka=full_chap_text if is_ka else None,
                    word_count=words,
                    estimated_duration_sec=round(est_duration, 1),
                    status="idle"
                ))
    except Exception as e:
        print(f"Error parsing PDF outline: {e}")

    # 2. If no valid chapters from outline, use regex pattern matching across page text
    if not chapters or all(c.word_count == 0 for c in chapters):
        chapters = []
        found_headings = []

        for pno, p_text in enumerate(page_texts):
            lines = p_text.splitlines()
            for line in lines[:8]:
                s = line.strip()
                if not s or len(s) > 120 or TOC_DOTTED_LINE_RE.search(s):
                    continue
                for pat in CHAPTER_PATTERNS:
                    m = pat.match(s)
                    if m:
                        found_headings.append((s, pno + 1))
                        break
                if found_headings and found_headings[-1][1] == pno + 1:
                    break

        if found_headings:
            for i, (chap_title, start_page) in enumerate(found_headings):
                end_page = found_headings[i + 1][1] - 1 if i + 1 < len(found_headings) else total_pages
                if end_page < start_page:
                    end_page = start_page

                chap_texts = []
                for pno in range(start_page - 1, min(end_page, total_pages)):
                    if pno < len(page_texts) and page_texts[pno]:
                        chap_texts.append(page_texts[pno])

                full_chap_text = reflow_narrative_paragraphs("\n\n".join(chap_texts)).strip()
                words = len(full_chap_text.split())
                est_duration = (words / 150.0) * 60.0

                chapters.append(Chapter(
                    id=i + 1,
                    title=chap_title,
                    start_page=start_page,
                    end_page=end_page,
                    text=full_chap_text,
                    text_ka=full_chap_text if is_ka else None,
                    word_count=words,
                    estimated_duration_sec=round(est_duration, 1),
                    status="idle"
                ))

    # 3. Fallback or subdivide large single chapters (max 2,000 words per chapter)
    if not chapters:
        chunk_size = 5 if total_pages > 10 else 2
        chap_id = 1
        for start_p in range(1, total_pages + 1, chunk_size):
            end_p = min(start_p + chunk_size - 1, total_pages)
            chap_texts = []
            for pno in range(start_p - 1, end_p):
                if pno < len(page_texts) and page_texts[pno]:
                    chap_texts.append(page_texts[pno])

            full_chap_text = reflow_narrative_paragraphs("\n\n".join(chap_texts)).strip()
            words = len(full_chap_text.split())
            est_duration = (words / 150.0) * 60.0

            title_label = f"თავი {chap_id} (გვერდები {start_p}-{end_p})" if is_ka else (f"Section {chap_id} (Pages {start_p}-{end_p})" if start_p != end_p else f"Section {chap_id} (Page {start_p})")
            chapters.append(Chapter(
                id=chap_id,
                title=title_label,
                start_page=start_p,
                end_page=end_p,
                text=full_chap_text,
                text_ka=full_chap_text if is_ka else None,
                word_count=words,
                estimated_duration_sec=round(est_duration, 1),
                status="idle"
            ))
            chap_id += 1
    else:
        # Subdivide oversized chapters (>2,500 words) cleanly on paragraph/sentence boundaries
        refined: List[Chapter] = []
        new_id = 1
        for c in chapters:
            words = c.text.split()
            if len(words) > 2500:
                clean_parts = _split_text_cleanly(c.text, target_words=1800)
                for part_no, chunk_text in enumerate(clean_parts, start=1):
                    w_count = len(chunk_text.split())
                    dur = (w_count / 150.0) * 60.0
                    part_title = f"{c.title} - ნაწილი {part_no}" if is_ka else f"{c.title} - Part {part_no}"
                    refined.append(Chapter(
                        id=new_id,
                        title=part_title,
                        start_page=c.start_page,
                        end_page=c.end_page,
                        text=chunk_text,
                        text_ka=chunk_text if is_ka else None,
                        word_count=w_count,
                        estimated_duration_sec=round(dur, 1),
                        status="idle"
                    ))
                    new_id += 1
            else:
                c.id = new_id
                refined.append(c)
                new_id += 1
        chapters = refined

    total_words = sum(c.word_count for c in chapters)
    est_total_duration = sum(c.estimated_duration_sec for c in chapters)
    book_id = str(uuid.uuid4())[:8]

    book = BookData(
        id=book_id,
        filename=pdf_path.name,
        title=str(title),
        author=str(author),
        language=book_lang,
        total_pages=total_pages,
        total_words=total_words,
        estimated_total_duration_sec=round(est_total_duration, 1),
        chapters=chapters
    )
    # Attach scanned-PDF page detection metadata without altering BookData Pydantic schema
    try:
        object.__setattr__(book, "scanned_page_indices", list(scan_diag["scanned_page_indices"]))
        object.__setattr__(book, "needs_ocr_pages", list(scan_diag["needs_ocr_pages"]))
    except Exception:
        pass
    return book
