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
