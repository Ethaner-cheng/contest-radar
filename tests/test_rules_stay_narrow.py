"""每一條規則只管它該管的寫法：為了讀懂一種寫法而加的規則，不可以把別種寫法讀錯。今天多半是 2026-12-28，名稱皆為虛構。"""
import pytest

from contest_radar.models import RawItem
from contest_radar.net import html_to_text
from contest_radar.pipeline import from_rules
from tests.test_layouts import state, wrong  # noqa: F401
from tests.test_still_open import finished

BOT, ZOR = "2027甲乙機器人競賽", "Zorvex Robotics Challenge 2027"
ZH, EN = "歡迎全國大專校院學生參加\n", "Open to all university students\n"
NOW, LATER = (2026, 12, 28), (2027, 1, 20)
OPEN, SHUT, OVER = "可報名 2027-01-15", "已截止 2027-01-15", "已截止 2026-12-20"
DEPT = "國立丙丁大學機械工程學系"


# ---- 截止日 ----

@pytest.mark.parametrize("day", [(2026, 12, 10), NOW, (2027, 1, 10)])
def test_changing_something_else_is_not_a_new_deadline(state, day):
    """「報名費調整為」「比賽日期改為」「開放報名時間調整為」：改的不是截止日。"""
    said = ["報名人數上限調整為5人（2026/12/22更新）", "開放報名時間調整為2027/1/5上午10時。", "報名費調整為500元，請於2027/2/5前補繳差額。", "每校報名隊數上限由3隊調整為5隊\n2027/1/5 更新",
            "報名系統維護時間調整為2027/1/6 00:00~06:00。", "請已報名之隊伍注意：比賽日期由2027/3/6(六)改為2027/3/13(六)。", "報名截止日不變，決賽日期由2027/3/6調整為2027/3/13。", "報名資料補件期限改為2027/2/5",
            "報名時間調整為2027/1/5起。", "報名時間調整為2027/1/5(二)上午10時起"]
    assert not wrong(state, [(BOT, f"{BOT}\n{ZH}{x}\n報名截止：2027/1/31", day) for x in said], "可報名 2027-01-31")
    moved = ["報名截止時間調整為2027/1/31", "報名截止日由2027/1/15改為2027/1/31", "報名期限變更為2027/1/31", "作品收件日期由2027/1/15(五)修正為2027/1/31(日)", "報名時間改至2027/1/31", "因應疫情，報名截止日期改為 2027/1/31"]
    assert not wrong(state, [(BOT, f"{BOT}\n{ZH}報名截止：2027/1/15\n{x}", day) for x in moved], "可報名 2027-01-31")


@pytest.mark.parametrize("day", [NOW, (2027, 1, 10), LATER])
def test_closing_day_below_its_date(state, day):
    """日期在前的時程表，「報名截止日」和「報名截止」一樣，說的是上面那天。"""
    labels = ["報名截止日", "報名截止日期", "報名截止時間", "投稿截止日", "收件截止日", "徵件截止日期", "收件截止時間"]
    assert not wrong(state, [(BOT, f"{BOT}\n{top}2026/12/20\n{x}\n2027/1/15\n決賽{more}", day) for x in labels for top in ("", "活動時程\n", ZH) for more in ("", "\n2027/2/10\n頒獎典禮\n聯絡人：王小姐")], OVER)
    assert state(BOT, f"{BOT}\n2026/12/20\n早鳥截止日\n2027/1/31\n報名截止日\n2027/3/6\n決賽", (2027, 2, 15)) == "已截止 2027-01-31"


@pytest.mark.parametrize("day", [NOW, (2027, 1, 10), (2027, 2, 15)])
def test_last_row_above_an_older_news_item(state, day):
    """日期在前的表格，最後一項是「結果公布」，下面接著另一則較早的消息。"""
    rows = "2026/12/20\n報名截止\n2027/1/15\n決賽\n2027/2/20\n"
    lasts, news = ("結果公布", "公布結果", "公布晉級隊伍", "交流會", "海外參訪"), ("2026/12/22 更新", "2026/12/25\n圖書館寒假開放時間公告", "2026/12/25\n圖書館寒假開放時間公告\n聯絡人：王小姐")
    assert not wrong(state, [(BOT, f"{BOT}\n{top}{rows}{last}\n{x}", day) for top in ("", "2026/11/1\n開始報名\n") for last in lasts for x in news], OVER)
    # 標籤在前的表格，下面那一行是主辦單位、附件或另一則消息的標題
    label_first = [f"{BOT}\n2026/12/5\n報名截止\n2027/1/15\n決賽\n2027/3/6\n{x}\n2026/12/22" for x in ("主辦單位：甲乙學會", "附件下載", "最新消息", "相關公告", "圖書館寒假開放時間公告")]
    assert not wrong(state, [(BOT, x) for x in label_first], OPEN)


def test_last_row_before_another_notice(state):
    """「2027/2/10／收件截止時間／校內公告／2026/12/26」：整張表日期在前，下面那天是另一則公告的。"""
    for top in ("重要日期", "活動時程", f"{ZH}競賽時程"):
        page = f"{BOT}\n{top}\n2027/1/2\n開始報名時間\n2027/1/23\n入圍公布時間\n2027/2/10\n作品收件截止時間"
        assert not wrong(state, [(BOT, f"{page}{end}") for end in ("\n校內公告\n2026/12/26", "\n最新消息\n2026/12/20", "\n回上頁", "")], "可報名 2027-02-10")
    # 標籤在前的表，日期照樣在後面
    assert not wrong(state, [(BOT, f"{BOT}\n重要日期\n開始報名時間\n2027/1/2\n作品收件截止時間\n2027/2/10\n入圍公布時間\n2027/3/23{end}") for end in ("\n校內公告\n2026/12/26", "")], "可報名 2027-02-10")


@pytest.mark.parametrize("label", ["開始報名時間", "開始報名日期", "開放報名時間", "開放線上報名日期", "起始報名日期", "開始收件時間", "開放徵件日期"])
def test_when_registration_starts_is_not_when_it_ends(state, label):
    """「開始報名時間：1/2」寫的是開始的日子，不能一到那天就列成已截止。寫了「至」「止」或期間的才是截止日。"""
    for mark in ("：", "\n", "： "):
        assert not wrong(state, [(BOT, f"{BOT}\n{ZH}{top}{label}{mark}2027/1/2{end}\n報名截止時間{mark}2027/2/10") for top in ("", "重要日期\n") for end in ("", "(六)", " 09:00")], "可報名 2027-02-10")
        assert "2027-01-02" not in state(BOT, f"{BOT}\n{ZH}{label}{mark}2027/1/2\n決賽時間{mark}2027/3/20")
        assert not wrong(state, [(BOT, f"{BOT}\n{ZH}{label}{mark}{day}\n決賽時間{mark}2027/3/20") for day in ("即日起至2027/1/15", "2027/1/2~2027/1/15", "2027/1/2至2027/1/15止", "至2027/1/15", "2027/1/15前")], OPEN)


def test_two_rows_without_a_year(state):
    """「競賽時程／1月31日／報名期限／3月20日／決賽」：標題底下直接就是日期，沒寫年份也看得出是日期在前。"""
    rows = [(BOT, f"{BOT}\n{top}{head}\n1月31日\n{x}\n3月20日\n決賽{end}") for top in ("2026/12/2\n", "2026-12-20\n" + ZH, "發布日期：2026-12-20\n") for head in ("重要日期", "競賽時程") for x in ("報名期限", "報名截止", "報名截止日期") for end in ("", "\n回上頁", "\n聯絡我們")]
    assert not wrong(state, rows, "可報名 2027-01-31")
    assert not wrong(state, [(BOT, f"{BOT}\n2026/12/2\n競賽時程\n報名期限\n1月31日\n決賽\n3月20日{end}") for end in ("", "\n回上頁")], "可報名 2027-01-31")


@pytest.mark.parametrize("day", [NOW, (2027, 1, 10), LATER])
def test_schedule_whose_rows_are_out_of_order(state, day):
    """「日期／內容」開頭的表格，中間有一項的日期往回跳：上面那天仍是報名截止。"""
    rows = "2026/12/1\n開放報名\n2026/12/20\n報名截止\n2027/4/14\n公布晉級隊伍\n2027/3/19~5/15\n線上培訓\n2027/5/18\n決賽\n聯絡我們"
    simple = "2026/12/1\n开放报名\n2026/12/20\n报名截止\n2027/4/14\n公布晋级队伍\n2027/3/19~5/15\n线上培训\n2027/5/18\n决赛\n联系我们"
    assert not wrong(state, [(BOT, f"{BOT}\n{ZH}日期\n內容\n{rows}", day), (BOT, f"{BOT}\n{ZH}日期\n内容\n{simple}", day)], OVER)


@pytest.mark.parametrize("day", [(2026, 12, 21), NOW, (2027, 1, 10)])
def test_date_first_when_the_last_row_is_unusual(state, day):
    """名稱下面直接就是日期在前的表格，最後一項寫著少見的活動：截止日剛過，不能改讀下一項的日期。"""
    zh = [f"{BOT}\n{top}2026/12/20\n報名截止\n2027/1/15\n初賽\n2027/2/26\n{last}" for top in ("", ZH) for last in ("交流會", "海外參訪", "產業媒合", "決賽\n2027/4/10\n獎品寄送\n聯絡人：王小姐")]
    en = [f"{ZOR}\n{EN}November 1, 2026\nRegistration opens\nDecember 20, 2026\nRegistration closes\nJanuary 15, 2027\nShortlisted teams announced\nMarch 6, 2027\nPrize distribution"]
    assert not wrong(state, [(BOT, x, day) for x in zh] + [(ZOR, x, day) for x in en], OVER)


def test_closing_early_when_full_is_only_a_remark(state):
    """「報名截止（額滿為止）」同一行寫著日期：就是那一天。"""
    rows = ["2026/11/1 開始報名\n2026/12/20 報名截止（額滿為止）", "2026/11/1 開始報名\n2026/12/20 報名截止、額滿為止\n2027/1/15 初賽", "2026/12/20 報名截止 額滿即止\n2027/1/15 初賽", "重要日期\n2026/11/1 開始報名\n2026/12/20 報名截止/額滿為止\n2027/1/15 決賽"]
    rows += [f"2026/11/1 開始報名\n2026/12/20 報名截止{x}\n2027/1/15 初賽\n2027/2/20 決賽" for x in (" 詳見簡章", "，詳見簡章", " | 詳見簡章", " 請見報名簡章", "（若額滿則提前截止）", "（名額有限，額滿即截止）", " 名額有限 額滿為止", " 額滿提前截止")]
    rows += [f"2026/12/20 收件截止 詳見簡章\n比賽地點：甲乙大學", "重要日期\n2026/11/1\n開始報名\n2026/12/20\n報名截止 額滿提前截止\n2027/4/6\n決賽\n比賽地點：甲乙大學"]
    assert not wrong(state, [(BOT, f"{BOT}\n{ZH}{x}", day) for x in rows for day in (NOW, LATER)], OVER)
    assert state(ZOR, f"{ZOR}\n{EN}November 1, 2026 – Registration opens\nDecember 20, 2026 – Registration closes (or when full)\nJanuary 15, 2027 – Finals") == OVER
    more = [f"November 1, 2026 – Registration opens\nDecember 20, 2026 {x}\nJanuary 15, 2027 – Semifinals\nMarch 6, 2027 – Finals" for x in ("– Registration deadline (see website)", "– Submission deadline (see rules)", "– Registration closes. See the rules for details.", "| Registration closes | See website for details", "– Registration deadline – see website for details")]
    assert not wrong(state, [(ZOR, f"{ZOR}\n{EN}{x}") for x in more], OVER)
    ahead = ["2027/1/15：報名截止 額滿提前截止", "報名截止倒數\n2027/1/15 23:59\n決賽：2027/3/6", "報名截止倒數\n18 天 05 時 32 分\n2027/1/15 23:59"]
    said = ["Registration closes one week before the event, on January 15, 2027.", "Registration closes when all spots are full, or on January 15, 2027, whichever comes first.", "Submissions are due on our website by Friday, January 15, 2027."]
    assert not wrong(state, [(BOT, f"{BOT}\n{ZH}{x}") for x in ahead] + [(ZOR, f"{ZOR}\n{EN}{x}") for x in said], OPEN)


def test_countdown_that_has_run_out(state):
    """「報名截止倒數／2027/1/15 23:59」寫了幾點，就是截止的時刻，過了就是截止了。沒寫幾點的可能是刊登日。"""
    zh, en = ["報名截止倒數\n2027/1/15 23:59\n決賽：2027/3/6", "報名截止倒數\n18 天 05 時 32 分\n2027/1/15 23:59\n決賽：2027/3/6"], ["Countdown to submission deadline\nJanuary 15, 2027 11:59 PM\nFinals: March 6, 2027"]
    for day, want in ((NOW, OPEN), (LATER, SHUT)):
        assert not wrong(state, [(BOT, f"{BOT}\n{ZH}{x}", day) for x in zh] + [(ZOR, f"{ZOR}\n{EN}{x}", day) for x in en], want)
    assert state(BOT, f"{BOT}\n{ZH}2026/12/20\n報名截止倒數\n18 天 05 時 32 分") == "可報名"


def test_arrow_to_the_next_item(state):
    """「報名截止 1/15 → 3/6 決賽」的箭頭是下一個項目；「報名截止：12/20 → 1/15」才是延後。"""
    for day, want in ((NOW, OPEN), (LATER, SHUT)):
        assert not wrong(state, [(BOT, f"{BOT}\n{ZH}賽程\n報名截止 2027/1/15 → 2027/3/6 {x}", day) for x in ("決賽", "初賽", "公布名單", "頒獎典禮")], want)
    assert state(BOT, f"{BOT}\n{ZH}報名截止：2026/12/20 → 2027/1/15\n決賽：2027/3/6") == OPEN


def test_early_in_the_line_above_is_not_the_label(state):
    """「提供早鳥優惠／報名截止：1/15」「Open to early-stage startups／Application deadline」：早鳥、early 說的是別的事。"""
    zh = ["報名費：每隊500元，提供早鳥優惠\n報名截止：2027/1/15\n決賽：2027/3/6", "票種：一般票、早鳥票\n報名截止：2027/1/15\n決賽：2027/3/6", "費用：早鳥 500 元\n報名截止：2027/1/15", "本次不提供早鳥優惠\n報名截止：2027/1/15",
          "早鳥已額滿，報名至2027/1/15", "無早鳥優惠，報名截止日：2027/1/15", "早鳥優惠已結束，報名截止日：2027/1/15", "重要日期\n2026.12.5：早鳥報名截止\n2027.1.15：正式報名截止"]
    en = ["Seats are limited, so register early\nRegistration closes January 15, 2027\nFinals March 6, 2027", "Open to students and early-career researchers\nRegistration closes January 15, 2027", "Register early! Registration closes January 15, 2027",
          "Early-stage startup application deadline: January 15, 2027", "Early Childhood Education category deadline: January 15, 2027", "Early bird sold out – registration closes January 15, 2027",
          "Open to early-stage startups\nApplication deadline: January 15, 2027\nVideo submission deadline: February 20, 2027"]
    for day, want in ((NOW, OPEN), (LATER, SHUT)):
        assert not wrong(state, [(BOT, f"{BOT}\n{ZH}{x}", day) for x in zh] + [(ZOR, f"{ZOR}\n{EN}{x}", day) for x in en], want)
    assert not wrong(state, [(BOT, f"{BOT}\n{ZH}{x}") for x in ("早鳥已截止，一般報名至 2026/12/20", "早鳥已截止，一般報名至 2026/12/20\n報名費：每隊 500 元")], OVER)


def test_early_bird_of_an_event_that_is_over(state):
    """只寫了早鳥的截止日，但活動本身也辦完了：不是還能報名。"""
    held = ["2026/12/12(六) 甲乙大學體育館\n早鳥報名截止：2026/11/15\n每隊 3 至 5 人", "活動地點：甲乙大學\n早鳥報名截止：2026/11/15\n一般報名截止另行公告\n12/12 開幕 2026/12/12"]
    assert not [x for x in held if not state(BOT, f"{BOT}\n{ZH}{x}").startswith(("已截止", "已結束"))]
    assert state(ZOR, f"{ZOR}\n{EN}Saturday, December 12, 2026 at Foo University\nEarly bird registration deadline: November 15, 2026\nTeams of up to four students build a prototype in 24 hours.").startswith(("已截止", "已結束"))
    three = "Key Dates\nEarly Bird Deadline\nDecember 20, 2026\nRegular Deadline\nJanuary 15, 2027\nFinal Deadline\nJanuary 31, 2027\nWinners announced: March 6, 2027"
    assert state(ZOR, f"{ZOR}\n{EN}{three}").startswith("可報名") and state(ZOR, f"{ZOR}\n{EN}{three}", (2027, 2, 15)).startswith("已截止")
    still = ["早鳥報名截止：2026/12/20\n一般報名：2026/12/21 起\n決賽另行公告", "早鳥報名截止：2026/12/20\n最後更新：2026/12/22", "2026/12/22 更新\n早鳥報名截止：2026/12/20", "早鳥報名截止：2026/12/20\n線上說明會：2026/12/22\n決賽：2027/3/6"]
    assert not [x for x in still if not state(BOT, f"{BOT}\n{ZH}{x}").startswith("可報名")]
    rows = "重要時程\n早鳥報名截止 2026/11/15\n黑客松 2026/12/12\n頒獎典禮 2026/12/13"
    assert state("2026 甲乙校園黑客松", f"2026 甲乙校園黑客松\n{ZH}{rows}").startswith("已截止")
    assert state(BOT, f"{BOT}\n{ZH}早鳥報名截止 2026/12/20\n決賽 2027/3/6").startswith("可報名")


def test_updated_beside_the_label(state):
    """「報名截止（更新）：1/15」「deadline (updated)」說的是截止日改過了；「更新日期」「Last updated」才是刊登日。"""
    zh = ["報名截止（更新）：2027/1/15", "報名截止日期（更新）：2027/1/15", "報名截止日期已更新為2027年1月15日", "報名截止日更新：2027/1/15", "報名截止（已更新）\n2027/1/15", "報名截止（更新）：2027/1/15\n作品繳交截止：2027/3/1"]
    en = ["Submission deadline (updated): January 15, 2027", "The registration deadline has been updated to January 15, 2027.", "Submission deadline updated to January 15, 2027", "Submission deadline - Updated!\nJanuary 15, 2027"]
    for day, want in ((NOW, OPEN), (LATER, SHUT)):
        assert not wrong(state, [(BOT, f"{BOT}\n{ZH}{x}", day) for x in zh] + [(ZOR, f"{ZOR}\n{EN}{x}", day) for x in en], want)
    posted = [(BOT, f"{BOT}\n{ZH}報名截止\n{x}2026/12/10") for x in ("發布日期：", "更新日期：", "最後更新：", "最近更新 ")] + [(ZOR, f"{ZOR}\n{EN}Registration deadline\n{x} December 10, 2026") for x in ("Last updated:", "Posted on", "Updated on", "Published")]
    assert not wrong(state, posted, "可報名")


# ---- 辦完了沒有 ----

@pytest.mark.parametrize("said", ["Don't miss out! Registration for 2027 is now open.", "Couldn't make it? Registration for the 2027 challenge is open.", "Don't have a team? Registration for the spring challenge is open to individuals.",
                                  "Don't miss out: registration for 2027 is now open.", "Didn't get a spot? Registration for 2027 is now open.", "Not signed up? Register now!", "Why not register now?", "Don't forget to register now."])
def test_greeting_before_the_call(state, said):
    """「Don't miss out! Registration is open」：前一句的 don't 不是「沒有開放」。"""
    past = "The 2026 challenge was held on October 17, 2026.\n"
    assert state("Zorvex Student Challenge", f"Zorvex Student Challenge\n{past}{said}").startswith("可報名")
    assert not finished(state, [("Zorvex Student Challenge", f"Zorvex Student Challenge\n{past}{x}") for x in ("We aren't accepting applications.", "Registration is no longer open; we are not accepting applications.")])


def test_words_that_do_not_mean_entries_are_open(state):
    """授權條款的「不限時間、次數」、當天的報到與場地開放時間、消息列表上去年的「報名時間延長公告」，都不是還在收件。"""
    name = "第5屆甲乙機器人大賽"
    zh = [f"{name}\n2026.10.05\n{name}得獎名單\n2026.06.16\n報名時間延長公告"]
    zh += [f"{name}\n2026.10.05\n{name}得獎名單\n{x}" for x in ("得獎作品授權主辦單位不限時間、次數使用。", "領獎方式會以電子郵件聯繫，敬請留意。", "成果展即將登場", "競賽的多樣性體現在參賽學生的不同學習階段。")]
    en = ["Teams of students solve an open-ended design problem in 48 hours.", "Each school may register a team of up to four students.", "Division: Open", "Category: Open", "Award ceremony date TBD",
          "The platform will remain open for eight hours during the contest.", "Teams may submit questions any time.", "Registration begins in the lobby at 8 a.m.", "Late registration until 9 a.m. at the front desk.", "Registration is available at the front desk from 8 a.m.",
          "Submit Now (Closed)\nThe exhibition hall and registration will open at 8 a.m.", "The exhibition hall and registration will open at 8 a.m."]
    held = "The challenge was held in person on September 19, 2026 at Foo University.\n"
    assert not finished(state, [(name, x) for x in zh] + [("Zorvex Student Challenge", f"Zorvex Student Challenge\n{held}{x}") for x in en])
    still = [(name, f"{name}\n2026.10.05\n{name}得獎名單\n2026.12.16\n下一屆報名時間延長公告"), ("Zorvex Student Challenge", f"Zorvex Student Challenge\n{held}Division: Open\nRegistration for the 2027 season is open.")]
    assert not [x for x in still if not state(*x).startswith("可報名")]


def test_part_of_the_name_is_not_a_part_of_the_contest(state):
    """名稱裡本來就有「北區」「LOGO徵選」「第12回」「Summer」：那份名單就是整場的，不是只公布一部分。"""
    zh = ["第十屆北區跨校機械工程專題製作競賽", "第3屆甲乙機械工程學會LOGO徵選", "財政部南區國稅局第8屆租稅程式設計競賽", "第12回甲乙全國學生機械設計獎"]
    assert not finished(state, [(n, f"{n}\n{n}得獎名單\n2026-09-10", day) for n in zh for day in (NOW, (2027, 2, 15))] + [("Zorvex 2026 Summer Robotics Hackathon", "Zorvex 2026 Summer Robotics Hackathon\nZorvex 2026 Summer Robotics Hackathon Winners Announcement\nSeptember 10, 2026")])
    assert state("第10屆甲乙機械設計競賽", "第10屆甲乙機械設計競賽\n北區初賽得獎名單\n2026-09-10").startswith("可報名")
    office = [("第8屆租稅程式設計競賽", f"第8屆租稅程式設計競賽\n{x}第8屆租稅程式設計競賽得獎名單\n2026-09-10\n第一名 甲乙大學 王小明") for x in ("財政部南區國稅局", "北區水資源局", "經濟部中區辦公室")]
    assert not finished(state, [(*x, day) for x in office for day in (NOW, (2027, 2, 15))])


def test_rules_after_an_old_list_of_winners(state):
    """得獎名單公布半年了，頁面上只剩「How to register a team」這種報名規定：辦完了。隨時受理的才是還開著。"""
    rules = "Zorvex Student Challenge\nWinners were announced on June 1, 2026.\n{}\nEach school may enter up to three teams of four students."
    assert not finished(state, [("Zorvex Student Challenge", rules.format(x), day) for x in ("How to register a team", "Schools can register a team of four.", "How to sign up your team") for day in (NOW, (2027, 2, 15))])
    assert state("甲乙校園黑客松", "甲乙校園黑客松\n得獎名單公告\n2026-08-10\n第一名 甲乙大學 王小明\n報名不停止，隨時受理。").startswith("可報名")
    assert state("甲乙校園黑客松", "甲乙校園黑客松\n問卷回饋得獎名單已於 8 月 10 日公布\n簡章下載 2026-08-10\n每隊 3 至 5 人，請填寫表單參加。").startswith("可報名")


def test_list_published_in_july_of_the_same_school_year(state):
    """114 學年度到隔年七月底才結束：2026 年 7 月公布的就是這一屆的名單。"""
    name = "114學年度甲乙機械專題製作競賽"
    assert not finished(state, [(name, f"{name}\n{name}得獎名單\n{x}2026-07-{d}", day) for x in ("公告日期：", "發布日期：", "頒獎典禮：") for d in ("03", "24") for day in (NOW, (2027, 2, 15))])


def test_next_season_after_the_last_one(state):
    """「感謝參與 2026 秋季黑客松，春季黑客松即將展開」：過完的是秋季，春季的快開始了。"""
    name = "甲乙校園黑客松"
    won = f"{name}\n得獎名單公告\n2026-10-20\n第一名 甲乙大學 王小明\n"
    assert state(name, f"{won}感謝參與 2026 秋季黑客松，春季黑客松即將展開，敬請期待！").startswith("可報名")
    assert not finished(state, [(name, f"{won}2026 秋季賽主題搶先公開，秋季黑客松即將展開！")])


def test_briefing_for_the_winners(state):
    """公布名單以後辦給得獎者的說明會，不是下一屆的說明會。"""
    name = "第5屆甲乙程式設計競賽"
    said = ["得獎團隊輔導說明會", "得獎隊伍出國行前說明會", "領獎說明會", "入選團隊說明會"]
    assert not finished(state, [(name, f"{name}\n2026.09.05\n{x}\n2026.08.10\n{name}得獎名單") for x in said])


@pytest.mark.parametrize("day", [NOW, (2027, 2, 15)])
def test_see_you_next_year(state, day):
    """半年前寫的「圓滿落幕，明年再見」：這一屆辦完了，不能列成可報名。"""
    pages = [("甲乙盃機器人競賽", "甲乙盃機器人競賽\n發布日期：2026-05-20\n甲乙盃機器人競賽已圓滿落幕，明年再見！"), ("Zorvex Robotics Challenge", "Zorvex Robotics Challenge\nPosted on May 20, 2026\nThank you to all participants of the robotics challenge. See you next year!"),
             ("Zorvex Robotics Challenge", "Zorvex Robotics Challenge\nPosted on May 20, 2026\nRegistration fees are non-refundable and can only be transferred to the next edition.")]
    assert not finished(state, [(*p, day) for p in pages])


# ---- 劃掉的字 ----

def html_state(state, title, body, day=NOW):
    return state(title, html_to_text(f"<title>{title}</title><main><p>{title}</p><p>{ZH if '賽' in title else EN}</p>{body}</main>")[1], day)


def test_crossed_out_day_without_a_new_one(state):
    """過期的截止日常被劃掉，旁邊沒寫新的日期：還是要讀，才知道已經截止。寫了新日期的才不算數。"""
    gone = ["<p><s>報名截止日期：2026年12月15日</s></p>", "<p><s>報名截止日期：2026年12月15日</s></p><p>決賽日期：2027年3月6日</p>", "<table><tr><td>報名截止</td><td><s>2026年12月15日</s></td></tr><tr><td>初賽</td><td>2027年1月20日</td></tr></table>",
            "<p><del>報名截止日期：2026年12月15日</del>（已額滿）</p>", "<ul><li><span style='text-decoration: line-through'>報名截止：2026年12月15日</span></li><li>決賽：2027年1月20日</li></ul>"]
    assert not [x for x in gone if html_state(state, BOT, x) != "已截止 2026-12-15"]
    assert html_state(state, ZOR, "<ul><li><s>Submission deadline: December 15, 2026</s></li><li>Final round: March 10, 2027</li></ul>") == "已截止 2026-12-15"
    new = ["<p>報名截止：<s>2026/12/15</s> 2027/1/15</p>", "<p><s>報名截止：2026/12/15</s></p><p>報名截止：2027/1/15</p>", "<table><tr><td>報名截止</td><td><s>2026/12/15</s></td><td>2027/1/15</td></tr></table>", "<p>報名截止：<s>2026/12/15</s></p><p>延長至2027/1/15</p>",
           "<p>報名截止：<s>2026/12/15</s><br>2027/1/15</p>", "<ul><li>報名截止：<s>2026/12/15</s> <b>2027/1/15</b></li><li>決賽：2027/3/6</li></ul>"]
    assert not [(x, got) for x in new if (got := html_state(state, BOT, x)) != OPEN]
    assert html_state(state, ZOR, "<li><del>Submission deadline: December 15, 2026</del> Extended to January 15, 2027</li>") == OPEN
    assert html_state(state, BOT, "<p><s>第一梯次報名：2026年12月1日至12月15日</s></p><p>第二梯次報名：2027年1月1日至1月31日</p>") == "可報名 2027-01-31"


# ---- 名稱 ----

def read(title, text, named):
    c = from_rules(RawItem("web", "https://www.jia.example.org/news/1", title), title, text, named)
    return c and (c.name, str(c.deadline or ""))


@pytest.mark.parametrize("named", [False, True])
def test_name_beside_other_words(as_of, named):
    """標題只寫「最新消息」「活動報名」時，名稱要從內文找，不能拿到半句話，也不能整場不見。"""
    as_of(*NOW)
    want, end = ("2027甲乙盃機械設計競賽", "2027-01-31"), "\n報名截止日期：2027年1月31日"
    for title, text in [("最新消息", "最新消息\n感謝各界踴躍參與，2027甲乙盃機械設計競賽報名延長至2027年1月31日！"), (DEPT, f"{DEPT}\n2027甲乙盃機械設計競賽（感謝甲乙協會贊助支持）{end}"),
                        ("活動報名", f"活動報名\n請詳閱主辦單位公告之競賽簡章。{end}\n© 2027甲乙盃機械設計競賽"), ("活動報名", f"活動報名\n凡完成報名者，即視為已閱讀、瞭解並同意遵守本簡章及主辦單位公告之相關競賽規定。{end}\n© 2027 甲乙盃機械設計競賽"),
                        ("競賽規則", f"競賽規則\n凡報名參賽之團隊，即視同同意遵守主辦單位所訂之競賽辦法。{end}\n2027甲乙盃機械設計競賽"), ("最新消息", f"最新消息\n為鼓勵學生參加校外專業競賽，特此公告。{end}\n2027甲乙盃機械設計競賽"),
                        ("最新消息", f"最新消息\n請各班同學踴躍參加校內外各項競賽。{end}\n2027甲乙盃機械設計競賽"), ("最新消息", f"最新消息\n為鼓勵學生參加全國性及國際性競賽，轉知下列活動。\n2027甲乙盃機械設計競賽{end}"),
                        ("最新消息", f"最新消息\n為培育人才，甲乙協會舉辦智慧設計競賽。\n2027甲乙盃機械設計競賽{end}")]:
        got = read(title, text, named)
        assert got and got[1] == want[1] and got[0].replace(" ", "").startswith(want[0]), (title, text[:60], got)
    got = read("最新消息", f"最新消息\n首屆甲乙黑客松圓滿落幕，2027第二屆甲乙黑客松即日起開放報名！\n歡迎全國大專校院學生組隊參加。{end}", named)
    assert got and "第二屆甲乙黑客松" in got[0] and "首屆" not in got[0] and got[1] == want[1], got


@pytest.mark.parametrize("title, menu, name", [
    ("本屆競賽資訊", "本屆競賽資訊\n歷年競賽資料\n甲乙電子設計創意競賽\n本屆競賽資訊", "甲乙電子設計創意競賽"), ("最新消息", "首頁\n歷屆競賽成果\n甲乙大專院校智慧機械設計競賽\n最新消息", "甲乙大專院校智慧機械設計競賽"),
    ("最新消息", "首頁\n歷屆比賽成果\n2027甲乙大專院校智慧機械設計競賽官方網站\n最新消息", "2027甲乙大專院校智慧機械設計競賽"), ("News", "Home\nPast Competitions\nZorvex Robot Olympiad Challenge\nNews", "Zorvex Robot Olympiad Challenge"),
    *(("本屆競賽資訊", f"本屆競賽資訊\n{x}\n全國電子設計創意競賽\n本屆競賽資訊", "全國電子設計創意競賽") for x in ("國際競賽專區", "大專組競賽辦法", "校內競賽報名", "歷年競賽資料"))])
def test_name_on_the_line_above_the_page_title(as_of, title, menu, name):
    """選單的上一層就是名稱，沒寫年份也一樣；「歷年競賽資料」不是名稱。"""
    as_of(*NOW)
    end = "\n報名截止日期：2027年4月30日\n歡迎機械與電子相關科系學生組隊參加。" if "競賽" in title + name else "\nRegistration deadline: April 30, 2027\nDesign and build an autonomous robot."
    got = read(title, menu + end, False)
    assert got and got[0].startswith(name) and got[1] == "2027-04-30", got


def test_section_headings_are_not_the_name(as_of):
    """首頁上的「競賽最新消息」「競賽媒體報導」「競賽影片」都是區塊標題，後面寫的才是名稱。"""
    as_of(*NOW)
    got = read("首頁", "首頁\n競賽最新消息\n競賽媒體報導\n社群動態與競賽影片\n觀看更多競賽影片\n2027第31屆甲乙資訊應用服務創新競賽\n報名截止日期：2027年1月31日", False)
    assert got and "甲乙資訊應用服務創新競賽" in got[0] and got[1] == "2027-01-31", got


@pytest.mark.parametrize("named", [False, True])
def test_news_about_our_own_students(as_of, named):
    """系所網頁寫的是誰得了獎、誰去參賽或當評審：不是一場可以報名的競賽。"""
    as_of(*NOW)
    won = "狂賀！本系學生榮獲2026甲乙無人飛機創意設計競賽亞軍\n"
    pages = [won + x for x in ("本次競賽「2026甲乙無人飛機創意設計競賽」由甲乙航空學會主辦，共有26隊參加。", "該競賽為「第8屆甲乙無人飛機創意設計競賽」，由甲乙學會主辦。", "比賽地點：2026甲乙無人飛機創意設計競賽會場（嘉義）")]
    pages += ["本系學生參加2026甲乙智慧機械創新競賽，獲金牌、銀牌及佳作各1件", "本系學生參加2026甲乙智慧機械創新競賽 金牌、銀牌及佳作各1名\n指導老師：王小明教授", "2026甲乙智慧機械創新競賽 本系成績：金牌、銀牌各1名",
              "賀！本系學生榮獲金牌\n為培育智慧機械人才，甲乙協會每年舉辦智慧機械設計競賽，今年共有120隊參加。", "本隊將代表臺灣參加「2027甲乙國際無人飛機設計競賽」。", "本系張大明教授受邀擔任「2026甲乙無人飛機設計競賽」評審",
              "本中心參與2026甲乙智慧機械創新競賽展出\n指導老師：王小明教授", "本校機器人社參加「2026甲乙機器人競賽」，展現創意與實力。\n參賽學生：李小華、陳小美", "本校參加2026甲乙智慧機械創新競賽獲冠軍、佳作共2隊\n指導老師：王小明教授"]
    assert not [(x[-60:], got) for x in pages if (got := read(DEPT, f"{DEPT}\n{x}", named))]
    called = ["歡迎參加甲乙協會智慧機械設計競賽。\n報名截止日期：2027年1月31日", "本中心與甲乙協會共同辦理「2027甲乙智慧機械設計競賽」\n報名截止日期：2027年1月31日"]
    assert all((got := read(DEPT, f"{DEPT}\n{x}", named)) and "智慧機械設計競賽" in got[0] for x in called)
