"""對外連線：擋內網位址、限制大小、遵守 robots.txt、控制同站頻率。"""
from __future__ import annotations

import ipaddress
import re
import socket
import threading
import time
import zlib
from collections import Counter
from collections.abc import Iterable, Iterator
from itertools import islice
from typing import NamedTuple
from urllib.parse import unquote, urljoin, urlsplit, urlunsplit
from urllib.request import getproxies
from urllib.robotparser import RobotFileParser

import httpcore
import httpx
from bs4 import BeautifulSoup, CData, NavigableString, Tag

from . import __version__
from .dates import new_day_after, normalize, undate

AGENT = "ContestRadar"
UA = f"Mozilla/5.0 (compatible; {AGENT}/{__version__}; personal contest search)"
MAX_BYTES = 6_000_000
MAX_TAGS = 100_000      # 一般網頁多半不到兩萬個標籤
MAX_DEPTH = 512         # 標籤一層包一層，瀏覽器也只認到 512 層
TOTAL = 40              # 讀一頁最多花幾秒，包含重新導向與讀 robots.txt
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

    def left(self) -> float:
        return self.at - time.monotonic()

    def cap(self, timeout: float | None) -> float | None:
        left = self.left()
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
        time.sleep(at - now)
        self._limit.at += at - now  # 我們自己排隊的時間，不算在對方頭上

    def _get(self, url: str, obey_robots: bool) -> tuple[bytes, str, str]:
        for _ in range(6):
            check_public(url)
            if obey_robots and not self.allowed(url):
                p = urlsplit(url)
                rules = self._robots.get(f"{p.scheme}://{p.netloc}")
                raise FetchError("暫時讀不到網站的 robots.txt，先不讀取" if rules and rules.disallow_all else "網站的 robots.txt 不允許讀取")
            self._wait(urlsplit(url).netloc)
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
        parser, fair = RobotFileParser(), self._limit.left() > TOTAL / 2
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
                if isinstance(e, httpx.TimeoutException) and not fair:  # 時間是前面轉過來的網站用掉的，只放棄這一頁，不記成這個網站不准讀
                    raise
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
        self._limit.start(TOTAL)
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
_HEADINGS = {"h1", "h2", "h3", "h4", "h5", "h6"}
_CHROME = {"nav", "footer", "aside", "header"}
# 不是內文。沒有 form：許多學校與政府網站（ASP.NET）把整頁包在 form 裡
_NOT_TEXT = {"script", "style", "noscript", "nav", "footer", "aside", "svg", "iframe", "template", "select", "button", "input", "textarea", "datalist"}
_CROSSED_OUT = {"del", "s", "strike"}
MAX_LINKS = 800
FILE = r"\.(?:pdf|docx?|pptx?|xlsx?|od[ts]|zip|rar|7z|jpe?g|png|gif|webp|svg|mp[34]|ics)"
# 分享鈕、社群帳號、圖片與附件，不是介紹某一場的網頁
_NOT_A_PAGE = re.compile(r"^https?://(?:[\w-]+\.)*(?:(?:facebook|instagram|threads|twitter|x|linkedin|pinterest|plurk|youtube|whatsapp|reddit|weibo|line|t|telegram|wa|addtoany|tiktok|flickr|spotify|vimeo|discord)\.(?:com|net|me)|youtu\.be|lin\.ee|discord\.gg|bsky\.app)(?:[/?]|$)|"
                         rf"[?&]share=|{FILE}(?:\?|$)", re.I)


class Page(BeautifulSoup):
    """標籤一直沒關閉時，先關掉最裡面的。不然包了幾萬層，每讀一個連結都要從頭走到底。"""

    def reset(self):
        super().reset()
        self.early = Counter()  # 先關掉的標籤各有幾個

    def handle_starttag(self, name, *a, **k):
        if len(self.tagStack) > MAX_DEPTH:
            self.endData()
            self.early[self.currentTag.name] += 1
            self.popTag()
        return super().handle_starttag(name, *a, **k)

    def handle_endtag(self, name, *a, **k):
        if self.early[name]:  # 這是先關掉的那一個的結尾，不能拿去關外層同名的，否則後面的內容會跑到內文外面
            self.endData()
            self.early[name] -= 1
            return
        super().handle_endtag(name, *a, **k)
        if len(self.tagStack) < MAX_DEPTH:
            self.early.clear()


def _words(tag: Tag) -> str:
    """標籤裡的文字，只看前面一段。沒關閉的連結會把後面整頁都包進來。"""
    out, size = [], 0
    for s in tag.stripped_strings:
        out.append(s[:300])
        if (size := size + len(s)) >= 300 or len(out) >= 40:
            break
    return " ".join(out)


def links_of(tags: list[Tag], base: str) -> list[Link]:
    """整頁的標籤裡，連到其他網頁的連結。同一個網址只留一個：內文裡的優先，其次是先出現的。"""
    clean = lambda s: re.sub(r"\s+", " ", printable(str(s or ""))).strip()  # noqa: E731
    # 先把整頁看一遍記下來。每個連結各自往上、往下找的話，連結很多的網頁會讓程式停住幾十秒
    chrome: dict[int, bool] = {}  # 在選單、頁尾裡
    for t in tags:
        chrome[id(t)] = t.name in _CHROME or chrome.get(id(t.parent), False)
    heads: dict[int, tuple[int, Tag | None]] = {}  # 每個區塊裡面有幾個標題、第一個是哪個
    for t in reversed(tags):
        n, first = heads.get(id(t), (0, None))
        if t.name in _HEADINGS:
            n, first = n + 1, t
        if n:
            heads[id(t.parent)] = (heads.get(id(t.parent), (0, None))[0] + n, first)

    found, shared = [], {}
    for a in [t for t in tags if t.name == "a" and t.has_attr("href")][:MAX_LINKS]:
        url = absolute(base, a["href"]).split("#")[0]
        if not url.startswith(("http://", "https://")) or len(url) > 1000:
            continue
        try:
            key = canonical(url)
        except ValueError:  # 連接埠寫錯之類的網址
            continue
        text, under = clean(_words(a)) or clean(a.get("aria-label") or a.get("title")), None
        if not text or _READ_MORE.fullmatch(text):
            if _NOT_A_PAGE.search(url):  # 也不能算進「同一個標題底下有幾個連結」，否則卡片上的分享圖示會讓整張卡片被當成一區
                continue
            box, label, text = a, text, ""
            for _ in range(4):
                if (box := box.parent) is None:
                    break
                n, first = heads.get(id(box), (0, None))
                if n:
                    if n == 1:
                        text, under = clean(_words(first)), (id(first), label)
                        shared.setdefault(under, set()).add(key)
                    break
        if text:
            found.append((key, Link(text[:300], url, not chrome[id(a)]), under))
    out: dict[str, Link] = {}
    for key, link, under in found:
        if len(shared.get(under, ())) > 2:  # 同一個標題底下好幾個「詳情」：是整區的標題，不是哪一場的名稱
            continue
        if key not in out or link.main and not out[key].main:
            out[key] = link
    return list(out.values())


def crossed_out(t: Tag) -> bool:
    """劃掉的字，例如延期前的舊日期，或已經過了的截止日。很長的多半是標籤忘了關，不是真的劃掉。"""
    if t.name not in _CROSSED_OUT and "line-through" not in str(t.get("style") or "").lower():
        return False
    inside = list(islice(t.descendants, 30))
    return len(inside) < 30 and sum(len(x.strip()) for x in inside if isinstance(x, NavigableString)) <= 200


def _without_old_days(rows: list[tuple[str, Tag | None]]) -> Iterator[str]:
    """拿掉劃掉的舊日期。後面沒寫新日期的留著：那是過了截止日才劃掉的。"""
    i = 0
    while i < len(rows):
        j, mark = i + 1, rows[i][1]
        while mark is not None and j < len(rows) and rows[j][1] is mark:
            j += 1
        said = [s for s, _ in rows[i:j]]
        if mark is not None and new_day_after(" ".join(said), " ".join(s for s, _ in rows[j:j + 3])[:120]):
            said = [s for x in said if re.search(r"\w", s := undate(normalize(x)))]  # 「報名截止：」留著，後面的新日期才知道是什麼
        yield from said
        i = j


def html_to_text(body: bytes | str, charset: str = "") -> tuple[str, str]:
    """回傳 (標題, 純文字)。"""
    return read_html(body, charset)[:2]


def read_html(body: bytes | str, charset: str = "", base: str = "") -> tuple[str, str, list[Link]]:
    """回傳 (標題, 純文字, 連結)；有給網頁自己的網址 base 才取連結。"""
    html = body if isinstance(body, str) else decode(body, charset)
    soup = Page("<".join(html.split("<", MAX_TAGS)[:MAX_TAGS]), "html.parser")
    tags = soup.find_all(True)
    cut: dict[int, Tag] = {}   # 劃掉的字，各在哪一個標籤裡
    skip: dict[int, bool] = {}  # 不是內文的標籤，連同包在裡面的。只記下來，不從網頁裡拿掉：一個一個拿掉，標籤很多時要幾十秒
    kept: dict[str, list[Tag]] = {"main": [], "article": [], "body": []}
    meta: dict[tuple[str, object], str] = {}
    for t in tags:
        skip[id(t)] = t.name in _NOT_TEXT or skip.get(id(t.parent), False)
        if (old := cut.get(id(t.parent))) is not None or crossed_out(t):
            cut[id(t)] = t if old is None else old
        if t.name in kept and not skip[id(t)]:
            kept[t.name].append(t)
        elif t.name == "meta" and t.get("content"):
            for attr in ("property", "name"):
                meta.setdefault((attr, t.get(attr)), str(t["content"]).strip())

    def words(root: Tag) -> str:
        rows = [(s, cut.get(id(x.parent))) for x in root.descendants if type(x) in (NavigableString, CData) and not skip.get(id(x.parent)) and (s := x.strip())]
        return "\n".join(_without_old_days(rows) if cut else (s for s, _ in rows))

    title = meta.get(("property", "og:title")) or meta.get(("name", "twitter:title")) or (soup.title.get_text(" ", strip=True) if soup.title else "")
    about = untag(meta.get(("name", "description")) or meta.get(("property", "og:description")) or "")
    root = kept["main"] or (kept["article"] if len(kept["article"]) == 1 else []) or kept["body"] or [soup]
    text = words(root[0])
    if len(text) < 200 and kept["body"]:
        text = words(kept["body"][0])
    text = re.sub(r"\n{2,}", "\n", printable(f"{about}\n{text}")).strip()
    return re.sub(r"\s+", " ", printable(re.sub(r"\s", " ", title))).strip()[:300], text[:60_000], links_of(tags, base) if base else []
