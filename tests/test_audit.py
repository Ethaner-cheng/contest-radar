"""2026-12-23 全面檢查時找到的問題。每一項在修正前都會失敗。"""
import threading
from datetime import date, datetime, timedelta

import httpx
import pytest

from contest_radar import db as db_mod
from contest_radar import domains, pipeline
from contest_radar.config import Settings
from contest_radar.dates import find_deadline
from contest_radar.db import Database, clean_name, norm_name
from contest_radar.domains import BY_KEY, classify, looks_like_contest
from contest_radar.models import Contest, Plan, RawItem
from contest_radar.net import Fetcher, FetchError
from contest_radar.pipeline import Progress, Request, Runner, build_plan, from_rules, region_of
from contest_radar.sources import Source, platforms, web

SOON = date.today() + timedelta(days=30)


# ---- 日期 ----
def test_yearless_date_uses_the_year_written_elsewhere():
    """後面的「12/31 截止」不能被中間的 2027/01/15 帶成 2027 年，否則會讓人以為還有一年。"""
    text = "線上報名: 即日起至 2026/12/31 (四) 15:00 止\n初賽交件: 至 2027/01/15 止\n步驟一:填寫線上報名表單 (12/31 15:00 截止)"
    assert find_deadline(text).value == date(2026, 12, 31)


def test_year_from_posting_date_is_not_replaced_by_last_years_date():
    text = "即日起開放報名!(03/11收件截止)\n去年 2026/03/11 收件的作品集"
    assert find_deadline(text, since=date(2026, 12, 1)).value == date(2027, 3, 11)


# ---- 名稱與合併 ----
@pytest.mark.parametrize("title,name", [
    ("【競賽宣傳】2027 Coding101大學軟體創作競賽，歡迎踴躍報名！ - 中原大學", "2027 Coding101大學軟體創作競賽"),
    ("【訊息轉發】2027經濟部第三屆智慧創新大賞(Best AI Awards)即日起開放報名!(03/11收件截止)", "2027經濟部第三屆智慧創新大賞"),
    ("第21屆抗震大作戰 開始報名囉 這是一場追求結構設計與耐震的精采賽事", "第21屆抗震大作戰"),
    ("Student Competitions – IEEE SoutheastCon 2027", "Student Competitions – IEEE SoutheastCon 2027"),
    ("某中心 - 【活動轉發】 2027 全國創意與智慧科技競賽", "2027 全國創意與智慧科技競賽"),
    ("第一屆 《大王盃》大專院校創意設計競賽 - 比賽 - 獎金獵人", "第一屆 《大王盃》大專院校創意設計競賽"),
    ("競賽內容 · EBiM-SN 2027", "EBiM-SN 2027"),
    ("Registration Starts 9/212027台灣盃火箭競賽", "2027台灣盃火箭競賽"),
    ("的2026大專校院資訊應用服務創新競賽", "2026大專校院資訊應用服務創新競賽"),
    ("2027智慧創新大賞徵件中!今年聚焦AI自主決策 歷屆團隊獲投金額達1.9億", "2027智慧創新大賞"),
])
def test_announcement_words_are_not_the_name(title, name):
    assert clean_name(title) == name


@pytest.mark.parametrize("a,b", [
    ("2027 全國創意與智慧科技競賽暨 AI 協作挑戰賽", "2027 全國創意與智慧科技競賽暨AI協作挑戰賽"),
    ("2027 全國創意與智慧科技競賽", "2027 全國創意與智慧科技競賽暨 AI 協作挑戰賽"),
    ("第三屆智慧創新大賞", "2027經濟部第三屆智慧創新大賞"),
    ("加入台積 - 2027 TSMC IT CareerHack ★ 快來報名~台", "2027 TSMC IT CareerHack 台積電校園黑客松"),
    ("ASME Student Design Competition", "ASME Student Design Competition (SDC)"),
    ("2027 Coding101大學軟體創作競賽", "Coding101 >2027 - 競賽資訊"),
    ("2026-2027 FIRST 機器人大賽", "2026‐2027 FIRST機器人大賽"),
    ("EBiM-SN 2027 · 具身雙臂機器人競賽", "EBiM-SN 2027 台灣大專院校機器人競賽"),
    ("EBiM-SN 2027 · 具身雙臂機器人競賽", "競賽內容 · EBiM-SN 2027"),
    ("大學校院積體電路(IC)設計競賽", "大學校院積體電路 (IC)設計競賽-競賽時程"),
    ("2026年技職盃黑客松競賽", "國立高雄科技大學-2026技職盃黑客松競賽"),
])
def test_same_contest_written_differently_is_one_entry(a, b):
    for first, second in ((a, b), (b, a)):
        d = Database(":memory:")
        d.save(Contest(first, "https://a.tw/1", "web", ["ai"]))
        d.save(Contest(second, "https://b.tw/1", "web", ["ai"]))
        assert len(d.query(status="all")) == 1, (first, second)
        d.close()


@pytest.mark.parametrize("a,b", [
    ("第三屆智慧創新大賞", "第四屆經濟部智慧創新大賞"), ("第3屆程式競賽", "第3屆高中程式競賽"), ("2027 Coding101大學軟體創作競賽", "2027 Coding102大學軟體創作競賽"),
    ("2026 Coding101大學軟體創作競賽", "Coding101 2027 競賽資訊"), ("2027 FIRST 機器人大賽", "2027 ROBOCON 機器人大賽"), ("AI 協作挑戰賽", "2027 全國創意與智慧科技競賽暨 AI 協作挑戰賽"),
])
def test_new_matching_rules_do_not_join_different_contests(a, b):
    d = Database(":memory:")
    d.save(Contest(a, "https://a.tw/1", "web", ["ai"]))
    d.save(Contest(b, "https://b.tw/1", "web", ["ai"]))
    assert len(d.query(status="all")) == 2
    d.close()


def test_old_duplicates_are_joined_once_after_rules_change(tmp_path):
    path = tmp_path / "x.db"
    d = Database(path)
    keep = d.save(Contest("加入台積 共創奇蹟 CareerHack 快", "https://facebook.com/x/posts/1", "facebook", ["ai"]))
    d.save(Contest("完全不同的火箭競賽", "https://b.tw/1", "web", ["ai"], deadline=SOON))
    d._c.execute("INSERT INTO contests(name,norm,year,url,first_seen,last_seen,deadline) VALUES('2027 TSMC IT CareerHack 台積電校園黑客松',?,2027,'https://t.tw/1','x','x',?)",
                 (norm_name("2027 TSMC IT CareerHack 台積電校園黑客松"), SOON.isoformat()))
    d._c.execute("INSERT INTO links(url,contest_id,source) VALUES('https://t.tw/1',last_insert_rowid(),'web')")
    d._c.execute("UPDATE contests SET name='加入台積 - 2027 TSMC IT CareerHack', norm=?, year=2027 WHERE id=?", (norm_name("加入台積 - 2027 TSMC IT CareerHack"), keep))
    d._c.execute("PRAGMA user_version=0")
    d._c.commit()
    d.close()
    d = Database(path)
    rows = d.query(status="all")
    assert sorted(r["name"] for r in rows) == ["2027 TSMC IT CareerHack 台積電校園黑客松", "完全不同的火箭競賽"]
    joined = next(r for r in rows if "CareerHack" in r["name"])
    assert len(joined["links"]) == 2 and joined["url"] == "https://t.tw/1" and joined["deadline"] == SOON.isoformat()
    d.close()


def test_entries_that_become_alike_later_are_joined_after_a_search():
    d = Database(":memory:")
    a = d.save(Contest("2027 衛星設計競賽", "https://a.tw/1", "web", ["space"], deadline=SOON))
    b = d.save(Contest("某某論壇徵件", "https://b.tw/1", "web", ["space"], deadline=SOON))
    assert a != b
    d._c.execute("UPDATE contests SET name='2027 衛星設計競賽', norm=?, year=2027 WHERE id=?", (norm_name("2027 衛星設計競賽"), b))
    d.end_run(d.start_run("x"), "done")
    assert len(d.query(status="all")) == 1
    d.close()


def test_old_news_entries_are_cleared_after_a_search(as_of):
    as_of(2026, 12, 26)
    d = Database(":memory:")
    news = "台電明年甄選維修大軍584名 1月5日起報名"
    d.save(Contest(news, "https://a.tw/1", "web", ["electrical"]))
    d.flag(d.save(Contest("某公司招考雇員公告", "https://a.tw/2", "web", ["electrical"])), True, None)
    d.save(Contest("2027 衛星設計競賽", "https://a.tw/3", "web", ["space"]))
    d.end_run(d.start_run("x"), "done")
    assert len(names := [r["name"] for r in d.query(status="all")]) == 2 and news not in names  # 收藏的不動
    d.close()


def test_renamed_old_entry_keeps_its_own_year(tmp_path):
    """舊資料改名後年份仍是空的，會被併到別屆。"""
    path = tmp_path / "x.db"
    d = Database(path)
    d.save(Contest("2025 台灣盃火箭競賽", "https://a.tw/1", "web", ["space"]))
    late = d.save(Contest("某某公告", "https://b.tw/1", "youtube", ["space"]))
    d._c.execute("UPDATE contests SET name='Registration Starts 9/212027台灣盃火箭競賽', norm='921台灣盃火箭競賽', year=NULL WHERE id=?", (late,))
    d._c.commit()
    d.close()
    d = Database(path)
    assert sorted((r["name"], r["year"]) for r in d._c.execute("SELECT name, year FROM contests")) == [("2025 台灣盃火箭競賽", 2025), ("2027台灣盃火箭競賽", 2027)]
    d.close()


def test_page_titles_like_schedule_get_the_contest_name():
    body = "競賽介紹／辦法\n競賽消息\n競賽時程\n大學校院積體電路(IC)設計競賽\n半導體 晶片 報名"
    c = from_rules(RawItem("web", "https://ic.example.tw/cp?n=1", "競賽時程"), "競賽時程", body)
    assert c.name == "大學校院積體電路(IC)設計競賽"
    c = from_rules(RawItem("web", "https://www.aero.example/dates", "Key Dates"), "Key Dates", "The aerospace competition publishes all of its deadlines on this page, so please come back later for the aerospace challenge.")
    assert c.name == "Key Dates (aero.example)"  # 找不到名稱時，至少看得出是哪個網站


@pytest.mark.parametrize("title,body,name", [
    ("ASME", "2027 國研盃智慧機械競賽\n機械 機構設計", "2027 國研盃智慧機械競賽"),
    ("USACO", "USA Computing Olympiad\nOn-Line Contests\nprogramming contest algorithms", "USACO"),
])
def test_short_titles_only_change_to_a_real_name(title, body, name, as_of):
    as_of(2026, 12, 26)
    assert from_rules(RawItem("web", "https://a.example/1", title), title, body, True).name == name


# ---- 分類 ----
@pytest.mark.parametrize("title,text", [
    ("第十屆劇本改編獎", "可使用 AI 工具輔助。使用生成式 AI 者須揭露。作品如經 AI 生成須註明。AI 使用聲明書"),
    ("全國單字競賽", "採線上 AI 監考。設備要求：線上AI監考。"),
    ("神岡公益馬拉松", "晶片押金一百元。計時晶片。樂活晶片計時。晶片賽後退還。晶片押金可捐贈。計時晶片遺失"),
    ("第八屆Taipei Morning Summer半程馬拉松", "拋棄式晶片，免押金。內含晶片。互換晶片失格。無晶片不計時。晶片黏貼在號碼布。多晶片無效"),
    ("古典詩創作獎徵選", "請以WORD程式繕打。附件請用 WORD 程式繕打"),
])
def test_usage_rules_are_not_a_topic(title, text):
    assert classify(title, text) == []


@pytest.mark.parametrize("other,count", [(date(2026, 12, 31), 1), (date(2026, 11, 30), 2), (None, 2)])
def test_name_without_a_year_joins_only_on_the_same_deadline(other, count):
    pair = [Contest("EBiM-SN 2027 · 具身雙臂機器人競賽", "https://a.tw/1", "web", ["robotics"], deadline=date(2026, 12, 31), deadline_quote="x"),
            Contest("EBiM-SN 競賽", "https://b.tw/1", "web", ["robotics"], deadline=other, deadline_quote="x")]
    for order in (pair, pair[::-1]):
        d = Database(":memory:")
        for c in order:
            d.save(c)
        assert len(d.query(status="all")) == count, (order[0].name, other)
        d.close()


def test_web_address_is_not_evidence_of_a_topic():
    page = "報名網站：zorv.org.tw/esa/home/entry 或 https://zorv.org.tw/esa/rules 洽詢 esa@zorv.org.tw"
    assert classify("優良電影劇本 徵件", page) == []
    assert "space" in classify("學生設計徵件", "由 ESA 主辦，ESA 專家評審。詳見 https://a.tw/x")


@pytest.mark.parametrize("words", ["Node.js/Python", "Vue.js/React.js", "ASP.NET/C#", "Microsoft.NET", "CI/CD", "TCP/IP"])
def test_technology_name_is_not_a_web_address(words):
    assert domains._ADDRESS.sub(" ", f"使用 {words} 開發") == f"使用 {words} 開發"


def test_small_model_cannot_remove_a_listed_contest(tmp_path, monkeypatch):
    """平台上寫明截止日的徵件，本機小模型說「不是競賽」也不刪；一般網頁照刪。"""
    class Engine:
        paid, name, workers = False, "假", 1

        def ask(self, system, prompt, schema, max_tokens):
            return schema(is_contest=False, name="", organizer="", domains=[], deadline=None, deadline_quote=None,
                          eligibility="", prize="", location="", mode="", summary="")
    monkeypatch.setattr(pipeline.ai, "get_engine", lambda cfg: (Engine(), "假"))
    monkeypatch.setattr(pipeline, "SOURCE_BY_KEY", {})
    db = Database(tmp_path / "x.db")
    p = Progress(db.start_run("x"))
    due = date.today() + timedelta(days=20)
    rows = [Contest("微觀之眼 影像", "https://bhuntr.com/tw/competitions/1", "bhuntr", ["semiconductor"], deadline=due, deadline_quote="x"),
            Contest("微觀展覽 影像", "https://a.tw/1", "web", ["semiconductor"], deadline=due, deadline_quote="x")]
    for c in rows:
        db.save(c, p.run_id, 1)
    Runner(db, Settings())._enrich(Engine(), [(1, c, "內文") for c in rows], build_plan(Request(), None, date.today(), lambda *a: None), date.today(), p)
    assert [r["name"] for r in db.query(status="all")] == ["微觀之眼 影像"]
    db.close()


def test_entry_category_written_once_is_enough():
    page = "首獎10萬元。徵件類別包括 包裝設計｜機電工程設計｜環境教育"
    assert "mechatronics" in classify("環境關懷友善設計競賽", page, broad=True)
    assert classify("環境關懷友善設計競賽", "首獎10萬元。聯絡人：電機工程系 王老師", broad=True) == []


def test_real_topics_still_count():
    assert "ai" in classify("國道創意競賽", "利用 AI 技術分析車流。期望運用人工智慧預測事故")
    assert "space" in classify("衛星影像創作競賽", "")
    assert "programming" in classify("應用開發競賽", "程式設計與程式除錯")


def test_social_posts_need_a_contest_in_the_title(as_of):
    as_of(2026, 12, 26)
    text = "2027 火箭競賽 報名截止 衛星 太空"
    assert from_rules(RawItem("youtube", "https://youtube.com/watch?v=1", "華航月曆放787新機", text, fetchable=False), "華航月曆放787新機", text) is None
    assert from_rules(RawItem("youtube", "https://youtube.com/watch?v=2", "2027 火箭競賽", text, fetchable=False), "2027 火箭競賽", text)


def test_after_the_fact_news_is_not_a_contest():
    assert not looks_like_contest("(中央社記者某某台北6日電)數發部辦理創新賽徵件競賽", "競賽 競賽 報名")
    assert not looks_like_contest("數發部徵件競賽,6組團隊獲得優勝", "競賽 競賽 報名")
    assert not looks_like_contest("起薪有望破4萬元!台電2027僱員招考逾500人 1月5日開放報名", "競賽 競賽 報名")
    assert not looks_like_contest("台電明年甄選維修大軍584名 1月5日起報名", "競賽 競賽 報名")
    assert looks_like_contest("2027 企業徵才黑客松競賽 開放報名", "競賽 報名")
    assert not looks_like_contest("2027 Conference", "Call for papers. Call for Papers. A competition is held.")
    assert looks_like_contest("Cybersecurity Games & Conference", "The largest student-run competition. All competitions are open.")


@pytest.mark.parametrize("title,url,text,where,want", [
    ("武汉黑客松", "https://luma.com/a", "", "", "intl"),
    ("重庆跨年 AI 黑客松", "https://hack.example/a", "", "", "intl"),
    ("2026粵港澳大灣區機器人大賽", "https://x.com/a/status/1", "", "", "intl"),
    ("機器人競賽", "https://a.edu.hk/1", "", "", "intl"),
    ("ロボット競技会 ハッカソン", "https://a.example/1", "", "", "intl"),
    ("機器人黑客松", "https://luma.com/b", "", "Shanghai, China", "intl"),
    ("機器人黑客松", "https://luma.com/b", "", "Taipei City, Taiwan", "tw"),
    ("2027 火箭競賽", "https://rocket.org/1", "報名辦法", "", "tw"),
    ("Taiwan Defense Hackathon", "https://tdth.example", "", "", "tw"),
])
def test_chinese_text_does_not_mean_taiwan(title, url, text, where, want):
    assert region_of(RawItem("luma", url, title, text, structured=True, location=where), text) == want


# ---- 來源涵蓋 ----
def test_every_domain_gets_its_turn_on_social_sites(monkeypatch):
    seen = set()
    for n in range(7):
        focus = list(BY_KEY)[n::7]
        plan = build_plan(Request(focus=focus), None, date(2026, 12, 23), print)
        assert plan.social == focus and any(BY_KEY[focus[0]].term_en in t for t in web.social_terms(plan))
        seen |= set(plan.social)
    assert seen == set(BY_KEY)
    # 使用者自己搜尋全部領域時沒有 focus，改成每天換一批
    days = [build_plan(Request(), None, date(2026, 12, 1) + timedelta(days=n), print).social for n in range(21)]
    assert {d for day in days for d in day} == set(BY_KEY)


def test_five_chosen_domains_are_all_searched_on_social_sites():
    plan = build_plan(Request(domains=["space", "drones", "defense", "energy", "materials"]), None, date(2026, 12, 23), print)
    assert all(BY_KEY[d].term_en in web.social_terms(plan) for d in plan.domains)


def test_directory_beyond_the_limit_is_reached_on_other_days(monkeypatch):
    cards = "".join(f'<li><a href="/c/{i}"></a><i>STEM</i><i>Grades 9–12</i><i>Robotics Contest {i}</i><i>RC</i><i>Host</i><i>robotics competition</i></li>' for i in range(100))

    class Net:
        def text(self, url): return f"<ul>{cards}</ul>"
        def page(self, url): return "t", "Runs\nAnnual"

    class Day(date):
        now = 0
        @classmethod
        def today(cls): return date(2026, 12, 1) + timedelta(days=cls.now)
    monkeypatch.setattr(platforms, "date", Day)
    seen = set()
    for Day.now in range(5):
        got = [i.url for i in platforms.beecompete(Plan("", ["robotics"], [], []), Net(), Settings())]
        assert len(got) == platforms.BEE_READ
        seen |= set(got)
    assert len(seen) == 100


def test_devpost_list_survives_a_failed_search():
    h = {"url": "https://a.devpost.com/", "title": "A", "submission_period_dates": "", "themes": []}

    class Net:
        def json(self, url):
            if "search=" in url:
                raise FetchError("HTTP 500")
            return {"hackathons": [h], "meta": {"total_count": 1}}
    assert [i.title for i in platforms.devpost(Plan("", ["space"], [], []), Net(), Settings())] == ["A"]


def test_blog_hosts_are_not_mistaken_for_lookup_sites(monkeypatch):
    rows = [{"url": f"https://{h}/p", "title": "t", "text": ""} for h in ("lab.ghost.io", "host.io", "www.host.io", "www.amazon.com", "whois.example.com")]
    monkeypatch.setattr(web, "run_queries", lambda *a, **k: rows)
    assert [i.url for i in web.search_web(Plan("", [], [("en", "x")], []), None, Settings())] == ["https://lab.ghost.io/p"]


# ---- robots.txt ----
@pytest.mark.parametrize("first", [httpx.ReadTimeout("慢"), FetchError("HTTP 503", 503)])
def test_one_failed_robots_read_does_not_drop_the_site(first, monkeypatch):
    f, calls = Fetcher(gap=0), []

    def get(url, obey_robots):
        calls.append(url)
        if len(calls) == 1:
            raise first
        return b"User-agent: *\nDisallow: /private", "text/plain", url
    monkeypatch.setattr(f, "_get", get)
    assert f.allowed("https://a.tw/contest") and not f.allowed("https://a.tw/private/x")
    assert len(calls) == 2  # 讀到之後就記住，不再重複要
    f.close()


def test_unreadable_robots_says_so(monkeypatch):
    f = Fetcher(gap=0)
    monkeypatch.setattr("contest_radar.net.check_public", lambda url: None)
    monkeypatch.setattr(f._client, "stream", lambda *a, **k: (_ for _ in ()).throw(httpx.ConnectError("x")))
    with pytest.raises(FetchError, match="暫時讀不到"):
        f.fetch("https://a.tw/contest")
    f.close()


@pytest.mark.parametrize("status,ok", [(404, True), (403, True), (429, False), (500, False), (503, False)])
def test_unknown_robots_rules_mean_do_not_read(status, ok, monkeypatch):
    net = Fetcher(gap=0)
    monkeypatch.setattr("contest_radar.net.check_public", lambda url: None)
    net._client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(status)))
    assert net.allowed("https://a.example/x") is ok


# ---- 搜尋流程 ----
def run(tmp_path, monkeypatch, sources, fetch=None, db=None, p=None, req=None):
    """只用假來源跑一次搜尋。sources 是 {名稱: 產生 RawItem 的函式}。"""
    monkeypatch.setattr(pipeline, "SOURCE_BY_KEY", {k: Source(k, k, "web", f) for k, f in sources.items()})
    monkeypatch.setattr(pipeline.Runner, "_look_back", lambda *a: None)

    class Net:
        def __init__(self): pass
        def close(self): pass
        def open(self, url): return (*(fetch or (lambda u: ("t", "x")))(url), [])
    monkeypatch.setattr(pipeline, "Fetcher", Net)
    db = db or Database(tmp_path / "run.db")
    p = p or Progress(db.start_run("x"))
    Runner(db, Settings()).run(req or Request(use_ai=False, domains=["space"]), p)
    return db, p


def test_unread_pages_are_not_listed_after_stop(tmp_path, monkeypatch):
    items = [RawItem("web", f"https://a{i}.tw/{i}", f"2027 第{i}號{c}衛星設計競賽") for i, c in enumerate("甲乙丙丁戊己庚辛壬癸子丑寅卯辰巳午未申酉")]
    d = Database(tmp_path / "run.db")
    p, read = Progress(d.start_run("x")), []

    def fetch(url):
        read.append(url)
        p.stop.set()
        return "2027 衛星設計競賽", f"衛星 太空 報名截止：{SOON.year}年{SOON.month}月{SOON.day}日"
    run(tmp_path, monkeypatch, {"web": lambda *a: iter(items)}, fetch, d, p)
    assert p.phase == "stopped" and len(read) < len(items)
    assert all(r["deadline"] for r in d.query(status="all"))  # 沒讀到內容的，不會以「截止日未確認」列出


def test_stop_while_planning_ends_at_once(tmp_path, monkeypatch):
    d = Database(tmp_path / "run.db")
    p, called = Progress(d.start_run("x")), []
    p.stop.set()
    run(tmp_path, monkeypatch, {"web": lambda *a: called.append(1) or iter(())}, None, d, p)
    assert p.phase == "stopped" and not called


def test_one_broken_record_does_not_hide_the_rest_of_a_platform(tmp_path, monkeypatch, as_of):
    as_of(2026, 12, 26)
    real = pipeline.from_rules
    monkeypatch.setattr(pipeline, "from_rules", lambda i, *a, **k: 1 / 0 if "壞掉" in i.title else real(i, *a, **k))
    items = [RawItem("web", f"https://a.tw/{n}", n, "衛星", structured=True, hints=("space",)) for n in ("壞掉的一筆", "2027 立方衛星競賽")]
    d, p = run(tmp_path, monkeypatch, {"web": lambda *a: iter(items)})
    assert [r["name"] for r in d.query()] == ["2027 立方衛星競賽"] and not p.sources["web"]["error"]


def test_page_that_later_says_closed_leaves_the_list(tmp_path, monkeypatch):
    d = Database(tmp_path / "run.db")
    d.save(Contest("2027 衛星設計競賽", "https://a.tw/1", "web", ["space"]))
    d.save(Contest("2027 火箭設計競賽", "https://a.tw/2", "web", ["space"], deadline=SOON))
    kept = d.save(Contest("2027 太空探索競賽", "https://a.tw/3", "web", ["space"]))
    d.flag(kept, True, None)
    items = [RawItem("web", f"https://a.tw/{i}", "2027 衛星設計競賽") for i in (1, 2, 3)]
    run(tmp_path, monkeypatch, {"web": lambda *a: iter(items)}, lambda u: ("2027 衛星設計競賽", "衛星 太空 競賽 本活動報名已截止，感謝各位參與。" * 5), d)
    assert sorted(r["name"] for r in d.query(status="all")) == ["2027 太空探索競賽", "2027 火箭設計競賽"]  # 已知日期的、收藏的都不動


def test_unreadable_page_does_not_remove_a_known_contest(tmp_path, monkeypatch, as_of):
    as_of(2026, 12, 26)
    d = Database(tmp_path / "run.db")
    d.save(Contest("2027 衛星設計競賽", "https://a.tw/1", "web", ["space"]))

    def fail(url):
        raise FetchError("HTTP 500")
    run(tmp_path, monkeypatch, {"web": lambda *a: iter([RawItem("web", "https://a.tw/1", "衛星設計競賽 報名已截止", "報名已截止")])}, fail, d)
    assert len(d.query(status="all")) == 1


def test_page_changed_after_reading_is_read_again(tmp_path, monkeypatch):
    d = Database(tmp_path / "run.db")
    url = "https://bhuntr.com/tw/competitions/abc"
    d.save_page(url, "2027 衛星設計競賽", "衛星 太空 報名 " * 20)
    d._c.execute("UPDATE pages SET fetched=?", ((datetime.now() - timedelta(days=5)).timestamp(),))
    read = []

    def go(modified):
        read.clear()
        items = [RawItem("bhuntr", url, "2027 衛星設計競賽"), RawItem("bhuntr", url, "", modified=modified)]  # 站內搜尋的那筆沒有修改日
        run(tmp_path, monkeypatch, {"bhuntr": lambda *a: iter(items)}, lambda u: read.append(u) or ("2027 衛星設計競賽", "衛星 太空 報名 " * 20), d)
        return len(read)
    assert go(date.today() - timedelta(days=9)) == 0   # 讀過之後沒再改
    assert go(date.today() - timedelta(days=2)) == 1   # 延長報名等修改
    assert go(date.today()) == 0                       # 今天剛讀過，不重複讀


def test_edition_lookups_move_on_to_other_contests(tmp_path, monkeypatch):
    d, asked = Database(tmp_path / "run.db"), []
    monkeypatch.setattr(pipeline, "probe", lambda q, *a, **k: asked.append(q) or ["無關的結果"])
    old = date.today() - timedelta(days=90)
    plan = Plan("", [], [], [], lapsed=[(Contest(f"{c}星設計大賞火箭競賽", f"https://a.tw/{i}", "web", deadline=old), 0) for i, c in enumerate("甲乙丙丁戊己庚辛壬癸")])
    runner, p = Runner(d, Settings()), Progress(1)
    runner._look_back(plan, p)
    first = set(asked)
    asked.clear()
    runner._look_back(plan, p)
    assert len(first) == pipeline.LOOK_BACK and asked and not first & set(asked)


def test_empty_answer_does_not_count_as_looked_up(tmp_path, monkeypatch):
    d, asked = Database(tmp_path / "run.db"), []
    monkeypatch.setattr(pipeline, "probe", lambda q, *a, **k: asked.append(q) or [])
    plan = Plan("", [], [], [], lapsed=[(Contest("甲星設計火箭競賽", "https://a.tw/1", "web", deadline=date.today() - timedelta(days=90)), 0)])
    for _ in range(2):
        Runner(d, Settings())._look_back(plan, Progress(1))
    assert len(asked) == 2


# ---- 資料庫 ----
def test_ai_cache_does_not_grow_forever(monkeypatch):
    monkeypatch.setattr(db_mod, "KEEP_AI", 3, raising=False)
    d = Database(":memory:")
    for i in range(6):
        d.save_ai(str(i), "x")
    assert [k for k in "012345" if d.cached_ai(k)] == ["3", "4", "5"]


def test_region_and_name_follow_the_same_page(tmp_path):
    d = Database(":memory:")
    d.save(Contest("競賽時程", "https://a.cn/1", "web", ["space"], region="tw"))
    d.save(Contest("2027 衛星設計競賽", "https://a.cn/1", "web", ["space"], region="intl"))
    row, = d.query(status="all")
    assert (row["name"], row["region"], row["year"]) == ("2027 衛星設計競賽", "intl", 2027)


def test_name_from_ai_is_not_replaced_by_rules():
    d = Database(":memory:")
    d.save(Contest("2027 衛星設計競賽", "https://a.tw/1", "web", ["space"], ai=True))
    d.save(Contest("衛星競賽 首頁 某大學", "https://a.tw/1", "web", ["space"]))
    assert d.query(status="all")[0]["name"] == "2027 衛星設計競賽"


def test_two_programs_can_write_at_the_same_time(tmp_path):
    """命令列更新與網頁共用一個資料庫檔。"""
    a, b, errors = Database(tmp_path / "x.db"), Database(tmp_path / "x.db"), []

    def write(d, tag):
        try:
            for i in range(60):
                d.save(Contest(f"{tag}{i}號火箭設計競賽", f"https://{tag}.tw/{i}", "web", ["space"]))
        except Exception as e:
            errors.append(e)
    threads = [threading.Thread(target=write, args=x) for x in ((a, "a"), (b, "b"))]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not errors and a._c.execute("SELECT count(*) FROM links").fetchone()[0] == 120


def test_list_can_be_filtered_by_region(as_of):
    as_of(2026, 12, 26)
    d = Database(":memory:")
    d.save(Contest("2027 衛星設計競賽", "https://a.tw/1", "web", ["space"], region="tw"))
    d.save(Contest("CubeSat Challenge 2027", "https://b.org/1", "web", ["space"], region="intl"))
    assert [r["region"] for r in d.query(region="tw")] == ["tw"] and [r["region"] for r in d.query(region="intl")] == ["intl"]
    html, js = ((db_mod.Path(db_mod.__file__).parent / "static" / f).read_text(encoding="utf-8") for f in ("index.html", "app.js"))
    assert 'id="f-region"' in html and js.count('$("f-region").value') == 3  # 送出篩選、新搜尋重設、查看新發現重設


def test_unrelated_contest_leaves_the_list_after_rules_improve(tmp_path, monkeypatch):
    """以前因「計時晶片」誤列在半導體的路跑，就算還沒截止也該移除；使用者指名找的與收藏的不動。"""
    d = Database(tmp_path / "run.db")
    d.save(Contest("2027 神岡公益馬拉松競賽", "https://a.tw/1", "web", ["semiconductor"], deadline=SOON))
    d.save(Contest("2027 全國書法競賽", "https://a.tw/2", "web", [], deadline=SOON))
    star = d.save(Contest("2027 海岸路跑競賽", "https://a.tw/3", "web", ["semiconductor"], deadline=SOON))
    d.flag(star, True, None)
    names = {1: "2027 神岡公益馬拉松競賽", 2: "2027 全國書法競賽", 3: "2027 海岸路跑競賽"}
    items = [RawItem("web", f"https://a.tw/{i}", n) for i, n in names.items()]
    due = f"報名截止：{SOON.year}年{SOON.month}月{SOON.day}日 計時晶片押金一百元。"
    run(tmp_path, monkeypatch, {"web": lambda *a: iter(items)}, lambda u: (names[int(u[-1])], due * 5), d)
    assert sorted(r["name"] for r in d.query(status="all")) == ["2027 全國書法競賽", "2027 海岸路跑競賽"]


def test_domains_follow_the_only_page():
    d = Database(":memory:")
    d.save(Contest("2027 創意設計競賽", "https://a.tw/1", "web", ["ai", "electronics"]))
    d.save(Contest("2027 創意設計競賽", "https://a.tw/1", "web", ["engineering"]))
    assert d.query(status="all")[0]["domains"] == ["engineering"]
    d.save(Contest("2027 創意設計競賽", "https://b.tw/1", "web", ["energy"]))  # 另一個來源補充的照樣加上
    assert d.query(status="all")[0]["domains"] == ["engineering", "energy"]


def test_devpost_event_without_a_name_uses_its_address():
    h = {"url": "https://ai-content-engine-hackathon.devpost.com/", "title": "N/A", "submission_period_dates": "", "themes": []}
    assert platforms._devpost_item(h).title == "Ai Content Engine Hackathon"
    assert platforms._devpost_item(h | {"title": "Beta Test 2027"}).title == "Beta Test 2027"


@pytest.mark.parametrize("body, name", [
    # 名稱有連結時自成一行：前後寫著「榮獲」「脫穎而出」的，是別人得過的獎
    ("賀！某中心團隊榮獲第 21 屆甲乙計量創意獎\n某中心憑藉創新技術於\n第 21 屆甲乙計量創意獎\n中脫穎而出，深獲評審肯定。\n2027 丙丁盃智慧機械競賽－五大考驗，挑戰競技巔峰！\n機械 機構設計", "2027 丙丁盃智慧機械競賽"),
])
def test_award_somebody_won_is_not_the_name(body, name, as_of):
    as_of(2026, 12, 26)
    assert from_rules(RawItem("web", "https://a.example/1", "NCIR"), "NCIR", body, True).name == name


@pytest.mark.parametrize("title, body", [
    # 標題只有單位的縮寫或「News」，開頭那一則是誰得了獎：整頁沒有一場可以報名的競賽
    ("NCIR", "某中心 (簡稱某國儀中心；NCIR) 是研究機構。\n恭喜 2025 年首獎團隊赴法國參加\n第二屆 2026 ZMS 全球學生競賽\n，\n榮獲第二名佳績\n本次競賽屬於國際級學生實作競賽，丙丁盃儀器科技創新競賽協辦單位\n機械 機構設計"),
    ("News | Zorbgroup", "News\n2026-11-04\n狂賀!!!\n本實驗群\n參加\n2026\n甲乙創新材料大賽\n，榮獲\n入選獎\n。\n2024-06-01\n發明競賽銅牌\nDeadline for manuscript submissions: 31 August 2024.\n機械 材料 機構設計"),
    ("NCIR", "再傳捷報!長庚大學團隊獲得 IMS 全球學生競賽第二名\n機械 機構設計 競賽 競賽 競賽"),
])
def test_page_of_awards_won_is_not_a_contest(title, body, as_of):
    as_of(2026, 12, 26)
    assert from_rules(RawItem("web", "https://a.example/news/1", title), title, body, True) is None


def test_the_group_that_can_still_enter_decides_the_deadline(as_of):
    as_of(2026, 12, 26)
    body = ("The Zorb District Cup is an engineering competition for collegiate teams to design distributed energy systems. Register your team for the contest.\nTimeline\nOctober 14, 2026\n– Registration closes for full academic-year participation.\n"
            "January 21, 2027\n– Registration closes for single-semester participation.\nApril 15, 2027\n– Single-Semester Teams Submission deadline.")
    c = from_rules(RawItem("web", "https://zorb.example/cup", "Zorb District Cup"), "Zorb District Cup", body, True)
    assert c.deadline == date(2027, 1, 21) and [d for d, _ in c.rounds] == [date(2026, 10, 14), date(2027, 1, 21)]
