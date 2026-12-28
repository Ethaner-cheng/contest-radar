from datetime import date, timedelta

import pytest

from contest_radar.config import Settings
from contest_radar.db import Database, clean_name, newer, norm_name, same_contest, series_key
from contest_radar.models import Contest, Plan, RawItem
from contest_radar.pipeline import Progress, Runner, from_rules
from contest_radar.series import recurrence

TODAY = date.today()


def ago(n):
    return TODAY - timedelta(days=n)


@pytest.fixture
def db(tmp_path):
    d = Database(tmp_path / "t.db")
    yield d
    d.close()


@pytest.mark.parametrize("name,text,level", [
    ("第27屆甲乙火箭獎", "", 2), ("第二十四屆甲乙盃", "", 2), ("The 18th Annual UAS Competition", "", 2),
    ("甲乙火箭競賽", "本競賽每年舉辦一次", 2), ("甲乙盃", "歷屆得獎作品", 2),
    ("SUAS", "The competition has been held annually since 2002.", 2), ("X", "This is an annual, internationally known competition.", 2),
    ("第一屆甲乙競賽", "作品用於歷屆成果保存", 1), ("甲乙黑客松", "本屆競賽聚焦三大主題", 1), ("甲乙黑客松", "首屆登場。歷屆成果", 1),
    ("甲乙黑客松", "歡迎報名", 0), ("Design Challenge", "art for its annual stage show in Wellington", 0), ("X", "Specific prizes each year may change", 0),
    ("甲乙黑客松", "x" * 300 + "\n其他競賽\n第5屆丙丁獎 每年舉辦", 0),
])
def test_recurrence_needs_a_clue(name, text, level):
    got, why = recurrence(name, text)
    assert got == level and bool(why) == bool(level)


def test_only_recurring_contests_are_kept_after_closing(db):
    run = Progress(db.start_run("x"))
    keep = lambda c: Runner(db, Settings())._keep(c, Plan("", [], [], []), "", run)  # noqa: E731
    assert keep(Contest("甲乙火箭獎", "https://a.tw/1", "web", ["space"], deadline=ago(100), recur=2))
    assert not keep(Contest("丙丁衛星競賽", "https://a.tw/2", "web", ["space"], deadline=ago(100)))
    assert keep(Contest("丙丁衛星競賽", "https://a.tw/2", "web", ["space"], deadline=ago(10)))
    assert not keep(Contest("戊己機器人獎", "https://a.tw/3", "web", ["space"], deadline=ago(600), recur=2))


def test_old_contests_are_cleared_but_stars_stay(db):
    a = db.save(Contest("甲乙火箭獎", "https://a.tw/1", "web", deadline=ago(100)))
    b = db.save(Contest("丙丁衛星競賽", "https://a.tw/2", "web", deadline=ago(100)))
    c = db.save(Contest("戊己機器人獎", "https://a.tw/3", "web", deadline=ago(100), recur=1, recur_note="x"))
    db.save(Contest("庚辛材料競賽", "https://a.tw/4", "web"))
    db.flag(b, True, None)
    db.end_run(db.start_run("x"), "done")
    left = {r["id"] for r in db.query(status="all")}
    assert a not in left and {b, c} <= left and len(left) == 3
    assert [r["id"] for r in db.query(status="next")] == [c]


def test_next_edition_replaces_the_wait_and_proves_recurrence(db):
    db.save(Contest("2026 甲乙火箭創新賽", "https://a.tw/1", "web", deadline=ago(200), recur=1, recur_note="本屆"))
    assert len(db.query(status="next")) == 1
    db.save(Contest("2027 甲乙火箭創新賽", "https://a.tw/2", "web", deadline=TODAY + timedelta(days=30)))
    assert db.query(status="next") == []
    db.end_run(db.start_run("x"), "done")
    row, = db.query(status="all")  # 舊的一屆已由新的取代並清掉
    assert row["recur"] == 2 and "前一屆" in row["recur_note"] and row["days_left"] == 30


def test_generic_names_are_not_a_series():
    assert series_key(norm_name("2026 全國程式設計競賽")) == ""
    assert series_key(norm_name("第26屆旺宏金矽獎")) == series_key(norm_name("第二十七屆旺宏金矽獎")) != ""
    one = {"norm": "甲乙火箭獎", "year": None, "deadline": "2026-10-14"}
    assert not newer(one | {"deadline": "2026-10-28"}, one)  # 延長報名不是新的一屆


def test_sources_that_disagree_use_the_shared_latest_date(db):
    for n, d in enumerate((14, 28, 14, 28)):
        cid = db.save(Contest("甲乙火箭獎", f"https://a.tw/{n}", "web", deadline=date(2099, 10, d), deadline_quote=f"{d}日截止"))
    row, = db.query(cid=cid)
    assert row["deadline"] == "2099-10-28" and row["deadline_quote"] == "28日截止"
    assert {x["deadline"] for x in row["links"]} == {"2099-10-14", "2099-10-28"}


def test_closed_page_with_unrelated_dates_is_not_open():
    soon = TODAY + timedelta(days=12)
    text = f"甲乙火箭競賽 報名已截止。火箭火箭{'。' * 200}\n其他正在報名的賽事\n丙丁競賽\n截止 {soon}"
    assert from_rules(RawItem("web", "https://a.tw/1", "x"), "甲乙火箭競賽", text) is None
    assert from_rules(RawItem("web", "https://a.tw/1", "x"), "甲乙火箭競賽", f"早鳥報名已截止。報名截止：{soon}").deadline == soon


def test_old_database_is_upgraded(tmp_path):
    import sqlite3
    f = tmp_path / "old.db"
    d = Database(f)
    d.save(Contest("第27屆甲乙火箭獎", "https://a.tw/1", "web"))
    d.close()
    c = sqlite3.connect(f)
    for t, col in (("contests", "recur"), ("contests", "recur_note"), ("links", "deadline"), ("links", "deadline_quote")):
        c.execute(f"ALTER TABLE {t} DROP COLUMN {col}")
    c.commit(); c.close()
    d = Database(f)
    assert d.query()[0]["recur"] == 2
    d.close()


@pytest.mark.parametrize("a,b,same", [
    ("ASUS UGen AI League 創新黑客松", "ASUS UGen AI League Innovation Hackathon", True),
    ("ASUS UGen AI League Hackathon Open Worldwide, with USD 20,000+ in Prizes", "ASUS UGen AI League 創新黑客松", True),
    ("歡迎同學踴躍報名 ASUS UGen AI League 創新黑客松", "ASUS UGen AI League 創新黑客松", True),
    ("Google Cloud AI Hackathon Tokyo", "Google Cloud AI Hackathon Paris", False),
    ("Google Cloud AI Hackathon", "Google Cloud AI Challenge", False),
])
def test_chinese_and_english_titles_of_one_contest(a, b, same):
    assert same_contest(norm_name(clean_name(a)), None, norm_name(clean_name(b)), None) is same


def test_existing_translations_are_merged_after_a_search(db):
    db.save(Contest("ASUS UGen AI League 創新黑客松", "https://a.tw/1", "web", deadline=ago(20)))
    other = db.save(Contest("丙丁衛星競賽", "https://a.tw/2", "web", deadline=ago(20)))
    with db._tx() as c:  # 模擬舊版留下的重複資料
        c.execute("UPDATE contests SET norm='asusugenaileaguehackathon', starred=1 WHERE id=?", (other,))
    db.end_run(db.start_run("x"), "done")
    row, = db.query(status="all")
    assert len(row["links"]) == 2 and row["starred"]


@pytest.mark.parametrize("site", ["國立某某大學機械工程學系", "某某科技大學機械工程系", "中華民國某某學會", "學生專區-競賽資訊(某某高級中學)", "公告事項 - 某某大學",
                                  "國立某某高級中等學校", "某某市立某某高級工業職業學校", "某某市立某某國民中學"])
def test_department_name_is_not_a_contest_name(site, as_of):
    as_of(2026, 12, 26)
    c = from_rules(RawItem("web", "https://a.edu.tw/1", ""), site, "首頁\n2027全國衛星應用競賽\n衛星 衛星 報名")
    assert c.name == "2027全國衛星應用競賽"


# ---- 獨立檢查找到的案例 ----
@pytest.mark.parametrize("name,text,level", [
    ("1st International Rocket Challenge", "", 1), ("4th Industrial Revolution Hackathon", "", 0), ("5th International Rocket Challenge", "", 2),
    ("X", "Opens December 1st. 1st Place: $500", 0),
    ("海洋黑客松", "台灣每年都有超過十萬噸塑膠流入海洋", 0), ("X", "Teams with annual revenue under $1M entering the competition", 0),
])
def test_yearly_words_must_be_about_the_contest(name, text, level):
    assert recurrence(name, text)[0] == level


@pytest.mark.parametrize("old_name", ["甲乙火箭獎", "2026 甲乙火箭獎"])
def test_new_edition_is_not_swallowed_by_the_old_one(db, old_name):
    db.save(Contest(old_name, "https://a.tw/old", "web", deadline=ago(330), recur=2, recur_note="每年舉辦"))
    db.save(Contest("甲乙火箭獎", "https://a.tw/new", "web", deadline=TODAY + timedelta(days=35)))
    db.end_run(db.start_run("x"), "done")
    row, = db.query(status="open")
    assert row["days_left"] == 35 and row["recur"] == 2


def test_old_reposts_do_not_outvote_the_official_page(db):
    cid = db.save(Contest("甲乙火箭獎", "https://a.tw/1", "web", deadline=TODAY + timedelta(days=35)))
    with db._tx() as c:
        for n in (1, 2):
            c.execute("INSERT INTO links(url,contest_id,source,title,deadline) VALUES(?,?,'web','x',?)", (f"https://r.tw/{n}", cid, ago(330).isoformat()))
        db._agree(c, cid)
    db.end_run(db.start_run("x"), "done")
    assert db.query(cid=cid)[0]["days_left"] == 35


def test_same_topic_by_different_hosts_stays_separate(db):
    a = db.save(Contest("成功大學 無人機競賽", "https://a.tw/1", "web", deadline=TODAY + timedelta(days=9)))
    b = db.save(Contest("逢甲大學 無人機競賽", "https://b.tw/1", "web", deadline=TODAY + timedelta(days=9)))
    assert a != b
    db.save(Contest("2025 無人機競賽", "https://c.tw/1", "web", organizer="臺南市政府", deadline=ago(100), recur=1, recur_note="本屆"))
    d = db.save(Contest("2026 無人機競賽", "https://d.tw/1", "web", organizer="中正大學", deadline=TODAY + timedelta(days=9)))
    db.end_run(db.start_run("x"), "done")
    assert len(db.query(status="all")) == 4 and db.query(cid=d)[0]["recur"] == 0


def test_merging_keeps_star_visible_and_strongest_label(db):
    a = db.save(Contest("甲乙火箭獎", "https://a.tw/1", "web", recur=1, recur_note="本屆"))
    b = db.save(Contest("丙丁衛星競賽", "https://a.tw/2", "web", recur=2, recur_note="每年舉辦"))
    db.flag(a, True, None)
    db.flag(b, None, True)
    with db._tx() as c:
        c.execute("UPDATE contests SET norm='甲乙火箭獎' WHERE id=?", (b,))
        assert db._absorb(c, b) == a
    row, = db.query(cid=a)
    assert row["starred"] and not row["hidden"] and row["recur"] == 2 and row["recur_note"] == "每年舉辦"


@pytest.mark.parametrize("text, level", [
    ("The 12th edition of the Zorvex Rover Challenge will take place on September 4-6, 2026.", 2),
    ("Now in its 3rd edition, the competition brings together students.", 2),
    ("The Zorvex Challenge is the 15th in the series.", 2),
    ("The third edition of the challenge starts in May.", 2),
    ("The 1st edition of the challenge starts in May.", 1),
    ("Join us for the 5th Year of ZRC, the rover competition for students.", 2),  # ZRC 是名稱的縮寫
    ("This is the 5th year of the challenge.", 2),
    # 講的是參賽者讀幾年級，或別的縮寫
    ("Open to students in the 3rd year of study. The competition starts in May.", 0),
    ("Applicants in the second year of the PhD program may enter the competition.", 0),
    ("The competition marks the 5th year of ABC, our sponsor.", 0),
    # 規範或教科書的版次不是競賽的屆次
    ("Designs must follow the Steel Construction Manual, 15th edition.", 0),
    ("Competition rules refer to the Structural Code handbook, 7th edition.", 0),
])
def test_edition_in_english(text, level):
    assert recurrence("Zorvex Rover Challenge", text)[0] == level


@pytest.mark.parametrize("text, level", [
    ("自2018年啟航以來，「Zorvex 機器人系列競賽」已邁入第八個年頭，見證無數學生成長。", 2),
    ("「Zorvex 機器人系列競賽」自2015年啟動，至今已邁入第12年，累計來自全台530支團隊。", 2),
    ("Zorvex 機器人系列競賽由某某公司主辦，公司成立邁入第30年。", 0),       # 說的是主辦單位
    ("Zorvex 機器人系列競賽開放大學生報名，邁入第三年級的同學也可參加。", 0),
])
def test_the_contest_has_run_for_years(text, level):
    assert recurrence("Zorvex 機器人系列競賽", text)[0] == level


@pytest.mark.parametrize("name, text, level", [
    ("2027台灣某某盃火箭競賽", "某某中心與某某縣政府共同舉辦第三屆「2027台灣某某盃火箭競賽」，提供培訓。", 2),
    ("2027台灣某某盃火箭競賽", "某某中心將舉辦第二屆台灣某某盃火箭競賽，提供培訓。", 2),
    ("2026亞太區甲乙知識青銳盃", "「2026亞太區甲乙知識青銳盃(第三屆)」面向中小學生。", 2),
    ("甲乙半導體創新應用競賽", "甲乙半導體創新應用競賽，今年已是第四屆舉辦，總獎金達143萬。", 2),
    ("甲乙國際發明展暨發明競賽", "在相關單位支持下，至今已連續舉辦超過 20 年，深具影響力。", 2),
    ("2027台灣某某盃火箭競賽", "某某中心舉辦第一屆台灣某某盃火箭競賽。", 1),                     # 第一次辦
    ("學生論文競賽及學生設計競賽", "論文徵稿、學生論文競賽及學生設計競賽\n第三十四屆甲乙工程學會年會暨研討會", 0),  # 說的是年會
    ("全國大專校院軟體設計競賽", "第五屆全國大專校院射箭錦標賽將於下週登場。", 0),        # 別的比賽
])
def test_edition_written_only_in_the_text(name, text, level):
    """名稱沒寫第幾屆，內文寫在名稱旁邊：一樣是每年辦的。"""
    assert recurrence(name, text)[0] == level


@pytest.mark.parametrize("name, text, level", [
    ("2027 機器人創意競賽", "適逢本系邁入第50年，特別舉辦機器人競賽。", 0),
    ("2027 機器人創意競賽", "甲乙公司自創業以來專注於工業機器人，今年正式邁入第30年，特別舉辦競賽。", 0),
    ("2027 機器人創意競賽", "主辦單位的暑期程式課程已連續舉辦10年，今年首度推出競賽。", 0),
    ("2027 全國自動化科技研討會專題競賽", "第二十屆全國自動化科技研討會將於2027年5月舉行，今年首度增設學生機器人專題競賽。", 0),
    ("2027 全國自動化科技研討會專題競賽", "第二十屆全國自動化科技研討會將於2027年5月舉行。", 0),
    # 說的是競賽
    ("2027 機器人創意競賽", "本競賽由甲乙公司主辦，今年已邁入第12年。", 2),
    ("2027 機器人創意競賽", "甲乙公司主辦的機器人競賽，今年邁入第12年，首次舉辦線上決賽。", 2),
    ("2027 機器人創意競賽", "本系主辦的機器人競賽已連續舉辦10年，今年首度增設高中組競賽。", 2),
])
def test_who_has_been_running_for_years(name, text, level):
    """系所、公司、課程、研討會辦了幾年，不代表這個競賽每年辦。"""
    assert recurrence(name, text)[0] == level


@pytest.mark.parametrize("name, text", [
    ("2027甲乙創新大賞", "為創造產業價值，由某某部主辦第三屆「2027甲乙創新大賞(Zorb Awards)」今(15)日正式起跑。"),
    ("2026亞太區甲乙知識青銳杯", "「2026亞太區甲乙知識青銳杯(第三屆)」面向亞太全區中小學生。"),
    ("甲乙論文大賞", "2026第十九屆甲乙論文大賞除了延續上屆主題之外，聚焦在產業應用。"),
    ("2026甲乙科普創意設計科學展競賽", "公告編號7538 2026第13屆甲乙科普創意設計科學展。歡迎組隊報名參加競賽。"),
])
def test_edition_of_awards_and_exhibitions(name, text):
    assert recurrence(name, text)[0] == 2
