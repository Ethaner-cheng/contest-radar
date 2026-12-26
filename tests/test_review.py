"""獨立審查找到的錯誤，逐項留下測試。"""
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from contest_radar import ai, pipeline
from contest_radar.app import create_app
from contest_radar.config import Settings
from contest_radar.dates import find_deadline, find_rounds
from contest_radar.db import Database, clean_name, name_matches
from contest_radar.domains import classify, looks_like_contest
from contest_radar.models import Contest, RawItem
from contest_radar.net import canonical, html_to_text
from contest_radar.pipeline import Progress, Request, Runner, from_rules
from contest_radar.sources import Source

TODAY = date.today()
HOST = "主辦單位：某某大學機械系。本競賽歡迎全國大專院校學生組隊參加。\n"


def zh(d):
    return f"{d.year}年{d.month}月{d.day}日"


def rules(title, text, url="https://a.tw/1"):
    return from_rules(RawItem("web", url, title, text[:100]), title, text)


# ---- 截止日 ----
@pytest.mark.parametrize("text, want", [
    # 計畫執行期間的結束日不是隔年的報名截止日
    ("報名截止：2026年12月31日\n計畫執行期間：2027年1月1日至2027年12月31日", "2026-12-31"),
    # 延長報名
    ("報名截止：2026年12月10日，延長至2027年1月15日", "2027-01-15"),
    ("原報名截止日 2026年12月10日，延長至2027年1月15日止", "2027-01-15"),
    ("報名截止日期由2026年12月10日延長至2027年1月15日", "2027-01-15"),
    ("Deadline extended to January 15, 2027! Original deadline: December 31, 2026", "2027-01-15"),
    ("報名延長至 2027/01/15", "2027-01-15"),
    ("報名第一次延長至2026年12月1日，再延長至2026年12月20日", "2026-12-20"),
    # 跨年但沒寫年份
    ("說明會：2026年12月20日。\n報名至1月15日止", "2027-01-15"),
    ("報名日期：2026年12月1日開始，1月31日截止", "2027-01-31"),
    ("報名時間:2026.12.01 – 01.31", "2027-01-31"),
    # 日期寫法
    ("Submission deadline: 31/12/2026", "2026-12-31"), ("Registration deadline: 12/31/2026", "2026-12-31"),
    ("Registration deadline: 31.12.2026", "2026-12-31"), ("Deadline: 15-Jan-2027", "2027-01-15"),
    ("Deadline: January 15,2027", "2027-01-15"), ("Deadline: 2027 Jan 15", "2027-01-15"), ("Deadline: December 31\nst\n, 2026", "2026-12-31"),
    ("報名截止:中華民國一一六年一月三十一日", "2027-01-31"), ("報名截止:二〇二七年一月三十一日", "2027-01-31"),
    # 標籤寫法
    ("Applications are due January 15, 2027", "2027-01-15"), ("Register before January 15, 2027", "2027-01-15"),
    ("Entries must be received by January 15, 2027", "2027-01-15"), ("Registration: November 1, 2026 to January 15, 2027", "2027-01-15"),
    ("Registration opens November 1, 2026 and closes January 15, 2027", "2027-01-15"),
    # 用 1,800 多頁真實網頁比對新舊判讀時抓到的誤判
    ("報名截止：2026年11月18日\n早鳥:2026.11.08 前完成報名並繳件,可參加抽獎", "2026-11-18"),
    ("延期報名:4680元(2026年11月12日~2027年1月27日)", "2027-01-27"),
    ("論文繳交截止日期: 115 年 6 月 18 日 (星期四) 延至115年6月21日", "2026-06-21"),
    ("Submission deadline: 15 June 2023. 2022-10-17 News", "2023-06-15"),
    ("The entry window opened on March 11, 2026 and closed on July 15, 2026.", "2026-07-15"),
    ("Enroll by March 15, 2027. When does it close? registration closes March 15, 2026.", "2027-03-15"),
    ("2027.2.28:早鳥報名截止 2027.4.30:正式報名截止 2027.7.23-25:開幕", "2027-04-30"),
    ("Registration is open from 21 December 2026, 12:00 SGT to 7 February 2027, 12:00 SGT.", "2027-02-07"),
    ("Rosters may register any time: registration period November 4, 2026 through May 31, 2027", "2027-05-31"),
    ("發布日期:2026-08-01\n2026航太設計科學展競賽(2026/9/30截止)\n收件截止:2025/9/30(採用E-mail 報名)", "2026-09-30"),
    ("January 11, 2027: Critical design video submission due June 2-5, 2027: Finals at the test site", "2027-01-11"),
    ("請於2027年1月15日以前完成報名", "2027-01-15"), ("作品繳交期限:2027年1月15日", "2027-01-15"),
])
def test_deadline(text, want):
    assert str(find_deadline(text).value) == want


def test_ambiguous_day_and_month_is_left_blank():
    assert find_deadline("Registration deadline: 01/02/2027") is None


def test_later_batch_keeps_the_contest_open():
    a, b = TODAY - timedelta(days=70), TODAY + timedelta(days=40)
    for one, two in (("第一梯次", "第二梯次"), ("早鳥", "一般")):
        c = rules("全國無人機競賽", f"{HOST}{one}報名截止：{zh(a)}\n{two}報名截止：{zh(b)}")
        assert c.deadline == b and [d for d, _ in c.rounds] == [a, b]


def test_match_day_is_not_an_entry_deadline(as_of):
    a = as_of(2026, 12, 26) + timedelta(days=80)
    text = f"即日起受理報名，額滿為止\n國小組：{zh(a)}\n國中組：{zh(a + timedelta(days=1))}"
    assert find_rounds(text) == [] and rules("2027 機器人競賽", HOST + text).deadline is None


@pytest.mark.parametrize("day, title, text", [
    ((2026, 12, 23), "2026 冬季無人機競賽", "報名至1月15日止，決賽2月10日舉行"),
    ((2026, 12, 23), "全國無人機競賽", "報名至1月15日止。 © 2026 某某大學"),
    ((2027, 1, 4), "2026 智慧機器人競賽", "報名至1月31日止"),
])
def test_year_end_contest_is_not_dropped(as_of, day, title, text):
    as_of(*day)
    c = rules(title, HOST + text)
    assert c and c.deadline is None and "1月" in c.deadline_quote


def test_old_undated_page_is_still_dropped(as_of):
    for day in ((2027, 1, 4), (2027, 6, 1)):  # 讀得出早就截止，不會列成可報名
        as_of(*day)
        assert rules("2026 智慧機器人競賽", HOST + "報名至8月31日止").deadline == date(2026, 8, 31)
    assert rules("2026 智慧機器人競賽", HOST) is None


# ---- 讀取網頁 ----
def test_page_wrapped_in_a_form_is_read():
    body = '<body><form method="post" action="./News.aspx" id="form1"><div>無人機競賽<select><option>選單</option></select>報名截止：2027年1月31日</div></form></body>'
    text = html_to_text(body)[1]
    assert "2027年1月31日" in text and "選單" not in text


def test_all_articles_are_read():
    text = html_to_text(f"<body><article>{'無關文章' * 80}</article><article>無人機競賽 報名截止：2027年1月31日</article></body>")[1]
    assert "2027年1月31日" in text


def test_header_charset_is_used_when_the_page_has_none():
    body = "<body><p>無人機競賽 報名截止：2027年1月31日</p></body>".encode("big5")
    assert "無人機競賽" in html_to_text(body, "big5")[1]
    assert "無人機競賽" in html_to_text('<meta charset="utf-8"><body>無人機競賽</body>'.encode(), "iso-8859-1")[1]


def test_canonical_keeps_other_parameters():
    assert canonical("https://a.tw/x?t=%C4%76%C1%C9&utm_source=fb") == "https://a.tw/x?t=%C4%76%C1%C9"
    assert canonical("https://a.tw/x?12345") == "https://a.tw/x?12345"


# ---- 名稱 ----
@pytest.mark.parametrize("title", ["2027 全國無人機競賽 - 國立某某大學全球資訊網", "2027 全國無人機競賽 | 國家實驗研究院全球資訊網"])
def test_site_name_does_not_hide_the_contest(title, as_of):
    as_of(2026, 12, 26)
    assert rules(title, HOST).name == "2027 全國無人機競賽"


def test_announcement_prefix_is_not_the_name(as_of):
    as_of(2026, 12, 26)
    assert rules("公告：2027 全國無人機競賽", "相關競賽連結\n" + HOST).name == "2027 全國無人機競賽"
    assert rules("NewSpace Robotics Challenge 2027", "Other student competitions\nrobotics robotics competition").name == "NewSpace Robotics Challenge 2027"


def test_site_wide_title_is_replaced_by_the_listed_one(as_of):
    as_of(2026, 12, 26)
    item = RawItem("web", "https://a.tw/1", "2026資安新秀大賽 | 資安推動計畫網站", "x")
    assert from_rules(item, "資安推動計畫網站", HOST + "資安 資安 競賽 競賽 報名").name == "2026資安新秀大賽"


@pytest.mark.parametrize("title", ["地震工程模型製作國際賽冠軍揭曉", "台電2027僱員招考逾500人 開放報名", "新一輪太空競賽", "Students Win Autonomous Vehicle Challenge"])
def test_news_is_not_a_contest(title):
    assert not looks_like_contest(title)


def test_short_acronym_names():
    assert name_matches("TDK盃", "TDK盃全國大專校院創思設計與製作競賽") and name_matches("TDK盃", "2027 第31屆TDK盃")
    assert not name_matches("TDK盃", "2027 全國創思設計競賽")


@pytest.mark.parametrize("a, b, same", [
    ("新竹市中小學機器人競賽", "新竹縣中小學機器人競賽", False), ("高雄市國中機器人程式設計競賽", "高雄市國小機器人程式設計競賽", False),
    ("AI 創意應用競賽 高中組", "AI 創意應用競賽 大專組", False), ("第3屆總統盃黑客松", "第3屆總統盃高中黑客松", False),
    ("AIAA Undergraduate Team Aircraft Design Competition", "AIAA Graduate Team Aircraft Design Competition", False),
    ("Google Cloud Rapid Agent Hackathon", "Google Cloud Rapid Agent Hackathon Tokyo", False),
    ("2026 ActInSpace 台灣站", "2026 ActInSpace 高雄站", False),
    ("全國大專校院智慧機器人創意競賽", "智慧機器人創意競賽", False), ("2027 臺灣飛行機器人創新競賽", "臺灣飛行機器人創新競賽 報名開始", True), ("Google Cloud Rapid Agent Hackathon", "Google Cloud Rapid Agent Hackathon Registration", True),
])
def test_different_groups_and_places_are_separate(tmp_path, a, b, same):
    db = Database(tmp_path / "t.db")
    for i, name in enumerate((a, b)):
        db.save(Contest(name, f"https://a.tw/{i}", "web", ["robotics"], deadline=TODAY + timedelta(days=30 + i * 20)))
    assert (len(db.query()) == 1) is same
    db.close()


def test_same_name_from_another_host_stays_visible(tmp_path, as_of):
    today = as_of(2026, 12, 26)
    db = Database(tmp_path / "t.db")
    db.save(Contest("2026 機器人競賽", "https://a.tw/1", "web", ["robotics"], organizer="甲乙大學"))
    db.save(Contest("2027 機器人競賽", "https://a.tw/2", "web", ["robotics"], organizer="丙丁高中", deadline=today + timedelta(days=9)))
    assert len(db.query()) == 2
    db.close()


@pytest.mark.parametrize("title", ["2027 機器人格鬥賽", "2027 無人機競速賽", "FIRA Robotics Tournament 2027", "HackMIT 2027", "MakeNTU 2027", "第31屆甲乙獎"])
def test_other_words_for_contest(title):
    assert looks_like_contest(title)


@pytest.mark.parametrize("title, want", [
    ("全國大專院校創思設計與製作競賽", "mechanical"), ("2027 通訊大賽", "electronics"), ("微電腦應用系統設計製作競賽", "electronics"),
    ("天線設計競賽", "electronics"), ("Student Antenna Design Contest", "electronics"), ("University Rover Challenge", "robotics"), ("2027 Student Supercomputer Challenge", "programming"), ("The Mathematical Contest in Modeling", "ai"),
    ("2027 EDA Contest", "semiconductor"), ("2027 高效能運算競賽", "programming"), ("MATLAB Simulink Student Challenge", "engineering"), ("Robot in the Long Run Challenge 2027", "robotics")])
def test_topic_words(title, want):
    assert want in classify(title)


# ---- 不當機 ----
def _runner(tmp_path, monkeypatch, items, **cfg):
    db = Database(tmp_path / "t.db")
    monkeypatch.setitem(pipeline.SOURCE_BY_KEY, "web", Source("web", "網頁", "web", lambda *a: iter(items)))
    monkeypatch.setattr(pipeline.Fetcher, "open", lambda self, url: ("2027 無人機競賽", HOST + "無人機 無人機", []))
    monkeypatch.setattr(pipeline, "probe", lambda *a, **k: [])
    return db, Runner(db, Settings(**{"ai_provider": "none", **cfg})), Progress(db.start_run("x"))


def test_one_bad_url_does_not_stop_the_source(tmp_path, monkeypatch, as_of):
    as_of(2026, 12, 26)
    items = [RawItem("web", "http://bad.tw:port/1", "無人機競賽", ""), RawItem("web", "http://[a]/x", "無人機競賽", ""), RawItem("web", "https://a.tw/ok", "2027 無人機競賽", "無人機")]
    db, runner, p = _runner(tmp_path, monkeypatch, items)
    runner.run(Request(domains=["drones"], sources=["web"]), p)
    assert p.phase == "done" and p.sources["web"]["state"] == "done" and len(db.query()) == 1
    db.close()


class Engine:
    name, workers, calls = "fake", 1, 0

    def ask(self, system, prompt, schema, max_tokens):
        Engine.calls += 1
        return schema.model_validate({"is_contest": True, "name": "2027 無人機競賽", "organizer": "", "summary": "無人機", "domains": ["drones"], "deadline": None,
                                      "deadline_quote": None, "location": "", "mode": "", "eligibility": "", "prize": ""})


def test_outdated_ai_cache_is_redone(tmp_path, monkeypatch, as_of):
    as_of(2026, 12, 26)
    db, runner, p = _runner(tmp_path, monkeypatch, [RawItem("web", "https://a.tw/ok", "2027 無人機競賽", "無人機")])
    monkeypatch.setattr(ai, "get_engine", lambda cfg: (Engine(), "fake"))
    monkeypatch.setattr(db, "cached_ai", lambda key: '{"domains": ["old_domain"]}')
    runner.run(Request(domains=["drones"], sources=["web"]), p)
    assert p.phase == "done" and Engine.calls == 1
    db.close()


def test_missing_claude_key_falls_back_to_rules(tmp_path, monkeypatch):
    for k in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
        monkeypatch.delenv(k, raising=False)
    engine = ai.ClaudeEngine.__new__(ai.ClaudeEngine)

    class Broken:
        class beta:
            class messages:
                @staticmethod
                def parse(**k):
                    raise TypeError("Could not resolve authentication method")
    # 用替身代表 SDK 的例外類別；載入整個 SDK 很慢，也和這項測試無關
    names = ("AuthenticationError", "RateLimitError", "APIStatusError", "APIConnectionError")
    engine._sdk, engine._client, engine._model = type("Sdk", (), {n: type(n, (Exception,), {}) for n in names}), Broken, "m"
    with pytest.raises(ai.AIError):
        engine.ask("s", "p", ai.Extraction, 100)


def test_mistyped_ollama_address(tmp_path):
    assert ai.get_engine(Settings(ai_provider="ollama", ollama_url="http://127.0.0.1:port"))[0] is None


@pytest.fixture
def client(tmp_path):
    db = Database(tmp_path / "t.db")
    db.save(Contest("2027 無人機競賽", "https://a.tw/1", "web", ["drones"], deadline=date(9999, 12, 31)))
    with TestClient(create_app(Settings(ai_provider="none"), db), base_url="http://127.0.0.1:8765", raise_server_exceptions=False) as c:
        yield c
    db.close()


def test_api_never_returns_500(client):
    big = 99999999999999999999
    cid = client.get("/api/contests").json()[0]["id"]
    assert client.get(f"/api/contests?run={big}").status_code < 500
    assert client.get(f"/api/contests/{big}.ics").status_code < 500 and client.get(f"/api/contests/{cid}.ics").status_code < 500
    assert client.patch(f"/api/contests/{big}", json={"starred": True}).status_code < 500
    r = client.post("/api/feedback", content=b'{"kind":"bug","text":"a\\ud83d"}', headers={"content-type": "application/json"})
    assert r.status_code < 500


@pytest.mark.parametrize("unit, size", [("截止1月1日 ", 30000), ("組 1/1\n", 60000), ("1/1 ", 60000)])
def test_many_dates_do_not_hang(unit, size):
    import time
    start = time.process_time()
    find_deadline(("發布日期：2026-12-01\n" + unit * size)[:size], since=date(2026, 12, 1))
    find_rounds((unit * size)[:size], since=date(2026, 12, 1))
    assert time.process_time() - start < 5


def test_very_long_title_does_not_hang():
    import time
    start = time.process_time()
    clean_name("| a" * 7000)
    assert time.process_time() - start < 1


@pytest.mark.parametrize("text,want", [
    ("Schedule:\n7 October 2026: beginning of application period\n31 October 2026: end of application period\n15 November 2026: deadline for sending Work Package sheet\n15 December 2026: deadline for sending first progress report", "2026-10-31"),
    ("2026.10.1：開始報名\n2026.10.31：報名截止\n2026.12.5：決賽", "2026-10-31"),
    ("31 January 2027: Early project proposal deadline. Submit your project ideas.\n31 March 2027: Late project proposal deadline for submitting project entries.\n31 May 2027: Final project submission deadline. Submit your completed project.", "2027-03-31"),
    ("Early registration deadline: January 10, 2027. Registration deadline: February 20, 2027.", "2027-02-20"),
    ("Early registration deadline: January 10, 2027.", "2027-01-10"),
    ("須更換隊員者，最晚應於 2026年11月19日（週三）下午5點前填妥「隊員更換申請表」向主辦單位提出申請核備。\n競賽時程\n線上報名：即日起~2026年9月12日(五)晚上23:59止", "2026-09-12"),
])
def test_real_schedules_found_in_final_comparison(text, want):
    """最後一次拿真實網頁比對時抓到的誤判。"""
    assert find_deadline(text).value.isoformat() == want


def test_repeated_summary_is_not_two_pieces_of_evidence():
    """獎金獵人的頁面開頭有摘要，和內文是同一段話。"""
    def page(name, line):
        return from_rules(RawItem("bhuntr", "https://bhuntr.com/tw/competitions/x", name), name, f"{line} 立即報名\n比賽 競賽 報名\n{line}\n報名截止：2099-01-01")
    assert page("2027 全國數學能力競賽", "為保障個資安全，獲獎名單會隱藏部分姓名") is None
    assert page("冷拌熱烹都對味 食譜比賽", "上傳料理照片就有機會抽中頭獎的微電腦電子鍋一台，市價八千元") is None
    assert page("第六屆全國高中醫療科技創意競賽", "作品可結合人工智慧").domains == ["ai"]
    assert "robotics" in page("2027 校園盃大賽", "機器人組：設計一台機器人").domains


def test_roundup_pages_are_not_contests(as_of):
    as_of(2026, 12, 26)
    for t in ("Top Quant Competitions & Hackathons for 2027", "Upcoming CTF Competitions 2027: Month-by-Month Calendar", "黑客松.com · 全球黑客松与AI赛事",
              "15 Best STEM Competitions for High Schoolers (2027)", "2027 程式競賽總整理", "Unstop - Competitions, Quizzes, Hackathons, Scholarships and Internships"):
        assert from_rules(RawItem("web", "https://a.com/x", t), t, "hackathon competition CTF 競賽 報名 程式 程式") is None, t
    for t in ("AIAA Design Competitions", "Top Coder Open Hackathon 2027", "2027 NASA Student Competitions Challenge", "24 Hours Hackathon 2027", "Student Competitions | Engineering Mechanics Institute"):
        assert from_rules(RawItem("web", "https://a.com/x", t), t, "hackathon competition registration open programming software engineering design engineering design") is not None, t
