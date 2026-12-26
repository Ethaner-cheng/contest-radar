"""依主辦單位找、名稱確認、各組截止日，以及由此發現的判讀錯誤。"""
from datetime import date, timedelta

import pytest

from contest_radar.dates import find_deadline, find_event, find_rounds
from contest_radar.db import Database, clean_name, confirms_name, maybe_name, same_event, norm_name
from contest_radar.dates import latest_year
from contest_radar.domains import host_request, looks_like_contest, mentions_host
from contest_radar.models import Contest, RawItem
from contest_radar.pipeline import Request, build_plan, from_rules, host_of

TODAY = date.today()
DAY = date(2026, 12, 23)


@pytest.mark.parametrize("text,want", [
    ("即日起至本(114)年11月20日止開放線上報名", date(2025, 11, 20)),
    ("於2026年9月4日前以郵戳為憑,各隊自行彙整並檢附參賽經費補助簽收單。作品收件 已截止 2026-01-16 15:00 至 2026-04-02 17:00", date(2026, 4, 2)),
    ("報名至2027年1月5日止。各獎項最晚收取單據日於2027年5月10日止,未完成者視同放棄領獎", date(2027, 1, 5)),
    ("【甲組】2026年8月19-20日(3月13日報名截止)", date(2026, 3, 13)),
    ("開始報名 | 2026年4月27日 報名截止 | 2026年8月3日", date(2026, 8, 3)),
    ("徵件開放 2026-10-15 徵件截止 2026-12-30", date(2026, 12, 30)),
    ("報名日期:自2026年9月29日起。", None),
    ("報名時間: 2026-08-29 ~ 2026-08-29 活動地點: 線上", None),
    ("甲組: 開放大專以上報名 2026.03.13 報名截止。任務影片繳交期限:2026年5月22日前", date(2026, 3, 13)),
    ("初賽報名:115年12月1日至12月31日止", date(2026, 12, 31)),
])
def test_deadline_wording(text, want):
    got = find_deadline(text)
    assert (got and got.value) == want


def test_each_category_keeps_its_own_deadline():
    text = "徵件時間:2026/10/1 - 2027/2/16 止\n甲類、乙乙類報名及初賽:2026年10月1日至12月31日止\n丙丙類報名及初賽:2026年10月1日至2027年2月16日止"
    assert find_rounds(text) == [(date(2026, 12, 31), "甲類、乙乙類"), (date(2027, 2, 16), "丙丙類")]
    assert find_rounds("報名截止:2026年12月31日。決賽:2027年2月16日") == []
    assert find_rounds("學生組決賽:2027年2月1日\n社會組決賽:2027年2月2日") == []


def page(text, title="第9屆甲乙火花創意獎", url="https://a.tw/9"):
    return from_rules(RawItem("web", url, title), title, text, True)


def two_rounds(a, b):
    return f"第9屆甲乙火花創意獎徵件競賽\n報名暨繳件截止\n• 甲甲類:{a.year}年{a.month}月{a.day}日\n• 乙乙類:{b.year}年{b.month}月{b.day}日"


def test_list_shows_the_nearest_open_round(tmp_path):
    a, b = TODAY + timedelta(days=8), TODAY + timedelta(days=55)
    db = Database(tmp_path / "x.db")
    cid = db.save(page(two_rounds(a, b)))
    # 其他來源都只寫較晚的日期，也不能蓋掉最近的一組。
    for i in range(3):
        db.save(Contest("第9屆甲乙火花創意獎", f"https://b{i}.tw/", "web", ["ai"], deadline=b, deadline_quote="徵件至"))
    r = db.query(cid=cid)[0]
    assert r["deadline"] == a.isoformat() and r["rounds"] == [[a.isoformat(), "甲甲類"], [b.isoformat(), "乙乙類"]]
    # 第一組截止後，換成下一組。
    gone = (TODAY - timedelta(days=1)).isoformat()
    with db._tx() as c:
        c.execute("UPDATE contests SET deadline=?, rounds=?", (gone, f'[["{gone}","甲甲類"],["{b.isoformat()}","乙乙類"]]'))
    assert db.query(status="open")[0]["deadline"] == b.isoformat()


def test_old_database_gets_rounds_from_saved_pages(tmp_path):
    a, b = TODAY + timedelta(days=8), TODAY + timedelta(days=55)
    f = tmp_path / "x.db"
    db = Database(f)
    db.save(Contest("第9屆甲乙火花創意獎", "https://a.tw/9", "web", ["ai"], deadline=b, deadline_quote="徵件至"))
    db.save_page("https://a.tw/9", "t", two_rounds(a, b))
    with db._tx() as c:
        c.execute("ALTER TABLE contests DROP COLUMN rounds")
    db.close()
    assert Database(f).query()[0]["deadline"] == a.isoformat()


@pytest.mark.parametrize("text,host,hack", [
    ("國家太空中心相關的競賽", "國家太空中心", False), ("TASA 競賽", "國家太空中心", False), ("NASA 黑客松", "NASA", True), ("甲乙科技公司舉辦的比賽", "甲乙科技公司", False),
    ("台積電黑客松", "台積電", True), ("無人機黑客松", "", False), ("大學生可以參加的競賽", "", False), ("機械手臂競賽", "", False), ("CTF 競賽", "", False), ("企業競賽", "", False),
    ("論文競賽", "", False), ("全國競賽", "", False), ("科技公司競賽", "", False), ("上市公司舉辦的比賽", "", False), ("研究所競賽", "", False), ("高中部比賽", "", False),
    ("國立大學舉辦的競賽", "", False), ("無人機協會競賽", "", False), ("教育部競賽", "教育部", False), ("成功大學競賽", "成功大學", False), ("工研院競賽", "工業技術研究院", False),
])
def test_asking_for_an_organizers_contests(text, host, hack):
    names, only_hack = host_request(text)
    assert (names[0] if names else "") == host and (only_hack if names else False) is hack


def test_organizer_plan_covers_every_kind_of_contest():
    p = build_plan(Request("國家太空中心相關的競賽"), None, DAY, print)
    qs = " ".join(q for _, q in p.queries)
    assert p.host and not p.name and all(k in qs for k in ("競賽", "黑客松", "挑戰賽", "論文", "2026", "2027"))
    assert mentions_host(p.host, "主辦:國家太空中心") and mentions_host(p.host, "TASA 徵件") and not mentions_host(p.host, "fantasa 競賽")


@pytest.mark.parametrize("text,ok", [("甲乙智慧機器手競賽", True), ("ZapSpace", True), ("機械手臂競賽", False), ("太空創業競賽", False), ("AI 競賽", False), ("想找機器人比賽", False)])
def test_short_text_that_could_be_a_name(text, ok):
    assert maybe_name(text) is ok


def test_name_needs_search_results_to_agree():
    good = ["第十八屆甲乙智慧機器手實作競賽 報名開始", "【轉知】第十七屆甲乙智慧機器手實作競賽", "甲乙機械論文獎"]
    assert confirms_name("甲乙智慧機器手競賽", good)
    assert not confirms_name("甲乙智慧機器手競賽", good[:1]) and not confirms_name("甲乙智慧機器手競賽", [])
    assert confirms_name("ZapSpace", ["2026 ZapSpace太空創新挑戰 - 比賽 - 獎金獵人", "ZapSpace Innovation Challenge"])
    asked = []
    p = build_plan(Request("甲乙智慧機器手競賽"), None, DAY, print, lambda q, lang: asked.append(q) or good)
    assert p.name == "甲乙智慧機器手競賽" and p.stem and asked
    assert not build_plan(Request("機械手臂競賽"), None, DAY, print, lambda q, lang: pytest.fail("主題不必確認")).name


@pytest.mark.parametrize("raw,want", [
    ("【校外競賽】第十八屆甲乙機器手實作競賽", "第十八屆甲乙機器手實作競賽"),
    ("Zap Apps Challenge 2027: Deadline & How to Enter", "Zap Apps Challenge 2027"),
    ("Zap Apps Challenge (2027): Dates, Format, How to Join", "Zap Apps Challenge (2027)"),
    ("Hackathon: Build the Future", "Hackathon: Build the Future"),
])
def test_clean_name(raw, want):
    assert clean_name(raw) == want


def ev(name, deadline=None, organizer=""):
    return {"name": name, "norm": norm_name(name), "year": latest_year(name), "deadline": deadline, "organizer": organizer}


@pytest.mark.parametrize("a,b,same", [
    ("2026 ZapSpace Innovation Challenge", "2026 ZapSpace 太空創新無限挑戰賽", True), ("第五屆 ZapSpace太空創新無限挑戰競賽", "甲乙署 第五屆 ZapSpace太空競賽", True),
    ("2025 ZapSpace太空創新無限挑戰", "2026 ZapSpace 太空創新無限挑戰賽", False), ("2026 GitHub 校園黑客松", "2026 GitHub 開源競賽", False),
    ("2026 MediaTek 黑客松", "2026 MediaTek 論文獎", False), ("第24屆甲乙盃創意獎", "第24屆甲乙盃新增品牌形象類,徵集影像", True), ("第24屆甲乙盃籃球賽創意獎", "第24屆甲乙盃程式競賽", False),
])
def test_same_contest_under_different_titles(a, b, same):
    assert same_event(ev(a), ev(b)) is same


def test_organizer_must_look_like_an_organization():
    assert host_of("至今持續舉辦「甲乙盃創意獎」競賽") == ""
    assert host_of("並承辦國家太空中心主辦的「首屆甲乙設計競賽」") == "國家太空中心"
    assert host_of("火花競賽開放報名\n相關文章\n甲乙文化協會舉辦2026年「論文比賽」") == ""
    assert host_of("由甲乙教育基金會舉辦「火花創意獎徵件」") == "甲乙教育基金會"


def test_event_date_marks_a_finished_event():
    assert find_event("將於 11 月 14-15 日全球同步登場", 2026) == (date(2026, 11, 14), date(2026, 11, 15))
    assert find_event("頒獎典禮將於2026年11月14日舉行") is None and find_event("線上說明會將於2026年9月14日舉行") is None
    last = TODAY - timedelta(days=30)
    c = page(f"{last.year} 甲乙黑客松 報名 將於{last.year}年{last.month}月{last.day}日舉行 黑客松", f"{last.year} 甲乙黑客松")
    assert c.event_end == last and c.deadline is None


def test_edition_year_can_come_from_the_url():
    c = page("Zap Apps Challenge hackathon challenge register", "Zap Apps Challenge", f"https://zap.org/{TODAY.year}/")
    assert c.name == f"Zap Apps Challenge {TODAY.year}"


def test_finalist_news_is_not_an_open_contest():
    assert not looks_like_contest("前進甲乙發射火箭競賽!總計21隊伍取得決賽門票")


def test_video_upload_date_does_not_replace_the_entry_deadline(tmp_path):
    db = Database(tmp_path / "x.db")
    entry, video = TODAY + timedelta(days=20), TODAY + timedelta(days=70)
    for i, (d, q) in enumerate([(video, "任務影片。 繳交期限: "), (video, "任務影片。 繳交期限: "), (entry, "報名截止"), (entry, "即日起報名至")]):
        cid = db.save(Contest("第9屆甲乙火花創意競賽", f"https://b{i}.tw/", "web", ["ai"], deadline=d, deadline_quote=q))
    assert db.query(cid=cid)[0]["deadline"] == entry.isoformat()


def test_edition_split_from_the_name_is_kept():
    assert norm_name("第七屆國際太空站ZAP 機器人程式設計挑戰賽") == norm_name("2026年 第七屆國際太空站ZAP機器人程式設計挑戰賽")
    assert same_event(ev("2027 ZAP-G 零重力甲乙提案競賽", "2027-11-30"), ev("零重力甲乙提案比賽", "2027-12-07"))


def test_program_term_that_is_also_a_contest_name():
    seen = {"ZapSpace": ["ZapSpace Class - Docs", "2026 ZapSpace Innovation Challenge"], "ZapSpace 競賽": ["第五屆 ZapSpace太空創新挑戰競賽開放徵件"]}
    assert build_plan(Request("ZapSpace"), None, DAY, print, lambda q, lang: seen[q]).name == "ZapSpace"


def test_finished_event_without_deadline_is_marked(tmp_path):
    db = Database(tmp_path / "x.db")
    cid = db.save(Contest("甲乙黑客松", "https://a.tw/", "web", ["ai"], event_end=TODAY - timedelta(days=3)))
    assert db.query(cid=cid)[0]["over"] is True and not db.query(status="open")


def test_undated_old_edition_is_not_shown_as_open(tmp_path):
    db = Database(tmp_path / "x.db")
    old = db.save(Contest("第16屆甲乙智慧機器手實作競賽 競賽", "https://a.tw/16", "web", ["robotics"], organizer="甲乙智慧機器手實作競賽"))
    new = db.save(Contest("第18屆甲乙智慧機器手實作競賽", "https://a.tw/18", "web", ["robotics"], deadline=TODAY + timedelta(days=9), deadline_quote="報名截止"))
    assert [r["id"] for r in db.query(status="open")] == [new]
    r = db.query(cid=old)[0]
    assert r["replaced"] and r["name"] == "第16屆甲乙智慧機器手實作競賽" and r["organizer"] == "" and not db.query(cid=new)[0]["replaced"]


def test_lone_date_is_not_trusted_when_others_say_unannounced(tmp_path):
    db = Database(tmp_path / "x.db")
    due = TODAY + timedelta(days=80)
    db.save_page("https://b.org/", "t", "Dates for the next edition are not confirmed yet.")
    db.save(Contest("Zap Apps Challenge 2099", "https://a.dev/", "web", ["space"], deadline=due, deadline_quote="Deadline"))
    cid = db.save(Contest("Zap Apps Challenge 2099", "https://b.org/", "web", ["space"]))
    r = db.query(cid=cid)[0]
    assert r["deadline"] is None and [x["deadline"] for x in r["links"] if x["deadline"]] == [due.isoformat()]
    # 第二個來源也寫同一天，就採用。
    db.save(Contest("Zap Apps Challenge 2099", "https://c.org/", "web", ["space"], deadline=due, deadline_quote="Deadline"))
    assert db.query(cid=cid)[0]["deadline"] == due.isoformat()


def test_page_never_prints_false():
    """el() 會把 false 印成文字，條件式要用三元運算子並回傳 null。"""
    import re
    from pathlib import Path
    js = (Path(__file__).parents[1] / "contest_radar/static/app.js").read_text(encoding="utf-8")
    assert not re.search(r"(?:[<>]=?|===|!==) *[\w.\"]+ && el\(", js)
