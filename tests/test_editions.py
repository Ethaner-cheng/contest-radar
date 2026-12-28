"""沒寫年份的日期屬於哪一屆：看名稱旁邊寫的年份或學年度，不受往屆紀錄、頁尾年份影響。寧可留原文，也不能把還能報名的當成已截止。"""
from datetime import date

import pytest

from contest_radar.dates import last_day, latest_year
from contest_radar.db import Database, norm_name, same_contest, same_event
from contest_radar.models import Contest, RawItem
from contest_radar.pipeline import from_rules

from .test_new_year import SCHOOL, rules, search

N = "全國高中職機械設計競賽"
M = "2026甲乙機械設計競賽"
URL = "https://a.zz.edu.tw/n"


@pytest.fixture
def shelf(as_of):
    """shelf(標題, 內文, (2027, 1, 2))：那一天讀到這一頁，會放在清單的哪一頁。回傳 (哪一頁, 截止日, 截止日原文)。"""
    def go(title, text, day):
        as_of(*day)
        if not (c := rules(title, text)):
            return "不收", None, ""
        db = Database(":memory:")
        db.save(c)
        row = db.query(status="all")[0]
        tab = "open" if db.query(status="open") else "closed"
        db.close()
        return tab, row["deadline"], row["deadline_quote"]
    return go


@pytest.fixture
def daily(as_of, monkeypatch, tmp_path):
    """daily({網址: (標題, 內文)}, (2027, 1, 2))：那一天做一次每日更新，回傳還能報名的（或指定那一頁的）有哪些。同一個測試共用一份清單。"""
    db = Database(tmp_path / "x.db")

    def go(pages, day, status="open"):
        as_of(*day)
        search(monkeypatch, db, [RawItem("web", u, t) for u, (t, _) in pages.items()], pages)
        return [r["name"] for r in db.query(status=status)]
    yield go
    db.close()


# ---- 往屆的紀錄 ----
@pytest.mark.parametrize("past", [f"歷屆成果\n114學年度{N}得獎名單", f"114學年度{N}得獎名單", f"歷屆競賽\n114學年度{N}\n113學年度{N}", f"114學年度{N}\n113學年度{N}"])
@pytest.mark.parametrize("due, year, day", [
    ("12月31日", 2026, (2026, 9, 1)), ("12月31日", 2026, (2026, 10, 31)), ("6月30日", 2027, (2027, 1, 2)), ("6月30日", 2027, (2027, 4, 15))])
def test_past_editions_do_not_say_which_year_this_one_is(shelf, past, due, year, day):
    """頁面下方列著去年的得獎名單，不代表這一場是去年的。"""
    assert shelf(N, f"{N}\n機械競賽 本屆報名截止：{due}\n{past}\n© {year} 甲乙協會", day)[0] == "open"


# ---- 學年度的各種寫法 ----
@pytest.mark.parametrize("title", ["115年度第2學期全國機械設計競賽", "115-2學期全國機械設計競賽", "甲乙大學機械系-115學年度全國機械設計競賽", "甲乙大學機械系/115學年度全國機械設計競賽",
                                   "115-116學年度全國機械設計競賽", "2026 Academic Year Zorvex Mechanical Design Contest"])
def test_ways_to_write_a_school_year(shelf, title):
    for day in ((2026, 12, 27), (2027, 1, 1), (2027, 2, 15)):
        assert shelf(title, f"{title}\n機械競賽 歡迎組隊報名，詳見附件簡章。", day)[0] == "open", day
    tab, due, quote = shelf(title, f"{title}\n機械競賽 報名截止：3月31日，請把握時間。", (2027, 1, 1))
    assert (tab, due) == ("open", None) and "3月31日" in quote


@pytest.mark.parametrize("text", ["115年度第2學期甲乙競賽", "115年第二學期甲乙競賽", "115-1學期甲乙競賽", "甲乙大學-115學年度甲乙競賽", "2026 Academic Year Zorvex Contest"])
def test_school_year_lasts_until_the_end_of_july(text):
    assert last_day(text) == date(2027, 7, 31)


@pytest.mark.parametrize("title, first", [
    (N, f"115學年度{N}"), (f"{N}（高中組）", f"115學年度{N}（高中組）"), ("全國ＡＩ機械設計競賽", "115學年度全國ＡＩ機械設計競賽"), ("全國AI機械設計競賽", "115學年度全國 ＡＩ 機械設計競賽"),
    (N, f"{N}（115學年度）"), (N, f"{N} 115學年度第2學期"), (N, f"115學年度\n{N}"), (N, f"115學年度國立甲乙科技大學機械工程學系主辦{N}"), ("龍騰盃", "115學年度龍騰盃")])
def test_school_year_written_beside_the_name(shelf, title, first):
    """學年度寫在名稱前面、後面、上一行都算；名稱有括號、全形字也要對得起來。"""
    text = f"{first}\n機械設計競賽，歡迎全國大專院校機械系同學組隊。\n報名截止：3月31日，請把握時間。"
    for day in ((2026, 12, 27), (2027, 1, 1), (2027, 3, 31)):
        tab, due, quote = shelf(title, text, day)
        assert (tab, due) == ("open", None) and "3月31日" in quote, day
    assert shelf(title, text, (2027, 4, 2))[:2] == ("closed", "2027-03-31")


@pytest.mark.parametrize("menu", ["115學年度碩士班招生", "115學年度行事曆", "115學年度新生入學"])
def test_menu_above_the_name_is_about_something_else(shelf, menu):
    assert shelf(N, f"{menu}\n{N}\n機械競賽 報名截止：6月30日，請把握時間。\n© 2026", (2026, 12, 26))[1] == "2026-06-30"


# ---- 日期不在這一屆的期間內 ----
@pytest.mark.parametrize("text", ["說明會：2026年9月20日\n報名截止：3月31日", "報名日期：2026年9月1日起\n作品收件截止：3月31日", "公告日期：2026年9月20日\n報名截止：3月31日"])
def test_spring_deadline_after_an_autumn_date(shelf, text):
    """前面寫著 2026 年 9 月的說明會，後面的 3 月 31 日是隔年，不是半年前。"""
    page = f"{SCHOOL}\n機械競賽 {text}"
    for day in ((2026, 12, 27), (2027, 2, 15), (2027, 3, 31)):
        assert shelf(SCHOOL, page, day)[0] == "open", day
    assert shelf(SCHOOL, page, (2027, 4, 2))[:2] == ("closed", "2027-03-31")


@pytest.mark.parametrize("text", ["說明會：2026年9月20日\n報名截止：3月31日", "報名日期：2026年9月1日起\n作品收件截止：3月31日", "開始報名：2026年9月1日\n報名截止：3月31日"])
def test_deadline_cannot_come_before_the_start(shelf, text):
    """名稱沒寫哪一年也一樣：開始報名之後才會截止。"""
    assert shelf(N, f"{N}\n機械競賽 {text}", (2026, 12, 27))[:2] == ("open", "2027-03-31")


def test_deadline_shortly_before_the_event_stays_in_the_same_year(shelf):
    """比賽在八月、七月底截止：115 學年度的競賽也可能在開學前就截止。"""
    assert shelf(SCHOOL, f"{SCHOOL}\n機械競賽 比賽日期：2026年8月20日\n報名截止：7月31日", (2026, 8, 5))[1] == "2026-07-31"


@pytest.mark.parametrize("title", [SCHOOL, M, "2026 甲乙機械設計競賽"])
@pytest.mark.parametrize("day", [(2026, 12, 27), (2027, 7, 31)])
def test_deadline_long_past_when_the_page_was_posted(shelf, title, day):
    """十二月才發布的頁面寫「10月15日截止」：標題寫明是這一屆的，就是兩個月前，不是明年十月。"""
    tab, due, _ = shelf(title, f"{title}\n發布日期：2026-12-20\n機械競賽 報名截止：10月15日，入選作品展出中。", day)
    assert tab != "open" and due in ("2026-10-15", None)


L = "第12屆甲乙機械設計競賽"


@pytest.mark.parametrize("title, text, days, want", [
    (L, f"{L}開始報名\n比賽日期：2026年11月20日(五)\n報名截止：9月30日", ((2026, 9, 1), (2026, 12, 27)), "2026-09-30"),
    (L, "線上報名已經開放，比賽日期：2026年11月20日\n報名截止：9月30日", ((2026, 9, 1), (2026, 12, 27)), "2026-09-30"),
    (L, "開始報名囉！\n決賽入圍說明會：2026年11月20日\n報名截止：9月30日", ((2026, 9, 1), (2026, 12, 27)), "2026-09-30"),
    ("2027 甲乙機械設計競賽", "機械競賽，歡迎同學踴躍報名。\n比賽日期：2027年10月16日\n報名日期：3月1日至7月20日", ((2027, 3, 10), (2027, 9, 1)), "2027-07-20"),
    ("Zorvex Mechanical Design Contest", "Registration opens soon\nCompetition date: November 20, 2026\nRegistration deadline: September 30", ((2026, 9, 1), (2026, 12, 27)), "2026-09-30"),
])
def test_deadline_is_in_the_same_year_as_the_event(shelf, title, text, days, want):
    """上一行、上一句的「開始報名」不是比賽日期的標籤。截止在比賽之前，和比賽同一年，不會變成明年。"""
    for day in days:
        assert shelf(title, f"{title}\n機械競賽 {text}", day)[:2] == ("open" if date(*day) <= date.fromisoformat(want) else "closed", want), day


@pytest.mark.parametrize("title", ["2026 甲乙機械設計競賽", "甲乙機械設計競賽"])
@pytest.mark.parametrize("text", [
    "開始報名：2026年12月1日\n報名截止：4月30日", "2026年12月1日(二)開始報名\n報名截止：4月30日", "開始報名\n2026年12月1日\n報名截止\n4月30日",
    "競賽報名系統2026年12月1日起開放，報名截止：4月30日", "說明會：2026年12月20日\n報名截止：4月30日",
    "Registration opens: December 1, 2026\nRegistration deadline: April 30", "Registration opens December 1, 2026 and the registration deadline is April 30."])
def test_registration_that_opens_in_december_closes_next_spring(shelf, title, text):
    """名稱寫 2026、十二月才開始報名：四月截止是隔年四月，不會比開始報名還早。"""
    assert shelf(title, f"{title}\n機械競賽 {text}", (2026, 12, 27))[:2] == ("open", "2027-04-30")


@pytest.mark.parametrize("title, text, day, want", [
    (L, f"發布日期：2026-08-20\n{L}開始報名\n比賽日期：2026年11月20日(五)\n報名截止：9月30日", (2026, 12, 27), ("closed", "2026-09-30")),
    ("2026 甲乙機械設計競賽", "發布日期：2026-12-01\n開始報名：2026年12月1日\n報名截止：4月30日", (2026, 12, 27), ("open", "2027-04-30")),
    ("甲乙機械設計競賽", "發布日期：2026-12-20\n報名至1月15日止。\n© 2025 甲乙協會", (2026, 12, 27), ("open", "2027-01-15")),
    (L, "發布日期：2026-10-20\n第一輪報名截止：11月30日\n第二輪作品繳交截止：1月31日", (2026, 12, 27), ("closed", "2026-11-30")),
])
def test_same_answers_when_the_posting_day_is_known(shelf, title, text, day, want):
    assert shelf(title, f"{title}\n機械競賽 {text}", day)[:2] == want


@pytest.mark.parametrize("day", [(2026, 11, 20), (2026, 12, 27)])
def test_footer_that_still_says_last_year(shelf, day):
    """年底看到「報名至1月15日止」，頁尾卻還是去年：多半是明年一月。看不準就留原文，不能當成已截止，否則隔天就從清單清掉。"""
    tab, due, quote = shelf("甲乙機械設計競賽", "機械競賽 報名至1月15日止。\n© 2025 甲乙協會", day)
    assert (tab, due) == ("open", None) and "1月15日" in quote


# ---- 名稱寫明是去年的 ----
@pytest.mark.parametrize("title, first", [(M, M), ("甲乙機械設計競賽", M), ("甲乙機械設計競賽", "甲乙機械設計競賽 2026")])
def test_last_years_contest_does_not_open_again(shelf, title, first):
    """頁尾的年份會自動更新，也快到「10月31日」了，還是去年那一場。"""
    for day in ((2026, 11, 3), (2027, 1, 26), (2027, 7, 10), (2027, 9, 5), (2027, 10, 20)):
        assert shelf(title, f"{first}\n機械競賽 報名截止：10月31日，請把握時間。\n© {day[0]} 甲乙協會", day)[0] != "open", day


def test_date_in_front_of_the_name_is_not_its_year(shelf):
    """「2026-12-20 某某競賽開始報名」是消息的日期。"""
    text = f"最新消息\n2026-12-20 {N}開始報名\n機械競賽 報名截止：3月31日\n© 2027 甲乙協會"
    assert shelf(N, text, (2027, 1, 26))[0] == "open"


@pytest.mark.parametrize("title, text", [
    ("甲乙機械設計競賽", "2026 甲乙機械設計競賽\n機械競賽 報名截止：3月31日\n2027-01-05 公布參賽須知"),                    # 內文另外提到今年
    ("甲乙機械設計競賽", "2019年甲乙機械設計競賽首次舉辦，至今已有上千人參加。\n機械競賽 報名截止：3月31日"),             # 介紹沿革
    ("甲乙機械設計競賽", "本系2025年獲甲乙盃銀獎，歡迎參加甲乙機械設計競賽。\n機械競賽 報名截止：3月31日"),
    ("甲乙機械成果競賽", "歷屆作品\n2025 甲乙機械成果競賽\n2027 甲乙機械成果競賽\n機械競賽 報名截止：3月31日"),         # 選單的「歷屆作品」在最上面
])
def test_unsure_edition_is_not_closed(shelf, title, text):
    """看不準是哪一屆時，照樣列出來、附上原文，不能當成去年的。"""
    for day in ((2027, 1, 10), (2027, 1, 26), (2027, 3, 31)):
        tab, due, quote = shelf(title, f"{text}\n© 2027 甲乙協會", day)
        assert (tab, due) == ("open", None) and "3月31日" in quote, day


@pytest.mark.parametrize("posted, due, want", [("2026-12-20", "4月30日", "2027-04-30"), ("2026-12-20", "2月10日", "2027-02-10"), ("2026-12-20", "10月15日", "2026-10-15"), ("2026-03-01", "4月30日", "2026-04-30")])
def test_deadline_is_the_likelier_side_of_the_posting_day(shelf, posted, due, want):
    """十二月發布、四月截止的是隔年四月；十月截止的是兩個月前。"""
    text = f"2026 甲乙機械設計競賽\n發布日期：{posted}\n機械競賽 報名截止：{due}"
    assert shelf("2026 甲乙機械設計競賽", text, tuple(map(int, posted.split("-"))))[1] == want


def test_items_out_of_order_stay_in_the_same_year(shelf):
    """「簡章開放下載：9月20日」寫在「報名期間：9月1日起」前面，差幾天而已，不是隔年。"""
    text = f"{M}\n機械競賽 簡章開放下載：2026年9月20日\n報名期間：9月1日至9月30日"
    assert shelf(M, text, (2026, 9, 21))[1] == "2026-09-30"


# ---- 活動日期 ----
@pytest.mark.parametrize("title, text, days, tab", [
    (SCHOOL, "報名截止：3月31日\n比賽日期：4月25日", ((2026, 12, 27), (2027, 1, 1), (2027, 2, 15), (2027, 3, 31)), "open"),
    (SCHOOL.replace("115", "2026-2027"), "歡迎組隊報名。\n比賽日期：11月20日", ((2026, 12, 27), (2027, 7, 31)), "closed"),
    (N, "歡迎組隊報名。\n比賽日期：4月25日", ((2027, 2, 15),), "open"),
    (M, "報名截止：12月31日\n比賽日期：1月20日", ((2026, 11, 20), (2026, 12, 31)), "open"),   # 比賽不會在截止之前
])
def test_event_without_a_year(shelf, title, text, days, tab):
    head = f"115學年度{N}" if title == N else title
    for day in days:
        assert shelf(title, f"{head}\n機械競賽 {text}", day)[0] == tab, day


@pytest.mark.parametrize("title, text, days, start", [
    ("2027 甲乙機械設計競賽", "報名截止：11月30日\n比賽日期：3月20日", ((2026, 12, 27), (2027, 3, 1), (2027, 4, 10)), "2027-03-20"),
    (SCHOOL, "報名截止：6月30日\n比賽日期：10月5日", ((2026, 12, 27), (2027, 4, 1)), "2026-10-05"),
    (M, "報名截止：12月31日\n比賽日期：1月20日", ((2026, 11, 20), (2026, 12, 31)), "2027-01-20"),
])
def test_event_day_belongs_to_the_edition_in_the_name(as_of, title, text, days, start):
    """名稱寫 2027、三月比賽，就是 2027 年三月；比完了不能又說成 2028 年三月。截止日還沒到、比賽日卻已過的，才是隔年。"""
    for day in days:
        now = as_of(*day)
        c = rules(title, f"{title}\n機械競賽，歡迎同學參加。\n{text}")
        assert str(c.event_start) == start, day
        db = Database(":memory:")
        db.save(c)
        assert bool(db.query(status="open")) is (date.fromisoformat(start) >= now), day
        db.close()


# ---- 分梯次報名 ----
@pytest.mark.parametrize("title, text, days, over, last", [
    (M, "第一梯次報名截止：9月15日\n第二梯次報名截止：12月31日", ((2026, 8, 20), (2026, 10, 20), (2026, 12, 27)), (2027, 1, 5), "2026-12-31"),
    (M, "第一梯次報名截止：2026年9月15日\n第二梯次報名截止：2026年12月31日", ((2026, 8, 20), (2026, 12, 27)), (2027, 1, 5), "2026-12-31"),
    (M, "第一波報名截止：2026年3月31日\n第二波報名截止：2026年10月31日", ((2026, 3, 1), (2026, 6, 1)), (2026, 11, 5), "2026-10-31"),
    (M, "高中組報名截止：9月15日\n大專組報名截止：12月31日", ((2026, 10, 20),), (2027, 1, 5), "2026-12-31"),
    (SCHOOL, "上學期報名截止：10月15日\n下學期報名截止：3月31日", ((2026, 9, 20), (2026, 12, 27), (2027, 2, 15)), (2027, 4, 2), "2027-03-31"),
    (SCHOOL, "第1學期報名截止：2026年10月15日\n第2學期報名截止：2027年3月31日", ((2026, 9, 20), (2026, 12, 27), (2027, 2, 15)), (2027, 4, 2), "2027-03-31"),
])
def test_contest_stays_open_until_its_last_round(shelf, title, text, days, over, last):
    """第一梯次截止了，還有第二梯次可以報名。"""
    for day in days:
        assert shelf(title, f"{title}\n機械競賽 {text}", day)[0] == "open", day
    assert shelf(title, f"{title}\n機械競賽 {text}", over)[:2] == ("closed", last)


@pytest.mark.parametrize("text, want", [
    ("第一輪報名截止：2026年11月30日\n第二輪作品繳交截止：2027年1月31日", "2026-11-30"),
    ("第一輪報名截止：2026年11月30日\n第二輪作品收件截止：2027年1月31日", "2026-11-30"),
    ("上學期報名截止：2026年10月15日\n下學期成果報告繳交截止：2027年5月31日", "2026-10-15"),
    ("第一期報名截止：2026年11月30日\n第二期期末報告收件截止：2027年1月31日", "2026-11-30"),
    ("第一次收件截止：2026年11月30日\n第二次收件截止(限入選隊伍)：2027年1月31日", "2026-11-30"),
])
def test_handing_in_work_later_is_not_another_round(shelf, text, want):
    """第二輪、下學期要交的是作品或報告，只有已經報名的人才交，不代表現在還能報名。"""
    assert shelf(L, f"{L}\n機械競賽 {text}", (2026, 12, 27))[:2] == ("closed", want)


@pytest.mark.parametrize("text", ["第一輪徵件截止：2026年11月30日\n第二輪徵件截止：2027年1月31日", "第一次報名截止：2026年11月30日\n第二次報名截止：2027年1月31日",
                                  "第一期收件截止：2026年11月30日\n第二期收件截止：2027年1月31日"])
def test_second_call_for_entries_is_another_round(shelf, text):
    assert shelf(L, f"{L}\n機械競賽 {text}", (2026, 12, 27))[:2] == ("open", "2027-01-31")


def test_quote_is_about_the_round_still_open(shelf):
    text = f"{M}\n機械競賽 第一梯次報名截止：9月15日\n第二梯次報名截止：12月31日"
    assert "9月15日" in shelf(M, text, (2026, 8, 20))[2]
    due, quote = shelf(M, text, (2026, 10, 20))[1:]
    assert due is None and "第二梯次" in quote and "12月31日" in quote and "9月15日" not in quote   # 沒寫年份，只留原文


# ---- 每天更新的清單 ----
@pytest.mark.parametrize("text, first, over", [
    (f"2026 {N}\n機械競賽 報名至1月15日止。", (2026, 12, 20), (2027, 1, 20)), (f"{N}\n機械競賽 報名至4月20日止。\n© 2026 甲乙協會", (2027, 1, 2), (2027, 4, 25))])
def test_undated_contest_closes_once_its_day_has_passed(daily, text, first, over):
    """不確定是哪一年的先列著；那一天過了，不論是哪一年都截止了，不能再列半年。"""
    assert daily({URL: (N, text)}, first) and not daily({URL: (N, text)}, over)


def test_summer_deadline_of_the_next_school_year_does_not_come_back(daily):
    """「116 學年度，6月30日截止」在六月截止後，九月重讀同一頁不能又變成明年六月才截止。"""
    title = SCHOOL.replace("115", "116")
    page = {URL: (title, f"{title}\n機械競賽 報名至6月30日止。")}
    assert daily(page, (2027, 6, 1))
    for day in ((2027, 7, 13), (2027, 9, 7), (2027, 9, 21), (2028, 5, 1)):
        assert not daily(page, day), day


@pytest.mark.parametrize("first, name", [(f"116學年度{N}", f"116學年度{N}"), (f"{N}（116學年度）", f"116學年度{N}"), (f"116學年度\n{N}", f"116學年度{N}")])
def test_school_year_written_only_in_the_text_lasts_all_year(daily, first, name):
    """標題沒寫學年度、內文才寫：六月截止、清掉之後，九月重讀同一頁不能又變成可報名。"""
    page = {URL: (N, f"{first}\n機械競賽，歡迎高中職同學組隊報名，報名至6月30日止。")}
    assert daily(page, (2027, 6, 1)) == [name]
    for day in ((2027, 7, 13), (2027, 9, 7), (2027, 9, 21), (2028, 5, 1)):
        assert not daily(page, day), day
    assert daily(page, (2028, 5, 1), "closed") == [name]


def test_english_school_year_written_only_in_the_text(daily):
    title = "Zorvex Mechanical Design Contest"
    page = {URL: (title, f"2027-2028 Academic Year {title}\nMechanical engineering student contest. Register by June 30.")}
    daily(page, (2027, 6, 1))
    for day in ((2027, 7, 13), (2027, 9, 7), (2027, 9, 21)):
        assert not daily(page, day), day


@pytest.mark.parametrize("title, kept", [("2026 甲乙大學機械設計競賽", False), ("甲乙大學機械設計競賽", False), ("115學年度甲乙大學機械設計競賽", True)])
def test_closed_contests_are_cleared_after_two_months(daily, title, kept):
    """只有學年度的留到學年過完；名稱剛好有「學」字的一般競賽照樣清掉，清單才不會越積越多。"""
    page = {URL: (title, f"{title}\n機械競賽 報名截止：2026年9月30日")}
    assert daily(page, (2026, 9, 1)) and daily(page, (2026, 10, 15), "closed")
    assert bool(daily(page, (2026, 12, 15), "all")) is kept and not daily(page, (2026, 12, 15))


@pytest.mark.parametrize("first", ["沒寫學年度的", "寫了學年度的"])
def test_merged_contest_lasts_as_long_as_its_school_year(daily, first):
    """兩個網頁講同一場，只有一個寫了學年度：先找到哪一個，結果都一樣。"""
    plain = {URL: (N, f"{N}\n機械競賽 歡迎組隊報名，詳見附件簡章。")}
    named = {"https://b.zz.edu.tw/n": (SCHOOL, f"{SCHOOL}\n機械競賽 報名至3月31日止。")}
    assert daily(plain if first == "沒寫學年度的" else named, (2026, 12, 20))
    for day in ((2026, 12, 27), (2027, 1, 3), (2027, 3, 7), (2027, 3, 14), (2027, 3, 30)):
        assert len(daily({**plain, **named}, day)) == 1, day
    assert not daily({**plain, **named}, (2027, 4, 4))


@pytest.mark.parametrize("older, later, due", [
    ("第20屆甲乙抗震大作戰", "第22屆甲乙抗震大作戰", date(2026, 10, 13)),
    ("2026甲乙盃火箭競賽", "2027甲乙盃火箭競賽", date(2026, 11, 13)),
    ("第十六屆甲乙智慧機器手實作競賽", "第18屆甲乙智慧機器手實作競賽", None),
])
def test_undated_older_edition_goes(older, later, due, tmp_path, as_of):
    """同一系列已經有更新的一屆，沒寫日期的舊一屆一定辦完了，不能列成還能報名。收藏的留著。"""
    as_of(2026, 12, 27)
    db = Database(tmp_path / "t.db")
    for star in (False, True):
        run = db.start_run("x")
        cid = db.save(Contest(older, "https://a.example/old", "web", ["mechanical"]), run)
        db.flag(cid, star, None)
        db.save(Contest(later, "https://a.example/new", "web", ["mechanical"], deadline=due, deadline_quote="x" if due else ""), run)
        db.end_run(run, "done")
        names = {r["name"] for r in db.query(status="")}
        assert later in names and (older in names) == star, names
    db.close()


def test_region_number_written_both_ways_is_one_contest():
    assert same_contest(norm_name("IEEE R8 Student Paper Contest"), None, norm_name("IEEE REGION 8 STUDENT PAPER CONTEST 2027"), 2027)
    assert not same_contest(norm_name("IEEE R8 Student Paper Contest"), None, norm_name("IEEE Region 10 Student Paper Contest"), None)


# ---- 各校自己的收件日 ----
OWN = [(date(2027, 2, 19), "校內收件截止日為2027年2月19日"), (date(2027, 1, 28), "本系收件截止日:參賽資料請於 2027年1月28日"), (date(2027, 1, 25), "校內報名期間:即日起至2027年1月25日止")]


def test_schools_with_different_deadlines_show_the_next_one(as_of, tmp_path):
    """列最晚的那一校，其他學校的人會錯過自己學校的收件日。"""
    as_of(2026, 12, 28)
    db = Database(tmp_path / "own.db")
    for n, (day, quote) in enumerate(OWN):
        cid = db.save(Contest("2027全國甲乙製作競賽", f"https://s{n}.zz.edu.tw/1", "web", deadline=day, deadline_quote=quote))
    seen = []
    for day in ((2026, 12, 28), (2027, 1, 26), (2027, 1, 29), (2027, 2, 20)):
        as_of(*day)
        db.end_run(db.start_run("x"), "done")
        seen.append(db.query(cid=cid)[0]["deadline"])
    assert seen == ["2027-01-25", "2027-01-28", "2027-02-19", "2027-02-19"]
    db.close()


@pytest.mark.parametrize("quotes, due", [
    (["校內收件截止日為2027年1月25日", "報名截止日：2027年3月10日", "報名截止日：2027年3月10日"], "2027-03-10"),   # 兩個來源都寫的才是主辦單位的
    (["報名截止日：2027年3月10日", "報名截止日：2027年1月25日"], "2027-03-10"),                                   # 看不出是哪一校的，照舊用先找到的
    (["報名截止日：2027年3月10日", "校內收件截止日為2027年1月25日"], "2027-03-10"),                               # 只有一校另訂，不代表大家都要提早
])
def test_one_school_does_not_decide_for_everyone(as_of, tmp_path, quotes, due):
    as_of(2026, 12, 28)
    db = Database(tmp_path / "own.db")
    for n, quote in enumerate(quotes):
        cid = db.save(Contest("2027全國甲乙製作競賽", f"https://s{n}.zz.edu.tw/1", "web", deadline=date(2027, 3, 10) if "3月" in quote else date(2027, 1, 25), deadline_quote=quote))
    db.end_run(db.start_run("x"), "done")
    assert db.query(cid=cid)[0]["deadline"] == due
    db.close()


# ---- 程式更新後，用存下來的網頁重新整理 ----
def upgraded(path, items, sql=""):
    """先用舊版的樣子存好，再開一次讓它升級。items：(競賽, 內文, 網頁標題)，標題和名稱相同時不必寫。sql：存好後再改的地方。"""
    db = Database(path)
    for c, text, *title in items:
        db.save(c)
        db.save_page(c.url, *(title or [c.name]), text)
    if sql:
        db._c.execute(sql)
        db._c.commit()
    db._c.execute("PRAGMA user_version=1")
    db.close()
    db = Database(path)
    rows = {r["name"]: r for r in db.query(status="all")}
    db.close()
    return rows


def test_upgrade_marks_yearly_contests(as_of, tmp_path):
    as_of(2026, 12, 28)
    c = Contest("甲乙人工智慧創新獎", "https://a.zz.tw/1", "web", domains=["ai"], deadline=date(2027, 1, 18), deadline_quote="報名截止日：2027年1月18日")
    row = upgraded(tmp_path / "u.db", [(c, "甲乙人工智慧創新獎\n人工智慧競賽，2027年邁入第13年，歡迎組隊報名。\n報名截止日：2027年1月18日")])["甲乙人工智慧創新獎"]
    assert row["recur"] == 2 and "第13年" in row["recur_note"]


def test_upgrade_drops_contests_already_decided(as_of, tmp_path):
    """得獎者幾年前就公布了，還列成可以報名。"""
    as_of(2026, 12, 28)
    old = "{0}\nThe {0} is a satellite competition for university teams.\nWINNERS ANNOUNCEMENT\nZorb University won first prize on 21 September 2022."
    names = ["Zorb CubeSat Challenge", "Vexil CubeSat Challenge", "Nuvra CubeSat Challenge"]
    items = [(Contest(n, f"https://z{k}.example/1", "web", domains=["space"], recur=2 if k == 1 else 0, recur_note="每年舉辦" if k == 1 else ""), old.format(n)) for k, n in enumerate(names)]
    items[2] = (items[2][0], f"{names[2]}\nThe {names[2]} is a satellite competition for university teams. Registration opens soon.")
    rows = upgraded(tmp_path / "u.db", items)
    assert names[0] not in rows and names[2] in rows          # 沒公布得獎者的照舊
    assert rows[names[1]]["event_end"] == "2022-09-21"         # 每年辦的留著等下一屆，標成已結束


def test_upgrade_brings_the_quote_up_to_date(as_of, tmp_path):
    """日期沒變、只是原文多引了「本系」：升級後也看得到，並據此挑日期。"""
    as_of(2026, 12, 28)
    text = "2027全國甲乙機械設計競賽\n機械競賽，歡迎組隊參加。\n{}。"
    items = [(Contest("2027全國甲乙機械設計競賽", f"https://s{n}.zz.edu.tw/1", "web", domains=["mechanical"], deadline=day, deadline_quote=q), text.format(line)) for n, (day, q, line) in enumerate([
        (date(2027, 2, 19), "收件截止日為2027年2月19日中午12點", "校內收件截止日為2027年2月19日中午12點前送達"), (date(2027, 1, 28), "收件截止日為2027年1月28日中午12點", "本系收件截止日為2027年1月28日中午12點前送達")])]
    row = upgraded(tmp_path / "u.db", items)["2027全國甲乙機械設計競賽"]
    assert row["deadline"] == "2027-01-28" and "本系收件" in row["deadline_quote"]


@pytest.mark.parametrize("day, quote, own", [
    (date(2027, 1, 25), "校內報名期間:即日起至2027年1月25日止", True), (date(2027, 1, 25), "報名截止日：2027年1月25日", False), (None, "校內報名至1月25日止", False)])
def test_list_says_the_deadline_is_one_schools_own(as_of, day, quote, own):
    as_of(2026, 12, 28)
    db = Database(":memory:")
    cid = db.save(Contest("2027全國甲乙製作競賽", "https://s.zz.edu.tw/1", "web", deadline=day, deadline_quote=quote))
    assert db.query(cid=cid)[0]["own_date"] is own
    db.close()


def test_upgrade_reads_the_edition_in_the_page_title(as_of, tmp_path):
    as_of(2026, 12, 28)
    c = Contest("甲乙機械設計論文徵稿", "https://a.zz.tw/1", "web", domains=["mechanical"], recur=1, recur_note="本屆")
    row = upgraded(tmp_path / "u.db", [(c, "甲乙機械設計論文競賽\n機械設計競賽，歡迎投稿。", "第十五屆甲乙機械設計論文競賽")])["甲乙機械設計論文徵稿"]
    assert row["recur"] == 2


@pytest.mark.parametrize("second, due", [("January 21, 2027", "2027-01-21"), ("November 21, 2026", "2026-11-21")])
def test_upgrade_reopens_a_contest_when_another_group_can_still_enter(as_of, tmp_path, second, due):
    """舊版只讀到第一組的截止日，那一組截止後整場就從可報名消失。"""
    as_of(2026, 12, 28)
    c = Contest("Zorb Robotics Cup", "https://z.example/1", "web", domains=["robotics"], deadline=date(2026, 10, 14), deadline_quote="October 14, 2026")
    text = ("Zorb Robotics Cup\nThe Zorb Robotics Cup is a robotics competition for university teams.\nOctober 14, 2026\n– Registration closes for full academic-year participation.\n"
            f"{second}\n– Registration closes for single-semester participation.")
    row = upgraded(tmp_path / "u.db", [(c, text)])["Zorb Robotics Cup"]
    assert row["deadline"] == due and len(row["rounds"]) == 2


@pytest.mark.parametrize("main", ["https://z.example/1", "https://a.example/1"])
def test_groups_win_over_a_page_that_mentions_one_date(as_of, tmp_path, main):
    """另一頁只寫了一個更晚的日期；不論合併後以哪一頁為主，都用最近、還沒過的那一組。"""
    as_of(2026, 12, 28)
    about = "Zorb Robotics Cup{0}The Zorb Robotics Cup is a robotics competition for university teams.{0}".format("\n")
    groups = "\n".join(["October 14, 2026", "– Registration closes for full academic-year participation.", "January 21, 2027", "– Registration closes for single-semester participation."])
    items = [(Contest("Zorb Robotics Cup", url, "web", domains=["robotics"], deadline=date(2026, 10, 14), deadline_quote="October 14, 2026"), about + text)
             for url, text in (("https://z.example/1", groups), ("https://a.example/1", "Registration deadline: March 1, 2027."))]
    row = upgraded(tmp_path / "u.db", items, f"UPDATE contests SET url='{main}'")["Zorb Robotics Cup"]
    assert row["deadline"] == "2027-01-21" and len(row["rounds"]) == 2


@pytest.mark.parametrize("start, end, want", [
    (date(2027, 5, 28), date(2027, 5, 30), None),            # 同名活動的另一站
    (date(2027, 4, 9), date(2027, 4, 11), "2027-04-11"),     # 同一場，補上結束日
    (None, date(2026, 12, 27), "2026-12-27"),                # 只說已經結束
])
def test_end_day_must_belong_to_the_same_event(as_of, start, end, want):
    """「4 月 9 日」和另一站的「5 月 28 到 30 日」，不能拼成「4 月 9 日到 5 月 30 日」。"""
    as_of(2026, 12, 28)
    db = Database(":memory:")
    cid = db.save(Contest("2027 Zorb Defense Tech Hackathon", "https://a.example/1", "web", event_start=date(2027, 4, 9)))
    assert db.save(Contest("2027 Zorb Defense Tech Hackathon", "https://b.example/2", "web", event_start=start, event_end=end)) == cid
    row = db.query(cid=cid)[0]
    assert (row["event_start"], row["event_end"]) == ("2027-04-09", want)
    db.close()


@pytest.mark.parametrize("text", [
    "第一波徵件：即日起至2026年12月15日止\n第二波收件：2027年1月2日至2027年1月31日止", "第一輪報名截止：2026年12月15日\n第二輪徵件截止：2027年1月31日", "第一波作品收件截止：2026年12月15日\n第二波徵件截止：2027年1月31日",
    "第一波報名截止（繳交簡報）：2026年12月15日\n第二波報名截止（繳交簡報）：2027年1月31日", "第一波報名截止：2026年12月15日\n第二波報名截止（含成果報告上傳）：2027年1月31日"])
def test_second_chance_in_other_words(shelf, text):
    """兩波用的字不同，或括號裡寫要交什麼，第二波一樣可以報名。"""
    assert shelf(L, f"{L}\n機械競賽 {text}", (2026, 12, 27))[:2] == ("open", "2027-01-31")


def saved(db, *items):
    """items 是 (網址, 截止日, 原文)，同一場競賽的不同網頁。"""
    for url, day, quote in items:
        db.save(Contest("2027全國甲乙機械設計競賽", url, "web", ["mechanical"], deadline=day, deadline_quote=quote))
    db.end_run(db.start_run("x"), "done")
    row, = db.query(status="all")
    return row["deadline"], len(db.query(status="open"))


HOST = ("https://jia.example/", date(2027, 5, 31), "報名截止日期：2027年5月31日")
SCHOOLS = [("https://me.aaa.edu.tw/1", date(2027, 3, 10), "校內報名截止：2027年3月10日"), ("https://me.bbb.edu.tw/2", date(2027, 3, 15), "校內收件截止：2027年3月15日")]


@pytest.mark.parametrize("items", [[HOST, *SCHOOLS], [*SCHOOLS, HOST], [SCHOOLS[0], HOST], [HOST, SCHOOLS[1]]])
def test_host_deadline_wins_over_the_schools_own(as_of, items):
    """各校先收件、再送主辦單位：主辦單位的日期最晚。學校的都過了，也不能當成整場截止。"""
    db = Database(":memory:")
    for day in ((2027, 2, 20), (2027, 3, 12), (2027, 3, 20)):
        as_of(*day)
        assert saved(db, *items) == ("2027-05-31", 1), day
    as_of(2027, 6, 2)
    assert saved(db, *items) == ("2027-05-31", 0)
    db.close()


def test_schools_take_turns_when_the_host_is_not_found(as_of):
    db = Database(":memory:")
    early = ("https://me.ccc.edu.tw/3", date(2027, 2, 25), "報名時間：即日起至2027年2月25日")  # 比各校都早的，多半是說明會之類
    for day, want in (((2027, 2, 20), ("2027-03-10", 1)), ((2027, 3, 12), ("2027-03-15", 1)), ((2027, 3, 20), ("2027-03-15", 0))):
        as_of(*day)
        assert saved(db, *SCHOOLS, early) == want
    db.close()


@pytest.mark.parametrize("order", [(0, 1), (1, 0), (0, 1, 1)])
def test_day_given_by_the_platform_is_kept(as_of, order):
    """平台寫 2027 年 3 月，官網還放著去年的日期：以平台的為準。"""
    as_of(2026, 12, 28)
    url, db = "https://hackzorb.example/", Database(":memory:")
    items = [Contest("HackZorb 2027", url, "mlh", ["hackathon"], event_start=date(2027, 3, 6), event_end=date(2027, 3, 7)), Contest("HackZorb", url, "web", ["hackathon"], event_start=date(2026, 3, 7), event_end=date(2026, 3, 8))]
    for i in order:
        db.save(items[i])
    db.end_run(db.start_run("x"), "done")
    row, = db.query(status="open")
    assert (row["event_start"], row["event_end"]) == ("2027-03-06", "2027-03-07")
    db.close()


@pytest.mark.parametrize("second, due", [(date(2027, 3, 15), "2027-03-15"), (None, "2027-03-15")])
@pytest.mark.parametrize("flip", [False, True])
def test_school_year_and_spring_year_are_one_contest(as_of, second, due, flip):
    """「115學年度某某盃」的截止日在 2027 年 3 月，和「2027某某盃」是同一場，不是前一屆。"""
    as_of(2026, 12, 28)
    db = Database(":memory:")
    items = [Contest("115學年度旺積盃機械設計競賽", "https://me.aaa.edu.tw/1", "web", ["mechanical"], deadline=date(2027, 3, 15), deadline_quote="報名截止日期：2027年3月15日"),
             Contest("2027旺積盃機械設計競賽", "https://me.bbb.edu.tw/2", "web", ["mechanical"], deadline=second, deadline_quote="報名截止日期：2027年3月15日" if second else "")]
    for c in items[::-1] if flip else items:
        db.save(c)
    db.end_run(db.start_run("x"), "done")
    row, = db.query(status="all")
    assert row["deadline"] == due and "前一屆" not in row["recur_note"]
    db.close()


@pytest.mark.parametrize("other, day", [("2026旺積盃機械設計競賽", date(2026, 3, 15)), ("2028旺積盃機械設計競賽", date(2028, 3, 15)), ("2027旺積盃機械設計競賽", date(2027, 10, 15)), ("114學年度旺積盃機械設計競賽", date(2026, 3, 15))])
def test_school_year_next_to_another_edition(as_of, other, day):
    as_of(2026, 12, 28)
    a = {"name": "115學年度旺積盃機械設計競賽", "deadline": "2027-03-15"}
    b = {"name": other, "deadline": day.isoformat()}
    rows = [r | {"norm": norm_name(r["name"]), "year": latest_year(r["name"]), "organizer": "", "url": "", "event_start": None} for r in (a, b)]
    assert not same_event(*rows) and not same_event(*rows[::-1])


W = "旺積盃機械設計競賽"
ENTER = "主辦單位：甲乙協會\n機械設計競賽歡迎大專學生組隊報名。\n本競賽每年舉辦一次。\n"


@pytest.mark.parametrize("old, due, first, title, day, later, then", [
    ("115學年度" + W, "2026年10月15日", (2026, 9, 20), "2027" + W, (2027, 3, 1), "2027年10月20日", (2027, 9, 1)),
    ("114學年度" + W, "2026年3月10日", (2026, 2, 1), "2026" + W, (2026, 7, 1), "2026年10月20日", (2026, 9, 1)),
    ("115學年度全國技專校院機械實務專題製作競賽", "2026年12月25日", (2026, 12, 1), "2027全國技專校院機械實務專題製作競賽", (2027, 1, 5), "2027年5月20日", (2027, 3, 1))])
def test_next_edition_without_a_date_is_not_the_closed_school_year(daily, old, due, first, title, day, later, then):
    """「115學年度」那一場已經截止了，新公告的「2027」還沒寫日期：是下一屆，不能併進已截止的那一場。"""
    assert daily({"https://me.aaa.edu.tw/n/1": (old, f"{old}\n{ENTER}報名截止日期：{due}")}, first) == [old]
    page = {"https://jia.example.org/a": (title, f"{title}\n{ENTER}報名辦法將於近日公告，詳見簡章。")}
    assert daily(page, day) == [title]
    page = {"https://jia.example.org/a": (title, f"{title}\n{ENTER}報名截止日期：{later}")}
    assert daily(page, then) == [title]


@pytest.mark.parametrize("old, due, title, second, day", [
    ("115學年度全國專題實作競賽", date(2026, 12, 10), "2027全國專題實作競賽", date(2027, 5, 10), (2027, 3, 1)),
    ("115學年度第1學期甲乙大學程式設計競賽", date(2026, 11, 20), "2027甲乙大學程式設計競賽", date(2027, 4, 20), (2027, 3, 1)),
    ("114學年度" + W, date(2026, 3, 15), "2026" + W, date(2026, 7, 20), (2026, 5, 1))])
@pytest.mark.parametrize("flip", [False, True])
def test_two_contests_in_one_school_year(as_of, tmp_path, old, due, title, second, day, flip):
    """同一個學年裡秋天辦一場、春天又辦一場：截止日差好幾個月，不能併成已截止的那一場。升級時也一樣。"""
    as_of(*day)
    items = [Contest(n, f"https://{h}.example.org/1", "web", ["mechanical"], deadline=d, deadline_quote=f"報名截止日期：{d.year}年{d.month}月{d.day}日") for n, h, d in ((old, "aaa", due), (title, "bbb", second))]
    db = Database(":memory:")
    for c in items[::-1] if flip else items:
        db.save(c)
    db.end_run(db.start_run("x"), "done")
    assert [(r["name"], r["deadline"]) for r in db.query(status="open")] == [(title, second.isoformat())]
    db.close()
    rows = upgraded(tmp_path / "u.db", [(c, f"{c.name}\n{ENTER}{c.deadline_quote}") for c in items])
    assert rows[title]["deadline"] == second.isoformat()


ZEN = "Zorb Robotics Challenge 2027"


@pytest.mark.parametrize("source, url, title, text, was, now", [
    ("contestwatchers", "https://www.contestwatchers.com/zorb-2027/", ZEN, "Zorb Robotics Challenge is an international robotics competition for university students.\nDeadline: {}", "December 31, 2026", "January 31, 2027"),
    ("bhuntr", "https://bhuntr.com/tw/competitions/zorb", "2027" + W, ENTER + "報名截止日期：{}", "2026年12月31日", "2027年1月31日（延長報名）")])
@pytest.mark.parametrize("again", [("web",), ("web", "bhuntr", "web")])
def test_extended_deadline_found_by_a_search_engine(as_of, source, url, title, text, was, now, again):
    """這些網站的日期本來就是從網頁內文讀的：搜尋引擎又找到同一頁、寫著延長了，要跟著改。"""
    db = Database(":memory:")
    for day, src, due in (((2026, 12, 1), source, was), *(((2026, 12, 28), s if s == "web" else source, now) for s in again), ((2027, 1, 2), "web", now)):
        as_of(*day)
        db.save(from_rules(RawItem(src, url, title), title, f"{title}\n{text.format(due)}"))
        db.end_run(db.start_run("x"), "done")
    row, = db.query(status="open")
    assert row["deadline"] == "2027-01-31"
    db.close()


def test_platform_that_never_gave_the_deadline(as_of):
    """平台只寫活動日期，截止日是從官網讀的：官網延長、換成下一屆，都要跟著改。官網還放著更早的日期就不改。"""
    url, db = "https://hackzorb.example/", Database(":memory:")
    page = "{0}\nHackZorb is the annual 36-hour student hackathon where teams of students build artificial intelligence and robotics projects and compete for prizes.\nApplication deadline: {1}\nPrizes\nRegister now to participate in the hackathon.\nFAQ"

    def read(day, title, due):
        as_of(*day)
        if c := from_rules(RawItem("web", url, title), title, page.format(title, due)):
            db.save(c)
        db.end_run(db.start_run("x"), "done")
        row, = db.query(status="all")
        return row["deadline"], len(db.query(status="open"))
    as_of(2026, 12, 20)
    db.save(Contest("HackZorb 2027", url, "mlh", ["hackathon"], event_start=date(2027, 3, 6), event_end=date(2027, 3, 7)))
    assert read((2026, 12, 28), "HackZorb 2027", "January 5, 2027") == ("2027-01-05", 1)
    assert read((2027, 1, 4), "HackZorb 2027", "January 25, 2027") == ("2027-01-25", 1)
    assert read((2027, 1, 8), "HackZorb 2027", "January 25, 2026") == ("2027-01-25", 1)
    assert read((2027, 11, 20), "HackZorb 2028", "January 7, 2028") == ("2028-01-07", 1)
    db.close()


@pytest.mark.parametrize("line", [
    "請至本系統報名，截止日期：2027年3月31日", "本系統報名截止時間：2027年3月31日 17:00", "請於2027年3月31日前至本系統完成報名", "請至本系統報名，2027年3月31日截止", "線上報名：即日起至2027年3月31日止，請登入本系統申請",
    "本系列競賽報名截止日：2027年3月31日", "本系列賽報名截止：2027年3月31日", "校內外報名截止日期：2027年3月31日", "各校應先辦理校內初選，報名截止日期：2027年3月31日", "參賽隊伍須經校內初選，由學校統一於2027年3月31日前報名",
    "各校完成校內甄選後，於2027年3月31日前上網報名", "報名期限：各校經校內初選後，於2027年3月31日前函送名單"])
def test_words_in_the_hosts_rules_are_not_one_schools_day(as_of, line):
    """「本系統」「本系列」「校內外」「校內初選後」不是某一校自己的收件日：主辦單位的截止日比各校都晚，以它為準。"""
    as_of(2026, 12, 28)
    title, db = "2027全國大專校院機械設計競賽", Database(":memory:")
    for url, text in (("https://mdc.example.org.tw/", f"{ENTER}{line}"), ("https://me.aaa.edu.tw/news/1", "轉知甲乙協會舉辦之機械設計競賽。\n校內報名截止：2027年3月5日，送系辦彙整。")):
        db.save(from_rules(RawItem("web", url, title), title, f"{title}\n{text}"))
    db.end_run(db.start_run("x"), "done")
    row, = db.query(status="open")
    assert row["deadline"] == "2027-03-31" and not row["own_date"]
    db.close()


@pytest.mark.parametrize("title", [N, "115學年度" + N])
def test_spring_deadline_announced_before_the_school_year(daily, title):
    """四月就公告「115 學年度，3月31日截止」：說的是 2027 年三月，不能當成上個月已截止。"""
    text = f"{title}\n115學年度{N}\n主辦單位：甲乙協會\n機械設計競賽徵求大專學生作品。\n報名截止日期：3月31日\n決賽日期：4月20日"
    for day in ((2026, 4, 25), (2026, 7, 14), (2026, 8, 20), (2026, 10, 12), (2027, 1, 30)):
        assert daily({URL: (title, text)}, day), day
    assert not daily({URL: (title, text)}, (2027, 4, 10))


def test_undated_contest_of_another_host_is_not_an_old_edition(as_of):
    """只有主題的名稱（無人機創意競賽）很多單位都在用；不知道主辦是誰時，不能因為屆次比較小就刪掉。"""
    as_of(2026, 12, 28)
    db = Database(":memory:")
    db.save(Contest("第三屆無人機創意競賽", "https://a.example/r", "web", ["drone"]))
    db.save(Contest("第十二屆無人機創意競賽", "https://b.example/s", "web", ["drone"], deadline=date(2027, 3, 31), deadline_quote="報名截止日期：2027年3月31日"))
    db.end_run(db.start_run("x"), "done")
    assert len(db.query(status="all")) == 2
    db.close()


def test_upgrade_keeps_this_edition_next_to_last_years_winners(as_of, tmp_path):
    as_of(2026, 12, 28)
    pages = [("2027甲乙盃機械設計競賽", "主辦單位：甲乙協會\n機械設計競賽徵求大專學生作品，報名辦法詳見簡章。\n往屆成果\n2026得獎名單\n2026年6月10日公布", 0),
             ("2027 Zorvex Mechanical Design Competition", "An annual mechanical design competition for student teams. Registration opens in January.\nJune 10, 2026 - The 2026 winners have been announced!", 2),
             ("丙丁盃機械設計競賽", "機械設計競賽徵求大專學生作品。\n報名截止：1月15日\n第九屆得獎名單\n金牌：甲乙大學（2026年5月20日頒獎）", 0)]
    items = [(Contest(n, f"https://z{i}.example/1", "web", domains=["mechanical"], recur=level, recur_note="每年舉辦" if level else ""), f"{n}\n{t}") for i, (n, t, level) in enumerate(pages)]
    rows = upgraded(tmp_path / "u.db", items)
    assert set(rows) == {n for n, _, _ in pages} and not any(r["event_end"] for r in rows.values())


@pytest.mark.parametrize("topic", ["專題製作競賽", "機器人競賽", "程式設計競賽", "無人機創意競賽"])
@pytest.mark.parametrize("flip", [False, True])
def test_common_name_at_another_school_stays_apart(topic, flip, as_of):
    """「115學年度專題製作競賽」和「2027專題製作競賽」都沒寫主辦單位：很可能是兩個學校各辦各的，併起來就看不到較晚截止的那一場。"""
    as_of(2026, 12, 28)
    items = [Contest("115學年度" + topic, "https://me.aaa.edu.tw/1", "web", ["mechanical"], deadline=date(2027, 1, 10), deadline_quote="報名截止日期：2027年1月10日"),
             Contest("2027" + topic, "https://ee.bbb.edu.tw/2", "web", ["mechanical"], deadline=date(2027, 2, 25), deadline_quote="報名截止日期：2027年2月25日")]
    db = Database(":memory:")
    for x in items[::-1] if flip else items:
        db.save(x)
    assert len(db.query(status="open")) == 2
    as_of(2027, 1, 20)
    assert [r["deadline"] for r in db.query(status="open")] == ["2027-02-25"]


def test_common_name_from_the_same_host_is_one_contest(as_of):
    as_of(2026, 12, 28)
    db = Database(":memory:")
    db.save(Contest("115學年度專題製作競賽", "https://me.aaa.edu.tw/1", "web", ["mechanical"], deadline=date(2027, 1, 10), organizer="甲乙科技大學機械系"))
    db.save(Contest("2027專題製作競賽", "https://bhuntr.com/tw/competitions/1", "bhuntr", ["mechanical"], deadline=date(2027, 1, 10), organizer="甲乙科技大學機械系"))
    assert len(db.query(status="open")) == 1


@pytest.mark.parametrize("source", ["mlh", "luma"])
@pytest.mark.parametrize("site_first", [False, True])
def test_official_page_moves_its_deadline_earlier(source, site_first, as_of):
    """平台只給活動日期，截止日本來就是從官網讀的：官網改早了，要跟著改。"""
    as_of(2026, 12, 28)
    url, name = "https://hackzorb.example/", "HackZorb Robotics Hackathon 2027"
    listing = Contest(name, url, source, ["hackathon"], event_start=date(2027, 2, 6), event_end=date(2027, 2, 7))
    site = lambda day: Contest(name, url, "web", ["hackathon"], deadline=day, deadline_quote=f"Registration deadline: {day}", event_start=date(2027, 2, 6))  # noqa: E731
    db = Database(":memory:")
    for day in (date(2027, 1, 17), date(2027, 1, 7)):
        for x in (site(day), listing) if site_first else (listing, site(day)):
            db.save(x)
    assert [r["deadline"] for r in db.query(status="all")] == ["2027-01-07"]


def test_official_page_with_an_old_date_does_not_replace_the_platform_deadline(as_of):
    """平台自己標了截止日的，官網寫得比較早常常是忘了改。"""
    as_of(2026, 12, 28)
    url, name = "https://hackzorb.example/", "HackZorb Robotics Hackathon 2027"
    db = Database(":memory:")
    db.save(Contest(name, url, "devpost", ["hackathon"], deadline=date(2027, 1, 17), deadline_quote="Submission period: Dec 1, 2026 - Jan 17, 2027"))
    db.save(Contest(name, url, "web", ["hackathon"], deadline=date(2027, 1, 5), deadline_quote="Registration deadline: January 5, 2027"))
    assert [r["deadline"] for r in db.query(status="all")] == ["2027-01-17"]
