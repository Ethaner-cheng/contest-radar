"""網頁標題只寫「最新消息」「競賽辦法」或系名時，從內文找出是哪一場競賽。"""
from datetime import date

import pytest

from contest_radar.models import RawItem
from contest_radar.pipeline import from_rules
from tests.test_layouts import state  # noqa: F401

N = "2027甲乙盃機械設計競賽"
BODY = "主辦單位：甲乙協會\n邀請全國大專校院學生組隊參加。\n報名截止日期：2027年1月31日"
DEPT = "丙丁大學機械工程學系"


@pytest.fixture(autouse=True)
def winter(as_of):
    as_of(2026, 12, 28)


def read(title, text, url="https://me.zorv.edu.tw/p/406-1.php"):
    return from_rules(RawItem("web", url, title), title, text)


@pytest.mark.parametrize("title", ["最新消息", "競賽資訊", "競賽辦法", "活動報名", "重要時程"])
@pytest.mark.parametrize("menu", ["歷屆競賽成果", "競賽場地介紹", "競賽評分標準", "歷屆比賽照片", "競賽項目說明", "專題製作競賽", "2026競賽成果"])
def test_menu_item_above_the_page_title_is_not_the_name(title, menu):
    """選單上「最新消息」的上一行只是另一個選單項目；頁首和內文寫的才是名稱。"""
    c = read(title, f"{N}\n首頁\n{menu}\n{title}\n聯絡我們\n{title}\n{N}\n{BODY}", "https://jy.example.org/news")
    assert c and (c.name, c.deadline) == (N, date(2027, 1, 31))


@pytest.mark.parametrize("title", ["News", "Announcements", "Rules", "Schedule"])
@pytest.mark.parametrize("menu", ["Past Competitions", "About the Competition", "Challenge Tracks", "Contest Details"])
def test_english_menu_item_is_not_the_name(title, menu):
    name = "Zorvex Robotics Challenge 2027"
    c = read(title, f"{name}\nHome\n{menu}\n{title}\nContact\n{name}\nZorvex Robotics Challenge invites university students to build robots.\nRegistration deadline: January 31, 2027", "https://zorvex.example/x")
    assert c and (c.name, c.deadline) == (name, date(2027, 1, 31))


@pytest.mark.parametrize("title", ["最新消息", DEPT])
@pytest.mark.parametrize("row", [
    "說明：甲乙協會辦理「{}」，請同學踴躍參加", "活動項目：{}", "競賽內容：{}", "活動內容：甲乙協會舉辦{}，歡迎參加",                         # 寫在欄位後面
    "{}（首獎10萬、佳作數名）", "{}（金牌獎金10萬元）", "{}，總獎金30萬，金牌獎10萬", "{}　金牌、銀牌、銅牌及佳作獎金共20萬元", "{}\n勇奪大獎的機會來了！",  # 順便寫了獎金
    "本中心與甲乙協會共同辦理{}", "本會訂於明年3月辦理{}", "這是由甲乙協會主辦的{}",                                                 # 寫在句子裡
])
def test_name_inside_a_field_or_a_sentence(title, row):
    c = read(title, f"{title}\n公告日期：2026/12/20\n{row.format(N)}\n{BODY}")
    assert c and (c.name, c.deadline) == (N, date(2027, 1, 31))


@pytest.mark.parametrize("row", ["歡迎報名參加甲乙積體電路設計競賽。", "為培育人才，甲乙協會舉辦甲乙積體電路設計競賽。"])
def test_name_without_a_year_inside_a_sentence(row):
    c = read("最新消息", f"最新消息\n公告日期：2026/12/20\n{row}\n{BODY}")
    assert c and "甲乙積體電路設計競賽" in c.name


@pytest.mark.parametrize("row", [
    "比賽日期：2027年3月20日", "參賽資格：大專生皆可參加本競賽", "徵件時間：即日起至2027年1月31日", "競賽問答截止日期：2027年1月5日", "競賽對象：全國大專校院學生", "競賽獎項：金牌、銀牌、銅牌",
    "本競賽每年舉辦", "本競賽自2020年起每年舉辦", "本競賽採 ICPC 賽制，旨在提升程式能力", "本賽事由甲乙協會主辦，是一項開放性機器人競賽", "歡迎相關科系組隊報名，競賽辦法如附件。"])
def test_field_or_description_is_not_a_name(row):
    """這些句子裡沒有名稱：下一行寫著的才是。"""
    c = read("最新消息", f"最新消息\n公告日期：2026/12/20\n{row}\n{N}\n{BODY}")
    assert c and c.name == N


@pytest.mark.parametrize("row", ["2026丙丁機器人大賽 本系學生勇奪金牌", "海洋盃水下載具競賽 丙丁大學獲佳作", "賀 本系學生參加2026甲乙盃機器人競賽獲得銀牌", "本系學生參加2026甲乙盃機器人競賽勇奪大獎"])
def test_news_of_an_award_is_not_an_open_contest(row):
    assert read("最新消息", f"最新消息\n2026/12/20\n{row}\n指導老師：某某教授") is None


def test_sentence_about_the_contest_is_not_its_name(state):
    """得獎新聞：「本次競賽屬於國際級…學生實作競賽，吸引…，丙丁盃…」的第一句不是名稱，後面提到別的競賽也一樣。"""
    news = "甲乙團隊再傳捷報！榮獲 2026 國際學生競賽第二名\n2026/05/28\n恭喜甲乙大學團隊榮獲第二名佳績。\n本次競賽屬於國際級量測與儀器領域學生實作競賽，吸引來自世界各地頂尖學研團隊參與，丙丁盃儀器科技創新競賽協辦單位\n依據賽事表現推薦團隊參賽。"
    got = state("甲乙中心", news, name=True)
    assert got == "不收" or not got[0].startswith("本次"), got


DONE = ["本系某某老師團隊 圓滿主辦首屆「ZTH 2026 丙丁國防科技黑客松」！", "本校順利舉辦「2026 丙丁盃機器人競賽」", "本系主辦之「2026 丙丁盃機器人競賽」圓滿落幕", "感謝各校參加本系主辦的「2026 丙丁盃機器人競賽」"]


@pytest.mark.parametrize("news", DONE)
@pytest.mark.parametrize("title", ["最新消息", DEPT])
def test_name_and_deadline_belong_to_the_same_contest(title, news):
    """系所首頁：上面是某某黑客松圓滿落幕的新聞，截止日是下面另一場的。"""
    c = read(title, f"{title}\n{news}\n實驗室參訪活動\n2026．09．09\n最新公告\n第27屆戊己機械設計獎開徵！報名至2027/1/31下午三點\n查看更多", "https://me.zorv.edu.tw/")
    assert c and c.name.startswith("第27屆戊己機械設計獎") and c.deadline == date(2027, 1, 31), c and c.name


@pytest.mark.parametrize("news", DONE)
def test_deadline_of_something_else_beside_news_of_a_finished_contest(news):
    c = read("最新消息", f"最新消息\n{news}\n獎助學金公告\n申請截止日期：2027年1月31日", "https://me.zorv.edu.tw/")
    assert c is None or "丙丁" not in c.name, c.name
