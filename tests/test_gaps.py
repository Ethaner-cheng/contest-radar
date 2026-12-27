"""完善度檢查找到的缺口：錯的截止日、重複、不是單一競賽的頁面、論文類雜訊、漏找。文字取自實際網頁的寫法。"""
from datetime import date, timedelta

import pytest

from contest_radar.dates import find_deadline, latest_year, published
from contest_radar import db as db_module
from contest_radar.db import Database, clean_name, norm_name, same_event
from contest_radar.domains import classify, is_news, looks_like_contest
from contest_radar.models import Contest, RawItem
from contest_radar.net import html_to_text
from contest_radar.pipeline import from_rules


def rules(title, text, url="https://a.tw/1", source="web"):
    return from_rules(RawItem(source, url, title), title, text)


# ---- 截止日 ----
@pytest.mark.parametrize("text", [
    "首獎美金 10,000 元。\n參賽資格:須至 116 年 9 月 30 日止維持在學身分;116 年 6 月畢業者不符資格",
    "參賽資格：學生身分須有效至 2027 年 6 月 30 日止",
    "參賽者須年滿 18 歲（計算至 2027/7/31 止）",
    "Upcoming Events\nOnline Judging Deadline for Phase 2: Innovation Stage\nMonday, February 01, 2027 11:59 pm",
    "Lead Judging Deadline for Phase 2: Innovation Stage Tuesday, February 16, 2027",
    "The optional pre-registration window closed on November 24, 2026. Businesses may register on-site January 6-8, 2027.",
    "Last Date for Registration June 2027\nIdea Submission Deadline June 2027\nHackathon Date 21 June 2027\nResult Announcement 21 June 2027",
])
def test_eligibility_and_judging_dates_are_not_the_deadline(text):
    assert find_deadline(text) is None


@pytest.mark.parametrize("text,want", [
    ("參賽資格：在學學生\n報名期限：自即日起至 116 年 1 月 15 日止", date(2027, 1, 15)),
    ("限在學學生參加，報名至 2027/1/15 止", date(2027, 1, 15)),
    ("自即日起至 2027/1/15 止，須具學生身分", date(2027, 1, 15)),
    ("Submission Deadline: January 15, 2027\nJudging: January 20 - 25, 2027", date(2027, 1, 15)),
])
def test_deadline_next_to_eligibility_or_judging_is_still_found(text, want):
    assert find_deadline(text).value == want


@pytest.mark.parametrize("label", ["競賽得獎名單公告", "初賽入圍名單公告：", "得獎公告:", "初賽結果公告", "書審結果、試題公告", "初賽審核公告", "入選公告"])
def test_result_announcement_is_not_when_the_page_was_posted(label):
    assert published(f"最新消息\n{label}\n2026-11-04\n大家期待已久") is None


@pytest.mark.parametrize("label", ["公告日期：", "發布日期：", "【公告】", "公告", "活動公告", "Published on"])
def test_real_posting_date_is_still_read(label):
    want = None if label == "【公告】" else date(2026, 11, 4)
    assert published(f"最新消息\n{label}\n2026-11-04\n大家期待已久") == want


def test_result_announcement_does_not_push_the_deadline_to_next_year():
    text = ("2026全國大專校院智慧創新暨跨域整合創作競賽\n最新消息\n競賽得獎名單公告\n競賽得獎名單公告\n2026-11-04\n大家期待已久\n"
            "競賽時程\n05/05\n報名開始\n歡迎大家踴躍報名!\n07/10\n報名截止\n報名時間至07/10 23:59")
    assert find_deadline(text, since=published(text)).value == date(2026, 7, 10)


def test_old_rule_left_on_a_home_page_is_not_the_deadline():
    year = date.today().year
    text = f"某某盃創意獎\n最新消息\n第24屆某某盃創意獎開跑 晶片與電路設計競賽\n{year}-01-05\n參賽須知\n以此帳號密碼登入官網，並請於\n2019年05月25日\n前登入作品繳件區，完成報名資料修改"
    assert rules("某某盃創意獎", text, "https://award.example.tw/").deadline is None
    # 去年底截止的是這一屆，頁面提到下一屆也不算舊條款
    page = f"{year} Rocketry Challenge\nDeadline Dec 12 {year - 1} 11:59 PM\nThis system is not in use for {year + 1}. rocket rocket"
    assert rules("Rocketry Challenge", page, "https://rocketry.example.org/").deadline == date(year - 1, 12, 12)
    # 不是首頁的，多半是多年前的公告，旁邊列出近期消息而已
    assert rules("某某盃創意獎", text, "https://award.example.tw/news/12").deadline == date(2019, 5, 25)


def reopened(path, rows):
    """rows：(名稱, 網址, 內文, 截止日, 引文, 是否 AI 整理)。存成舊版資料再打開，回傳 {名稱: 資料}。"""
    d = Database(path)
    for name, url, text, due, quote, ai in rows:
        d.save(Contest(name, url, "web", ["programming"], deadline=due, deadline_quote=quote, ai=ai))
        d.save_page(url, name, text)
    d._c.execute("PRAGMA user_version=1")
    d._c.commit()
    d.close()
    d = Database(path)
    got = {r["name"]: r for r in d.query(status="all")}
    d.close()
    return got


def test_stored_deadlines_are_read_again_when_the_rules_change(tmp_path):
    status = "甲乙程式設計競賽\n參賽資格:須至 2099 年 9 月 30 日止維持在學身分;2099 年 6 月畢業者不符資格\n程式 程式\n報名截止：2099 年 3 月 8 日"
    judging = "Alpha Programming Challenge coding coding\nOnline Judging Deadline for Phase 2: Innovation Stage\nMonday, February 01, 2099 11:59 pm-11:59 pm CST"
    by_ai = "Beta Coding Contest 2099 coding coding\nTeams have to send everything in no later than midnight of 5 May 2099 to be considered"
    got = reopened(tmp_path / "x.db", [
        ("甲乙程式設計競賽", "https://a.tw/1", status, date(2099, 9, 30), "參賽資格:須至 2099 年 9 月 30 日止維持在學身分;2099", False),
        ("Alpha Programming Challenge", "https://b.org/1", judging, date(2099, 2, 1), "Deadline for Phase 2: Innovation Stage Monday, February 01, 2099 11:59 pm-11", True),
        ("Beta Coding Contest 2099", "https://c.org/1", by_ai, date(2099, 5, 5), "no later than midnight of 5 May 2099", True),
        ("丙丁程式設計競賽", "https://d.tw/1", "丙丁程式設計競賽 程式 程式\n報名截止：2099/4/1", None, "", False),
    ])
    assert got["甲乙程式設計競賽"]["deadline"] == "2099-03-08"      # 抓到參賽資格的日期
    assert got["Alpha Programming Challenge"]["deadline"] is None   # 評審的截止日
    assert got["Beta Coding Contest 2099"]["deadline"] == "2099-05-05"  # AI 從原文找到、規則讀不到的，照舊
    assert got["丙丁程式設計競賽"]["deadline"] == "2099-04-01"      # 以前讀不到，現在讀得到


def test_entry_that_says_it_is_closed_without_a_date_is_removed_on_recheck(tmp_path):
    got = reopened(tmp_path / "x.db", [("UAS Coding Challenge 2099", "https://a.org/1", "UAS Coding Challenge 2099\nRegistration now closed\ncoding coding", None, "", True),
                                       ("Open Coding Challenge 2099", "https://a.org/2", "Open Coding Challenge 2099\nRegister today\ncoding coding", None, "", True)])
    assert list(got) == ["Open Coding Challenge 2099"]


# ---- 重複 ----
@pytest.mark.parametrize("raw,want", [
    ("【創新育成中心】競賽公告2027智慧創新大賞｜報名至116年3月11日止", "2027智慧創新大賞"),
    ("競賽公告2027智慧創新大賞", "2027智慧創新大賞"),
    ("競賽公告：第3屆甲乙設計競賽", "第3屆甲乙設計競賽"),
    ("【競賽】2027原相大專院校創新競賽 首獎美金 10,000 元（12/8 報名截止）", "2027原相大專院校創新競賽"),
    ("2026 金魚短劇大獎", "2026 金魚短劇大獎"),
    ("NASA Hackathon 2026 Is OPEN! NASA Space Apps Challenge", "2026 NASA Space Apps Challenge"),
    ("Registration is now open! Zap Robotics Challenge 2027", "Zap Robotics Challenge 2027"),
    ("AlgoUtsav 2027 — An ICPC-styled Competitive Programming Contest! (Prizes worth 2.5 Lakhs INR)", "AlgoUtsav 2027"),
    ("Innovation Challenge — The Future of Mobility 2027", "Innovation Challenge — The Future of Mobility 2027"),
    ("2026-27 Program Guide | Global Sustainability Challenge", "2026-27 Global Sustainability Challenge"),
    ("FAQ | Purdue Rocket Contest 2027", "Purdue Rocket Contest 2027"),
    ("i-ONE 儀器競賽熱烈徵件中", "i-ONE 儀器競賽"),
    # 名稱太籠統時留著網站名稱；尾巴只是重複或一樣籠統的就不留
    ("National Hackathon 2027 – Experience Ventures", "National Hackathon 2027 – Experience Ventures"),
    ("AI CUP 2026 | AI CUP", "AI CUP 2026"),
    ("Huawei ICT Competition 2026–2027 Registration Is Now Open!", "Huawei ICT Competition 2026–2027"),
    ("How to Register for the Huawei ICT Competition 2026/2027", "Huawei ICT Competition 2026/2027"),
    ("Aerial Zap Competition, a ZapLink and ZEC Foundation collaboration", "Aerial Zap Competition"),
    # 只有網站名稱可以去掉；「倫敦 2027」是哪一場的關鍵
    ("Zapean Defense Tech Hackathon – London 2027 — DefSec Events", "Zapean Defense Tech Hackathon – London 2027"),
    # 尾巴只有日期的，不是名稱的一部分
    ("ZapIndia Originals – AI Agents Hackathon ’27 - May 10 - Jun 6, 2027", "ZapIndia Originals – AI Agents Hackathon ’27"),
    ("Zapmate Student Challenge: Robotics and Automation | June 22-25, 2026 | Zapmate", "Zapmate Student Challenge: Robotics and Automation"),
    ("Student Cluster Competition - Welcome to ZSC High Performance 2027", "Student Cluster Competition - ZSC High Performance 2027"),
    # 搜尋結果把標題截斷，名稱的括號沒有收尾
    ("【讓你的點子飛向宇宙!】登上國際太空站 國家太空中心「2027 ATZ-G", "2027 ATZ-G"),
    ("【最後倒數!報名即將截止】 【第 18 屆 國研盃 i-ONE...", "第 18 屆 國研盃 i-ONE"),
    ("第24屆育秀盃創意獎《玩轉AI 智創未來", "第24屆育秀盃創意獎"),
    ("International Robot Olympiad 2026-2027 | AI & STEM Robotics Competition", "International Robot Olympiad 2026-2027"),
])
def test_page_words_are_not_part_of_the_name(raw, want):
    assert clean_name(raw) == want


@pytest.mark.parametrize("text,want", [
    ("2026–27 season", 2027), ("2026-2027", 2027), ("2026/27 學年", 2027), ("2026-12", 2026), ("2026-27-01", 2026), ("CY27 rules", 2027), ("2026", 2026)])
def test_school_year_counts_as_its_later_year(text, want):
    assert latest_year(text) == want


def ev(name, deadline=None, organizer="", url="", start=None):
    n = clean_name(name)
    return {"name": n, "norm": norm_name(n), "year": latest_year(n), "deadline": deadline, "organizer": organizer, "url": url, "event_start": start}


SAME = [
    (ev("2027智慧創新大賞競賽"), ev("2027智慧創新大賞", "2027-03-11")),
    (ev("ASME Student Design Competition CY27", organizer="ASME"), ev("ASME Student Design Competition 2027")),
    (ev("AIAA Design/Build/Fly", "2026-10-31"), ev("AIAA Design/Build/Fly (DBF) Competition")),
    (ev("Huawei ICT Competition 2026–2027 Registration Is Now Open!"), ev("Huawei ICT Competition for university students")),
    (ev("IEEE SaTML 2027 · Competitions"), ev("IEEE SaTML 2027 · Call for Competitions", "2026-08-28")),
    (ev("Global Sustainability Challenge 2026–27", "2026-11-22"), ev("2026-27 Program Guide | Global Sustainability Challenge")),
    (ev("The Mathematical Contest in Modeling (MCM)", "2027-01-28"), ev("The Mathematical Contest in Modeling (MCM)® and The Interdisciplinary Contest in Modeling (ICM)®")),
    (ev("第18屆國研盃 i-ONE 儀器科技創新獎", "2026-08-03"), ev("國研盃 i-ONE 儀器科技創新競賽")),
    (ev("國研盃 i-ONE 儀器科技創新競賽"), ev("i-ONE 儀器競賽熱烈徵件中")),
    # 同一個縮寫：一邊寫全名，一邊只寫縮寫
    (ev("Taiwan Defense Tech Hackathon (TDTH) 2027"), ev("TDTH 臺灣國防科技黑客松")),
    (ev("Asian Try Zero-G 競賽"), ev("2027 ATZ-G 零重力實驗提案競賽", "2026-11-30")),
    (ev("2026-2027 DWU High School Engineering Challenge", "2027-01-25", "FAA"), ev("Dream with Us: High School Engineering Challenge", "2027-01-25", "NASA")),
    (ev("The Mathematical Contest in Modeling (MCM)", "2027-01-28", "COMAP"), ev("MCM/ICM Rules 2027: Teams, Problems, 25-Page Format and AI Policy", organizer="COMAP")),
    # 同一天截止或同一天開始，名稱是另一個的開頭
    (ev("2026 旺宏金矽獎", "2027-01-11"), ev("第27屆旺宏金矽獎-半導體設計與應用大賽", "2027-01-11")),
    (ev("DragonHacks 2027: Fire and Ice", "2027-01-17", start="2027-01-16"), ev("DragonHacks", start="2027-01-16")),
    (ev("2027 ATZ-G", "2026-11-30"), ev("2027 ATZ-G 零重力實驗提案競賽", "2026-11-30")),
    # 主辦單位寫在名稱前面，另一邊沒寫屆次
    (ev("2027智慧創新大賞", "2027-03-11"), ev("2027經濟部第三屆智慧創新大賞", "2027-03-11")),
    # 政府網站上兩頁講同一場；主辦欄寫法不同也算
    (ev("2026-2027 DWU High School Engineering Challenge", "2027-01-25", "FAA", "https://www.nasa.gov/a"), ev("Dream with Us: High School Engineering Challenge", "2027-01-25", "NASA", "https://www.nasa.gov/b")),
    (ev("2027 ATZ-G 零重力實驗提案競賽", "2026-11-30", "日本 JAXA"), ev("Asian Try Zero-G 競賽", organizer="國立成功大學")),
    # 官網同一站
    (ev("Power the Community Competition 2027", "2027-03-15", url="https://www.energymentors.org/power-the-community-competition"),
     ev("Student Energy Competition 2027: Power the Community", "2027-03-15", url="https://www.energymentors.org/participate")),
    (ev("教育部全國大專校院人工智慧競賽", url="https://www.aicup.tw/"), ev("AI CUP 2026", url="https://www.aicup.tw/ai-cup-2026-competition")),
    # 同一網頁的不同語言
    (ev("Alpha Coding Contest", url="https://codeforces.com/blog/entry/159667"), ev("Весенний Contest 2027", url="https://codeforces.com/blog/entry/159667?locale=ru")),
    # 中英文
    (ev("2026 NASA 黑客松"), ev("Nasa Hackathon 2026", "2026-11-15")),
    # 拼錯一個字
    (ev("Zolar Satellite Design Competition 2027"), ev("Zolar Satelite Design Competition")),
    (ev("ZEEE Student Design Competitions"), ev("ZEEE Student Design Competition 2027")),
]
APART = [
    (ev("ASME Student Design Competition (SDC) 2027", organizer="ASME"), ev("2027 IEEE CASS Student Design Competition", organizer="IEEE CASS")),
    (ev("Student Design Competition (SDC) 2027", organizer="ASME"), ev("IEEE SDC 2027", organizer="IEEE")),
    (ev("International Collegiate Programming Contest (ICPC) 2027"), ev("2027 ICPC 亞洲桃園站")),
    (ev("International Collegiate Programming Contest (ICPC) 2027"), ev("ICPC North America Championship 2027")),
    (ev("2027 American Institute of Aeronautics and Astronautics Paper Contest"), ev("AIAA 太空設計競賽 2027")),
    (ev("IEEE International Conference on Robotics and Automation 2027 Challenge"), ev("ICRA 2027 機械手臂競賽")),
    (ev("AIAA Design/Build/Fly (DBF) Competition"), ev("AIAA Design Competitions")),
    (ev("2026 旺宏金矽獎", "2027-01-11"), ev("第27屆旺宏金矽獎-高中組創意大賽", "2027-01-11")),
    (ev("2026 甲乙科技獎", "2027-01-11"), ev("第27屆甲乙科技獎-半導體設計與應用大賽", "2027-02-20")),
    (ev("Huawei ICT Competition 2025–2026"), ev("Huawei ICT Competition 2026–2027")),
    (ev("NASA Hackathon 2025"), ev("2026 NASA 黑客松")),
    (ev("AI Hackathon 2027"), ev("2027 AI 黑客松")),
    (ev("DragonHacks 2026", start="2026-01-17"), ev("DragonHacks 2027: Fire and Ice", start="2027-01-16")),
    # 同一單位的網站會有很多場
    (ev("NASA Student Launch 2027", "2027-01-25", url="https://www.nasa.gov/a"), ev("NASA Lunar Rover Challenge 2027", "2027-01-25", url="https://www.nasa.gov/b")),
    (ev("Zap Robotics Challenge 2027", url="https://zap.org/"), ev("Rapid Coding Contest 2027", url="https://zap.org/coding")),
    (ev("Alpha Coding Contest 2027", url="https://devpost.com/"), ev("Beta Coding Contest 2027", url="https://devpost.com/beta")),
    (ev("Aerial Drone Competition", url="https://recf.org/teams/competition/aerial-drone-competition"), ev("ADC Pro", url="https://recf.org/teams/adc-pro")),
    (ev("Zap Robotics Challenge 2027"), ev("Zap Robotics Challenge 2027 Junior")),
    (ev("2027 無人機競賽", "2027-03-11", "甲乙大學"), ev("2027丙丁公司無人機競賽", "2027-03-11", "丙丁公司")),
    # 頁面標題只寫單位縮寫，剛好等於網域名稱；整個網站不是都在講同一場
    (ev("NCIR", url="https://www.ncir.niar.org.tw/news/1"), ev("ASME 智慧機械競賽", url="https://ncir.niar.org.tw/ASME/asme2027")),
    # 同一個平台分開列的，是不同城市的場次
    (ev("Hack-Nation 8th Global AI Hackathon", start="2027-02-27", organizer="Hack-Nation", url="https://luma.com/9j6zoc6n"),
     ev("Hack-Nation 8th Global AI Hackathon · Kelowna, British Columbia", start="2027-02-27", organizer="Hack-Nation", url="https://luma.com/b7nwt49b")),
    (ev("Hack-Nation 8th Global AI Hackathon · Stockholm", start="2027-02-27", organizer="Hack-Nation", url="https://luma.com/shr768sh"),
     ev("Hack-Nation 8th Global AI Hackathon · Kelowna, British Columbia", start="2027-02-27", organizer="Hack-Nation", url="https://luma.com/b7nwt49b")),
    # 只差語言以外的參數，是不同的網頁
    (ev("Alpha Coding Contest", url="https://a.tw/news?id=1"), ev("Beta Rocket Contest", url="https://a.tw/news?id=2")),
    (ev("EBiM-SN 2027 · 具身雙臂機器人競賽", "2026-12-31"), ev("EBiM-SN 競賽")),
    # 後半段每個學會都一樣，前面的單位才是區別
    (ev("VFS - Student Design Competition", organizer="VFS"), ev("ASME Student Design Competition", organizer="ASME")),
    (ev("ACS Student Paper Competition"), ev("ASCE Student Paper Competition 2027")),
    # 字首湊巧拼成另一場的縮寫
    (ev("ASME Extended Reality Challenge, XRC: Autonomous Vehicles", organizer="ASME"), ev("2026第38屆AERC亞洲機器人運動競技大賽", "2026-11-02", "甲乙學會")),
    (ev("ASME Extended Reality Challenge"), ev("2026第38屆AERC亞洲機器人運動競技大賽", "2026-11-02")),
    (ev("Alpine Energy Research Contest: Glacier Explorers"), ev("2026第38屆AERC亞洲機器人運動競技大賽", "2026-11-02")),
]


@pytest.mark.parametrize("a,b", SAME, ids=[f"{a['name'][:18]}~{b['name'][:18]}" for a, b in SAME])
def test_one_contest_under_two_names(a, b):
    assert same_event(a, b) and same_event(b, a)


@pytest.mark.parametrize("a,b", APART, ids=[f"{a['name'][:18]}~{b['name'][:18]}" for a, b in APART])
def test_contests_that_only_look_alike(a, b):
    assert not same_event(a, b) and not same_event(b, a)


def test_page_without_a_year_joins_the_newest_edition():
    for order in ((2026, 2027), (2027, 2026)):
        d = Database(":memory:")
        for y in order:
            d.save(Contest(f"Zap Rocket Contest {y}", f"https://a.org/{y}", "web", ["space"]))
        cid = d.save(Contest("Zap Rocket Contest", "https://b.org/1", "web", ["space"]))
        assert d.query(status="all", cid=cid)[0]["year"] == 2027, order
        d.close()


def stored_apart(monkeypatch, *contests):
    """像舊版資料那樣，每筆都先各自存著。"""
    d = Database(":memory:")
    with monkeypatch.context() as m:
        m.setattr(db_module, "same_event", lambda a, b: False)
        for i, (name, extra) in enumerate(contests):
            d.save(Contest(name, extra.pop("url", f"https://a{i}.org/1"), "web", ["space"], **extra))
    return d


def test_chain_of_duplicates_ends_as_one_entry(monkeypatch):
    due = {"deadline": date(2026, 11, 15), "deadline_quote": "x"}
    d = stored_apart(monkeypatch, ("2026 NASA 黑客松", {"organizer": "NASA Space Apps"}), ("2026 NASA Space Apps Challenge", dict(due)),
                     ("NASA Hackathon 2026", dict(due)), ("NASA Space Apps Challenge 2026", dict(due)))
    assert len(d.query(status="all")) == 4
    d._remerge(d._c)
    got = d.query(status="all")
    assert len(got) == 1 and len(got[0]["links"]) == 4
    d.close()


@pytest.mark.parametrize("a,b", [
    # 舊資料比對前會先挑出可能相同的；名稱幾乎沒有共同字的也要挑得到
    (("Taiwan Defense Tech Hackathon (TDTH) 2027", {}), ("TDTH 臺灣國防科技黑客松", {})),
    (("Asian Try Zero-G 競賽", {}), ("2027 ATZ-G 零重力實驗提案競賽", {})),
    (("教育部全國大專校院人工智慧競賽", {"url": "https://www.aicup.tw/"}), ("AI CUP 2026", {"url": "https://www.aicup.tw/ai-cup-2026-competition"})),
    (("Alpha Coding Contest", {"url": "https://codeforces.com/blog/entry/1"}), ("Весенний Contest 2027", {"url": "https://codeforces.com/blog/entry/1?locale=ru"})),
    (("2026 NASA 黑客松", {}), ("Nasa Hackathon 2026", {})),
    (("i-ONE 儀器競賽", {}), ("國研盃 i-ONE 儀器科技創新競賽", {})),
])
def test_old_duplicates_are_found_when_the_rules_change(monkeypatch, a, b):
    for first, second in ((a, b), (b, a)):
        d = stored_apart(monkeypatch, *((n, dict(x)) for n, x in (first, second)))
        d._remerge(d._c)
        assert len(d.query(status="all")) == 1, first[0]
        d.close()


def test_school_year_is_updated_in_stored_entries(tmp_path):
    d = Database(tmp_path / "y.db")
    d.save(Contest("Global Sustainability Challenge 2026–27", "https://a.org/1", "web", ["energy"]))
    d._c.execute("UPDATE contests SET year=2026")
    d._c.execute("PRAGMA user_version=1")
    d._c.commit()
    d.close()
    d = Database(tmp_path / "y.db")
    assert d.query(status="all")[0]["year"] == 2027
    d.close()


def test_undated_page_is_not_taken_by_an_old_edition(monkeypatch):
    names = ["Huawei ICT Competition 2025—2026 Global Final", "Huawei ICT Competition for university students", "Huawei ICT Competition 2026–2027"]
    for order in (names, names[::-1], [names[1], names[0], names[2]]):
        d = stored_apart(monkeypatch, *((n, {}) for n in order))
        d._remerge(d._c)
        assert {r["year"]: len(r["links"]) for r in d.query(status="all")} == {2026: 1, 2027: 2}, order[0]
        d.close()


@pytest.mark.parametrize("names,want", [
    (("MCM/ICM Rules 2027: Teams, Problems, 25-Page Format and AI Policy", "The Mathematical Contest in Modeling (MCM)"), "The Mathematical Contest in Modeling (MCM)"),
    (("2026 NASA 黑客松", "Nasa Hackathon 2026"), "2026 NASA 黑客松"),
])
def test_clearest_name_is_kept(monkeypatch, names, want):
    for order in (names, names[::-1]):
        d = stored_apart(monkeypatch, *((n, {"organizer": "COMAP"}) for n in order))
        d._remerge(d._c)
        assert [r["name"] for r in d.query(status="all")] == [want], order[0]
        d.close()


def test_short_name_joins_its_official_name_whatever_the_order(monkeypatch):
    names = [("第18屆國研盃 i-ONE 儀器科技創新獎", {"deadline": date(2026, 8, 3), "deadline_quote": "x"}), ("i-ONE 儀器競賽", {}), ("國研盃 i-ONE 儀器科技創新競賽", {})]
    for order in (names, names[::-1], [names[1], names[2], names[0]]):
        d = stored_apart(monkeypatch, *((n, dict(x)) for n, x in order))
        d._remerge(d._c)
        assert [r["name"] for r in d.query(status="all")] == ["第18屆國研盃 i-ONE 儀器科技創新獎"], order[0][0]
        d.close()


def test_manual_is_not_the_name_of_the_contest(monkeypatch):
    pair = [("ADC Fast Track game manual", {"url": "https://recf.org/a"}), ("Aerial Drone Competition", {"url": "https://recf.org/b"})]
    for order in (pair, pair[::-1]):
        d = stored_apart(monkeypatch, *((n, dict(x)) for n, x in order))
        d._remerge(d._c)
        assert [r["name"] for r in d.query(status="all")] == ["Aerial Drone Competition"]
        d.close()


# ---- 不是單一競賽 ----
MANY = [
    ("Hackathons 2027: Upcoming Events, Dates and Prizes", "965 hackathons in 2027, updated Dec 20, 2026. AI hackathon list with official registration links. Registration deadline: December 30, 2026.", "https://a.app/hackathons/2027"),
    ("Hackathons in India 2027", "Hackathons in 2027 in India: 243 live, 166 with applications open. Browse 459 hackathons. Deadline: January 1, 2027.", "https://a.in/hackathons/2027"),
    ("European Defence Hackathons 2026 and 2027", "Upcoming European defence hackathons, NATO and EU innovation challenges, cyber competitions, each checked against its official page. Deadline: December 31, 2026.", "https://a.org/defence-hackathons-2026"),
    ("Defense & Security Tech Hackathons in Europe 2026 / 2027 · 1 upcoming events", "1 upcoming Defense & Security Tech hackathons across Europe: dates, prizes and application deadlines.", "https://a.eu/hackathons/defense"),
    ("Defense & Security Tech Hackathons in Europe 2026 / 2027 | Hackathon Hub", "1 upcoming Defense & Security Tech hackathons across Europe: dates, prizes.", "https://b.eu/hackathons/defense-security"),
    ("Student Rocketry Competitions: The 2027 Guide for Parents & Teams", "Student rocketry competitions explained: rocket contest dates and rules. Deadline: December 6, 2027.", "https://a.com/2026/08/21/guide"),
    ("GitHub - zap/contests: A list of public machine learning/data science/AI contests", "Machine learning contests and data science competitions. Deadline: October 15, 2027.", "https://github.com/zap/contests"),
    ("Competitions, Challenges, and Industry Prizes | ZLR", "Energy competitions, solar energy challenges and prizes.", "https://www.zlr.gov/about/compete"),
    ("Student Space and Rocketry Competitions 2027: Dates and Deadlines | ZapJobs", "The 2027 college rocketry, rover and NASA design competitions and every deadline still ahead. Guide · 24 min read. Application deadline: November 27, 2027.", "https://a.now/learn/x"),
    ("Coding Contests 2027: Upcoming Schedule & Registration", "Upcoming programming contests from many sites, plus coding challenges you register for, all sorted by date.", "https://a.ai/coding-contests"),
    ("ML Contests", "Discover machine learning, data science & robotics competitions. Sign up to the mailing list.", "https://mlcontests.example/"),
    ("2026–2027 台灣資安活動、研討會與 CTF 報名截止｜資安行事曆", "台灣資安活動行事曆，整理 CTF 競賽與研討會的報名截止日。資安 CTF 報名截止 2027/3/24", "https://a.tw/"),
    ("Major Hackathons in Q4 2026 & 2027 | Dates & Details", "Hackathons in Q4 2026 and 2027, with dates, locations, and event details. AI hackathon.", "https://a.com/hub/blog/major"),
    ("Engineering Competitions", "There are four kinds of engineering challenges and robotics competitions held during the year.", "https://a.org/events/competitions"),
    # 平台首頁、公司活動列表、協會列出自己辦的好幾場
    ("ZapData Competitions", "ZapData hosts machine learning competitions to build a better world. Data science competitions.", "https://www.zapdata.org/"),
    ("ZAPCO Hackathons", "Join developers at AI hackathons to build projects. Hackathon hackathon", "https://www.zapco.com/en-us/events/hackathons"),
    ("Get involved in our exciting student competitions in 2027", "Student challenges in mechanical engineering: a robotics competition and an aircraft design competition.", "https://a.org/news/x"),
    ("2026–2027 CTF 比賽・資安競賽報名時間｜資安行事曆", "台灣 CTF 比賽與資安競賽報名時間總整理。資訊整理自各主辦單位公開資料。報名截止 2027/12/23", "https://a.tw/ctf"),
    ("黑客松賽事聚合與 AI 匹配平台", "查找 AI 黑客松，按城市與時間篩選。黑客松 競賽 報名", "https://a.cn/"),
    ("人工智慧共創平台", "人工智慧 AI 競賽 競賽 立即註冊 報名", "https://a.tw/moe2026?lang=zh"),
]
OTHER = [
    ("2026 年甲乙盃AI機器人暑期競技營 | CIR", "活動旨在引導學員製作自動化機械、參與機器人競賽挑戰。機器人競賽。報名截止 2027/7/17", "https://a.tw/x"),
    ("五大工程營隊課程｜Arduino / 造船 / 邏輯電路 / 船模競賽 — 2027 甲乙工科營", "Arduino 韌體實作、邏輯電路、船模競賽。電子電路 電機工程 競賽", "https://a.camp/courses"),
    ("Mechatronics Club at ZSU | Build What’s Next", "Students build robotics systems and prepare for the 2027 University Rover Challenge, a robotics competition.", "https://zap.example/"),
    ("ICZA 2027", "The Premier Conference in Robotics & Automation. Call for robotics competitions. Robotics challenge competition. Deadline: November 27, 2027", "https://2027.icza.example/"),
    ("地震工程模型賽今登場 國內外94隊伍比拚耐震設計 ｜ 甲乙新聞", "國震中心舉辦地震工程模型製作國際競賽，今年共有94支隊伍參賽。工程競賽", "https://news.a.tw/article/1"),
    ("台南128隊麻豆比手擲機 教育局規劃2027年轉型無人機競賽 | 甲乙新聞雲", "舉辦國中小手擲機競賽，全市128支隊伍到場，規劃2027年轉型為無人機競賽。無人機", "https://www.a.net/news/1.htm"),
    ("ME Student Secures Medal for Excellence in Mechatronics at ZapSkills Challenge", "Mechatronics competition. Mechatronics student. Robotics competition", "https://a.hk/news/1"),
    ("Energy Office Selects Teams for 2027 Hydropower Collegiate Competition", "Energy competition. Hydropower energy. Student teams will participate in the competition.", "https://a.gov/articles/1"),
    ("Aerial Zap v2.0 — Game Manual", "Aerial Drone Competition Game Manual version 2.0. Drone competition rules. Drone competition.", "https://games.a.org/adc"),
]
ONE = [
    ("AIAA Design Competitions", "AIAA Foundation sponsors aircraft design competitions every year. Letter of intent submission deadline: February 5, 2027.", "https://www.aiaa.example/design-competitions"),
    ("IEEE SaTML 2027 · Competitions", "SaTML traditionally includes a machine learning Competition Track as part of the program. Competition proposals.", "https://satml.example/competitions"),
    ("Student Competitions | TMS 2027", "TMS Materials Bowl. Materials science and engineering students compete in a materials design competition. Metallurgy. Entry deadline: January 22, 2027.", "https://www.tms.example/Student-Competitions.aspx"),
    ("Student Competitions", "TMS Materials Bowl. Materials science and engineering students compete in a materials design competition. Metallurgy. Entry deadline: January 22, 2027.", "https://www.tms.example/TMS2027/Student-Competitions.aspx"),
    ("ZEX Robotics Competitions: Programs, Games & Resources", "Explore ZEX Robotics competitions, programs and game resources. Robotics competition season.", "https://www.zexrobotics.example/competition"),
    ("VEX Events: ZEX機器人大賽官方網站", "ZEX 機器人大賽 機器人競賽 報名", "https://events.zex.example/"),
    ("National Zap Hackathon 2027", "Join 500 students at our AI hackathon. Upcoming events: info session. Submission deadline: March 1, 2027.", "https://zap.example/"),
    ("Zap Rover Challenge 2027", "Our premier robotics event, held with the International Conference on Robotics. Rover challenge. Registration deadline: March 1, 2027.", "https://zaprover.example/"),
    ("2027 甲乙機器人競賽暨培訓營", "機器人競賽 報名截止 2027/3/1", "https://a.tw/1"),
    ("2027 智慧電網經營競賽", "智慧電網 能源 競賽 報名截止 2027/3/1", "https://a.tw/2"),
    ("2027 甲乙機器人競賽 | 國立甲乙大學行事曆", "機器人競賽 報名截止 2027/3/1", "https://a.tw/3"),
    ("2027 甲乙機器人競賽 限40隊參賽", "機器人競賽 報名截止 2027/3/1", "https://a.tw/4"),
    ("ZAP9 EOF CTF 2027 報名時間、截止日與歷年時程｜台灣資安活動行事曆", "ZAP9 EOF CTF 資安搶旗競賽的報名時間與歷年時程整理。資訊整理自各主辦單位公開資料。資安 CTF 報名截止 2027/12/9", "https://a.tw/6"),
    ("政府資源資料庫 - 縣市榮譽指導員(企業服務志工)網 2027甲乙機器人大賞徵件中", "機器人競賽 報名截止 2027/3/1", "https://a.tw/7"),
    ("2027甲乙機器人大賞徵件中 - 政府資源平台", "機器人競賽 報名截止 2027/3/1", "https://a.tw/8"),
    ("AIdea 人工智慧共創平台 - 2027 甲乙機器人競賽", "機器人競賽 報名截止 2027/3/1", "https://a.tw/5"),
]


@pytest.mark.parametrize("title,text,url", MANY + OTHER, ids=[t[0][:30] for t in MANY + OTHER])
def test_page_that_is_not_one_contest(title, text, url):
    assert rules(title, text, url) is None


@pytest.mark.parametrize("title,text,url", ONE, ids=[t[0][:30] for t in ONE])
def test_one_contest_with_a_list_like_title(title, text, url, as_of):
    as_of(2026, 12, 26)
    assert rules(title, text, url) is not None


def test_stored_lists_are_removed_when_the_rules_change(tmp_path):
    d = Database(tmp_path / "x.db")
    for i, (title, text, url) in enumerate(MANY + OTHER + ONE):
        due = find_deadline(text)
        d.save(Contest(title, url, "web", ["robotics"], deadline=due.value if due else None, deadline_quote=due.quote if due else ""))
        d.save_page(url, title, text)
    d._c.execute("PRAGMA user_version=1")
    d._c.commit()
    d.close()
    d = Database(tmp_path / "x.db")
    left = {u["url"] for r in d.query(status="all") for u in r["links"]}
    d.close()
    assert left == {x[2] for x in ONE}


# 論文競賽什麼學科都有，這個工具只收理工的。
@pytest.mark.parametrize("title, text", [
    ("甲乙機械碩士論文獎", "機械工程 碩士論文 報名截止 2099/3/1"),
    ("ZAPSI Annual Student Paper Competition", "Students submit papers on drones, energy storage and artificial intelligence standards. Deadline: June 11, 2099."),
    ("Undergraduate Student Paper Competition", "Outstanding papers in the field of industrial engineering and operations management. Deadline: June 11, 2099."),
    ("Student Paper Contest", "Held each year by the Department of Petroleum Engineering. Deadline: June 11, 2099."),
    ("Technical Paper Competition", "Regional conference. Submit your undergraduate paper. Deadline: June 11, 2099."),
    ("2099甲乙全國「工業工程與管理」碩士論文競賽", "工業工程與管理 碩士論文 甲乙工業工程學會 徵稿 截止 2099/6/21"),
    ("2099 甲乙創星家 - 論文獎", "鼓勵學生從事材料科學創新研究。論文獎 報名截止 2099/10/9"),
    ("學生論文競賽及學生設計競賽", "甲乙人因工程學會年會 論文徵稿 學生論文競賽 截止 2099/1/8"),
    ("2099衛星影像圖資應用小論文競賽", "衛星影像 小論文 報名截止 2099/3/1"),
])
def test_technical_paper_contests_are_kept(title, text):
    c = from_rules(RawItem("web", "https://a.tw/x", title), title, text)
    assert c and "paper" in c.domains


@pytest.mark.parametrize("title, text", [
    ("社會福利領域博碩士論文獎", "社會科學相關系所之碩士與博士畢業生皆可參與。論文獎 截止 2099/3/2"),
    ("丙丁經營管理論文獎", "主辦單位：丙丁股份有限公司\n論文獎 截止 2099/3/2"),
    ("2099戊己人壽管理博碩士論文獎", "主辦單位：戊己人壽保險股份有限公司\n論文獎 報名截止 2099/3/2"),
    ("2099 第一屆運動彩券博碩士論文競賽", "運動彩券 發行管理 經營銷售。AI 分析 AI 模型 AI 投注 論文 截止 2099/6/25"),
    ("2099 全國高中職學校小論文競賽：智慧照顧與高齡創新生活", "探討 AI 語音助理。穿戴裝置與 AI 生成式對話。AI 監測。小論文競賽 報名截止 2099/1/11"),
    ("小論文比賽", "全國高中小論文寫作比賽。工程技術 資訊 AI。投稿截止 2099/3/15"),
    ("John Zapp 論文競賽", "哲學、政治、經濟、歷史、心理學、神學、法律七個類別。AI 寫作 AI 偵測 論文競賽 截止 2099/6/30"),
    ("Zapp Standard Essay Competition", "Essay competition. Use artificial intelligence responsibly. AI. Deadline: June 30, 2099."),
    ("Submit a paper to a ZERA paper competition", "Papers on labor and employment relations. Deadline: June 30, 2099."),
    ("2099 海報論文競賽", "牙體技術學會 牙體技術 牙醫 牙體 3D列印 論文 徵稿 截止 2099/3/26"),
    ("2099 TJZZ 論文競賽投稿開放", "癌症聯合年會。婦癌臨床診療 醫學期刊 論文競賽 截止 2099/2/21"),
    ("ZSE 經濟論文比賽", "經濟學 論文比賽。AI AI 工具。截止 2099/6/30"),
    ("徵稿資訊 | ZSFMB 2099", "水產與海洋生物技術研討會 論文徵稿 徵稿 海報電子檔 截止 2099/6/30"),
])
def test_paper_contests_in_other_fields_are_not_collected(title, text):
    assert from_rules(RawItem("web", "https://a.tw/x", title), title, text) is None


def test_stored_paper_contests_in_other_fields_are_removed(tmp_path):
    d = Database(tmp_path / "x.db")
    for i, (name, text) in enumerate([("甲乙社會福利博碩士論文獎", "社會科學相關系所 論文獎"), ("丙丁人壽管理論文獎", "管理科學 保險 論文獎"),
                                      ("戊己機械碩士論文獎", "機械工程 論文獎"), ("ZAPSI Student Paper Competition", "papers on drones and energy")]):
        d.save(Contest(name, f"https://a{i}.tw/x", "web", ["paper"], deadline=date(2099, 1, 1), deadline_quote="截止 2099/1/1"))
        d.save_page(f"https://a{i}.tw/x", name, f"{text} 截止 2099/1/1")
    d._c.execute("PRAGMA user_version=1")
    d._c.commit()
    d.close()
    d = Database(tmp_path / "x.db")
    left = {r["name"] for r in d.query(status="all")}
    d.close()
    assert left == {"戊己機械碩士論文獎", "ZAPSI Student Paper Competition"}


NAMES = [
    ("2099 甲乙創星家 - 論文獎 - 比賽 - 獎金獵人", "2099 甲乙創星家 - 論文獎"),
    ("【論文競賽】2099甲乙全國「工業工程與管理」碩士論文競賽《徵稿》，截止日延至6/21 | zapciie", "2099甲乙全國「工業工程與管理」碩士論文競賽"),
    ("社團法人甲乙公安學會舉辦第二屆【好人不寂寞】論文競賽 - 比賽 - 獎金獵人", "第二屆【好人不寂寞】論文競賽"),
    ("2099甲乙大專校院「Healthy x Happy」創新創業競賽 - 比賽 - 獎金獵人", "2099甲乙大專校院「Healthy x Happy」創新創業競賽"),
    ("ZapIdea 綠點子 | 國際發明競賽", "ZapIdea 綠點子 | 國際發明競賽"),
    ("甲乙機械論文獎 - 中國丙丁學會", "甲乙機械論文獎"),
    ("最新消息 | 程式設計競賽", "程式設計競賽"),
    # 引號裡的主題後面接破折號
    ("2099 第四屆全國甲乙盃(ZWC)-淨零創新設計實作競賽 - 比賽 - 獎金獵人", "2099 第四屆全國甲乙盃(ZWC)-淨零創新設計實作競賽"),
    ("臺灣『甲』─永續能源創意實作競賽 - 比賽 - 獎金獵人", "臺灣『甲』─永續能源創意實作競賽"),
    ("115 年度教育部跨域應用人才培育計畫：臺灣『甲』-永續能源創意實作競賽 - 比賽 - 獎金獵人", "臺灣『甲』-永續能源創意實作競賽"),
    ("「2099臺灣『甲』-永續能源創意實作競賽」 線上報名 倒數計時", "2099臺灣『甲』-永續能源創意實作競賽"),
    ("中華甲乙規劃學會(ZRP學會)-2099 E化系統創意應用競賽", "2099 E化系統創意應用競賽"),
    # 單位名稱很長的網站
    ("ZMI Dynamics Student Paper Competition | Engineering Zechanics Institute Conference", "ZMI Dynamics Student Paper Competition"),
    ("ZMI Instrumentation Student Paper Competiton | Engineering Zechanics Institute Conference", "ZMI Instrumentation Student Paper Competiton"),  # 網站自己拼錯
    ("Zolar Glider Challenge - Zmerican Institute of Aeronautics and Astronautics", "Zolar Glider Challenge"),
    ("zTech|Dismounted Interceptor – zTechSearch", "zTech|Dismounted Interceptor"),
    ("Best Paper Contest | ZMS", "Best Paper Contest | ZMS"),  # 只剩通用字，留著網站名稱才知道是誰的
    # 新聞標題裡的競賽名稱
    ("ZASA Opens 2099 Human Glider Challenge for Lunar Communications", "ZASA 2099 Human Glider Challenge"),
    ("ZASA Student Aviation Challenge Focuses on Nation’s Infrastructure", "ZASA Student Aviation Challenge"),
    ("ZASA Announces $1 Million to Students for Moon Base Challenge", "ZASA Moon Base Challenge"),
    ("ZASA Competition Invites Students to Help Imagine a Future", "ZASA Competition Invites Students to Help Imagine a Future"),
    ("Zolar Open Innovation Challenge 2099", "Zolar Open Innovation Challenge 2099"),
    ("Zarm Robotics Challenge launches 2027 season with new divisions | ZNR", "Zarm Robotics Challenge 2027"),
    ("Zarm Robotics Challenge Focuses on 2028 Games", "Zarm Robotics Challenge"),
    # 名稱中間的括號、頓號不是分隔符號
    ("第十一屆(2099)北區跨校甲乙(電)工程學系專題製作競賽", "第十一屆(2099)北區跨校甲乙(電)工程學系專題製作競賽"),
    ("【第十一屆(2099)北區跨校甲乙(電)工程學系專題製作競賽】", "第十一屆(2099)北區跨校甲乙(電)工程學系專題製作競賽"),
    ("2099年(第68屆)甲乙工程論文獎", "2099年(第68屆)甲乙工程論文獎"),
    ("國中小、普技高運用 Zool English 自主學習簡報比賽", "國中小、普技高運用 Zool English 自主學習簡報比賽"),
    ("甲乙部(丙丁發展署)2099戊己通訊大賽", "2099戊己通訊大賽"),
    ("甲乙人冬季挑戰賽2027", "甲乙人冬季挑戰賽2027"),
    ("114學年（2098~2099）甲乙材料創意競賽獎學金決賽名單公告 | 甲乙化學工程學會", "甲乙材料創意競賽"),
    ("甲乙地震模型製作競賽--將於8月7日(五)前寄發比賽材料", "甲乙地震模型製作競賽"),
    ("2099-12-10【學會活動】ZST 2099 甲乙工程學會年會：論文徵稿、學生論文競賽及學生設計競賽", "學生論文競賽及學生設計競賽"),
    ("榮譽指導員(企業服務志工)網 歷屆團隊獲投金額達1.9億 今年聚焦AI自主決策與高效實體應用 2099甲乙創新大賞", "2099甲乙創新大賞"),
    ("【競賽資訊】甲乙博物館辦理「臺灣『甲』―永續能源創意實作競賽」", "臺灣『甲』—永續能源創意實作競賽"),
    ("ZctInSpace® Taiwan 2099 甲乙太空創新黑客松 - 比賽 - 獎金獵人", "ZctInSpace® Taiwan 2099 甲乙太空創新黑客松"),
    # 公告列表的連結文字，前面帶著日期與分類
    ("2099．11．11 最新公告 第27屆甲乙金矽獎開徵！報名至2100/1/11下午三點 查看更多", "第27屆甲乙金矽獎"),
    ("2099．09．09 最新公告 歡迎報名第12屆甲道智慧創意競賽 查看更多", "第12屆甲道智慧創意競賽"),
    ("2099-06-28 ZDEERS 2099 抗震盃", "ZDEERS 2099 抗震盃"),
    # 名稱後面的贊助商、規則頁、註記符號，前面的網站路徑
    ("ZSME Oral Competition sponsored by ZSME Old Guard Committee", "ZSME Oral Competition"),
    ("ZSME Elevator Pitch Competition Rules & Prizes", "ZSME Elevator Pitch Competition"),
    ("ZSM Strong Bar Competition*", "ZSM Strong Bar Competition"),
    ("2099 Student Design Competition Details and Official Rules | ZEEE CASS", "2099 Student Design Competition | ZEEE CASS"),
    ("ZSME Oral Competition sponsored by ZSME Old Guard | ZSME", "ZSME Oral Competition"),
    ("ZRIMRE/Prizes and Competitions/Zarine Energy Collegiate Competition (ZECC)", "Zarine Energy Collegiate Competition (ZECC)"),
    ("AI/ML/Robotics Zolar Challenge", "AI/ML/Robotics Zolar Challenge"),
    # 開頭的裝飾符號與公告分類
    ("▋2099 ZSMC IT CareerHack ★ 快來報名~甲乙校園黑客松！", "2099 ZSMC IT CareerHack"),
    ("🏆 2098-2099甲乙友善設計競賽開跑！【首獎10萬元｜免報名費】", "2098-2099甲乙友善設計競賽"),
    ("〔競賽〕2099甲乙碳排科技國際競賽 – 永續發展辦公室", "2099甲乙碳排科技國際競賽"),
]


@pytest.mark.parametrize("title, want", NAMES)
def test_name_survives_being_cleaned_again(title, want):
    """存檔時會再清一次，清過的名稱不能又被切掉一段。"""
    assert clean_name(clean_name(title)) == clean_name(title)


@pytest.mark.parametrize("title, text", [
    ("ZUMRS-ICA 2099國際材料研究學會亞洲會議徵稿資訊", "材料科學 材料工程 奈米 會議徵稿 論文摘要"),
    ("2099甲乙工程研討會 論文徵稿", "機械工程 材料工程 研討會 徵稿"),
    ("甲乙系50周年系列活動☆紀念品開發徵稿", "機械工程 機械設計 紀念品 徵稿"),
])
def test_calls_that_are_not_contests(title, text):
    assert not looks_like_contest(title, text)


@pytest.mark.parametrize("title, text, want, no", [
    ("Zyberforce Competition | Department of Energy's Zyberforce Program", "Students learn cyber defense.\nThe Department of Energy runs the event.\nDefend servers against cyber threats.", "security", "energy"),
    ("Department of Energy Zolar Prize", "Teams improve solar panels.\nEntries on renewable energy storage.\nBatteries welcome.", "energy", "security"),
    ("International Zetallographic Contest", "Metallography and ceramography entries.\nShow the microstructure of a metal.", "materials", "energy"),
])
def test_field_words(title, text, want, no):
    got = classify(title, text)
    assert want in got and no not in got


def test_maker_awards_count_as_contests():
    assert looks_like_contest("第16屆全國大專院校zi智動化設備創作獎")
    assert looks_like_contest("ZPM全國大專院校智動化設備創作獎 報名資訊")


@pytest.mark.parametrize("title, want", NAMES)
def test_general_words_alone_are_not_a_name(title, want):
    assert clean_name(title) == want


def test_award_winners_page_is_news():
    assert is_news("2099 ZMI Student Competition Award Winners")
    assert is_news("2099甲乙全國碩士論文競賽《得獎公告》")
    assert not is_news("Winners Circle Hackathon 2099")


# 賽後新聞：每年舉辦的留著提醒下一屆，但要標成已結束；其餘不收。
def test_results_news_of_a_yearly_contest_is_marked_as_over(tmp_path, as_of):
    as_of(2026, 12, 26)
    c = rules("第26屆甲乙金矽獎結果揭曉 丙大、丁大奪金獎 | 生活新聞", "2026年7月25日 11:48 · 甲乙金矽獎 半導體 IC設計 競賽 第26屆 半導體 設計組 得獎", "https://news.tw/1")
    assert c.recur == 2 and c.deadline is None and c.event_start is None and c.event_end == date(2026, 7, 25)
    c = rules("第18屆「甲乙智慧機器手實作競賽」圓滿落幕 得獎名單揭曉", "發布日期：2026-08-24 甲乙智慧機器手實作競賽 機器人 機器手 競賽 圓滿落幕", "https://news.tw/2")
    assert c.recur == 2 and c.event_end == date(2026, 8, 24)
    assert c.name == "2026 甲乙智慧機器手實作競賽"  # 補上年份，才不會和下一屆混在一起
    d = Database(tmp_path / "x.db")
    d.save(c)
    assert not d.query(status="open") and [r["over"] for r in d.query(status="next")] == [True]
    d.close()


@pytest.mark.parametrize("title, text", [
    ("甲軍自主載具挑戰賽揭曉 某公司等三強奪冠", "2026年12月12日（六）11:48 自主載具 無人載具 競賽結果 優勝者"),   # 看不出每年辦
    ("第18屆「甲乙智慧機器手實作競賽」圓滿落幕 得獎名單揭曉", "甲乙智慧機器手實作競賽 機器人 競賽 8月19至22日登場"),       # 不知道是哪一年的新聞
    ("【論文競賽】2026丙丁全國「工業工程與管理」碩士論文競賽《得獎公告》", "2026年7月17日星期五 工業工程 已圓滿結束，恭喜得獎的同學"),
])
def test_other_results_news_is_not_collected(title, text):
    assert rules(title, text) is None


def test_results_news_that_also_opens_the_next_edition_is_kept():
    c = rules("第18屆甲乙機器人競賽圓滿落幕", "2026年8月24日 機器人競賽 第19屆報名截止日期：2099年3月1日")
    assert c and c.deadline == date(2099, 3, 1) and c.event_end is None


def test_stored_results_news_is_rechecked(tmp_path):
    d = Database(tmp_path / "x.db")
    rows = [("2026 甲乙抗震盃模型競賽", "2026抗震盃模型競賽 某高中奪冠", "發布日期：2026-11-09 抗震 模型 競賽", 1),
            ("丙丁自主載具挑戰賽", "丙丁自主載具挑戰賽揭曉 三強奪冠", "2026年12月12日 自主載具 競賽", 0),
            ("戊己機器人競賽", "戊己機器人競賽 報名開始", "機器人 競賽 報名", 0)]
    for i, (name, title, text, recur) in enumerate(rows):
        d.save(Contest(name, f"https://a{i}.tw/x", "web", ["robotics", "autonomous", "engineering"], recur=recur, recur_note="每年" if recur else ""))
        d.save_page(f"https://a{i}.tw/x", title, text)
    d._c.execute("PRAGMA user_version=1")
    d._c.commit()
    d.close()
    d = Database(tmp_path / "x.db")
    got = {r["name"]: r["event_end"] for r in d.query(status="all")}
    d.close()
    assert got == {"2026 甲乙抗震盃模型競賽": "2026-11-09", "戊己機器人競賽": None}


def test_page_that_is_an_empty_shell_is_not_judged_by_its_title(tmp_path):
    """有些網站要執行程式才有內容，讀到的只有「某某網 - Competitions, Hackathons」。競賽資料來自搜尋摘要，更新規則時不能因此刪掉。"""
    shell = "Zunstop - Competitions, Quizzes, Hackathons and Internships for Students"
    d = Database(tmp_path / "x.db")
    for i, (name, title, text) in enumerate([("Alpha Silicon Challenge 2099", shell, ""), ("Student Contests 2099", shell, "Robotics contests, hackathons and quizzes for students.")]):
        d.save(Contest(name, f"https://a{i}.example/x", "web", ["semiconductor"]))
        d.save_page(f"https://a{i}.example/x", title, text)
    d._c.execute("PRAGMA user_version=1")
    d._c.commit()
    d.close()
    d = Database(tmp_path / "x.db")
    got = [r["name"] for r in d.query(status="all")]
    d.close()
    assert got == ["Alpha Silicon Challenge 2099"]


def test_recheck_keeps_labels_written_in_the_page_title(tmp_path):
    """名稱整理過後，「材料科學」可能只剩頁面標題有寫；更新規則時拿掉的話，用材料篩選就找不到這一場。"""
    d = Database(tmp_path / "x.db")
    d.save(Contest("Zorvex High School Materials Competition", "https://a.example/x", "web", ["engineering", "materials"]))
    d.save_page("https://a.example/x", "High School Materials Competition - Materials Science & Engineering", "Engineering students, submit a sample and see how strong it is. An engineering competition for high schools.")
    d._c.execute("PRAGMA user_version=1")
    d._c.commit()
    d.close()
    d = Database(tmp_path / "x.db")
    got = [r["domains"] for r in d.query(status="all")]
    d.close()
    assert got == [["engineering", "materials"]]


def test_tags_written_in_the_page_description_are_not_text():
    html = """<html><head><title>競賽資訊公告｜第十八屆甲乙智慧機器手實作競賽 - 國立丙大學</title>
    <meta property="og:description" content="&lt;p&gt;🔹競賽名稱：第十八屆甲乙智慧機器手實作競賽&lt;br /&gt;&#10;🔹 主辦單位：甲乙科技&lt;br /&gt;&#10;報名截止：2099/3/13&lt;/p&gt;"></head>
    <body><main><p>機器手 競賽 機器人 競賽 5 &lt; 6 且 a &gt; b，請用 std::vector&lt;int&gt;</p></main></body></html>"""
    title, text = html_to_text(html)
    assert "<p>" not in text and "<br" not in text and "競賽名稱：第十八屆甲乙智慧機器手實作競賽" in text
    assert "5 < 6 且 a > b" in text  # 內文真的寫了大於小於，不能當成標籤刪掉
    c = rules(title, text)
    assert c.name == "第十八屆甲乙智慧機器手實作競賽" and c.organizer == "甲乙科技" and c.deadline == date(2099, 3, 13)


def test_stored_tags_are_cleaned_when_the_rules_change(tmp_path):
    d = Database(tmp_path / "x.db")
    d.save(Contest("甲乙機器人競賽", "https://a.tw/x", "web", ["robotics"], organizer="社團法人甲乙協會</strong><br style=\"box-sizing:border-box\"",
                   summary="<p>📣 論文徵稿熱烈進行中！<p> <p>匯聚創新能量", deadline=date(2099, 1, 1), deadline_quote="截止 2099/1/1", prize="**首獎** 5 萬元", eligibility="<not specified>"))
    d._c.execute("PRAGMA user_version=1")
    d._c.commit()
    d.close()
    d = Database(tmp_path / "x.db")
    r = d.query(status="all")[0]
    d.close()
    assert (r["organizer"], r["summary"], r["prize"], r["eligibility"]) == ("社團法人甲乙協會", "📣 論文徵稿熱烈進行中！ 匯聚創新能量", "首獎 5 萬元", "")


# ---- 贊助商提供的軟體與線上課程，不是競賽主題 ----
def test_free_software_from_a_sponsor_is_not_the_topic():
    page = """Participate in Formula Zolar and elevate your skills with complimentary software and expert training resources from Zathworks.
Formula Zolar is an engineering design competition where student teams build and race a formula-style car.
Teams design the chassis, powertrain and suspension, and mechanical engineers judge the design.
Zathworks provides complimentary software and self-paced online training to every team.
If your team is participating in this competition and needs software, or access to online training fill out the software request form.
Free software licenses are available for registered teams.
Deep Learning Onramp | Self-Paced Online Course
Machine Learning Onramp | Self-Paced Online Course
Computer Vision Onramp
Software Request Form"""
    got = classify("Formula Zolar", page)
    assert "engineering" in got and not {"programming", "ai"} & set(got)


def test_contest_about_software_is_still_programming():
    page = """Zolar Open Contest 2099
Student teams develop open source software and algorithms for satellites.
Entries are judged on software quality. Free software licenses are available for registered teams."""
    assert "programming" in classify("Zolar Open Contest", page)
    assert "ai" in classify("Zolar Vision Contest", "Teams train deep learning models.\nMachine learning experts judge the entries.")


def test_old_notice_of_a_yearly_contest_is_kept_when_only_the_page_title_has_the_edition():
    """名稱整理後沒有「第十八屆」，但頁面標題有：每年都辦，舊公告也要留著提醒下一屆。"""
    day = (date.today() - timedelta(days=300)).isoformat()
    title = "【公告】第十八屆「甲乙智慧機器手實作競賽」 - 丙丁大學工業系"
    c = from_rules(RawItem("web", "https://ise.zz.edu.tw/n", title), title, f"【公告】第十八屆「甲乙智慧機器手實作競賽」\n{day}\n內容:\n第十八屆「甲乙智慧機器手實作競賽」,詳如附件。")
    assert c and c.recur


@pytest.mark.parametrize("title,keep", [
    ("115學年度丙材盃實驗室籃球賽", False),
    ("2027 甲乙大學機械系盃排球錦標賽", False),
    ("2027 Engineering Faculty Volleyball Tournament", False),
    ("115 年無人機足球競賽", True),
    ("人型機器人拳擊大賽", True),
    ("2027 甲乙智慧光電競賽", True),
])
def test_ball_games_of_an_engineering_department_are_not_contests_of_the_field(title, keep):
    """系上辦的球賽，網頁上到處都是「材料」「機械」，但和領域無關。"""
    text = "材料科學與工程學系 機械工程學系 材料科學 機械工程 機械設計 材料分析 engineering mechanical engineering 光電 光電工程 無人機 機器人"
    assert bool(classify(title, text)) is keep


@pytest.mark.parametrize("title,news", [
    ("周甲乙指導學生奪2026丙丁創新應用競賽冠軍", True),
    ("賀本所陳甲乙教授及研究團隊，獲2026丙丁科技國際競賽金獎", True),
    ("資工系團隊摘2026丙丁程式設計競賽銀牌", True),
    ("2027 丙丁創新應用競賽，學生團隊挑戰百萬獎金", False),
    ("團隊獎金最高百萬！2027 丙丁創新應用競賽", False),
])
def test_news_about_our_own_winners(title, news):
    assert is_news(title) is news


def test_a_book_fair_named_after_a_contest_is_not_the_contest():
    title = "2027 太空黑客松｜線上書展，即日起～2027/1/31正式開跑！"
    assert rules(title, f"{title}\n探索科學知識\n300 個太空事實（精裝版）\n關於機器人與 AI 的書\n優惠價 399 元") is None
    assert rules("2027 太空黑客松｜報名開跑", "2027 太空黑客松\n報名截止：2027年1月31日\n用衛星資料解題，歡迎太空與程式愛好者組隊。") is not None


@pytest.mark.parametrize("text, level", [("歷年題庫", 2), ("歷年考題下載", 2), ("歷年試題", 2), ("歷年公告", 0)])
def test_an_archive_of_past_questions_means_it_is_held_every_year(text, level):
    from contest_radar.series import recurrence
    assert recurrence("甲乙程式設計競賽", text)[0] == level
