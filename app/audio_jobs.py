"""Durable narration queue. Only a verified admin can create a job.
A random per-transfer capability lets the browser collect just that job after
the page goes to sleep. No login tokens or capabilities in URLs or logs.
"""
import asyncio
import hashlib
import json
import logging
import secrets
import shutil
import sqlite3
import struct
import time
from contextlib import contextmanager
from typing import Literal

from fastapi import HTTPException, Response
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from . import offline_audio
from .config import DATA_DIR

DB = DATA_DIR / "audio-jobs.sqlite3"
RETENTION = 72 * 3600
LEASE = 150
log = logging.getLogger(__name__)
HEADERS = {"Cache-Control": "private, no-store", "X-Accel-Buffering": "no"}


class Ticket(BaseModel):
    ticket: str = Field(pattern=r"^[a-f0-9]{64}$")

    @property
    def key(self):
        return hashlib.sha256(self.ticket.encode()).hexdigest()


class Upload(Ticket):
    owner: str = Field(min_length=1, max_length=128)
    lang: str = Field(pattern=r"^[a-z]{2}$")
    preset: str = Field(max_length=64)
    texts: list[str] = Field(min_length=1, max_length=12000)


class Transfer(Ticket):
    action: Literal["part", "stream", "discard", "status", "pause", "resume"]
    revision: int = Field(default=0, ge=0, le=2147483647)
    offset: int = Field(default=0, ge=0, lt=12000)


@contextmanager
def connection():
    db = sqlite3.connect(DB, timeout=10)
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA foreign_keys=ON")
        with db:
            yield db
    finally:
        db.close()


def initialize():
    with connection() as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.executescript("""
            CREATE TABLE IF NOT EXISTS jobs(
                id TEXT PRIMARY KEY, owner TEXT NOT NULL, digest TEXT NOT NULL,
                lang TEXT NOT NULL, preset TEXT NOT NULL, expires INTEGER NOT NULL,
                total INTEGER NOT NULL, error TEXT);
            CREATE TABLE IF NOT EXISTS audio_controls(
                job TEXT PRIMARY KEY REFERENCES jobs(id) ON DELETE CASCADE,
                revision INTEGER NOT NULL DEFAULT 0, paused REAL NOT NULL DEFAULT 0,
                idle REAL NOT NULL DEFAULT 0, subscription TEXT, notice TEXT,
                next_push REAL NOT NULL DEFAULT 0, last_generated INTEGER NOT NULL DEFAULT -1,
                reminders INTEGER NOT NULL DEFAULT 0);
            CREATE TABLE IF NOT EXISTS parts(
                job TEXT REFERENCES jobs(id) ON DELETE CASCADE,
                n INTEGER, text TEXT, audio BLOB, due REAL NOT NULL DEFAULT 0,
                tries INTEGER NOT NULL DEFAULT 0, lease TEXT, PRIMARY KEY(job,n));
            CREATE INDEX IF NOT EXISTS audio_progress ON parts(job, length(audio), tries);
            CREATE INDEX IF NOT EXISTS claimed_audio ON parts(due) WHERE lease IS NOT NULL;
            CREATE INDEX IF NOT EXISTS pending_audio ON parts(due) WHERE audio IS NULL;
        """)


def parse(model, raw):
    try:
        return model.model_validate_json(raw)
    except ValueError:
        raise HTTPException(422, "Invalid background audio request.") from None


def enqueue(raw, uid):
    upload = parse(Upload, raw)
    if upload.owner != uid:
        raise HTTPException(403, "The active account changed.")
    if any(not t.strip() or len(t) > 1800 for t in upload.texts):
        raise HTTPException(422, "Invalid narration text.")
    offline_audio.resolve_voice(upload.lang, upload.preset)
    digest = hashlib.sha256(upload.model_dump_json().encode()).hexdigest()
    now = int(time.time())
    initialize()
    with connection() as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("DELETE FROM jobs WHERE expires<=?", (now,))
        existing = db.execute("SELECT digest FROM jobs WHERE id=?", (upload.key,)).fetchone()
        if existing:
            if existing["digest"] != digest:
                raise HTTPException(409, "This download already belongs to a different recording.")
            return {"accepted": True}
        if db.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] >= 8:
            raise HTTPException(429, "Server queue full. Waiting for space.")
        if shutil.disk_usage(DB.parent).free < 3 * 1024**3:
            raise HTTPException(507, "Insufficient server storage.")
        db.execute("INSERT INTO jobs VALUES(?,?,?,?,?,?,?,NULL)",
                   (upload.key, uid, digest, upload.lang, upload.preset, now+RETENTION, len(upload.texts)))
        db.executemany("INSERT INTO parts(job,n,text) VALUES(?,?,?)",
                       ((upload.key, i, t) for i, t in enumerate(upload.texts)))
    return {"accepted": True}


def claim():
    now = time.time()
    with connection() as db:
        db.execute("BEGIN IMMEDIATE")
        # A global cap across all API worker processes. Expired claims survive
        # crashes and are automatically reclaimed by the next worker.
        running = db.execute("SELECT count(*) FROM parts WHERE lease IS NOT NULL AND due>?", (now,))
        if running.fetchone()[0] >= 2:
            return None
        row = db.execute("""SELECT job,n,text,tries,owner,lang,preset FROM parts
            JOIN jobs ON jobs.id=parts.job WHERE audio IS NULL AND due<=?
            AND expires>? AND error IS NULL
            AND NOT EXISTS (SELECT 1 FROM audio_controls c WHERE c.job=jobs.id AND c.paused>0)
            ORDER BY expires,n LIMIT 1""", (now, now)).fetchone()
        if row is None:
            return None
        lease = secrets.token_hex(16)
        db.execute("UPDATE parts SET due=?,lease=? WHERE job=? AND n=?",
                   (now+LEASE, lease, row["job"], row["n"]))
        return dict(row, lease=lease)


def finish(item, data=None, reason=None):
    key = item["job"], item["n"], item["lease"]
    with connection() as db:
        if data:
            db.execute("UPDATE parts SET text=NULL,audio=?,lease=NULL WHERE job=? AND n=? AND lease=?",
                       (data, *key))
        else:
            tries = item["tries"]+1
            due = time.time()+min(600, 2**min(tries, 10))
            updated = db.execute("""UPDATE parts SET lease=NULL,tries=?,due=?
                                  WHERE job=? AND n=? AND lease=?""", (tries, due, *key))
            if updated.rowcount and tries >= 12:
                db.execute("UPDATE jobs SET error=? WHERE id=?", (reason or "Narration failed.", item["job"]))


def cleanup():
    with connection() as db:
        db.execute("DELETE FROM jobs WHERE expires<=?", (time.time(),))


async def work():
    next_cleanup = 0
    while True:
        try:
            if time.monotonic() >= next_cleanup:
                await asyncio.to_thread(cleanup)
                next_cleanup = time.monotonic()+300
            item = await asyncio.to_thread(claim)
            if not item:
                await asyncio.sleep(1.5)
                continue
            try:
                if shutil.disk_usage(DB.parent).free < 2 * 1024**3:
                    raise HTTPException(507, "Insufficient server storage.")
                payload = {k: item[k] for k in ("owner", "lang", "preset", "text")}
                result = await offline_audio.render(json.dumps(payload).encode(), item["owner"])
            except HTTPException as exc:
                await asyncio.to_thread(finish, item, None, exc.detail)
            except Exception:
                await asyncio.to_thread(finish, item)
            else:
                await asyncio.to_thread(finish, item, result.body)
        except Exception as exc:
            log.error("Background audio worker will retry (%s)", type(exc).__name__)
            await asyncio.sleep(5)


def read(key, offset):
    with connection() as db:
        row = db.execute("""SELECT total,error,audio,tries FROM jobs JOIN parts ON job=id
            WHERE id=? AND n=? AND expires>?""", (key, offset, time.time())).fetchone()
        if row is None:
            raise HTTPException(404, "Server copy expired. Resume from saved parts.")
        if row["error"] and not row["audio"]:
            raise HTTPException(409, row["error"]+" Resume from saved parts.")
        return row["total"], row["audio"], row["tries"]


def control(req):
    # A delayed pause must not override a newer resume, including after reconnect.
    now = time.time()
    with connection() as db:
        db.execute("BEGIN IMMEDIATE")
        if not db.execute("SELECT 1 FROM jobs WHERE id=? AND expires>?", (req.key, now)).fetchone():
            raise HTTPException(404, "Server copy expired. Resume from saved parts.")
        db.execute("INSERT OR IGNORE INTO audio_controls(job) VALUES(?)", (req.key,))
        row = db.execute("SELECT revision,paused FROM audio_controls WHERE job=?", (req.key,)).fetchone()
        if req.revision <= row["revision"]:
            return {"paused": bool(row["paused"]), "revision": row["revision"]}
        pause = req.action == "pause"
        idle = now-row["paused"] if row["paused"] and not pause else 0
        db.execute("""UPDATE audio_controls SET revision=?, paused=?, idle=idle+?,
            next_push=?, last_generated=-1, reminders=0 WHERE job=?""",
            (req.revision, (row["paused"] or now) if pause else 0, idle, now+30, req.key))
        return {"paused": pause, "revision": req.revision}


def progress(key):
    # The covering index contains only sizes and counters, never MP3 bodies.
    # Count committed outputs, including parts completed out of sequence.
    now = time.time()
    with connection() as db:
        row = db.execute("""SELECT total, expires, error, count(length(audio)) AS generated,
                          (SELECT idle FROM audio_controls c WHERE c.job=jobs.id) AS idle,
                          (SELECT paused FROM audio_controls c WHERE c.job=jobs.id) AS paused,
                          coalesce(sum(length(audio)), 0) AS bytes,
                          sum(CASE WHEN length(audio) IS NULL AND tries>0 THEN 1 ELSE 0 END) AS retrying
                          FROM jobs JOIN parts INDEXED BY audio_progress ON job=id
                          WHERE id=? AND expires>? GROUP BY id""", (key, now)).fetchone()
    if row is None:
        raise HTTPException(404, "Server copy expired. Resume from saved parts.")
    remaining = row["total"] - row["generated"]
    elapsed = max(0, now - (row["expires"] - RETENTION) - (row["idle"] or 0))
    eta = None
    if not remaining:
        eta = 0
    elif row["generated"] >= 2 and elapsed >= 1 and not (row["paused"] or row["error"] or row["retrying"]):
        eta = max(1, round(remaining * elapsed / row["generated"]))
    return {"total": row["total"], "generated": row["generated"], "bytes": row["bytes"],
            "retrying": row["retrying"], "failed": bool(row["error"]), "eta": eta}


def discard(key):
    with connection() as db:
        db.execute("DELETE FROM jobs WHERE id=?", (key,))


async def frames(key, offset, total):
    # Background Fetch receives one stream, with zero-length keepalives and a
    # size for each MP3. A truncated stream never marks missing parts complete.
    for i in range(offset, total):
        while True:
            try:
                _, data, _ = await asyncio.to_thread(read, key, i)
            except HTTPException:
                return
            if data:
                yield struct.pack(">I", len(data))
                yield data
                break
            yield bytes(4)
            await asyncio.sleep(2)


async def transfer(raw):
    req = parse(Transfer, raw)
    if req.action in ("pause", "resume"):
        return JSONResponse(await asyncio.to_thread(control, req), headers=HEADERS)
    if req.action == "status":
        return JSONResponse(await asyncio.to_thread(progress, req.key), headers=HEADERS)
    if req.action == "discard":
        await asyncio.to_thread(discard, req.key)
        return Response(status_code=204, headers=HEADERS)
    for attempt in range(25):
        total, data, tries = await asyncio.to_thread(read, req.key, req.offset)
        if req.action == "stream":
            return StreamingResponse(frames(req.key, req.offset, total),
                                     media_type="application/octet-stream", headers=HEADERS)
        if data:
            return Response(data, media_type="audio/mpeg", headers=HEADERS)
        if attempt < 24:
            await asyncio.sleep(0.75)
    return Response(status_code=202, headers={**HEADERS, "Retry-After": "3" if tries else "1"})
