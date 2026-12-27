"""活動日期寫成表格（標籤自己一行、日期在下一行），以及網頁寫明已經結束的。沒讀到的話，辦完的競賽會被列成還能報名。名稱皆為虛構。"""
import time
from datetime import date, timedelta

import pytest

from contest_radar.dates import find_deadline, find_event, says_closed
from contest_radar.db import Database
from contest_radar.models import Contest, RawItem
from contest_radar.pipeline import from_rules

TODAY = date.today()
GONE, SOON = TODAY - timedelta(days=7), TODAY + timedelta(days=60)
ABOUT = "Zorb hackathon for developers. Coding, software and algorithms. A programming hackathon."


@pytest.mark.parametrize("text, want", [
    ("Date:\n2026-12-01 — 2026-12-20\nLocation:\nStockholm, SE", ((2026, 12, 1), (2026, 12, 20))),
    ("Date:\n2026-12-12 — 2026-12-12\nLocation:\nManchester", ((2026, 12, 12), (2026, 12, 12))),
    ("Dates\n23 Nov to 26 Dec 2026\nWhere\nBhopal, India", ((2026, 11, 23), (2026, 12, 26))),
    ("Dates:\n16–18 March 2027\nJoin us in Trondheim.", ((2027, 3, 16), (2027, 3, 18))),
    ("Hackathon date\n5 May 2027 - 7 May 2027\nPrizes", ((2027, 5, 5), (2027, 5, 7))),
    ("时间\n2026-12-17\n参与时间\n待核\n地点\n衢州", ((2026, 12, 17), (2026, 12, 17))),
    ("比賽時間\n2027年3月5日至3月6日\n地點\n台北", ((2027, 3, 5), (2027, 3, 6))),
    ("活動時間：\n2027/03/05\n地點：天馬大學", ((2027, 3, 5), (2027, 3, 5))),
    ("Dates\n9 to 26 Dec 2026\nWhere\nOnline", ((2026, 12, 9), (2026, 12, 26))),
    ("The date of the competition:\nMay 3, 2027 (Monday)\nSubmission Process", ((2027, 5, 3), (2027, 5, 3))),
    ("Date\n28 June 2027\nMode\nHackathon Date\n21 June 2027\nResult Announcement\n25 June 2027", ((2027, 6, 21), (2027, 6, 21))),
    ("The CTF will be held remotely on\nJanuary 14, 2027, from 8:30 AM CST to 1:00 PM CST\n. It is designed for students.", ((2027, 1, 14), (2027, 1, 14))),
    ("The contest will be held virtually on March 6, 2027.", ((2027, 3, 6), (2027, 3, 6))),
    ("Final Showcase:\nFriday, April 30, 2027, at Zorb Hall.", ((2027, 4, 30), (2027, 4, 30))),
])
def test_label_on_its_own_line(text, want):
    assert find_event(text) == tuple(date(*d) for d in want)


@pytest.mark.parametrize("text", [
    "日期\n2026-06-28\n類別\n參訪與活動\n地點\n台北", "Date\n2026-12-18\nCategory\nNews",                                   # 可能是張貼日期
    "Registration\nDates\n1 Jan 2027 – 31 Jan 2027\nLocation: Online",     # 報名期間
    "Submission\nDate:\n2027-01-05\nLocation: Online",
    "Info session\nDate:\n2027-01-05\nLocation: Zoom",
    "線上說明會\n時間\n2027-01-05\n地點\n線上", "頒獎典禮\n時間：\n2027-05-05\n地點：台北", "報名\n日期\n2027-01-01 ~ 2027-01-31\n地點\n線上",
    "發布日期\n2026-12-18\n地點\n台北", "報名時間\n2027-01-01 ~ 2027-01-31\n地點\n線上",
    "Dates\nTo be announced\n2027-03-05",
    "An information session will be held on January 14, 2027.", "The workshop will be held virtually on\nJanuary 14, 2027", "The award ceremony will take place on May 5, 2027.",
    "The date of the next meeting:\nMay 3, 2027", "Registration date\n21 June 2027\nFees",
])
def test_other_dates_are_not_the_event(text):
    assert find_event(text) is None


def test_list_of_events_is_not_one_event():
    rows = "".join(f"{d}-Jan-2027 - {d + 1}-Jan-2027\nZorb V5\nNorth Zorb Robotics Competition: group {d}\n" for d in (2, 9, 16, 23))
    assert find_event("Upcoming events\nDate\nProgram\nName\n" + rows) is None
    assert find_event("Zorb Robotics Competition 2027\n28 June - 1 July 2027\nOslo") == (date(2027, 6, 28), date(2027, 7, 1))


@pytest.mark.parametrize("text, want", [
    ("Paper and repository due: 19 February 2027", (2027, 2, 19)), ("19 Feb 2027\nPaper and repository due\n22 Feb – 26 Mar 2027\nRepository check", (2027, 2, 19)),
    ("Design Proposal Submissions\ndue May 31, 2027.\nWe recommend that you read the paper", (2027, 5, 31)),
    ("Full Paper Submission:\nJanuary 17, 2027\nNotification of Finalists:\nFebruary 26, 2027", (2027, 1, 17)), ("Abstract submission: January 17, 2027", (2027, 1, 17)),
    ("Payment due: 19 February 2027", None), ("Manuscripts due: 19 February 2027", None), ("Final report due: 19 February 2027", None), ("Final paper due: 19 February 2027", None),
    ("Camera-ready paper submission:\nMarch 17, 2027", None), ("Final paper submission: March 17, 2027", None),
])
def test_deadline_labels(text, want):
    got = find_deadline(text)
    assert (got and got.value) == (want and date(*want))


def test_perk_for_registering_early_is_not_the_deadline():
    """「某日前報名的隊伍可以拿到贈品」：過了那天還是可以報名。"""
    assert find_deadline("We offer all teams that register before February 1, 2027\nthe opportunity to order free shirts.\nFinal Showcase:\nApril 30, 2027") is None
    assert find_deadline("Teams who register by February 1, 2027 will receive a free kit.") is None
    assert find_deadline("Only teams that register by February 1, 2027 may compete.").value == date(2027, 2, 1)
    assert find_deadline("Please register before February 1, 2027.").value == date(2027, 2, 1)


def test_final_hand_in_that_has_passed_means_it_is_over():
    """「Final」要交的東西不是報名截止日；但連這一天都過了，這一屆就一定結束了。"""
    text = lambda d: f"Final Zorb Design Proposal Submissions\ndue {d:%B} {d.day}, {d.year}.\nWe recommend that you read the paper"  # noqa: E731
    assert find_deadline(text(GONE)) is None and find_event(text(GONE)) == (GONE, GONE)
    assert find_deadline(text(SOON)) is None and find_event(text(SOON)) is None


@pytest.mark.parametrize("text, closed", [
    ("This event has ended.\nBrowse current hackathons", True), ("This hackathon is over.", True), ("This competition has now concluded.", True),
    ("The previous event has ended.", False), ("Early bird has ended", False), ("This event has ended up being our largest yet", False), ("This challenge is over 100 km long", False),
    ("全國飛鼠程式競賽\n競賽已結束", True), ("状态\n已结束", True), ("Registration for the\n10th edition of the Zorb Mobility Challenge\nis closed. Evaluation is ongoing!", True),
    ("上一屆競賽已結束，本屆即將開始", False), ("第一階段比賽已結束", False), ("Applications for volunteers are closed", False), ("Registration for the opening workshop is closed", False)])
def test_page_that_says_it_is_over(text, closed):
    assert says_closed(text) is closed


def read(title, text):
    return from_rules(RawItem("web", "https://hub.example/e/1", title), title, text)


def test_finished_event_is_kept_as_finished_only_when_the_day_is_known():
    ended = f"{ABOUT}\nThis event has ended.\nDate:\n{GONE - timedelta(days=2)} — {GONE}\nLocation:\nZorb City"
    got = read("Zorb Defense Hackathon", ended)
    assert (got.event_start, got.event_end) == (GONE - timedelta(days=2), GONE)
    assert read("Zorb Defense Hackathon", f"{ABOUT}\nThis event has ended.") is None
    assert read("Zorb Defense Hackathon", f"{ABOUT}\nRegistration closed\nDate:\n{SOON} — {SOON}\nLocation:\nZorb City") is None  # 還沒舉行，但已經不能報名


def test_rebuild_fills_in_the_day_that_was_missed(tmp_path):
    d = Database(tmp_path / "x.db")
    for i, (name, day) in enumerate([("Alpha Zorb Hackathon", GONE), ("Beta Flap Hackathon", SOON)]):
        d.save(Contest(name, f"https://a{i}.example/x", "web", ["hackathon"]))
        d.save_page(f"https://a{i}.example/x", name, f"{ABOUT}\nDate:\n{day} — {day}\nLocation:\nZorb City")
    assert len(d.query(status="open")) == 2
    d._c.execute("PRAGMA user_version=1")
    d._c.commit()
    d.close()
    d = Database(tmp_path / "x.db")
    got = {r["name"]: (r["event_start"], s) for s in ("open", "closed") for r in d.query(status=s)}
    d.close()
    assert got == {"Alpha Zorb Hackathon": (GONE.isoformat(), "closed"), "Beta Flap Hackathon": (SOON.isoformat(), "open")}


def test_yearly_contest_that_closed_is_kept_as_finished():
    """每年辦的，網頁寫明報名已關閉、又沒寫日期：留著等下一屆，但不能列成還能報名。"""
    text = f"{ABOUT}\nRegistration for the\n10th edition of the Zorb Mobility Challenge\nis closed. Evaluation of the teams is ongoing!"
    got = read("Zorb Mobility Challenge", text)
    assert (got.deadline, got.event_start, got.event_end, got.recur) == (None, None, TODAY - timedelta(days=1), 2)
    assert read("Zorb Mobility Challenge", text.replace("10th edition of the ", "")) is None  # 看不出每年辦
    assert read("Zorb Mobility Challenge", f"{text}\nDate:\n{SOON} — {SOON}\nLocation:\nZorb City") is None


def test_yearly_contest_opens_again(tmp_path):
    d, url = Database(tmp_path / "x.db"), "https://zorb.example/"
    names = lambda s: [r["name"] for r in d.query(status=s)]  # noqa: E731
    shut = Contest("Zorb Mobility Challenge", url, "web", ["autonomous"], event_end=TODAY - timedelta(days=1), recur=2)
    d.save(shut)
    d.save(shut)
    assert names("closed") == ["Zorb Mobility Challenge"] and not names("open")
    d.save(Contest("Zorb Mobility Challenge", "https://news.example/1", "web", ["autonomous"], recur=2))  # 別的網頁提到，不代表又開放了
    assert not names("open")
    d.save(Contest("Zorb Mobility Challenge", url, "web", ["autonomous"], recur=2))
    assert names("open") == ["Zorb Mobility Challenge"] and not names("closed")
    d.close()


def test_rebuild_marks_a_closed_yearly_contest(tmp_path):
    d = Database(tmp_path / "x.db")
    d.save(Contest("Zorb Mobility Challenge", "https://zorb.example/", "web", ["autonomous"], recur=2))
    d.save_page("https://zorb.example/", "Zorb Mobility Challenge", f"{ABOUT}\nRegistration for the\n10th edition of the Zorb Mobility Challenge\nis closed.")
    d._c.execute("PRAGMA user_version=1")
    d._c.commit()
    d.close()
    d = Database(tmp_path / "x.db")
    assert [r["event_end"] for r in d.query(status="closed")] == [(TODAY - timedelta(days=1)).isoformat()] and not d.query(status="open")
    d.close()


@pytest.mark.parametrize("a, b, same", [
    (("Zorb Defense Tech Hackathon — Oslo · 2027", "https://hub.example/events/zorb-defense-tech-hackathon-oslo-2027"), ("Zorb Defense Tech Hackathon - Brno · 2027", "https://hub.example/events/zorb-defense-tech-hackathon-brno-2027"), False),
    (("Zorb Robot Hackathon: Sim to Real (East Coast)", "https://luma.com/aaa111"), ("Zorb Robot Hackathon: Sim to Real (West Coast)", "https://luma.com/bbb222"), False),
    (("Zorb Defense Tech Hackathon 2027 - Sponsors", "https://zorbhack.example/sponsors"), ("Zorb Defense Tech Hackathon 2027 - Judges", "https://zorbhack.example/judges"), True),  # 同一場的不同頁面
    (("Zorb Defense Tech Hackathon 2027 - Oslo", "https://hub.example/events/zorb-defense-tech-hackathon-oslo"), ("Zorb Defense Tech Hackathon 2027", "https://zorbhack.example/"), True),
])
def test_same_day_in_two_cities_stays_two_entries(tmp_path, a, b, same):
    d = Database(tmp_path / "x.db")
    for name, url in (a, b):
        d.save(Contest(name, url, "web", ["hackathon"], event_start=SOON, event_end=SOON))
    assert (len(d.query()) == 1) is same
    d.close()


@pytest.mark.parametrize("line", ["- \n", "\n", "● ● ●\n", "Date:\n", "Registration closed\n", "Paper due\n", "final report "])
def test_long_runs_of_symbols_or_labels_stay_quick(line):
    """整頁都是分隔線或同一個標籤時不能卡住。每次更新要讀上百頁，一頁卡住就全部停下來。"""
    text = f"Zorb Challenge\n{line * 800}\nDeadline: May 5, 2027\n"
    start = time.process_time()
    find_deadline(text), find_event(text), says_closed(text)
    assert time.process_time() - start < 1
