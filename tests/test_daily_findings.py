"""2026-12-26 每日更新實際收進來、逐筆看過後發現的問題。名稱都是虛構的。"""
from datetime import date, timedelta

import pytest

from contest_radar.db import Database, clean_name, norm_name
from contest_radar.dates import find_event
from contest_radar.models import Contest, RawItem
from contest_radar.pipeline import from_rules
from contest_radar.sources import luma
from tests.test_sources import page

NEXT = date.today().year + 1


def read(title, text, url="https://zorvex.org/hackathon", **more):
    return from_rules(RawItem("web", url, title, **more), title, text)


@pytest.mark.parametrize("slug, want", [
    ("abc", "https://luma.com/abc"),
    ("https://events.zorvex.org/defense-2027", "https://events.zorvex.org/defense-2027"),  # 自己有網站的主辦，網址是完整的
])
def test_luma_events_hosted_elsewhere(slug, want):
    i, = luma.parse(page(url=slug))
    assert i.url == want


@pytest.mark.parametrize("title", [f"Europe Hackathons {NEXT} — EU, UK & Online", f"Asia Hackathons {NEXT}", f"European Hackathons {NEXT}"])
def test_hackathons_of_a_continent_is_a_list(title):
    text = "Browse 210 upcoming hackathons across the region. Find online and in-person events. Next 7 days: Brightwater Build Weekend. Register now."
    assert read(title, text) is None


@pytest.mark.parametrize("a, b, same", [
    ("Zorvex Processing Cup (ZP Cup)", "Zorvex Processing Cup", True),
    ("Zorvex Rover Prize (ZR Prize) 2027", "Zorvex Rover Prize", True),
    ("Zorvex Processing Cup (AB Cup)", "Zorvex Processing Cup", False),  # 不是這個名稱的縮寫
])
def test_short_form_with_its_noun(a, b, same):
    assert (norm_name(a) == norm_name(b)) is same


@pytest.mark.parametrize("title, want", [
    ("AI Agent × Web3 × IC Design 黑客松 | Zorvethon Taiwan 2027", "Zorvethon Taiwan 2027"),
    ("星客松 ZORVETHON 2027：1.22-24 线下 AI 产品黑客松，赛程与报名", "星客松 ZORVETHON 2027"),
    ("Enter the Zorvex Student Challenge 2027", "Zorvex Student Challenge 2027"),
    ("Design. Build. Compete. Take on the 2027 ZORVE Student Design Competitions", "2027 ZORVE Student Design Competitions"),
    # 通用的字不是專名，照原來的
    ("2027 全國智慧製造黑客松 | Hackathon 2027", "2027 全國智慧製造黑客松"),
    ("Zorvex Robotics Challenge | Marathon Building", "Zorvex Robotics Challenge"),
    ("Zorvex Datathon 2027 | City of Davos", "Zorvex Datathon 2027"),
])
def test_proper_name_in_the_title(title, want):
    assert clean_name(title) == want


@pytest.mark.parametrize("text, want", [
    (f"Registration for the {NEXT} ZORV Glider Design Challenge is now open. Registration closes March 5, {NEXT}.", "ZORV Glider Design Challenge"),
    (f"ZORV members welcome. The Glider Design Challenge is open to aerospace students. Registration closes March 5, {NEXT}.", "Glider Design Challenge"),
])
def test_host_before_the_name(text, want):
    c = read("Glider Design Challenge - ZORV", text + " Students design an aircraft and fly it in a simulator. Aerospace engineers judge the aircraft.")
    assert c and c.name == want


@pytest.mark.parametrize("text, want", [
    ("Speed Zorvex, an online hackathon: online hackathon, 29 Jan – 1 Feb 2027. Prize pool USD 2.0K.", (date(2027, 1, 29), date(2027, 2, 1))),
    ("Zorvex Fest: in-person hackathon in Ahmedabad, India, from 1 Jan 2027. Prize pool INR 40.0K.", None),  # 只寫哪天開始，看不出哪天結束，留空
    ("What's the challenge?\nWhen\n2–6 June 2027\nCompetition days 4 & 5 June\nWhere\nDavos, Switzerland", (date(2027, 6, 2), date(2027, 6, 6))),
    ("When: 2–6 June 2027\nWhere: Davos", (date(2027, 6, 2), date(2027, 6, 6))),
    # 截止日、說明會不是活動日期
    ("Submission deadline for the challenge, March 5, 2027", None),
    ("Info session for the hackathon, March 5, 2027", None),
])
def test_event_dates_in_plain_english(text, want):
    assert find_event(text) == want


@pytest.mark.parametrize("said", ["為期3天的「ZDTH 星海國防科技黑客松」今於台大登場", "星海國防科技黑客松（ZDTH）今天在台灣大學登場", "「星海國防科技黑客松」今（2）日於台大開幕"])
def test_news_of_the_opening_day(said):
    day = date.today() - timedelta(days=40)
    text = f"星海國防科技黑客松起跑 聚焦無人機\n{day:%Y/%m/%d} 15:48\n{said}，內容聚焦無人機與國防科技。黑客松集結軟體、無人載具與國防研究人才，隊伍以3天密集開發，歡迎報名參加下一屆。"
    c = read("星海國防科技黑客松起跑 聚焦無人機", text, "https://news.zorvex.tw/breakingnews/5593279")
    assert c is None or c.event_start == day


def test_opening_day_needs_the_contest_in_the_sentence():
    day = date.today() - timedelta(days=10)
    text = f"{NEXT}全國無人機競賽 開始報名\n{day:%Y/%m/%d}\n台北國際機器人展今天在南港展覽館登場。{NEXT}全國無人機競賽報名中，歡迎組隊。"
    c = read(f"{NEXT}全國無人機競賽 開始報名", text, "https://news.zorvex.tw/1")
    assert c and c.event_start is None


@pytest.mark.parametrize("old, new, want", [
    (f"ZORV Glider Design Challenge {NEXT}", "Glider Design Challenge", "old"),  # 少了主辦與年份
    (f"ZORV Glider Design Challenge {NEXT}", "ZORV Glider Design Challenge", "old"),
    (f"Student Drone Challenge {NEXT - 1}-{NEXT}", f"Student Drone Challenge {NEXT - 1}-{NEXT} – ZORV Education", "old"),  # 多黏了網站名
    ("Zorvex Student Challenge", f"Zorvex Student Challenge {NEXT}", "new"),
    (f"Zorvex Student Challenge {NEXT - 2}", "Zorvex Student Challenge", "new"),  # 上一屆的年份不能留著
    ("Zorvex Challenge", f"Zorvex Challenge – Robotics Competition {NEXT}", "new"),
    ("Zorvex Glider Challenge", "Glider Challenge", "new"),  # 不是縮寫，看不出是不是主辦，照網頁寫的
])
def test_rereading_a_page_never_makes_the_name_worse(old, new, want):
    db = Database(":memory:")
    for name in (old, new):
        db.save(Contest(name=name, url="https://zorvex.org/challenge", source="web", domains=["aerospace"], deadline=date.today() + timedelta(days=30)))
    assert [r["name"] for r in db.query(status="all")] == [{"old": old, "new": new}[want]]
    db.close()


@pytest.mark.parametrize("title, kept", [
    ("Global Zorvex Drawing Challenge", False), ("Zorvex Photography Contest 2027", False), ("Space Painting Competition", False), ("Zorvex Poetry Prize", False),
    ("Zorvex Photo Editing App Challenge", True), ("Zorvex Drawing Hackathon", True), ("Zorvex Engineering Drawing Competition", True), ("Zorvex Winter Build Challenge", True),
])
def test_art_contest_on_a_hackathon_platform(title, kept):
    """登在黑客松平台上的畫圖、攝影比賽，不能因為平台預設的標籤就算成黑客松。"""
    item = RawItem("devpost", "https://zorvex.devpost.com/", title, structured=True, hints=("hackathon",), deadline=date.today() + timedelta(days=20))
    assert (from_rules(item, title, "") is not None) is kept
