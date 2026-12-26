"""避免漏掉競賽：多讀一頁結果、國際競賽目錄、用兩屆紀錄認出例行競賽。"""
from datetime import date, timedelta

import pytest

from contest_radar.config import Settings
from contest_radar.dates import find_deadline
from contest_radar.db import Database
from contest_radar.models import Contest, Plan
from contest_radar.sources import platforms, web

TODAY = date.today()


@pytest.mark.parametrize("text, want", [
    ("報名時間:115/12/15(二)上午 9 時至 116/3/11(四)下午 4 時截止", "2027-03-11"),
    ("報名時間:114 年 11 月 24 日上午 9 時至 112 年 12 月 12 日下午 17 時止", "2025-12-12"),   # 主辦忘了改年份
    ("DEC 27\n2026 Sun\nRegistration Deadline\nFEB 12-13\n2027 Fri-Sat\nHack Day", "2026-12-27"),
    ("Registration Dates\nAugust 10, 2026 12:01am PDT\nRegistration Opens\nSeptember 14, 2026 12:01am PDT\nRegistration Closes", "2026-09-14"),
    ("Info session Dec 5, 2026\nRegistration deadline\nJan 5, 2027", "2027-01-05"),
    ("The hackathon runs Feb 12-13, 2027. Registration deadline: January 20, 2027", "2027-01-20"),
    ("Registration window closed on November 24, 2026.", "2026-11-24"),
])
def test_deadline_layouts(text, want):
    assert str(find_deadline(text).value) == want


@pytest.mark.parametrize("text", ["Finale 9-10 Jan 2027\nRegistration closed\nExplore", "Don't miss the 26 January 2026 deadline! Register here"])
def test_status_words_and_sentences_are_not_schedules(text):
    assert find_deadline(text) is None


def test_second_result_page_is_read(monkeypatch):
    calls = []

    def fake(query, lang, limit, page=1):
        calls.append((query, page))
        return [{"url": f"https://a.tw/{query}/{page}", "title": "t", "text": ""}] if query != "空" else []
    monkeypatch.setattr(web, "_ddgs", fake)
    rows = list(web.run_queries([("zh", "甲"), ("zh", "空")], Settings(tavily_key=""), 10, attempts=1, pages=2))
    assert [r["url"][-3:] for r in rows] == ["甲/1", "甲/2"] and ("空", 2) not in calls


CARD = """<ul class="grid"><li><a href="/c/rocket"></a><span>Science & Engineering</span><span>College freshman–Graduate</span><h3>Rocket Design Competition</h3>
<span>RD</span><span>Rocket Society</span><p>Students design rockets for a national aerospace competition.</p></li>
<li><a href="/c/kids"></a><span>Science</span><span>Grades K–8</span><h3>Kids Rocket Contest</h3><span>KR</span><span>Kids</span><p>Rockets for children.</p></li>
<li><a href="/c/piano"></a><span>Arts & Music</span><span>Grades 9–12</span><h3>Piano Competition</h3><span>PC</span><span>Music House</span><p>Play the piano.</p></li></ul>"""
PAGE = """Rocket Design Competition
Grades
College freshman–Graduate
Next deadline
Closes Feb 19, 2027
Delivery
Hybrid
Runs
Annual
Location
United States
Logistics
Eligible countries
United States
When is the proposal due? The proposal submission window closes on October 31, 2026 at 5:00 p.m.
Team registration opened on June 1, 2026.
"""


class Net:
    def __init__(self):
        self.read = []

    def text(self, url):
        return CARD

    def page(self, url):
        self.read.append(url)
        return "t", PAGE


def test_catalog_reads_only_related_entries_and_the_entry_deadline():
    net = Net()
    rows = list(platforms.beecompete(Plan("", ["space"], [], []), net, None))
    assert net.read == ["https://beecompete.com/c/rocket"]
    r = rows[0]
    assert (r.deadline, r.organizer, r.mode, r.structured) == (date(2026, 10, 31), "Rocket Society", "hybrid", True)
    assert "October 31, 2026" in r.deadline_quote and "可參加國家：United States" in r.eligibility and "Annual" in r.text


def test_two_past_editions_prove_it_is_recurring(tmp_path):
    db = Database(tmp_path / "t.db")
    old = Contest("2025天馬盃無人載具競賽", "https://a.tw/1", "web", ["autonomous"], deadline=TODAY - timedelta(days=500))
    new = Contest("2026天馬盃無人載具競賽", "https://a.tw/2", "web", ["autonomous"], deadline=TODAY - timedelta(days=130))
    once = Contest("2026玄武盃火箭競賽", "https://a.tw/3", "web", ["space"], deadline=TODAY - timedelta(days=130))
    run = db.start_run("x")
    kept = db.siblings([(old, 1), (new, 1), (once, 1)])
    assert [c.name for c, _ in kept] == [old.name, new.name]
    for c, s in kept:
        db.save(c, run, s)
    db.end_run(run, "done")
    rows = db.query(status="recurring") if "status" in Database.query.__kwdefaults__ else []
    left = db._c.execute("SELECT name, recur FROM contests").fetchall()
    assert [tuple(r) for r in left] == [(new.name, 2)], rows
    db.close()


def _run(tmp_path, monkeypatch, req, page, older, *others):
    """跑一次搜尋：搜尋引擎回一頁已截止的競賽（others 是同時找到的其他頁），查前一屆時回 older。"""
    pages = {f"https://a.tw/{i}": x for i, x in enumerate((page, *others))}
    from contest_radar import pipeline
    monkeypatch.setattr(pipeline, "probe", lambda q, lang, cfg, **k: older)
    monkeypatch.setattr(web, "_ddgs", lambda q, lang, limit, page_=1, **k: [{"url": u, "title": x[0], "text": x[1]} for u, x in pages.items()])
    monkeypatch.setattr(pipeline.Fetcher, "open", lambda self, url: (*pages[url], []))
    db = Database(tmp_path / "t.db")
    p = pipeline.Progress(db.start_run("x"))
    pipeline.Runner(db, Settings(ai_provider="none", tavily_key="")).run(req, p)
    rows = [tuple(r) for r in db._c.execute("SELECT name, recur, recur_note FROM contests")]
    db.close()
    assert p.phase == "done", p.message
    return p, rows


CLOSED = TODAY - timedelta(days=90)
PAST = (f"{CLOSED.year}天馬盃無人載具競賽", f"{CLOSED.year}天馬盃無人載具競賽 無人載具 自走車 報名截止：{CLOSED.isoformat()}")


def test_past_contest_is_kept_when_an_earlier_edition_is_found(tmp_path, monkeypatch):
    from contest_radar.pipeline import Request
    p, rows = _run(tmp_path, monkeypatch, Request(domains=["autonomous"], sources=["web"]), PAST, [f"{CLOSED.year - 1}天馬盃無人載具競賽 - 比賽 - 獎金獵人"])
    assert p.phase == "done" and [r[:2] for r in rows] == [(PAST[0], 2)] and str(CLOSED.year - 1) in rows[0][2]


def test_named_search_says_closed_instead_of_not_found(tmp_path, monkeypatch):
    from contest_radar.pipeline import Request
    p, rows = _run(tmp_path, monkeypatch, Request(text="天馬盃無人載具競賽", sources=["web"]), PAST, ["別的競賽"])
    assert not rows and len(p.warnings) == 1 and f"已在 {CLOSED.isoformat()} 截止" in p.warnings[0]


def test_topic_like_name_that_already_closed_is_explained(tmp_path, monkeypatch):
    """「2026通訊大賽」會當成主題搜尋；同名的那一場已截止時要說明，不能只給一堆相關競賽。"""
    from contest_radar.pipeline import Request
    page = (f"{CLOSED.year} 通訊大賽", f"{CLOSED.year} 通訊大賽 通訊 5G 競賽 報名截止：{CLOSED.isoformat()}")
    p, rows = _run(tmp_path, monkeypatch, Request(text=f"{CLOSED.year}通訊大賽", sources=["web"]), page, ["別的競賽"])
    assert not rows and any(f"已在 {CLOSED.isoformat()} 截止" in w for w in p.warnings)


def test_closed_note_is_added_when_other_contests_are_listed(tmp_path, monkeypatch):
    from contest_radar.pipeline import Request
    end = TODAY + timedelta(days=40)
    page = (f"{CLOSED.year} 通訊大賽", f"{CLOSED.year} 通訊大賽 通訊 5G 競賽 報名截止：{CLOSED.isoformat()}")
    other = (f"{end.year}電路設計競賽", f"{end.year}電路設計競賽 通訊 電路 電子 競賽 報名截止：{end.isoformat()}")
    p, rows = _run(tmp_path, monkeypatch, Request(text=f"{CLOSED.year}通訊大賽", sources=["web"]), page, ["別的競賽"], other)
    assert [r[0] for r in rows] == [other[0]] and any(f"已在 {CLOSED.isoformat()} 截止" in w for w in p.warnings)


@pytest.mark.parametrize("yearly", ["", "每年舉辦一次。"])
def test_news_without_a_date_does_not_look_open(tmp_path, monkeypatch, yearly):
    """獎金獵人寫明已截止，頒獎新聞卻沒寫日期：不能只留下新聞，顯示成「截止日未確認」。"""
    from contest_radar.pipeline import Request
    page = (f"{CLOSED.year} 通訊大賽", f"{CLOSED.year} 通訊大賽 通訊 5G 競賽 報名截止：{CLOSED.isoformat()}")
    news = (f"{CLOSED.year}通訊大賽 國際賽 10 強團隊", f"{CLOSED.year}通訊大賽 通訊 5G 競賽 團隊 作品介紹。{yearly}")
    p, rows = _run(tmp_path, monkeypatch, Request(text=f"{CLOSED.year}通訊大賽", sources=["web"]), page, ["別的競賽"], news)
    db = Database(tmp_path / "t.db")
    listed, everything = db.query(status="open"), db.query(status="all")
    db.close()
    assert not listed
    if yearly:
        assert [c["deadline"] for c in everything] == [CLOSED.isoformat()]
    else:
        assert not everything and any(f"已在 {CLOSED.isoformat()} 截止" in w for w in p.warnings)
