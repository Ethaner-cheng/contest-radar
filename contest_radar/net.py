"""對外連線：擋內網位址、限制大小、遵守 robots.txt、控制同站頻率。"""
from __future__ import annotations

import ipaddress
import re
import socket
import threading
import time
import zlib
from collections.abc import Iterable, Iterator
from itertools import islice
from typing import NamedTuple
from urllib.parse import unquote, urljoin, urlsplit, urlunsplit
from urllib.request import getproxies
from urllib.robotparser import RobotFileParser

import httpcore
import httpx
from bs4 import BeautifulSoup

from . import __version__

AGENT = "ContestRadar"
UA = f"Mozilla/5.0 (compatible; {AGENT}/{__version__}; personal contest search)"
MAX_BYTES = 6_000_000
MAX_TAGS = 100_000      # 一般網頁多半不到兩萬個標籤
TOTAL = 40              # 讀一頁最多花幾秒
_IPV6_PUBLIC = ipaddress.ip_network("2000::/3")
_TRACKING = re.compile(r"^(?:utm_.*|fbclid|gclid|xmt|igsh|si|ref|ref_src|ref_medium|ref_feature|ref_content)$", re.I)


# 換行與 tab 以外的控制字元、看不見的字元、會讓文字倒著顯示的字元
_HIDDEN = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u200b\u200e\u200f\u202a-\u202e\u2060-\u2069\ufeff]")


def printable(s: str) -> str:
    """拿掉看不見的控制字元：終端機會把它們當成指令，也會讓同樣的名稱比對不起來。"""
    return _HIDDEN.sub("", s)


# 有些網站把 HTML 原封不動寫進網頁描述。只認真正的標籤名稱，內文寫的「vector<int>」不動；句尾被截斷的半個標籤也算。
_TAG = r"</?(?:p|br|div|span|strong|b|i|em|u|s|a|ul|ol|li|h[1-6]|img|table|tbody|thead|tr|td|th|font|hr|section|article|blockquote|figure|sup|sub)(?=[\s/>])[^<>]{0,400}"
_MARKUP = re.compile(rf"{_TAG}(?:>|$)", re.I)


def untag(s: str) -> str:
    """去掉寫成文字的 HTML 標籤；段落與換行標籤換成換行。"""
    if "<" not in s:
        return s
    # 從一段空白的開頭才開始比對：一長串空白時，耗時才不會隨長度平方成長
    return re.sub(r"(?<![ \t])[ \t]*\n\s*", "\n", _MARKUP.sub(lambda m: "\n" if re.match(r"</?(?:p|br|div|li|h\d|tr|section|article|blockquote)\b", m[0], re.I) else "", s)).strip()


def absolute(base: str, href: object) -> str:
    """頁面上的連結換成完整網址；寫壞的（例如 http://[bad）回傳空字串。"""
    try:
        return urljoin(base, str(href or ""))
    except ValueError:
        return ""


class Link(NamedTuple):
    text: str    # 連結文字；圖片或「Read More」用同一張卡片的標題
    url: str
    main: bool   # 在內文裡；選單、頁尾的是 False


class FetchError(Exception):
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status   # 對方有回應時的 HTTP 狀態碼


def is_public(address: str) -> bool:
    ip = ipaddress.ip_address(address.split("%")[0])
    if ip.version == 6 and ip not in _IPV6_PUBLIC:  # ::7f00:1、64:ff9b::7f00:1 這類寫法會轉回內部的 IPv4
        return False
    return ip.is_global and not ip.is_multicast


def public_addresses(host: str, port: int) -> list[str]:
    """解析網域；只要有一個位址不是公開網路就拒絕。"""
    try:
        found = list(dict.fromkeys(info[4][0] for info in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)))
    except (OSError, ValueError, UnicodeError) as e:
        raise FetchError("網域無法解析") from e
    if not all(is_public(a) for a in found):
        raise FetchError("拒絕連線到內部網路位址")
    return found


def check_public(url: str) -> None:
    try:
        p = urlsplit(url)
        host, port = p.hostname, p.port or (443 if p.scheme == "https" else 80)
    except ValueError as e:
        raise FetchError("網址格式不正確") from e
    if p.scheme not in ("http", "https") or not host:
        raise FetchError("只接受 http 或 https 網址")
    public_addresses(host, port)


class Limit(threading.local):
    """這個執行緒目前這次讀取的整體時限。"""
    at = float("inf")

    def start(self, seconds: float) -> None:
        self.at = time.monotonic() + seconds

    def cap(self, timeout: float | None) -> float | None:
        left = self.at - time.monotonic()
        if left <= 0:
            raise httpcore.ReadTimeout("超過整體時限")
        return timeout if left == float("inf") else min(timeout or left, left)


class Timed(httpcore.NetworkStream):
    """httpx 的時限只看「多久沒收到資料」。對方每隔幾秒回一個位元組就能一直拖著，所以另外算整體時限。"""

    def __init__(self, real: httpcore.NetworkStream, limit: Limit):
        self._real, self._limit = real, limit

    def read(self, max_bytes, timeout=None):
        return self._real.read(max_bytes, self._limit.cap(timeout))

    def write(self, buffer, timeout=None):
        self._real.write(buffer, self._limit.cap(timeout))

    def close(self):
        self._real.close()

    def start_tls(self, ssl_context, server_hostname=None, timeout=None):
        return Timed(self._real.start_tls(ssl_context, server_hostname, self._limit.cap(timeout)), self._limit)

    def get_extra_info(self, info):
        return self._real.get_extra_info(info)


class PublicOnly(httpcore.NetworkBackend):
    """連線當下才解析網域，並直接連到檢查過的位址；網域在檢查後改指到內網也連不進去。"""

    def __init__(self, limit: Limit | None = None):
        self._real, self._limit = httpcore.SyncBackend(), limit or Limit()

    def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
        error: Exception = httpcore.ConnectError("沒有可連線的位址")
        for address in public_addresses(host, port):
            try:
                return Timed(self._real.connect_tcp(address, port, self._limit.cap(timeout), local_address, socket_options), self._limit)
            except (httpcore.ConnectError, httpcore.ConnectTimeout) as e:
                error = e
        raise error


class ToProxy(httpcore.NetworkBackend):
    """電腦有設代理伺服器時用：連線對象是代理，網域由代理解析，所以不檢查位址，但一樣有整體時限。"""

    def __init__(self, limit: Limit):
        self._real, self._limit = httpcore.SyncBackend(), limit

    def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
        return Timed(self._real.connect_tcp(host, port, self._limit.cap(timeout), local_address, socket_options), self._limit)


def unpack(chunks: Iterable[bytes], coding: str) -> Iterator[bytes]:
    """邊收邊解壓縮，每次最多吐出 64 KB。httpx 會把收到的一塊整個解開，幾百 KB 就可能變成幾 GB。"""
    coding = coding.strip().lower()
    if coding in ("", "identity", "none", "utf-8"):  # 後兩個是網站設定錯誤，內容其實沒有壓縮
        yield from chunks
        return
    if coding not in ("gzip", "x-gzip", "deflate"):  # 我們只要求 gzip；多層壓縮或其他格式不處理
        raise FetchError("網頁的壓縮格式不支援")
    d, whole = zlib.decompressobj(47), False
    try:
        for data in chunks:
            while data:
                yield d.decompress(data, 65_536)
                data = d.unconsumed_tail
                if d.eof:
                    data, d, whole = d.unused_data, zlib.decompressobj(47), True
        yield d.flush()
    except zlib.error as e:
        if not whole:  # 完整解開之後多出來的補白不算錯
            raise FetchError("網頁的壓縮內容不正確") from e


def canonical(url: str) -> str:
    """去除追蹤參數與片段，方便比對同一網頁。"""
    p = urlsplit(url.strip())
    # 其餘參數保留原樣：重新編碼會弄壞 Big5 等非 UTF-8 的連結。
    query = "&".join(q for q in p.query.split("&") if q and not _TRACKING.match(unquote(q.split("=")[0])))
    host = (p.hostname or "").lower()
    if p.port and p.port not in (80, 443):
        host += f":{p.port}"
    return urlunsplit((p.scheme.lower(), host, p.path.rstrip("/") or "/", query, ""))


class Fetcher:
    def __init__(self, gap: float = 1.0):
        self._client = httpx.Client(headers={"User-Agent": UA, "Accept-Language": "zh-TW,zh;q=0.9,en;q=0.7", "Accept-Encoding": "gzip"},
                                    timeout=httpx.Timeout(12, connect=6), follow_redirects=False)
        self._limit = Limit()
        self._client._transport._pool._network_backend = PublicOnly(self._limit)  # httpx 沒有公開的設定方式；測試會確認有生效
        for proxy in filter(None, self._client._mounts.values()):
            proxy._pool._network_backend = ToProxy(self._limit)
        self._gap = gap
        self._proxied = bool(getproxies())  # 走代理時，連線對象是代理本身
        self._next: dict[str, float] = {}
        self._robots: dict[str, RobotFileParser | None] = {}
        self._lock = threading.Lock()

    def close(self) -> None:
        self._client.close()

    def _wait(self, host: str) -> None:
        with self._lock:
            now = time.monotonic()
            at = max(now, self._next.get(host, 0))
            self._next[host] = at + self._gap
        time.sleep(max(0, at - now))

    def _get(self, url: str, obey_robots: bool) -> tuple[bytes, str, str]:
        for _ in range(6):
            check_public(url)
            if obey_robots and not self.allowed(url):
                p = urlsplit(url)
                rules = self._robots.get(f"{p.scheme}://{p.netloc}")
                raise FetchError("暫時讀不到網站的 robots.txt，先不讀取" if rules and rules.disallow_all else "網站的 robots.txt 不允許讀取")
            self._wait(urlsplit(url).netloc)
            self._limit.start(TOTAL)
            with self._client.stream("GET", url) as r:
                # 檢查網域和真正連線之間，對方可能把網域改指到內網，所以再看一次實際連到的位址。
                peer = (s := r.extensions.get("network_stream")) and s.get_extra_info("server_addr")
                if peer and not self._proxied and not is_public(peer[0]):
                    raise FetchError("拒絕連線到內部網路位址")
                if r.is_redirect:
                    if not (url := absolute(url, r.headers.get("location"))):
                        raise FetchError("重新導向的網址不正確")
                    continue
                if r.status_code >= 400:
                    raise FetchError(f"HTTP {r.status_code}", r.status_code)
                buf = bytearray()
                for chunk in unpack(r.iter_raw(), r.headers.get("content-encoding", "")):
                    buf += chunk
                    if len(buf) > MAX_BYTES:
                        raise FetchError("網頁過大")
                return bytes(buf), r.headers.get("content-type", ""), url
        raise FetchError("重新導向次數過多")

    def _rules(self, root: str) -> RobotFileParser | None:
        """網站的 robots.txt；None 代表沒有限制。"""
        parser = RobotFileParser()
        for _ in range(2):  # 偶爾一次逾時，不該讓整個來源在這次搜尋消失
            try:
                body, ctype, _url = self._get(root + "/robots.txt", obey_robots=False)
                if "html" in ctype.lower():
                    return None
                parser.parse(body.decode("utf-8", "replace").splitlines())
                return parser
            except (FetchError, httpx.HTTPError) as e:
                # RFC 9309：沒有這個檔案（4xx）代表沒有限制；伺服器出錯、要求放慢（429）或連不上時不知道規則，先不讀。
                if isinstance(e, FetchError) and (e.status or 0) < 500 and e.status != 429:
                    return None
        parser.disallow_all = True
        return parser

    def allowed(self, url: str) -> bool:
        p = urlsplit(url)
        root = f"{p.scheme}://{p.netloc}"
        if root not in self._robots:
            self._robots[root] = self._rules(root)
        rp = self._robots[root]
        return rp is None or rp.can_fetch(AGENT, url)

    def fetch(self, url: str) -> tuple[bytes, str, str]:
        """回傳 (內容, content-type, 最終網址)。"""
        try:
            return self._get(url, obey_robots=True)
        except httpx.TimeoutException as e:
            raise FetchError("網站太久沒有回應") from e
        except (httpx.HTTPError, httpx.InvalidURL) as e:
            raise FetchError(f"連線失敗（{type(e).__name__}）") from e

    def json(self, url: str):
        import json
        try:
            return json.loads(self.fetch(url)[0])
        except ValueError as e:
            raise FetchError("回傳內容不是 JSON") from e

    def text(self, url: str) -> str:
        body, ctype, _ = self.fetch(url)
        return decode(body, m[1] if (m := _CHARSET.search(ctype)) else "")

    def open(self, url: str) -> tuple[str, str, list[Link]]:
        """回傳 (標題, 純文字, 頁面上的連結)。"""
        body, ctype, final = self.fetch(url)
        if "html" not in ctype.lower():
            raise FetchError("不是網頁")
        title, text, links = read_html(body, m[1] if (m := _CHARSET.search(ctype)) else "", final)
        if not text.strip() and not links:  # 擋機器人的網站回的空殼，不能當成讀過了
            raise FetchError("網頁沒有內容，可能不讓程式讀取")
        return title, text, links

    def page(self, url: str) -> tuple[str, str]:
        """回傳 (標題, 純文字)。"""
        return self.open(url)[:2]


# 網頁可以宣告的編碼。只收這些：Python 還認得 punycode 之類，解碼時間會隨長度平方成長。
_CODECS = {"gb2312": "gb18030", "gbk": "gb18030", "gb18030": "gb18030", "shift_jis": "cp932", "x-sjis": "cp932", "euc-jp": "euc_jp",
           "euc-kr": "cp949", "ks_c_5601-1987": "cp949", **dict.fromkeys(("big5", "big5-hkscs", "x-x-big5", "cp950", "ms950"), "cp950")}
_META = re.compile(r"<meta\b[^>]{0,300}?charset\s*=\s*[\"']?([\w\-]+)", re.I)  # 不看 <script charset="utf-8">，那是別的檔案的編碼
_CHARSET = re.compile(r"charset\s*=\s*[\"']?([\w\-]+)", re.I)


def decode(body: bytes, header: str = "") -> str:
    """位元組換成文字。讀得成 UTF-8 就是 UTF-8；不是的話，依序看網頁自己、伺服器標頭怎麼寫，都沒寫再看像不像 Big5。"""
    if body[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return body.decode("utf-16", "replace")
    text = body.decode("utf-8-sig", "replace")
    if not (bad := text.count("\ufffd")) or len(re.findall(r"[^\x00-\x7f]", text)) > 2 * bad:  # 只壞了幾個字的 UTF-8
        return text
    for said in (m[1] if (m := _META.search(body[:20_000].decode("latin-1"))) else "", header):
        if name := _CODECS.get(said.lower()):
            return body.decode(name, "replace")
    guess = body.decode("cp950", "replace")
    if re.search(r"[\u4e00-\u9fff]{4}", guess) and guess.count("\ufffd") * 20 < len(guess):  # 西歐文字誤當 Big5 時，不會連續四個都是漢字
        return guess
    return body.decode("cp1252", "replace")


# 這些連結文字看不出連到什麼，要看旁邊的標題
_READ_MORE = re.compile(r"\W*(?:(?:read|learn|see|view|find out|get|show|discover|explore)\b.{0,30}|more|details?|here|click here|apply(?: now)?|register(?: now)?|website|"
                        r"(?:查看|了解|觀看|閱讀)?(?:更多|詳情|詳細|全文|內容|內文).{0,4}|點我.{0,4}|前往.{0,6}|(?:立即|我要)?報名|連結|官網|網站)\W*", re.I)
_HEADING = re.compile(r"^h[1-6]$")
MAX_LINKS = 800


def links_of(soup: BeautifulSoup, base: str) -> list[Link]:
    """頁面上連到其他網頁的連結。同一個網址只留一個：內文裡的優先，其次是先出現的。"""
    out: dict[str, Link] = {}
    beside: dict[int, list] = {}
    clean = lambda s: re.sub(r"\s+", " ", printable(str(s or ""))).strip()  # noqa: E731
    for a in soup.find_all("a", href=True, limit=MAX_LINKS):
        url = absolute(base, a["href"]).split("#")[0]
        if not url.startswith(("http://", "https://")) or len(url) > 1000:
            continue
        text = clean(a.get_text(" ", strip=True)) or clean(a.get("aria-label") or a.get("title"))
        if not text or _READ_MORE.fullmatch(text):
            box = a
            for _ in range(4):
                if (box := box.parent) is None:
                    break
                if (heads := beside.get(id(box))) is None:  # 每個區塊只看一次、只看前面一段，連結很多時才不會把整頁翻好幾百遍
                    heads = beside[id(box)] = [t for t in islice(box.descendants, 2000) if t.name and _HEADING.match(t.name)][:2]
                if heads:
                    text = clean(heads[0].get_text(" ", strip=True)) if len(heads) == 1 else ""
                    break
            else:
                text = ""
        try:
            key = canonical(url)
        except ValueError:  # 連接埠寫錯之類的網址
            continue
        if text and not (key in out and out[key].main):
            main = a.find_parent(["nav", "footer", "aside", "header"]) is None
            if main or key not in out:
                out[key] = Link(text[:300], url, main)
    return list(out.values())


def html_to_text(body: bytes | str, charset: str = "") -> tuple[str, str]:
    """回傳 (標題, 純文字)。"""
    return read_html(body, charset)[:2]


def read_html(body: bytes | str, charset: str = "", base: str = "") -> tuple[str, str, list[Link]]:
    """回傳 (標題, 純文字, 連結)；有給網頁自己的網址 base 才取連結。"""
    html = body if isinstance(body, str) else decode(body, charset)
    soup = BeautifulSoup("<".join(html.split("<", MAX_TAGS)[:MAX_TAGS]), "html.parser")
    links = links_of(soup, base) if base else []
    metas = []
    title = ""
    for sel in ('meta[property="og:title"]', 'meta[name="twitter:title"]'):
        if (t := soup.select_one(sel)) and t.get("content"):
            title = str(t["content"]).strip()
            break
    if not title and soup.title:
        title = soup.title.get_text(" ", strip=True)
    for sel in ('meta[name="description"]', 'meta[property="og:description"]'):
        if (t := soup.select_one(sel)) and t.get("content"):
            metas.append(untag(str(t["content"])).strip())
            break
    for tag in soup(["script", "style", "noscript", "nav", "footer", "aside", "svg", "iframe", "template",
                     "select", "button", "input", "textarea", "datalist"]):
        tag.decompose()  # 不移除 form：許多學校與政府網站（ASP.NET）把整頁包在 form 裡
    articles = soup.find_all("article")
    root = soup.find("main") or (articles[0] if len(articles) == 1 else None) or soup.body or soup
    text = root.get_text("\n", strip=True)
    if len(text) < 200 and soup.body:
        text = soup.body.get_text("\n", strip=True)
    text = re.sub(r"\n{2,}", "\n", printable("\n".join([*metas, text]))).strip()
    return re.sub(r"\s+", " ", printable(re.sub(r"\s", " ", title))).strip()[:300], text[:60_000], links
