import sqlite3
from argparse import Namespace
from datetime import date, timedelta
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from contest_radar import cli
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


# ---- 啟動 ----
def test_browser_opens_only_after_the_list_is_ready(monkeypatch):
    """更新程式後第一次開啟，清單要重新整理一陣子；先開瀏覽器的話，畫面會是「無法連上這個網站」。"""
    order = []
    monkeypatch.setattr(cli, "busy", lambda port: False)
    monkeypatch.setattr("contest_radar.app.create_app", lambda cfg: order.append("清單"))
    monkeypatch.setattr(cli.threading, "Timer", lambda wait, go, args: SimpleNamespace(start=lambda: go(*args)))
    monkeypatch.setattr(cli.webbrowser, "open", lambda url: order.append("瀏覽器"))
    monkeypatch.setattr("uvicorn.run", lambda *a, **k: order.append("伺服器"))
    assert cli._serve(Namespace(port=8765, no_browser=False)) == 0
    assert order == ["清單", "瀏覽器", "伺服器"]


def test_says_so_while_the_list_is_being_rebuilt(tmp_path, capsys):
    def reopen():
        Database(tmp_path / "x.db").close()
        return capsys.readouterr().out
    assert reopen() == ""   # 全新的清單沒有東西要整理
    db = Database(tmp_path / "x.db")
    db.save(Contest("甲盃機器人競賽", "https://a.tw/1", "web", ["robotics"]))
    db._c.execute("PRAGMA user_version=1")
    db._c.commit()
    db.close()
    assert "重新整理" in reopen() and reopen() == ""


def test_interrupted_rebuild_is_done_again_next_time(tmp_path, monkeypatch, capsys):
    """更新後第一次開啟要整理一陣子。整理到一半關掉視窗，下次要重做，不能一直留著舊的判斷結果。"""
    path, url = tmp_path / "x.db", "https://a.tw/1"
    db = Database(path)
    db.save(Contest("2026 甲盃機器人競賽", url, "web", ["robotics"]))
    db.save_page(url, "2026 甲盃機器人競賽", "2026 甲盃機器人競賽\n機器人競賽，歡迎組隊。報名截止：2026年7月31日，請把握時間。")
    db._c.execute("PRAGMA user_version=1")
    db._c.commit()
    db.close()

    def stop(c):  # 視窗被關掉：連線斷了，還沒存的都不算
        c.close()
        raise KeyboardInterrupt
    with monkeypatch.context() as m:
        m.setattr(Database, "_remerge", staticmethod(stop))
        with pytest.raises(KeyboardInterrupt):
            Database(path)
    capsys.readouterr()
    db = Database(path)
    assert "重新整理" in capsys.readouterr().out
    assert [r["deadline"] for r in db.query(status="all")] == ["2026-07-31"]
    db.close()


@pytest.mark.parametrize("cmd", ["serve", "search", "update"])
def test_second_window_says_why_it_cannot_open(monkeypatch, capsys, cmd):
    """第一個視窗還在整理清單時又點一次：說明原因，不要丟出一長串英文錯誤。"""
    def locked(*a):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(cli, "busy", lambda port: False)
    monkeypatch.setattr(cli, "Database", locked)
    monkeypatch.setattr("contest_radar.app.create_app", locked)
    monkeypatch.setattr("sys.argv", ["contest-radar", cmd])
    assert cli.main() == 1
    assert "另一個視窗" in capsys.readouterr().out


def test_page_works_when_windows_has_wrong_file_types(client, monkeypatch):
    """Windows 依登錄檔判斷檔案類型。被別的軟體改過的電腦會把 .js 當成純文字，瀏覽器不執行，整個畫面都不能按。"""
    monkeypatch.setattr("starlette.responses.guess_type", lambda *a, **k: ("text/plain", None))
    kinds = {p: client.get(p).headers["content-type"].split(";")[0] for p in ("/", "/static/app.js", "/static/style.css", "/static/icon.svg")}
    assert kinds == {"/": "text/html", "/static/app.js": "text/javascript", "/static/style.css": "text/css", "/static/icon.svg": "image/svg+xml"}
