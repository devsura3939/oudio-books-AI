import asyncio
import json
import os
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
            k, v = next(iter(_BOOK_LOCKS.items()))
            if not v.locked():
                _BOOK_LOCKS.pop(k, None)
            else:
                break
    else:
        _BOOK_LOCKS.move_to_end(book_id)
    return lock

def save_book_session(book: BookData) -> bool:
    """Save book session in memory and to disk (atomic tmp+rename)."""
    _BOOKS_CACHE[book.id] = book
    _BOOKS_CACHE.move_to_end(book.id)
    while len(_BOOKS_CACHE) > _BOOKS_CACHE_MAX:
        _BOOKS_CACHE.popitem(last=False)
    book_file = UPLOAD_DIR / f"{book.id}_meta.json"
    tmp_file = book_file.with_suffix(".json.tmp")
    with open(tmp_file, "w", encoding="utf-8") as f:
        f.write(book.model_dump_json(indent=2))
    # Atomic on POSIX and Windows: a crash mid-write cannot corrupt the meta.
    os.replace(tmp_file, book_file)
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
    """Retrieve book session by ID."""
    if book_id in _BOOKS_CACHE:
        _BOOKS_CACHE.move_to_end(book_id)
        return _BOOKS_CACHE[book_id]
    
    book_file = UPLOAD_DIR / f"{book_id}_meta.json"
    if book_file.exists():
        try:
            with open(book_file, "r", encoding="utf-8") as f:
                data = json.load(f)
                book = BookData(**data)
                # Cold load from disk = fresh process (or cache eviction).
                if recover_stale_chapters(book):
                    save_book_session(book)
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
    """Create a ZIP archive containing all completed chapter MP3s for a book."""
    book_dir = AUDIO_DIR / book.id
    if not book_dir.exists():
        return None
    
    zip_path = AUDIO_DIR / f"{book.id}_{sanitize_filename(book.title)}_Audiobook.zip"
    
    # Check if there are completed mp3s
    mp3_files = list(book_dir.glob("*.mp3"))
    if not mp3_files:
        return None
        
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for mp3_file in sorted(mp3_files):
            zf.write(mp3_file, arcname=mp3_file.name)
            
    return zip_path

def sanitize_filename(name: str) -> str:
    """Sanitize string for safe filenames."""
    import re
    return re.sub(r'[\/\\:\*\?\"<>\|]+', '_', name).strip()
