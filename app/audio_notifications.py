"""Opt-in Web Push updates for one admin audiobook transfer at a time."""
import asyncio
import base64
import json
import logging
import os
import re
import tempfile
import time

import requests
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi import HTTPException
from pydantic import BaseModel, Field
from py_vapid import Vapid
from pywebpush import WebPushException, webpush

from . import audio_jobs as jobs

log = logging.getLogger(__name__)
# Never allow a registration to turn this worker into an arbitrary outbound client.
PROVIDERS = re.compile(
    r"https://(?:fcm\.googleapis\.com|(?:updates\.)?push\.services\.mozilla\.com|"
    r"web\.push\.apple\.com|[a-z0-9-]+\.notify\.windows\.com)/[a-zA-Z0-9_./~:%?&=+-]+"
)


class PushKeys(BaseModel):
    p256dh: str = Field(pattern=r"^[a-zA-Z0-9_-]{87}={0,1}$")
    auth: str = Field(pattern=r"^[a-zA-Z0-9_-]{22}={0,2}$")


class Subscription(BaseModel):
    endpoint: str = Field(max_length=2048)
    keys: PushKeys


class Registration(jobs.Ticket):
    notice: str = Field(pattern=r"^[a-f0-9]{32}$")
    subscription: Subscription | None = None


def identity():
    path = jobs.DB.parent / "audio-push.pem"
    if not path.exists():
        # Serialize first use across the API processes. Atomic publication also
        # works on filesystems without support for hard links.
        with jobs.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            if not path.exists():
                key = Vapid()
                key.generate_keys()
                with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
                    tmp.write(key.private_pem())
                try:
                    os.replace(tmp.name, path)
                finally:
                    if os.path.exists(tmp.name):
                        os.unlink(tmp.name)
    return Vapid.from_pem(path.read_bytes())


def public_key():
    raw = identity().public_key.public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    return {"key": base64.urlsafe_b64encode(raw).decode().rstrip("=")}


def register(raw, uid):
    reg = jobs.parse(Registration, raw)
    subscription = reg.subscription
    if subscription and not PROVIDERS.fullmatch(subscription.endpoint):
        raise HTTPException(422, "Unsupported push provider.")
    with jobs.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT id FROM jobs WHERE id=? AND owner=? AND expires>?",
                         (reg.key, uid, time.time())).fetchone()
        if not row:
            raise HTTPException(404, "Recording no longer available.")
        db.execute("""INSERT INTO audio_controls(job,subscription,notice,next_push)
            VALUES(?,?,?,?) ON CONFLICT(job) DO UPDATE SET subscription=excluded.subscription,
            notice=excluded.notice,next_push=excluded.next_push,last_generated=-1,reminders=0""",
            (reg.key, subscription.model_dump_json() if subscription else None, reg.notice, time.time()+30))
    return {"enabled": bool(subscription)}


def due():
    now = time.time()
    with jobs.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("""SELECT job,notice,subscription,last_generated,revision,reminders FROM audio_controls
            JOIN jobs ON id=job WHERE subscription IS NOT NULL AND paused=0 AND next_push<=?
            AND expires>? ORDER BY next_push LIMIT 1""", (now, now)).fetchone()
        if row:
            db.execute("UPDATE audio_controls SET next_push=? WHERE job=?", (now+45, row["job"]))
        return row


class PushSession(requests.Session):
    def post(self, url, **kwargs):
        if not PROVIDERS.fullmatch(url):
            raise ValueError("Unsupported push service")
        kwargs["allow_redirects"] = False
        return super().post(url, **kwargs)


def deliver(row):
    stats = jobs.progress(row["job"])
    # Once synthesis finishes, a suspended device may still need time to
    # save parts. Give it three more chances to wake unless it discarded
    # the job, then stop. Never send a ready alert from the server.
    complete = stats["generated"] == stats["total"]
    delays = (120, 300, 900)
    if not complete and stats["generated"] == row["last_generated"] and not stats["failed"]:
        return
    # The browser already knows the book and its scoped transfer ticket.
    # Neither is sent to the push provider.
    payload = dict(sonaraProgress=row["notice"], revision=row["revision"], progress=stats)
    expired = False
    try:
        with PushSession() as session:
            webpush(subscription_info=json.loads(row["subscription"]), data=json.dumps(payload),
                    requests_session=session, vapid_private_key=identity(),
                    vapid_claims={"sub": "https://92.5.71.162.sslip.io"},
                    headers={"Topic": row["notice"], "Urgency": "normal"}, ttl=90, timeout=10)
    except WebPushException as exc:
        if getattr(exc.response, "status_code", None) not in (404, 410):
            raise
        expired = True
    reminders = row["reminders"]
    stop = expired or stats["failed"] or (complete and reminders >= len(delays))
    delay = delays[reminders] if complete and not stop else 45
    with jobs.connection() as db:
        db.execute("""UPDATE audio_controls SET last_generated=?, next_push=?, reminders=?,
            subscription=CASE WHEN ? THEN NULL ELSE subscription END
            WHERE job=? AND revision=? AND notice=? AND subscription=?""",
            (stats["generated"], time.time()+delay, reminders+int(complete), stop,
             row["job"], row["revision"], row["notice"], row["subscription"]))


async def work():
    while True:
        try:
            row = await asyncio.to_thread(due)
            if row:
                await asyncio.to_thread(deliver, row)
                continue
        except Exception as exc:
            # Provider exceptions may contain a private subscription endpoint.
            log.warning("Audio notification delivery deferred (%s)", type(exc).__name__)
        await asyncio.sleep(5)
