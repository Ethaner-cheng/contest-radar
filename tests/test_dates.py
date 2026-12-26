from datetime import date, timedelta

import pytest

from contest_radar.dates import deadline_hint, find_dates, find_deadline, find_event, find_rounds, latest_year, published, verify_quote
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
