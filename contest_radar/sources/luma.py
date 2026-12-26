"""Luma 活動頁。

Luma 沒有免金鑰的搜尋 API，所以用搜尋引擎找公開活動，再讀活動頁內嵌的資料，日期與地點才可靠。
"""
from __future__ import annotations

import json
import re
from collections.abc import Iterable, Iterator
from datetime import date, datetime
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from ..config import Settings
from ..dates import find_deadline
from ..domains import has_contest_word
from ..models import Plan, RawItem
from ..net import FetchError, Fetcher
from .web import run_queries, social_terms

HOSTS = ("luma.com", "lu.ma")
MAX_PAGES = 40
_DATA = re.compile(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.S)
# 競賽周邊活動，不是競賽本身。
_SIDE = re.compile(r"說明會|工作坊|分享會|經驗分享|講座|交流會|觀賽|meet-?up|workshop|info(?:rmation)? session|networking|"
                   r"build night|office hours|watch party|after-?party|mixer|webinar|demo day|\bAMA\b", re.I)


def _local_day(value: str | None, tz: str | None) -> date | None:
    try:
        t = datetime.fromisoformat((value or "").replace("Z", "+00:00"))
        return t.astimezone(ZoneInfo(tz or "UTC")).date()
    except (ValueError, KeyError, OSError):  # 時區資料缺少時退回 UTC 日期
        return date.fromisoformat(value[:10]) if value and re.match(r"\d{4}-\d\d-\d\d", value) else None


def _plain(node) -> str:
    """把 Luma 的編輯器格式轉成純文字。"""
    if not isinstance(node, dict):
        return ""
    inner = "".join(_plain(c) for c in node.get("content") or [])
    return node.get("text", "") + inner + ("\n" if node.get("type") in ("paragraph", "heading", "list_item", "listItem") else "")


def parse(html: str) -> Iterator[RawItem]:
    """活動頁回傳一場；行事曆頁回傳其中所有場次。"""
    m = _DATA.search(html)
    if not m:
        raise FetchError("Luma 頁面結構已改變")
    try:
        init = json.loads(m.group(1))["props"]["pageProps"]["initialData"]
        data = init["data"]
    except (ValueError, KeyError, TypeError) as e:
        raise FetchError("Luma 頁面結構已改變") from e
    if init.get("kind") == "event":
        rows = [(data, _plain(data.get("description_mirror")))]
    else:
        rows = [(r, "") for r in data.get("featured_items") or []]
    calendar = (data.get("calendar") or {}).get("name") or ""
    for row, text in rows:
        e = row.get("event") or {}
        name, slug = (e.get("name") or "").strip(), e.get("url")
        if not name or not slug or e.get("visibility", "public") != "public" or not has_contest_word(name) or _SIDE.search(name):
            continue
        start, end = _local_day(e.get("start_at"), e.get("timezone")), _local_day(e.get("end_at"), e.get("timezone"))
        if (end or start or date.max) < date.today():
            continue
        geo = e.get("geo_address_info") or {}
        place = ", ".join(dict.fromkeys(x for x in (geo.get("region") or geo.get("city"), geo.get("country")) if x))
        due = find_deadline(text)
        yield RawItem(
            "luma", slug if slug.startswith(("http://", "https://")) else f"https://luma.com/{slug}", name, text, structured=True,  # 主辦自己有網站時，這裡就是完整網址
            organizer="" if calendar == "Personal" else calendar,
            deadline=due.value if due else None, deadline_quote=due.quote if due else "",
            event_start=start, event_end=end, location=place,
            mode="onsite" if e.get("location_type") == "offline" else "online",
            summary=re.sub(r"\s+", " ", text).strip()[:140])


def luma(plan: Plan, net: Fetcher, cfg: Settings) -> Iterable[RawItem]:
    queries = []
    for t in social_terms(plan):
        zh = bool(re.search(r"[\u4e00-\u9fff]", t))
        word = "" if re.search(r"黑客松|hackathon", t, re.I) else " 黑客松" if zh else " hackathon"
        queries.append(("zh" if zh else "en", f"{t}{word} {plan.year}"))
    urls: dict[str, None] = {}
    for r in run_queries(queries, cfg, 10, HOSTS[:1], stop=plan.stop):
        p = urlsplit(r["url"])
        if (p.hostname or "").removeprefix("www.") in HOSTS and re.fullmatch(r"/[\w.-]+/?", p.path):
            urls.setdefault(f"https://luma.com{p.path.rstrip('/')}")
    failed: Exception | None = None
    ok = 0
    for url in list(urls)[:MAX_PAGES]:
        if plan.stop.is_set():
            return
        try:
            yield from parse(net.text(url))
            ok += 1
        except FetchError as e:
            failed = e
    if failed and not ok:
        raise failed
