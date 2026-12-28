"""命令列：serve 開啟網頁、search 直接搜尋、update 更新一次、doctor 檢查環境。"""
from __future__ import annotations

import argparse
import logging
import socket
import sqlite3
import sys
import threading
import time
import webbrowser
from datetime import datetime

import httpx

from . import ai
from .config import Settings
from .daily import Daily
from .db import Database
from .domains import BY_KEY
from .net import printable
from .pipeline import Progress, Request, Runner
from .sources import SOURCES


def busy(port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def running(url: str) -> bool:
    """占用連接埠的是不是另一個競賽雷達。"""
    try:
        return "競賽雷達" in httpx.get(url, timeout=3, trust_env=False).text
    except httpx.HTTPError:
        return False


def _serve(a: argparse.Namespace) -> int:
    import uvicorn

    from .app import create_app
    url = f"http://127.0.0.1:{a.port}"
    if busy(a.port):
        if running(url):
            print(f"競賽雷達已經在執行：{url}")
            if not a.no_browser:
                webbrowser.open(url)
            return 0
        print(f"連接埠 {a.port} 被其他程式占用。請改用別的，例如：uv run python -m contest_radar serve --port {a.port + 1}")
        return 1
    app = create_app(Settings())  # 先準備好清單再開瀏覽器：更新程式後第一次開啟要重新整理一陣子
    print(f"競賽雷達：{url}（按 Ctrl+C 結束）")
    if not a.no_browser:
        threading.Timer(1.2, webbrowser.open, [url]).start()
    uvicorn.run(app, host="127.0.0.1", port=a.port, log_level="warning")
    return 0


def say(*parts, **k) -> None:
    """印出內容。競賽名稱等文字來自網頁，先拿掉終端機會當成指令的字元。"""
    print(*(printable(str(p)) for p in parts), **k)


def _search(a: argparse.Namespace) -> int:
    cfg = Settings()
    db = Database(cfg.db_path)
    p = Progress(db.start_run(a.text or "命令列搜尋"))
    Runner(db, cfg).run(Request(a.text, a.domain, a.source, a.region, not a.no_ai), p)
    say(f"AI：{p.engine}")
    for s in p.sources.values():
        say(f"  {s['label']}：{s['count']} 筆{'，' + s['error'] if s['error'] else ''}")
    for w in p.warnings:
        say("注意：", w)
    rows = db.query(run=p.run_id, sort="match", limit=a.limit)
    for r in rows:
        left = f"剩 {r['days_left']} 天" if r["days_left"] is not None else "截止日未確認"
        say(f"\n{r['name']}\n  {r['deadline'] or '-'}（{left}）  {'、'.join(BY_KEY[d].label for d in r['domains'])}\n  {r['url']}")
    say(f"\n{p.message}，列出 {len(rows)} 筆")
    return 0 if p.phase == "done" else 1


def _update(_: argparse.Namespace) -> int:
    """做一次每日更新。給想在網頁沒開時也更新的人，搭配系統的工作排程使用。"""
    cfg = Settings()
    db = Database(cfg.db_path)
    daily = Daily(db, Runner(db, cfg))
    if daily.busy(datetime.now()):
        say("競賽雷達正在更新，這次不重複執行。")
        return 0
    daily.begin()
    p, said = daily.active, ""
    try:
        while daily.active:
            if p.message != said:
                said = p.message
                say(said, flush=True)
            time.sleep(0.2)
            daily.tick()
    except KeyboardInterrupt:
        daily.stop()
        say("已中斷，先前找到的結果已保留。")
        return 130
    for w in p.warnings:
        say("注意：", w)
    last, rows = daily.status()["last"], daily.fresh()
    if last["state"] != "done":
        say(f"更新沒有完成：{last['message'] or p.message}")
        return 1
    say(f"更新完成，新發現 {len(rows)} 場")
    for r in rows:
        say(f"  {r['deadline'] or '截止日未確認'}  {r['name']}\n    {r['url']}")
    return 0


def _doctor(_: argparse.Namespace) -> int:
    cfg = Settings()
    print("AI 引擎：", ai.get_engine(cfg)[1])
    print("網頁搜尋：", "Tavily（官方 API）" if cfg.tavily_key else "免金鑰搜尋（可能被限流）")
    print("YouTube：", "官方 Data API" if cfg.youtube_key else "透過搜尋引擎")
    print("資料庫：", cfg.db_path)
    return 0


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    ap = argparse.ArgumentParser(prog="contest-radar", description="搜尋工程與科技競賽")
    sub = ap.add_subparsers(dest="cmd")
    s = sub.add_parser("serve", help="開啟網頁介面（預設）")
    s.add_argument("--port", type=int, default=8765)
    s.add_argument("--no-browser", action="store_true")
    f = sub.add_parser("search", help="在終端機搜尋")
    f.add_argument("text", nargs="?", default="")
    f.add_argument("-d", "--domain", action="append", default=[], choices=list(BY_KEY))
    f.add_argument("-s", "--source", action="append", default=[], choices=[x.key for x in SOURCES])
    f.add_argument("-r", "--region", default="all", choices=["all", "tw", "intl"])
    f.add_argument("--no-ai", action="store_true")
    f.add_argument("--limit", type=int, default=30)
    sub.add_parser("update", help="更新一次全部領域，並列出新發現的競賽")
    sub.add_parser("doctor", help="檢查 AI 與金鑰設定")
    a = ap.parse_args()
    if a.cmd is None:
        a = ap.parse_args(["serve"])
    try:
        return {"serve": _serve, "search": _search, "update": _update, "doctor": _doctor}[a.cmd](a)
    except sqlite3.OperationalError as e:
        if "locked" not in str(e):
            raise
        print("另一個視窗正在使用或整理競賽清單。請等它完成（多半不到一分鐘）再試一次。")
        return 1
