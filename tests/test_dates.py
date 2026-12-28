from datetime import date, timedelta

import pytest

from contest_radar.dates import edition, deadline_hint, find_dates, find_deadline, find_event, find_rounds, latest_year, published, verify_quote
from contest_radar.models import RawItem
from contest_radar.pipeline import from_rules, read_deadline


@pytest.mark.parametrize("text,want", [
    ("報名截止：2027年1月15日", date(2027, 1, 15)),
    ("設計稿競圖徵件日期：即日起至116年1月15日(五)17:00止", date(2027, 1, 15)),
    ("報名時間：2026/12/01 ~ 2027/02/28", date(2027, 2, 28)),
    ("報名期間:115年12月1日(一)至116年1月31日(六)止", date(2027, 1, 31)),
    ("報名期間：2026年12月20日至1月10日", date(2027, 1, 10)),
    ("2026年12月1日開放報名，12月31日截止", date(2026, 12, 31)),
    ("決賽 2027/5/1，報名截止 3月1日", date(2027, 3, 1)),
    ("Registration deadline: January 15, 2027. Finals on May 1, 2027", date(2027, 1, 15)),
    ("Submissions due 3 March 2027", date(2027, 3, 3)),
    ("請於 2027.03.05 前完成報名", date(2027, 3, 5)),
    ("決賽日期：2027/5/1。報名截止日 2027/3/1", date(2027, 3, 1)),
    ("Apply by Feb 9th, 2027", date(2027, 2, 9)),
    ("報名截止:２０２７／１／１５", date(2027, 1, 15)),
    ("The Stage I proposal deadline has been extended to Wednesday, October 28, 2026.\nGlobal finals submission due: December 4, 2026", date(2026, 10, 28)),
    ("submission deadline 2026/11/2 Shortlist announced. Stage I Submission | Deadline: October 28 17:00, 2026", date(2026, 10, 28)),
    ("初賽繳件|2026年10月28日 17:00 截止。決賽繳件|2026年12月4日截止", date(2026, 10, 28)),
    ("报名截止：2026年10月14日", date(2026, 10, 14)),
])
def test_deadline(text, want):
    got = find_deadline(text)
    assert got and got.value == want


def test_deadline_quote_is_from_text():
    text = "本活動說明。報名截止：2027年1月15日 晚上。其他"
    assert "2027年1月15日" in find_deadline(text).quote


@pytest.mark.parametrize("text", [
    "報名截止：1月15日",           # 沒年份，不猜
    "2027 台灣盃火箭競賽正式啟動。報名11月13日截止。",  # 名稱年份不是截止年份
    "決賽日期 2027/3/1，報名截止 11月30日",             # 活動日之後才截止，不合理
    "決賽日期：2027年5月1日",       # 不是截止日
    "決賽簡報截止：2027年5月1日",
    "x" * 210 + "\n其他正在報名的賽事\n報名截止：2027年1月3日",  # 別場競賽的日期
    "版本 1.2.3 發布",
    "電話 02-2771-2171",
    "",
])
def test_no_guess(text):
    assert find_deadline(text) is None


def test_invalid_date_skipped():
    assert find_dates("2027年2月30日") == []


def test_verify_accepts_real_quote():
    page = "活動時程 報名截止:116年1月15日 (五)"
    assert verify_quote("2027-01-15", "報名截止:116年1月15日", page).value == date(2027, 1, 15)


@pytest.mark.parametrize("value,quote", [
    ("2027-01-16", "報名截止:116年1月15日"),   # 日期與片段不同
    ("2027-01-15", "報名截止:2027年1月15日"),  # 片段不在原文
    ("2027-01-15", ""), (None, "x"), ("soon", "報名截止:116年1月15日"),
])
def test_verify_rejects(value, quote):
    assert verify_quote(value, quote, "活動時程 報名截止:116年1月15日 (五)") is None


def test_latest_year():
    assert latest_year("2024 與 116年 活動") == 2027
    assert latest_year("沒有") is None


def test_hint_keeps_original_words():
    assert "11月13日截止" in deadline_hint("2027 台灣盃火箭競賽。報名11月13日截止。")
    assert deadline_hint("沒有日期") == ""


def test_verify_rejects_guessed_year():
    page = "2027 台灣盃火箭競賽。報名11月13日截止。"
    assert verify_quote("2027-11-13", "報名11月13日截止", page) is None


@pytest.mark.parametrize("text,want", [
    ("報名時間：即日起至額滿為止\n決賽日期：2027/5/20", None),
    ("截止日期：2027/1/15\n得獎名單將於2027/4/1前公布", date(2027, 1, 15)),
    ("徵件時間:9/15~12/23(23:59:59) 初選入圍公布時間:2027/01/12", None),
    ("作品收件\n收件中\n2026-09-15 09:00:00 UTC+08:00\n至\n2026-12-23 23:59:00 UTC+08:00\n首次參加", date(2026, 12, 23)),
    ("作品收件\n收件中\n2026-11-30 11:00:00 UTC-05:00\n至\n2027-01-20 23:59:00 UTC-05:00\n", date(2027, 1, 20)),
    ("網路報名\n即日起 ~ 116年03月02日 16:00\n報名方式\n即日起至115年03月02日16:00前逕至報名網站", date(2027, 3, 2)),
    ("申請日期:自公告日起至2027年1月4日(一)截止 結果公告:2027年1月25日", date(2027, 1, 4)),
    ("徵件時間:2027年3月1日~31日 決選名單公布時間:2027年5月3日", date(2027, 3, 31)),
    ("報名截止：2027/1/15\n熱門競賽\n丙丁獎\n報名截止：2027/2/20", date(2027, 1, 15)),
    ("首頁\n熱門競賽\n甲乙獎\n報名截止：2027/1/15", date(2027, 1, 15)),
    ("x" * 210 + "\n相關活動時程如下\n報名截止：2027/1/15", date(2027, 1, 15)),
])
def test_other_dates_are_not_the_deadline(text, want):
    got = find_deadline(text)
    assert (got and got.value) == want


def test_ai_quote_of_finals_or_footer_is_rejected():
    assert verify_quote("2027-05-20", "決賽日期：2027/5/20", "報名額滿為止\n決賽日期：2027/5/20") is None
    text = "甲乙獎 報名截止：2027/1/15\n其他競賽\n丙丁獎 截止 2027/2/20"
    assert verify_quote("2027-02-20", "丙丁獎 截止 2027/2/20", text) is None


# ---- 國外學會與機構網頁的寫法 ----
@pytest.mark.parametrize("text,want", [
    ("SCHEDULE AND PRIZES PHASE 1: WHITE PAPER SUBMISSIONS Dec 8, 2026 - Dec 28, 2026 Up to 20 Finalists PHASE 2: FIELD EXERCISE EVENT Apr 19, 2027 - Apr 30, 2027 Up to 5 Winners", date(2026, 12, 28)),
    ("Mobile Radar Solutions Submission Dates: Dec 8 - Dec 28, 2026 Winner Announced: Apr 30, 2027", date(2026, 12, 28)),
    ("The deadline for submissions is 1:00 pm (eastern time, US) on Wednesday, March 31, 2027. Winners will be announced no later than April 30, 2027.", date(2027, 3, 31)),
    ("Proposal packages, including a five to seven-page proposal and a two-minute video, are due March 4, 2027. The final design review is June 21-24, 2027.", date(2027, 3, 4)),
    ("How to enter\nMarch 1, 2027 — Notify Prof. A. Zhang of your intent to compete. He will reply with the template.\nApril 1, 2027 — Submit the full paper to a@b.example.", date(2027, 3, 1)),
    ("Indicate interest by filling out this form and emailing Prof. Bo Li at b@c.example by February 16, 2027 . Submit a 4-page paper following the template to Prof. Bo Li by email at b@c.example by March 13, 2027 . Prizes Three winners", date(2027, 2, 16)),
    ("Teams must submit a video by 5 pm ET on Friday, March 5, 2027.", date(2027, 3, 5)),
    ("Answers to questions are posted every month. 2026-2027 Sponsorship Brochure Letter of Intent Submit by October 30, 2026 to join the competition. A video is due by March 23, 2027.", date(2026, 10, 30)),
    ("Letter of Intent Submit by October 30, 2026 to join the competition. Wiring Plan Submit your Wiring Plan by January 7, 2027. Video A video of the aircraft is due by March 23, 2027 . Fly-Off April 6-9, 2027", date(2026, 10, 30)),
    ("Deadlines\nFebruary 1, 2027 – Express interest in participating by email.\nMarch 15, 2027 – Submit the PDF file of the paper.", date(2027, 2, 1)),
])
def test_deadlines_as_societies_write_them(text, want):
    got = find_deadline(text)
    assert got and got.value == want


@pytest.mark.parametrize("text", [
    "Winners must submit the final report by June 30, 2027.",
    "The five selected finalists will send their slides to the committee by May 1, 2027.",
    "Questions about the rules must be submitted by January 5, 2027.",
    "Travel receipts are due March 4, 2027.",
    "PHASE 2: FIELD EXERCISE EVENT Apr 19, 2027 - Apr 30, 2027",
    "News submitted by admin on March 3, 2027",
    "March 1, 2027 — Submission portal opens",
    "The optional pre-registration window closed on November 24, 2026. Register on-site at the show.\nPHASE 1: PRE-REGISTRATION WITH BRAND NEW QUAD CHART SUBMISSION Nov 3, 2026 - Nov 24, 2026",
])
def test_other_due_dates_are_not_entry_deadlines(text):
    assert find_deadline(text) is None


@pytest.mark.parametrize("text,want", [
    ("Dec 8 - Dec 28, 2026", [date(2026, 12, 8), date(2026, 12, 28)]),
    ("Nov 20 – Jan 15, 2027", [date(2026, 11, 20), date(2027, 1, 15)]),
    ("28 June - 1 July 2027", [date(2027, 6, 28), date(2027, 7, 1)]),
    ("12月1日至2027年1月31日", [date(2026, 12, 1), date(2027, 1, 31)]),
    ("Workshop on Dec 8. Results Dec 28, 2026", [date(2026, 12, 28)]),  # 不是同一段期間，不猜
])
def test_year_written_once_at_the_end_of_a_period(text, want):
    assert [f.value for f in find_dates(text)] == want


@pytest.mark.parametrize("text,want", [
    ("About the Event\nDate: Saturday, Feb. 20, 2027 Location: Zolar State University", (date(2027, 2, 20), date(2027, 2, 20))),
    ("Competition dates: April 9-11, 2027\nVenue: Zolar Hall", (date(2027, 4, 9), date(2027, 4, 11))),
    ("Date: March 3, 2027\nPosted by admin", None),  # 只寫 Date 看不出是什麼日期
    ("Award ceremony\nDate: May 3, 2027 Location: Zolar Hall", None),
    # 活動名稱底下單獨一行的期間
    ("Zolar UAS Challenge 2027\n28 June - 1 July 2027\nZMFA Zuckminster, UK", (date(2027, 6, 28), date(2027, 7, 1))),
    ("Design Challenge 2027\nGrand Finals: 8 October 2027, One Zirdcage Walk", (date(2027, 10, 8), date(2027, 10, 8))),
    ("Our sponsors\n1 June - 1 July 2027\nZolar Corp", None),
    ("Zolar Challenge winners\nDec 07, 2026\nArticle", None),  # 單獨一天多半是發布日
])
def test_event_date_with_a_place(text, want):
    assert find_event(text) == want


# ---- 沒寫年份，但寫了星期幾 ----
@pytest.mark.parametrize("text,want", [
    ("【第十一屆(2027)甲乙跨校機械專題競賽】報名日期:即日 起至 12/7 (一) 17:00 截止。【競賽資料繳交】 請於 2027/1/17 (日) 23:59 前繳交", date(2026, 12, 7)),
    ("競賽日期:\n2027/2/26\n(五)\n8:00\n報名日期:即日\n起至\n12/7\n(一)\n17:00\n截止\n線上報名:\n【競賽資料繳交】\n請於\n2027/1/17\n(日)\n23:59\n前繳交競賽資料", date(2026, 12, 7)),
    ("2026 甲乙盃機器人競賽\n報名截止 3/13（五）17:30", date(2026, 3, 13)),
    ("2027 甲乙盃機器人競賽\n報名截止：1月15日 星期五", date(2027, 1, 15)),
    ("2027 Zolar Hackathon. Registration closes Friday, January 15.", date(2027, 1, 15)),
    ("2027 Zolar Hackathon. Registration deadline: 15 Jan (Fri)", date(2027, 1, 15)),
    ("即日起報名至2026/4/2(五)17:30止\n報名截止 4/2 (五)", date(2026, 4, 2)),  # 主辦寫錯星期，以寫明的年份為準
    ("2026 甲乙盃機器人競賽\n報名截止 4/2 (五) 17:30", None),                    # 星期對不上今年或去年，不猜
    ("2027 Zolar Hackathon. Registration closes Monday, January 15.", None),
    ("甲乙盃機器人競賽\n報名截止 3/13（五）17:30", None),                         # 整頁沒有年份
    ("2027 Zolar Hackathon\nRegistration closes January 14\nFriday, January 15 is the kickoff", None),  # 星期屬於下一個日期
])
def test_weekday_tells_the_year(text, want):
    got = find_deadline(text)
    assert (got and got.value) == want


# ---- 系所公告常見的寫法 ----
@pytest.mark.parametrize("text,want", [
    ("五、 線上報名 (審核資格) 即日期至2027/2/1(一) 23:59 (GMT+8) 止，採網路報名，資格審核通過後繳交初賽企劃書至2027/2/ 26(五) 23:59 (GMT+8) 截止收件", date(2027, 2, 1)),
    ("報名：即日起至2027/2/1 23:59 (UTC+8) 截止", date(2027, 2, 1)),
])
def test_deadline_with_a_time_zone(text, want):
    assert (got := find_deadline(text)) and got.value == want


@pytest.mark.parametrize("text, want", [
    ("報名時間:115年4月15日至6月5日", [date(2026, 4, 15), date(2026, 6, 5)]),   # 公告日再晚，同一段期間仍是同一年
    ("報名至6月5日止", [date(2027, 6, 5)]),
])
def test_a_period_keeps_its_own_year(text, want):
    assert [f.value for f in find_dates(text, since=date(2026, 10, 27))] == want


def later(days):
    return date.today() + timedelta(days=days)


def en(d):
    return f"{d:%B} {d.day}"


def test_event_year_tells_the_year_of_the_deadline():
    """「截止 9 月 3 日」沒寫年份，但頁面寫著同一場的活動日期是某年 10 月：截止日是活動前最近的那個 9 月 3 日。"""
    event, due = later(200), later(170)
    text = f"International Zolar Contest\nDeadline for entries receipt is {en(due)}.\nThe contest will be held {en(event)}, {event.year} in Columbus."
    assert read_deadline("International Zolar Contest", text, "https://zsm.example/x").due == due
    text = f"International Zolar Contest\nDeadline for entries receipt is {en(due)}.\nJoin the mailing list."
    assert read_deadline("International Zolar Contest", text, "https://zsm.example/x").due is None


@pytest.mark.parametrize("text, off", [
    ("The Department will not hold a Zolar competition for the 2098–2099 academic year.", True),
    ("There will not be a 2098-2099 round of the Zolar University Prize.", True),
    ("The 2099 Zolar Challenge has been cancelled.", True),
    ("甲乙競賽因故今年停辦一次，敬請見諒。", True),
    ("Late entries will not be accepted. There will be no entry fee for the Zolar Challenge.", False),
    ("If fewer than ten teams register, the workshop will not be held.", False),
    ("已取消報名資格者不得參加甲乙競賽", False),
])
def test_contest_that_is_not_held_this_time(text, off):
    assert read_deadline("Zolar Challenge", f"Zolar Challenge\n{text}\nStudents design a solar car.", "https://z.example/x").closed is off


def test_not_held_once_does_not_hide_the_next_edition():
    text = f"The 2025 Zolar Challenge was cancelled.\nRegistration deadline: {later(40).isoformat()}"
    got = read_deadline("Zolar Challenge", text, "https://z.example/x")
    assert got.due == later(40) and not got.closed


NOTICE = "本系公告\n榮譽事蹟\n{day}\n學術交流\n【轉知】第3屆甲乙材料創新競賽\n鼓勵學生投入材料科學研究，材料工程相關科系皆可參加。詳見官網。"


def test_notice_date_next_to_the_title():
    d = later(-30)
    assert published(NOTICE.format(day=f"{d:%Y.%m.%d}"), title="【轉知】第3屆甲乙材料創新競賽") == d
    assert published(NOTICE.format(day="更新時間未知"), title="【轉知】第3屆甲乙材料創新競賽") is None
    assert published(f"最新消息\n{d:%Y.%m.%d}\n別的公告\n別的公告二\n別的公告三\n【轉知】第3屆甲乙材料創新競賽", title="【轉知】第3屆甲乙材料創新競賽") is None


def test_news_dates_on_a_home_page_are_not_when_the_page_was_posted():
    """首頁的「最新消息」也是標題配日期，但那是各則新聞的日子。"""
    news = "\n".join(f"甲乙盃創意獎{what}\n{later(-d):%Y-%m-%d}\n內容摘要 [...]" for d, what in ((20, " 展現科技創新實力"), (60, " 決賽賽程表"), (100, " 決賽名單通知")))
    text = f"跳至主要內容\n最新消息\n{news}\n報名時間：即日起至6月5日止"
    assert published(text, "https://cup.example.tw/", "甲乙盃創意獎") is None
    # 只有一則新聞也一樣：那一行是新聞標題，不是這一頁的標題
    assert published(f"最新消息\n第24屆甲乙盃創意獎開跑 玩轉晶片開創下一個可能\n{later(-20):%Y-%m-%d}\n內容", "https://cup.example.tw/", "甲乙盃創意獎") is None


@pytest.mark.parametrize("days, name, kept", [
    (-30, "【轉知】甲乙材料創新競賽", True),
    (-220, "【轉知】甲乙材料創新競賽", False),       # 半年前的公告，沒寫日期也看不出每年辦
    (-220, "【轉知】第3屆甲乙材料創新競賽", True),    # 每年辦的留著提醒下一屆
])
def test_old_notice_without_a_deadline(days, name, kept):
    text = NOTICE.format(day=f"{later(days):%Y.%m.%d}").replace("【轉知】第3屆甲乙材料創新競賽", name)
    got = from_rules(RawItem("web", "https://mse.zz.edu.tw/n?id=1", name, via="https://mse.zz.edu.tw/"), "甲乙大學材料系", text)
    assert bool(got) is kept


@pytest.mark.parametrize("text,want", [
    ("The project submission deadline for the Zorro Innovation Challenge has been extended to February 14, 2099.", date(2099, 2, 14)),
    ("The exhibition of all student works has been extended to February 14, 2099.", None),
    ("Submissions are now being judged by our experts. The exhibition has been extended to February 14, 2099.", None),
])
def test_extension_may_name_the_contest_first(text, want):
    got = find_deadline(text)
    assert (got and got.value) == want


@pytest.mark.parametrize("text,want", [
    ("The NEW ZabRat Hackathon! Registration is NOW OPEN! 📅 17 February 2099 📍 ZCL, London Get hands-on", date(2099, 2, 17)),
    ("Zorro Hackathon\n🗓️ 2099/3/5\n📍 甲乙大學", date(2099, 3, 5)),
    ("Zorro Hackathon 📅 17 February 2099 is when results are out", None),           # 沒有地點，不知道是什麼日期
    ("Info session for the Zorro Hackathon 📅 17 February 2099 📍 Room 5", None),    # 說明會
])
def test_date_and_place_marks_are_the_event(text, want):
    got = find_event(text)
    assert (got and got[0]) == want


def test_posting_day_is_found_with_the_short_name_too():
    """第一次讀用的是連結上的整句標題，升級重讀時只剩整理過的名稱，要讀出同一天。"""
    page = "系務消息\n2026.04.16\n學術交流\n【轉知】2026第五屆甲乙麗華海報競賽徵稿-4月24日截止\n繳交時程:\n民國114年4月24日"
    for title in ("【轉知】2026第五屆甲乙麗華海報競賽徵稿-4月24日截止", "2026第五屆甲乙麗華海報競賽"):
        assert published(page, "https://mse.zz.edu.tw/n?id=1", title) == date(2026, 4, 16)
        assert read_deadline(title, page, "https://mse.zz.edu.tw/n?id=1").due == date(2026, 4, 24)


def test_posting_day_is_found_when_the_title_carries_the_site_name():
    """網頁標題多半會加上「– 某某學系」，內文的標題那一行沒有。"""
    page = "網站導覽\n登入\n甲乙基金會辦理「115年丙丁資訊應用競賽」訊息\n2026-08-31\n說明:\n旨揭活動於 8 月 28 日(五)至 9 月 17 日(四)開放報名,並於 10 月 17 日(六)舉辦實機競賽。"
    title = "甲乙基金會辦理「115年丙丁資訊應用競賽」訊息 – 航空太空工程學系"
    assert published(page, "https://www.zz.edu.tw/n?p=1", title) == date(2026, 8, 31)
    assert read_deadline(title, page, "https://www.zz.edu.tw/n?p=1").due == date(2026, 9, 17)


def test_a_menu_word_inside_the_title_does_not_lend_its_date():
    """「資訊應用」只是標題裡的一小段，旁邊的日期不是這則公告的。"""
    page = "資訊應用競賽\n2026-03-02\n歡迎光臨\n系務\n學術\n甲乙基金會辦理「115年丙丁資訊應用競賽」熱烈報名中"
    assert published(page, "", "甲乙基金會辦理「115年丙丁資訊應用競賽」熱烈報名中 – 航空太空工程學系") is None


def test_bold_marks_between_label_and_date_are_ignored():
    """有些公告直接貼上 AI 寫的文字，粗體記號沒有去掉。"""
    assert find_event("▸ **活動日期:**2026年11月7日(六)至11月8日(日),共2日") == (date(2026, 11, 7), date(2026, 11, 8))
    assert find_deadline("**報名截止:** **2027年3月3日**").value == date(2027, 3, 3)


def test_roc_year_prefix_does_not_hide_the_label():
    assert find_event("活動日期:民國115年11月7日(六)至11月8日(日)") == (date(2026, 11, 7), date(2026, 11, 8))
    assert find_event("競賽日期：中華民國 116 年 3 月 6 日") == (date(2027, 3, 6), date(2027, 3, 6))


@pytest.mark.parametrize("text,want", [
    ("旨揭活動於 2027年1月8日(五)至 2 月 17 日(三)開放報名,並於 4 月 17 日(六)舉辦實機競賽", date(2027, 2, 17)),
    ("2027/1/28~2027/3/17 受理報名", date(2027, 3, 17)),
    ("2027年1月5日開放報名", None),                      # 只有起日
    ("錄取者請於 2027年4月1日至4月3日 報名繳費", None),  # 錄取之後的手續
])
def test_a_range_followed_by_open_for_entry_is_the_entry_period(text, want):
    got = find_deadline(text)
    assert (got and got.value) == want


@pytest.mark.parametrize("text,want", [
    ("一、報名申請:\n116年3月16日至116年4月24日\n以線上報名,逾期不予受理。\n二、評選審查:\n116年5月25日起進行", date(2027, 4, 24)),
    ("需提交於115年1月1日至116年4月24日(收件截止日)之間,被接受之期刊論文。\n頒獎典禮:116年6月30日", date(2027, 4, 24)),
    ("116年4月24日(收件截止日)\n2025甲乙科技獎即將於2025年3月17日至4月27日開放報名,得主將獲贈獎金", date(2027, 4, 24)),  # 頁尾的去年新聞
    ("116年4月24日(報名截止後公布名單)", None),
])
def test_deadline_named_in_brackets_or_as_an_application_item(text, want):
    got = find_deadline(text)
    assert (got and got.value) == want


def test_words_pasted_from_a_document_are_joined_before_reading():
    """從 Word 貼上的公告，網頁會把一句話拆成好幾行。"""
    text = "甲乙學會指導、\n丙丁系主辦之「\n2026\n大專生論文競賽」,將於\n2026\n年\n7\n月\n10\n日(五)在工程六館\n隆重舉辦。"
    assert find_event(text) == (date(2026, 7, 10), date(2026, 7, 10))
    assert find_deadline("報名截止\n日期\n:\n2027\n年\n3\n月\n3\n日(三)").value == date(2027, 3, 3)


def test_a_day_without_year_takes_the_year_written_elsewhere_on_the_page():
    """標題寫「8 月 3 日報名截止!!」，下面的時程表才有年份。"""
    page = "分享:第 18 屆甲乙儀器科技創新獎開始徵件,8 月 3 日報名截止!!\n2026/05/11\n開始報名 | 2026 年 04 月 27 日\n報名截止 | 2026 年 08 月 03 日\n決選頒獎 | 2026 年 10 月 17 日"
    assert find_deadline(page).value == date(2026, 8, 3)
    page = "報名時間延長至12月7日,檔案繳交時間延長至12月10日\n報名時間: 即日起至2026年\n11月30日\n12月7日\n檔案繳交時間:\n即日起至2026年\n12月7日12月10日"
    assert find_deadline(page).value == date(2026, 12, 7)


def test_a_day_without_year_stays_unknown_when_the_page_gives_two_years():
    assert [f.value for f in find_dates("8月3日\n" + "說明 " * 60 + "2026年8月3日、2027年8月3日") if f.start < 5] == []


def test_the_other_end_of_a_period_follows_the_same_year():
    """只有起日在別處寫過年份：「徵件時間:4月10日 – 7月10日」的訖日也是同一年。"""
    page = "活動時程\n徵件時間:4月10日 – 7月10日\n公布時間:7月30日\n" + "說明 " * 60 + "上架 2026-04-10"
    assert find_deadline(page).value == date(2026, 7, 10)
    page = "徵件時間:11月10日 – 1月10日\n" + "說明 " * 60 + "上架 2026-11-10"
    assert find_deadline(page).value == date(2027, 1, 10)


def test_teaming_up_is_not_a_category():
    text = "須在2027年10月2日前完成組隊報名,並在初賽提案書收件截止(2027年10月16日)前繳交提案。李大一想要組隊報名,在2027年10月2日前完成組隊報名。\n初賽提案書收件截止:2027年10月16日"
    assert find_rounds(text) == []


def test_a_page_with_several_editions_uses_the_newest_one():
    page = ("第 28 屆\n報名截止日為113年3月15日\n初賽 113年6月1日\n" + "活動花絮 " * 40
            + "\n第 30 屆\n報名時間:即日起至115年4月8日(星期三)\n初賽 115年7月1日")
    assert find_deadline(page).value == date(2026, 4, 8)


def test_a_later_date_of_another_contest_on_the_same_board_is_not_borrowed():
    """系所公告列表：下面那則「GIS競賽」的截止日不是這一場的。"""
    page = "「第17屆甲乙儀器科技創新獎」,報名至114年8月4日止\n更新日期:2025-06-01\n" + "系務公告 " * 40 + "\n「116年丙丁GIS競賽」,線上報名至116/1/25止"
    assert find_deadline(page).value == date(2025, 8, 4)


@pytest.mark.parametrize("head", ["More Competition Opportunities", "You might also like", "Similar opportunities", "Related hackathons in nearby themes", "More competitions you might like"])
def test_dates_of_other_contests_at_the_bottom_are_ignored(head):
    """介紹頁最下方推薦別的競賽，那裡的日期不是這一場的。"""
    page = "Example Student Design Contest 2027\nTeams design and build a device. " + "Details follow. " * 20 + f"\n{head}\nBrowse all\nOther Cup\nApplications close Nov 17, 2026"
    assert find_deadline(page) is None


def test_period_in_a_schedule_row_named_only_registration():
    page = "2026-04-27\n六、重點活動期程\n活動內容\n時間\n線上說明會\n5/10 (日) 10:00-11:00\n線上報名\n5/11 (一) 8:00 – 8/21 (五) 17:00\n報名連結:(5/11開放報名)\n教育訓練課程\n6/27 (六)\n初賽\n8/29 (六) 13:00-17:00"
    assert find_deadline(page).value == date(2026, 8, 21)


def test_accepting_submissions_through_a_day():
    assert find_deadline("The 2027 Example Contest is accepting abstracts through October 13th, 2026. Learn more.").value == date(2026, 10, 13)
    assert find_deadline("We are accepting team applications until March 3, 2027.").value == date(2027, 3, 3)
    assert find_deadline("The library accepts visitors through the main gate. Published March 3, 2027.") is None


@pytest.mark.parametrize("text, want", [
    ("最新消息\n開放線上報名：115年9月1日~9月23日\n初賽：115年10月3日\n決賽：115年10月18日", date(2026, 9, 23)),
    ("線上報名：2026/12/1 ~ 2027/1/8\n決賽：2027/3/1", date(2027, 1, 8)),
    ("2. 開放報名：2026/12/1~2027/1/8", date(2027, 1, 8)),
    # 只寫一天的是開始報名的日子，不是截止日
    ("開放報名：2027/1/5\n競賽日期：2027/3/1", None),
    ("線上報名：2027/1/5 起\n決賽：2027/3/1", None),
])
def test_signup_period_written_without_the_word_period(text, want):
    got = find_deadline(text)
    assert (got and got.value) == want


NEXT = date.today().year + 1


@pytest.mark.parametrize("text, want", [
    # 前面寫的是後面階段的日期：報名在那之前，不會是同一年；看不出是哪一年就不猜
    (f"程式上傳截止日期到\n{NEXT}/01/27\n更改為{NEXT}/01/20\n報名已經開始 報名截止到\n10/14\n延長到11/04\n台灣時間22:59", None),
    (f"決賽日期：{NEXT}/01/20\n報名截止：10/14", None),
    # 延長後的日期寫在下一行
    (f"報名截止到\n{NEXT}/10/14\n延長到{NEXT}/11/04\n台灣時間22:59", date(NEXT, 11, 4)),
    # 公告的日期之後才報名，就是同一年
    (f"公告日期：{NEXT}/01/20\n報名截止：10/14", date(NEXT, 10, 14)),
    (f"報名時間：{NEXT}/01/20 起\n報名截止：10/14", date(NEXT, 10, 14)),
    (f"初賽：{NEXT}/05/20\n報名截止：4/14", date(NEXT, 4, 14)),
])
def test_signup_written_after_a_later_stage(text, want):
    got = find_deadline(text)
    assert (got and got.value) == want


@pytest.mark.parametrize("text, want", [
    ("October 1, 2026 - Competition Kickoff\nJanuary 15, 2027 - Registration Closes\nRegister HERE\nOpen to all high school students in every state\nNovember 14, 2026 - 8:00AM", date(2027, 1, 15)),
    ("January 15, 2027 – Registration deadline", date(2027, 1, 15)),
    ("December 1, 2026 - Registration deadline: December 20, 2026", date(2026, 12, 20)),
    ("October 1, 2026 - Registration opens", None),
])
def test_date_written_before_the_english_label(text, want):
    got = find_deadline(text)
    assert (got and got.value) == want


# ---- 時程表：日期在前、項目在後，或反過來。版面取自真實網頁，名稱是虛構的 ----
TIMETABLES = [
    # 日期一欄、項目一欄
    ("日期 | 項目\n2026年8月1日 | 開始報名\n2026年9月30日 | 報名截止\n2026年10月20日 | 公布入圍名單", date(2026, 9, 30)),
    ("1 | 2026/8/1 | 開放報名\n2 | 2026/9/30 | 線上報名截止\n3 | 2026/11/20 | 決賽", date(2026, 9, 30)),
    ("2026年8月1日 開始報名\n2026年9月30日 報名截止\n2026年10月20日 公布入圍名單", date(2026, 9, 30)),
    ("日期 | 活動內容\n2026/8/1~2026/9/30 | 線上報名\n2026/10/20 | 公布入圍名單\n2026/11/20 | 決賽", date(2026, 9, 30)),
    # 拆成一行一行：看整張表的頭尾才知道誰在前面
    ("重要日期\n2026年8月1日\n開始報名\n2026年9月30日\n報名截止\n2026年10月20日\n公布入圍名單\n主辦單位：甲乙大學", date(2026, 9, 30)),
    ("重要日期\n開始報名\n2026年8月1日\n報名截止\n2026年9月30日\n公布入圍名單\n2026年10月20日\n主辦單位：甲乙大學", date(2026, 9, 30)),
    ("活動時程\n比賽日期\n2026年11月20日\n報名截止\n2026年9月30日\n頒獎典禮\n2026年12月5日\n主辦單位：甲乙大學", date(2026, 9, 30)),
    ("比賽日期\n2026年11月20日\n截止日期\n2026年9月30日\n比賽地點：甲乙大學體育館", date(2026, 9, 30)),
    ("DATES\nNovember 1, 2026\nRegistration Opens\nTeam information is collected.\nFebruary 1, 2027\nRegistration Closes\nMay 1, 2027\n"
     "Design Report Submission Deadline\nJune 4-6, 2027\nFlight Competition\nHOTEL\n:\nClick to see a list of nearby hotels.", date(2027, 2, 1)),
    ("Important dates\n19 Feb 2027\nPaper submission deadline\n9 Apr 2027\nAuthor notification\n30 Apr 2027\nCamera-ready submission\nHow to enter\nRead the rules.", date(2027, 2, 19)),
    ("Important Dates\nJanuary 25, 2027\nPaper Submission Deadline\n11:59 P.M. JST\nThe symposium is a leading forum.", date(2027, 1, 25)),
    ("Description\nMar 2, 2027\nPaper submission deadline: ZVX\nSubmit your papers and proposals.\nStart:\nJune 29, 2027 @ 12:00 am", date(2027, 3, 2)),
    ("Competition Timeline\nDecember 10, 2026, 7 P.M. Eastern Time |\nInfo Session Cancelled\nJanuary 13, 2027 |\nSubmission Deadline (\nPortal\n)\n"
     "January 14, 2027, 7 p.m. Eastern Time\n| Scoring Overview (Registered Teams) (\nRegister\n)\nFebruary 18-23, 2027 |\nZorvex 2027", date(2027, 1, 13)),
    ("Important Dates\nJuly 21, 2026\nAbstracts due at 11:59 PM UTC-12\nJuly 28, 2026\nFull papers due at 11:59 PM UTC-12\nSeptember 24, 2026\nNotification of acceptance", date(2026, 7, 21)),
    ("Release case study\nJanuary 15, 2027\nRegistration form due*\nFebruary 26, 2027\nStudent submissions due*\nMarch 12, 2027\nSemifinalists announced\nMarch 26, 2027\n"
     "Winners announced\nApril 30, 2027\n*Link will be available on January 15, 2027\nMaterials", date(2027, 2, 26)),
    ("Registration opens\nOctober 1, 2026\nRegistration closes\nJanuary 20, 2027\nFinals\nMarch 5, 2027\nSponsors", date(2027, 1, 20)),
    ("Key Dates\nOct. 27, 2026\n–\nInformation Session Presentation PDF\nDec. 08, 2026\n– Registration Deadline\nJan. 25, 2027\n– Submission Deadline\nMar. 19, 2027\n"
     "– Finalists Selected and Announced\nApr. 09, 2027\n– Winners Announced\nLearn more about the Challenge", date(2026, 12, 8)),
    ("Competition Timeline\nOctober 1 – December 1, 2026 |\nRegistration Open (\nStart Your Registration\n)\nNovember 20, 2026 |\nCancellation – 50% Refund (\nPolicy\n)\n"
     "January 13, 2027 |\nSubmission Deadline (\nPortal\n)\nFebruary 18-23, 2027 |\nZorvex 2027", date(2026, 12, 1)),
    ("Important dates\n19 Feb 2027\nPaper submission deadline\n9 Apr 2027\nAuthor notification\n30 Apr 2027\nEarly registration deadline\nOrganisers\nZorvex University", date(2027, 2, 19)),
    # 中英對照，一個項目寫兩行
    ("重要時程 Important Dates\n項目 Item\n日期 Date\n隊伍報名開放時間\nThe opening of registration\n2026/7/1\n隊伍報名截止時間\nThe deadline of registration\n2026/7/31\n"
     "主辦單位寄發錄取通知\nThe date of releasing the official notification\n2026/8/7\n競賽時間 Schedule", date(2026, 7, 31)),
    ("重要時程\n2026/7/1\n隊伍報名開放\nThe opening of registration\n2026/7/31\n隊伍報名截止\nThe deadline of registration\n2026/8/7\n主辦單位寄發錄取通知\nThe official notification\n"
     "競賽時間 Schedule", date(2026, 7, 31)),
    # 起日、下一行才寫延長、句子裡的 register by、別種投稿、早鳥
    ("Schedule:\n7 October 2026: beginning of application period\n31\nOctober 2026: end of application period\n15 November 2026: deadline for sending the first report", date(2026, 10, 31)),
    ("日期 | 項目\n2026/8/1 | 開始報名日期\n2026/9/30 | 結束報名日期\n2026/10/20 | 公布入圍名單", date(2026, 9, 30)),
    ("Key dates\nDecember 15, 2026 – Registration Deadline |\nExtended to January 15, 2027\nMay 17, 2027 - Project submission deadline\nMay 25, 2027 - Winners announced", date(2027, 1, 15)),
    ("重要日期\n2026年12月15日 報名截止\n延長至 2027年1月15日\n2027年5月17日 作品繳交截止\n2027年5月25日 公布得獎名單", date(2027, 1, 15)),
    ("Key Dates\nJanuary 1st , 2027\nZorvex registration opens. Teams can register by clicking\nhere\nMarch 1st, 2027\nRegistration for the Zorvex Competition closes.\nApril 16, 2027\n"
     "The preliminary round takes place on site. It has a writing part and a grading part.", date(2027, 3, 1)),
    ("IMPORTANT DATES\nMarch 1, 2027\nSpecial Session Proposal Submission Deadline\nJuly 31, 2027\nFull Paper Submission Deadline\nAugust 16, 2027\nNotification of Paper Acceptance", date(2027, 7, 31)),
    ("First Round of Abstract Submission Ends:\nDec 31, 2026\nExtended Early Bird Ends:\nAug 28, 2026\nKey dates\nMark in Your Calendar\nApril 25, 2026\nAbstract Submission Opens on\n"
     "January 28, 2027\nConfirmation of Abstract Acceptance\nJune 28, 2026\nSuper Early-Bird Registration Deadline\nSubmit Abstract", date(2026, 12, 31)),
    # 標題、期間、說明各一行；到場參觀或上台的登記不是報名；括號裡另外寫了開放日
    ("Challenge\nRegistration Open\n05 Dec 2026 – 20 Dec 2026\nTeam registration window\nSubmission Window\n25 Dec 2026 – 15 Jan 2027\nUpload design files and reports", date(2026, 12, 20)),
    ("How the year works\nAug 1–Sep 30, 2026\nRegister\nOct 9, 2026\nProposal\nTeams submit a short proposal by October 9 (250 words max).\nApr 23–24, 2027\nExpo & awards\n"
     "Expo registration due March 26.\nView full calendar", date(2026, 10, 9)),
    ("Key Tentative Dates\nDecember 31, 2026\n- ZVX 2027 abstract submission deadline (submission opens November 13, 2026).\nFebruary 8, 2027\n- Expected abstract acceptance notification.\n"
     "March 19, 2027\n- ZVX 2027 presenter registration deadline (also the end of early registration).\nApril 1, 2027\n- Four-page full paper and a signed advisor statement, due April 1, 2027.\n"
     "May 1, 2027\n- Finalists notified.", date(2026, 12, 31)),
    # 每一行都有條列符號；上一行剛好是志工登記；「即日起」自成一行；下一列以「公告」開頭
    ("- Registration opens\n- October 1, 2026\n- Registration Deadline\n- January 15, 2027\n- Finals\n- March 5, 2027\nSponsors", date(2027, 1, 15)),
    ("Volunteer registration\nRegistration Deadline: January 15, 2027\nFinals: March 5, 2027", date(2027, 1, 15)),
    ("報名時間\n即日起\n2026年9月30日\n比賽日期\n2026年11月20日\n主辦單位：甲乙大學", date(2026, 9, 30)),
    ("日期 | 項目\n2026/9/30 | 報名截止 |\n公告入圍名單 | 2026/10/20", date(2026, 9, 30)),
    # 延期的是說明會，不是報名
    ("報名截止：2026/9/30\n徵件說明會延期至2026/10/5", date(2026, 9, 30)),
    ("報名截止：2026/9/30\n徵件說明會\n延期至2026/10/5", date(2026, 9, 30)),
    # 日期前一行剛好以數字結尾
    ("Key Dates:\nMay 11, 2026:\nTraining session. Registration:\nhttps://zorvex.example/8ywzm2\nJune 30, 2026, 1:00 PM (UTC+8):\nApplication Deadline.\nVisit our website", date(2026, 6, 30)),
    ("Submission Deadline for Phase 2\nJune 30, 2026\nFinals\nAugust 5, 2026\nSponsors", date(2026, 6, 30)),
    # 程式碼形式的清單，標籤後面隔一行才是冒號
    ('"launched"\n:\n"\n15 Jul 2026\n"\n,\n"registration-deadline"\n:\nnull\n,\n"deadline"\n:\n"\n15 Oct 2026\n"\n,\n"added"\n:\n"\n29 Jul 2026\n"', date(2026, 10, 15)),
    # 消息欄寫「報名期限延長」，那一天是消息的日期
    ("最新消息\n2026/05/25 報名期限延長、\n補充公告\n已發布!\n詳見下方資訊\n2026/05/14\n設計規範\n已公布!\n2026/06/16\n報名順利截止! 感謝各位參與!\n"
     "報名與繳費將於2026年 6 月 16 日 12:00 截止,請務必詳閱簡章。", date(2026, 6, 16)),
    # 截止寫在開始的前面
    ("報名截止：2026年9月30日\n開始報名：2026年8月1日", date(2026, 9, 30)),
    ("報名截止 | 2026年9月30日\n開始上課 | 2026年10月20日", date(2026, 9, 30)),
]


@pytest.mark.parametrize("text, want", TIMETABLES)
def test_timetable_date_goes_with_its_own_label(text, want):
    """配錯一格，截止日就會變成下一個階段的日期，使用者以為還來得及報名。"""
    got = find_deadline(f"第12屆甲乙機械設計競賽 Zorvex Contest\n歡迎大專校院同學組隊參加。\n{text}")
    assert got and got.value == want


def test_next_row_of_a_notice_list_is_not_a_year_later():
    """公告列表的下一列是另一場競賽：「報名至116/1/31止」之後的「報名至12月31日止」，不能當成 116 年底。"""
    text = ("主辦單位辦理2025年「第17屆甲乙盃儀器創新獎」,報名至8月4日止\n更新日期:2025-05-19\n報名截止 2025 年 08 月 04 日\n最新消息\n"
            "丙丁學會舉辦「116年學生專題競賽」,報名至116/1/31止\n戊己學會【第3屆學生論文獎】報名延期至12月31日止\n庚辛局舉辦第12屆智慧競賽活動,報名至12月30日止")
    assert find_deadline(text).value == date(2025, 8, 4)
    assert find_deadline("報名至2027/1/31止\n決賽：10月20日") .value == date(2027, 1, 31)
    assert [f.value for f in find_dates("報名至2027/1/31止\n決賽：10月20日")] == [date(2027, 1, 31), date(2027, 10, 20)]


@pytest.mark.parametrize("text", [
    "Important Dates\nEvent\nDate\nRegistration Opening\n10 May 2027\nLast Date for Registration\nJune 2027\nIdea Submission Deadline\nJune 2027\nHackathon Date\n21 June 2027\nResult Announcement\n21 June 2027",
    "活動時程\n開始報名\n2026年8月1日\n報名截止\n2026年9月底\n比賽日期\n2026年11月20日\n主辦單位：甲乙大學",
    "重要日期\n2026年8月1日\n開始報名\n2026年9月\n報名截止\n2026年10月20日\n公布入圍名單\n主辦單位：甲乙大學",
])
def test_deadline_given_only_as_a_month_is_left_blank(text):
    """截止那一格只寫月份時，不能拿隔壁那一格的日期頂替。"""
    assert find_deadline(f"第12屆甲乙機械設計競賽 Zorvex Contest\n{text}") is None


@pytest.mark.parametrize("text", [
    "最新消息\n2026-12-15\n報名截止公告\n2026-12-01\n說明會簡報下載",                    # 消息的日期不是截止日
    "News\nDecember 5, 2026\nRegistration closes soon\nDecember 1, 2026\nWorkshop recordings are available",
])
def test_day_of_a_news_item_is_not_the_deadline(as_of, text):
    as_of(2026, 12, 28)
    assert find_deadline(f"第12屆甲乙機械設計競賽\n{text}") is None


@pytest.mark.parametrize("line", [
    "Teams should submit a non-binding notice of intent by Thursday, Oct. 15, if they would like to participate.",
    "Teams may send an optional letter of intent to compete in the student division by October 15, 2026.",
    "Teams are encouraged to submit a notice of intent by October 15, 2026.",
    "Submit a letter of intent (optional, non-binding) by October 15, 2026.",
    "Non-binding Notice of Intent Deadline: October 15, 2026",
])
def test_optional_notice_of_intent_is_not_the_deadline(line):
    """意向書可交可不交，沒交的人仍可在提案截止前參加；把它當截止日，競賽會被列成已截止。"""
    text = f"2027 Orbital Lander Challenge\n{line}\nProposal packages, including a seven-page proposal and a two-minute video, are due March 4, 2027."
    assert find_deadline(text).value == date(2027, 3, 4)


def test_required_notice_of_intent_is_the_deadline():
    text = "2027 Orbital Lander Challenge\nTeams must submit a notice of intent by October 15, 2026.\nProposal packages are due March 4, 2027."
    assert find_deadline(text).value == date(2026, 10, 15)


def test_encouraged_to_submit_an_entry_is_still_a_deadline():
    text = "2027 Orbital Lander Challenge\nStudents are encouraged to submit their designs by March 4, 2027."
    assert find_deadline(text).value == date(2027, 3, 4)


@pytest.mark.parametrize("line, want", [
    ("Finals: 8 October 2027\nRegistration now open\nClosing date 12 Feb 2027\nRegister your team", (2027, 2, 12)),
    ("Closing date: 12 February 2027", (2027, 2, 12)),
    ("Please note, registration will close at 11:59 p.m. on February 26, 2027, or when the event reaches capacity.", (2027, 2, 26)),
    ("Entries will close on March 3, 2027.", (2027, 3, 3)),
    ("The deadline to register a team and request supplies is February 26, 2027, or when we reach capacity.", (2027, 2, 26)),
    ("Please complete registration by 27 November 2026\nWe encourage you to arrange payment as soon as possible.", (2026, 11, 27)),
    # 先報名、再交計畫書：以報名截止為準
    ("Phase I requires teams to submit their proposals\nby January 15, 2027\n.\nPlease complete registration by 27 November 2026", (2026, 11, 27)),
    # 句子裡有連結，被切成好幾行
    ("Each team must submit their report via the upload portal listed on the\nResources\npage by January 8, 2027, 11:30 p.m. IST.", (2027, 1, 8)),
])
def test_other_ways_to_write_the_deadline(line, want):
    assert find_deadline(f"2027 Orbital Lander Challenge\n{line}").value == date(*want)


@pytest.mark.parametrize("line", [
    "Registration will open at 9:00 a.m. on January 5, 2027.",
    "Submit your design\nNews\nposted by the organizers before January 5, 2027 about last year.",
])
def test_these_are_still_not_deadlines(line):
    assert find_deadline(f"2027 Orbital Lander Challenge\n{line}") is None


@pytest.mark.parametrize("text", [
    "四、教育部徵件說明會資訊：\n116年1月4日（星期一）下午2時至4時。\n某某會議中心 301 會議室。\n報名時間：即日起受理報名至115年12月29日（星期二）下午5時止。\n報名網址：",
    "(一)徵件說明會資訊：\n１、116年1月4日（星期一）下午2時至4時。\n(二)說明會報名資訊：\n１、報名時間：即日起受理報名至115年12月29日（星期二）下午5時止。\n２、報名網址：https://a.example/1\n二、檢附報名簡章1份供參。",
])
def test_signing_up_for_the_briefing_is_not_the_deadline(text):
    """「說明會」那一段的報名時間是說明會的；當成競賽截止日，隔天就會被列成已截止。"""
    assert find_deadline(f"2027年甲乙技專校院專題製作競賽\n一、為鼓勵學生從事專題研究，特舉辦專題製作競賽。\n{text}") is None


@pytest.mark.parametrize("text", [
    "四、線上說明會：115年12月20日下午2時\n五、報名時間：即日起至116年1月29日止",
    "活動時程\n說明會：115年12月20日\n報名時間：即日起至116年1月29日止",
    "三、說明會及報名資訊：\n說明會115年12月20日下午2時\n報名時間：即日起至116年1月29日止",
    "三、徵件說明：\n報名時間：即日起至116年1月29日止",
])
def test_deadline_near_a_briefing_is_still_read(text):
    assert find_deadline(f"2027年甲乙技專校院專題製作競賽\n{text}").value == date(2027, 1, 29)


@pytest.mark.parametrize("rows", [
    "Abstract submission deadline\n— see the conference website for the current date.\nMarch 1, 2027\n— Notify Prof. Zorb of your intent to participate by forwarding your abstract acceptance notification to\nzorb@a.example\n.\nApril 1, 2027\n— Submit the full paper to\nzorb@a.example",
    "Deadlines\nFebruary 1, 2027\n– Express interest in participating in the student paper competition by emailing\nProf. Zorb\nand attaching a screenshot of your abstract acceptance notification.\nMarch 15, 2027\n– Submit the PDF file of the full-length paper by email.",
])
def test_steps_that_need_an_accepted_abstract_are_not_the_deadline(rows):
    """第一步的日期寫在別的網站時留空；拿第二步頂替，讀者會錯過第一步。"""
    assert find_deadline(f"Zorb Mechanics Student Paper Competition\n{rows}") is None


def test_first_step_with_a_date_is_still_the_deadline():
    rows = "December 31, 2026\n– Submit your abstract to the conference.\nMarch 1, 2027\n— Notify Prof. Zorb of your intent to participate by forwarding your abstract acceptance notification."
    assert find_deadline(f"Zorb Mechanics Student Paper Competition\n{rows}").value == date(2026, 12, 31)


def test_dates_left_from_an_old_notice_are_not_this_edition():
    """學校沿用舊公告的網頁：2022 年那一屆的收件日還留在上面。"""
    old, new = "公告「2022全國某某機構製作競賽」報名簡章,本校統一收件截止日為111年3月9日。", "2027年全國某某機構製作競賽\n校內收件截止日為116年1月25日"
    span = edition("2027年全國某某機構製作競賽")
    assert find_deadline(f"{old}\n{new}", span=span).value == date(2027, 1, 25)
    assert find_deadline(old, span=span) is None
    assert find_deadline(old).value == date(2022, 3, 9)  # 不知道是哪一屆時照寫的讀


@pytest.mark.parametrize("line, want", [
    ("校內收件截止日為115年2月19日(五)中午12點", (2027, 2, 19)),      # 2026 年的這一天是星期四，2027 年才是星期五
    ("校內收件截止日為115年2月19日\n(五\n)中午12點", (2027, 2, 19)),
    ("校內收件截止日為115年2月19日(四)中午12點", (2026, 2, 19)),      # 和寫明的年份相符
    ("校內收件截止日為115年2月19日(三)中午12點", (2026, 2, 19)),      # 哪一年都對不上，照寫的
    ("校內收件截止日為115年2月19日中午12點", (2026, 2, 19)),
    ("校內收件截止日為115年11月19日(五)中午12點", (2026, 11, 19)),    # 這一屆的期間內，寫錯的是星期
])
def test_year_typed_wrong_next_to_the_right_weekday(line, want):
    """「2027年某某競賽」寫「115年2月19日(五)」：年份忘了改，星期是新的。"""
    assert find_deadline(f"2027年全國某某機構製作競賽\n{line}", span=edition("2027年全國某某機構製作競賽")).value == date(*want)


@pytest.mark.parametrize("lines, want", [
    ("(一)報名日期:自115年9月29日(週二)起。\n(二)初賽交件:自115年11月30日(週一)至116年1月10日(週日)繳交應繳文件。\n(三)初賽公布:116年2月1日(週一)", (2027, 1, 10)),
    ("報名截止:115年12月20日\n初賽交件:116年1月10日", (2026, 12, 20)),  # 另外寫了報名截止日就用報名截止日
])
def test_first_round_entry_is_the_deadline(lines, want):
    """只寫了什麼時候開始報名，要交件才算參賽：最後能交件的那一天就是截止日。"""
    assert find_deadline(f"2027 甲乙101大學軟體創作競賽\n{lines}").value == date(*want)


HALVES = ("September 14, 2026\n– Launch of the 2026–2027 competition;\nregistration opens.\nOctober 14, 2026\n– Registration closes for {}.\n"
          "December 17, 2026\n– First submission deadline for all teams.\nJanuary 4, 2027\n– Registration opens for {}.\nJanuary 21, 2027\n– Registration closes for {}.")


def test_each_group_has_its_own_registration_deadline():
    """全學年組截止了，單學期組還可以報名。"""
    text = HALVES.format("full academic-year participation", "single-semester participation", "single-semester participation")
    assert find_rounds(f"Zorb District Cup\n{text}") == [(date(2026, 10, 14), "full academic-year participation"), (date(2027, 1, 21), "single-semester participation")]


@pytest.mark.parametrize("first, second", [("Phase 1", "Phase 2"), ("the qualifying round", "the final round"), ("early-bird teams", "all teams"), ("exhibitors", "volunteers")])
def test_stages_are_not_groups(first, second):
    assert find_rounds(f"Zorb District Cup\n{HALVES.format(first, second, second)}") == []


@pytest.mark.parametrize("line, start", [
    ("校內收件截止日為2027年2月19日中午12點", "校內收件"), ("校內報名期間:即日起至2027年1月25日止", "校內報名"), ("本校統一收件截止日為2027年3月9日", "本校統一收件"),
    ("本系收件截止日 :參賽資料(含紙本及電子檔)請於\n2027年1月28日(四)\n前送達", "本系收件"), ("甲乙製作競賽(系辦收件截止日2027年1月28日)", "系辦收件"),
    # 前一句說的是別的事，或主辦的就是這所學校
    ("歡迎本系同學報名。\n報名截止日：2027年1月25日", "報名截止"), ("系辦主辦的甲乙製作競賽報名截止日：2027年1月25日", "報名截止"),
])
def test_quote_says_when_a_school_sets_its_own_deadline(line, start):
    """同一場競賽各校各有收件日；原文要讓人看得出這是某一校自己訂的。"""
    found = find_deadline(f"2027全國甲乙製作競賽\n{line}。")
    assert found and found.quote.lstrip("(、 ").startswith(start), found


@pytest.mark.parametrize("line, start", [
    ("三、校內報名期間:即日起至2027年1月25日止", "校內報名"), ("參加甲乙盃競賽，截止收件：2027年1月25日", "截止收件"), ("(含紙本及電子檔)請於2027年1月25日前報名", "(含紙本")])
def test_quote_does_not_start_with_leftover_punctuation(line, start):
    assert find_deadline(f"2027全國甲乙製作競賽\n{line}").quote.startswith(start)


# ---- 時程表與資料卡：標籤在前還是日期在前 ----
JIA = "第12屆甲乙機械設計競賽"


@pytest.mark.parametrize("last", ["活動類型\n競賽", "競賽類別\n機械", "活動內容\n講座", "活動性質\n公開", "競賽項目\n機械", "立即報名", "活動官網\n甲乙協會"])
@pytest.mark.parametrize("first", ["刊登日期\n2026/12/10", "日期\n2027/3/10", "活動日期\n2027/3/10", "發布時間\n2026/12/10 08:00", "2026/12/10"])
def test_card_that_puts_the_label_first(first, last):
    """最後一個日期下面的「活動類型」是資料卡的下一欄，不是時程表的項目；當成項目就會拿到上面那個日期。"""
    assert find_deadline(f"{JIA}\n{first}\n報名期限\n2027/1/15\n{last}").value == date(2027, 1, 15)


@pytest.mark.parametrize("last", ["Registration fee\nFree", "Competition type\nTeam", "Submission format\nPDF", "Application link\nhere", "Open to\nStudents", "View submissions", "Hackathon theme\nAI"])
@pytest.mark.parametrize("first", ["Event date\nMar 10, 2027", "Runs from\nMar 1, 2027 - Mar 3, 2027", "Runs from\nMar 1, 2027 - Mar 3, 2027\nHappening\nOnline\nApplication opens\nDec 1, 2026"])
def test_english_card_that_puts_the_label_first(first, last):
    assert find_deadline(f"{JIA}\n{first}\nApplication deadline\nJan 15, 2027\n{last}").value == date(2027, 1, 15)


@pytest.mark.parametrize("rows", [
    "2026/12/10\n報名時間\n2027/1/5 ~ 2027/1/15\n比賽時間\n2027/3/10\n比賽項目\n機械",
    # 日期那一格多寫了幾個字
    "比賽日期\n2027/3/1\n報名期限\n2027/1/15前\n主辦單位\n甲乙大學", "發布日期\n2026/12/10\n報名期限\n即日起至2027/1/15止\n主辦單位\n甲乙大學", "報名開始\n2026/12/1\n報名截止\n2027/1/15 17:00前",
    "比賽日期\n2027/3/1\n報名期限\n即日起至2027/1/15額滿為止\n主辦單位\n甲乙大學", "比賽日期\n2027/3/1\n報名期限\n2027/1/15止，採線上報名\n主辦單位\n甲乙大學",
    "Event date\nMar 1, 2027\nRegistration deadline\nJan 15, 2027 or when full\nVenue\nTaipei", "Important Dates\nEvent date\nMar 1, 2027\nRegistration Deadline\nJan 15, 2027 (extended)\nSponsors",
    # 一個項目三行：項目、說明、日期
    "Stage\nNotes\nDate\nRegistration opens\nOnline form\nDec 1, 2026\nRegistration deadline\nOnline form\nJan 15, 2027\nFinal\nHall A\nMar 1, 2027",
    "階段\n說明\n時間\n開始報名\n線上填表\n2026/12/1\n報名截止\n線上填表\n2027/1/15\n決賽\n實體\n2027/3/1",
    "刊登日期\n2026/12/10\n報名期限\n台灣時間 2027/1/15 23:59\n活動類型\n競賽",
])
def test_date_under_its_label(rows):
    assert find_deadline(f"{JIA}\n{rows}").value == date(2027, 1, 15)


@pytest.mark.parametrize("rows", [
    "重要日期\n2026/12/10\n開始報名\n2027/1/15\n報名截止\n2027/3/10\n決賽", "時程\n2026/12/10\n網站公告\n2027/1/15\n報名截止\n2027/3/10\n頒獎典禮\n主辦單位\n甲乙大學",
    "Dates\nDec 10, 2026\nRegistration opens\nJan 15, 2027\nRegistration deadline\nMar 10, 2027\nFinal competition\nVenue\nTaipei",
    "重要日期\n2026/12/10\n開始報名\n線上填表\n2027/1/15\n報名截止\n線上填表\n2027/3/1\n決賽\n實體",
    # 日期那一格多寫了幾個字
    "重要日期\n2026/12/10（四）起\n開始報名\n2027/1/15 23:59前\n報名截止\n2027/3/10（暫定）\n決賽", "重要日期\n2026/12/10\n開始報名\n2027/1/15 台灣時間 23:59\n報名截止\n2027/3/10\n決賽",
    "重要日期\n2026/12/10\n開始報名\n2027/1/15 晚間11:59\n報名截止\n2027/3/10\n決賽", "2026/12/20 延長至 2027/1/15\n報名截止\n2027/3/1\n決賽",
    "Dates\nDec 10, 2026\nRegistration opens\nJan 15, 2027 (tentative)\nRegistration deadline\nMar 10, 2027\nFinals", "Dates\nDec 10, 2026\nRegistration opens\nJan 15, 2027 Anywhere on Earth\nRegistration deadline\nMar 10, 2027\nFinals",
])
def test_date_above_its_label(rows):
    assert find_deadline(f"{JIA}\n{rows}").value == date(2027, 1, 15)


# ---- 哪些字讓日期不算數 ----
@pytest.mark.parametrize("rows", [
    "二、活動內容：含講座、工作坊、實作\n(一)報名截止：2027/1/15\n(二)決賽：2027/3/1", "1.線上說明會：2026/12/30\n報名截止：2027/1/15\n2.決賽：2027/3/1", "一、活動說明：本競賽結合工作坊與實作競賽\n1.報名日期：即日起至2027/1/15",
    "參賽流程\n1. 參加說明會\n報名截止日：2027/1/15\n2. 繳交作品", "三、工作坊與競賽\n1. 競賽報名截止：2027/1/15", "二、賽前工作坊：2026年12月10日\n※報名截止日期：2027年1月15日，逾期不受理",
    "二、線上說明會：\n2026年12月10日 14:00，線上舉行\n報名截止日期：2027年1月15日", "二、線上說明會：\n★ 競賽報名截止日期：2027年1月15日",
])
def test_deadline_after_an_item_that_mentions_a_briefing(rows):
    """前一項只是提到說明會、工作坊，或那一場說明會比截止日還早：這個截止日是競賽的。"""
    assert find_deadline(f"{JIA}\n{rows}").value == date(2027, 1, 15)


@pytest.mark.parametrize("rows", ["四、說明會：12月30日下午2時\n(一)報名時間：即日起至2026年12月29日止", "四、線上說明會報名：即日起至2026年12月29日止\n五、獎勵"])
def test_signing_up_for_a_dated_briefing_is_not_the_deadline(rows):
    assert find_deadline(f"{JIA}\n{rows}") is None


@pytest.mark.parametrize("rows", [
    "January 15, 2027 | Submit full paper\nAcceptance notification\nFebruary 15, 2027\nRegistration deadline: January 15, 2027",
    "January 15, 2027 - Submit your entry online. You will receive an acceptance e-mail within two days.\nMarch 1, 2027 - Finals",
    "Dates\nJanuary 15, 2027 – Submit your application; a letter of acceptance will be sent by e-mail\nMarch 1, 2027 – Final",
    "Dates\nJanuary 15, 2027 – Submit your application and a letter of acceptance will be sent to you\nMarch 1, 2027 – Final",
])
def test_being_accepted_later_does_not_cancel_the_first_step(rows):
    assert find_deadline(f"{JIA}\n{rows}").value == date(2027, 1, 15)


@pytest.mark.parametrize("line", ["報名截止提醒：2027/1/15", "報名截止公告：2027/1/15", "Registration deadline reminder: January 15, 2027", "Registration closes soon: January 15, 2027",
                                  "Registration closes soon, on January 15, 2027", "Registration closes soon – January 15, 2027!", "Registration closes soon, on Friday, January 15, 2027"])
def test_reminder_that_gives_the_day(line):
    assert find_deadline(f"{JIA}\n{line}").value == date(2027, 1, 15)


@pytest.mark.parametrize("title, line", [
    ("2027 Robot Expo", "Robot Expo registration deadline: January 15, 2027"), (JIA, "Panel proposals and student contest submissions due January 15, 2027"),
    (JIA, "Registration for this hackathon session has been extended to January 15, 2027."),
    (JIA, "Submit a letter of intent by December 1, 2026 (optional). Submit your design report by January 15, 2027."),
])
def test_other_things_named_next_to_the_deadline(title, line):
    assert find_deadline(f"{title}\n{line}").value == date(2027, 1, 15)


@pytest.mark.parametrize("title, line, want", [
    ("甲乙樂團「2028-2029 音樂人才培育計畫」徵選競賽", "徵件時間：116年1月4日至116年2月15日17:00", (2027, 2, 15)), ("2029 甲乙技能競賽 國手選拔賽", "報名截止：2027/1/15", (2027, 1, 15))])
def test_contest_named_after_a_later_year(as_of, title, line, want):
    """名稱寫兩年後的，現在就在收件；截止之後重讀也要記得已經截止。"""
    for day in ((2026, 12, 28), (2027, 4, 1)):
        as_of(*day)
        assert find_deadline(f"{title}\n{line}", span=edition(title)).value == date(*want)


CARD = "2027 Zorb Design Sprint\n{}\nRegister Team\nDeadline\n30 Apr 2027\nTimeline\nRegistration Open\n05 Dec 2026 – 20 Dec 2026\nTeam registration window\nSubmission Window\n25 Dec 2026 – 15 Jan 2027\nUpload design files"


@pytest.mark.parametrize("state, day, want", [
    ("Open for Registration", (2026, 12, 10), (2026, 12, 20)), ("Open for Registration", (2026, 12, 28), (2027, 4, 30)), ("Registration closed", (2026, 12, 28), (2026, 12, 20)), ("Open for Registration", (2027, 5, 2), (2026, 12, 20))])
def test_page_that_still_says_open_after_its_timetable(as_of, state, day, want):
    """最上面寫著報名中、4/30 截止，下面的時程表卻寫 12/20：時程表的日期過了，以最上面的為準。"""
    as_of(*day)
    assert find_deadline(CARD.format(state)).value == date(*want)


def test_row_with_a_date_and_an_event_is_not_a_bare_date():
    """「11月16日，四強賽」說的是那天的比賽，不是下一行「報名梯次」的日期。"""
    text = "比賽日期\n2027年11月15日(六),所有報名隊伍進行循環賽及淘汰賽,取四強\n2027年11月16日(日),四強賽\n報名梯次 (報名時間:第一天09:00開放、最後一天17:00截止)\n第一梯次\n(參加過的隊伍優先,請參閱官網\n賽事回顧\n)\n2027/10/27(一)~2027/10/31(五)"
    found = find_deadline(f"甲乙盃無人機公開賽\n{text}")
    assert not found or found.value != date(2027, 11, 16)


@pytest.mark.parametrize("extra", ["(柏林時間)", " Berlin time", "，逾期不候", "（以系統時間為準）", " (Friday, 5 PM Berlin)"])
def test_unknown_words_in_the_date_cell(extra):
    """日期那一格多寫了沒見過的字：照標籤後面第一個日期讀，不能反過來拿標籤上面的。"""
    assert find_deadline(f"{JIA}\n比賽日期\n2027/3/1\n報名期限\n2027/1/15{extra}\n主辦單位\n甲乙大學").value == date(2027, 1, 15)
    assert find_deadline(f"{JIA}\nEvent date\nMar 1, 2027\nRegistration deadline\nJan 15, 2027{extra}\nVenue\nTaipei").value == date(2027, 1, 15)


@pytest.mark.parametrize("text, want", [
    ("Registration closed\nIt ran 25 Nov – 19 Dec 2026\n3 rounds", date(2026, 12, 19)),
    ("Submissions closed.\nTIMELINE\nLaunch\nDec 29, 2025 at 6:12 PM IST\nFinal Submissions\nJun 30, 2026 at 6:00 PM IST", date(2026, 6, 30)),
])
def test_date_after_registration_closed(text, want):
    """「Registration closed」緊接的一行可能就在說收件期間；隔了好幾行的是別的事（這裡是開跑日）。"""
    found = find_deadline(f"Zorb Project Challenge\n{text}")
    assert not found or found.value == want
