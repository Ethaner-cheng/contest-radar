"""每日更新曾經收進來、但不是競賽公告的頁面，以及很像卻該留下的。名稱皆為虛構。"""
from datetime import date, timedelta

import pytest

from contest_radar.db import Database
from contest_radar.domains import classify
from contest_radar.models import Contest, RawItem
from contest_radar.pipeline import from_rules

SOON = date.today() + timedelta(days=60)
OPEN = f"Programming contest for students. Coding competition with software and algorithms. Registration deadline: {SOON:%B %d, %Y}."


def read(title, text=OPEN, url="https://site.example/page", listed="", **k):
    return from_rules(RawItem("web", url, listed or title, **k), title, text)


@pytest.mark.parametrize("title", [
    "Standings - 2098-2099 ZRPC Regional (Unrated, Online Mirror) - Codezorb", "Standings", "Leaderboard | Zorb Coding Contest", "Scoreboard: ZorbCTF 2099", "排行榜｜天馬程式競賽",
    "CTF Calendar 2099: Upcoming CTF Competitions | ZorbSec", "Hackathon Calendar", "2099 Robotics Competition Calendar - Zorb Lab",
    "Java training Re-Exam", "Zorb Programming Final Exam 2099", "資料結構期末考", "hacks test", "Test Hackathon", "test"])
def test_page_that_is_not_an_announcement(title):
    assert read(title) is None


@pytest.mark.parametrize("title", [
    "Zorb Calendar Design App Coding Contest 2099", "Calendar-Based Scheduling Hackathon 2099", "World Rankings Cup Coding Contest 2099", "Zorb Exam Prep Hackathon 2099", "Software Testing Contest 2099",
    "Zorb Test Automation Hackathon 2099", "天馬盃程式設計大賽（含排名獎）"])
def test_contest_about_similar_things_stays(title):
    assert read(title)


CARDS = ("Explore zorb design competitions, contests and awards for developers. Discover opportunities for original games.\n"
         f"ZORB DESIGN DIGITAL Orbit XR Hackathon 2099. Programming and software. Deadline: {SOON:%B %d, %Y}\nREAD MORE\nFlap Coding Challenge\nREAD MORE")


def test_numbered_page_of_a_category_is_a_list():
    assert read("Zorb Design Competitions | InfoZorb", CARDS, "https://info.example/zorb-design-competitions/1") is None
    assert read("Zorb Design Competitions | InfoZorb", CARDS, "https://info.example/zorb-design-competitions/page/3/") is None
    assert read("Zorb Coding Competitions 2099", OPEN, "https://info.example/competitions/12")  # 編號是這一場的，不是第幾頁


# ---- 只有「競賽官網」「最新消息」這種名稱 ----
def test_link_text_like_official_site_is_not_the_name():
    text = f"天馬大學主辦，徵求程式與軟體作品，比賽歡迎報名。演算法不限。報名截止：{SOON:%Y年%m月%d日}"
    got = read("捕捉天馬！「天馬大橋程式創作徵賽」｜活動通", text, listed="競賽官網", via="https://list.example/")
    assert got and "天馬大橋程式創作徵賽" in got.name and "官網" not in got.name


def test_page_without_a_name_or_a_date_is_left_out():
    news = "恭賀！王老師實驗室獲第23屆天馬機械碩士論文獎【銅質獎】"
    text = f"天馬大學機械工程學系\n首頁 / 最新消息 / {news}\n主旨：{news}\n機械系全體師生"
    assert read("最新消息 天馬大學機械工程學系", text) is None
    dated = f"天馬大學機械工程學系\n最新消息\n機械設計 機械 比賽 競賽，歡迎報名\n報名截止：{SOON:%Y年%m月%d日}"
    assert read("最新消息 天馬大學機械工程學系", dated).deadline == SOON  # 至少看得出什麼時候截止


# ---- 藝術比賽的規則提到 AI ----
@pytest.mark.parametrize("title, text", [
    ("Through Zorb Lenses 2099 – Moving Worlds - International Competition", "The Zorb Foundation invites photographers from the Global South to explore movement through a photo essay.\n"
     "AI-assisted conventional editing is permitted with disclosure.\nAI-generated or substantially manipulated images are ineligible.\nCompetition entries close soon."),
    ("ZLP Award 2099 – LIMITLESS - International Competition", "The Zorb Festival invites photographers and visual artists worldwide to explore boundaries through traditional photography or AI-assisted image creation.\n"
     "➜ AI-generated or AI-transformed imagery, exploring emerging creative methods.\nDeclare any AI use, including technical assistance.\nAI entries must detail the tool and production method."),
    ("Premio Zorba 2099 – AI vs HUMAN - International Competition", "The City of Zorb invites young comic artists to explore the relationship between artificial intelligence and human creativity through illustrated stories.\n"
     "Create an original three-page comic; AI-generated work is not accepted."),
    ("Zorb Poster Prize 2099 - International Competition", "Submit a poster.\nAI-generated artwork is not permitted.\nUse of AI tools must be disclosed in your submission.\nAny AI usage without disclosure leads to removal."),
])
def test_art_contest_with_ai_rules_is_not_an_ai_contest(title, text):
    assert classify(title, text) == []


@pytest.mark.parametrize("title, text, field", [
    ("Orbit XR Hackathon 2099", "Zorb Agency invites developers, designers and visual artists to build software for astronauts. Satellites and rockets.", "hackathon"),
    ("Zorb Studio App Challenge 2099", "Create an AI tool for photographers. Train machine learning models. AI models are judged on accuracy.", "ai"),
    ("Zorb Health Challenge 2099", "The challenge asks for the use of AI in healthcare. Build AI models for hospitals. AI is changing medicine.", "ai"),
    ("Zorb Robotics Competition 2099", "Open to artists and engineers. Build robots.", "robotics"),
    ("Zorb Photonics Design Challenge 2099", "Design a photonic integrated circuit. Chip design for a semiconductor foundry.", "semiconductor"),
    ("2099 Photovoltaic System Design Competition", "Design a solar power system with energy storage.", "energy"),
    ("Zorb Photogrammetry Drone Challenge 2099", "Drone mapping for UAV teams.", "drones"),
])
def test_technical_contest_near_the_arts_stays(title, text, field):
    assert field in classify(title, text)


@pytest.mark.parametrize("title", ["Zorb Photo Contest 2099", "Student Photography Award 2099", "Zorb Photographer of the Year", "Zorb Photos Challenge"])
def test_photo_contest_is_still_left_out(title):
    assert classify(title, "Drone photos. Drones and AI. UAV pictures.") == []


# ---- 已經收進清單的，更新規則後要清掉 ----
def test_recheck_removes_them_from_the_saved_list(tmp_path):
    d = Database(tmp_path / "x.db")
    for i, (name, title, source, text) in enumerate([
        ("Standings", "Standings - Zorb Round 7 - Codezorb", "web", OPEN), ("hacks test", "hacks test", "devpost", OPEN), ("競賽官網", "淡江天馬橋攝影徵賽｜活動通", "web", "航空 航空 競賽 比賽"),
        ("天馬盃程式設計競賽", "天馬盃程式設計競賽", "web", OPEN)]):
        d.save(Contest(name, f"https://s{i}.example/x", source, ["programming"]))
        d.save_page(f"https://s{i}.example/x", title, text)
    d._c.execute("PRAGMA user_version=1")
    d._c.commit()
    d.close()
    d = Database(tmp_path / "x.db")
    got = [r["name"] for r in d.query(status="all")]
    d.close()
    assert got == ["天馬盃程式設計競賽"]
