"""本機網頁 API。只給本機瀏覽器使用。"""
from __future__ import annotations

import asyncio
import csv
import hashlib
import io
import re
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Query, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, BeforeValidator, Field

from . import ai, feedback
from .config import Settings
from .daily import TIME, Daily
from .db import Database
from .domains import BY_KEY, DOMAINS
from .pipeline import Request, Runner
from .sources import BY_KEY as SOURCE_BY_KEY
from .sources import SOURCES

STATIC = Path(__file__).parent / "static"
# Windows 判斷檔案類型時會看登錄檔。被別的軟體改過的電腦會把 .js 當成純文字，瀏覽器就不執行，整個畫面都不能按。
_MIME = {".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml"}
LOCAL = {"127.0.0.1", "localhost", "[::1]", "::1"}
RECUR = {2: "歷年舉辦", 1: "可能例行舉辦"}
Status = Literal["open", "soon", "next", "closed", "all"]
Sort = Literal["deadline", "match", "new"]
MODES = {"online": "線上", "onsite": "實體", "hybrid": "線上與實體"}


def _clean(s):
    """剪貼時可能帶入半個表情符號，無法存檔也無法回傳。"""
    return s.encode("utf-8", "replace").decode() if isinstance(s, str) else s


Text = Annotated[str, BeforeValidator(_clean)]
Id = Annotated[int, Field(ge=0, le=2**63 - 1)]   # SQLite 整數上限


class RunBody(BaseModel):
    text: Text = Field("", max_length=300)
    domains: list[str] = Field(default_factory=list, max_length=len(DOMAINS))
    sources: list[str] = Field(default_factory=list, max_length=len(SOURCES))
    region: Literal["all", "tw", "intl"] = "all"
    use_ai: bool = True


class FlagBody(BaseModel):
    starred: bool | None = None
    hidden: bool | None = None


class FeedbackBody(BaseModel):
    kind: Literal[tuple(feedback.KINDS)]  # type: ignore[valid-type]
    reason: Literal[("", *feedback.REASONS)] = ""  # type: ignore[valid-type]
    text: Text = Field("", max_length=500)
    contest_id: Id | None = None
    run_id: Id | None = None
    attach: bool = True   # 附上版本與搜尋條件


class DailyBody(BaseModel):
    on: bool
    time: str = Field("08:00", pattern=TIME)
    ai: bool | None = None   # None：免費的 AI 照用，依用量計費的不用


def create_app(cfg: Settings, db: Database | None = None) -> FastAPI:
    db = db or Database(cfg.db_path)
    runner = Runner(db, cfg)
    daily = Daily(db, runner)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        daily.start()
        yield
        await asyncio.to_thread(daily.stop)
        if runner.current:
            runner.current.stop.set()

    app = FastAPI(title="競賽雷達", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.state.runner = runner

    @app.middleware("http")
    async def local_only(request, call_next):
        # Host 檢查擋 DNS rebinding；Origin 檢查擋其他網站代發請求。
        try:
            host = urlsplit(f"//{request.headers.get('host', '')}").hostname
            origin = request.headers.get("origin")
            foreign = origin is not None and (urlsplit(origin).netloc != request.headers.get("host"))
        except ValueError:
            host, foreign = None, True
        if host not in LOCAL or (request.method not in ("GET", "HEAD") and foreign):
            return JSONResponse({"detail": "只接受本機請求"}, 403)
        r = await call_next(request)
        r.headers["Content-Security-Policy"] = (
            "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; "
            "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
        r.headers["X-Content-Type-Options"] = "nosniff"
        r.headers["Referrer-Policy"] = "no-referrer"
        r.headers.setdefault("Cache-Control", "no-cache")
        path = Path(request.url.path)
        if path.parts[1:2] == ("static",) and path.suffix in _MIME and r.status_code < 400:
            r.headers["Content-Type"] = _MIME[path.suffix]
        return r

    @app.get("/api/meta")
    def meta():
        engine, status = ai.get_engine(cfg)
        return {"domains": [{"key": d.key, "label": d.label} for d in DOMAINS],
                "sources": [{"key": s.key, "label": s.label, "group": s.group, "note": s.note} for s in SOURCES],
                "ai": {"ready": engine is not None, "status": status, "paid": bool(engine and engine.paid)}, "daily": daily.status(),
                "search": "Tavily" if cfg.tavily_key else "免金鑰搜尋", "runs": db.runs(),
                "feedback": {"kinds": feedback.KINDS, "reasons": feedback.REASONS, "count": len(db.feedback())}}

    @app.post("/api/runs", status_code=202)
    def start(body: RunBody):
        bad = [d for d in body.domains if d not in BY_KEY] + [s for s in body.sources if s not in SOURCE_BY_KEY]
        if bad:
            raise HTTPException(422, f"沒有這個領域或來源：{'、'.join(bad)[:100]}")
        p = runner.start(Request(body.text, body.domains, body.sources, body.region, body.use_ai))
        if p is None:
            raise HTTPException(409, "已有搜尋正在進行，請先停止或等它完成")
        return p.snapshot()

    @app.get("/api/runs/current")
    def current():
        return runner.current.snapshot() if runner.current else None

    @app.post("/api/runs/current/stop")
    def stop():
        if runner.current:
            runner.current.stop.set()
        return {"ok": True}

    @app.get("/api/daily")
    def daily_status():
        return daily.status()

    @app.put("/api/daily")
    def set_daily(body: DailyBody):
        daily.save(body.on, body.time, body.ai)
        return daily.status()

    def listing(run, domain, source, region, status, starred, hidden, q, sort):
        return db.query(run=run, domains=[d for d in domain if d in BY_KEY], source=source, region=region, status=status,
                        starred=starred, hidden=hidden, q=q, sort=sort)

    @app.get("/api/contests")
    def contests(run: Id | None = None, domain: list[str] = Query(default=[]), source: str = "", region: str = "",
                 status: Status = "open", starred: bool = False, hidden: bool = False, q: str = Query("", max_length=100),
                 sort: Sort = "deadline"):
        return listing(run, domain, source, region, status, starred, hidden, q, sort)

    @app.patch("/api/contests/{cid}")
    def flag(cid: Id, body: FlagBody):
        if not db.flag(cid, body.starred, body.hidden):
            raise HTTPException(404, "找不到這場競賽")
        return {"ok": True}

    @app.get("/api/contests/{cid}/deadline.ics")
    def ics(cid: Id):
        rows = db.query(cid=cid)
        if not rows or not rows[0]["deadline"]:
            raise HTTPException(404, "這場競賽沒有已確認的截止日")
        return Response(make_ics(rows[0]), media_type="text/calendar; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="contest-{cid}.ics"'})

    @app.get("/api/export.csv")
    def export(run: Id | None = None, domain: list[str] = Query(default=[]), source: str = "", region: str = "",
               status: Status = "open", starred: bool = False, hidden: bool = False, q: str = Query("", max_length=100),
               sort: Sort = "deadline"):
        out = io.StringIO()
        w = csv.writer(out)
        w.writerow(["競賽名稱", "領域", "報名截止", "截止日原文", "各組截止日", "活動開始", "活動結束", "主辦", "資格", "獎金", "地點", "方式", "例行性", "例行依據", "摘要", "網址"])
        for r in listing(run, domain, source, region, status, starred, hidden, q, sort):
            w.writerow([_cell(x) for x in (
                r["name"], "、".join(BY_KEY[d].label for d in r["domains"] if d in BY_KEY), r["deadline"], r["deadline_quote"],
                "；".join(f"{group} {day}" for day, group in r["rounds"]),
                r["event_start"], r["event_end"], r["organizer"], r["eligibility"], r["prize"], r["location"],
                MODES.get(r["mode"], ""), RECUR.get(r["recur"], ""), r["recur_note"], r["summary"], r["url"])])
        return Response("\ufeff" + out.getvalue(), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="contests-{date.today()}.csv"'})

    @app.post("/api/feedback", status_code=201)
    def add_feedback(body: FeedbackBody):
        text = body.text.strip()
        if not text and not body.reason:
            raise HTTPException(422, "請寫下你的回饋")
        row = {"kind": body.kind, "reason": body.reason, "text": text, "name": "", "url": "", "deadline": None}
        if body.contest_id is not None:
            found = db.query(cid=body.contest_id)
            if not found:
                raise HTTPException(404, "找不到這場競賽")
            row |= {k: found[0][k] for k in ("name", "url", "deadline")}
        extra = None
        if body.attach:
            now = runner.current.snapshot() if runner.current else None
            run = now if now and body.run_id in (None, now["run_id"]) else None
            past = next((r for r in db.runs() if r["id"] == (body.run_id or (run or {}).get("run_id"))), None)
            extra = feedback.environment(run["engine"] if run else ai.get_engine(cfg)[1], past["query"] if past else "", run)
        row["body"] = feedback.compose(row, extra)
        db.add_feedback(row)
        return {"body": row["body"], "issue_url": feedback.issue_url(feedback.repo(cfg), row, row["body"])}

    @app.get("/api/feedback.csv")
    def feedback_csv():
        out = io.StringIO()
        w = csv.writer(out)
        w.writerow(["時間", "類型", "哪裡有誤", "內容", "競賽", "網址", "當時顯示的截止日", "完整文字"])
        for r in db.feedback():
            w.writerow([_cell(x) for x in (r["created"], feedback.KINDS.get(r["kind"], r["kind"]), r["reason"], r["text"], r["name"], r["url"], r["deadline"], r["body"])])
        return Response("\ufeff" + out.getvalue(), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="feedback-{date.today()}.csv"'})

    @app.get("/")
    def index():
        return FileResponse(STATIC / "index.html", media_type="text/html")

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app


def _cell(v) -> str:
    """避免試算表把外部文字當成公式執行。"""
    s = str(v or "")
    return "'" + s if re.match(r"[\s\u200b\ufeff]*[=+\-@＝＋－＠]|[\t\r]", s) else s


def make_ics(r: dict) -> str:
    def esc(s: str) -> str:
        return re.sub(r"([\\;,])", r"\\\1", s).replace("\r", "").replace("\n", "\\n")

    def fold(line: str) -> str:
        out, cur = [], ""
        for ch in line:
            if len((cur + ch).encode()) > 73:
                out.append(cur)
                cur = " "
            cur += ch
        return "\r\n".join([*out, cur])

    due = min(date.fromisoformat(r["deadline"]), date.max - timedelta(days=1))
    uid = hashlib.sha256(r["url"].encode()).hexdigest()[:24]
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Contest Radar//ZH-TW", "BEGIN:VEVENT", f"UID:{uid}@contest-radar",
             f"DTSTAMP:{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}", f"DTSTART;VALUE=DATE:{due:%Y%m%d}",
             f"DTEND;VALUE=DATE:{due + timedelta(days=1):%Y%m%d}", f"SUMMARY:{esc('報名截止：' + r['name'])}",
             f"DESCRIPTION:{esc(r['summary'] + chr(10) + r['url'])}", f"URL:{''.join(r['url'].split())}",
             "BEGIN:VALARM", "ACTION:DISPLAY", "TRIGGER:-P7D", "DESCRIPTION:7 天後截止報名", "END:VALARM", "END:VEVENT", "END:VCALENDAR"]
    return "\r\n".join(fold(x) for x in lines) + "\r\n"
