"""2026-12-26 每日更新實際收進來、逐筆看過後發現的問題。名稱都是虛構的。"""
from datetime import date, timedelta

import pytest

from contest_radar.db import Database, clean_name, norm_name
from contest_radar.dates import find_event
from contest_radar.models import Contest, RawItem
from contest_radar.pipeline import from_rules, merge_ai
from contest_radar.sources import luma
from tests.test_pipeline import extraction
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


# ---- 2026-12-28 ----

@pytest.mark.parametrize("title, want", [
    ("【徵件報名】2027 ZORV TAIWAN 創新應用獎 ZORV TAIWAN Innovation Awards|某某活動平台", "2027 ZORV TAIWAN 創新應用獎"),
    ("【熱烈報名中】2027 甲乙無人機競賽", "2027 甲乙無人機競賽"),
    ("【甲乙盃徵件】歡迎大專學生組隊參加", "甲乙盃"),  # 括號裡就是名稱的，不能拿掉
    ("Tabular Zorvex Challenge: SAR 10,000 prizes, due Dec 28", "Tabular Zorvex Challenge"),
    ("Zorvex Engineering Contest: Robots, Drones and Prizes", "Zorvex Engineering Contest: Robots, Drones and Prizes"),
])
def test_label_or_prize_line_around_the_name(title, want):
    assert clean_name(title).startswith(want) and "徵件報名" not in clean_name(title) and "due" not in clean_name(title)


def test_menu_page_under_a_contest_of_its_own():
    """「首頁／競賽計畫／2027 全國某某競賽／關於競賽」：上一層就是名稱，不能拿選單上的「徵件計畫資料」或別場競賽。"""
    menu = f"關於計畫\n計畫團隊\n徵件計畫資料\n競賽計畫\n{NEXT}丙丁電腦輔助設計軟體競賽\n{NEXT}全國大學校院甲乙晶片設計競賽\n活動花絮\n"
    c = read("關於競賽", f"跳到主要內容區塊\n{menu}:::\n首頁\n競賽計畫\n{NEXT}全國大學校院甲乙晶片設計競賽\n關於競賽\n關於競賽\n競賽目的\n鼓勵大專學生學習積體電路設計，培養晶片設計能力。", "https://proj.zorv.edu.tw/soc/cl.aspx?n=6")
    assert c and c.name == f"{NEXT}全國大學校院甲乙晶片設計競賽"


def test_menu_page_called_about_the_contest():
    """頁面標題只寫「關於競賽」：用內文裡網站自己的名稱。"""
    c = read("關於競賽", "跳到主要內容區塊\n搜尋\n關於競賽\n競賽介紹／辦法\n競賽消息\n競賽時程\n競賽報名及查詢\n歷屆試題\n大學校院甲乙晶片設計競賽\n研究所數位電路設計組", "https://proj.zorv.edu.tw/chip/cl.aspx?n=1")
    assert c and c.name == "大學校院甲乙晶片設計競賽"
    # 內文只有說明，沒有名稱：不能把整句話當成名稱
    c = read("關於競賽", "歡迎機器人、自動化相關科系組隊報名，競賽辦法與報名表如附件。\n報名截止：1月15日", "https://proj.zorv.edu.tw/robot/cl.aspx?n=1")
    assert not c or not c.name.startswith("歡迎")
    c = read("公告", f"歡迎報名參加「{NEXT}全國甲乙機器人競賽」。\n報名截止：{NEXT}年1月15日", "https://proj.zorv.edu.tw/robot/cl.aspx?n=2")
    assert c.name == f"{NEXT}全國甲乙機器人競賽"


@pytest.mark.parametrize("card, title, text, want", [
    (f"06 Jan {NEXT} → 08 Jan {NEXT} zTech | Live at ZES {NEXT} Challenge · Innovation Las Vegas , United States", f"zTech | Live at ZES {NEXT} — Zorv Events",
     f"zTech | Live at ZES {NEXT} is an international pitch competition in Las Vegas on dual-use technologies.\nCategories\nInnovation\nChallenge\nScope\nDual (Civil / DefSec)\nAbout\n"
     f"zTech | Live at ZES {NEXT} is an international pitch competition in Las Vegas on dual-use technologies. Run by the US Army's zTech programme, it is open to teams of all sizes. Key topics include robotics.", (date(NEXT, 1, 6), date(NEXT, 1, 8))),
    # 只有分類寫 Challenge，內容是展示會
    (f"25 Jan {NEXT} → 26 Jan {NEXT} UGV Winter demonstration Challenge · Drones / Robotics", f"UGV Winter demonstration {NEXT} — Zorv Events",
     "UGV Winter Demonstration is an international demonstration on unmanned ground vehicles for the armed forces.\nCategories\nDrones / Robotics\nChallenge\nAbout", None),
])
def test_event_card_as_link_text(card, title, text, want):
    """列表頁的連結文字是一整張卡片：日期、名稱、分類、地點。"""
    c = read(title, text, "https://events.zorv.example/event/1", via="https://events.zorv.example/")
    c = from_rules(RawItem("web", "https://events.zorv.example/event/1", card, via="https://events.zorv.example/"), title, text)
    assert (c and (c.event_start, c.event_end)) == want
    assert not c or not c.name.startswith("06 Jan") and "Las Vegas" not in c.name


def test_page_already_announces_the_next_edition(as_of):
    """別的網站連過來寫的是第二十一屆，頁面已經在公告第 22 屆。"""
    as_of(2026, 12, 28)
    text = "最新消息\n2026-11-05\n置頂\n[~重要公告~]第22屆甲乙訊號處理創思設計競賽 - 線上說明會"
    c = from_rules(RawItem("web", "https://dsp.zorv.edu.tw/", "第二十一屆甲乙訊號處理創思設計競賽"), "最新消息 | DSP", text)
    assert c and c.name == "第22屆甲乙訊號處理創思設計競賽" and "electronics" in c.domains


def test_how_long_a_score_is_kept_is_not_a_deadline():
    text = f"甲乙積體電路應用技能競賽\n競賽成績採認說明\n四、術科成績保留期限\n至{NEXT}年12月31日止。\n五、學科補考辦理方式"
    c = read("甲乙積體電路應用技能競賽", text)
    assert c and c.deadline is None


def test_ai_takes_the_first_day_of_the_event_for_the_deadline():
    """「Date: 10/30 — 隔年 1/30」是活動期間；AI 把第一天當成截止日。"""
    text = f"Zorvex Engineering Hackathon\nDate:\n{NEXT}-10-30 — {NEXT + 1}-01-30\nLocation:\nOnline\nThis hackathon calls for smart electronics."
    base = read("Zorvex Engineering Hackathon", text)
    assert base.event_start == date(NEXT, 10, 30)
    said = lambda quote: merge_ai(base, extraction(deadline=f"{NEXT}-10-30", deadline_quote=quote), text)  # noqa: E731
    assert said(f"{NEXT}-10-30 — {NEXT + 1}-01-30").deadline is None
