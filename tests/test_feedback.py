import platform
import re
import sys
from datetime import date, timedelta
from urllib.parse import parse_qs, quote, urlsplit

import pytest
from fastapi.testclient import TestClient

from contest_radar import feedback
from contest_radar.app import create_app
from contest_radar.config import Settings
from contest_radar.db import Database
from contest_radar.models import Contest

DUE = date.today() + timedelta(days=5)


@pytest.fixture
def client(tmp_path):
    db = Database(tmp_path / "t.db")
    db.save(Contest("天馬盃火箭競賽", "https://a.tw/1", "web", ["space"], deadline=DUE))
    with TestClient(create_app(Settings(ai_provider="none", feedback_repo="lab/radar"), db), base_url="http://127.0.0.1:8765") as c:
        yield c
    db.close()


def test_report_a_contest(client):
    cid = client.get("/api/contests").json()[0]["id"]
    r = client.post("/api/feedback", json={"kind": "wrong", "reason": "截止日不對", "text": "官網寫 3/5", "contest_id": cid})
    assert r.status_code == 201
    body = r.json()["body"]
    assert "天馬盃火箭競賽" in body and "截止日不對" in body and "官網寫 3/5" in body and DUE.isoformat() in body and "版本" in body
    url = urlsplit(r.json()["issue_url"])
    q = parse_qs(url.query)
    assert url.netloc == "github.com" and url.path == "/lab/radar/issues/new" and q["body"] == [body] and "天馬盃" in q["title"][0]
    assert client.get("/api/meta").json()["feedback"]["count"] == 1


@pytest.mark.skipif(sys.platform != "win32", reason="只有 Windows 會查 WMI")
def test_system_version_never_queries_wmi(monkeypatch):
    """WMI 查詢逾時會讓整個程式當掉（CPython gh-125315）。"""
    used = []
    monkeypatch.setattr(platform._wmi, "exec_query", lambda q: used.append(q) or "", raising=True) if hasattr(platform, "_wmi") else None
    monkeypatch.setattr(platform, "_uname_cache", None)
    assert re.search(r"Windows (?:1[01]|Server|post11|8|\d+)", feedback.environment("", "")["系統"]) and not used


def test_attachment_is_optional(client):
    body = client.post("/api/feedback", json={"kind": "idea", "text": "想要通知", "attach": False}).json()["body"]
    assert body == "類型：功能建議\n\n想要通知"


def test_rejects_empty_and_unknown(client):
    assert client.post("/api/feedback", json={"kind": "bug", "text": "  "}).status_code == 422
    assert client.post("/api/feedback", json={"kind": "nope", "text": "x"}).status_code == 422
    assert client.post("/api/feedback", json={"kind": "bug", "text": "x" * 501}).status_code == 422
    assert client.post("/api/feedback", json={"kind": "wrong", "reason": "不是競賽", "contest_id": 999}).status_code == 404
    assert client.post("/api/feedback", json={"kind": "bug", "text": "x"}, headers={"origin": "https://evil.example"}).status_code == 403


def test_csv_is_safe_for_spreadsheets(client):
    client.post("/api/feedback", json={"kind": "other", "text": "=HYPERLINK(1)"})
    r = client.get("/api/feedback.csv")
    assert r.content.startswith(b"\xef\xbb\xbf") and "'=HYPERLINK(1)" in r.text


def test_feedback_survives_contest_cleanup(client):
    cid = client.get("/api/contests").json()[0]["id"]
    client.post("/api/feedback", json={"kind": "wrong", "reason": "不是競賽", "contest_id": cid})
    client.app.state.runner.db._c.execute("DELETE FROM contests")
    assert "天馬盃火箭競賽" in client.get("/api/feedback.csv").text


def test_external_names_cannot_mention_people():
    row = {"kind": "wrong", "reason": "其他", "text": "", "name": "盃` @someone ![x](http://e)", "url": "https://a.tw/`", "deadline": None}
    line = feedback.compose(row).splitlines()[2]
    assert line.count("`") == 2 and line.endswith("`")


def test_long_feedback_still_fits_in_a_url():
    row = {"kind": "bug", "reason": "", "text": "漢" * 500, "name": "字" * 120, "url": "https://a.tw/" + "x" * 300, "deadline": None}
    url = feedback.issue_url("a/b", row, feedback.compose(row, {"搜尋詞": "詞" * 300}))
    assert len(url) <= feedback.MAX_URL and "已截短" in parse_qs(urlsplit(url).query)["body"][0]
    assert len(quote(url, safe="")) < 7000   # 還沒登入時 GitHub 會把整個網址再編碼一次帶到登入頁，太長就會遺失內容或出錯


@pytest.mark.parametrize("remote, want", [
    ("https://github.com/lab/radar.git", "lab/radar"), ("git@github.com:lab/radar.git", "lab/radar"),
    ("https://user:token@github.com/lab/my.radar", "lab/my.radar"), ("https://gitlab.com/lab/radar.git", "")])
def test_repo_comes_from_the_clone(tmp_path, monkeypatch, remote, want):
    assert feedback.repo(Settings(feedback_repo=""), tmp_path) == feedback.REPO != ""   # 下載 ZIP 的人也送得到
    monkeypatch.setattr(feedback, "REPO", "")
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "config").write_text(f'[core]\n\tbare = false\n[remote "origin"]\n\turl = {remote}\n\tfetch = +refs/heads/*\n[branch "main"]\n', "utf-8")
    assert feedback.repo(Settings(feedback_repo=""), tmp_path) == want
    assert feedback.repo(Settings(feedback_repo="x/y"), tmp_path) == "x/y" and feedback.repo(Settings(feedback_repo="javascript:1"), tmp_path) == ""
    assert feedback.repo(Settings(feedback_repo=""), tmp_path / "none") == ""
