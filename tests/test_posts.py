"""社群貼文：搜尋引擎只給標題的前幾個字，競賽名稱多半在內文裡。"""
from datetime import date, timedelta

import pytest

from contest_radar.dates import published, says_closed
from contest_radar.domains import classify
from contest_radar.models import RawItem
from contest_radar.pipeline import Request, build_plan, from_rules
from contest_radar.sources.web import _social_queries, dated, post_title, reworded

TODAY = date(2026, 12, 22)


@pytest.mark.parametrize("title,text,want", [
    ('Zero Association on X: "It\'s that time ...',
     "Jul 16, 2026 · Registration for the 2027 Zorbian Rocketry Challenge is now open. The Zorbian Rocketry Challenge inspires students", "2027 Zorbian Rocketry Challenge"),
    ('ZX on X: "Registration Is Open for the ZX AI ...', "Jul 16, 2026 · Registration Is Open for the ZX AI DevMaster Hackathon! Join the global online competition", "ZX AI DevMaster Hackathon"),
    ('ZPath on X: "Ready to shape the future of healthcare ...',
     "Ready to shape the future with AI? Applications are now open for the Zarvard Health Systems Lab (ZSIL) Hackathon 2027, a global opportunity", "Zarvard Health Systems Lab (ZSIL) Hackathon 2027"),
    ('zchem on X: " From Zator Hackathons 1, 2 & 3 to the ...', "Dec 17, 2026 · 🚀 From Zator Hackathons 1, 2 & 3 to the NEW ZabRat Hackathon! 🐀 Registration is NOW OPEN!", "ZabRat Hackathon"),
    ('ZCode on X: "Registration for Zivan Hackathon 2026 is ...', "Oct 26, 2026 · Registration for Zivan Hackathon 2026 is open until October 31!", "Zivan Hackathon 2026"),
    ("ZentureX 2026 Hackathon is now open for registration. We ...", "Apr 18, 2026 · Apr 18 ZentureX 2026 Hackathon is now open for registration.", "ZentureX 2026 Hackathon"),
    ('Zelley on X: "$50,000 CoinZtats API Hackathon $50,000 ...', "$50,000 CoinZtats API Hackathon 💰 🏆 $50,000 total prize pool", "CoinZtats API Hackathon"),
    ('Zlektor on X: "The project submission deadline for the ...', "Dec 15, 2026 · The project submission deadline for the ZTM32Cube Innovation Challenge has been extended", "ZTM32Cube Innovation Challenge"),
    ('Z on X: "Registration for the International Autonomous Drone ...', "Registration for the International Autonomous Drone Olympiad 2027 is now open", "International Autonomous Drone Olympiad 2027"),
    ("Something else entirely, nothing to see in the title ...", "Apr 18, 2026 · Apr 18 ZentureX 2026 Hackathon is now open for registration.", "ZentureX 2026 Hackathon"),
    ("甲乙高中校園大小事", "Introducing the Zellow Drone Cup 2027! Register by January 5", "Zellow Drone Cup 2027"),
])
def test_name_comes_from_the_post_when_the_title_is_cut_off(title, text, want):
    assert post_title(title, text) == want


@pytest.mark.parametrize("title,text", [
    ("Registration is OPEN for Find Zevil! the first hackathon for ...", "Apr 1, 2026 · No background required. Registration open April 1. Hackathon starts April 15."),
    ('ZSoon · Hackathon alerts on X: "3. Road Zafety Hackathon ...', "Dec 15, 2026 · Find out the best Road Zafety Innovation Challenge. 4. Zealms 2.0 XR Hackathon 5. Zebra Cloud Hackathon"),
    ("V | Zicrosoft biggest Hackathon for 2027!!! Program Name ...", "Your cheat sheet: from Zicrosoft Imagine Cup and Zoogle Solution Challenge to Zlipkart GRiD and Zamazon ML Challenge!"),
])
def test_half_a_sentence_is_not_a_name(title, text):
    """只有半句話，或一口氣介紹好幾場的，看不出是哪一場競賽。"""
    assert post_title(title, text) == ""
    assert from_rules(RawItem("x", "https://x.com/a/status/1", post_title(title, text), text, fetchable=False), "", text) is None


@pytest.mark.parametrize("title,text,want", [
    ("VZSITHON 3.0 | Nation's Biggest Chip Design Competition", "Register for the Zorro Cup Challenge", "VZSITHON 3.0 | Nation's Biggest Chip Design Competition"),
    ("甲乙大灣區具身智能機器人大賽將於2026年10月2...", "大賽面向高校組開放報名", "甲乙大灣區具身智能機器人大賽將於2026年10月2..."),
    ('甲乙系 on Instagram: "2027 甲乙盃報名"', "", "2027 甲乙盃報名"),
])
def test_complete_or_chinese_titles_are_kept(title, text, want):
    assert post_title(title, text) == want


def post(title, text):
    t = post_title(title, text)
    return from_rules(RawItem("x", "https://x.com/a/status/1", t, text, fetchable=False), t, text)


def test_cut_off_post_becomes_a_contest():
    due = date.today() + timedelta(days=40)
    c = post('Zitachi on X: "Startups, help shape how transformers ...', f"Startups, help shape how transformers are made. The Zitachi Energy Innovation Challenge offers up to USD 35,000. Apply by {due:%d %B %Y}. Power grid, energy storage.")
    assert (c.name, c.deadline) == ("Zitachi Energy Innovation Challenge", due) and "energy" in c.domains


def test_applications_open_is_an_open_call():
    c = post('ZPath on X: "Ready to shape the future ...', "Applications are now open for the Zarvard Robotics Hackathon, robotics and AI for students")
    assert c.name == "Zarvard Robotics Hackathon"


@pytest.mark.parametrize("text,want", [
    ("The Zorro Hackathon registration form has closed before the announced deadline", True),
    ("Applications have been closed. Thank you.", True), ("Submission portal is now closed", True),
    ("Early registration has closed; regular registration is open", False), ("Registration closes on May 5", False),
])
def test_closed_form_means_closed(text, want):
    assert says_closed(text) is want


# ---- 查法 ----
def test_x_is_asked_for_open_calls():
    """X 上的「drone competition」多半在談國際競爭；找開放申請的「challenge」才找得到競賽。"""
    p = build_plan(Request(domains=["drones"]), None, TODAY, print)
    assert _social_queries(p, "x") == [("zh", "無人機 競賽 2027 報名"), ("en", "drone challenge 2027 apply deadline")]
    assert _social_queries(p, "facebook") == [("zh", "無人機 競賽 2027 報名"), ("en", "drone competition 2027")]


def test_x_always_looks_for_hackathons():
    """X 上的競賽多半是黑客松，不能等到輪到那一天才找。"""
    for day in range(4):
        p = build_plan(Request(), None, TODAY + timedelta(days=day), print)
        assert ("en", "hackathon 2027 registration") in _social_queries(p, "x")
    p = build_plan(Request(domains=["materials"]), None, TODAY, print)  # 沒要找黑客松就不查
    assert not any("hackathon" in q for _, q in _social_queries(p, "x"))


def test_threads_is_asked_the_way_posts_are_written():
    """Threads 上查「無人機 競賽 2027 報名」，回來的是餐廳、飯店；照貼文的寫法問「徵件 報名截止」才找得到競賽。"""
    p = build_plan(Request(domains=["drones"]), None, TODAY, print)
    assert _social_queries(p, "threads")[0] == ("zh", "無人機 競賽 徵件 報名截止")
    assert reworded("無人機 競賽 徵件 報名截止", 1) == "無人機 競賽 報名截止"  # 回空白時再換個寫法
    for day in range(4):  # 黑客松最多，每天都查
        p = build_plan(Request(), None, TODAY + timedelta(days=day), print)
        assert ("zh", "黑客松 徵件 報名截止") in _social_queries(p, "threads")
    for other in (Request(domains=["materials"]), Request(region="intl")):  # 沒要找黑客松、只找國外的，不查這一句
        assert not any("黑客松" in q for _, q in _social_queries(build_plan(other, None, TODAY, print), "threads"))


@pytest.mark.parametrize("title,want", [
    ("簡單科普一下： 黑客松（Hackathon）就是一群人在有限的時間內，發揮...", ""),
    ("什麼是黑客松？", ""),
    ("黑客松是什麼？ 2027 星海黑客松報名中", "2027 星海黑客松報名中"),
    ("2027星海智慧製造競賽是一場結合機器人與 AI 的賽事", "2027星海智慧製造競賽是一場結合機器人與 AI 的賽事"),
])
def test_explaining_a_hackathon_is_not_a_name(title, want):
    text = "Oct 13, 2026 · App、網站、聊天機器人都可以。 10/24（六）現場黑客松 限額 80 人 10/18（日）23:59 報名截止 報名連結放在留言"
    assert post_title(title, text) == want
    assert want or from_rules(RawItem("threads", "https://www.threads.com/@a/post/b", want, text, fetchable=False), want, text) is None


# ---- 發文日期 ----
@pytest.mark.parametrize("text,want", [
    ("May 27, 2026 · Final 24 hours. Applications close tomorrow.", date(2026, 5, 27)), ("2026年10月10日 · 大賽開放報名", date(2026, 10, 10)),
    ("Join us · May 27, 2026 · Taipei", None), ("Registration now open. May 27, 2026 · Taipei", None),
])
def test_search_engine_tells_when_it_was_posted(text, want):
    assert published(text, "https://x.com/a/status/1") == want


def test_days_ago_is_stored_as_a_date():
    """「5 days ago」過幾天再讀就不對了，存成日期。"""
    today = date(2026, 12, 25)
    assert dated("5 days ago · Zorro Hackathon", today) == "Dec 20, 2026 · Zorro Hackathon"
    assert dated("1 day ago · Zorro", today) == "Dec 24, 2026 · Zorro" and dated("3 hours ago · Zorro", today) == "Dec 25, 2026 · Zorro"
    assert dated("2 天前 · 甲乙盃", today) == "Dec 23, 2026 · 甲乙盃" and dated("We met 5 days ago · Zorro", today) == "We met 5 days ago · Zorro"


def test_old_post_without_a_date_is_dropped():
    text = "Applications for the Zorro Energy Startup Challenge close tomorrow. Power grid and energy storage."
    old, new = (f"{date.today() - timedelta(days=n):%b %d, %Y} · {text}" for n in (210, 10))
    title = 'Z on X: "Final 24 hours. Applications ...'
    assert post(title, old) is None and post(title, new).name == "Zorro Energy Startup Challenge"


def test_deadline_without_a_year_follows_the_posting_date():
    posted, due = date.today() - timedelta(days=10), date.today() + timedelta(days=40)
    c = post('Z on X: "Registration for Zorro Hackathon is ...', f"{posted:%b %d, %Y} · Registration for Zorro Hackathon is open until {due:%B} {due.day}! AI and software.")
    assert c.deadline == due


def test_generic_names_do_not_name_a_contest():
    for name in ("2027 High School Tournament", "AI Hackathon", "Student Design Competition", "Global Hackathon 2027"):
        assert post_title('Z Lab on X: "Application deadline extended! The Zpace ...', f"The Zpace group invites students to join the {name}! Apply now") == ""


@pytest.mark.parametrize("name", ["ZTM Challenge: build with STM32Cube boards", "Zorro Contest for Raspberry Pi and ESP32 makers"])
def test_boards_are_electronics(name):
    assert "electronics" in classify(name)
