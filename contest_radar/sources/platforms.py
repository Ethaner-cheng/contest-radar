"""競賽平台：直接讀取平台公開資料，欄位較可靠。"""
from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from collections.abc import Iterable
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from urllib.parse import quote, urlsplit

from bs4 import BeautifulSoup

from ..config import Settings
from ..dates import find_dates
from ..domains import BY_KEY, classify, has_contest_word
from ..models import Plan, RawItem
from ..net import FetchError, Fetcher, absolute
from .web import run_queries, social_terms

BHUNTR_MAX = 60
BHUNTR_TERMS = 8
BEE_READ = 60
DEVPOST_READ = 30
DEVPOST_PAGES = 30  # 每頁 9 場；讀到平台回報的總數就停


def _day(value: str | None) -> date | None:
    try:
        return datetime.fromisoformat((value or "").replace("Z", "+00:00")).date()
    except ValueError:
        return None


def _strip(html: str) -> str:
    return BeautifulSoup(html or "", "html.parser").get_text(" ", strip=True)


def _devpost_item(h: dict, extra: str = "") -> RawItem:
    period = h.get("submission_period_dates") or ""
    dates = _devpost_period(period)
    loc = (h.get("displayed_location") or {}).get("location") or ""
    themes = ", ".join(t.get("name", "") for t in h.get("themes") or [])
    prize = _strip(h.get("prize_amount") or "")
    title = h["title"]
    if re.fullmatch(r"\W*(?:n/?a|tbd|tba|none|untitled|test)?\W*", title, re.I):  # 主辦沒填名稱，網址通常看得出來
        title = (urlsplit(h["url"]).hostname or "").split(".")[0].replace("-", " ").title() or title
    return RawItem(
        "devpost", h["url"], title, f"Hackathon. Themes: {themes}. {h.get('organization_name') or ''}\n{extra}",
        structured=True, organizer=h.get("organization_name") or "", deadline=dates[1],
        deadline_quote=f"Submission period: {period}" if dates[1] else "",
        event_start=dates[0], event_end=dates[1], location=loc,
        mode="online" if loc.lower() == "online" else "onsite",
        prize="" if re.fullmatch(r"\D*0", prize) else prize, hints=("hackathon",))


def devpost(plan: Plan, net: Fetcher, cfg: Settings) -> Iterable[RawItem]:
    api = "https://devpost.com/api/hackathons?status[]=open&status[]=upcoming"
    # 列表只有標題與主題標籤，看不出領域；先用站內搜尋找相關場次並讀活動頁。
    related: dict[str, dict] = {}
    for term in [t for t in social_terms(replace(plan, region="all")) if t.isascii()][:5]:
        term = re.sub(r"\s*(?:hackathon|competition)\s*", " ", term, flags=re.I).strip()
        if term:
            try:
                for h in net.json(f"{api}&search={quote(term)}").get("hackathons") or []:
                    related.setdefault(h["url"], h)
            except FetchError:
                continue  # 站內搜尋失敗，仍可由下方列表讀取
    for url, h in list(related.items())[:DEVPOST_READ]:
        try:
            yield _devpost_item(h, net.page(url)[1])
        except FetchError:
            continue  # 讀不到就由下方列表補上
    seen = 0
    for page in range(1, DEVPOST_PAGES + 1):
        data = net.json(f"{api}&page={page}")
        items = data.get("hackathons") or []
        yield from (_devpost_item(h) for h in items)
        seen += len(items)
        if not items or seen >= (data.get("meta") or {}).get("total_count", 0):
            break


def _devpost_period(s: str) -> tuple[date | None, date | None]:
    """解析「Oct 27 - Dec 22, 2026」與「Dec 01 - 22, 2026」。"""
    m = re.fullmatch(r"\s*([A-Za-z]{3,9} \d{1,2})(?:, (\d{4}))?\s*-\s*(?:([A-Za-z]{3,9}) )?(\d{1,2}), (\d{4})\s*", s)
    if not m:
        d = find_dates(s)
        return (d[0].value, d[-1].value) if d else (None, None)
    first, y1, mon2, d2, y2 = m.groups()
    end = find_dates(f"{mon2 or first.split()[0]} {d2}, {y2}")
    start = find_dates(f"{first}, {y1 or y2}")
    if not start or not end:
        return None, None
    a, b = start[0].value, end[0].value
    return (a.replace(year=a.year - 1) if a > b else a), b


def mlh(plan: Plan, net: Fetcher, cfg: Settings) -> Iterable[RawItem]:
    today = date.today()
    season = today.year + (1 if today.month >= 7 else 0)
    html = net.text(f"https://www.mlh.com/seasons/{season}/events")
    m = re.search(r'<script[^>]*data-page="app"[^>]*>(.*?)</script>', html, re.S)
    if not m:
        raise FetchError("MLH 頁面結構已改變")
    for e in json.loads(m.group(1))["props"].get("upcomingEvents") or []:
        start, end = _day(e.get("startsAt")), _day(e.get("endsAt"))
        focus = ", ".join((e.get("customFields") or {}).get("hackathon_focus") or [])
        kind = e.get("formatType")
        site = (e.get("websiteUrl") or "").strip()
        yield RawItem("mlh", site if "://" in site else f"https://{site}" if site else absolute("https://www.mlh.com", e.get("url")), e["name"],
                      f"Student hackathon. Focus: {focus}", structured=True, organizer=e.get("organizationName") or "",
                      event_start=start, event_end=end, location=e.get("location") or "",
                      mode={"physical": "onsite", "digital": "online"}.get(kind, "hybrid" if kind else ""),
                      eligibility="學生", hints=("hackathon",))


def ctftime(plan: Plan, net: Fetcher, cfg: Settings) -> Iterable[RawItem]:
    now = datetime.now(timezone.utc)
    until = int((now + timedelta(days=120)).timestamp())
    for e in net.json(f"https://ctftime.org/api/v1/events/?limit=60&start={int(now.timestamp())}&finish={until}"):
        yield RawItem("ctftime", e.get("url") or e["ctftime_url"], e["title"],
                      "CTF cybersecurity competition. " + _strip(e.get("description") or "")[:1500],
                      structured=True, organizer=", ".join(o["name"] for o in e.get("organizers") or []),
                      event_start=_day(e.get("start")), event_end=_day(e.get("finish")), location=e.get("location") or "",
                      mode="onsite" if e.get("onsite") else "online",
                      prize=re.sub(r"\s+", " ", _strip(e.get("prizes") or ""))[:200], hints=("security",))


def drivendata(plan: Plan, net: Fetcher, cfg: Settings) -> Iterable[RawItem]:
    soup = BeautifulSoup(net.text("https://www.drivendata.org/competitions/"), "html.parser")
    for c in soup.select("div.active-comp"):
        link = c.select_one("h3 a[href], a[title][href]")
        if not link:
            continue
        raw = re.search(r"(\d{8})$", str(c.get("data-deadline") or ""))
        try:
            due = datetime.strptime(raw.group(1), "%Y%m%d").date() if raw else None
        except ValueError:
            due = None
        pic = c.select_one("a[title]")
        try:
            prize = float(str(c.get("data-total_prize_purse") or 0))
        except ValueError:
            prize = 0
        yield RawItem("drivendata", absolute("https://www.drivendata.org", link["href"]),
                      str(pic["title"]) if pic else link.get_text(" ", strip=True),
                      "Data science machine learning competition. " + c.get_text(" ", strip=True)[:1200],
                      structured=True, organizer="DrivenData", deadline=due,
                      deadline_quote=f"平台標示截止日 {due}" if due else "",
                      mode="online", prize=f"${prize:,.0f}" if prize else "", hints=("ai",))


def contestwatchers(plan: Plan, net: Fetcher, cfg: Settings) -> Iterable[RawItem]:
    root = ET.fromstring(net.fetch("https://www.contestwatchers.com/feed/")[0])
    for it in root.iter("item"):
        cats = ", ".join(c.text or "" for c in it.findall("category"))
        yield RawItem("contestwatchers", it.findtext("link") or "", it.findtext("title") or "",
                      f"{cats}. {_strip(it.findtext('description') or '')}")


def _field(text: str, label: str) -> str:
    m = re.search(rf"^{re.escape(label)}\n(.+)$", text, re.M)
    return m[1].strip() if m else ""


_ENTRY = re.compile(r"\b(?:proposals?|registrations?|applications?|entry|entries|intent)\b[^.?!\n]{0,120}?\b(?P<end>(?:deadline|due|clos(?:es?|ed)|submit(?:ted)?|by)\b[^?!\n]{0,80})|\bsubmit (?:the|your|a) (?:proposal|application|entry)\b[^.?!\n]{0,60}?\b(?P<by>by\b[^?!\n]{0,40})", re.I)


def _bee_deadline(text: str) -> tuple[date | None, str]:
    """「Next deadline」可能是後面階段的報告或決賽；內文另寫了更早的提案或報名截止日時，以那天為準。"""
    label = _field(text, "Next deadline")
    due = next(iter(find_dates(label)), None) if label.startswith("Closes") else None
    best = (due.value, f"Next deadline: {label}") if due else (None, "")
    body = text.split("\nLogistics\n", 1)[-1][:20000]
    for m in _ENTRY.finditer(body):
        part = "end" if m["end"] else "by"
        for f in find_dates(m[part])[:1]:
            if not re.search(r"\bopen", m[part][:f.start], re.I) and (best[0] is None or f.value < best[0]):
                best = f.value, re.split(r"[?!\n]|\.\s", body[max(0, m.start() - 80):m.start(part) + f.end])[-1].strip()
    return best


def beecompete(plan: Plan, net: Fetcher, cfg: Settings) -> Iterable[RawItem]:
    """國際學生競賽目錄。清單一次取回全部，只讀領域相關的詳細頁；robots.txt 允許搜尋用途（連結與短摘要），內容不送給 AI。"""
    site = "https://beecompete.com"
    soup = BeautifulSoup(net.text(f"{site}/competitions?page=30"), "html.parser")
    wanted, picked = {*plan.domains, *plan.related}, []
    for card in soup.select("li:has(a[href^='/c/'])"):
        link, bits = card.select_one("a[href^='/c/']"), list(card.stripped_strings)
        # 依序是分類、年級、名稱、縮寫、主辦、說明
        if not link or len(bits) < 6 or re.search(r"Grades? (?:K|\d)[–-][1-8]$", bits[1]):
            continue
        name, host, about = bits[2], bits[4], max(bits[4:], key=len)
        if wanted and not wanted & set(classify(name, about, organizer=host)) and not any(k.lower() in name.lower() for k in plan.keywords):
            continue
        picked.append((absolute(site, link["href"]), name, host, about))
    # 相關的比上限多時，每天從不同的地方讀起，排在後面的才輪得到。
    skip = date.today().toordinal() * BEE_READ % len(picked) if len(picked) > BEE_READ else 0
    for url, name, host, about in (picked[skip:] + picked[:skip])[:BEE_READ]:
        if plan.stop.is_set():
            return
        try:
            text = net.page(url)[1]
        except FetchError:
            continue
        due, quote_ = _bee_deadline(text)
        where = _field(text, "Eligible countries")
        who = [_field(text, "Grades") or _field(text, "Ages"), "" if where in ("", "Open to all", "Not provided") else f"可參加國家：{where}"]
        yield RawItem("beecompete", url, name, about + (" Annual competition." if _field(text, "Runs") == "Annual" else ""), structured=True, organizer=host,
                      deadline=due, deadline_quote=quote_,
                      location=_field(text, "Location"), prize=_field(text, "Prize"),
                      mode={"online": "online", "virtual": "online", "in person": "onsite", "in-person": "onsite", "hybrid": "hybrid"}.get(_field(text, "Delivery").lower(), ""),
                      eligibility="；".join(w for w in who if w))


def bhuntr(plan: Plan, net: Fetcher, cfg: Settings) -> Iterable[RawItem]:
    """從公開 sitemap 取得競賽。讀過的頁面由 pipeline 快取，每次最多讀 BHUNTR_MAX 頁新頁面。

    sitemap 只有網址、看不出主題，所以先用站內搜尋找相關的競賽排在最前面，其餘由新到舊。
    """
    home = "https://bhuntr.com/tw/competitions/"
    terms = [k for k in plan.keywords if re.search(r"[\u4e00-\u9fff]", k)][:2]
    terms += [BY_KEY[d].label.split("與")[0] for d in (*plan.domains, *plan.related) if d in BY_KEY]
    if len(plan.domains) <= 4 and not plan.name and not plan.host:
        # 領域少時多用幾個詞：同領域的其他說法，以及不叫「競賽」而叫「獎」的
        more = [q.split()[0] for d in plan.domains if d in BY_KEY for lang, q in BY_KEY[d].extra if lang == "zh"]
        terms = [*terms[:BHUNTR_TERMS - len(more[:2]) - 1], *more[:2], "創意獎 創新獎 大專"]
    try:
        for r in run_queries([("zh", t.strip()) for t in dict.fromkeys(terms)][:BHUNTR_TERMS], cfg, 20, ("bhuntr.com/tw/competitions",), stop=plan.stop, pages=2 if len(plan.domains) <= 2 else 1):
            if r["url"].startswith(home):
                yield RawItem("bhuntr", r["url"].split("?")[0], r["title"], r["text"])
    except FetchError:
        pass  # 搜尋引擎沒回應時，仍可由 sitemap 讀取
    if plan.name or plan.host:
        return  # 指名找某一場或某單位時，不必逐頁讀其他競賽
    root = ET.fromstring(net.fetch("https://bhuntr.com/sitemap_v2_contest_latest.xml")[0])
    ns = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}
    rows = [(u.findtext("s:lastmod", "", ns), u.findtext("s:loc", "", ns)) for u in root.findall("s:url", ns)]
    for changed, url in sorted(rows, reverse=True):
        if url.startswith(home):
            yield RawItem("bhuntr", url, "", modified=_day(changed))


def bluesky(plan: Plan, net: Fetcher, cfg: Settings) -> Iterable[RawItem]:
    # Bluesky 要求所有字都出現，查詢要短。
    terms = social_terms(plan)
    queries = [t if re.search(r"競賽|比賽|黑客松|hackathon|contest", t, re.I)
               else f"{t} 競賽" if re.search(r"[\u4e00-\u9fff]", t) else f"{t} competition" for t in terms][:6]
    failed: Exception | None = None
    got = False
    for q in queries:
        try:
            data = net.json(f"https://api.bsky.app/xrpc/app.bsky.feed.searchPosts?limit=20&sort=latest&q={quote(q)}")
        except FetchError as e:
            failed = e
            continue
        got = True
        for p in data.get("posts") or []:
            text = (p.get("record") or {}).get("text") or ""
            handle = (p.get("author") or {}).get("handle") or ""
            rkey = p["uri"].rsplit("/", 1)[-1]
            posted = (p.get("record") or {}).get("createdAt", "")[:10]
            if _day(posted) and _day(posted) < date.today() - timedelta(days=180):
                continue
            lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
            title = next((ln for ln in lines if has_contest_word(ln)), lines[0] if lines else "")[:120]
            yield RawItem("bluesky", f"https://bsky.app/profile/{handle}/post/{rkey}", title, text, fetchable=False)
    if failed and not got:
        raise failed
