"""每日自動更新：什麼時候該更新、錯過要補、手動搜尋優先。"""
import json
import threading
import time
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from contest_radar import ai, cli, pipeline
from contest_radar.app import create_app
from contest_radar.config import Settings
from contest_radar.daily import Daily
from contest_radar.db import Database
from contest_radar.domains import BY_KEY
from contest_radar.models import RawItem
from contest_radar.pipeline import Request, Runner
from contest_radar.sources import Source

NOW = datetime(2026, 12, 23, 9, 0)


class Clock:
    def __init__(self, now=NOW):
        self.now = now

    def __call__(self):
        return self.now


def at(day, hour, minute=0):
    return datetime(2026, 12, day, hour, minute)


@pytest.fixture
def daily(monkeypatch):
    """不連網的排程器；found 是來源會回傳的競賽。"""
    monkeypatch.setattr(ai, "get_engine", lambda cfg: (None, ""))
    found = []
    monkeypatch.setattr(pipeline, "SOURCE_BY_KEY", {"s": Source("s", "來源", "web", lambda plan, net, cfg: iter(list(found)))})
    db = Database(":memory:")
    d = Daily(db, Runner(db, Settings(ai_provider="none")), clock=Clock())
    d.found = found
    yield d
    if d.runner._thread:
        d.runner._thread.join(5)
    db.close()


def contest(n, name):
    due = datetime.now().date() + timedelta(days=30)
    return RawItem("s", f"https://a.tw/{n}", name, f"火箭 衛星 競賽 報名截止：{due.isoformat()}", fetchable=False)


def finish(d):
    """等這次更新跑完並記錄結果。"""
    until = time.monotonic() + 5
    while d.active and time.monotonic() < until:
        d.tick()
        time.sleep(0.01)
    assert d.active is None


def record(d, when, state="done", **more):
    d.db.put("daily_last", {"started": when.isoformat(), "beat": when.isoformat(), "state": state, "tries": 1, "run": 1, "new": 0, "message": ""} | more)


def test_off_by_default(daily):
    assert daily.settings()["on"] is False
    daily.tick()
    assert daily.active is None and daily.status()["next"] is None


@pytest.mark.parametrize("now,last,want", [
    (at(23, 9), None, True),                 # 從沒更新過
    (at(23, 9), at(23, 8), False),           # 今天更新過了
    (at(24, 7, 59), at(23, 8), False),       # 還沒到時間
    (at(24, 8), at(23, 8), True),            # 時間到
    (at(24, 7), at(22, 8), True),            # 昨天沒開程式，今天一早就補
    (at(24, 8), at(24, 7), False),           # 剛補過，不要一小時後又跑一次
    (at(24, 8), at(23, 23), False),          # 昨天很晚才補，隔 12 小時再做
    (at(24, 11), at(23, 23), True),
    (at(25, 8), at(24, 7), True),            # 隔天回到原本的時間
    (at(24, 6), at(23, 6), True),            # 每天都在更新時間之前開一下的人，也要天天更新
    (at(24, 22), at(23, 23), True),          # 每天都在晚上開的人也是
    (at(23, 9), at(23, 10), False),          # 時鐘往回調了一小時
    (at(23, 9), at(30, 8), True),            # 電腦時鐘曾經跑到未來，不能從此停擺
])
def test_when_an_update_is_due(daily, now, last, want):
    daily.save(True, "08:00", None)
    if last:
        record(daily, last)
    assert daily.due(now) is want


def test_next_time_shown_matches_when_it_runs(daily):
    """畫面寫的下次時間，要和真的開始更新的時間一致。"""
    for start in (at(23, 7), at(23, 8), at(23, 19), at(23, 23, 30)):
        daily.save(True, "08:00", None)
        record(daily, start)
        now = daily.clock.now = start + timedelta(minutes=1)
        told = daily.status()["next"]
        while not daily.due(now):
            now += timedelta(minutes=1)
        assert told == now.isoformat(timespec="minutes"), start


@pytest.mark.parametrize("state,minutes,tries,want", [
    ("failed", 10, 1, False), ("failed", 31, 1, True), ("failed", 31, 3, False),   # 沒網路時隔半小時再試，最多三次
    ("paused", 5, 1, False), ("paused", 11, 1, True),                              # 讓路給手動搜尋之後接著做
    ("running", 1, 1, False), ("running", 10, 1, True),                            # 更新到一半程式被關掉
    ("running", 10, 3, False),                                                     # 每次更新都讓程式中斷時，不能一直重來
    ("stopped", 60, 1, False),                                                     # 使用者按了停止，今天就不再跑
])
def test_retry_after_an_unfinished_update(daily, state, minutes, tries, want):
    daily.save(True, "08:00", None)
    record(daily, at(23, 8), state, tries=tries)
    assert daily.due(at(23, 8) + timedelta(minutes=minutes)) is want


def test_update_counts_only_new_contests(daily):
    daily.save(True, "08:00", None)
    daily.found.append(contest(1, "2027 甲盃火箭競賽"))
    daily.tick()
    finish(daily)
    assert daily.status()["last"]["state"] == "done" and daily.status()["last"]["new"] == 1
    daily.clock.now += timedelta(days=1)
    daily.found.append(contest(2, "2027 乙盃衛星競賽"))
    daily.tick()
    finish(daily)
    last = daily.status()["last"]
    assert last["new"] == 1 and last["started"].startswith("2026-12-24")
    assert len(daily.db.query()) == 2


def test_offline_is_a_failure_and_is_retried(daily):
    daily.save(True, "08:00", None)
    for n in (1, 2, 3):
        daily.tick()
        finish(daily)
        assert daily.status()["last"]["state"] == "failed" and daily.status()["last"]["tries"] == n
        daily.tick()
        assert daily.active is None  # 不會馬上重試
        daily.clock.now += timedelta(minutes=31)
    daily.tick()
    assert daily.active is None


def test_every_field_gets_a_deep_search_within_a_week(daily):
    seen = [k for turn in range(7) for k in daily.request(turn).focus]
    assert sorted(seen) == sorted(BY_KEY)


def test_deep_search_moves_on_even_when_opened_once_a_week(daily):
    """每週只開一次的人，不能每次都輪到同樣的領域。"""
    daily.found.append(contest(1, "2027 甲盃火箭競賽"))
    daily.save(True, "08:00", None)
    turns = []
    for _ in range(3):
        daily.tick()
        finish(daily)
        turns.append(daily.db.get("daily_last")["turn"])
        daily.clock.now += timedelta(days=7)
    assert turns == [0, 1, 2]


def test_deep_fields_add_queries_without_dropping_the_others():
    today = NOW.date()
    base = pipeline.build_plan(Request(), None, today, print)
    deep = pipeline.build_plan(Request(focus=["space", "robotics"]), None, today, print)
    assert deep.domains == base.domains and deep.queries[:len(base.queries)] == base.queries
    assert deep.extra == len(deep.queries) - len(base.queries) > 5


def test_manual_search_goes_first(daily, monkeypatch):
    gate = threading.Event()

    def slow(plan, net, cfg):
        while not gate.is_set() and not plan.stop.is_set():
            time.sleep(0.005)
        yield contest(1, "2027 甲盃火箭競賽")
    monkeypatch.setattr(pipeline, "SOURCE_BY_KEY", {"s": Source("s", "來源", "web", slow)})
    daily.save(True, "08:00", None)
    daily.tick()
    background = daily.active
    assert background and background.snapshot()["daily"] is True
    mine = daily.runner.start(Request(domains=["space"]))
    assert mine is not None and mine.snapshot()["daily"] is False   # 不會被「已有搜尋正在進行」擋住
    assert daily.runner.start(Request()) is None                    # 兩個手動搜尋仍然不能同時跑
    gate.set()
    finish(daily)
    until = time.monotonic() + 5
    while not mine.snapshot()["finished"] and time.monotonic() < until:
        time.sleep(0.01)
    assert background.phase == "stopped" and mine.phase == "done"
    assert daily.status()["last"]["state"] == "paused" and daily.status()["last"]["tries"] == 0


def test_does_not_start_while_a_search_is_running(daily, monkeypatch):
    gate = threading.Event()
    monkeypatch.setattr(pipeline, "SOURCE_BY_KEY", {"s": Source("s", "來源", "web", lambda plan, net, cfg: iter(() if gate.wait(5) else ()))})
    p = daily.runner.start(Request(domains=["space"]))
    daily.save(True, "08:00", None)
    daily.tick()
    assert daily.active is None
    gate.set()
    until = time.monotonic() + 5
    while not p.snapshot()["finished"] and time.monotonic() < until:
        time.sleep(0.01)


def test_turning_off_stops_the_running_update(daily, monkeypatch):
    def slow(plan, net, cfg):
        while not plan.stop.is_set():
            time.sleep(0.005)
        yield from ()
    monkeypatch.setattr(pipeline, "SOURCE_BY_KEY", {"s": Source("s", "來源", "web", slow)})
    daily.save(True, "08:00", None)
    daily.tick()
    daily.save(False, "08:00", None)
    finish(daily)
    assert daily.status()["last"]["state"] == "stopped" and daily.status()["on"] is False
    daily.save(True, "08:00", None)
    assert daily.due(daily.clock()) is True   # 重新開啟就是要它更新，不必等到明天


def test_switching_off_and_on_again_restarts_the_update(daily, monkeypatch):
    """關掉後馬上又打開：前一次還在收尾，不能被當成使用者今天不要更新。"""
    gate = threading.Event()
    monkeypatch.setattr(pipeline, "SOURCE_BY_KEY", {"s": Source("s", "來源", "web", lambda plan, net, cfg: iter(() if gate.wait(5) else ()))})
    daily.save(True, "08:00", None)
    daily.tick()
    daily.save(False, "08:00", None)
    assert daily.status()["progress"] == "正在停止"
    daily.save(True, "08:00", None)
    daily.save(True, "09:00", None)   # 接著改時間也不影響
    gate.set()
    finish(daily)
    assert daily.due(daily.clock()) is True


def test_closing_the_program_midway_resumes_next_time(daily, monkeypatch):
    def slow(plan, net, cfg):
        while not plan.stop.is_set():
            time.sleep(0.005)
        yield from ()
    monkeypatch.setattr(pipeline, "SOURCE_BY_KEY", {"s": Source("s", "來源", "web", slow)})
    daily.save(True, "08:00", None)
    daily.start()
    until = time.monotonic() + 5
    while not daily.active and time.monotonic() < until:
        time.sleep(0.01)
    daily.stop()
    last = daily.db.get("daily_last")
    assert last["state"] == "paused" and last["tries"] == 0
    assert daily.due(NOW + timedelta(minutes=11)) is True


def test_paid_ai_needs_consent(daily, monkeypatch):
    """Claude 依用量計費，沒有明說要用就不在背景自動產生費用。"""
    class Free:
        paid, name, workers = False, "本機", 1

    class Paid(Free):
        paid = True
    for engine, choice, want in ((Free(), None, True), (Paid(), None, False), (Paid(), True, True), (Free(), False, False), (None, None, False)):
        monkeypatch.setattr(ai, "get_engine", lambda cfg, e=engine: (e, ""))
        daily.save(True, "08:00", choice)
        assert daily.request(0).use_ai is want


def test_ai_limit_is_not_used_up_by_finished_contests(monkeypatch):
    """每天重跑時，已整理過的不占名額，新發現的才輪得到。"""
    calls = []

    class Engine:
        paid, name, workers = False, "假", 1

        def ask(self, system, prompt, schema, max_tokens):
            calls.append(prompt)
            return schema(is_contest=True, name="", organizer="", domains=["space"], deadline=None, deadline_quote=None,
                          eligibility="", prize="", location="", mode="", summary="摘要")
    monkeypatch.setattr(ai, "get_engine", lambda cfg: (Engine(), "假"))
    items = [contest(i, f"2027 {n}盃火箭競賽") for i, n in enumerate("甲乙丙")]
    monkeypatch.setattr(pipeline, "SOURCE_BY_KEY", {"s": Source("s", "來源", "web", lambda plan, net, cfg: iter(items))})
    db = Database(":memory:")
    for _ in range(3):
        Runner(db, Settings(ai_limit=1)).run(Request(), pipeline.Progress(db.start_run("x")))
    assert len(calls) == 3 and len({c for c in calls}) == 3
    db.close()


def test_daily_runs_do_not_crowd_out_searches(tmp_path):
    db = Database(tmp_path / "t.db")
    mine = db.start_run("火箭競賽")
    for _ in range(30):
        db.start_run("每日更新", daily=True)
    rows = db.runs()
    assert mine in [r["id"] for r in rows] and sum(r["daily"] for r in rows) <= 3
    assert db._c.execute("SELECT count(*) FROM runs").fetchone()[0] < 12
    db.close()


def test_old_database_gets_the_new_column(tmp_path):
    import sqlite3
    c = sqlite3.connect(tmp_path / "t.db")
    c.executescript("CREATE TABLE runs(id INTEGER PRIMARY KEY, query TEXT NOT NULL, started TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'running');"
                    "INSERT INTO runs(query, started, state) VALUES('舊的搜尋','2026-12-01 08:00','done');")
    c.close()
    db = Database(tmp_path / "t.db")
    assert [(r["query"], r["daily"]) for r in db.runs()] == [("舊的搜尋", 0)]
    db.close()


@pytest.mark.parametrize("value", ["{壞掉", "[]", '{"on": 1, "time": "99:99"}', '{"time": null}', "null"])
def test_broken_settings_fall_back(daily, value):
    with daily.db._tx() as c:
        c.execute("INSERT OR REPLACE INTO settings VALUES('daily',?)", (value,))
        c.execute("INSERT OR REPLACE INTO settings VALUES('daily_last',?)", (value,))
    s = daily.settings()
    assert s["time"] == "08:00" and isinstance(s["on"], bool)
    daily.due(NOW)
    daily.status()


def test_time_with_zone_does_not_break_the_page(daily):
    record(daily, NOW, started="2026-12-22T08:00:00+00:00", beat="2026-12-22T08:00:00Z")
    daily.save(True, "08:00", None)
    assert daily.status()["last"]["started"] == "2026-12-22T08:00:00"


# ---- 網頁 API ----
@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, "SOURCE_BY_KEY", {"s": Source("s", "來源", "web", lambda plan, net, cfg: iter([contest(1, "2027 甲盃火箭競賽")]))})
    db = Database(tmp_path / "t.db")
    with TestClient(create_app(Settings(ai_provider="none"), db), base_url="http://127.0.0.1:8765") as c:
        yield c
    db.close()


def test_api_turns_it_on_and_updates_right_away(client):
    assert client.get("/api/daily").json()["on"] is False
    r = client.put("/api/daily", json={"on": True, "time": "07:30", "ai": False})
    assert r.status_code == 200 and r.json()["on"] is True and r.json()["time"] == "07:30"
    until = time.monotonic() + 8
    while time.monotonic() < until and (client.get("/api/daily").json()["last"] or {}).get("state") != "done":
        time.sleep(0.05)
    d = client.get("/api/daily").json()
    assert d["last"]["state"] == "done" and d["last"]["new"] == 1 and d["running"] is False and d["next"]
    assert [r["name"] for r in client.get(f"/api/contests?run={d['last']['run']}").json()] == ["2027 甲盃火箭競賽"]
    assert client.get("/api/meta").json()["daily"]["on"] is True


def test_api_rejects_bad_input(client):
    for body in ({"on": True, "time": "25:00"}, {"on": True, "time": "8:00"}, {"on": True, "time": "08:00\n"}, {"on": "也許", "time": "08:00"}, {"time": "08:00"}):
        assert client.put("/api/daily", json=body).status_code == 422
    assert client.put("/api/daily", json={"on": True, "time": "08:00"}, headers={"origin": "https://evil.example"}).status_code == 403
    assert client.get("/api/daily").json()["on"] is False


# ---- 命令列 ----
def test_update_command(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("CONTEST_DB", str(tmp_path / "t.db"))
    monkeypatch.setenv("AI_PROVIDER", "none")
    monkeypatch.setattr(pipeline, "SOURCE_BY_KEY", {"s": Source("s", "來源", "web", lambda plan, net, cfg: iter([contest(1, "2027 甲盃火箭競賽")]))})
    monkeypatch.setattr("sys.argv", ["contest-radar", "update"])
    assert cli.main() == 0
    out = capsys.readouterr().out
    assert "新發現 1 場" in out and "甲盃火箭競賽" in out
    db = Database(tmp_path / "t.db")
    assert json.loads(db._c.execute("SELECT value FROM settings WHERE key='daily_last'").fetchone()[0])["state"] == "done"
    # 另一個程式正在更新時不重複跑
    now = datetime.now()
    db.put("daily_last", {"started": now.isoformat(), "beat": now.isoformat(), "state": "running", "tries": 1})
    db.close()
    assert cli.main() == 0 and "正在更新" in capsys.readouterr().out


def test_update_command_reports_failure(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("CONTEST_DB", str(tmp_path / "t.db"))
    monkeypatch.setenv("AI_PROVIDER", "none")
    monkeypatch.setattr(pipeline, "SOURCE_BY_KEY", {"s": Source("s", "來源", "web", lambda plan, net, cfg: iter(()))})
    monkeypatch.setattr("sys.argv", ["contest-radar", "update"])
    assert cli.main() == 1 and "網路" in capsys.readouterr().out
