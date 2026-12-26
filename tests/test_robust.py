"""異常狀況：壞網頁、按停止、連接埠被占用、筆數變多。"""
import threading
import time
from datetime import date, timedelta

import pytest

from contest_radar import cli, pipeline
from contest_radar.config import Settings
from contest_radar.db import Database, norm_name
from contest_radar.models import Plan, RawItem
from contest_radar.net import FetchError, Fetcher, is_public
from contest_radar.pipeline import Progress, Request, Runner
from contest_radar.sources import Source, web


def run_with(monkeypatch, items):
    monkeypatch.setattr(pipeline, "SOURCE_BY_KEY", {"web": Source("web", "一般網頁", "web", lambda *a: iter(items))})
    db = Database(":memory:")
    p = Progress(db.start_run("x"))
    Runner(db, Settings(ai_provider="none")).run(Request(domains=["space"], sources=["web"], use_ai=False), p)
    return p, db.query(status="all")


def test_one_bad_page_does_not_fail_the_run(monkeypatch):
    real = pipeline.from_rules
    monkeypatch.setattr(pipeline, "from_rules", lambda i, *a: 1 / 0 if "bad" in i.url else real(i, *a))
    body = "火箭競賽 報名截止：" + (date.today() + timedelta(days=30)).isoformat()
    p, rows = run_with(monkeypatch, [RawItem("web", f"https://{h}.tw/1", "天馬盃火箭競賽", body, fetchable=False) for h in ("bad", "good")])
    assert p.phase == "done" and [r["url"] for r in rows] == ["https://good.tw/1"]


def test_stop_ends_pending_queries(monkeypatch):
    asked = []
    plan = Plan("", ["space"], [("zh", str(i)) for i in range(9)], [])

    def search(q, *a):
        asked.append(q)
        plan.stop.set()
        return []
    monkeypatch.setattr(web, "_ddgs", search)
    assert list(web.run_queries(plan.queries, Settings(tavily_key=""), 10, stop=plan.stop)) == [] and len(asked) == 1


@pytest.mark.parametrize("address, ok", [("8.8.8.8", True), ("2001:4860:4860::8888", True), ("224.0.0.1", False), ("::7f00:1", False),
                                         ("64:ff9b::7f00:1", False), ("::ffff:10.0.0.1", False), ("fe80::1%eth0", False)])
def test_public_addresses(address, ok):
    assert is_public(address) is ok


def test_rejects_when_connected_address_is_internal(monkeypatch):
    """檢查網域時是外部位址、真正連線時卻連到本機，也要擋下。"""
    import http.server
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), http.server.SimpleHTTPRequestHandler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setattr("contest_radar.net.check_public", lambda url: None)
    monkeypatch.setattr("contest_radar.net.getproxies", dict)
    net = Fetcher(gap=0)
    try:
        with pytest.raises(FetchError, match="內部"):
            net._get(f"http://127.0.0.1:{srv.server_port}/", obey_robots=False)
    finally:
        net.close()
        srv.shutdown()
        srv.server_close()


def test_internal_host_never_receives_a_request(monkeypatch):
    """網域先回報外部位址、連線時改指到內網：不只擋下回應，連請求都不能送出去。"""
    import http.server
    import socket
    hits = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append(self.path)
            self.send_response(200)
            self.end_headers()

        def log_message(self, *a):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    answers = iter(["93.184.216.34"])
    monkeypatch.setattr(socket, "getaddrinfo", lambda host, port, *a, **k: [(2, 1, 6, "", (next(answers, "127.0.0.1"), port))])
    monkeypatch.setattr("contest_radar.net.getproxies", dict)
    net = Fetcher(gap=0)
    try:
        with pytest.raises(FetchError, match="內部"):
            net._get(f"http://rebind.example:{srv.server_port}/latest/meta-data", obey_robots=False)
        assert hits == []
    finally:
        net.close()
        srv.shutdown()
        srv.server_close()


def test_busy_port_is_explained(monkeypatch, capsys):
    opened = []
    monkeypatch.setattr(cli, "busy", lambda port: True)
    monkeypatch.setattr(cli.webbrowser, "open", opened.append)
    monkeypatch.setattr("sys.argv", ["contest-radar"])
    monkeypatch.setattr(cli, "running", lambda url: True)
    assert cli.main() == 0 and opened == ["http://127.0.0.1:8765"]
    monkeypatch.setattr(cli, "running", lambda url: False)
    assert cli.main() == 1 and "--port 8766" in capsys.readouterr().out


def test_listing_stays_fast_with_many_contests():
    db = Database(":memory:")
    signs = "甲乙丙丁戊己庚辛壬癸子丑寅卯辰巳午未申酉"
    names = [f"{a}{b}{c}盃機器人競賽" for a in signs for b in signs[:10] for c in signs[:8]]
    db._c.executemany("INSERT INTO contests(name,norm,url,first_seen,last_seen) VALUES(?,?,?,?,?)",
                      [(n, norm_name(n), f"https://a.tw/{i}", "2026-01-01", date.today().isoformat()) for i, n in enumerate(names)])
    t = time.process_time()
    assert len(db.query(status="open", limit=5000)) == 1600
    assert time.process_time() - t < 2   # 以前要兩兩比對，約需十秒


@pytest.mark.parametrize("unit", ["\n", "0", "主辦單位:", "2027/1/1 ", "proposal ", "(", "舉辦「", "甲組：1月1日 "])
def test_hostile_page_text_does_not_hang(unit):
    """任何人都能在網頁放一長串重複文字，解析時間不能隨長度平方成長。"""
    from contest_radar.pipeline import from_rules
    from contest_radar.sources.platforms import _bee_deadline
    text = (unit * 40000)[:40000]
    start = time.process_time()
    from_rules(RawItem("web", "https://a.tw/1", "無人機競賽 2027", "x"), "無人機競賽 2027", "無人機 競賽 無人機 競賽\n" + text)
    _bee_deadline("Next deadline\nCloses Feb 1, 2027\n" + text)
    assert time.process_time() - start < 6
