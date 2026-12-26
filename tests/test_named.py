"""指名找某一場競賽，以及已截止的例行賽。"""
from datetime import date, timedelta

import pytest

from contest_radar.config import Settings
from contest_radar.dates import find_deadline, published
from contest_radar.db import Database, as_contest_name, clean_name, name_matches, norm_name, same_contest
from contest_radar.domains import classify, is_news, looks_like_contest
from contest_radar.models import Contest, RawItem
from contest_radar.pipeline import Progress, Request, Runner, build_plan, from_rules, grounded, host_of, shares_words

TODAY = date.today()


@pytest.mark.parametrize("text,want", [
    ("甲乙尤里杯", "甲乙尤里盃"), ("第3屆甲乙火花獎", "第3屆甲乙火花獎"), ("甲乙盃 i-TWO 火花創新獎", "甲乙盃 i-TWO 火花創新獎"),
    ("半導體競賽", ""), ("機器人盃", ""), ("論文獎", ""), ("創新設計獎", ""), ("大學生可以參加的機械獎", ""), ("CAE 模擬分析競賽", ""), ("無人機黑客松", ""),
])
def test_contest_name_is_told_apart_from_a_topic(text, want):
    assert as_contest_name(text) == want


def test_named_plan_keeps_the_users_words():
    p = build_plan(Request("甲乙尤里杯"), None, date(2026, 12, 22), print)
    assert p.name == "甲乙尤里盃" and p.domains == []
    assert [q for _, q in p.queries] == ["甲乙尤里盃", "甲乙尤里盃 2026", "甲乙尤里盃 2027", "甲乙尤里盃 報名 截止"]


@pytest.mark.parametrize("name,ok", [
    ("2026第8屆甲乙尤里盃CAE創意大賽", True), ("尤里杯人氣評選", False), ("嘻哈甲乙門馬拉松", False), ("甲乙科技技術大會", False),
])
def test_only_the_named_contest_is_kept(name, ok):
    assert name_matches("甲乙尤里盃", name) is ok


def test_fourth_quarter_also_asks_about_this_year():
    late = [q for _, q in build_plan(Request(domains=["mechanics"]), None, date(2026, 12, 22), print).queries]
    early = [q for _, q in build_plan(Request(domains=["mechanics"]), None, date(2026, 3, 1), print).queries]
    assert any("2026" in q for q in late) and any("2027" in q for q in late)
    assert all("2026" in q or "115年" in q for q in early)


@pytest.mark.parametrize("a,b,same", [
    ("2026第8屆甲乙尤里盃CAE創意大賽", "2026甲乙尤里盃", True), ("2026 甲乙第8屆尤里盃 CAE 創意大賽", "甲乙尤里杯CAE創意大賽", True),
    ("第18屆甲乙盃i-TWO火花科技創新獎", "甲乙盃 i-TWO 創新獎", True), ("第18屆甲乙盃i-TWO創新獎開始徵件", "甲乙盃i-TWO創新獎即日起開放徵件", True),
    ("甲乙尤里盃CAE創意大賽", "甲乙尤里盃攝影比賽", False), ("第7屆甲乙尤里盃", "第8屆甲乙尤里盃", False), ("第3屆機器人競賽", "機器人競賽", False),
])
def test_same_cup_with_different_wording(a, b, same):
    assert same_contest(norm_name(a), None, norm_name(b), None) is same


def test_yearless_deadline_uses_the_publication_date():
    text = "發布日期:2025-03-21\n" + "說明" * 150 + "\n徵件期間:即日起至7/31"
    assert find_deadline(text, since=published(text)).value == date(2025, 7, 31)
    assert published("內文", "https://news.tw/Article/20260521396047") == date(2026, 5, 21)
    assert find_deadline("報名至1月10日", since=date(2026, 12, 20)).value == date(2027, 1, 10)


def test_yearless_deadline_already_past_this_year_is_closed():
    past, soon = TODAY - timedelta(days=20), TODAY + timedelta(days=5)
    if past.year != TODAY.year or soon.year != TODAY.year:
        pytest.skip("跨年前後無法用同一年的日期測試")
    page = lambda d: from_rules(RawItem("web", "https://a.tw/1", ""), f"{TODAY.year}甲乙火箭競賽", f"{TODAY.year}甲乙火箭競賽 火箭 火箭\n徵件期間:即日起至{d.month}/{d.day}")  # noqa: E731
    assert page(past).deadline == past
    assert page(soon).deadline is None and page(soon).deadline_quote  # 可能是去年的公告，不猜


def test_event_and_result_pages_are_not_contests():
    assert not looks_like_contest("甲乙科技第34屆技術大會暨博覽會", "競賽 競賽 競賽")
    assert not looks_like_contest("【2026 甲乙尤里盃｜銅獎得主】某大學", "競賽 競賽")
    assert looks_like_contest("甲乙研討會論文競賽", "")


def test_named_contest_without_a_known_field_is_still_shown(tmp_path):
    item = RawItem("web", "https://a.tw/1", "甲乙尤里盃創意大賽")
    assert from_rules(item, item.title, "報名截止：2099/1/1") is None
    c = from_rules(item, item.title, "報名截止：2099/1/1", named=True)
    db = Database(tmp_path / "t.db")
    p = Progress(db.start_run("x"))
    plan = build_plan(Request("甲乙尤里杯"), None, TODAY, print)
    assert Runner(db, Settings())._keep(c, plan, "", p)
    db.close()


def test_cut_off_post_title_is_replaced_by_the_full_name(tmp_path):
    db = Database(tmp_path / "t.db")
    a = db.save(Contest("【最後倒數】第18屆 甲乙盃 i-TWO", "https://facebook.com/1", "facebook"))
    b = db.save(Contest("第18屆甲乙盃i-TWO火花科技創新獎", "https://a.tw/1", "web"))
    assert a == b and db.query(cid=a)[0]["name"] == "第18屆甲乙盃i-TWO火花科技創新獎"
    db.close()


@pytest.mark.parametrize("raw,want", [
    ("甲乙科技 - 2026 第八屆甲乙尤里盃 ... - Facebook", "2026 第八屆甲乙尤里盃"), ("第3屆甲乙尤里盃 - 報名專區 - 某某大學", "第3屆甲乙尤里盃"),
    ("2027 火箭競賽 - 甲乙盃組", "2027 火箭競賽"),
])
def test_poster_and_site_are_dropped_from_the_title(raw, want):
    assert clean_name(raw) == want


def test_instrument_contests_have_a_field():
    assert {"mechatronics", "engineering"} <= set(classify("甲乙儀器創作獎"))
    qs = [q for _, q in build_plan(Request(domains=["engineering", "mechatronics"]), None, date(2026, 12, 22), print).queries]
    assert "2026 儀器 競賽" in qs and len(qs) == len(set(qs))


def test_unknown_topic_still_needs_a_related_name():
    assert shares_words("桌遊設計競賽", "2027 全國桌遊創作大賽") and not shares_words("桌遊設計競賽", "2027 漫畫創作補助")


def test_old_records_follow_the_new_name_rules(tmp_path):
    db = Database(tmp_path / "t.db")
    a = db.save(Contest("第8屆甲乙尤里盃CAE創意大賽", "https://a.tw/1", "web"))
    b = db.save(Contest("完全不同的無人機競賽", "https://facebook.com/1", "facebook"))
    db._c.execute("UPDATE contests SET name='甲乙科技 - 2026 第八屆甲乙尤里盃 ... - Facebook', norm='x' WHERE id=?", (b,))
    db._c.commit()
    db.close()
    db = Database(tmp_path / "t.db")
    rows = db.query(status="all")
    assert [r["id"] for r in rows] == [a] and len(rows[0]["links"]) == 2
    db.close()


@pytest.mark.parametrize("name,ok", [
    ("第18屆甲乙盃 i-ONE 火花科技創新獎", True), ("2026 i-ONE 火花科技創新獎", True), ("Open source competition (Elite Coders)", False),
    ("Partnerships - Agents and Automations Hackathon", False), ("甲乙盃智慧機械競賽", False),
])
def test_english_part_of_a_name_must_match_whole_words(name, ok):
    assert name_matches("甲乙盃 i-ONE 火花科技創新獎", name) is ok


@pytest.mark.parametrize("said,want", [
    ("甲乙研究院、丙丁部", "甲乙研究院、丙丁部"), ("National Center for Something (ABCD)", "ABCD"), ("Organizer: 未明確列出", ""),
    ("甲乙研究院, 不存在的公司", "甲乙研究院"), ("bcd", ""), ("臺灣火花學會", "臺灣火花學會"),
])
def test_organizer_must_appear_in_the_page(said, want):
    assert grounded(said, "主辦單位：甲乙研究院 ABCD 中心\n指導：丙丁部、台灣火花學會") == want


def test_page_is_told_when_a_contest_was_named(monkeypatch):
    from contest_radar import ai, pipeline
    monkeypatch.setattr(pipeline, "SOURCE_BY_KEY", {})
    monkeypatch.setattr(ai, "get_engine", lambda cfg: (None, "fake"))
    for text, name in (("甲乙尤里杯", "甲乙尤里盃"), ("機器人競賽", "")):
        db = Database(":memory:")
        p = Progress(db.start_run("x"))
        Runner(db, Settings()).run(Request(text), p)
        assert p.snapshot()["name"] == name
        db.close()


@pytest.mark.parametrize("text,want", [
    ("主辦單位：甲乙基金會 聯絡人：某先生 電話：02", "甲乙基金會"), ("主辦單位\n甲乙大學、丙丁學會\n協辦單位：戊己公司", "甲乙大學、丙丁學會"),
    ("主辦單位：國際合作發展基金會 協辦單位：某校", "國際合作發展基金會"), ("主辦單位：承辦單位：", ""), ("協辦單位：某公司", ""),
    ("甲乙院火花中心舉辦的第18屆「甲乙盃火花創新獎」開放報名", "甲乙院火花中心"), ("學生會舉辦「迎新晚會與聯歡活動」", ""), ("主辦單位保留修改權利", ""),
    ("主辦單位：Alpha & Beta Community Email：a@b.c", "Alpha & Beta Community"), ("主辦單位：2.其他依法令得調取資料之機關", ""), ("主辦單位：未來火箭設計競賽", ""),
])
def test_organizer_is_read_from_the_page(text, want):
    assert host_of(text) == want


@pytest.mark.parametrize("raw,want", [
    ("The rulebook is out. The pool is... - Zingapore AUV Challenge", "Zingapore AUV Challenge"),              # 臉書：貼文開頭 - 粉專名稱
    ("ZFS - Annual ZFS Design-Build Flight Competition", "Annual ZFS Design-Build Flight Competition"),         # 單位寫了兩次
    ("ZFS - Student Design Competition", "ZFS - Student Design Competition"),                                   # 只寫一次的要留著
    ("Where Are We... - Zorro Blog", "Where Are We..."),                                                        # 後面不是競賽，是網站名稱
])
def test_repeats_and_teasers_are_dropped_from_the_name(raw, want):
    assert clean_name(raw) == want


@pytest.mark.parametrize("title, want", [
    ("甲乙航太系承辦丙丁中心第一屆軌道設計競賽", "丙丁中心第一屆軌道設計競賽"),
    ("航太系承辦首屆衛星軌道設計競賽 展覽會展現多元成果", "首屆衛星軌道設計競賽"),
    ("2027 Example Automotive Student Design Competition: Why You Should Enter!", "2027 Example Automotive Student Design Competition"),
])
def test_who_ran_it_and_sales_talk_are_not_part_of_the_name(title, want):
    assert clean_name(title) == want


def test_showing_off_results_is_news():
    assert is_news("航太系承辦首屆衛星軌道設計競賽 展覽會展現多元成果")
    assert not is_news("2027 甲乙專題競賽開始報名，歡迎展現你的成果")
