import socket

import pytest

from contest_radar.net import Fetcher, FetchError, canonical, check_public, html_to_text


@pytest.mark.parametrize("url", [
    "http://127.0.0.1/", "http://localhost:8765/", "http://169.254.169.254/latest", "http://[::1]/", "http://10.0.0.1/",
    "http://[::ffff:127.0.0.1]/", "file:///etc/passwd", "ftp://example.com/", "http:///x"])
def test_blocks_internal(url):
    with pytest.raises(FetchError):
        check_public(url)


def test_blocks_public_name_with_private_ip(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(2, 1, 6, "", ("192.168.1.5", 80))])
    with pytest.raises(FetchError):
        check_public("http://evil.example/")


def test_page_without_any_content_counts_as_unread(monkeypatch):
    """擋機器人的網站會回一個空殼。當成讀過的話，之後 30 天都不會再讀，搜尋摘要也會被空白蓋掉。"""
    shell = b'<html><head><meta name="robots" content="noindex"><script src="/_check?1"></script></head><body></body></html>'
    monkeypatch.setattr(Fetcher, "fetch", lambda self, url: (shell, "text/html", url))
    net = Fetcher()
    with pytest.raises(FetchError):
        net.open("https://zigidea.example/")
    net.close()


def test_canonical():
    assert canonical("HTTPS://A.tw/x/?utm_source=f&id=3&fbclid=9#top") == "https://a.tw/x?id=3"


def test_html_to_text():
    title, text = html_to_text("<title>T</title><meta name=description content='報名至'><nav>選單</nav><main>內容<script>x()</script></main>")
    assert title == "T" and "內容" in text and "報名至" in text and "x()" not in text


def test_crossed_out_text_is_not_read():
    """延期的時候常把舊的日期劃掉，旁邊寫新的：劃掉的不算數。"""
    for old in ("<del>2027/1/5</del>", "<s>2027/1/5</s>", "<strike><b>2027/1/5</b></strike>", "<span style='color:red; text-decoration: line-through;'>2027/1/5</span>", "<span style='TEXT-DECORATION-LINE:LINE-THROUGH'>2027/1/5</span>"):
        text = html_to_text(f"<title>T</title><main><p>報名截止：{old} 2027/1/15</p><p>歡迎參加</p></main>")[1]
        assert "2027/1/5" not in text and "2027/1/15" in text and "歡迎參加" in text, old
    # 標籤忘了關，不能把後面整頁都當成劃掉的
    long = "".join(f"<p>第 {i} 項規則說明文字</p>" for i in range(60))
    assert "第 59 項" in html_to_text(f"<title>T</title><main><p>甲</p><s>2027/1/5{long}</main>")[1]
