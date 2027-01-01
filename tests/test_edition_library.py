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
