"""規則不能管過頭：頁面上有一項已截止、有去年的得獎名單、有人得過獎，不代表這一屆不能報名。弄丟一場還能報名的，比多列一場嚴重。名稱皆為虛構。"""
from datetime import date

import pytest

from contest_radar.models import RawItem
from contest_radar.pipeline import from_rules

A = "本競賽由教育部主辦，歡迎全國大專校院學生組隊參加，以人工智慧與機器人技術解決產業問題。\n"
EN = "The Zorb Robotics Challenge is an annual engineering competition for university students to design and build autonomous robots.\n"
R, N = "Zorb Robotics Challenge", "全國甲乙智慧機器人競賽"
DUE = date(2027, 1, 31)


@pytest.fixture
def read(as_of):
    """read(標題, 內文)：2026-12-28 讀到這一頁。回傳 (截止日, 活動結束日)，不收就是 None。"""
    def go(title, text, url="https://robot.example/challenge", day=(2026, 12, 28)):
        as_of(*day)
        c = from_rules(RawItem("web", url, title), title, text, True)
        return c and (c.deadline, c.event_end)
    return go


@pytest.mark.parametrize("title, text", [
    # 截止日沒寫年份，但是快到了
    (N, A + "報名時間：12月1日至1月15日\n決賽：4月10日\n最新消息\n2026-05-20 2025 全國甲乙智慧機器人競賽得獎名單\n"),
    ("第十屆" + N, A + "報名截止：1月15日\n第九屆得獎名單\n金牌：甲乙大學（2026年5月20日頒獎）\n"),
    (R, EN + "Submission deadline: January 15\nFinals: April\nPast winners\n2026 winners were announced on May 20, 2026.\n"),
    # 寫明還在收，或已經提到下一屆
    (R, EN + "2026 winners announcement\nMay 20, 2026\nThe call for the 2027 challenge is open. Teams may enter until all slots are filled.\n"),
    (R, EN + "Teams can sign up on a rolling basis all year round.\nThe 2026 winners were announced on May 20, 2026.\n"),
    (R, EN + "Last year's competition was held on May 20, 2026 in Boston.\nEntries for the next edition are accepted on a rolling basis.\n"),
    (R, EN + "Last year's competition was held on May 20, 2026 in Boston.\n"),
    ("第十屆" + N, A + "本屆報名至明年一月底止，請把握機會。\n上屆得獎名單\n金牌：甲乙大學（2026年5月20日頒獎）\n"),
    ("第十屆" + N, A + "第九屆得獎名單\n金牌：甲乙大學（2026年5月20日頒獎）\n"),
    (N, A + "恭喜第九屆所有得獎隊伍！\n（2026年5月20日）\n第十屆現正受理中，額滿為止。\n"),
    (N, A + "往屆成果\n得獎名單\n金牌：甲乙大學（2026年5月20日頒獎）\n"),
    # 名稱寫的是下一屆
    ("2027甲乙盃機械設計競賽", "2027甲乙盃機械設計競賽\n主辦單位：甲乙協會\n機械設計競賽徵求大專學生作品，報名辦法詳見簡章。\n往屆成果\n2026得獎名單\n2026年6月10日公布"),
    ("2027 Zorvex Mechanical Design Competition", "2027 Zorvex Mechanical Design Competition\nStudent teams design and build a mechanical robot for the competition. Registration opens in January.\n"
     "News\nJune 10, 2026 - The 2026 winners have been announced!\nMay 2, 2026 Finals recap"),
])
def test_last_years_winners_do_not_close_this_edition(read, title, text):
    assert read(title, text) == (None, None)


@pytest.mark.parametrize("title, text, ended", [
    ("第十屆" + N, A + "本競賽每年舉辦。\n第十屆得獎名單\n金牌：甲乙大學（2026年5月20日頒獎）\n", date(2026, 5, 20)),
    ("2026 " + R, EN + "Winners announcement\nThe 2026 winners were announced on May 20, 2026.\n© 2027 Zorb Society", date(2026, 5, 20)),      # 頁尾的年份不算
])
def test_this_editions_winners_still_close_it(read, title, text, ended):
    assert read(title, text) == (None, ended)


@pytest.mark.parametrize("text, due", [
    ("Deadline: January 31, 2027\nThe period to request travel support has closed.\n", DUE), ("High school division: Register (Closed)\nUniversity division deadline: January 31, 2027\n", DUE),
    ("The period to register for the information session has closed.\nDeadline: January 31, 2027\n", DUE), ("Early bird tickets\nRegister now (closed)\nRegular tickets\nRegister now\nDeadline: January 31, 2027\n", DUE),
    ("High School Division\nRegister (Closed)\nUniversity Division\nRegister Now\nPlaces are filled on a first come, first served basis.\n", None),
    ("The period to request travel support has closed.\n", None), ("The period to register for the information session has closed.\n", None),
])
def test_one_closed_item_does_not_close_the_contest(read, text, due):
    assert read(f"{R} 2027", EN + text) == (due, None)


SOFTWARE = "If your team needs software, fill out the software request form. The period to request software has closed.\n"


@pytest.mark.parametrize("text, day, kept", [
    (f"{EN}The 2026 season is supported by Zorb Works.\n{SOFTWARE}", (2026, 12, 28), False),          # 那一屆快過完了，贊助軟體也不再受理
    (f"{EN}The 2027 season is supported by Zorb Works.\n{SOFTWARE}", (2026, 12, 28), True),
    (f"{EN}The 2026 season is supported by Zorb Works.\n{SOFTWARE}", (2026, 3, 1), True),
    (f"{EN}{SOFTWARE}", (2026, 12, 28), True),                                                        # 看不出是哪一屆
    (f"{EN}Submit Now (Closed)\nJudging Criteria\n", (2026, 12, 28), False),
])
def test_sponsor_software_period(read, text, day, kept):
    """贊助商的軟體申請期結束，只有在那一屆也快過完時，才當作已截止。"""
    got = read("Vexil Rover Design Challenge", text.replace("an annual engineering", "an engineering").replace(R, "Vexil Rover Design Challenge"), day=day)
    assert (got == (None, None)) is kept and (got is None) is not kept


NOTICE = "https://me.abc.edu.tw/p/406-1000-1234.php"


@pytest.mark.parametrize("title, text, name", [
    ("公告內容", "2027 全國甲乙創意設計競賽\n獲得前三名之隊伍將代表臺灣參加世界賽\n報名截止日期：2027年1月31日\n", "2027 全國甲乙創意設計競賽"),
    ("最新消息", "恭喜本系學生榮獲 2026 全國機器人競賽金牌\n本屆甲乙機器人競賽開始報名，歡迎同學組隊\n報名截止日期：2027年1月31日\n", "甲乙機器人競賽"),
    ("最新消息", "賀！本系同學榮獲全國機器人競賽金牌\n本系主辦之 2027 甲乙機械設計競賽即日起報名\n報名截止日期：2027年1月31日\n", "2027 甲乙機械設計競賽"),
])
def test_school_notice_that_also_praises_someone(as_of, title, text, name):
    """公告第一行恭喜得獎，下面才是正在報名的競賽。"""
    as_of(2026, 12, 28)
    c = from_rules(RawItem("web", NOTICE, title), title, text, True)
    assert c and c.name.startswith(name) and c.deadline == DUE


def test_notice_that_only_praises_someone_is_still_dropped(as_of):
    as_of(2026, 12, 28)
    text = "恭喜本系學生榮獲 2026 全國機器人競賽金牌\n指導老師：甲乙丙\n發布日期：2026年12月1日\n"
    assert from_rules(RawItem("web", NOTICE, "最新消息"), "最新消息", text, True) is None


@pytest.mark.parametrize("text", ["二、線上說明會：2026年12月30日 14:00\n報名截止日期：2027年1月31日\n", "二、線上說明會：\n2026年12月10日 14:00，線上舉行\n★ 競賽報名截止日期：2027年1月31日\n"])
def test_deadline_right_after_the_briefing(read, text):
    assert read("2027 " + N, A + "一、參賽對象：大專學生\n" + text) == (DUE, None)


DONE = date(2026, 9, 17)


@pytest.mark.parametrize("title, text, ended", [
    # 獎狀明年才寄、別的活動辦到第幾屆、頁尾的年份：都不代表有下一屆
    ("甲乙大專人工智慧競賽", "甲乙大專人工智慧競賽，每年舉辦，徵求學生組隊開發機器學習程式。\n【甲乙競賽 2026】得獎名單－桌球戰術預測\n2026-09-17\n恭喜得獎的參賽者！獎狀將於2027年3月核發。\n獎狀寄發時間：2027年3月", DONE),
    ("【得獎名單公佈】2026第8屆甲乙盃機械設計競賽", "【得獎名單公佈】2026第8屆甲乙盃機械設計競賽\n機械設計競賽，學生組隊參加。\n2026-09-17 於第34屆甲乙技術年會頒獎\n恭喜所有得獎團隊！", DONE),
    ("Zorb CubeSat Challenge", "The Zorb CubeSat Challenge is an annual satellite engineering competition for university teams.\nWINNERS ANNOUNCEMENT\nThe Zorb CubeSat Challenge has been won by the team from Trondheim on September 21, 2022.\n"
     "Guidelines for Members of the Programme Committee for ZAC 2026\nTerms and Conditions\nPrivacy policy\nCopyright © Zorb Federation 1951-2026. All Rights Reserved.", date(2022, 9, 21)),
])
def test_other_years_on_the_page_do_not_reopen_it(read, title, text, ended):
    assert read(title, text) == (None, ended)


@pytest.mark.parametrize("line", ["Stay tuned for the Zorb Robotics Challenge 2027!", "Details on Zorb 2027 will be shared this coming spring.", "2027報名", "【得獎名單】2026-2027 Zorb Robotics Season"])
def test_page_that_already_talks_about_next_year(read, line):
    assert read(R, f"{EN}Winners announcement\nThe 2026 winners were announced on September 17, 2026.\n{line}\n") == (None, None)


def test_later_year_that_has_passed_too_is_not_a_new_edition(read):
    """2022 年公布得獎者、頁面寫「得獎的衛星 2024 年發射」：2026 年看，兩個都是過去的事；2023 年底看，才可能是下一屆。"""
    text = ("The Zorb CubeSat Challenge is an annual satellite engineering competition for university teams.\nWINNERS ANNOUNCEMENT\n"
            "The Zorb CubeSat Challenge has been won by the team from Trondheim on September 21, 2022. The launch of the winning entries is scheduled for 2024.\nGuidelines for Members of the Programme Committee for ZAC 2026\n")
    assert read("Zorb CubeSat Challenge", text) == (None, date(2022, 9, 21))
    assert read("Zorb CubeSat Challenge", text, day=(2023, 12, 1)) == (None, None)
