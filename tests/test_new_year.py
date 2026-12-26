"""跨年：一月一日一到，去年底的公告、例行競賽與這個學年度的競賽，不會突然變成舊的。"""
from datetime import date

import pytest

from contest_radar import ai, pipeline
from contest_radar.config import Settings
from contest_radar.dates import last_day, latest_year
from contest_radar.db import Database
from contest_radar.lists import contest_links
from contest_radar.models import RawItem
from contest_radar.net import Link
from contest_radar.pipeline import Progress, Request, Runner, from_rules
from contest_radar.sources import Source

URL = "https://mse.zz.edu.tw/n?id=1"
NOTICE = "【公告】甲乙材料創新競賽\n發布日期：2026-12-15\n歡迎材料系同學組隊報名，詳見附件簡章。"
SITE = "甲乙材料創新競賽\n材料與力學競賽，歡迎組隊報名。\n© 2026 甲乙協會"          # 沒有日期，頁尾年份還沒改
YEARLY = "2026 第18屆甲乙智慧機器手競賽\n機器人與自動化競賽，歡迎組隊報名，詳見附件簡章。"
SCHOOL = "115學年度全國高中職機械設計競賽"


def rules(title, text, url=URL):
    return from_rules(RawItem("web", url, title), title, text)


# ---- 讀網頁 ----
@pytest.mark.parametrize("day, kept", [((2027, 1, 1), True), ((2027, 1, 31), True), ((2027, 5, 1), True), ((2027, 7, 1), False)])
def test_december_notice_is_judged_by_its_own_date(as_of, day, kept):
    """寫明發布日的，看過了幾天，不看是不是同一年。"""
    as_of(*day)
    assert bool(rules("【公告】甲乙材料創新競賽", NOTICE)) is kept


@pytest.mark.parametrize("day, kept", [((2026, 12, 31), True), ((2027, 1, 1), True), ((2027, 3, 31), True), ((2027, 4, 1), False)])
def test_page_that_only_says_last_year_gets_three_months(as_of, day, kept):
    """官網多半春天才公布下一屆，頁尾的年份也常常還沒改。"""
    as_of(*day)
    assert bool(rules("甲乙材料創新競賽", SITE)) is kept
    assert not rules("甲乙材料創新競賽", SITE.replace("2026", "2025"))


def test_yearly_contest_waits_for_the_next_edition(as_of, tmp_path):
    as_of(2027, 1, 2)
    c = rules("2026 第18屆甲乙智慧機器手競賽", YEARLY)
    assert c and c.recur == 2 and c.deadline is None
    db = Database(tmp_path / "x.db")
    db.save(c)
    assert [r["name"] for r in db.query(status="next")] == [c.name] and not db.query(status="open")  # 可等下一屆，不是還能報名
    db.close()


@pytest.mark.parametrize("day, kept", [((2027, 4, 1), True), ((2027, 10, 1), True), ((2028, 7, 1), True), ((2028, 7, 10), False)])
def test_yearly_contest_is_kept_as_long_as_the_list_keeps_it(as_of, day, kept):
    """每年辦的和清單一樣留 18 個月；頁面只提到前年、也確定每年辦的才留。"""
    as_of(*day)
    assert bool(rules("第18屆甲乙智慧機器手競賽", YEARLY.replace("2026 ", "") + "\n© 2026 甲乙協會")) is kept
    assert not rules("甲乙材料創新競賽", SITE + "\n本屆競賽歡迎材料系同學參加。")   # 只是可能再辦，不夠


def test_old_page_of_a_yearly_contest_is_not_listed_as_open(as_of, tmp_path):
    """名稱沒寫年份的，補上是哪一年的，才會歸到「可等下一屆」，不會讓人誤以為還能報名。"""
    db = Database(tmp_path / "x.db")
    for day, tab, name in (((2026, 12, 31), "open", "第18屆甲乙智慧機器手競賽"), ((2027, 5, 1), "next", "2026 第18屆甲乙智慧機器手競賽")):
        as_of(*day)
        db.save(rules("第18屆甲乙智慧機器手競賽", YEARLY.replace("2026 ", "") + "\n© 2026 甲乙協會"))
        assert [r["name"] for r in db.query(status=tab)] == [name] and len(db.query(status="all")) == 1
    assert not db.query(status="open")
    db.close()


@pytest.mark.parametrize("day", [(2026, 12, 31), (2027, 1, 1), (2027, 2, 15), (2027, 5, 1), (2027, 12, 1)])
def test_last_years_deadline_without_a_year_is_already_over(as_of, day):
    """「2026 某某競賽，7月31日截止」：過了年也不能變成截止日未確認。"""
    as_of(*day)
    assert rules("2026 甲乙機械競賽", "機械競賽 報名截止：7月31日，請把握時間。").deadline == date(2026, 7, 31)


def test_yearless_date_coming_up_soon_is_not_guessed(as_of):
    """一月看到去年的頁面寫「2月28日止」，可能是今年二月，不確定就只留原文。"""
    for day in ((2026, 12, 31), (2027, 1, 1), (2027, 2, 15)):
        as_of(*day)
        c = rules("2026 甲乙機械競賽", "機械競賽 報名至2月28日止，請把握時間。")
        assert c.deadline is None and "2月28日" in c.deadline_quote


@pytest.mark.parametrize("title, text", [
    ("【公告】甲乙材料創新競賽", NOTICE), ("甲乙材料創新競賽", SITE), ("2026 第18屆甲乙智慧機器手競賽", YEARLY), (SCHOOL, f"{SCHOOL}\n機械競賽，歡迎報名。"),
    ("2026 甲乙機械競賽", "機械競賽 報名截止：7月31日"), ("2026 甲乙機械競賽", "機械競賽 報名截止：12月20日"), ("甲乙機械競賽", "機械競賽 報名截止：2027年3月5日"),
    ("第18屆「甲乙智慧機器手競賽」圓滿落幕 得獎名單揭曉", "發布日期：2026-12-20 甲乙智慧機器手競賽 機器人 機器手 競賽 圓滿落幕"),
])
def test_same_page_reads_the_same_on_both_sides_of_new_year(as_of, title, text):
    def read(*day):
        as_of(*day)
        c = rules(title, text)
        return c and (c.name, c.deadline, c.deadline_quote, c.event_end, c.recur)
    assert read(2026, 12, 31) == read(2027, 1, 1) is not None


# ---- 學年度 ----
@pytest.mark.parametrize("day, kept", [((2026, 12, 26), True), ((2027, 5, 2), True), ((2027, 7, 31), True), ((2027, 12, 1), False)])
def test_school_year_runs_until_summer(as_of, day, kept):
    """「115 學年度」是 2026 年 8 月到 2027 年 7 月，和清單的算法一樣。"""
    as_of(*day)
    assert bool(rules(SCHOOL, f"{SCHOOL}\n機械競賽，歡迎報名，詳見附件簡章。")) is kept


@pytest.mark.parametrize("day, said, due", [
    ((2026, 12, 26), "10月15日", date(2026, 10, 15)),   # 上學期，已經截止
    ((2027, 5, 2), "10月15日", date(2026, 10, 15)),
    ((2027, 5, 2), "3月31日", date(2027, 3, 31)),       # 下學期，已經截止
    ((2026, 12, 26), "5月31日", None),                  # 下學期，還沒到；沒寫年份就只留原文
    ((2027, 4, 2), "7月10日", None),
])
def test_school_year_dates_fall_in_the_right_semester(as_of, day, said, due):
    as_of(*day)
    c = rules(SCHOOL, f"{SCHOOL}\n機械競賽 報名截止：{said}，請把握時間。")
    assert c and c.deadline == due and said in c.deadline_quote


@pytest.mark.parametrize("day, due", [((2026, 12, 26), None), ((2027, 1, 10), None), ((2027, 2, 2), date(2027, 1, 15)), ((2027, 6, 1), date(2027, 1, 15))])
def test_school_year_period_that_crosses_new_year(as_of, day, due):
    """「10月1日至1月15日」的年份已經推到隔年了，不能再加一年。"""
    as_of(*day)
    assert rules(SCHOOL, f"{SCHOOL}\n機械競賽 報名日期：10月1日至1月15日。").deadline == due


@pytest.mark.parametrize("day, due", [((2027, 6, 10), None), ((2027, 7, 1), date(2027, 6, 30)), ((2027, 7, 31), date(2027, 6, 30))])
def test_next_school_year_can_close_before_it_starts(as_of, day, due):
    """「116 學年度」的競賽五月就公告，六月底截止：開學前的六月是今年，不是明年。"""
    as_of(*day)
    title = SCHOOL.replace("115", "116")
    c = rules(title, f"{title}\n機械競賽 報名截止：6月30日，請把握時間。")
    assert c.deadline == due and "6月30日" in c.deadline_quote


@pytest.mark.parametrize("day, said, due", [
    ((2026, 12, 26), "3月31日", None), ((2027, 1, 5), "3月31日", None), ((2027, 4, 2), "3月31日", date(2027, 3, 31)), ((2027, 1, 5), "10月15日", date(2026, 10, 15)),
])
def test_school_year_written_only_in_the_text(as_of, day, said, due):
    """標題沒寫、內文第一行才寫「115 學年度」的，下學期的截止日也是隔年。"""
    as_of(*day)
    c = rules("全國高中職機械設計競賽", f"115學年度全國高中職機械設計競賽開始報名\n機械競賽 報名截止：{said}，請把握時間。")
    assert c and c.deadline == due and said in c.deadline_quote


def test_undated_school_year_contest_named_only_in_the_text_lasts_until_summer(as_of):
    for day, kept in (((2027, 4, 1), True), ((2027, 7, 31), True), ((2027, 12, 1), False)):
        as_of(*day)
        assert bool(rules("全國高中職機械設計競賽", "115學年度全國高中職機械設計競賽\n機械競賽，歡迎報名，詳見附件簡章。")) is kept, day


@pytest.mark.parametrize("title", ["2026 甲乙機械競賽", "甲乙機械競賽", "【公告】甲乙機械競賽"])
def test_school_year_in_the_menu_is_about_something_else(as_of, title):
    """學校網頁的選單常寫「115學年度碩士班招生」，和這場競賽是哪一年無關。"""
    as_of(2026, 12, 26)
    text = "115學年度碩士班招生\n機械競賽 報名截止：6月30日，請把握時間。\n參賽資格：115學年度在學學生"
    assert rules(title, text).deadline == date(2026, 6, 30)


@pytest.mark.parametrize("day", [(2026, 12, 26), (2027, 2, 2), (2027, 5, 2)])
def test_final_next_spring_does_not_move_an_autumn_deadline(as_of, day):
    """標題寫明 115 學年度，內文另寫 2027 年決賽：10月15日仍是 2026 年，已經截止。"""
    as_of(*day)
    assert rules(SCHOOL, f"{SCHOOL}\n機械競賽 報名截止：10月15日\n決賽：2027年4月10日").deadline == date(2026, 10, 15)


@pytest.mark.parametrize("text, end", [
    ("115學年度甲乙競賽", date(2027, 7, 31)), ("2026學年度甲乙競賽", date(2027, 7, 31)), ("2025-2026學年度甲乙競賽", date(2026, 7, 31)), ("2025–26 Academic Year Zorvex Contest", date(2026, 7, 31)),
    ("2026/27學年甲乙競賽", date(2027, 7, 31)), ("Zorvex Contest, Academic Year 2026-27", date(2027, 7, 31)), ("114-115學年度甲乙競賽", date(2026, 12, 31)),
    ("2026年114學年度甲乙競賽", date(2026, 12, 31)), ("2026 甲乙競賽", date(2026, 12, 31)), ("甲乙競賽", None),
])
def test_last_day_of_a_school_year(text, end):
    assert last_day(text) == end


@pytest.mark.parametrize("name, day, tab", [
    ("2025-2026學年度第18屆甲乙智慧機器手競賽", (2027, 2, 2), "next"), ("2026年114學年度第18屆甲乙智慧機器手競賽", (2027, 2, 2), "next"),
    ("115學年度第18屆甲乙智慧機器手競賽", (2027, 5, 2), "open"), ("115學年度第18屆甲乙智慧機器手競賽", (2027, 8, 1), "next"), ("2026 第18屆甲乙智慧機器手競賽", (2026, 12, 31), "open"),
])
def test_list_and_pages_agree_on_when_a_school_year_ends(as_of, tmp_path, name, day, tab):
    """清單和讀網頁用同一套算法；「2025-2026 學年度」到 2026 年夏天，不會多留一年。"""
    as_of(2026, 5, 1)
    db = Database(tmp_path / "x.db")
    db.save(rules(name, f"{name}\n機器人與自動化競賽，歡迎組隊報名，詳見附件簡章。"))
    as_of(*day)
    assert [len(db.query(status=t)) for t in ("open", "next")] == [tab == "open", tab == "next"]
    db.close()


# ---- 只有頁尾寫了去年 ----
@pytest.mark.parametrize("day, due", [((2027, 1, 15), date(2026, 7, 31)), ((2027, 5, 20), None), ((2027, 6, 10), None), ((2027, 8, 5), date(2026, 7, 31))])
def test_stale_footer_does_not_close_this_years_contest(as_of, day, due):
    """頁尾的年份常常忘了改：五月看到「7月31日截止」可能是今年的，不確定就只留原文，不能當成已截止。"""
    as_of(*day)
    c = rules("第19屆甲乙智慧機器手競賽", "機器人競賽 報名截止：7月31日，請把握時間。\n© 2026 甲乙協會 版權所有")
    assert c.deadline == due and "7月31日" in c.deadline_quote and not latest_year(c.name)


# ---- 公告列表上的連結 ----
@pytest.mark.parametrize("day, text, kept", [
    ((2027, 1, 2), "2026 甲乙材料創新競賽", True), ((2027, 3, 31), "2026 甲乙材料創新競賽", True), ((2027, 4, 1), "2026 甲乙材料創新競賽", False),
    ((2027, 1, 2), "2025 甲乙材料創新競賽", False), ((2027, 6, 1), SCHOOL, True), ((2027, 12, 1), SCHOOL, False), ((2027, 1, 2), "2027 甲乙材料創新競賽", True),
])
def test_links_from_last_year_are_still_followed(as_of, day, text, kept):
    as_of(*day)
    assert bool(contest_links("https://society.zz/list", [Link(text, "https://society.zz/a", True)])) is kept


# ---- 整個流程 ----
def search(monkeypatch, db, items, pages, engine=None, limit=40):
    monkeypatch.setattr(pipeline, "SOURCE_BY_KEY", {"s": Source("s", "來源", "web", lambda *a: iter(items))})
    monkeypatch.setattr(pipeline.Runner, "_look_back", lambda *a: None)
    monkeypatch.setattr(ai, "get_engine", lambda cfg: (engine, ""))

    class Net:
        def __init__(self): pass
        def close(self): pass
        def open(self, url): return (*pages[url], [])
    monkeypatch.setattr(pipeline, "Fetcher", Net)
    Runner(db, Settings(ai_limit=limit)).run(Request(use_ai=bool(engine), domains=["materials", "robotics", "mechanical"]), Progress(db.start_run("x")))


def test_listed_contests_survive_new_year(as_of, monkeypatch, tmp_path):
    """每日更新會重讀網頁；內容沒變，清單上的競賽就不能因為過了一天而消失。"""
    pages = {f"https://a{i}.zz.edu.tw/n": p for i, p in enumerate([("【公告】甲乙材料創新競賽", NOTICE), ("丙丁材料創新競賽", SITE.replace("甲乙", "丙丁"))])}
    items = [RawItem("web", u, t) for u, (t, _) in pages.items()]
    db = Database(tmp_path / "x.db")
    for day in ((2026, 12, 31), (2027, 1, 1)):
        as_of(*day)
        search(monkeypatch, db, items, pages)
        assert len(db.query()) == 2, day
    db.close()


def test_undated_contest_leaves_the_list_once_its_page_is_long_over(as_of, monkeypatch, tmp_path):
    """八月初看到「8月31日止」不確定是哪一年，先列「截止日未確認」；十一月重讀已經知道結束了，不能繼續列成還能報名。"""
    pages = {"https://a.zz/1": ("2026 丙丁機器人競賽", "2026 丙丁機器人競賽\n機器人競賽，歡迎組隊報名，報名至8月31日止。")}
    db = Database(tmp_path / "x.db")
    for day, listed in (((2026, 8, 1), 1), ((2026, 11, 15), 0)):
        as_of(*day)
        search(monkeypatch, db, [RawItem("web", u, t) for u, (t, _) in pages.items()], pages)
        assert len(db.query()) == listed, day
    db.close()


def test_ai_reads_open_contests_instead_of_last_years(as_of, monkeypatch, tmp_path):
    """AI 每次能整理的數量有限，名稱寫明是去年那一屆的不必占名額。"""
    asked = []

    class Engine:
        paid, name, workers = False, "假", 1

        def ask(self, system, prompt, schema, max_tokens):
            asked.append(prompt)
            return schema(is_contest=True, name="", organizer="", domains=["robotics"], deadline=None, deadline_quote=None, eligibility="", prize="", location="", mode="", summary="")
    as_of(2027, 1, 2)
    pages = {"https://a.zz/1": ("2026 第18屆甲乙智慧機器手競賽", YEARLY), "https://a.zz/2": ("2027 丙丁機器人競賽", "2027 丙丁機器人競賽\n機器人競賽，歡迎組隊報名。")}
    db = Database(tmp_path / "x.db")
    search(monkeypatch, db, [RawItem("web", u, t) for u, (t, _) in pages.items()], pages, Engine())
    assert len(asked) == 1 and "丙丁" in asked[0] and len(db.query(status="all")) == 2
    db.close()


def test_old_page_without_a_real_name_is_not_kept(as_of):
    """標題只寫「關於競賽」的舊頁面，留著也看不出是在等哪一場。"""
    text = "本競賽每年舉辦，是全國性的機器人競賽。\n歡迎機器人、自動化相關科系組隊報名，競賽辦法與報名表如附件。\n© 2026 甲乙協會"
    as_of(2026, 12, 31)
    assert rules("關於競賽", text)
    as_of(2027, 5, 1)
    assert not rules("關於競賽", text) and rules("甲乙盃機器人競賽", text).name == "2026 甲乙盃機器人競賽"
