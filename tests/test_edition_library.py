import io
import zipfile

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import editions


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(editions, "DB", tmp_path / "private.sqlite3")
    app = FastAPI()

    def verified(req):
        user = req.headers.get("Authorization")
        if user not in {"owner", "reader1", "reader2"}:
            return None
        return {"sub": user, "role": "authenticated",
                "email": editions.ADMIN if user == "owner" else "reader@example.org"}

    app.include_router(editions.build_router(verified))
    with TestClient(app) as c:
        yield c


admin = {"Authorization": "owner"}
reader = {"Authorization": "reader1"}
other = {"Authorization": "reader2"}
base = "/api/admin/editions"
shelf = "/api/library/editions"


def draft(client, source, text="ინგლისური", lang="ka"):
    response = client.post(base + "/stage", headers=admin, json={
        "title": "A story", "author": "Writer", "language": lang, "source": source,
        "bookmarks": {"private": True}, "pdf_path": "not published",
        "chapters": [{"text": text, "title": "One", "text_en": "private original",
                      "metadata": {"notes": "secret"}}],
    })
    assert response.status_code == 200
    return response.json()


def test_authentication_and_admin_only(client):
    assert client.get(shelf).status_code == 401
    assert client.get(base, headers={"X-Admin-Email": editions.ADMIN}).status_code == 401
    assert client.get(base, headers=reader).status_code == 403
    for op in ("stage", "publish", "withdraw", "epub"):
        assert client.post(base + "/" + op, headers=other, json={"ids": ["fake"]}).status_code == 403
    assert client.post(base + "/publish", headers=admin, json={"ids": ["x"] * 201}).status_code == 422
    assert client.post(base + "/stage", headers=admin, json={"source":"x"}).status_code == 422


def test_separate_editions_reader_privacy_and_replacement(client):
    original = draft(client, "one", "Hello", "en")
    copy = draft(client, "one_ka", "გამარჯობა")
    url = shelf + "/" + copy["id"]
    assert client.get(url, headers=reader).status_code == 404
    assert client.get(shelf, headers=reader).json() == []
    pending = [original["version"], copy["version"]]
    assert client.post(base + "/publish", json={"ids": pending + ["x"*64]}, headers=admin).status_code == 409
    assert not client.get(shelf, headers=reader).json()
    for _ in range(2):
        assert client.post(base + "/publish", json={"ids": pending}, headers=admin).json() == {"count": 2}
    assert len(client.get(shelf, headers=reader).json()) == 2
    assert all("source" not in row for row in client.get(shelf, headers=reader).json())
    assert client.get(url, headers=reader).json() == {
        "id": copy["id"], "language":"ka", "title":"A story","author":"Writer",
        "chapters":[{"title":"One","text":"გამარჯობა"}],
    }
    for state in ("archived", "active", "removed"):
        assert client.post(url, json={"state":state, "reader":"reader2"}, headers=reader).status_code == 200
        by_id = {row["id"]:row["state"] for row in client.get(shelf, headers=reader).json()}
        assert by_id.get(copy["id"]) == (None if state == "removed" else state)
        assert all(row["state"] == "active" for row in client.get(shelf, headers=other).json())
    assert client.get(url, headers=reader).status_code == 404
    fresh = draft(client, "one_ka", "ახალი")
    assert fresh["id"] == copy["id"]
    assert client.get(url, headers=other).json()["chapters"][0]["text"] == "გამარჯობა"
    assert client.post(base + "/publish", json={"ids":[fresh["version"]]}, headers=admin).status_code == 200
    assert client.get(url, headers=other).json()["chapters"][0]["text"] == "ახალი"
    assert client.get(url, headers=reader).status_code == 404
    assert client.post(base + "/withdraw", json={"ids":[copy["id"]]}, headers=admin).status_code == 200
    assert client.get(url, headers=other).status_code == 404
    assert len(client.get(shelf, headers=other).json()) == 1


def test_publish_and_withdraw_200(client):
    items = [draft(client, str(i), "Книга " + str(i), "ru") for i in range(200)]
    assert client.post(base + "/publish", json={"ids":[x["version"] for x in items]}, headers=admin).json() == {"count":200}
    assert len(client.get(shelf, headers=other).json()) == 200
    assert client.post(base + "/withdraw", json={"ids":[x["id"] for x in items]}, headers=admin).json() == {"count":200}
    assert client.get(shelf, headers=reader).json() == []


def test_epub_spine_metadata_and_text(client):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        archive.writestr("META-INF/container.xml", '<container><rootfiles><rootfile full-path="OEBPS/p.opf"/></rootfiles></container>')
        archive.writestr("OEBPS/p.opf", """<package xmlns="urn:opf" xmlns:dc="urn:dc">
            <metadata><dc:title>წიგნი</dc:title><dc:language>ka</dc:language></metadata>
            <manifest><item id="a" href="a.xhtml" media-type="application/xhtml+xml"/>
            <item id="b" href="folder/b%20b.xhtml" media-type="application/xhtml+xml"/></manifest>
            <spine><itemref idref="b"/><itemref idref="a"/></spine></package>""")
        archive.writestr("OEBPS/a.xhtml", "<p>მეორე</p>")
        archive.writestr("OEBPS/folder/b b.xhtml", "<h1>თავი</h1><script>hidden</script><p>პირველი</p>")
    data = client.post(base + "/epub", content=stream.getvalue(), headers=admin).json()
    assert data["title"] == "წიგნი" and data["language"] == "ka"
    assert [x["text"] for x in data["chapters"]] == ["თავი\nპირველი", "მეორე"]
    assert client.post(base + "/epub", content=b"not a zip", headers=admin).status_code == 422


def test_main_routes_resolve_without_proxy(monkeypatch, tmp_path):
    from app import main
    monkeypatch.setattr(editions, "DB", tmp_path / "test-main.sqlite3")
    monkeypatch.setattr(main, "verify_supabase_jwt", lambda token: {"sub":"r", "role":"authenticated"})
    client = TestClient(main.app)
    result = client.get(shelf, headers={"Authorization":"Bearer test"})
    assert result.status_code == 200 and result.json() == []
    assert result.headers.get("cache-control") == "no-store"
    assert client.get(base, headers={"Authorization":"Bearer test"}).status_code == 403
    assert client.get(shelf).status_code == 401


def test_epub_missing_metadata_uses_body_language_and_omits_navigation(client):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as z:
        z.writestr("META-INF/container.xml", '<container><rootfile full-path="book.opf"/></container>')
        z.writestr("book.opf", """<package><manifest>
          <item id="a" media-type="application/xhtml+xml" href="a.xhtml"/>
          <item id="n" media-type="application/xhtml+xml" href="toc.xhtml" properties="nav"/>
          </manifest><spine><itemref idref="n" linear="no"/><itemref idref="a"/></spine></package>""")
        z.writestr("toc.xhtml", "<p>Table of contents</p>")
        z.writestr("a.xhtml", """<html xml:lang="ru"><body><nav>Next</nav>
                   <h3>Глава 1</h3><p>Тихая ночь.</p></body></html>""")
    res = client.post(base + "/epub", content=data.getvalue(), headers=admin)
    assert res.status_code == 200
    assert res.json()["language"] == "ru"
    assert res.json()["chapters"] == [{"title": "Глава 1", "text": "Глава 1\nТихая ночь."}]
    assert client.post(base + "/epub", content=data.getvalue(), headers=reader).status_code == 403


def test_audio_requires_admin_and_matching_session(client, monkeypatch):
    from app import offline_audio as audio
    path = base + "/audio"
    payload = dict(owner="owner", preset="ka-male", lang="ka", text="გამარჯობა")
    assert client.post(path, json=payload).status_code == 401
    assert client.post(path, headers=reader, json=payload).status_code == 403
    assert client.post(path, headers=admin, json={**payload, "owner":"other"}).status_code == 403
    assert client.post(path, headers=admin, content=b"x"*17000).status_code == 413
    for bad in ({"text":"  "}, {"text":"a"*1801}, {"preset":"unknown"}, {"lang":"en"}, {"lang":"xx"}):
        assert client.post(path, headers=admin, json={**payload, **bad}).status_code == 422

    calls = []

    async def speak(**kwargs):
        calls.append(kwargs)
        return b"mp3"

    monkeypatch.setattr(audio.tts_engine, "synthesize_single_speech", speak)
    monkeypatch.setattr(audio, "normalize_mp3", lambda data: data+b"!")
    for lang, preset in (("ka","ka-male"), ("en","en-gb-male"), ("ru","native")):
        result = client.post(path, headers=admin, json={**payload, "lang":lang, "preset":preset})
        assert result.status_code == 200 and result.content == b"mp3!"
        assert result.headers["content-type"] == "audio/mpeg"
        assert "no-store" in result.headers["cache-control"]
        assert calls[-1]["voice"].startswith(lang+"-")

    def fail(_):
        raise ValueError("private text")

    monkeypatch.setattr(audio, "normalize_mp3", fail)
    result = client.post(path, headers=admin, json=payload)
    assert result.status_code == 502 and "private text" not in result.text


@pytest.fixture()
def audio_queue(tmp_path, monkeypatch):
    from app import audio_jobs as q
    monkeypatch.setattr(q, "DB", tmp_path / "jobs.sqlite3")
    q.initialize()
    return q


def test_private_resumable_audio_queue(client, audio_queue):
    q = audio_queue
    job = dict(ticket="c"*64, owner="owner", preset="ka-male", lang="ka", texts=["ერთი", "ორი"])
    path = base + "/audio/jobs"
    transfer = base + "/audio/transfer"
    req = dict(ticket=job["ticket"], action="part")
    assert client.post(path, json=job).status_code == 401
    assert client.post(path, headers=reader, json=job).status_code == 403
    assert client.post(path, headers=admin, json={**job, "owner":"other"}).status_code == 403
    for bad in (dict(ticket="bad"), dict(texts=[]), dict(texts=[" "]), dict(lang="en")):
        assert client.post(path, headers=admin, json={**job, **bad}).status_code == 422
    for _ in range(2):
        assert client.post(path, headers=admin, json=job).json()=={"accepted":True}
    assert client.post(path, headers=admin, json={**job,"texts":["new"]}).status_code == 409
    assert client.post(transfer, headers=admin, json={"action":"part"}).status_code == 422
    assert client.post(transfer, json={**req,"ticket":"b"*64}).status_code == 404
    first, second = q.claim(), q.claim()
    assert first["n"] == 0 and second["n"] == 1 and not q.claim()
    q.finish(second, b"two")
    with q.connection() as db:
        db.execute("UPDATE parts SET due=0 WHERE n=0")
    recovered = q.claim()
    assert recovered["lease"] != first["lease"]
    q.finish(recovered, b"one")
    q.finish(first, b"stale")
    res = client.post(transfer, json=req)
    assert res.content == b"one" and "no-store" in res.headers["cache-control"]
    assert client.post(transfer, json={**req,"offset":1}).content == b"two"
    import struct
    assert client.post(transfer, json={**req,"action":"stream"}).content == (
        struct.pack(">I",3)+b"one"+struct.pack(">I",3)+b"two")
    with q.connection() as db:
        assert db.execute("SELECT COUNT(*) FROM parts WHERE text IS NOT NULL").fetchone()[0] == 0
    assert client.post(transfer, json={**req,"action":"discard"}).status_code == 204
    assert client.post(transfer, json=req).status_code == 404
    with q.connection() as db:
        assert db.execute("SELECT COUNT(*) FROM parts").fetchone()[0] == 0


def test_audio_backoff_cancel_and_expiry(client, audio_queue):
    q = audio_queue
    job = dict(ticket="a"*64, owner="owner", preset="en-gb-male", lang="en", texts=["Test"])
    path = base + "/audio/jobs"
    transfer = base + "/audio/transfer"
    req = dict(ticket=job["ticket"], action="part")
    assert client.post(path,headers=admin,json=job).is_success
    failed = q.claim()
    q.finish(failed, reason="Temporary outage.")
    assert q.claim() is None
    with q.connection() as db:
        db.execute("UPDATE parts SET due=0,tries=11")
    q.finish(q.claim(),reason="Unavailable.")
    assert client.post(transfer,json=req).status_code == 409
    with q.connection() as db:
        db.execute("UPDATE jobs SET expires=0")
    q.cleanup()
    assert client.post(transfer,json=req).status_code == 404
    assert client.post(path,headers=admin,json=job).is_success
    claimed = q.claim()
    q.discard(claimed["job"])
    q.finish(claimed,b"late")
    assert client.post(transfer,json=req).status_code == 404


def test_live_generation_status_is_scoped_and_counts_out_of_order_parts(client, audio_queue):
    q = audio_queue
    job = dict(ticket="c"*64, owner="owner", preset="ka-male", lang="ka", texts=["ერთი", "ორი", "სამი"])
    endpoint = base + "/audio/transfer"
    req = dict(ticket=job["ticket"], action="status")
    assert client.post(base + "/audio/jobs", headers=admin, json=job).is_success
    assert client.post(endpoint, json={**req, "ticket":"e"*64}).status_code == 404
    response = client.post(endpoint, json=req)
    assert "no-store" in response.headers["cache-control"]
    assert response.json() == dict(total=3, generated=0, bytes=0, retrying=0, failed=False, eta=None)
    first, second = q.claim(), q.claim()
    q.finish(second, b"two")
    assert client.post(endpoint, json=req).json()["generated"] == 1
    third = q.claim()
    q.finish(first, b"one")
    # Simulate ten seconds of elapsed time without slowing down the suite.
    with q.connection() as db:
        db.execute("UPDATE jobs SET expires=expires-10")
    data = client.post(endpoint, json=req).json()
    assert data["generated"] == 2 and data["bytes"] == 6 and 4 <= data["eta"] <= 7
    q.finish(third, reason="Temporary interruption")
    data = client.post(endpoint, json=req).json()
    assert data["retrying"] == 1 and data["eta"] is None
    with q.connection() as db:
        db.execute("UPDATE parts SET due=0 WHERE audio IS NULL")
    q.finish(q.claim(), b"three")
    assert client.post(endpoint, json=req).json() == dict(
        total=3, generated=3, bytes=11, retrying=0, failed=False, eta=0)
    q.discard(first["job"])
    assert client.post(endpoint, json=req).status_code == 404


def test_notification_pause_preserves_audio_and_ignores_stale_controls(client, audio_queue):
    q = audio_queue
    job = dict(ticket="c"*64, owner="owner", preset="en-gb-male", lang="en", texts=["One", "Two", "Three"])
    assert client.post(base+"/audio/jobs", json=job, headers=admin).is_success
    path = base + "/audio/transfer"
    def control(action, revision):
        return client.post(path, json=dict(ticket=job["ticket"], action=action, revision=revision))
    first = q.claim()
    q.finish(first, b"saved")
    second = q.claim()
    assert control("pause", 1).json() == {"paused":True, "revision":1}
    q.finish(second, b"already running")
    assert q.claim() is None
    assert q.progress(first["job"])["eta"] is None
    assert control("resume", 2).json() == {"paused":False, "revision":2}
    assert control("pause", 1).json() == {"paused":False, "revision":2}
    assert q.claim()["n"] == 2
    assert control("part", 0).content == b"saved"
    assert control("discard", 0).is_success
    assert control("resume", 3).status_code == 404


def test_push_registration_and_delivery(client, audio_queue, monkeypatch):
    from app import audio_notifications as pushes
    import base64
    import requests
    q = audio_queue
    path = base+"/audio/notifications"
    public = base+"/audio/push-key"
    assert client.get(public,headers=reader).status_code == 403
    key = client.get(public,headers=admin).json()["key"]
    assert key == client.get(public,headers=admin).json()["key"]
    job = dict(ticket="a"*64, owner="owner", preset="en-gb-male", lang="en", texts=["Private sample"])
    assert client.post(base+"/audio/jobs", json=job, headers=admin).is_success
    auth = base64.urlsafe_b64encode(b"a"*16).decode().rstrip("=")
    req = dict(ticket=job["ticket"], notice="b"*32, subscription={
        "endpoint":"https://fcm.googleapis.com/fcm/send/testing",
        "keys":{"p256dh":key,"auth":auth}})
    assert client.post(path,json=req).status_code == 401
    assert client.post(path,json=req,headers=reader).status_code == 403
    assert client.post(path,json={**req,"ticket":"e"*64},headers=admin).status_code == 404
    for url in ("http://fcm.googleapis.com/test","https://invalid.example/test"):
        bad = {**req, "subscription":{**req["subscription"],"endpoint":url}}
        assert client.post(path,json=bad,headers=admin).status_code == 422
    assert client.post(path,json=req,headers=admin).json() == {"enabled":True}
    item = q.claim()
    q.finish(item,b"abc")
    with q.connection() as db:
        db.execute("UPDATE audio_controls SET next_push=0")
    row = pushes.due()
    assert row and not pushes.due()
    calls = []
    def capture(self, url, **kwargs):
        calls.append(kwargs)
        response=requests.Response()
        response.status_code=201
        response._content=b""
        response.url=url
        return response
    monkeypatch.setattr(requests.Session,"post",capture)
    pushes.deliver(row)
    assert len(calls)==1 and calls[0]["allow_redirects"] is False
    assert b"Private sample" not in calls[0]["data"]
    assert calls[0]["headers"]["content-encoding"] == "aes128gcm"
    # The server can finish before the phone. Wake it a bounded number
    # of times, then stop even if it never collects the remainder.
    for expected in range(2, 5):
        with q.connection() as db:
            db.execute("UPDATE audio_controls SET next_push=0")
        pushes.deliver(pushes.due())
        assert len(calls) == expected
    with q.connection() as db:
        db.execute("UPDATE audio_controls SET next_push=0")
    assert pushes.due() is None
    assert client.post(path,json=req,headers=admin).json() == {"enabled":True}
    assert client.post(path,json={**req,"subscription":None},headers=admin).json()=={"enabled":False}
    with q.connection() as db:
        assert db.execute("SELECT subscription FROM audio_controls").fetchone()[0] is None
    q.discard(item["job"])
    with q.connection() as db:
        assert db.execute("SELECT count(*) FROM audio_controls").fetchone()[0]==0
