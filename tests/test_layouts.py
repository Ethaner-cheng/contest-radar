"""常見的網頁排版與寫法，每一種都要讀對：日期在標籤的上面或下面、第二波還在收、提醒文、說明會、選單上的得獎名單。名稱皆為虛構。

看不準的時候，寧可列成可報名，也不能把還能報名的列成已截止或整場弄丟。
"""
import time
from datetime import date

import pytest

from contest_radar.dates import find_deadline, still_open
from contest_radar.models import RawItem
from contest_radar.pipeline import from_rules
from contest_radar.series import recurrence

NOW, LATER = (2026, 12, 28), (2027, 1, 20)
JIA, ZORB = "2027 甲乙機器人競賽", "Zorb Robotics Challenge 2027"
ZH = "歡迎全國大專校院學生組隊參加機器人與機械設計競賽。\n"
EN = "An engineering competition for university students to design and build robots.\n"
OPEN, SHUT = "可報名 2027-01-15", "已截止 2027-01-15"


@pytest.fixture
def state(as_of):
    """state(標題, 內文) 是「可報名 2027-01-15」「已截止 2027-01-15」「可報名」或「不收」。"""
    def go(title, text, day=NOW, url="https://www.jia.example.org/news/1", name=False):
        today = as_of(*day)
        c = from_rules(RawItem("web", url, title), title, text, True)
        if c is None:
            return "不收"
        last = c.deadline or c.event_end
        said = f"{'已截止' if last and last < today else '可報名'} {c.deadline or ''}".strip()
        return (c.name, said) if name else said
    return go


def wrong(state, cases, want):
    """逐一讀過，只留下讀錯的，失敗時一眼看得出是哪一種寫法。"""
    return [(args[1][-70:], got) for args in cases if (got := state(*args)) != want]


# ---- 時程表、資料卡：日期在標籤的上面還是下面 ----

def test_card_with_the_date_under_the_label(state):
    cards = [(JIA, f"{JIA}\n2026-12-05\n{label}\n2027/1/15\n{tail}\n競賽辦法.pdf") for label in ("報名期限", "收件期限") for tail in ("報名表", "線上報名", "決賽", "相關競賽")]
    cards += [(JIA, "2026-12-05\n開始報名\n2026/12/1\n報名截止\n2027/1/15\n決賽\n2027/3/1\n報名表\n簡章下載"),
              (ZORB, f"{EN}{ZORB}\nDecember 5, 2026\nRegistration deadline\nJanuary 15, 2027\nPrevious winners")]
    # 最後一個日期下面是按鈕或另一區的標題，不是時程表的項目
    cards += [(ZORB, f"{EN}{ZORB}\nDecember 5, 2026\n{label}\nJanuary 15, 2027\n{tail}") for label in ("Registration deadline", "Applications close") for tail in ("Submit entry", "Join the challenge", "Launch site", "Judges", "View rules")]
    assert not wrong(state, cards, OPEN)
    assert state(ZORB, f"{EN}{ZORB}\nMarch 1, 2027\nRegistration deadline\nJanuary 15, 2027\nCompetition rules", (2027, 2, 1)) == SHUT


def test_schedule_with_the_dates_under_the_labels(state):
    top = f"首頁 > 最新消息\n甲乙大學機械系\n{JIA}\n2026-12-05\n點閱：123\n主旨：轉知 {JIA}，歡迎同學踴躍參加。\n競賽時程\n"
    pages = [(JIA, f"{top}{first}\n2026/12/1\n{label}\n決賽\n2027/3/1\n{tail}\nhttps://forms.example/1")
             for first in ("組隊", "註冊", "賽前培訓", "教育訓練", "校園宣傳", "公告簡章", "規則說明", "開始報名")
             for label in ("報名期限\n2027/1/15", "報名時間\n2026/12/10~2027/1/15", "徵件期間\n2026/12/10~2027/1/15", "收件日期\n2027/1/15", "作品繳交期限\n2027/1/15", "最後收件日\n2027/1/15", "報名截止\n2027/1/15")
             for tail in ("線上報名", "報名系統", "活動花絮", "歷屆競賽", "競賽規章", "活動報導")]
    pages += [(ZORB, f"{EN}{ZORB}\nKey dates\n{first}\nDecember 1, 2026\nRegistration deadline\nJanuary 15, 2027\nFinals\nMarch 1, 2027\n{tail}")
              for first in ("Problem statement", "Team formation", "Orientation", "Mentor matching", "Information webinar", "Rules published", "Registration opens")
              for tail in ("Competition rules", "Previous winners", "Meet the judges", "Competition brief")]
    assert not wrong(state, pages, OPEN)


@pytest.mark.parametrize("day, want", [(NOW, OPEN), (LATER, SHUT)])
def test_schedule_with_the_dates_above_the_labels(state, day, want):
    pages = [(JIA, f"{ZH}{top}\n2026/12/1\n{first}\n2027/1/15\n報名截止\n2027/3/1\n{last}\n主辦單位：甲乙大學", day)
             for top in ("全國大專機器人競賽", "校外競賽", "活動快訊", "徵件公告", "歡迎踴躍報名", "競賽訊息")
             for first, last in [("簡章公告", x) for x in ("成果展", "面試", "業師輔導", "評審會議", "實作測驗", "集訓", "寄發獎狀", "國際賽", "決賽")] + [("徵件開跑", "評選會議"), ("工作坊", "成果展")]]
    pages += [(JIA, "本競賽歡迎全國大專學生組隊參加\n2026/12/1\n徵件開跑\n2027/1/15\n徵件截止\n2027/3/1\n成果展\n立即報名", day)]
    assert not wrong(state, pages, want)


def test_schedule_that_begins_with_the_rules_being_published(state):
    """「簡章公告」是時程表的第一個項目，不是表格外面的標題；每個項目後面還可以跟著一行附註。"""
    rows = [("簡章公告", "2026/12/1"), ("{}", "2027/1/15"), ("評審", "2027/2/20"), ("公布得獎名單", "2027/3/1")]
    page = lambda label, note, tail: ZH + "\n".join(f"{a.format(label)}\n{b}{note}" for a, b in rows) + tail  # noqa: E731
    assert not wrong(state, [(JIA, page(label, note, tail)) for label in ("收件截止", "最後收件日", "報名截止") for note, tail in (("", ""), ("\n線上辦理", ""), ("", "\n活動照片"), ("", "\n歷屆得獎作品"))], OPEN)
    en = "\n".join(("Problem statement", "December 1, 2026", "Entries due", "January 15, 2027", "Showcase", "March 1, 2027"))
    assert not wrong(state, [(ZORB, f"{EN}{top}\n{en}\n{tail}") for top in ("Student Competition", "Posted by admin", "Home") for tail in ("Join the competition", "Judges", "Submit entry")], OPEN)


@pytest.mark.parametrize("title", [JIA, "甲乙機器人競賽"])
@pytest.mark.parametrize("rows", ["10月1日\n開始報名\n12月31日\n報名截止\n2027/2/20\n決賽", "開始報名\n10月1日\n報名截止\n12月31日\n決賽\n2027/2/20", "10月1日 開始報名\n12月31日 報名截止\n2027年2月20日 決賽"])
def test_year_of_the_deadline_comes_from_the_final_below(state, title, rows):
    """截止日沒寫年份，決賽寫了：截止日是決賽之前最近的那一天。決賽都過了，就不能再列成可報名。"""
    assert state(title, f"{ZH}活動時程\n{rows}") == "可報名 2026-12-31"
    assert state(title, f"{ZH}活動時程\n{rows}", (2027, 4, 5)) == "已截止 2026-12-31"


def test_news_below_does_not_give_the_year(state):
    """下面是消息列表的刊登日，不能拿來推截止日的年份。"""
    assert state(JIA, f"{ZH}報名至1月15日止\n最新消息\n2026-12-20 決賽名單公告") != "已截止 2026-01-15"
    assert not state(JIA, f"{ZH}報名至5月1日止\n最新消息\n2026-12-20\n第11屆決賽名單公告").startswith("已截止")


def test_heading_of_the_schedule_is_not_the_first_date(state):
    """「活動時程／2026/12/1／開始報名／1/15／報名截止」：表頭有「活動」兩個字，不代表 12 月 1 日是活動日。"""
    rows = "2026/12/1\n開始報名\n1/15\n報名截止\n2027/3/20\n決賽"
    pages = [(title, f"{head}\n{rows}") for head in ("活動時程", "競賽時程", "比賽日程", "活動資訊", "競賽日程表", "重要日期")
             for title in ("2027 甲乙機械設計競賽", "116學年度甲乙機器人競賽", "甲乙機器人競賽", "第12屆甲乙機器人競賽")]
    pages += [("2027 甲乙機械設計競賽", "活動時程\n2026/12/1\n開始報名\n1月15日\n報名截止\n2027/3/20\n決賽"), ("第12屆甲乙機械設計競賽", "競賽時程\n2026/12/1\n開始報名\n1/15\n報名截止")]
    pages += [(ZORB, f"{EN}{head}\nDecember 1, 2026\nRegistration opens\nJanuary 15\nRegistration closes\nMarch 20, 2027\nFinals")
              for head in ("Competition Timeline", "Event Timeline", "Contest Schedule", "Challenge Timeline")]
    assert not wrong(state, pages, OPEN)
    assert state(JIA, "活動時程\n2026/10/1\n開始報名\n12月31日\n報名截止\n2月20日\n決賽", (2027, 1, 1)) == "已截止 2026-12-31"


# ---- 第二波還在收 ----

def test_second_call_in_other_words(state):
    first, last = "2026/12/15", "2027/1/31"
    lines = [f"第一{n}{w}：{first}\n第二{n}{w}：{last}" for n, w in (("輪", "投件截止"), ("波", "投件截止日期"), ("輪", "交件截止"), ("波", "截止"), ("期", "截止"), ("輪", "提案截止"), ("輪", "甄選截止"), ("波", "招募截止"))]
    lines += [f"第一波報名截止：{first}\n第二波報名及作品上傳截止：{last}", f"第一波報名（錄取30隊）截止：{first}\n第二波報名（錄取20隊）截止：{last}", f"第一波報名截止：{first}\n第二波報名截止（錄取10隊）：{last}"]
    assert not wrong(state, [(JIA, ZH + x) for x in lines], "可報名 2027-01-31")


@pytest.mark.parametrize("line", ["第二輪收件截止（限晉級隊伍）：2027/1/31", "第二輪成果報告繳件截止：2027/1/31", "第二輪作品收件截止（入選隊伍）：2027/1/31"])
def test_second_stage_for_those_already_in_is_not_another_call(state, line):
    assert state(JIA, f"{ZH}第一輪報名截止：2026/12/15\n{line}") == "已截止 2026-12-15"


# ---- 學年度的春天 ----

@pytest.mark.parametrize("title, text, day, due", [
    ("116學年度全國大專機器人競賽", "報名時間：3月1日~5月31日\n決賽日期：8月15日", (2027, 5, 20), date(2027, 5, 31)), ("116學年度全國大專機器人競賽", "報名時間：3月1日~5月31日\n決賽日期：8月15日", (2027, 6, 5), date(2027, 5, 31)),
    ("116學年度全國大專甲乙競賽", "報名日期：4月1日至6月30日止\n決賽：10月2日", (2027, 6, 15), date(2027, 6, 30)), ("116學年度全國大專甲乙競賽", "報名日期：4月1日至6月30日止\n決賽：10月2日", (2027, 7, 5), date(2027, 6, 30)),
    ("116學年度全國大專甲乙競賽", "收件日期：3/15-5/31", (2027, 4, 1), date(2027, 5, 31)), ("115學年度甲乙機器人競賽", "報名時間：3月1日~5月31日\n決賽日期：2026/8/1", (2026, 6, 1), date(2026, 5, 31)),
    ("115學年度甲乙機器人競賽", "報名時間：1月2日~1月15日", NOW, date(2027, 1, 15)), ("115學年度甲乙機器人競賽", "報名時間：12月1日~1月15日", NOW, date(2027, 1, 15)),
])
def test_spring_entry_before_the_school_year(as_of, title, text, day, due):
    from contest_radar.pipeline import read_deadline
    today = as_of(*day)
    got = read_deadline(title, f"歡迎全國大專校院學生組隊參加機器人與機械設計競賽。\n{text}", "https://robot.example/1")
    assert (got.due or got.maybe) == due and (got.due is None or got.due < today or due >= today)


# ---- 提醒、延長的消息 ----

ZH_REMIND = ["【報名截止提醒】2027/1/15(五) 23:59", "報名截止提醒｜2027/1/15", "報名截止提醒\n📅2027/1/15", "報名截止提醒：最後一天是2027/1/15", "報名截止提醒 - 只到 2027/1/15", "距離報名截止提醒您：最後期限為2027/1/15",
             "報名期限展延一週至2027/1/15", "報名截止延期公告：改至2027/1/15", "報名截止展延，新日期為2027/1/15", "報名期間延長囉！到2027/1/15"]
EN_REMIND = ["Registration closes soon (January 15, 2027)", "Registration closes soon\nJanuary 15, 2027", "Registration closes soon! Friday 15 January 2027", "Submissions close soon - last day is January 15, 2027",
             "Submissions due soon! January 15, 2027 is the last day.", "Application deadline soon (Jan 15, 2027)", "Submission deadline reminder\nJanuary 15, 2027 at 11:59 PM", "Registration closes soon, at 11:59 PM on January 15, 2027"]


def test_reminder_that_names_the_day(state):
    pages = [("2027 甲乙機械設計競賽", f"{x}\n決賽：2027/3/1") for x in ZH_REMIND] + [(ZORB, f"{EN}{x}\nFinals: March 1, 2027") for x in EN_REMIND]
    pages += [("2027 甲乙機械設計競賽", "報名截止提醒｜2027/1/15\n作品繳交期限：2027/2/20\n決賽：2027/3/1"), (ZORB, EN + "Registration closes soon (January 15, 2027)\nProject submission deadline: February 20, 2027")]
    assert not wrong(state, pages, OPEN)


def test_reminder_after_the_day(state):
    """過了以後再讀到：寫著幾點、「最後一天」「改至」的，看得出是截止日。"""
    assert not wrong(state, [("2027 甲乙機械設計競賽", f"{x}\n決賽：2027/3/1", LATER) for x in (ZH_REMIND[0], *ZH_REMIND[3:])], SHUT)
    assert not wrong(state, [(ZORB, f"{EN}{x}\nFinals: March 1, 2027", LATER) for x in EN_REMIND[3:5] + EN_REMIND[6:]], SHUT)


@pytest.mark.parametrize("line", ["報名截止日期延長公告\n2026-12-20", "2026-12-20 報名截止提醒", "Registration closes soon\nDecember 20, 2026", "報名截止公告 2026/12/20"])
def test_day_a_notice_was_posted_is_not_the_deadline(state, line):
    assert state(JIA, f"{ZH}最新消息\n{line}\n決賽：2027/3/1").startswith("可報名")


# ---- 說明會、講座 ----

def test_deadline_written_under_a_briefing(state):
    top = "一、目的：鼓勵大專學生參與\n"
    lines = ["三、線上說明會\n日期另行公告於官網\n報名期限：即日起至2027年1月15日止", "三、線上說明會：時間另行公告\n報名截止日期：2027年1月15日", "三、線上說明會：1月5日 14:00\n報名截止日期：2027年1月15日",
             "三、競賽說明會\n錄影連結：https://youtu.be/x\n報名期間：2026/12/1至2027/1/15", "三、賽前講座\n主講人：王教授\n報名時間：即日起至2027/1/15", "五、賽前培訓\n入選隊伍須參加培訓課程\n報名截止日期：2027年1月15日",
             "三、工作坊\n1. 本競賽提供免費工作坊\n2. 報名截止：2027/1/15", "二、報名說明會\n報名日期：即日起至2027/1/15止\n三、競賽日期：2027/3/1"]
    assert not wrong(state, [("2027 甲乙機械設計競賽", top + x) for x in lines], OPEN)
    assert state("2027 甲乙機械設計競賽", top + lines[0], LATER) == SHUT


# ---- 別種登記、錄取通知、可有可無 ----

def test_attendees_of_a_hackathon_are_the_entrants(state):
    lines = ["Attendee registration deadline: January 15, 2027\nHackathon: February 6-7, 2027", "Attendee registration closes January 15, 2027\nHackathon: February 6-7, 2027",
             "Attendee registration closes: January 15, 2027\nProject submission deadline: February 7, 2027", "Attendee Registration Deadline\nJanuary 15, 2027\nMentor Registration Deadline\nJanuary 20, 2027",
             "Student presenter registration deadline: January 15, 2027", "Student author registration deadline: January 15, 2027", "Exhibitor registration deadline: January 15, 2027"]
    assert not wrong(state, [(ZORB, EN + x) for x in lines], OPEN)
    assert not wrong(state, [(ZORB, EN + x, LATER) for x in lines[:2]], SHUT)


@pytest.mark.parametrize("line", ["Volunteer registration deadline: January 15, 2027", "Judge registration deadline: January 15, 2027"])
def test_volunteers_and_judges_are_not_entrants(state, line):
    assert state(ZORB, EN + line) == "可報名"


def test_words_about_acceptance_or_options_next_to_the_deadline(state):
    lines = [f"January 15, 2027 - {x}\nMarch 1, 2027 - Finals" for x in ("Submit your abstract online. We will provide notification of acceptance by email.", "Submit your abstract (we provide notification of acceptance within one week)",
             "Submit your application. Attach a copy of your university acceptance letter or student ID.", "Apply online and include your letter of acceptance from the university", "Submit entry form including proof of acceptance to a degree program")]
    lines += [f"Registration deadline: January 15, 2027 ({x})" for x in ("optional kit order included", "optional add-ons available", "optional workshop to follow")]
    lines += ["Proposal deadline: January 15, 2027 (optional pre-proposal review: December 20, 2026)"]
    assert not wrong(state, [(ZORB, EN + x) for x in lines], OPEN)
    assert state(ZORB, EN + "Letter of intent: January 15, 2027 (optional)\nRegistration deadline: February 15, 2027") == "可報名 2027-02-15"


# ---- 得獎名單、按鈕、辦過 ----

BING, VEXIL = "全國丙丁智慧機器人競賽", "Vexil Robotics Challenge"
B = "本競賽{}歡迎全國大專校院學生組隊參加，以人工智慧與機器人技術解決產業問題。\n"
V = "The Vexil Robotics Challenge is an{} engineering competition for university students to design and build autonomous robots.\n"
YEARLY = [("每年舉辦，", " annual"), ("", "")]


@pytest.mark.parametrize("zh, en", YEARLY)
def test_menu_item_called_winners(state, zh, en):
    rules = ("首頁\n競賽簡章\n報名方式\n得獎名單\n常見問題\n全國丙丁智慧機器人競賽\n主辦單位：丙丁基金會\n一、宗旨：鼓勵大專校院學生發揮創意，以人工智慧與機器人技術解決產業問題，每年舉辦。\n二、參賽資格：全國大專校院在學學生，每隊二至五人。\n"
             "三、報名方式：請填寫報名表寄至承辦人信箱。\n四、報名期限：{}\n五、獎勵：金牌一名十萬元，銀牌二名五萬元，佳作五名。\n最後更新日期：2026/10/1")
    pages = [(BING, B.format(zh) + "首頁\n競賽簡章\n得獎名單\n常見問題\n更新日期：2026/9/1"), (VEXIL, V.format(en) + "Home\nRules\nWinners Announcement\nFAQ\nRules last updated September 1, 2026.")]
    pages += [(t, rules.format(x)) for t in (BING, "第八屆" + BING, "丙丁盃機器人競賽官方網站") for x in ("明年2月中旬截止", "至一月底，以郵戳為憑")]
    assert not wrong(state, pages, "可報名")


@pytest.mark.parametrize("zh, en", YEARLY)
def test_last_results_and_the_next_call_on_one_page(state, zh, en):
    pages = [(BING, f"{B.format(zh)}{x}\n最新消息\n2026-05-20 得獎名單公告") for x in ("全年收件，隨到隨審。", "不限時間，隨時可以報名參賽。", "現正報名，名額有限", "報名進行中", "報名已開始", "徵件進行中", "持續收件", "新一屆報名開始！",
             "本屆報名至明年一月底止，請把握機會。", "1月4日起報名", "報名時間：1月初開始，額滿截止。",
             "全年度均可報名，隨時歡迎組隊。", "報名至一月底止。", "報名時間：即將公布", "現已開放組隊", "熱烈徵件", "開始收件", "下一屆報名自一月開始。")]
    pages += [(VEXIL, f"{V.format(en)}{x}\nNews\nThe 2026 winners were announced on May 20, 2026.") for x in ("Registration open!", "Now accepting applications", "We are now accepting entries for the next challenge.", "Entries are accepted year-round.",
              "Applications are accepted on an ongoing basis.", "There is no deadline; teams may enter at any time.", "Entries close at the end of January.", "Registration opens in January.", "Registration opens January 4", "Register your team",
              "Submissions are accepted continuously and reviewed monthly.", "Submit your entry", "Team Registration Form", "Submissions are due at the end of January.", "Open for entries", "The next challenge starts this spring.",
              "Next deadline: end of March", "Join the challenge", "Registration: opens January 4", "Sign up to compete", "Phase 2 is open to all teams, including those that skipped Phase 1.")]
    assert not [x for x in (state(*p) for p in pages) if not x.startswith("可報名")], [(p[1][-90:], state(*p)) for p in pages if not state(*p).startswith("可報名")]


def test_results_that_are_not_of_the_whole_contest(state):
    pages = [("第十一屆丙丁盃機器人競賽", B.format("每年舉辦，") + "第十一屆競賽簡章\n報名資訊將於近期公布，敬請期待。\n最新消息\n2026-05-20 得獎名單公告"), ("第十一屆丙丁盃機器人競賽", B.format("每年舉辦，") + "最新消息\n2026-05-20 得獎名單公告"),
             (f"11th {VEXIL}", V.format(" annual") + "News\nMay 20, 2026 - The winners have been announced!\nRegistration opens in January."),
             ("丙丁每月創意程式競賽", "丙丁每月創意程式競賽，歡迎大專學生參加，每月出一題人工智慧程式題目。\n九月得獎名單公告\n2026/10/5"),
             ("Vexil Monthly Coding Challenge", "The Vexil Monthly Coding Challenge gives university students a new programming problem each month.\nSeptember winners have been announced (October 5, 2026).\nThis month's problem: robot path planning. Send us your solution."),
             (f"{VEXIL} Prize", V.format("") + "Phase 1 winners were announced on September 10, 2026.\nPhase 2 is open to everyone, even if you did not enter Phase 1. Phase 2 submissions close in spring."),
             (BING, B.format("每年舉辦，") + "本競賽上下半年各舉辦一次。\n上半年得獎名單公告（2026/5/20）\n下半年報名將於九月開始。", (2026, 8, 1))]
    # 初賽的名單、本校校友在別處得獎、選單上往年的名單
    pages += [(BING, B.format("") + "初賽得獎名單公告\n2026/9/30"), (BING, B.format("每年舉辦，") + "甲乙大學榮譽榜\n恭喜本校校友得獎！2026/5/20 國際發明展\n競賽辦法請見簡章"),
              (BING, B.format("每年舉辦，") + "競賽簡章\n2023競賽得獎名單\n歷屆作品\n簡章下載（2026/9/1）")]
    # 競賽辦法在說公布之後的事
    pages += [(BING, B.format(zh) + x) for zh, _ in YEARLY for x in ("得獎公告後，得獎者應於兩週內回覆。\n本辦法經2026年9月1日籌備會通過。\n報名表請至官網下載。", "八、得獎公告：於本競賽官網公告。\n本簡章於2026年9月1日修訂。\n採線上填表報名。", "得獎公布後一個月內提供發票。\n本辦法於2026年9月1日修正。\n報名表請至官網下載。")]
    pages += [(VEXIL, V.format(en) + x) for _, en in YEARLY for x in ("After the winners have been announced, teams keep ownership of their designs.\nThese rules are effective June 1, 2026.\nEntry form", "Prizes will be paid after winners have been selected.\nTerms updated September 1, 2026.")]
    assert not wrong(state, pages, "可報名")


@pytest.mark.parametrize("title, text", [
    (BING, B.format("每年舉辦，") + "最新消息\n2026-05-20 得獎名單公告\n2026-04-02 決賽名單"), (BING, B.format("每年舉辦，") + "得獎名單公告\n2026/5/20\n感謝各校參與。"), (f"2026 {BING}《得獎公告》", B.format("每年舉辦，") + "2026年5月20日\n特優：甲乙大學"),
    (VEXIL, V.format(" annual") + "Winners Announcement\nMay 20, 2026\nThank you to all teams."), (VEXIL, V.format(" annual") + "News\n2026 Vexil Robotics Challenge Award Winners Announcement\n2026 Vexil Robotics Challenge Finalist Announcement\nMay 2, 2026 Finals recap"),
    # 標題就寫著第幾屆揭曉；整句話說是誰贏得這個競賽
    ("丙丁機械碩士論文獎第12屆揭曉", "丙丁機械碩士論文獎每年舉辦，歡迎全國機械系所碩士生以論文參賽。\n2026-05-20\n恭喜所有得獎的老師與同學，從校內初選又歷經評審委員會嚴謹的審查中脫穎而出。"),
    (VEXIL, V.format(" annual") + "Closing ceremony on September 21, 2026\nWINNERS ANNOUNCEMENT\nTHE UNIVERSITY OF JIA TEAM WON A FREE LAUNCH\nThe Vexil Robotics Challenge has been won by the Jia Lab team from the University of Jia, Atlantis and by the Dalian Institute of Robotics, Lemuria! "
     "Their robots are scheduled to be launched to the test site and will be operated by the Vexil Society for two years after that."),
    # 一整句話：「得獎名單已於某日公告」是已經發生的事，同一句說「選出」也算；日期被拆成好幾行
    (BING, B.format("每年舉辦，") + "投稿作品高達百件，經專家審查與評選，共選出12件優秀作品，得獎名單已於2026年5月20日公告於丙丁學會官網。\n恭喜所有得獎者，也感謝所有參賽者。"),
    (BING, B.format("每年舉辦，") + "共選出\n12\n件優秀作品，得獎名單已於\n115\n年\n5\n月\n20\n日公告於丙丁學會官網，並於\n115\n年\n6\n月\n10\n日舉行頒獎典禮。"), (BING, B.format("每年舉辦，") + "得獎名單已公布（2026/5/20）"),
])
def test_finished_contest_with_its_results_out(state, title, text):
    assert state(title, text) == "已截止"


@pytest.mark.parametrize("text", [
    "上屆得獎名單已於2026年5月20日公告於官網。", "初賽得獎名單已於2026年9月30日公布。", "得獎名單已於2026年5月20日公告。\n下一屆報名自一月開始。", "得獎名單已公布於官網。", "得獎名單已於2026年5月20日公告，2027年的競賽簡章另行公布。",
    "第十屆得獎名單已於2026年5月20日公告\n第十一屆競賽主題：智慧農業機器人",
])
def test_results_already_out_but_not_the_end_of_this_edition(state, text):
    assert state(BING, B.format("每年舉辦，") + text).startswith("可報名")


@pytest.mark.parametrize("line, want", [
    ("2026年3月1日開始報名", False), ("2026年4月15日報名截止", False), ("4月15日報名截止", False), ("開始報名\n2026/3/1", False), ("2026/3/1\n開始報名", False), ("2026/3/1起報名", False), ("Registration opens March 1, 2026", False), ("報名時間已過", False),
    ("1月4日起報名", True), ("2027/1/4起報名", True), ("2026/12/30 開始報名", True), ("開始報名\n2027/1/4", True), ("Registration opens January 4, 2027", True),
    ("Last year the contest was held on December 21, 2026. Registration is now open.", True), ("The period to submit your entry has closed.", False),
])
def test_entry_dates_in_the_past_do_not_mean_it_is_still_open(as_of, line, want):
    as_of(*NOW)
    assert still_open(line) is want


@pytest.mark.parametrize("zh, en", YEARLY)
def test_a_closed_button_next_to_other_ways_in(state, zh, en):
    lines = ["High School Division\nRegister (Closed)\nUniversity Division\nRegistration Open", "High School Division\nRegister (Closed)\nUniversity Division\nRegister", "Kickoff workshop\nRegister (Closed)\nChallenge\nDeadline: April 15",
             "Webinar on December 10\nSign Up (Closed)\nHow to take part\nSend your report by e-mail to the organizers. Submissions due March 31.", "Early bird\nRegister (Closed)\nRegular\nRegister", "Track A: Submit (Closed)\nTrack B: Submit by April 30",
             "2026 Challenge\nApply (Closed)\n2027 Challenge\nApply", "Volunteer\nSign up (closed)\nCompete\nRegistration is open.",
             "Phase 1\nSubmit (Closed)\nPhase 2 opens in February and is open to all teams.", "Mentors: Apply (Closed)\nTeams: fill out the registration form.", "2025 Submit Now (Closed)\n2026 Submit Now (Closed)\n2027 coming soon",
             "Important Dates\nFinals: May 20, 2027\nHigh School Division: Register (Closed)\nUniversity Division: Registration is open until spots are filled."]
    got = [(x, state(f"{VEXIL} 2027", V.format(en) + x)) for x in lines]
    assert not [g for g in got if not g[1].startswith("可報名")]


def test_the_only_button_is_closed(state):
    assert state(VEXIL, V.format("") + "How to enter\nSubmit Now (Closed)\nJudging Criteria\nEntries will be ranked by a panel.") == "不收"
    assert state(VEXIL, V.format("") + "The period to submit your entry has closed.\nJudging Criteria") == "不收"
    assert state(VEXIL, V.format("") + "Who can enter\nNon-members can\njoin the Vexil Society\nat any time.\nSubmit Now (Closed)\nJudging Criteria") == "不收"  # 隨時可以加入的是學會


@pytest.mark.parametrize("title, text, day", [
    (f"{VEXIL} 2027", "About the challenge\nTeams of two to six students build a robot that can cross rough ground.\nKickoff\nThe online kickoff was held on December 3, 2026. A recording is on our channel.\nHow to enter\nFill in the entry form and send your technical report to the organizers by the end of February.", NOW),
    (f"{VEXIL} 2027", "The 2026 challenge was held in Boston on May 20, 2026.\nRegistration opens in January 2027.", NOW),
    (f"{VEXIL} 2027", "The regional qualifier in Taiwan was held at Vexil University on December 5, 2026.\nThe world final takes place in June 2027.", NOW),
    (f"{VEXIL} 2027", "A press conference was held on December 3, 2026 to launch the challenge.", NOW), (f"{VEXIL} 2027", "A launch event was held in Boston on November 20, 2026.\nEntries are accepted year-round.", NOW),
    (f"3rd {VEXIL}", "The 2nd Vexil Robotics Challenge was held in Boston on May 20, 2026. We look forward to seeing you at the third edition next May.", NOW),
    (VEXIL, "The most recent challenge was held in Boston on May 20, 2026.\nRegistration for the next challenge opens on January 11.", NOW), (VEXIL, "The 2026 final was held in Boston on May 20, 2026.\nRegistration opens September 15.", (2026, 8, 20)),
])
def test_something_else_was_held(state, title, text, day):
    assert state(title, V.format(" annual") + text, day).startswith("可報名")


def test_the_contest_itself_was_held(state):
    assert state(VEXIL, V.format(" annual") + "The competition was hosted in person on Sept. 29, 2026.") == "已截止"
    assert state(f"{VEXIL} 2026", V.format(" annual") + "The Vexil Robotics Challenge was held in Boston on May 20, 2026.") == "已截止"


def test_part_of_the_entry_period_has_ended(state):
    due = "Deadline: January 31, 2027\n"
    assert state(f"{VEXIL} 2027", V.format("") + due + "The period to submit papers has closed.") == "可報名 2027-01-31"
    assert state(f"{VEXIL} 2027", V.format(" annual") + "This student challenge is part of the Vexil Robotics Conference.\n" + due + "Call for papers\nThe period to submit papers has ended.") == "可報名 2027-01-31"
    for x in ("The period to apply has closed for the travel award.\nTeams can still register now.", "Early bird: the period to register has ended. Regular registration is open now.", "Round 1: The period to submit your entry has closed.\nRound 2 is open. Submit now."):
        assert state(f"{VEXIL} 2027", V.format("") + x) == "可報名", x


def test_news_about_another_contest(state):
    """首頁的消息列表裡，別的競賽「即日起至4/20截止」不是這個競賽的截止日。"""
    text = ("丙丁盃創意獎\n最新消息\n第9屆丙丁盃創意獎開跑\n2026-10-05\n第9屆丙丁盃創意獎開跑，歡迎大專學生以機器人作品參賽\n完整閱讀\n第8屆丙丁盃創意獎 獲獎名單\n2026-04-25\n第8屆丙丁盃創意獎「永續未來」獲獎名單\n完整閱讀\n"
            "第8屆丙丁盃創意獎60強出爐\n2026-03-26\n第8屆丙丁盃創意獎60強出爐！\n完整閱讀\n第8屆丙丁盃決賽入圍結果公告\n2026-03-21\n第8屆丙丁盃決賽入圍結果公告\n完整閱讀\n戊己能源創意實作競賽\n2026-03-05\n"
            "2026年戊己能源創意實作競賽開始報名，即日起至4/20截止！\n完整閱讀\n主辦單位\n丙丁基金會\n得獎者領取獎金，單據最晚於2027/5/10寄達。")
    assert state("丙丁盃創意獎", text) == "可報名"


# ---- 學校公告：名稱寫在哪一行 ----

NTU = "https://me.abc.edu.tw/p/406-1000-1.php"
WHO = "參加對象：全國大專校院在學學生，每隊二至五人，以人工智慧與機器人技術解決產業問題。\n"


@pytest.mark.parametrize("title", ["公告內容", "最新消息", "機械工程學系"])
def test_prizes_and_slogans_are_not_award_news(state, title):
    for line in ("2027 丙丁機器人競賽開始報名，總獎金30萬，金牌1名、銀牌2名", "2027 丙丁機器人競賽，讓你的創意脫穎而出", "轉知2027 丙丁機器人競賽\n獲得教育部補助，歡迎踴躍報名"):
        name, said = state(title, f"公告單位：機械工程學系\n{line}\n主辦單位：丙丁基金會\n{WHO}報名截止日期：2027年1月31日\n報名網址：https://robot.example.org", url=NTU, name=True)
        assert "丙丁機器人競賽" in name and said == "可報名 2027-01-31", (line, name)


@pytest.mark.parametrize("title, text", [
    ("公告內容", "2027 丙丁機器人競賽\n勇奪百萬獎金！\n即日起報名，額滿為止"), ("公告內容", "2027 丙丁機器人競賽\n奪冠隊伍可獲獎金30萬\n報名至1月31日止\n歡迎同學組隊報名"),
    ("報名網站", "全國丙丁機器人競賽\n表現優異者將推薦至世界賽\n報名截止 2027年1月15日\n歡迎大專學生報名"), ("報名網站", "全國丙丁機器人競賽\n獲得國科會補助辦理，邀請大專學生組隊\n報名截止日期：2027年1月31日"),
])
def test_next_line_talks_about_the_prize(state, title, text):
    name, said = state(title, text, url=NTU, name=True)
    assert "丙丁機器人競賽" in name and said.startswith("可報名")


@pytest.mark.parametrize("title", ["最新消息", "公告內容"])
@pytest.mark.parametrize("text, name, said", [
    ("本系承辦 2027 丙丁機器人競賽，歡迎報名\n比賽日期：3月20日\n報名截止日期：2027年1月31日", "2027 丙丁機器人競賽", "可報名 2027-01-31"),
    ("本校舉辦之 2027 丙丁機器人競賽開始報名\n報名截止日期：2027年1月31日\n競賽日期：2027年3月20日\n競賽地點：體育館", "2027 丙丁機器人競賽", "可報名 2027-01-31"),
    ("本會辦理 2027 丙丁機器人競賽\n參賽資格：全國大專學生皆可參加本競賽\n報名至2027年1月31日止", "2027 丙丁機器人競賽", "可報名 2027-01-31"),
    ("本屆丙丁機器人競賽開始報名\n比賽項目：循線、避障\n報名至2027年1月31日止", "丙丁機器人競賽", "可報名 2027-01-31"),
    ("公告單位：機械工程學系\n本次丙丁機器人競賽開始報名\n主辦單位：丙丁基金會\n報名截止日期：2027年1月31日", "丙丁機器人競賽", "可報名 2027-01-31"),
    ("本年度丙丁機器人競賽開始報名\n報名至2027年1月31日止", "丙丁機器人競賽", "可報名 2027-01-31"), ("此次丙丁機器人競賽開始報名\n報名至2027年1月31日止", "丙丁機器人競賽", "可報名 2027-01-31"),
    ("該所辦理之 2027 丙丁機器人競賽開始報名\n報名至2027年1月31日止", "2027 丙丁機器人競賽", "可報名 2027-01-31"),
    ("本系承辦 2026 丙丁機器人競賽，感謝各校參與\n比賽地點：本校體育館\n比賽日期：10月20日", "2026 丙丁機器人競賽", "已截止"),
])
def test_name_after_the_words_hosted_by_us(state, title, text, name, said):
    got = state(title, f"{text}\n歡迎全國大專校院機器人、自動化相關科系的同學。", url=NTU, name=True)
    assert got[1] == said and got[0].startswith(name)


# ---- 誰邁入第幾年 ----

@pytest.mark.parametrize("line, want", [
    ("教育部資訊人才培育計畫今年已邁入第5年，首次辦理本競賽。", 0), ("全國科學園區邁入第40年，竹科管理局特別舉辦機器人競賽。", 0), ("人工智慧大學聯盟邁入第3年，本次競賽由聯盟主辦。", 0), ("評審長王教授已是第10年擔任競賽評審。", 0),
    ("主辦單位已連續辦理10年機器人推廣。", 0), ("本競賽今年已邁入第5年。", 2), ("主辦單位表示，這項競賽已連續舉辦10年。", 2),
])
def test_what_is_in_its_nth_year(line, want):
    assert recurrence(BING, f"{B.format('')}{line}\n報名截止：2027年1月31日")[0] == want


# ---- 很長的網頁 ----

@pytest.mark.parametrize("make", [
    lambda n: "一、說明會\n報名時間：2027/1/15\n" * n, lambda n: "\n".join(f"甲乙{i}場\n2027/{i % 12 + 1}/{i % 28 + 1}\n報名截止" for i in range(n)),
    lambda n: V.format(" annual") + "".join(f"The regional round {i} of the challenge was held in Boston on May {i % 28 + 1}, 2026.\n" for i in range(n // 3)), lambda n: "恭喜得獎！" * n + "\n2026/5/20",
], ids=["說明會", "場次", "辦過", "恭喜"])
def test_long_pages_do_not_get_slow(as_of, make):
    as_of(*NOW)
    from contest_radar.dates import find_event, results_out

    def clock(n):
        text, t = make(n), time.process_time()
        find_deadline(text), find_event(text), results_out(text, VEXIL)
        return time.process_time() - t
    clock(100)
    assert clock(2400) < 2.5
