"""一般網頁與社群平台搜尋。

社群平台不登入、不抓貼文全文，只使用搜尋引擎已公開的標題與摘要。
"""
from __future__ import annotations

import re
import threading
import time
from collections.abc import Callable, Iterable
from datetime import date, timedelta
from urllib.parse import urlsplit

import httpx

from ..config import Settings
from ..db import _BARE as _NO_NAME
from ..db import norm_name, topic_only
from ..domains import BY_KEY, has_contest_word, own_post
from ..models import Plan, RawItem
from ..net import FetchError, Fetcher

SOCIAL_HOSTS = {
    "facebook": ("facebook.com",),
    "instagram": ("instagram.com",),
    "threads": ("threads.com", "threads.net"),
    "x": ("x.com", "twitter.com"),
    "youtube": ("youtube.com", "youtu.be"),
}
_ALL_SOCIAL = {h: k for k, hs in SOCIAL_HOSTS.items() for h in hs}
# 後段是網域查詢站，會把代管單位寫成主辦。要從網域的一段開頭比對，否則 host.io 會連 ghost.io 上的網站也擋掉。
_SKIP = re.compile(r"(?:^|\.)(?:wikipedia\.org|wiktionary\.org|dcard\.tw|amazon\.|shopee\.|pinterest\.|linkedin\.com|reddit\.com|"
                   r"host\.io|whois\.|similarweb\.com|builtwith\.com|urlscan\.io|ipinfo\.io)")

SOCIAL_DOMAINS = 5   # 每個社群平台最多替幾個領域各查一句中文、一句英文

# 免金鑰搜尋共用一個節流器，避免短時間大量查詢造成對方負擔或被限流。
_lock = threading.Lock()
_last = 0.0
_GAP = 1.2
_CJK = re.compile(r"[\u4e00-\u9fff]")


# 只收單篇貼文或影片；個人檔案與首頁不是競賽資訊。
_POST = {
    "facebook": re.compile(r"/(?:posts|photos?|videos|events|permalink|share|reel)(?:/|\.php)|/groups/[^/]+/(?:posts|permalink)/|story\.php"),
    "instagram": re.compile(r"/(?:p|reel|tv)/"),
    "threads": re.compile(r"/post/"),
    "x": re.compile(r"/status/"),
    "youtube": re.compile(r"/watch|/shorts/|/live/|youtu\.be/"),
}
_BARE = re.compile(r"^(?:www\.)?(?:facebook|instagram|threads|x|youtube)?(?:\.com|\.net)?$", re.I)


# 「某某人 on Instagram: "內文…"」只留內文；影片標題去掉結尾的平台名。
_POSTER = re.compile(r"^.{0,80}? (?:on|在) (?:Instagram|Threads|Facebook|X)(?:上)?\s*[:：]\s*|\s+-\s+YouTube(?=$|[^A-Za-z ]|[A-Z]).*$")


# 搜尋引擎偶爾把下一筆的標題直接黏在後面，只留第一筆。
_GLUED = re.compile(r"(?:\s*(?:\.\.\.|…)(?=[^\s.])|\s+-\s+(?:YouTube|Facebook|Instagram)(?=[^\s|])|(?<=[a-z])(?=20\d\d )).*$", re.S)


def first_title(title: str) -> str:
    m = _GLUED.search(title, 10)
    return title[:m.start()] if m else title


def is_post(url: str, kind: str) -> bool:
    return bool(_POST[kind].search(url))


# 搜尋引擎只給貼文的前幾個字：「It's that time ...」
_CUT_OFF = re.compile(r"\s*(?:\.\.\.|…)\s*(?:-\s*(?:Instagram|Facebook|Threads|YouTube)\s*)?$")
_WORD = r"(?:(?:[A-Z]\.){2,}|[A-Z][\w'’&+-]*(?:\.[\w'’&+-]+)*)"  # 句點後面接空白就是下一句了
_EVENT = r"(?i:hackathon|datathon|ideathon|codefest|challenge|competition|contest|olympiad|championship|tournament|cup|prize)"
_NAMED = re.compile(rf"(?<![(\w$#@/])(?:(?:19|20)\d\d\s+)?{_WORD}(?:\s+(?:(?:of|and|in|for|&)\s+)?(?:{_WORD}|\d+(?:\.\d+)*|\([A-Z][\w&-]*\))){{0,9}}?"
                    rf"(?:\s+{_EVENT})+(?!\w)(?:\s+(?:19|20)\d\d\b)?")
# 「Registration is open for 某某 Challenge」「Introducing our NEW 某某 Hackathon」前面的招呼語不是名稱
_ASK = re.compile(r"^(?:(?:registrations?|applications?|submissions?|deadline|register|apply|join|introducing|announcing|presenting|welcome|meet|new|the|our|this|is|are|now|open|live|for|to|at|in|of|and|(?:jan|feb|mar|apr|may|june?|july?|aug|sept?|oct|nov|dec)[a-z]*\.? \d{1,2})\s+)+", re.I)


def name_in_post(text: str) -> str:
    """貼文裡寫出的英文競賽名稱。沒有，或一口氣介紹好幾場，就回傳空字串。"""
    found = {}
    for m in _NAMED.finditer(text):
        name = _ASK.sub("", m[0])
        plain = re.sub(_EVENT, "contest", re.sub(r"\s*\b(?:19|20)\d\d\b\s*", " ", name).strip())
        # 「AI Hackathon」「High School Tournament」誰都能用；「International Drone Olympiad」夠長，是名稱
        if " " in plain and not _NO_NAME.fullmatch(plain) and (plain.count(" ") > 1 or not topic_only(norm_name(plain))):
            found.setdefault(re.sub(r"\d", "", norm_name(name)), name)
    return next(iter(found.values())) if 1 <= len(found) <= 2 else ""


# 「黑客松（Hackathon）就是一群人…」在解釋什麼是黑客松；「某某競賽是一場…」前面有名字，不算
_EXPLAINS = re.compile(r"(?<![\w\u4e00-\u9fff])(?:競賽|比賽|[黑駭]客松|hackathon)\W{0,3}(?:hackathon)?\W{0,3}(?:就是|是指|是什麼|是一[群種場個])|什麼是\W?(?:[黑駭]客松|hackathon)", re.I)


def post_title(title: str, text: str) -> str:
    """社群標題常只有平台、帳號名稱，或只截到貼文的前幾個字；改用內文寫出的競賽名稱。看不出是哪一場就回傳空字串。"""
    if _BARE.match(title.strip()):
        return name_in_post(text) or re.split(r"[\n。!！]", text.strip(), maxsplit=1)[0][:100]
    title = _POSTER.sub("", title).strip(" \"“”:：")
    if _EXPLAINS.search(title):
        title = " ".join(s for s in re.split(r"(?<=[。!?！？])\s*", title) if not _EXPLAINS.search(s)).strip()
    cut = _CUT_OFF.search(title) if not _CJK.search(title) else None
    if not cut and has_contest_word(title):
        return title
    return name_in_post(f"{title[:cut.start()] if cut else title}\n{text}") or ("" if cut else title)


def social_of(url: str) -> str | None:
    host = (urlsplit(url).hostname or "").lower()
    return next((k for h, k in _ALL_SOCIAL.items() if host == h or host.endswith("." + h)), None)


_AGO = re.compile(r"^\s*(\d+)\s*(?:(days?|天)|hours?|hrs?|小時|min(?:ute)?s?|分鐘)\s*(?:ago|前)\s*·\s*", re.I)


def dated(text: str, today: date) -> str:
    """摘要開頭的「5 days ago ·」過幾天再讀就不對了，改寫成日期。"""
    m = _AGO.match(text)
    return f"{today - timedelta(days=int(m[1]) if m[2] else 0):%b %d, %Y} · {text[m.end():]}" if m else text


def _ddgs(query: str, lang: str, limit: int, page: int = 1) -> list[dict]:
    global _last
    from ddgs import DDGS
    from ddgs.exceptions import DDGSException
    region = "tw-tzh" if lang == "zh" else "us-en"
    with _lock:
        time.sleep(max(0.0, _last + _GAP - time.monotonic()))
        _last = time.monotonic()
    try:
        rows = DDGS(timeout=10).text(query, region=region, max_results=limit, page=page, backend="yahoo")
    except DDGSException as e:
        if "No results" in str(e):
            return []
        raise FetchError("搜尋引擎暫時無回應") from e
    texts = [dated(t, date.today()) for t in own_texts([r.get("body") or "" for r in rows])]
    return [{"url": r["href"], "title": first_title(r["title"]), "text": t}
            for r, t in zip(rows, texts) if r.get("href", "").startswith(("http://", "https://"))]


def own_texts(bodies: list[str]) -> list[str]:
    """搜尋頁的版面是巢狀的，每一筆摘要後面都黏著後面所有結果的摘要；只留下自己的，才不會抄到別場的領域與截止日。"""
    heads = [b.strip()[:30] for b in bodies if len(b.strip()) >= 12]
    out = []
    for b in bodies:
        b = b.strip()
        cuts = [p for h in heads if (p := b.find(h)) > 0]
        out.append(own_post(b[:min(cuts)] if cuts else b).strip())
    return out


def reworded(query: str, attempt: int) -> str:
    """同一句查詢常一直回空白，換個寫法就有結果：先拿掉「報名」「徵件」，再把年份移到最後。"""
    if attempt >= 1:
        query = re.sub(r"\s*報名\s*$|\s+徵件(?=\s+報名截止$)", "", query)
    if attempt >= 2 and (m := re.match(r"(20\d\d)\s+(.+)", query)):
        query = f"{m[2]} {m[1]}"
    return query


def _tavily(query: str, limit: int, key: str, domains: tuple[str, ...] = ()) -> list[dict]:
    body: dict = {"query": query, "max_results": limit}
    if domains:
        body["include_domains"] = list(domains)
    try:
        r = httpx.post("https://api.tavily.com/search", json=body, headers={"Authorization": f"Bearer {key}"}, timeout=25)
        r.raise_for_status()
        rows = r.json().get("results") or []
    except httpx.HTTPStatusError as e:
        raise FetchError(f"Tavily 回傳 HTTP {e.response.status_code}") from e
    except (httpx.HTTPError, ValueError) as e:
        raise FetchError("Tavily 連線失敗") from e
    return [{"url": x["url"], "title": x.get("title") or "", "text": x.get("content") or ""} for x in rows]


def run_queries(queries: list[tuple[str, str]], cfg: Settings, limit: int, hosts: tuple[str, ...] = (),
                attempts: int = 2, empty: list[str] | None = None, stop: threading.Event | None = None, pages: int = 1) -> Iterable[dict]:
    """逐句查詢。免金鑰搜尋一頁只有 7 筆左右，pages 決定要讀幾頁。回空白或出錯的，等其他查詢跑完後換個寫法再試；最後仍沒結果的記在 empty。"""
    todo, answered, last = list(queries), False, None
    for n in range(attempts):
        again = []
        for lang, q in todo:
            if stop and stop.is_set():
                return
            rows: list[dict] = []
            try:
                if cfg.tavily_key:
                    rows = _tavily(q, limit, cfg.tavily_key, hosts)
                else:
                    text = reworded(q, n)
                    text = f"site:{hosts[0]} {text}" if hosts else text
                    rows = _ddgs(text, lang, limit)
                    for page in range(2, pages + 1 if rows else 0):
                        try:
                            rows += _ddgs(text, lang, limit, page)
                        except FetchError:
                            break  # 第一頁已經有結果
                answered = True
            except FetchError as e:
                last = e
            if rows:
                yield from rows
            else:
                again.append((lang, q))
        todo = again
    if empty is not None:
        empty += [q for _, q in todo]
    if queries and not answered and last:
        raise last


def probe(query: str, lang: str, cfg: Settings, attempts: int = 4) -> list[str]:
    """只查一句，取回結果標題，用來確認使用者打的是不是競賽名稱。搜尋不到或出錯就回傳空清單。"""
    try:
        return [r["title"] for r in run_queries([(lang, query)], cfg, 10, attempts=attempts)]
    except FetchError:
        return []


def search_web(plan: Plan, net: Fetcher, cfg: Settings) -> Iterable[RawItem]:
    base = len(plan.queries) - plan.extra
    queries = plan.queries[:base][:2 * len(BY_KEY) + 6] + plan.queries[base:]
    few = len(queries) <= 18  # 查詢少時每一句都很關鍵，多試幾次、多看一頁；查詢多時彼此可以互補
    for r in run_queries(queries, cfg, 10, attempts=5 if few else 3, empty=plan.empty, stop=plan.stop, pages=2 if few else 1):
        host = (urlsplit(r["url"]).hostname or "").lower()
        if _SKIP.search(host):
            continue
        kind = social_of(r["url"])
        if kind is None:
            yield RawItem("web", r["url"], r["title"], r["text"])
        elif is_post(r["url"], kind):
            yield RawItem(kind, r["url"], post_title(r["title"], r["text"]), r["text"], fetchable=False)


def social_terms(plan: Plan) -> list[str]:
    """社群查詢要短：使用者的關鍵字優先；缺中文或英文時用領域名稱補，國內外才都找得到。"""
    zh = [k for k in plan.keywords if _CJK.search(k)][:2]
    en = [k for k in plan.keywords if not _CJK.search(k)][:2]
    doms = [BY_KEY[k] for k in (plan.social or plan.domains) if k in BY_KEY][:SOCIAL_DOMAINS]
    zh = zh or [d.term_zh or d.label.split("與")[0] for d in doms]
    en = en or [d.term_en for d in doms]
    return ([] if plan.region == "intl" else zh) + ([] if plan.region == "tw" else en)


def _social_queries(plan: Plan, key: str = "") -> list[tuple[str, str]]:
    if plan.name or plan.host:
        return plan.queries[:1]
    out = []
    for t in social_terms(plan):
        has = re.search(r"競賽|比賽|黑客松|hackathon|competition|challenge|contest", t, re.I)
        if _CJK.search(t):  # Threads 上問「競賽 2027 報名」回來的是餐廳、飯店，要照貼文的寫法問
            out.append(("zh", f"{t}{'' if has else ' 競賽'} " + ("徵件 報名截止" if key == "threads" else f"{plan.year} 報名")))
        elif key == "x":  # X 上的「drone competition」多半在談國際競爭，找開放申請的才找得到競賽
            out.append(("en", f"{t} {plan.year} registration" if has else f"{t} challenge {plan.year} apply deadline"))
        else:
            out.append(("en", f"{t}{'' if has else ' competition'} {plan.year}"))
    if key == "x" and "hackathon" in plan.domains and plan.region != "tw" and (q := ("en", f"hackathon {plan.year} registration")) not in out:
        out.append(q)  # X 上的競賽多半是黑客松，不等輪到的那一天
    if key == "threads" and "hackathon" in plan.domains and plan.region != "intl" and (q := ("zh", "黑客松 徵件 報名截止")) not in out:
        out.append(q)
    return out or [(lang, q) for lang, q in plan.queries[:2]]


def social(key: str) -> Callable[[Plan, Fetcher, Settings], Iterable[RawItem]]:
    def run(plan: Plan, net: Fetcher, cfg: Settings) -> Iterable[RawItem]:
        for r in run_queries(_social_queries(plan, key), cfg, 8, SOCIAL_HOSTS[key], stop=plan.stop):
            if social_of(r["url"]) == key and is_post(r["url"], key):
                yield RawItem(key, r["url"], post_title(r["title"], r["text"]), r["text"], fetchable=False)
    return run


def youtube(plan: Plan, net: Fetcher, cfg: Settings) -> Iterable[RawItem]:
    if not cfg.youtube_key:
        yield from social("youtube")(plan, net, cfg)
        return
    for lang, q in _social_queries(plan):
        try:
            r = httpx.get("https://www.googleapis.com/youtube/v3/search", timeout=15, params={
                "part": "snippet", "type": "video", "order": "date", "maxResults": 15, "q": q, "key": cfg.youtube_key})
        except httpx.HTTPError as e:
            raise FetchError("YouTube API 連線失敗") from e
        if r.status_code != 200:
            raise FetchError(f"YouTube API 回傳 HTTP {r.status_code}")
        for it in r.json().get("items") or []:
            s = it["snippet"]
            yield RawItem("youtube", f"https://www.youtube.com/watch?v={it['id']['videoId']}", s["title"],
                          s.get("description") or "", organizer=s.get("channelTitle") or "", fetchable=False)
