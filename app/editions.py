"""Private staging and atomic distribution of sanitized, single-language editions."""
import asyncio
import hashlib
import io
import json
import posixpath
import sqlite3
import time
import zipfile
import xml.etree.ElementTree as ET
from contextlib import contextmanager
from html.parser import HTMLParser
from urllib.parse import unquote, urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from typing import Literal

from .config import DATA_DIR

DB = DATA_DIR / "editions.sqlite3"
ADMIN = "ananiadevsurashvili@gmail.com"
MAX_EDITION = 20 * 1024 * 1024


class Chapter(BaseModel):
    title: str = Field(max_length=1000)
    text: str = Field(min_length=1, max_length=8_000_000)


class Edition(BaseModel):
    source: str = Field(min_length=1, max_length=512)
    title: str = Field(min_length=1, max_length=512)
    author: str = Field(default="", max_length=512)
    language: str = Field(pattern=r"^[a-z]{2,3}(-[a-z0-9]{2,8})?$")
    chapters: list[Chapter] = Field(min_length=1, max_length=10000)


class Batch(BaseModel):
    ids: list[str] = Field(min_length=1, max_length=200)


class Choice(BaseModel):
    state: Literal["active", "archived", "removed"]


@contextmanager
def database():
    db = sqlite3.connect(DB, timeout=15)
    try:
        db.row_factory = sqlite3.Row
        db.executescript("""
        CREATE TABLE IF NOT EXISTS snapshots(
            version TEXT PRIMARY KEY, edition TEXT NOT NULL, owner TEXT NOT NULL,
            source TEXT NOT NULL, created INTEGER NOT NULL, title TEXT NOT NULL,
            author TEXT NOT NULL, language TEXT NOT NULL, count INTEGER NOT NULL,
            content TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS published(
            id TEXT PRIMARY KEY, version TEXT UNIQUE NOT NULL, released INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS choices(
            reader TEXT NOT NULL, edition TEXT NOT NULL, state TEXT NOT NULL,
            PRIMARY KEY(reader,edition));
        """)
        with db:
            yield db
    finally:
        db.close()


def stage(owner, book):
    # Never serialize the source book, signed URLs, AI state, notes or user metadata.
    chapters = [{"title": c.title.strip(), "text": c.text.strip()} for c in book.chapters]
    if not book.title.strip() or not book.source.strip() or any(not c["text"] for c in chapters):
        raise HTTPException(422, "Title, edition ID and every chapter need text.")
    data = json.dumps(chapters, ensure_ascii=False)
    key = hashlib.sha256(json.dumps([owner, book.source]).encode()).hexdigest()
    version = hashlib.sha256(json.dumps([key, book.title, book.author, book.language, data],
                                        ensure_ascii=False).encode()).hexdigest()
    now = int(time.time())
    with database() as db:
        db.execute("DELETE FROM snapshots WHERE created < ? AND version NOT IN (SELECT version FROM published)",
                   (now - 86400,))
        db.execute("""INSERT INTO snapshots VALUES(?,?,?,?,?,?,?,?,?,?)
                    ON CONFLICT(version) DO UPDATE SET created=excluded.created""",
                   (version, key, owner, book.source, now, book.title.strip(), book.author.strip(),
                    book.language, len(chapters), data))
    return {"version": version, "id": key}


def release(owner, ids, withdraw=False):
    ids = list(dict.fromkeys(ids))
    if any(len(key) != 64 for key in ids):
        raise HTTPException(422, "Invalid selection.")
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        marks = ",".join("?" for _ in ids)
        lookup = ("published p JOIN snapshots s ON p.version=s.version WHERE p.id"
                  if withdraw else "snapshots s WHERE s.version")
        rows = db.execute(f"SELECT s.edition, s.version FROM {lookup} IN ({marks}) AND s.owner=?",
                          [*ids, owner]).fetchall()
        if len({r["edition"] for r in rows}) != len(ids):
            raise HTTPException(409, "Selection changed or expired. Refresh and select again.")
        if withdraw:
            db.executemany("DELETE FROM published WHERE id=?", [(key,) for key in ids])
        else:
            db.executemany("INSERT OR REPLACE INTO published VALUES(?,?,?)",
                           [(r["edition"], r["version"], time.time_ns()) for r in rows])
    return {"count": len(ids)}


def listing(uid, manage=False):
    extra = ",s.source" if manage else ""
    condition = "s.owner=?" if manage else "COALESCE(c.state,'active') != 'removed'"
    with database() as db:
        rows = db.execute(f"""SELECT p.id,s.title,s.author,s.language,s.count,p.released,
               COALESCE(c.state,'active') state {extra}
               FROM published p JOIN snapshots s ON s.version=p.version
               LEFT JOIN choices c ON c.edition=p.id AND c.reader=?
               WHERE {condition} ORDER BY p.released DESC""", (uid, uid) if manage else (uid,))
        return [dict(row) for row in rows]


def read_edition(uid, key):
    with database() as db:
        row = db.execute("""SELECT p.id,s.title,s.author,s.language,s.content FROM published p
            JOIN snapshots s ON s.version=p.version
            LEFT JOIN choices c ON c.edition=p.id AND c.reader=?
            WHERE p.id=? AND COALESCE(c.state,'active') != 'removed'""", (uid, key)).fetchone()
        if row is None:
            raise HTTPException(404, "This edition is no longer available.")
        result = dict(row)
        result["chapters"] = json.loads(result.pop("content"))
        return result


def set_choice(uid, key, state):
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        if not db.execute("SELECT 1 FROM published WHERE id=?", (key,)).fetchone():
            raise HTTPException(404, "This edition is no longer available.")
        db.execute("INSERT OR REPLACE INTO choices VALUES(?,?,?)", (uid, key, state))
    return {"state": state}


class ChapterText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.skip = 0
        self.language = ""
        self.parts = []
        self.heading = []
        self.in_heading = False

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "head", "nav"):
            self.skip += 1
        if tag in ("html", "body"):
            attrs = dict(attrs)
            self.language = attrs.get("xml:lang") or attrs.get("lang") or self.language
        if self.skip:
            return
        if tag in ("h1", "h2", "h3") and not self.heading:
            self.in_heading = True
        if tag in ("br", "p", "li", "div", "h1", "h2", "h3"):
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "head", "nav"):
            self.skip = max(0, self.skip - 1)
        if tag in ("h1", "h2", "h3"):
            self.in_heading = False
        if tag in ("p", "li", "div", "h1", "h2", "h3"):
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)
            if self.in_heading:
                self.heading.append(data)


def parse_epub(raw):
    """Read text in EPUB spine order without extracting ZIP paths or fetching linked assets."""
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            remaining = 48 * 1024 * 1024
            if len(z.infolist()) > 12000:
                raise ValueError()

            def read(name):
                nonlocal remaining
                info = z.getinfo(name)
                if info.file_size > min(remaining, 8 * 1024 * 1024) or info.flag_bits & 1:
                    raise ValueError()
                remaining -= info.file_size
                return z.read(info).decode("utf-8-sig")

            def xml(name):
                text = read(name)
                if "<!ENTITY" in text:
                    raise ValueError()
                return ET.fromstring(text)

            container = xml("META-INF/container.xml")
            opf = container.find(".//{*}rootfile").attrib["full-path"]
            package = xml(opf)
            manifest = {item.attrib["id"]: item for item in package.findall(".//{*}manifest/{*}item")}
            chapters = []
            languages = {}
            for ref in package.findall(".//{*}spine/{*}itemref"):
                item = manifest[ref.attrib["idref"]]
                if ref.get("linear") == "no" and "nav" in item.get("properties", "").split():
                    continue
                if item.get("media-type") not in ("application/xhtml+xml", "text/html"):
                    continue
                href = urlsplit(item.attrib["href"])
                if href.scheme or href.netloc:
                    raise ValueError()
                name = posixpath.normpath(posixpath.join(posixpath.dirname(opf), unquote(href.path)))
                parser = ChapterText()
                parser.feed(read(name))
                parser.close()
                text = "\n".join(line.strip() for line in "".join(parser.parts).splitlines() if line.strip())
                if text:
                    if parser.language:
                        languages[parser.language] = languages.get(parser.language, 0) + len(text)
                    chapters.append({"title": "".join(parser.heading).strip()[:500], "text": text})
            if not chapters:
                raise ValueError()
            metadata = {k: (package.findtext(".//{*}metadata/{*}" + k) or "").strip()[:500]
                        for k in ("title", "creator", "language")}
            if not metadata["language"] and languages:
                metadata["language"] = max(languages, key=languages.get)[:32]
            return {**metadata, "chapters": chapters}
    except (ValueError, KeyError, AttributeError, zipfile.BadZipFile, ET.ParseError, RuntimeError, OSError) as exc:
        raise HTTPException(422, "Use a readable, unprotected UTF-8 text EPUB within the size limits.") from exc


async def bounded_body(req, limit):
    buf = bytearray()
    async for block in req.stream():
        if len(buf) + len(block) > limit:
            raise HTTPException(413, "File or edition exceeds the size limit.")
        buf.extend(block)
    return bytes(buf)


def build_router(verify):
    router = APIRouter()

    async def account(req: Request):
        claims = await asyncio.to_thread(verify, req)
        if not claims or not claims.get("sub") or claims.get("is_anonymous") or claims.get("role") != "authenticated":
            raise HTTPException(401, "Sign in again to use the library.")
        return claims

    def admin(claims=Depends(account)):
        if str(claims.get("email") or "").strip().lower() != ADMIN:
            raise HTTPException(403, "Library administrator access required.")
        return claims["sub"]

    @router.get("/api/admin/editions")
    def manage(uid=Depends(admin)):
        return listing(uid, True)

    @router.post("/api/admin/editions/audio")
    async def download_audio(req: Request, uid=Depends(admin)):
        from .offline_audio import render
        return await render(await bounded_body(req, 16384), uid)

    @router.post("/api/admin/editions/audio/jobs")
    async def start_audio_job(req: Request, uid=Depends(admin)):
        from .audio_jobs import enqueue
        return await asyncio.to_thread(enqueue, await bounded_body(req, MAX_EDITION), uid)

    @router.get("/api/admin/editions/audio/push-key")
    async def audio_push_key(uid=Depends(admin)):
        from .audio_notifications import public_key
        return await asyncio.to_thread(public_key)

    @router.post("/api/admin/editions/audio/notifications")
    async def audio_notifications(req: Request, uid=Depends(admin)):
        from .audio_notifications import register
        return await asyncio.to_thread(register, await bounded_body(req, 5000), uid)

    @router.post("/api/admin/editions/audio/transfer")
    async def collect_audio(req: Request):
        # A scoped, expiring ticket is required even for the background worker.
        from .audio_jobs import transfer
        return await transfer(await bounded_body(req, 1024))

    @router.post("/api/admin/editions/epub")
    async def epub(req: Request, uid=Depends(admin)):
        return await asyncio.to_thread(parse_epub, await bounded_body(req, 100 * 1024 * 1024))

    @router.post("/api/admin/editions/stage")
    async def prepare(req: Request, uid=Depends(admin)):
        data = await bounded_body(req, MAX_EDITION)
        try:
            book = await asyncio.to_thread(Edition.model_validate_json, data)
        except ValueError as exc:
            raise HTTPException(422, "Check chapter text, title, and language before publishing.") from exc
        return await asyncio.to_thread(stage, uid, book)

    @router.post("/api/admin/editions/publish")
    def publish(batch: Batch, uid=Depends(admin)):
        return release(uid, batch.ids)

    @router.post("/api/admin/editions/withdraw")
    def withdraw(batch: Batch, uid=Depends(admin)):
        return release(uid, batch.ids, True)

    @router.get("/api/library/editions")
    def library(claims=Depends(account)):
        return listing(claims["sub"])

    @router.get("/api/library/editions/{key}")
    def detail(key: str, claims=Depends(account)):
        return read_edition(claims["sub"], key)

    @router.post("/api/library/editions/{key}")
    def change(key: str, choice: Choice, claims=Depends(account)):
        return set_choice(claims["sub"], key, choice.state)

    return router
