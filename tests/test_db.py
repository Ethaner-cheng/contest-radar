from datetime import date, timedelta

import pytest

from contest_radar.db import Database, clean_name, norm_name, same_contest
from contest_radar.models import Contest

SOON = date.today() + timedelta(days=10)


@pytest.fixture
def db():
    d = Database(":memory:")
    yield d
    d.close()


@pytest.mark.parametrize("title", [
    "TASA | 從設計到發射 2027 台灣盃火箭競賽正式啟動", "2027 台灣盃火箭競賽開始報名囉!", "屏東青航站(青年學院) | 2027 台灣盃火箭競賽",
    "國家太空中心辦理「2027台灣盃火箭競賽」", "2027台灣盃火箭競賽 準備起飛!", "TASA | 2027年 台灣盃火箭競賽 (RTC)",
])
def test_repost_titles_share_one_name(title):
    assert norm_name(clean_name(title)) == "台灣盃火箭競賽"


@pytest.mark.parametrize("a,b", [("第三屆創意設計競賽", "第四屆創意設計競賽"), ("機械創意競賽", "電機創意競賽"), ("台積電黑客松", "聯電黑客松")])
def test_different_contests_stay_apart(a, b):
    assert not same_contest(norm_name(a), None, norm_name(b), None)


def test_year_separates():
    assert not same_contest("台灣盃火箭競賽", 2026, "台灣盃火箭競賽", 2027)


def test_english_title_drops_site_name():
    assert clean_name("NASA Space Apps Challenge 2027 | NASA") == "NASA Space Apps Challenge 2027"


def test_merge_keeps_links_and_fills_blanks(db):
    a = db.save(Contest("2027 台灣盃火箭競賽", "https://a.tw/1", "web", ["space"]))
    b = db.save(Contest("轉知「2027台灣盃火箭競賽」", "https://b.tw/2?utm_source=x", "web", ["space"], deadline=SOON, deadline_quote="q"))
    assert a == b
    row = db.query()[0]
    assert row["deadline"] == SOON.isoformat() and row["days_left"] == 10
    assert {x["url"] for x in row["links"]} == {"https://a.tw/1", "https://b.tw/2"}


def test_repost_does_not_override_deadline(db):
    db.save(Contest("台灣盃火箭競賽", "https://a.tw/1", "web", deadline=SOON, deadline_quote="a"))
    db.save(Contest("台灣盃火箭競賽", "https://b.tw/2", "web", deadline=SOON + timedelta(9), deadline_quote="b"))
    assert db.query()[0]["deadline"] == SOON.isoformat()


def test_status_and_filters(db):
    db.save(Contest("甲盃機械競賽", "https://a.tw/1", "web", ["mechanical"], deadline=date.today() - timedelta(1)))
    db.save(Contest("乙盃火箭競賽", "https://a.tw/2", "bhuntr", ["space"], deadline=date.today()))
    db.save(Contest("丙盃論文競賽", "https://a.tw/3", "web", ["paper"]))
    db.save(Contest("Old Hack", "https://a.tw/4", "mlh", ["hackathon"], event_end=date.today() - timedelta(2)))
    assert [r["name"] for r in db.query()] == ["乙盃火箭競賽", "丙盃論文競賽"]
    assert {r["name"] for r in db.query(status="closed")} == {"甲盃機械競賽", "Old Hack"}
    assert [r["name"] for r in db.query(domains=["space"], status="all")] == ["乙盃火箭競賽"]
    assert [r["name"] for r in db.query(source="bhuntr")] == ["乙盃火箭競賽"]
    assert db.query(q="100%") == []


def test_flags_and_drop(db):
    c = db.save(Contest("甲盃機械競賽", "https://a.tw/1", "web"))
    assert db.flag(c, True, None) and db.query(starred=True)
    db.drop_link("https://a.tw/1")
    assert db.query(), "收藏的競賽不會被 AI 判定刪除"
    db.flag(c, False, None)
    db.drop_link("https://a.tw/1")
    assert not db.query() and not db.flag(999, True, None)


def test_rename_after_ai_merges_duplicate(db):
    run = db.start_run("x")
    main = db.save(Contest("2027 台灣盃火箭競賽", "https://a.tw/1", "web", ["space"]), run, 3)
    dup = db.save(Contest("我們卻還困在這裡的火箭故事", "https://b.tw/2", "instagram", ["space"], prize="十萬元",
                          deadline=SOON, deadline_quote="q"), run, 9)
    assert dup != main
    db.flag(dup, True, None)
    kept = db.save(Contest("2027 台灣盃火箭競賽", "https://b.tw/2", "instagram", ["space"], ai=True), run, 5)
    rows = db.query(run=run)
    assert kept == main and len(rows) == 1
    r = rows[0]
    assert r["starred"] and r["score"] == 9 and r["prize"] == "十萬元" and r["deadline"] == SOON.isoformat()
    assert len(r["links"]) == 2


def test_older_edition_without_deadline_is_not_open(db, as_of):
    as_of(2026, 12, 26)
    db.save(Contest("2026 台灣盃火箭競賽", "https://a.tw/1", "web"))
    assert len(db.query()) == 1
    db.save(Contest("2027 台灣盃火箭競賽", "https://a.tw/2", "web"))
    assert [r["year"] for r in db.query()] == [2027]
    assert len(db.query(status="all")) == 2


@pytest.mark.parametrize("title,name", [
    ("第27屆旺宏金矽獎開徵!(2027/1/11下午三點截止)", "第27屆旺宏金矽獎"),
    ("2027 AI TAIWAN 創新應用獎 - 比賽 - 獎金獵人", "2027 AI TAIWAN 創新應用獎"),
    ("【競賽訊息】某協會承辦之2027「第一屆台灣機器人競賽」", "第一屆台灣機器人競賽"),
    ("上銀機械碩士論文獎", "上銀機械碩士論文獎"),
    ("火箭競賽總獎金百萬", "火箭競賽"),
])
def test_award_titles(title, name):
    assert clean_name(title) == name


@pytest.mark.parametrize("a,b,same", [
    ("第27屆旺宏金矽獎─半導體設計與應用大賽", "第二十七屆旺宏金矽獎", True),
    ("第十屆台灣盃火箭競賽", "第10屆台灣盃火箭競賽", True),
    ("第一百零二屆台灣盃火箭競賽", "第102屆台灣盃火箭競賽", True),
    ("第27屆旺宏金矽獎", "第26屆旺宏金矽獎─半導體設計與應用大賽", False),
    ("第3屆甲乙火箭獎", "第3屆甲乙火箭獎國中組創意設計大賽", False),
    ("第3屆全國創意競賽", "第3屆全國創意競賽火箭設計大賽", False),
])
def test_same_edition_with_subtitle_is_one_contest(db, a, b, same):
    for first, second in ((a, b), (b, a)):
        assert same_contest(norm_name(first), None, norm_name(second), None) is same


def test_existing_duplicates_are_merged_on_next_search(db):
    db.save(Contest("第27屆甲乙火箭獎", "https://a.tw/1", "web"))
    other = db.save(Contest("丙丁衛星競賽", "https://a.tw/2", "web"))
    with db._tx() as c:  # 模擬舊版留下的重複資料
        c.execute("UPDATE contests SET name='第27屆甲乙火箭獎─設計大賽', norm='第27屆甲乙火箭獎設計大賽', starred=1 WHERE id=?", (other,))
    db.save(Contest("第27屆甲乙火箭獎", "https://a.tw/1", "web"))
    row, = db.query(status="all")
    assert row["starred"]


def test_a_contest_named_after_a_past_year_is_over_even_without_dates():
    """「2026 某某競賽」查不到日期，過了 2026 年就不能再顯示「截止日未確認」。學年會跨到隔年夏天。"""
    today = date.today()
    db = Database(":memory:")
    db.save(Contest(f"{today.year - 1} 甲乙黑客松", "https://a.tw/1", "web", ["hackathon"], recur=2))
    db.save(Contest(f"{today.year} 丙丁黑客松", "https://a.tw/2", "web", ["hackathon"]))
    db.save(Contest(f"{today.year - 1911}學年度戊己程式競賽", "https://a.tw/3", "web", ["programming"]))
    db.save(Contest(f"{today.year - 1912}學年度庚辛機械競賽", "https://a.tw/4", "web", ["mechanical"], recur=2))
    db.save(Contest("壬癸機器人競賽", "https://a.tw/5", "web", ["robotics"]))
    names = lambda s: {r["url"][-1] for r in db.query(status=s)}  # noqa: E731
    last_school_year = {"4"} if today > date(today.year, 7, 31) else set()
    assert names("closed") == {"1"} | last_school_year
    assert names("open") == {"2", "3", "4", "5"} - last_school_year
    assert names("next") == {"1"} | last_school_year
    assert {r["url"][-1]: r["over"] for r in db.query(status="all")}["1"] is True


def test_old_editions_without_dates_do_not_pile_up():
    today = date.today()
    db = Database(":memory:")
    db.save(Contest(f"{today.year - 2} 甲乙黑客松", "https://a.tw/1", "web", ["hackathon"]))          # 不是每年辦
    db.save(Contest(f"{today.year - 3} 丙丁黑客松", "https://a.tw/2", "web", ["hackathon"], recur=2))  # 每年辦，但太久了
    db.save(Contest(f"{today.year - 1} 戊己黑客松", "https://a.tw/3", "web", ["hackathon"], recur=2))
    db.save(Contest("壬癸機器人競賽", "https://a.tw/4", "web", ["robotics"]))
    db.end_run(db.start_run("整理"), "done")
    assert {r["url"][-1] for r in db.query(status="all")} == {"3", "4"}


def test_english_edition_numbers_count_as_editions(db):
    """「34th Zorvex Ground Challenge」官網與別處的「Zorvex Ground Challenge」是同一場；35th 則是下一屆。"""
    a = db.save(Contest("34th Zorvex Ground Challenge", "https://zorvex.example/", "web", ["autonomous"]))
    assert db.save(Contest("Zorvex Ground Challenge (ZGC)", "https://other.example/zgc", "web", ["autonomous"])) == a
    b = db.save(Contest("35th Zorvex Ground Challenge", "https://zorvex.example/35", "web", ["autonomous"]))
    assert b != a
    assert [r["id"] for r in db.query(status="open")] == [b]


def test_national_rounds_stay_apart(db):
    """「Zorvex Student Germany」「Zorvex Student Spain」各國分開辦，不能併進「Zorvex Student 2099」，日期會弄混。"""
    due = date.today() + timedelta(days=20)
    a = db.save(Contest(f"Zorvex Student {due.year}", "https://zorvex.example/", "web", ["mechanical"], deadline=due))
    ids = {db.save(Contest(f"Zorvex Student {n}", f"https://other.example/{n}", "web", ["mechanical"])) for n in ("Germany", "Spain", "UK")}
    assert len(ids | {a}) == 4
    assert db.save(Contest(f"Zorvex Student Spain {due.year}", "https://zorvex.example/es", "web", ["mechanical"])) in ids


def test_a_name_with_one_more_word_is_another_event(db):
    """「Zorvex Student ZSAE」是另一個單位辦的分站；只多了「Challenge」「Registration」的才是同一場。"""
    a = db.save(Contest("Zorvex Student 2099", "https://zorvex.example/", "web", ["mechanical"]))
    assert db.save(Contest("Zorvex Student ZSAE", "https://other.example/zsae", "web", ["mechanical"])) != a
    b = db.save(Contest("Zorvex Collegiate Rocketry Design", "https://rocketry.example/", "web", ["space"]))
    for i, tail in enumerate(("Challenge", "Registration", "Tournament", "Finals", "Announced")):
        assert db.save(Contest(f"Zorvex Collegiate Rocketry Design {tail}", f"https://other.example/{i}", "web", ["space"])) == b, tail


def test_a_space_in_the_name_does_not_make_another_contest(db):
    a = db.save(Contest("ZorvexJunior", "https://zorvex.example/", "web", ["robotics"]))
    assert db.save(Contest("Zorvex Junior", "https://other.example/junior", "web", ["robotics"])) == a
    assert db.save(Contest("Zorvex", "https://other.example/open", "web", ["robotics"])) != a
    b = db.save(Contest("甲乙機器人競賽(高中組)", "https://a.example.tw/1", "web", ["robotics"]))
    assert db.save(Contest("甲乙機器人競賽(國中組)", "https://a.example.tw/2", "web", ["robotics"])) != b
