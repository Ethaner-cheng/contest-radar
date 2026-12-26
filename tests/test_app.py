from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from contest_radar.app import _cell, create_app, make_ics
from contest_radar.config import Settings
from contest_radar.db import Database
from contest_radar.models import Contest

DUE = date.today() + timedelta(days=5)


@pytest.fixture
def client(tmp_path):
    db = Database(tmp_path / "t.db")
    db.save(Contest("=甲盃火箭競賽, 決賽", "https://a.tw/1", "web", ["space"], deadline=DUE, deadline_quote="q", summary="說明;一"))
    db.save(Contest("乙盃機械競賽", "https://a.tw/2", "web", ["mechanical"]))
    with TestClient(create_app(Settings(ai_provider="none"), db), base_url="http://127.0.0.1:8765") as c:
        yield c
    db.close()


def test_page_and_headers(client):
    r = client.get("/")
    assert r.status_code == 200 and "競賽雷達" in r.text and "script-src 'self'" in r.headers["content-security-policy"]
    assert client.get("/static/app.js").status_code == 200


def test_meta(client):
    m = client.get("/api/meta").json()
    assert len(m["domains"]) == 21 and len(m["sources"]) == 16 and m["ai"]["ready"] is False


def test_filters(client):
    assert len(client.get("/api/contests").json()) == 2
    assert [c["name"] for c in client.get("/api/contests?domain=mechanical").json()] == ["乙盃機械競賽"]
    assert len(client.get("/api/contests?status=soon").json()) == 1
    assert client.get("/api/contests?status=bogus").status_code == 422


def test_flag(client):
    cid = client.get("/api/contests").json()[0]["id"]
    assert client.patch(f"/api/contests/{cid}", json={"hidden": True}).status_code == 200
    assert len(client.get("/api/contests").json()) == 1
    assert client.patch("/api/contests/999", json={"hidden": True}).status_code == 404


def test_rejects_foreign_requests(client):
    assert client.get("/", headers={"host": "evil.example"}).status_code == 403
    for origin in ("https://evil.example", "null", "http://127.0.0.1:9999"):
        assert client.post("/api/runs", json={}, headers={"origin": origin}).status_code == 403
    assert client.post("/api/runs", content="text=x", headers={"content-type": "text/plain"}).status_code == 422


def test_run_validation(client):
    assert client.post("/api/runs", json={"domains": ["nope"]}).status_code == 422
    assert client.post("/api/runs", json={"text": "x" * 301}).status_code == 422


def test_exports(client):
    csv = client.get("/api/export.csv")
    assert csv.content.startswith(b"\xef\xbb\xbf")
    assert _cell("=1+1") == "'=1+1" and _cell(None) == ""
    rows = client.get("/api/contests").json()
    ics = client.get(f"/api/contests/{rows[0]['id']}/deadline.ics")
    assert f"DTSTART;VALUE=DATE:{DUE:%Y%m%d}" in ics.text
    assert client.get(f"/api/contests/{rows[1]['id']}/deadline.ics").status_code == 404


def test_ics_escapes_and_folds():
    out = make_ics({"deadline": "2027-01-15", "name": "甲,乙;丙" * 12, "summary": "a\r\nBEGIN:VEVENT", "url": "https://a.tw"})
    assert "\\," in out and out.count("\r\nBEGIN:VEVENT") == 1
    assert all(len(line.encode()) <= 75 for line in out.split("\r\n"))
