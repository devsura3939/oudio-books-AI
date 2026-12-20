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

PAGE_NUMBER_PATTERN = re.compile(r'^\s*(?:page\s+)?(?:\d+|[ivxlcdm]+)(?:\s+of\s+\d+)?\s*$', re.IGNORECASE)
HYPHENATED_LINE_BREAK = re.compile(r'(\b\w+)-\s*\r?\n\s*(\w+\b)')
TOC_DOTTED_LINE_RE = re.compile(r'\.{3,}\s*\d+\s*$|…\s*\d+\s*$')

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


def strip_running_headers_footers(page_texts: List[str]) -> List[str]:
    """
    Remove repeated running headers/footers (book title, author name, section header)
    that appear verbatim in the top 2 or bottom 2 lines across >= 3 pages (and >= 25% of pages).
    Prevents repeated page headers from interrupting spoken audiobook narration mid-sentence.
    """
    non_empty = [p for p in page_texts if p and p.strip()]
    if len(non_empty) < 4:
        return page_texts

    def _norm_edge(s: str) -> str:
        # Normalize varying page numbers so "The Servant as Leader Page 2..28" collapses to one running footer key
        t_norm = re.sub(r'\s+', ' ', s).strip().lower()
        t_norm = re.sub(r'\b\d+\b', '#', t_norm)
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
        return page_texts

    cleaned_pages: List[str] = []
    for p in page_texts:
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

def clean_page_text(text: str) -> str:
    """Clean common PDF extraction artifacts from a single page's text using language-aware linguistics."""
    if not text:
        return ""
    
    ka_count = len(re.findall(r'[\u10A0-\u10FF\u1C90-\u1CBF]', text))
    en_count = len(re.findall(r'[A-Za-z]', text))
    is_ka_page = ka_count > en_count and ka_count >= 5

    from app.english_linguistics import clean_english_ocr, reconstruct_spaced_headings
    if not is_ka_page:
        text = reconstruct_spaced_headings(text)
    _COMPOUND_HYPHEN_PREFIXES = {
        "self", "well", "cross", "state", "half", "co", "pre", "post", "non", "multi",
        "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety",
        "servant", "high", "low", "long", "short", "ever", "here", "day", "face",
        "people", "decision", "goal", "institution", "value", "from", "to", "as",
    }
    _COMPOUND_HYPHEN_SUFFIXES = {
        "year", "old", "known", "conscious", "made", "like", "leader", "leaders",
        "leadership", "first", "building", "user", "now", "day", "face", "time",
        "term", "level", "rate", "scale", "wide", "based", "driven", "oriented",
    }
    def _rejoin_pdf_hyphen(m):
        left, right = m.group(1), m.group(2)
        if not is_ka_page and (left.lower() in _COMPOUND_HYPHEN_PREFIXES or right.lower() in _COMPOUND_HYPHEN_SUFFIXES):
            return f"{left}-{right}"
        return f"{left}{right}"
    text = HYPHENATED_LINE_BREAK.sub(_rejoin_pdf_hyphen, text)
    lines = text.splitlines()
    cleaned_lines = []
    
    for line in lines:
        stripped = line.strip()
        if not stripped:
            cleaned_lines.append("")
            continue
        
        if PAGE_NUMBER_PATTERN.match(stripped):
            continue
            
        cleaned_line = re.sub(r'[ \t]+', ' ', stripped)
        cleaned_lines.append(cleaned_line)
    
    result = "\n".join(cleaned_lines)
    result = re.sub(r'\n{3,}', '\n\n', result)
    if is_ka_page:
        from app.transcription_engine import clean_georgian_ocr_and_transcript
        result = clean_georgian_ocr_and_transcript(result)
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
    
    page_texts: List[str] = []
    for page in reader.pages:
        try:
            raw_text = page.extract_text() or ""
            if raw_text and not re.search(r'[\u10A0-\u10FF]', raw_text):
                if _page_uses_acadnusx_font(page) or looks_like_acadnusx(raw_text):
                    raw_text = decode_acadnusx(raw_text)
            page_texts.append(clean_page_text(raw_text))
        except Exception:
            page_texts.append("")

    # Remove repeated running headers/footers across pages before chapter assembly
    page_texts = strip_running_headers_footers(page_texts)
            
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
    
    return BookData(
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
