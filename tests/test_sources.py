import json
from datetime import date, timedelta

import pytest

from contest_radar.models import Plan
from contest_radar.net import FetchError
from contest_radar.config import Settings
from contest_radar.sources import luma as luma_mod
from contest_radar.sources import platforms, web
from contest_radar.sources.platforms import devpost

SOON = date.today() + timedelta(days=20)


def page(kind="event", **event):
    e = {"name": "台灣機器人黑客松", "url": "abc", "visibility": "public", "timezone": "Asia/Taipei", "location_type": "offline",
         "start_at": f"{SOON}T18:00:00.000Z", "end_at": f"{SOON}T20:00:00.000Z",
         "geo_address_info": {"region": "Taipei City", "country": "Taiwan"}} | event
    text = {"type": "doc", "content": [{"type": "paragraph", "content": [{"type": "text", "text": "用機器人解題。"}]},
                                       {"type": "paragraph", "content": [{"type": "text", "text": f"報名截止：{SOON.year}年{SOON.month}月{SOON.day}日"}]}]}
    data = ({"event": e, "description_mirror": text} if kind == "event" else {"featured_items": [{"event": e}]}) | {"calendar": {"name": "某社群"}}
    blob = json.dumps({"props": {"pageProps": {"initialData": {"kind": kind, "data": data}}}})
    return f'<html><script id="__NEXT_DATA__" type="application/json">{blob}</script></html>'


def test_luma_event_uses_local_date_and_text_deadline():
    i, = luma_mod.parse(page())
    assert i.event_start == SOON + timedelta(days=1)  # UTC 18:00 是台北隔天
    assert i.deadline == SOON and i.organizer == "某社群" and i.mode == "onsite"
    assert i.url == "https://luma.com/abc" and "Taiwan" in i.location


def test_luma_calendar_page_lists_events():
    assert [i.title for i in luma_mod.parse(page("calendar"))] == ["台灣機器人黑客松"]


@pytest.mark.parametrize("event", [
    {"name": "黑客松線上說明會"}, {"name": "Hackathon AMA"}, {"name": "Founders Dinner"}, {"visibility": "private"},
    {"start_at": "2024-05-25T00:00:00.000Z", "end_at": "2024-05-26T00:00:00.000Z"}])
def test_luma_skips_side_events_private_and_past(event):
    assert list(luma_mod.parse(page(**event))) == []


def test_luma_reports_changed_layout():
    with pytest.raises(FetchError):
        list(luma_mod.parse("<html></html>"))


def test_luma_only_reads_luma_pages(monkeypatch):
    rows = [{"url": u, "title": "", "text": ""} for u in
            ("https://luma.com/abc", "https://lu.ma/abc", "https://evil.example/luma.com", "https://cdn.lu.ma/x/y")]
    monkeypatch.setattr(luma_mod, "run_queries", lambda *a, **k: rows)
    got = []

    class Net:
        def text(self, url):
            got.append(url)
            return page()
    assert len(list(luma_mod.luma(Plan("", ["robotics"], [], []), Net(), None))) == 1
    assert got == ["https://luma.com/abc"]


def hack(k):
    return {"url": f"https://h{k}.devpost.com/", "title": f"Hack {k}", "submission_period_dates": ""}


def test_devpost_reads_every_page_and_related_details():
    class Net:
        pages = []

        def json(self, url):
            if "search=" in url:
                return {"hackathons": [hack(3)]}
            Net.pages.append(url)
            n = len(Net.pages)
            return {"meta": {"total_count": 40}, "hackathons": [hack(k) for k in range((n - 1) * 9, min(n * 9, 40))]}

        def page(self, url):
            return "", "Build a robot. Robotics kits provided."
    got = list(devpost(Plan("", ["robotics"], [], []), Net(), None))
    assert len({i.url for i in got}) == 40 and len(Net.pages) == 5
    assert got[0].url == "https://h3.devpost.com/" and "Robotics kits" in got[0].text


def test_glued_search_titles_keep_only_the_first():
    from contest_radar.sources.web import first_title
    assert first_title("VLSITHON 3.0 Chip Design Competition2027 Autodesk Student Competition: Why You ...V") == "VLSITHON 3.0 Chip Design Competition"
    assert first_title("Net Zero Tech 科技國際競賽 - Facebook臺灣能創意實作競賽") == "Net Zero Tech 科技國際競賽"
    for same in ("Global Innovation Challenge 2027 ...", "2027 奇景盃 佈局競賽 - YunTech", "HackMIT2027", "Robot Contest - YouTube"):
        assert first_title(same) == same


def test_empty_search_is_retried_with_other_wording(monkeypatch):
    asked = []

    def engine(q, lang, limit):
        asked.append(q)
        return [{"url": "https://a.tw/1", "title": q, "text": ""}] if q == "半導體 競賽 2027" else []
    monkeypatch.setattr(web, "_ddgs", engine)
    cfg, empty = Settings(tavily_key=""), []
    rows = list(web.run_queries([("zh", "2027 半導體 競賽 報名"), ("en", "nothing here")], cfg, 10, attempts=3, empty=empty))
    assert len(rows) == 1 and empty == ["nothing here"]
    # 重試排在其他查詢之後，不會馬上重複同一句
    assert asked[:3] == ["2027 半導體 競賽 報名", "nothing here", "2027 半導體 競賽"]


def test_search_engine_failure_is_reported_only_when_nothing_answers(monkeypatch):
    def engine(q, lang, limit):
        if q == "壞":
            raise FetchError("搜尋引擎暫時無回應")
        return []
    monkeypatch.setattr(web, "_ddgs", engine)
    cfg = Settings(tavily_key="")
    assert list(web.run_queries([("zh", "壞"), ("zh", "好")], cfg, 10)) == []
    with pytest.raises(FetchError):
        list(web.run_queries([("zh", "壞")], cfg, 10))


def test_bhuntr_reads_matching_contests_before_newest(monkeypatch):
    home = "https://bhuntr.com/tw/competitions/"
    seen = []

    def search(queries, cfg, limit, hosts, **k):
        seen.extend(q for _, q in queries)
        return [{"url": home + "old?utm=1", "title": "半導體競賽", "text": ""}, {"url": "https://bhuntr.com/tw/other", "title": "", "text": ""}]
    monkeypatch.setattr(platforms, "run_queries", search)

    class Net:
        def fetch(self, url):
            rows = "".join(f"<url><loc>{home}{k}</loc><lastmod>{d}</lastmod></url>" for k, d in (("old", "2026-01-01"), ("new", "2026-12-01")))
            return (f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{rows}</urlset>'.encode(),)
    got = [i.url for i in platforms.bhuntr(Plan("", ["electronics"], [], [], related=["semiconductor"]), Net(), None)]
    assert got == [home + "old", home + "new", home + "old"] and seen == ["電子", "半導體", "創意獎 創新獎 大專"]
