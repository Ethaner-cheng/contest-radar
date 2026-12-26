"""每日自動更新：程式開著時，每天搜尋一次全部領域；錯過時間就在下次開啟時補上。

設定與上次的結果都存在資料庫，所以重開程式、或改用命令列更新，都知道今天更新過了沒。
"""
from __future__ import annotations

import logging
import re
import threading
from collections.abc import Callable
from datetime import datetime, timedelta

from . import ai
from .db import Database
from .domains import BY_KEY
from .pipeline import Progress, Request, Runner

log = logging.getLogger("contest_radar")
TIME = r"^([01][0-9]|2[0-3]):[0-5][0-9]$"
ROUND = 7                          # 分幾次輪完全部領域的深入搜尋
GAP = timedelta(hours=12)          # 兩次更新至少隔多久；早上剛補做過，就不在一小時後又跑一次
TRIES = 3                          # 沒成功時最多做幾次，避免一直失敗還一直連線
RETRY = timedelta(minutes=30)      # 失敗後多久再試
RESUME = timedelta(minutes=10)     # 讓路給手動搜尋後，多久再接著做
STALE = timedelta(minutes=5)       # 這麼久沒有回報進度，就當作那次更新已經中斷
OFFLINE = "沒有任何來源回應，可能是網路沒有連上"


def _when(s: object) -> datetime | None:
    try:
        return datetime.fromisoformat(s).replace(tzinfo=None) if isinstance(s, str) else None
    except ValueError:
        return None


class Daily:
    def __init__(self, db: Database, runner: Runner, clock: Callable[[], datetime] = datetime.now):
        self.db, self.runner, self.clock = db, runner, clock
        self.active: Progress | None = None
        self._lock = threading.RLock()
        self._wake = threading.Event()
        self._closing = False
        self._again = False   # 還在停止時又被打開，停好之後要重新更新
        self._thread: threading.Thread | None = None

    # ---- 設定與狀態 ----
    def settings(self) -> dict:
        raw = self.db.get("daily")
        at = raw.get("time")
        return {"on": raw.get("on") is True, "time": at if isinstance(at, str) and re.fullmatch(TIME, at) else "08:00",
                "ai": raw.get("ai") if isinstance(raw.get("ai"), bool) else None}

    def save(self, on: bool, at: str, use_ai: bool | None) -> None:
        """use_ai 是 None 代表沒有特別指定：免費的 AI 照用，依用量計費的不用。"""
        with self._lock:
            turned_on = on and not self.settings()["on"]
            self.db.put("daily", {"on": on, "time": at, "ai": use_ai})
            last = self._last()
            if turned_on and last and last["state"] in ("failed", "stopped", "paused"):
                self.db.put("daily_last", last | {"state": "again", "tries": 0})  # 重新開啟就是要它更新，不必等到明天
            self._again = on and (turned_on or self._again) and bool(self.active)
            if not on and self.active:
                self.active.stop.set()
        self._wake.set()

    def _last(self) -> dict | None:
        """上次更新的紀錄。started 是開始時間，beat 是最後一次回報進度的時間。"""
        raw = self.db.get("daily_last")
        started = _when(raw.get("started"))
        if not started:
            return None
        whole = lambda k: raw[k] if type(raw.get(k)) is int else 0  # noqa: E731
        return {"started": started.isoformat(timespec="seconds"), "beat": (_when(raw.get("beat")) or started).isoformat(timespec="seconds"),
                "state": str(raw.get("state")), "message": str(raw.get("message") or ""), **{k: whole(k) for k in ("tries", "run", "new", "base", "turn")}}

    def _slot(self, now: datetime) -> datetime:
        """離現在最近、已經到了的更新時間。"""
        h, m = map(int, self.settings()["time"].split(":"))
        today = now.replace(hour=h, minute=m, second=0, microsecond=0)
        return today if today <= now else today - timedelta(days=1)

    def _unfinished(self, last: dict, now: datetime) -> bool:
        """上次沒做完，而且可以再試了。"""
        since = now - datetime.fromisoformat(last["beat"])
        if last["state"] == "again":
            return True
        if last["state"] == "paused":
            return since >= RESUME
        return last["tries"] < TRIES and (last["state"] == "failed" and since >= RETRY or last["state"] == "running" and since >= STALE)

    def _next_round(self, last: dict, now: datetime) -> bool:
        """上次更新之後，更新時間又到過了。"""
        started = datetime.fromisoformat(last["started"])
        # 開始時間比現在晚很多，是電腦時鐘曾經調到未來；只差一點的是校時或日光節約時間，不必重做。
        return started - now > GAP or self._slot(now) > started and now - started >= GAP

    def due(self, now: datetime) -> bool:
        last = self._last()
        return not last or self._next_round(last, now) or self._unfinished(last, now)

    def busy(self, now: datetime) -> bool:
        """包含另一個視窗或命令列正在做的更新。"""
        last = self._last()
        return bool(self.active) or bool(last and last["state"] == "running" and timedelta(0) <= now - datetime.fromisoformat(last["beat"]) < STALE)

    def status(self) -> dict:
        with self._lock:
            now, s, last = self.clock(), self.settings(), self._last()
            running, upcoming = self.busy(now), None
            if s["on"] and not running:
                if last is None or self.due(now):
                    slot = now
                elif last["state"] == "paused":
                    slot = datetime.fromisoformat(last["beat"]) + RESUME
                elif last["state"] == "failed" and last["tries"] < TRIES:
                    slot = datetime.fromisoformat(last["beat"]) + RETRY
                else:
                    started, slot = datetime.fromisoformat(last["started"]), self._slot(now)
                    slot = max(slot if slot > started else slot + timedelta(days=1), started + GAP)
                upcoming = slot.isoformat(timespec="minutes")
            p = self.active
            return {**s, "running": running, "progress": ("正在停止" if p.stop.is_set() else p.message) if p else "", "next": upcoming,
                    "last": last and {k: last[k] for k in ("started", "state", "tries", "run", "new", "message")}}

    # ---- 執行 ----
    def request(self, turn: int) -> Request:
        """全部領域都查，另外輪流替幾個領域查得更深。"""
        engine, _ = ai.get_engine(self.runner.cfg)
        want = self.settings()["ai"]
        use_ai = engine is not None and (want if want is not None else not engine.paid)
        return Request(use_ai=use_ai, focus=list(BY_KEY)[turn % ROUND::ROUND])

    def begin(self) -> bool:
        """開始更新；有其他搜尋正在進行就回傳 False。"""
        with self._lock:
            now, last = self.clock(), self._last()
            again = bool(last) and last["state"] not in ("done", "stopped") and not self._next_round(last, now)
            turn = last["turn"] if again else last["turn"] + 1 if last else 0
            # 接著做上次沒完成的，新發現的場數要從那時候算起。
            base = last["base"] if again else self.db.newest_id()
            p = self.runner.start(self.request(turn), daily=True)
            if p is None:
                return False
            self.active = p
            stamp = now.isoformat(timespec="seconds")
            self.db.put("daily_last", {"started": stamp, "beat": stamp, "state": "running", "tries": last["tries"] + 1 if again else 1,
                                       "run": p.run_id, "new": 0, "base": base, "turn": turn, "message": ""})
            return True

    def fresh(self) -> list[dict]:
        """上次更新新發現、而且還能報名的競賽。"""
        last = self._last()
        return [r for r in self.db.query(run=last["run"], sort="new") if r["id"] > last["base"]] if last else []

    def _record(self, state: str, message: str = "") -> None:
        last = self._last()
        if last:
            tries = last["tries"] - 1 if state == "paused" else last["tries"]
            self.db.put("daily_last", last | {"state": state, "beat": self.clock().isoformat(timespec="seconds"), "tries": max(0, tries),
                                              "new": len(self.fresh()), "message": message})

    def tick(self) -> None:
        """檢查一次：該開始就開始，做完就記下結果。"""
        with self._lock:
            if p := self.active:
                if not p.snapshot()["finished"]:
                    last = self._last()
                    if last and self.clock() - datetime.fromisoformat(last["beat"]) >= STALE / 10:
                        self.db.put("daily_last", last | {"beat": self.clock().isoformat(timespec="seconds")})
                    return
                self.active = None
                again, self._again = self._again, False
                if p.yielded:
                    self._record("paused")
                elif again and p.phase == "stopped":
                    self._record("again")
                elif p.phase == "done" and not any(s["count"] for s in p.sources.values()):
                    self._record("failed", OFFLINE)
                else:
                    self._record(p.phase, p.message if p.phase == "failed" else "")
                return
            now = self.clock()
            if self.settings()["on"] and self.due(now) and not self.busy(now):
                self.begin()

    # ---- 背景排程 ----
    def start(self) -> None:
        self._thread = threading.Thread(target=self._loop, daemon=True, name="contest-daily")
        self._thread.start()

    def _loop(self) -> None:
        while not self._closing:
            self._wake.clear()
            try:
                self.tick()
            except Exception:  # 一次檢查出錯，不能讓之後每天都不更新
                log.exception("每日更新檢查失敗，稍後再試")
            if not self._closing:
                self._wake.wait(1 if self.active else 20)

    def stop(self) -> None:
        """程式要關閉。更新到一半的，下次開啟時接著做。"""
        self._closing = True
        self._wake.set()
        with self._lock:
            if self.active:
                self.active.stop.set()
                self.active = None
                self._record("paused")
        if self._thread:
            self._thread.join(5)
