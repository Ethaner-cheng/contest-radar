"""「學會與機構」來源：固定去看幾個學會、單位、系所公告自己的競賽的那一頁。競賽名稱皆為虛構。"""
import time
from datetime import date, datetime, timedelta

import pytest

from contest_radar import pipeline
from contest_radar.ai import Extraction
from contest_radar.config import Settings
from contest_radar.daily import OFFLINE, Daily
from contest_radar.db import Database
from contest_radar.domains import BY_KEY
from contest_radar.lists import link_name
from contest_radar.models import Contest, Plan, RawItem
from contest_radar.net import FetchError, Link
from contest_radar.pipeline import Progress, Request, Runner, from_rules, merge_ai
from contest_radar.sources import SOURCES, Source, societies
from contest_radar.sources.societies import SEEDS, Seed

SOON = date.today() + timedelta(days=60)


def plan(**kw):
    return Plan(**({"text": "", "domains": [], "queries": [], "keywords": []} | kw))


def urls(**kw):
    return [i.url for i in societies.societies(plan(**kw), None, Settings())]


# ---- 去看哪幾頁 ----
def test_table_is_sound():
    assert len({s.url for s in SEEDS}) == len(SEEDS)
    for s in SEEDS:
        assert s.url.startswith(("https://", "http://")) and s.label and s.domains and set(s.domains) <= set(BY_KEY), s
    covered = {d for s in SEEDS for d in s.domains}
    # 搜尋引擎最常漏掉的領域，至少各有一個固定去看的地方
    assert {"mechanical", "materials", "mechanics", "paper", "space", "aerospace", "electrical", "robotics", "defense", "energy"} <= covered


def test_only_lists_in_the_wanted_fields_are_opened():
    mine = urls(domains=["materials"])
    assert mine and set(mine) == {s.url for s in SEEDS if "materials" in s.domains}
    assert set(urls(domains=["programming"], related=["materials"])) >= set(mine)
    assert len(urls()) == len(SEEDS)  # 沒選領域就全部看
    assert all(i.listing for i in societies.societies(plan(), None, Settings()))


def test_region_limits_the_lists():
    tw, intl = urls(region="tw"), urls(region="intl")
    local = {s.url for s in SEEDS if not any(c.isascii() and c.isalpha() for c in s.label)}  # 單位名稱全是中文的都在國內
    assert local <= set(tw)
    assert tw and intl and not set(tw) & set(intl) and len(tw) + len(intl) == len(SEEDS)


def test_looking_for_one_contest_does_not_open_the_lists():
    assert urls(name="甲乙盃") == []


def test_looking_for_one_host_opens_only_its_list():
    seed = next(s for s in SEEDS if s.org)
    assert urls(host=(seed.org,)) == [s.url for s in SEEDS if s.org == seed.org or seed.org.lower() in s.label.lower()]
    assert urls(host=("甲乙公司",)) == []


# ---- 名稱 ----
def named(title, listed, body="student design competition for mechanical engineering and robotics. "):
    c = from_rules(RawItem("web", "https://zmech.example/events/x", link_name(listed), via="https://zmech.example/events"), title,
                   f"{title}\n{body * 6}\nRegistration deadline: {SOON.isoformat()}")
    return c and c.name


@pytest.mark.parametrize("title, listed, org, want", [
    ("Design Challenge", "Design Challenge", "ZMechE", "ZMechE Design Challenge"),
    ("Railway Challenge - Institution of Zechanical Engineers", "Railway Challenge", "ZMechE", "ZMechE Railway Challenge"),
    ("ZMechE Railway Challenge", "Railway Challenge", "ZMechE", "ZMechE Railway Challenge"),
    ("Best Paper Contest | ZMS", "ZMS Best Paper Contest", "", "ZMS Best Paper Contest"),             # 列表上寫得比較清楚
    (f"AI | Doha {SOON.year}", "AI & ML Competition sponsored by Zorp", "ZEOM", f"ZEOM AI & ML Competition {SOON.year}"),  # 網頁標題看不出是競賽
    ("Zolar Glider Competition 2099", "This competition", "", "Zolar Glider Competition 2099"),
    ("Zolar Glider Competition 2099", "Glider Competition", "", "Zolar Glider Competition 2099"),
    ("Dream with Zs - ZASA", "Learn More about the Dream with Zs Challenge about Dream with Zs", "ZASA", "ZASA Dream with Zs Challenge"),
    ("Pushback to the Future - ZrivenData", "University Challenge Details Here", "", "Pushback to the Future"),
    ("Dream with Zs", "Learn More about the Dream with Zs Challenge about Dream with Zs 2098-2099", "ZASA", "ZASA Dream with Zs Challenge"),
    ("Essay Contest", "Zolar Essay Contest about Lunar Exploration", "", "Zolar Essay Contest about Lunar Exploration"),
    # 系所網站每一頁的標題都只有系名，連結上才寫了是哪一場
    ("國立甲乙大學材料科學與工程學系暨研究所", "【轉知】「第五屆Zerck Young Scientist Award 甲乙年輕科學人獎」歡迎投稿", "", "第五屆Zerck Young Scientist Award 甲乙年輕科學人獎"),
])
def test_name_says_whose_contest_it_is(title, listed, org, want, monkeypatch, as_of):
    as_of(2026, 12, 26)
    monkeypatch.setattr(societies, "SEEDS", (Seed("https://www.zmech.example/events", "甲乙學會", ("mechanical",), org=org),))
    assert named(title, listed) == want


def found(title, listed, text, url="https://zmech.example/events/x", **kw):
    return from_rules(RawItem("web", url, listed, via="https://zmech.example/events", **kw), title, text)


def test_link_to_several_contests_does_not_name_the_page():
    text = ("Browse a list of upcoming conferences sponsored by ZEEE.\nInternational Conference on Power Electronics and Drives\nConference on Electric Power and Renewable Energy\n"
            "Workshop on electric machines, power systems and circuit design\nAutomation and robotics congress for electrical engineers\n"
            "Student Design Contest\nMember awards and competitions\nRobotics Challenge finals\n")
    title, url = "Conference Schedule - ZEEE Industry Applications Society", "https://zeee.example/conferences/conference-schedule"
    assert found(title, "ZAS Chapter Awards and Contests", text, url) is None
    # 連結講的是某一場，或網址寫明是競賽，標題看不出來也收
    assert found("Zolar Bridge Build", "Student Competition", text, "https://zeee.example/bridge-build").name == "Zolar Bridge Build"
    assert found("Formula Zolar", "Formula Zolar", text, "https://zeee.example/student-competitions/formula-zolar.html").name == "Formula Zolar"


def test_society_field_counts_as_evidence():
    """學會自己的競賽頁常只寫「Steel Bridge Competition」，不會一再強調是哪個領域。"""
    text = f"Student Steel Bridge Competition\nTeams present their bridges at the regional event.\nRegistration deadline: {SOON.isoformat()}"
    assert found("Student Steel Bridge Competition", "Student Steel Bridge Competition", text) is None
    assert found("Student Steel Bridge Competition", "Student Steel Bridge Competition", text, hints=("engineering",)).domains[0] == "engineering"


def test_prize_linked_from_a_contest_list_is_kept_while_open():
    text = "The prize invites researchers to improve satellite orbit prediction.\nSpacecraft and satellites are at risk from solar storms.\n"
    url = "https://zasa.example/prizes-challenges/heliophysics-prize"
    got = found("ZASA Heliophysics Prize - ZASA", "ZASA Heliophysics Prize", f"{text}Submission Deadline: {SOON.isoformat()}", url)
    assert got.name == "ZASA Heliophysics Prize" and got.deadline == SOON
    assert found("ZASA Heliophysics Prize - ZASA", "ZASA Heliophysics Prize", text, url) is None  # 看不出還在收件
    assert found("ZASA Annual Report", "Annual Report", f"{text}Deadline: {SOON.isoformat()}", "https://zasa.example/reports/annual") is None


def test_edition_written_on_the_list_marks_it_as_recurring():
    past = (date.today() - timedelta(days=60)).isoformat()
    text = f"甲乙優秀機械博士論文獎\n提高機械工程博士教育品質\n設立宗旨 機械工程人才\n申請日期截止：{past}"
    assert found("甲乙基金會 | 甲乙優秀機械博士論文獎 | 緣起", "甲乙優秀機械博士論文獎 第16屆活動開跑！", text).recur == 2
    assert found("甲乙基金會 | 甲乙優秀機械博士論文獎 | 緣起", "甲乙優秀機械博士論文獎", text).recur == 0


def seen(name):
    return Extraction(is_contest=True, name=name, organizer="", domains=["mechanical"], deadline=None, deadline_quote=None, eligibility="", prize="", location="", mode="", summary="")


def test_ai_does_not_drop_whose_contest_it_is():
    base = Contest("ZMechE Design Challenge", "https://zmech.example/x", "web", ["mechanical"], organizer="ZMechE")
    text = "Design Challenge 2099 for mechanical engineering students"
    assert merge_ai(base, seen("Design Challenge 2099"), text).name == "ZMechE Design Challenge 2099"
    assert merge_ai(base, seen("Lunar Rover Challenge"), text).name == "Lunar Rover Challenge"  # 認出別的名稱就照它的


# ---- 整個流程 ----
HUB, SUB, FAR = "https://zmech.example/challenges", "https://events.zmech.example/rail", "https://other.example/x"


def offline_except(monkeypatch, pages, seeds):
    monkeypatch.setattr(societies, "SEEDS", seeds)
    monkeypatch.setattr(pipeline, "SOURCE_BY_KEY", {"societies": Source("societies", "學會與機構", "web", societies.societies)})
    monkeypatch.setattr(pipeline.Runner, "_look_back", lambda *a: None)

    class Net:
        def open(self, url):
            if url not in pages:
                raise FetchError("連線失敗")
            return pages[url]

        def close(self):
            pass
    monkeypatch.setattr(pipeline, "Fetcher", Net)


def page(name):
    body = ("Student teams compete with a machine they design and build.\nOpen to students of mechanical engineering.\n"
            "Entries are judged on mechanical design and robotics.\n")
    return name, f"{name}\n{body}Registration deadline: {SOON.isoformat()}", []


def test_contests_on_a_society_page_are_collected(tmp_path, monkeypatch):
    pages = {HUB: ("Challenges", "Our challenges " * 20, [Link("Learn More about the Railway Challenge about Railway 2098", SUB, True), Link("Glider Competition", FAR, True)]),
             SUB: page("Railway"), FAR: page("Glider Competition")}
    offline_except(monkeypatch, pages, (Seed(HUB, "甲乙力學學會", ("mechanics", "mechanical"), org="ZMechE"),))
    db = Database(tmp_path / "x.db")
    p = Progress(db.start_run("x"))
    Runner(db, Settings()).run(Request(use_ai=False), p)
    db_rows = db.query(status="all")
    rows = {r["name"]: r["organizer"] for r in db_rows}
    db.close()
    assert rows == {"ZMechE Railway Challenge": "ZMechE", "Glider Competition": ""}  # 連到別的網站的，不是這個單位辦的
    by = {r["name"]: r["domains"] for r in db_rows}
    assert by["ZMechE Railway Challenge"][0] == "mechanics" and "mechanics" not in by["Glider Competition"]
    assert p.sources["societies"]["count"] == 2


def test_the_list_can_be_filtered_by_this_source(tmp_path, monkeypatch):
    """順著公告頁找到的競賽，在清單上選「來源：學會與機構」要看得到；以前從搜尋引擎找到、記成一般網頁的也算。"""
    pages = {HUB: ("Challenges", "Our challenges " * 20, [Link("Railway Challenge", SUB, True), Link("Glider Competition", FAR, True)]),
             SUB: page("Railway Challenge"), FAR: page("Glider Competition")}
    offline_except(monkeypatch, pages, (Seed(HUB, "甲乙機械工程師學會", ("mechanical",)),))
    db = Database(tmp_path / "x.db")
    db.save(from_rules(RawItem("web", FAR, "Glider Competition"), *pages[FAR][:2]))
    Runner(db, Settings()).run(Request(use_ai=False), Progress(db.start_run("x")))
    names = lambda source: {r["name"] for r in db.query(status="all", source=source)}  # noqa: E731
    assert names("societies") == {"Railway Challenge", "Glider Competition"}
    db.save(from_rules(RawItem("web", SUB, "Railway Challenge"), *pages[SUB][:2]))  # 之後搜尋引擎又找到，不會改回一般網頁
    assert names("societies") == {"Railway Challenge", "Glider Competition"}
    db.close()


def test_stored_pages_of_this_source_are_read_again_when_the_rules_change(tmp_path):
    d = Database(tmp_path / "x.db")
    due = date.today() + timedelta(days=30)
    d.save(Contest("Railway Challenge", SUB, "societies", ["mechanical"]))
    d.save_page(SUB, "Railway Challenge", f"Railway Challenge\nmechanical design mechanical\nRegistration deadline: {due.isoformat()}")
    d._c.execute("PRAGMA user_version=1")
    d._c.commit()
    d.close()
    d = Database(tmp_path / "x.db")
    assert [r["deadline"] for r in d.query(status="all")] == [due.isoformat()]
    d.close()


def test_fixed_lists_do_not_use_up_the_daily_revisits(monkeypatch):
    """每日更新會輪流回去看以前找到的列表頁；固定會看的那幾頁不該占掉名額。"""
    other = "https://dept.example/contests"
    pages = {HUB: ("Challenges", "Our challenges " * 20, [Link("Railway Challenge", SUB, True)]), SUB: page("Railway Challenge"),
             other: ("Contests", "Our contests " * 20, [Link("Glider Competition", FAR, True)]), FAR: page("Glider Competition")}
    offline_except(monkeypatch, pages, (Seed(HUB, "甲乙機械工程師學會", ("mechanical",)),))
    monkeypatch.setattr(pipeline, "LISTS_A_DAY", 1)
    db = Database(":memory:")
    yesterday = date.today().toordinal() - 1
    db.put("lists", {HUB: ["Challenges", yesterday - 1, 0], other: ["Contests", yesterday, 0]})
    p = Progress(db.start_run("x", True), daily=True)
    Runner(db, Settings()).run(Request(use_ai=False), p)
    names = {r["name"] for r in db.query(status="all")}
    db.close()
    assert names == {"Railway Challenge", "Glider Competition"}


def test_lists_that_cannot_be_read_do_not_hide_that_we_are_offline(monkeypatch):
    offline_except(monkeypatch, {}, (Seed(HUB, "甲乙機械工程師學會", ("mechanical",)),))
    db = Database(":memory:")
    daily = Daily(db, Runner(db, Settings(ai_provider="none")), clock=lambda: datetime(2026, 12, 23, 9))
    daily.begin()
    until = time.monotonic() + 5
    while daily.active and time.monotonic() < until:
        daily.tick()
        time.sleep(0.01)
    assert db.get("daily_last")["message"] == OFFLINE
    db.close()


def test_it_is_one_of_the_sources():
    assert [s.key for s in SOURCES].count("societies") == 1


# ---- 同一頁不管怎麼找到的，判斷都要一樣 ----
ZSM = (Seed("https://www.zsm.example/students", "ZSM 甲乙材料學會", ("materials", "paper"), org="ZSM"),
       Seed("https://xdrone.army.example/competitions", "xDrone 甲乙陸軍競賽", ("defense",), org="xDrone"))
BRIDGE = "Doomsday Competition\nTeams build a rig and bring it to the annual meeting.\nCheer for your team and win a trophy.\n"


def by_search(url, title="Doomsday Competition", text=BRIDGE):
    return from_rules(RawItem("web", url, title), title, text)


def test_page_found_by_a_search_engine_is_judged_the_same(monkeypatch):
    monkeypatch.setattr(societies, "SEEDS", ZSM)
    for url in ("https://www.zsm.example/students/doomsday", "https://events.zsm.example/doomsday"):
        got = by_search(url)
        assert (got.name, got.organizer, got.domains) == ("ZSM Doomsday Competition", "ZSM", ["materials"])
    assert by_search("https://other.example/doomsday") is None      # 別的網站，看不出是什麼領域
    assert by_search("https://news.army.example/doomsday") is None  # 同一個大單位底下的別的網站


def test_upgrade_keeps_what_only_the_society_tells(tmp_path, monkeypatch):
    monkeypatch.setattr(societies, "SEEDS", ZSM)
    path, url = tmp_path / "x.db", "https://www.zsm.example/students/doomsday"
    d = Database(path)
    d.save(by_search(url))
    d.save_page(url, "Doomsday Competition", BRIDGE)
    d.close()
    monkeypatch.setattr("contest_radar.db.RULES", 9999)
    d = Database(path)
    rows = d.query(status="all")
    d.close()
    assert [(r["name"], r["domains"]) for r in rows] == [("ZSM Doomsday Competition", ["materials"])]


def test_upgrade_reads_the_date_the_same_way(tmp_path, monkeypatch):
    """系所網站每頁標題都是系名：公告日要從那一則的標題旁邊找，升級重讀時也一樣。"""
    day, due = date.today() - timedelta(days=20), date.today() + timedelta(days=20)
    dept, name, url = "國立甲乙大學材料科學與工程學系暨研究所", "甲乙材料海報競賽", "https://mse.zz.edu.tw/n?id=7"
    text = f"系務消息\n{day:%Y.%m.%d}\n【轉知】{name}\n材料科學相關科系皆可參加，展示奈米材料與複合材料的研究成果。\n報名至{due.month}月{due.day}日止\n去年為{due.year - 1}年{due.month}月{due.day}日"
    got = from_rules(RawItem("web", url, f"【轉知】{name}", via="https://mse.zz.edu.tw/"), dept, text)
    assert got.deadline == due
    path = tmp_path / "x.db"
    d = Database(path)
    d.save(got)
    d.save_page(url, dept, text)
    d.close()
    monkeypatch.setattr("contest_radar.db.RULES", 9999)
    d = Database(path)
    rows = d.query(status="all")
    d.close()
    assert [r["deadline"] for r in rows] == [due.isoformat()]
