"""沒寫年份的日期屬於哪一屆：看名稱旁邊寫的年份或學年度，不受往屆紀錄、頁尾年份影響。寧可留原文，也不能把還能報名的當成已截止。"""
from datetime import date

import pytest

from contest_radar.dates import last_day
from contest_radar.db import Database
from contest_radar.models import RawItem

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
