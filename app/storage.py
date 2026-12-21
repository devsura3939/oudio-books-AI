import asyncio
import json
import os
import threading
import time
import zipfile
import shutil
from collections import OrderedDict
from typing import Dict, Optional, List
from pathlib import Path
import mutagen
from mutagen.id3 import ID3, TIT2, TPE1, TALB, TRCK, TCON

from app.config import AUDIO_DIR, UPLOAD_DIR
from app.models import BookData, Chapter

# Bounded LRU in-memory store of book sessions (backed by json in data dir)
# Prevents unbounded per-worker RAM growth when many users upload large books.
_BOOKS_CACHE_MAX = max(16, int(os.environ.get("ENGBOT_BOOKS_CACHE_MAX", "64")))
_BOOKS_CACHE: "OrderedDict[str, BookData]" = OrderedDict()
_CACHE_LOCK = threading.Lock()
_FILE_WRITE_LOCK = threading.RLock()


_INVALID_SEGMENT_CHARS = set('/\\:*?"<>|')
_WINDOWS_RESERVED_NAMES = frozenset({
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
})


def is_safe_storage_segment(value: str, max_len: int = 128) -> bool:
    """Strictly validate a single path segment (book_id or filename) against traversal, NUL, and control chars."""
    if not isinstance(value, str) or not value or len(value) > max_len:
        return False
    if value in (".", "..") or ".." in value:
        return False
    if value.strip() != value:
        return False
    for ch in value:
        if ord(ch) < 32 or ch in _INVALID_SEGMENT_CHARS:
            return False
    return True


def _safe_book_meta_path(book_id: str) -> Optional[Path]:
    if not is_safe_storage_segment(book_id, max_len=128):
        return None
    try:
        upload_root = UPLOAD_DIR.resolve()
        candidate = (upload_root / f"{book_id}_meta.json").resolve()
        if candidate.parent != upload_root or not candidate.is_relative_to(upload_root):
            return None
        return candidate
    except (OSError, ValueError):
        return None


def safe_book_audio_dir(book_id: str) -> Optional[Path]:
    """Resolve and validate the per-book audio directory strictly 1 level beneath AUDIO_DIR."""
    if not is_safe_storage_segment(book_id, max_len=128):
        return None
    try:
        audio_root = AUDIO_DIR.resolve()
        book_dir = (audio_root / book_id).resolve()
        if book_dir.parent != audio_root or not book_dir.is_relative_to(audio_root):
            return None
        return book_dir
    except (OSError, ValueError):
        return None

# Per-book write locks: serialize read-modify-write cycles so concurrent
# requests (e.g. generate + chapter update) cannot drop each other's updates.
_BOOK_LOCKS: "OrderedDict[str, asyncio.Lock]" = OrderedDict()
_BOOK_LOCKS_MAX = 256

def book_lock(book_id: str) -> asyncio.Lock:
    """Return the write lock for a book session."""
    lock = _BOOK_LOCKS.get(book_id)
    if lock is None:
        lock = asyncio.Lock()
        _BOOK_LOCKS[book_id] = lock
        while len(_BOOK_LOCKS) > _BOOK_LOCKS_MAX:
            evict_key = next(
                (k for k, v in _BOOK_LOCKS.items() if k != book_id and not v.locked()),
                None,
            )
            if evict_key is None:
                break
            _BOOK_LOCKS.pop(evict_key, None)
    else:
        _BOOK_LOCKS.move_to_end(book_id)
    return lock

def save_book_session(book: BookData) -> bool:
    """Save book session in memory and to disk (race-free atomic tmp+rename)."""
    book_file = _safe_book_meta_path(book.id)
    if book_file is None:
        raise ValueError(f"Invalid book id: {book.id!r}")
    with _CACHE_LOCK:
        _BOOKS_CACHE[book.id] = book
        _BOOKS_CACHE.move_to_end(book.id)
        while len(_BOOKS_CACHE) > _BOOKS_CACHE_MAX:
            _BOOKS_CACHE.popitem(last=False)
    book_file.parent.mkdir(parents=True, exist_ok=True)
    tmp_file = book_file.with_name(f".{book.id}.{os.getpid()}.{threading.get_ident()}.json.tmp")
    try:
        with open(tmp_file, "w", encoding="utf-8") as f:
            f.write(book.model_dump_json(indent=2))
        # Serialize os.replace and retry transient Windows WinError 5 (AV/indexer handle)
        with _FILE_WRITE_LOCK:
            for attempt in range(8):
                try:
                    os.replace(tmp_file, book_file)
                    break
                except PermissionError:
                    if attempt == 7:
                        raise
                    time.sleep(0.01 * (attempt + 1))
    except Exception:
        try:
            tmp_file.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return True


def recover_stale_chapters(book: BookData) -> bool:
    """Reset chapters stuck in 'processing' (e.g. after a process restart) to
    'error' so they can be retried. Returns True if anything changed."""
    changed = False
    for c in book.chapters:
        if c.status == "processing":
            c.status = "error"
            c.error = "interrupted: server restarted during synthesis"
            changed = True
    return changed

def get_book_session(book_id: str) -> Optional[BookData]:
    """Retrieve book session by ID with strict path-traversal protection."""
    book_file = _safe_book_meta_path(book_id)
    if book_file is None:
        return None
    with _CACHE_LOCK:
        if book_id in _BOOKS_CACHE:
            _BOOKS_CACHE.move_to_end(book_id)
            return _BOOKS_CACHE[book_id]

    if book_file.exists():
        try:
            with _FILE_WRITE_LOCK:
                with open(book_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
            book = BookData(**data)
            # Cold load from disk = fresh process (or cache eviction).
            if recover_stale_chapters(book):
                save_book_session(book)
            with _CACHE_LOCK:
                _BOOKS_CACHE[book_id] = book
                _BOOKS_CACHE.move_to_end(book_id)
                while len(_BOOKS_CACHE) > _BOOKS_CACHE_MAX:
                    _BOOKS_CACHE.popitem(last=False)
            return book
        except Exception as e:
            print(f"Error loading book session {book_id}: {e}")
    return None

def tag_mp3_metadata(mp3_path: Path, title: str, author: str, album: str, track_no: int, total_tracks: int):
    """Embed ID3 metadata tags into MP3."""
    try:
        audio = ID3(str(mp3_path))
    except Exception:
        audio = ID3()
    
    audio.add(TIT2(encoding=3, text=title))
    audio.add(TPE1(encoding=3, text=author))
    audio.add(TALB(encoding=3, text=album))
    audio.add(TRCK(encoding=3, text=f"{track_no}/{total_tracks}"))
    audio.add(TCON(encoding=3, text="Audiobook"))
    audio.save(str(mp3_path))

def create_book_zip_package(book: BookData) -> Optional[Path]:
    """Create a ZIP archive atomically containing all completed chapter MP3s for a book."""
    book_dir = safe_book_audio_dir(book.id)
    if book_dir is None or not book_dir.exists() or not book_dir.is_dir():
        return None

    audio_root = AUDIO_DIR.resolve()
    zip_path = (audio_root / f"{book.id}_{sanitize_filename(book.title)}_Audiobook.zip").resolve()
    if zip_path.parent != audio_root or not zip_path.is_relative_to(audio_root):
        return None

    # Check if there are completed mp3s
    mp3_files = [p for p in sorted(book_dir.glob("*.mp3")) if p.is_file() and p.resolve().parent == book_dir]
    if not mp3_files:
        return None

    tmp_zip = zip_path.with_name(f".{book.id}.{os.getpid()}.{threading.get_ident()}.zip.tmp")
    try:
        with zipfile.ZipFile(tmp_zip, "w", zipfile.ZIP_DEFLATED) as zf:
            for mp3_file in mp3_files:
                zf.write(mp3_file, arcname=mp3_file.name)
        with _FILE_WRITE_LOCK:
            for attempt in range(8):
                try:
                    os.replace(tmp_zip, zip_path)
                    break
                except PermissionError:
                    if attempt == 7:
                        raise
                    time.sleep(0.01 * (attempt + 1))
    except Exception:
        try:
            tmp_zip.unlink(missing_ok=True)
        except OSError:
            pass
        raise

    return zip_path

def sanitize_filename(name: str) -> str:
    """Sanitize string for safe cross-platform filenames."""
    import re
    cleaned = re.sub(r'[\x00-\x1f\/\\:\*\?\"<>\|]+', '_', str(name or ''))
    cleaned = re.sub(r'\.{2,}', '.', cleaned).strip(' .')
    cleaned = cleaned[:120].strip(' .')
    if not cleaned or cleaned.upper().split('.')[0] in _WINDOWS_RESERVED_NAMES:
        return f"book_{cleaned}" if cleaned else "book"
    return cleaned
