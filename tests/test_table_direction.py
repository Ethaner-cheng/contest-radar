"""時程表的日期在標籤上面還是下面、哪些日期是刊登日：讀錯會把還能報名的競賽列成已截止。今天固定是 2026-12-28。"""
import itertools

import pytest

from tests.test_layouts import state, wrong  # noqa: F401

BOT, ZOR = "2027甲乙機器人競賽", "Zorvex Robotics Challenge 2027"
ZH, EN = "歡迎全國大專院校學生參加", "Open to all university students"
OPEN = "可報名 2027-01-15"
FOOT = ["", "回上頁", "聯絡人\n王小姐", "圖書館閉館公告\n2026/11/20"]
FOOT_MORE = ["友善列印", "上一則", "分享", "電話：02-1234-5678", "地址：台北市甲乙路1號"]
FOOT_EN = ["", "Back to list", "Share", "Phone: 02 1234 5678", "All rights reserved"]


def table(rows, first):
    """rows 是（項目, 日期）；first 是「項目」或「日期」寫在前面。"""
    return "\n".join(f"{a}\n{b}" if first == "項目" else f"{b}\n{a}" for a, b in rows)


def pages(name, tops, heads, tables, feet):
    return [(name, "\n".join(x for x in (top.format(n=name), head, t, foot) if x)) for top, head, t, foot in itertools.product(tops, heads, tables, feet)]


TOPS = ["最新消息\n{d}\n{{n}}\n" + ZH, "{{n}}\n" + ZH + "\n發布日期\n{d}", "{{n}}\n發布日期：{d}\n發布單位：機械系", "{d}\n{{n}}", "恭喜本系同學榮獲第10屆競賽金牌\n2026/4/2\n{{n}}\n" + ZH, "{{n}}\n" + ZH]
TOPS = [t.format(d=d) for t, d in zip(TOPS, itertools.cycle(("2026-12-10", "2026/12/2")))]
TOPS_EN = ["News\nDecember 2, 2026\n{n}\n" + EN, "{n}\n" + EN + "\nEvent date\nMarch 6, 2027", "{n}\n" + EN]


def test_label_first_under_the_day_it_was_posted(state):
    """標題上面有刊登日、舊消息的日期或活動日期：表格的第一項仍然是「報名截止」。"""
    zh = [table(rows, "項目") for rows in ([("報名截止", "2027/1/15")], [("報名截止", "2027/1/15"), ("決賽", "2027/3/20")], [("開始報名", "2026/12/1"), ("報名截止", "2027/1/15"), ("隊伍報到", "2027/3/20")])]
    en = [table(rows, "項目") for rows in ([("Registration deadline", "January 15, 2027"), ("Finals", "March 6, 2027")], [("Team formation", "December 1, 2026"), ("Registration deadline", "January 15, 2027"), ("Demo day", "March 6, 2027")])]
    assert not wrong(state, pages(BOT, TOPS, ["", "重要日期", "競賽期程", "關鍵日期"], zh, FOOT) + pages(BOT, TOPS[:1], [""], zh, FOOT_MORE) + pages(ZOR, TOPS_EN, ["Important Dates", "Key dates"], en, FOOT_EN), OPEN)


def test_date_first_under_a_heading(state):
    """標題底下就是日期的，日期在前。最後一項寫著地點、網站也一樣。"""
    zh = [table(rows, "日期") for rows in ([("報名截止", "2027/1/15"), ("決賽", "2027/3/20")], [("公告簡章", "2026/12/1"), ("報名截止", "2027/1/15"), ("頒獎典禮（地點：甲乙大樓）", "2027/3/6")],
                                          [("開始報名", "2026/12/1"), ("報名截止", "2027/1/15"), ("正式賽", "2027/3/6")], [("開始報名", "2026/12/1"), ("報名截止", "2027/1/15"), ("結果公布於官網", "2027/4/6")],
                                          [("開始報名", "2026/12/1"), ("報名截止", "2027/1/15"), ("隊伍報到", "2027/3/20")])]
    en = [table(rows, "日期") for rows in ([("Registration deadline", "January 15, 2027"), ("Finals", "March 6, 2027")], [("Team formation", "December 1, 2026"), ("Registration deadline", "January 15, 2027"), ("Demo day", "March 6, 2027")])]
    assert not wrong(state, pages(BOT, TOPS[1::2], ["重要日期", "六、競賽期程", "報名期程", "關鍵日期", "一、報名"], zh, FOOT) + pages(BOT, TOPS[:1], ["重要日期"], zh, FOOT_MORE) + pages(ZOR, TOPS_EN, ["Important Dates", "Key dates"], en, FOOT_EN), OPEN)
    assert state(BOT, f"{BOT}\n{ZH}\n一、報名\n2027/1/15\n報名截止\n更新日期\n2026/12/20") == OPEN


def test_first_row_says_entries_open(state):
    """第一項是「簡章公告，開放報名」「第五屆報名開始」：那是表格裡的項目，不是標題。"""
    first = ["簡章公告，開放報名", "第五屆報名開始", "報名表單開放", "公布競賽辦法，開始報名", "競賽網站上線，開放報名", "徵件辦法公告，開始收件", "2027報名開始"]
    body = [table([(x, "2026/12/1"), ("報名截止", "2027/1/15"), ("決賽", "2027/3/6")], "項目") for x in first]
    assert not wrong(state, pages(BOT, ["{n}\n" + ZH], ["", "競賽時程", "競賽期程", "徵件期程", "重要時間"], body, ["", "回上頁"]), OPEN)
    # 上面寫的是整場競賽的消息標題，表格仍是日期在前
    body = [table([("簡章公告", "2026/12/1"), ("報名截止", "2027/1/15"), ("決賽", "2027/3/6")], "日期")]
    assert not wrong(state, pages(BOT, ["{n}\n" + ZH], ["競賽簡章", "第五屆甲乙機器人競賽", "2027甲乙盃開始報名", "報名網站"], body, ["", "回上頁"]), OPEN)


def test_other_news_below_the_table(state):
    """表格下面接著別的公告，日期不照先後、或寫法不同（表格沒寫年份、公告有寫）：公告的標題不是表格的最後一項。"""
    news = ["甲乙大學圖書館閉館公告\n2026/11/20\n丙丁系演講\n2026/11/18", "Library closed for the holidays\nNovember 20, 2026"]
    zh = [table([("開始報名", "12月1日"), ("報名截止", "1月15日"), (x, "3月20日")], "項目") for x in ("決賽", "隊伍報到")]
    assert not wrong(state, pages(BOT, ["2026-12-20\n{n}", "{n}\n2026-12-20", "恭喜本系同學榮獲第10屆競賽金牌\n2026/4/2\n{n}\n" + ZH], [""], zh, news[:1]), "可報名 2027-01-15")
    en = [table(rows, "項目") for rows in ([("Registration deadline", "January 15, 2027")], [("Submission deadline", "January 15, 2027"), ("Site setup", "March 20, 2027")])]
    assert not wrong(state, pages(ZOR, ["{n}\nDecember 2, 2026", "News\nDecember 2, 2026\n{n}\n" + EN], [""], en + ["January 15, 2027\nRegistration deadline"], news[1:]), OPEN)


def test_last_row_without_a_day(state):
    """最後一項寫「另行公告」「TBA」：那是還沒定的日期，標籤仍在前面。"""
    zh = [table([("報名截止", "2027/1/15"), ("決賽", "2027/3/20"), ("公布結果", x)], "項目") for x in ("另行公告", "另行通知", "待公布", "擇期公告")]
    en = [table([("Registration deadline", "January 15, 2027"), ("Finals", "March 6, 2027"), ("Winners announced", x)], "項目") for x in ("TBA", "To be announced")]
    assert not wrong(state, pages(BOT, TOPS, ["", "重要日期"], zh, ["", "回上頁"]) + pages(ZOR, TOPS_EN, ["Key dates"], en, ["", "Share"]), OPEN)


@pytest.mark.parametrize("said, want", [
    ("即日起受理報名", "可報名"), ("報名至額滿為止", "可報名"), ("名額有限，額滿截止", "可報名"), ("報名期限請見簡章", "可報名"), ("甲乙機器人競賽報名截止日請見簡章", "可報名"), ("報名截止日另行公告", "可報名"), ("報名尚未截止", "可報名"), ("高中組尚未截止", "可報名"),
    ("報名截止日期尚未公布", "可報名"), ("報名至額滿為止\n收件截止\n2027/1/15", OPEN)])
def test_sentence_under_the_day_it_was_posted(state, said, want):
    """「2026-12-10／即日起受理報名」：上面那個日期是刊登日，這句話沒有說是哪一天。"""
    assert not wrong(state, [(BOT, f"{BOT}\n{x}\n{said}\n{ZH}") for x in ("發布日期\n2026-12-10", "2026-12-10", "2026/12/10")], want)
    if "\n" not in said:
        assert not wrong(state, [(BOT, f"{BOT}\n{x}{said}\n{ZH}") for x in ("2026-12-10 | ", "[2026-12-10] ")], want)


def test_event_day_above_a_sentence_about_entries(state):
    assert state(BOT, f"{BOT}\n{ZH}\n比賽日期\n2027/3/6\n名額有限，額滿截止\n報名費用：500元") == "可報名"
    assert state(ZOR, f"{ZOR}\n{EN}\nSaturday, March 6, 2027\n9:00 AM - 5:00 PM\nRegistration closes when full\nSubmit by January 15, 2027") == OPEN


def test_one_row_with_the_date_first(state):
    """只有一列、日期在前的，仍要讀到那一天；過了就是已截止。"""
    assert not wrong(state, [(BOT, f"{BOT}\n{ZH}\n{x}") for x in ("2027/1/15\n報名截止", "2027/1/15 | 報名截止", "2027/1/15\n線上報名截止")] + [(ZOR, f"{ZOR}\n{EN}\nJanuary 15, 2027\nRegistration deadline")], OPEN)
    assert state(BOT, f"{BOT}\n{ZH}\n2026/12/10\n報名截止") == "已截止 2026-12-10"


@pytest.mark.parametrize("title, posted, body, want", [
    (BOT + "即日起報名", ("發布日期：2026-12-10", "更新日期：2026/12/10", "最後更新時間：2026/12/10 10:00"), ZH, "可報名"),
    (BOT + "，1月15日報名截止", ("發布日期：2026-12-10", "最後更新時間：2026/12/10 10:00"), ZH, "可報名"),
    (ZOR + ": Submission deadline extended", ("Posted on December 10, 2026", "Updated: December 10, 2026", "Published December 10, 2026"), EN + ".\nThe deadline to register is January 15, 2027.", OPEN)])
def test_day_of_posting_under_a_headline(state, title, posted, body, want):
    """標題寫著「即日起報名」，下一行是發布日期。"""
    read = [state(title, f"{title}\n{x}\n{body}") for x in posted]
    assert all(r.startswith(want) for r in read), read


def test_new_deadline_on_the_line_below(state):
    """「12/15 – 報名截止」的下一行寫新的日期。"""
    said = ["New deadline: January 15, 2027", "Now extended to January 15, 2027", "Extended to January 15, 2027", "\nNew deadline: January 15, 2027", "NEW: January 15, 2027"]
    assert not wrong(state, [(ZOR, f"{ZOR}\n{EN}.\nKey dates\nDecember 15, 2026 – Registration Deadline\n{x}\nMay 17, 2027 - Winners announced") for x in said], OPEN)
    said = ["新截止日：2027/1/15", "改為2027/1/15", "延長至2027/1/15", "新的截止日期：2027/1/15"]
    assert not wrong(state, [(BOT, f"{BOT}\n{ZH}\n重要日期\n2026/12/15｜報名截止\n{x}\n2027/3/6｜決賽") for x in said], OPEN)
    # 改的是比賽日期，不是報名
    assert not wrong(state, [(BOT, f"{BOT}\n{ZH}\n報名截止：2027/1/15，{x}2027/3/6") for x in ("比賽日期延至", "比賽日期改為", "活動時間改為", "決賽改至")]
                     + [(BOT, f"{BOT}\n{ZH}\n2027/1/15｜報名截止\n決賽日期：2027/3/1\n改為2027/3/6")], OPEN)
    # 下一列說的是別的事：仍是 12/15
    assert state(ZOR, f"{ZOR}\n{EN}.\nKey dates\nDecember 15, 2026 – Registration Deadline\nJanuary 15, 2027 – Final event") == "已截止 2026-12-15"
    assert state(BOT, f"{BOT}\n{ZH}\n重要日期\n2026/12/15｜報名截止\n說明會延至2027/1/15\n2027/3/6｜決賽") == "已截止 2026-12-15"


def test_notice_about_a_period(state):
    """「報名期間延長公告：12/1~1/15」：後面是一段期間，截止日是最後一天。只有一個過去日期的才是刊登日。"""
    zh = [f"{label}{word}{gap}2026/12/1~2027/1/15" for label in ("報名期間", "報名時間", "徵件期間") for word in ("公告", "延長公告", "通知") for gap in ("：", "\n", " ")]
    assert not wrong(state, [(BOT, f"{BOT}\n{ZH}\n{x}\n決賽：2027/3/6") for x in zh] + [(ZOR, f"{ZOR}\n{EN}\nRegistration period reminder\nDecember 1, 2026 - January 15, 2027")], OPEN)
    assert not wrong(state, [(BOT, f"{BOT}\n{ZH}\n報名截止公告\n2026-12-20"), (ZOR, f"{ZOR}\n{EN}\nRegistration closes soon\nDecember 20, 2026")], "可報名")


def test_coach_signs_the_team_up(state):
    """「Team/Coach registration deadline」：教練替隊伍報名，就是隊伍的截止日。"""
    who = ["Team/Coach", "Team & Coach", "Team and mentor", "Coach", "Team Leader & Mentor", "Team/mentor"]
    head = f"{ZOR}\nHigh school and university teams\n"
    assert not wrong(state, [(ZOR, f"{head}{w} registration deadline{gap}January 15, 2027\nFinals: March 6, 2027") for w in who for gap in (": ", "\n", " is ")], OPEN)
    others = ["Volunteer", "Judge and mentor", "Coach", "Mentor"]
    assert not wrong(state, [(ZOR, f"{head}{w} registration deadline: February 20, 2027\nTeam registration deadline: January 15, 2027\nFinals: March 6, 2027") for w in others], OPEN)
    assert state(ZOR, f"{head}Volunteer registration deadline: January 15, 2027\nFinals: March 6, 2027") == "可報名"


def test_final_of_an_earlier_edition_gives_no_year(state):
    """報名沒寫年份時用決賽推算；決賽是往屆的，或推出來截止在決賽之後，就不推。"""
    period = "線上報名 12月1日至1月31日"
    assert state(BOT, f"{BOT}\n{period}\n2025年得獎名單\n金牌 某某科技大學\n決賽日期 2025/12/20") == "可報名"
    assert state("甲乙機器人競賽", f"甲乙機器人競賽\n{ZH}\n{period}\n決賽日期 2026/12/20").startswith("可報名")
    assert state(BOT, f"{BOT}\n{period}\n決賽日期 2027/3/20") == "可報名 2027-01-31"
    assert state(BOT, f"{BOT}\n12月31日\n報名截止\n2025/2/20\n決賽") != "已截止 2024-12-31"


def test_words_that_only_look_like_page_furniture(state):
    """「Full paper」的 full 不是額滿；「分享會」「人氣票選」是競賽的項目，不是「分享」按鈕。"""
    en = [table([("Full paper submission deadline", "January 15, 2027"), ("Finals", "March 6, 2027")], first) for first in ("項目", "日期")]
    assert not wrong(state, pages(ZOR, ["{n}\n" + EN], ["Important Dates"], en, FOOT_EN[:2]) + pages(ZOR, ["{n}\nDecember 10, 2026"], ["Important Dates"], en[:1], FOOT_EN[:2]), OPEN)
    assert not wrong(state, [(ZOR, f"{ZOR}\n{EN}\n{x}") for x in ("January 15, 2027 | Full paper submission deadline", "January 15, 2027\nFull paper submission deadline")], OPEN)
    zh = [table([("公告簡章", "2026/12/1"), ("報名截止", "2027/1/15"), (x, "2027/3/6")], "日期") for x in ("人氣票選", "得獎分享會", "分享會", "備取公告", "人氣獎投票")]
    assert not wrong(state, pages(BOT, ["{n}\n" + ZH], ["", "競賽時程"], zh, ["", "回上頁"]), OPEN)


def test_extension_written_as_from_one_day_to_another(state):
    """「報名時間／由 12/20 延長至 1/15」：說的是報名，寫在上一行。"""
    zh = [f"{a}{b}\n由2026/12/20延長至2027/1/15{c}" for a in ("報名時間", "徵件期間", "收件期限") for b in ("", "公告", "異動公告：", "（延長）") for c in ("", "\n決賽：2027/3/6")]
    assert not wrong(state, [(BOT, f"{BOT}\n{ZH}\n{x}") for x in zh], OPEN)


def test_field_below_a_table_with_the_dates_first(state):
    """日期在前的表格下面接著「決賽日期／2027/3/6」：那一天是決賽的，不是「報名截止」的。"""
    more = ["決賽日期\n2027/3/6", "決賽\n2027/3/6", "比賽時間\n2027/3/6\n比賽地點\n甲乙大學", "競賽時程\n決賽\n2027/3/6\n頒獎\n2027/3/20", "得獎公告\n公布日期\n2027/3/6"]
    assert not wrong(state, [(BOT, f"{BOT}\n{ZH}\n{top}2026/12/1\n簡章公告\n2027/1/15\n{label}\n{x}") for top in ("", "活動資訊\n", "發布日期：2026-12-05\n") for label in ("報名截止", "收件截止", "報名截止日期") for x in more], OPEN)


def test_posted_day_beside_a_sentence_on_the_same_line(state):
    """「[2026-12-10] 報名截止倒數」：方括號裡的是刊登日。「2026/12/10 截止，額滿提前截止」說的才是那一天。"""
    said = ["報名截止倒數", "甲乙機器人競賽報名截止倒數計時", "線上報名至額滿截止", "額滿即截止", "受理報名期間", "報名截止日請見簡章", "報名尚未截止", "收件還沒截止", "報名截止日期尚未公布"]
    assert not wrong(state, [(BOT, f"{BOT}\n{x.format(s)}\n{ZH}") for s in said for x in ("2026-12-10 {}", "[2026-12-10] {}", "2026.12.10 {}", "2026-12-10\n{}", "2026-12-10 | {}")], "可報名")
    gone = ["2026/12/10 截止，額滿提前截止", "2026/12/10 報名截止，額滿為止", "2026/12/10 前報名，額滿截止", "2026/12/10 報名截止（詳見簡章）", "2026/12/10 截止報名"]
    assert not wrong(state, [(BOT, f"{BOT}\n{ZH}\n{x}") for x in gone], "已截止 2026-12-10")


def test_english_sentence_that_names_no_day(state):
    """「March 6, 2027／Registration deadline coming」：上面是比賽日，這句話沒說是哪一天。"""
    said = ["Registration deadline coming", "Entry deadline: rolling", "Registration closes 24 hours before the event", "Submission due date on website", "Register by the deadline", "Registration has not closed yet", "Submission deadline not yet announced"]
    tops = ["March 6, 2027", "Posted\nDecember 10, 2026", "Date\nMarch 6, 2027", "Dec 10, 2026"]
    assert not wrong(state, [(ZOR, f"{ZOR}\n{EN}\n{t}{gap}{s}\nTaipei, Taiwan") for t in tops for s in said for gap in ("\n", " ", " | ")], "可報名")
    assert not wrong(state, [(ZOR, f"{ZOR}\n{EN}\n{t}\n{s}\n{x}") for t in tops for s in said for x in ("Deadline\nJanuary 15, 2027", "Submit by January 15, 2027")], OPEN)
    assert not wrong(state, [(ZOR, f"{ZOR}\n{EN}\nJanuary 15, 2027{gap}{s}") for gap in ("\n", " | ", " - ") for s in ("Registration deadline", "Registration closes", "Submissions due", "Submission deadline for all teams")], OPEN)


def test_final_registration_deadline(state):
    """早鳥、一般、最後三段報名：以最後一段為準。「Finals」「Finalists」是決賽，不算。"""
    three = "Early registration deadline: December 1, 2026\nRegular registration deadline: December 15, 2026\nFinal registration deadline: January 15, 2027"
    assert not wrong(state, [(ZOR, f"{ZOR}\n{EN}\n{x}") for x in (three, "Final registration deadline: January 15, 2027", "Final entry deadline\nJanuary 15, 2027", "January 15, 2027 | Final application deadline")], OPEN)
    assert not wrong(state, [(ZOR, f"{ZOR}\n{EN}\n{x} registration deadline: February 20, 2027") for x in ("Finals", "Finalists", "Final round")], "可報名")


def test_end_of_the_application_period(state):
    """「15 January 2027: end of application period」是截止日；後面「deadline for sending Work Package sheet」是錄取後的事。"""
    rows = "7 December 2026: beginning of application period\n{}: end of application period\n15 February 2027: deadline for sending Work Package sheet\n15 March 2027: deadline for sending first progress report"
    assert not wrong(state, [(ZOR, f"{ZOR}\n{EN}\nSchedule:\n{rows.format(x)}") for x in ("15 January 2027", "15\nJanuary 2027")], OPEN)


def test_changed_to_something_that_is_not_a_day(state):
    """「每校從一隊改至最多兩隊。」下一行是另一則公告的刊登日。"""
    assert not wrong(state, [(BOT, f"{BOT}\n{ZH}\n報名資格更新\n報名隊伍每校從一隊{x}\n2026/12/19\n報名專區上線") for x in ("改至最多兩隊。", "改為兩隊。", "調整為最多三隊")], "可報名")


def test_last_rows_that_look_like_headings(state):
    """日期在前、最後一項是「獎項公布」「資格審查」；第一個日期上面是「歡迎…參加」。"""
    zh = [table([(a, "2026/12/1"), (b, "2027/1/15"), (c, "2027/3/6")], "日期") for a in ("簡章公告", "題目下載", "競賽主題公布") for b in ("報名截止日期", "投稿截止日", "報名截止時間", "報名截止") for c in ("獎項公布", "資格審查", "書面審查")]
    assert not wrong(state, pages(BOT, ["{n}\n" + ZH], [""], zh, ["", "附件下載", "參賽資格\n全國大專院校在學學生"]), OPEN)


def test_heading_above_the_only_date_is_not_its_label(state):
    """「重要日期／2027/1/15／報名截止／23:59」：上面那行是整張表的標題，不是這個日期自己的名稱。"""
    en = [(ZOR, f"{ZOR}\n{EN}\n{h}\nJanuary 15, 2027\n{x}\n{t}") for h in ("Important Dates", "Key dates", "Upcoming Dates") for x in ("Registration deadline", "Paper Submission Deadline", "Submission deadline")
          for t in ("11:59 P.M. JST\nThe challenge is open to all.", "Prizes")]
    zh = [(BOT, f"{BOT}\n{ZH}\n{h}\n2027/1/15\n{x}\n{t}") for h in ("重要日期", "重要時間", "競賽時程") for x in ("報名截止", "作品收件截止", "論文投稿截止") for t in ("23:59", "參賽資格")]
    assert not wrong(state, en + zh, OPEN)


def test_heading_in_simplified_chinese(state):
    """簡體網頁的「赛程安排」「时间表」也是表格的標題：下面是日期在前，1/20 截止後不能改讀成 1/31。"""
    rows = "2026-12-01\n报名开放\n2027-01-01\n线上赛开赛\n2027-01-20 23:59\n报名截止\n2027-01-31 23:59\n作品提交截止\n2027-03-20\n南京线下赛\nQ&A\n参赛是否收费？"
    for day, want in (((2026, 12, 28), "可報名 2027-01-20"), ((2027, 1, 20), "可報名 2027-01-20"), ((2027, 1, 25), "已截止 2027-01-20")):
        assert not wrong(state, [(ZOR, f"{ZOR}\n{EN}\n线上黑客松，免费参赛。\n赛事公告\n报名将于 2026 年 12 月 1 日开放\n2026-11-07\n{h}\n{rows}", day) for h in ("赛程安排", "时间表", "时程", "重要时间")], want)


def test_extension_below_a_period_whose_label_is_on_its_own_line(state):
    """「報名日期／2026/12/1 ~ 2027/1/5／（延長至 2027/1/15）」：說的是報名，寫在期間的上一行。延長的是展期時不算。"""
    zh = [f"{a}\n{b}\n{c}" for a in ("報名日期", "報名時間", "徵件期間", "線上報名及繳件時間")
          for b in ("2026/12/1 ~ 2027/1/5", "2026/12/1\n–\n2027/1/5", "2026年12月1日(二)至2027年1月5日(二)止", "即日起至2027/1/5")
          for c in ("（延長至 2027/1/15）\n比賽日期\n2027/3/6", "延長至\n2027/1/15\n報名費\n每隊500元", "延長至2027/1/15\n決賽\n2027/3/6")]
    en = [f"{a}\nDecember 1, 2026 – January 5, 2027{b}\nFinals\nMarch 6, 2027" for a in ("Registration", "Registration period", "Application period", "Submission period")
          for b in (", extended to January 15, 2027", "\n(extended to January 15, 2027)", "\nExtended until\nJanuary 15, 2027")]
    assert not wrong(state, [(BOT, f"{BOT}\n{ZH}\n{x}") for x in zh] + [(ZOR, f"{ZOR}\n{EN}\n{x}") for x in en], OPEN)
    show = [f"報名截止：2027/1/15\n{a}\n2027/3/1 ~ 2027/3/20\n（延長至 2027/3/31）" for a in ("展覽期間", "作品展出日期", "活動日期", "競賽日期", "營隊報名優惠住宿期間")]
    assert not wrong(state, [(BOT, f"{BOT}\n{ZH}\n{x}") for x in show], OPEN)


def test_simplified_timetable_reads_like_a_traditional_one(state):
    """簡體網頁的「颁奖典礼」「获奖名单公布」也是時程表的項目：和繁體的一樣，看得出日期在標籤的上面還是下面。"""
    for first in ("項目", "日期"):
        rows = [table([("报名开始", "2026/12/1"), (label, "2027/1/15"), ("决赛", "2027/3/6"), (last, "2027/3/20")], first)
                for label in ("报名截止", "作品提交截止", "报名截止时间") for last in ("颁奖典礼", "获奖名单公布", "总决赛暨颁奖")]
        assert not wrong(state, pages("2027甲乙智能机器人黑客松", ["发布日期：2026-12-10\n{n}\n欢迎全国大学生参加", "{n}\n欢迎全国大学生参加"], ["", "赛程安排", "重要时间"], rows, ["", "联系我们", "返回列表"]), OPEN)


def test_early_bird_extension_does_not_replace_the_deadline(state):
    """延長的是早鳥或優惠：之後仍可報名，一般報名的截止日才算。"""
    early = ["早鳥報名期間：2026/12/1~2026/12/20（延長至2027/1/5）", "早鳥報名\n2026/12/1 ~ 2026/12/20\n（延長至 2027/1/5）", "報名費優惠延長至2027/1/5", "早鳥優惠價\n即日起至2026/12/20\n延長至2027/1/5",
             "Early bird registration: December 1 – December 20, 2026 (extended to January 5, 2027)"]
    late = ["一般報名期間：2027/1/6~2027/1/15", "報名截止日期：2027/1/15", "報名截止：2027年1月15日(五)"]
    assert not wrong(state, [(BOT, f"{BOT}\n{ZH}\n{a}\n{b}\n決賽：2027/3/6", d) for a in early for b in late for d in ((2026, 12, 28), (2027, 1, 10))], OPEN)
    both = ["早鳥報名至2026/12/20截止，一般報名延長至2027/1/15", "早鳥報名已截止，報名期限延長至2027/1/15"]
    assert not wrong(state, [(BOT, f"{BOT}\n{ZH}\n{x}") for x in both], OPEN)


def test_early_bird_period_is_not_the_deadline(state):
    """「早鳥報名期間：12/1~12/20」過了，一般報名還開著。只寫了早鳥的，才用早鳥的日期。"""
    early = ["早鳥報名期間：2026/12/1~2026/12/20", "早鳥報名期間\n2026/12/1 ~ 2026/12/20", "早鳥優惠報名時間：2026/12/1 至 2026/12/20", "早鳥報名日期 | 2026/12/1~2026/12/20", "Early bird registration period: December 1, 2026 – December 20, 2026", "Early registration period\nDecember 1, 2026 – December 20, 2026"]
    late = ["一般報名期間：2026/12/21~2027/1/15", "報名截止日期：2027/1/15", "一般報名時間\n2026/12/21 ~ 2027/1/15", "Regular registration period: December 21, 2026 – January 15, 2027"]
    assert not wrong(state, [(BOT, f"{BOT}\n{ZH}\n{x}\n決賽：2027/3/6") for a in early for b in late for x in (f"{a}\n{b}", f"{b}\n{a}")], OPEN)
    assert not wrong(state, [(BOT, f"{BOT}\n{ZH}\n{x}\n決賽：2027/3/6") for x in ("報名期間（含早鳥）：2026/12/1~2027/1/15", "早鳥報名期間：2026/12/21~2027/1/15")], OPEN)


def test_field_name_in_a_table_with_the_dates_first(state):
    """「2027/1/15／報名截止時間／2027/3/6／決賽」：標籤像欄位名稱，但整張表都是日期在前。只有一個欄位的資料卡仍是日期在後。"""
    rows = [table([("報名開始", "2026/12/1"), (x, "2027/1/15"), ("決賽", "2027/3/6"), ("頒獎典禮", "2027/3/20")], first) for x in ("報名截止時間", "報名截止日期", "收件期限") for first in ("項目", "日期")]
    assert not wrong(state, pages(BOT, ["{n}\n" + ZH], ["競賽時程"], rows, ["", "回上頁"]), OPEN)
    assert not wrong(state, [(BOT, f"{BOT}\n2026-12-05\n{x}\n2027/1/15\n決賽") for x in ("報名截止時間", "報名截止日期", "報名期限", "收件期限")], OPEN)
    more = ["2026-12-05\n報名截止時間\n2027/1/15\n決賽時間\n2027/3/6", "競賽時程\n2026/12/5\n報名截止時間\n2027/1/15\n決賽時間\n2027/3/6\n頒獎典禮", "2026-12-05\n報名時間\n2026/12/1 ~ 2027/1/15\n決賽時間\n2027/3/6\n頒獎典禮"]
    assert not wrong(state, [(BOT, f"{BOT}\n{x}") for x in more], OPEN)


def test_extension_right_after_the_deadline_whatever_it_is_called(state):
    """「作品繳交期限：2027/1/5（延長至2027/1/15）」：讀到的截止日後面緊接著延長，就用延長後的；寫成箭頭也一樣。"""
    zh = [f"{a}{b}" for a in ("作品繳交期限：", "作品上傳時間：2026/12/1 ~ ", "企劃書繳交截止日：", "報名截止：") for b in ("2027/1/5（延長至2027/1/15）", "2027/1/5，延長至 2027/1/15", "2027/1/5(二) 17:00止，現已延長至2027/1/15", "2027/1/5\n延長至\n2027/1/15")]
    zh += ["作品繳交期限\n2026/12/1 ~ 2027/1/5\n（延長至 2027/1/15）", "報名截止日期：2027/1/5 → 2027/1/15", "報名期間：2026/12/1 → 2027/1/15", "作品繳交期限：2027/1/5 ➔ 2027/1/15"]
    assert not wrong(state, [(BOT, f"{BOT}\n{ZH}\n{x}\n決賽：2027/3/6") for x in zh], OPEN)
    en = ["Submission deadline: January 5, 2027 (extended to January 15, 2027)", "Project upload deadline: January 5, 2027, now extended until January 15, 2027"]
    assert not wrong(state, [(ZOR, f"{ZOR}\n{EN}\n{x}\nFinals: March 6, 2027") for x in en], OPEN)
    # 箭頭串起不同階段、延長的是展覽：截止日不變
    other = ["報名截止 2027/1/15 → 初賽 2027/2/1 → 決賽 2027/3/6", "報名截止：2027/1/15\n作品展出：2027/3/1 ~ 2027/3/20（延長至2027/3/31）", "報名截止：2027/1/15（說明會延期至2027/1/20）"]
    assert not wrong(state, [(BOT, f"{BOT}\n{ZH}\n{x}") for x in other], OPEN)


def test_early_bird_row_under_a_column_of_periods(state):
    """「階段 | 報名期間／早鳥 | 12/1 ~ 12/20／一般 | 12/21 ~ 1/15」：早鳥剛過、又看不出一般的截止日時，不列成已截止；過了很久的才算辦完。"""
    page = f"{BOT}\n{ZH}\n階段 | 報名期間 | 費用\n早鳥 | 2026/12/1 ~ 2026/12/20 | 500元\n一般 | 2026/12/21 ~ 2027/1/15 | 800元\n決賽 | 2027/3/6"
    assert state(BOT, page) in ("可報名", OPEN)
    only = [f"{BOT}\n{ZH}\n{x}" for x in ("早鳥報名截止：2026/12/20", "早鳥優惠至2026/12/20止", "報名時間：早鳥 2026/12/1 ~ 2026/12/20")]
    assert not wrong(state, [(BOT, x) for x in only], "可報名")
    assert all(state(BOT, x, (2027, 9, 1)) != "可報名" for x in only)
    assert state(BOT, f"{BOT}\n{ZH}\n早鳥及一般報名截止：2027/1/15\n作品繳交截止：2027/2/20") == OPEN
