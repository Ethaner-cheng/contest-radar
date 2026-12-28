"""SQLite 儲存、同名競賽合併與查詢。"""
from __future__ import annotations

import json
import re
import sqlite3
import threading
import time
import unicodedata
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, timedelta
from difflib import SequenceMatcher
from functools import lru_cache
from pathlib import Path
from urllib.parse import unquote, urlsplit, urlunsplit

from .dates import OWN_DEADLINE, cut_by_rules, find_rounds, last_day, latest_year, published, reported, school_year, verify_quote
from .domains import _PATTERNS, classify, ends_as_camp, has_contest_word, is_camp, is_corporate, is_news, off_field, own_post, without_topics
from .models import Contest
from .net import canonical
from .series import recurrence

_SCHEMA = """
CREATE TABLE IF NOT EXISTS contests(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, norm TEXT NOT NULL, year INTEGER,
  url TEXT NOT NULL, organizer TEXT NOT NULL DEFAULT '', summary TEXT NOT NULL DEFAULT '',
  domains TEXT NOT NULL DEFAULT '[]', deadline TEXT, deadline_quote TEXT NOT NULL DEFAULT '',
  event_start TEXT, event_end TEXT, location TEXT NOT NULL DEFAULT '', mode TEXT NOT NULL DEFAULT '',
  region TEXT NOT NULL DEFAULT '', eligibility TEXT NOT NULL DEFAULT '', prize TEXT NOT NULL DEFAULT '',
  ai INTEGER NOT NULL DEFAULT 0, starred INTEGER NOT NULL DEFAULT 0, hidden INTEGER NOT NULL DEFAULT 0,
  first_seen TEXT NOT NULL, last_seen TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS links(
  url TEXT PRIMARY KEY, contest_id INTEGER NOT NULL REFERENCES contests(id) ON DELETE CASCADE,
  source TEXT NOT NULL, title TEXT NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS links_contest ON links(contest_id);
CREATE TABLE IF NOT EXISTS runs(
  id INTEGER PRIMARY KEY, query TEXT NOT NULL, started TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'running');
CREATE TABLE IF NOT EXISTS run_items(
  run_id INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
  contest_id INTEGER NOT NULL REFERENCES contests(id) ON DELETE CASCADE,
  score INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(run_id, contest_id));
CREATE TABLE IF NOT EXISTS pages(url TEXT PRIMARY KEY, title TEXT NOT NULL, text TEXT NOT NULL, fetched REAL NOT NULL);
CREATE TABLE IF NOT EXISTS ai_cache(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS feedback(
  id INTEGER PRIMARY KEY, created TEXT NOT NULL, kind TEXT NOT NULL, reason TEXT NOT NULL DEFAULT '', text TEXT NOT NULL DEFAULT '',
  name TEXT NOT NULL DEFAULT '', url TEXT NOT NULL DEFAULT '', deadline TEXT, body TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""

KEEP_CLOSED = 60       # 一般競賽截止後保留的天數
KEEP_RECURRING = 550   # 例行競賽保留約 18 個月，足以等到下一屆
_READ = ("web", "societies", "bhuntr", "contestwatchers")   # 日期是從網頁內文讀出來的，不是平台給的
_BY_PLATFORM = re.compile(r"Submission period:|平台標示截止日")   # 平台自己標的截止日；其餘平台只給活動日期
SAME_ROUND = 31        # 「115學年度」與「2027」兩種寫法的截止日相差在這幾天內，才是同一場
NEXT_EDITION = 180    # 截止日相差超過這個天數就視為不同屆；差幾天多半是延長報名
KEEP_UNDATED = 180     # 沒有任何日期、也很久沒再搜到的競賽
RULES = 15             # 比對名稱的規則改了就加一，舊資料會重新合併一次
_SOCIAL = {"youtube", "facebook", "instagram", "threads", "x", "bluesky"}
_NEWEST = "deadline DESC, year DESC, id"  # 沒寫年份的網頁可能符合好幾屆，歸到最新的一屆
TOPICAL = {"devpost", "mlh", "ctftime", "drivendata", "luma"}  # 只收黑客松、資安或資料競賽的來源，領域由平台決定
KEEP_AI = 5000         # AI 整理結果的快取筆數，約一年份
KEEP_DAILY = 7         # 每日更新的紀錄留幾次；競賽本身不受影響

_QUOTED = re.compile(r"[「『《【〈\[]([^」』》】〉\]]{4,60})[」』》】〉\]]")
_NOISE = re.compile(
    r"(?:19|20)\d{2}\s*[-–—/]\s*\d{2}(?![\d/-])|\bcy\d{2}\b|\bcall for (?=(?:competitions?|hackathons?|contests?|challenges?)\b)|\b(?:global|grand) finals?\s*$|"
    r"\s+for\s+(?:(?:all|young|university|college|undergraduate|graduate|high[- ]?school|international)\s+)*(?:students?|teams?|youth)\s*$|"
    r"(?:開始|熱烈|延長|正式|線上)?報名(?:踴躍|中|開跑|開始|截止|資訊|時間|簡章)?|開跑|(?:正式)?(?:即日起)?(?:正式)?(?:開放|開始)徵件|徵件(?:中|啟動|開跑|開始)|即日起|簡章|活動訊息|轉知|公告|敬邀|"
    r"歡迎.*$|registration (?:is )?(?:now )?open|now open|\bthe\b|(?:19|20)\d{2}|(?<!\d)1[0-3]\d(?=\s*(?:年|學年))|學?年度?", re.I)
_SITE = re.compile(r"\s+[|｜–—\-•]\s+(?:[^|｜–—•]{1,40}|[ -{}~]{1,70})$|\s*[|｜]\s*(?:[^|｜]{1,40}|[ -{}~]{1,70})$")  # 英文單位名稱比較長
_LAST = re.compile(r"\s+[–—-]\s+[^|｜–—•]{1,40}$")


_ARTICLE = re.compile(r"(?<=[\w)])\s*(?::|\s[-–—|])\s*(?=(?:\w+[ ,&]+){0,3}?(?:how to|what (?:we|to|is|it)|deadlines?|dates?|guide|everything|eligibility|tips|results|register|apply|why (?:you|students?|teams?) should)\b).*$", re.I)
_NOUN = r"(?:競賽|比賽|黑客松|駭客松|挑戰賽|創意賽|公開賽|錦標賽|大賽|大賞|徵件|徵選|徵文|(?<![得獲頒首頭])獎(?![金勵項學助品狀盃座])|發明展)"
_TO_NOUN = re.compile(rf"^.*{_NOUN}")
_SPLIT = re.compile(r"[|｜:!?,，。;；()\[\]【】「」『』《》〈〉~#\n]+|\s[-–—•]\s")
_INLINE = re.compile(r"(?<=[\w])\((?![一二三四五六日]\))([^()~]{1,12})\)(?=[\u4e00-\u9fff])")  # 「第十一屆(2027)北區跨校機械(電)工程學系…」的括號是名稱的一部分
_MARK = str.maketrans("()", "\ue000\ue001"), str.maketrans("\ue000\ue001", "()")
_THEMED = re.compile(r"(?:\S{2}\s*([」』》】〉])|\S{3}(?<!首頁)(?<!消息)(?<!公告)(?<!資訊)(?<!活動)(?<!訊息)(?<!專區)\s+([-–—•|｜]))\s*$")
_ORG_END = re.compile(r"(?:學會|協會|公會|基金會|大學|學院|學系|研究所|中心|公司|政府|委員會|[局處部])\s*(?:[(（][^)）]*[)）])?$")
_LEAD = re.compile(r"^.*(?:辦理|舉辦|主辦|承辦|協辦|轉知|宣傳|協助公告|歡迎參加|報名參加|踴躍報名|踴躍參加|推出)")
_GENERIC = re.compile(rf"{_NOUN.replace('|大賞', '')}|創意|創新|設計|實作|專題|全國|全台|大專|院校|校園|學生|大學|國際|年度|系列|活動|程式|技能|應用|科技|智慧|第|屆|[一二三四五六七八九十\d]")


_GROUP = re.compile(r"(?<![\u4e00-\u9fff、/及與和])(?:國小|國中|高中職?|高職|大專(?:校院|院校)?|大學|研究所|社會|青年|青少年)組(?![\u4e00-\u9fff、/及與和])")


_DASH = str.maketrans("‐‑‒―", "---—")
# 「競賽內容 · 某某競賽」「某某競賽-競賽時程」「Registration Starts 9/21 …」「的2026某某競賽」：頁面用語，不是名稱
_LABEL = re.compile(r"^(?:最新消息|最新公告|首頁|公告)\s*[-–—|｜·•:：]\s*(?=\S{4})|^(?:競賽|比賽|活動)(?:內容|時程|辦法|資訊|簡章|介紹|公告|訊息|消息|快訊)\s*[-–—|｜·•:：]\s*(?=\S.{4})|"
                    r"^(?:競賽|比賽|活動|徵件)(?:公告|訊息|資訊|消息|快訊)\s*(?=(?:19|20)\d\d|1[0-3]\d\s*年|第\s*\S{1,4}\s*屆|[「『])|(?<=\S{5})\s*[-–—|｜·•]\s*(?:競賽|比賽|活動|重要)(?:內容|時程|日程|辦法|簡章|規則|介紹)$|"
                    r"^registration (?:starts?|opens?|is open)\W*(?:\d{1,2}/\d{1,2})?\s*(?=20\d\d|[\u4e00-\u9fff])|^的(?=\S{5})", re.I)
# 【競賽宣傳】【訊息轉發】是公告分類，不是名稱
# 公告列表把日期與分類寫在連結文字裡：「2026.11.11 最新公告 第27屆某某獎開徵！」
_POSTED = re.compile(r"^(?:20\d\d|1[0-3]\d)[./-]\d{1,2}[./-]\d{1,2}\s+(?:\S{0,6}(?:公告|消息|快訊)\s+)?(?=\S{4})")
# 「VFS - Annual VFS … Competition」單位寫了兩次；「The rulebook is out. The pool is... - 某某 Challenge」是臉書的貼文開頭加粉專名稱
_REPEAT = re.compile(r"^([A-Z]{2,8})\s+[-–—|:]\s+(?=.*\b\1\b)")
_TEASER = re.compile(r"^.*(?:\.\.\.|…)\s+[-–—|]\s+(?=\S)")
_GREET = re.compile(r"^(?:歡迎|敬請|請)(?:踴躍)?(?:報名|參加|投稿)(?=\S{4})")
_WIKI = re.compile(r"^.*/[^/]*\b(?:competitions|prizes|challenges|contests|awards|events)\b[^/]*/\s*(?=\S.{7})", re.I)  # 「某網站/Prizes and Competitions/某某 Competition」
_SPONSOR = re.compile(r"(?:\s+(?:sponsored|supported|powered|presented|funded) by\b.*?|\s+(?:details\s+(?:&|and)\s+)?(?:official\s+)?rules(?:\s+(?:&|and)\s+\w+)?|\s*[*†‡]+)(?=\s*$|\s+[|｜–—-]\s)", re.I)
_TAG = re.compile(r"[【\[(〈《][^【】\[\]()〈〉《》]{0,8}(?:宣傳|宣導|轉發|轉知|轉貼|公告|訊息|快訊|資訊|消息|分享|推廣)[】\])〉》]\s*(?=\S{4})|"
                  r"[【\[](?:熱烈|火熱|開放|開始|現正|線上|活動|競賽|比賽|徵件|徵稿|徵選|報名|延長|倒數|開跑|起跑|即日起|中|[!！\s])+[】\]]\s*(?=\S{4})")
# 「某某 Contest: $1,000 prizes, due Dec 28」：後半是獎金與截止日
_PRIZE_DUE = re.compile(r"\s*:\s+[^:]{2,40}\bprizes?, due [A-Z][a-z]{2,8} \d{1,2}$")
# 「第21屆抗震大作戰 開始報名囉 這是一場…」：名稱後面接的招生用語
_CALL = re.compile(r"(?<=\S)[\s★☆!！]+(?:現正|即日起|開始|開放|火熱|熱烈|正式|快來|歡迎|踴躍)+報名.*$")
# 只剩這些字看不出是哪一場，後面的網站名稱要留著
_BARE = re.compile(r"(?:(?:19|20)\d\d\s*)?(?:(?:student|design|paper|undergraduate|graduate|university|college|collegiate|(?:high |middle )?school|youth|national|regional|global|world|the|this|our|annual|international|best|technical|poster|oral|presentation|video|research|thesis|dissertation|senior|project|essay|writing|photo|image|pitch)\s+)*(?:competitions?|contests?|challenges?|hackathons?)(?:\s+(?:overview|details|rules|info(?:rmation)?|schedule|timeline))?", re.I)


# 「FAQ | 某某 Contest」「某某 is now open! 某某 Challenge」：頁面種類與開跑消息不是名稱
_PAGE = re.compile(r"(?:(?:19|20)\d\d(?:\s*[-–—/]\s*\d{2,4})?\s*)?(?:(?:official|key|important|game|program(?:me)?|competition|contest|challenge|event)\s+)*"
                   r"(?:guide|manual|rules?(?: (?:and|&) \w+)?|faqs?|details|overview|schedule|timeline|dates|registration|register|eligibility|prizes?|awards?|about(?: us)?|(?:how to )?apply|home|info(?:rmation)?)", re.I)
_NEWS = re.compile(r"\b(?:is|are|now)\s+(?:now\s+|officially\s+)?(?:open|live|here)\b|\b(?:apply|register|join)(?: us)? (?:now|today)\b", re.I)
_OPENED = re.compile(r"[\s:–—|-]*\b(?:registrations?|applications?|entries|submissions?)\s+(?:(?:is|are)\s+)?(?:now\s+|officially\s+)*open\b.*$|^how to (?:register|apply|enter|join|participate)(?: (?:for|in|to))?(?: the)?\s+", re.I)
_DATES = re.compile(r"\b(?:jan|feb|mar|apr|may|june?|july?|aug|sept?|oct|nov|dec)(?:[a-z]*)\b|[\W\d_]+", re.I)
_EXPLAINED = re.compile(r"\s+[—–-]\s+(?:An?|Your|Join|Build|Win)\s+\S.*$|(?<=.{20}),\s+an?\s+\S.{9,}$")  # 「某某 2027 — An ICPC-styled … Contest!」後面是介紹
# 「某單位 Opens 2027 Lander Challenge for …」「某某 Challenge Focuses on …」：新聞標題裡的競賽名稱
_HEADLINE = re.compile(r"^(?P<who>[^|｜:：–—]{2,70}?)\s+(?:opens|launch(?:es|ed)|announc(?:es|ed)|unveil(?:s|ed)|introduc(?:es|ed)|kicks off|focus(?:es|ed) on|invit(?:es|ed)|seeks|returns)\s+(?P<what>.+)$", re.I)
_PROPER = re.compile(r"(?:(?:19|20)\d\d\s+)?(?:[A-Z][\w'’&.-]*\s+|(?:to|of|and|the|in)\s+(?=[A-Z\d])){1,7}?(?:Challenge|Competition|Hackathon|Contest|Prize|Cup)\b")
_CUT = re.compile(r"[「『《【]([^「『《【」』》】]{4,})$")  # 搜尋結果把標題截斷，括號沒有收尾
_YEARS = re.compile(r"(?<!\d)20[12]\d(?:\s*[-–—/]\s*(?:20)?[1-4]\d)?(?!\d)")


def _letters(s: str) -> str:
    return re.sub(r"[\W\d_]+", "", s.lower())


def _pick(t: str, parts: list[str], drop: re.Pattern[str]) -> str:
    """只有一段是競賽名稱、其餘都是頁面用語時，留下那一段；年份寫在別段的補回來。"""
    parts = [p.strip() for p in parts if p.strip()]
    kept = [p for p in parts if not (drop.fullmatch(p) if drop is _PAGE else drop.search(p))]
    if len(kept) != 1 or len(parts) < 2 or not has_contest_word(kept[0]):
        return t
    year = _YEARS.search(t)
    return kept[0] if latest_year(kept[0]) or not year else f"{year[0]} {kept[0]}"


def _own(name: str, title: str = "") -> bool:
    """名稱是否足以認出是哪一場：去掉通用字後還有兩個字以上，或本身夠長而且標題其他地方沒有盃名、屆次。"""
    if len(_GENERIC.sub("", name).strip()) >= 2:
        return True
    return len(re.sub(r"[\s\d]", "", name)) >= 10 and not re.search(r"盃|第\s*\S{1,4}\s*屆", title.replace(name, ""))


def _in_headline(who: str, what: str) -> str:
    if has_contest_word(who):
        year = re.search(r"\b(20[12]\d)\s+(?:season|edition|cycle|round)\b", what, re.I)
        return "" if _BARE.fullmatch(who.split(" ", 1)[-1]) else f"{who} {year[1]}" if year and year[1] not in who else who
    m = _PROPER.search(what)
    if not m or _BARE.fullmatch(m[0]):
        return ""
    return m[0] if len(who) > 24 or _letters(who) in _letters(m[0]) else f"{who} {m[0]}"


def _without_site(t: str) -> str:
    """去掉結尾的網站名稱；「甲|乙 – 網站」從最前面的分隔號切會只剩甲，改切最後一段。"""
    for pat in (_SITE, _LAST):
        s = pat.sub("", t)
        if s != t and len(s) >= 6 and (has_contest_word(s) or not has_contest_word(t)) and not _BARE.fullmatch(s):
            return s
    return t


def _with_theme(name: str, t: str) -> str:
    """「第二屆【某某】論文競賽」「臺灣『能』-永續能源創意實作競賽」「某某創星家 - 論文獎」：切開後只剩後半，看不出是哪一場，把前面的主題補回來。"""
    at, bare = t.find(name), name.lstrip("-–—─ ")
    general = len(re.sub(r"[\s\d]", "", name)) < 10 and (topic_only(norm_name(name)) or len(_GENERIC.sub("", without_topics(name)).strip()) < 2)
    m = _THEMED.search(t[:at]) if at > 0 else None
    if at <= 0 or bare == name and not (general and m):
        return bare
    head = re.split(r"[:：,，。!！?？]", _LEAD.sub("", t[:at]))[-1].strip()
    if head and (pair := {"「": "」", "『": "』", "《": "》", "【": "】", "〈": "〉"}.get(head[0])) and pair not in head:
        head = head[1:]  # 「2025臺灣『能』-…競賽」的外層引號
    if not head or bare != name and _ORG_END.search(head):  # 「某某學會-2027 某某競賽」前面是主辦單位
        return bare
    return head + (" " if bare == name and m[2] else "") + name


def clean_name(title: str) -> str:
    """從公告標題取出適合顯示的競賽名稱。"""
    name = _clean_name(title[:300])
    if (own := _coined(title[:300])) and own not in name:
        name = own
    # 「某某競賽（高中組）」：各組分開公告時，組別是名稱的一部分。
    groups = set(_GROUP.findall(unicodedata.normalize("NFKC", title[:300])))
    return f"{name} {group}" if len(groups) == 1 and (group := groups.pop()) not in name and len(name) < 100 else name


# 自創的「某某thon」是專名；hackathon、datathon 這些是通用字
_COINED = re.compile(r"(?<![a-z])(?!(?:hack|idea|data|make|maker|design|code|game|mara|build|app|startup|create|robo|prompt|agent|health|edu|tele)a?thon(?![a-z]))[a-z]{3,}thon(?![a-z])", re.I)


def _coined(title: str) -> str:
    """「AI 黑客松 | 某某thon Taiwan 2027」：寫著自創名稱與年份的那一段才是名稱，另一段是介紹。"""
    parts = [p.strip() for p in re.split(r"\s*[|:]\s*|\s+[—–-]\s+", unicodedata.normalize("NFKC", title))]
    named = [p for p in parts if len(p) <= 40 and _COINED.search(p) and latest_year(p)]
    return named[0] if len(named) == 1 and len(parts) > 1 else ""


# 「Enter the 某某 Challenge」「Build. Compete. Take on the 2027 某某 Competitions」：前面是號召參加的話
_GO = re.compile(r"^(?:[^|:]{0,60}[.!?]\s+)?(?:enter|join|take on|compete in|take part in|participate in|register for|sign up for)\s+the\s+(?=\S)", re.I)


def _clean_name(title: str) -> str:
    t = re.sub(r"\s+", " ", unicodedata.normalize("NFKC", title)).translate(_DASH).strip(" .…-|")
    t = _REPEAT.sub("", _LABEL.sub("", t))
    if (m := _TEASER.match(t)) and has_contest_word(t[m.end():]) and not has_contest_word(m[0]):
        t = t[m.end():]
    t = re.sub(r"((?:競|比)賽)\s+(?:競|比)賽$", r"\1", t)
    t = re.sub(r"\s+-\s+(?:比賽|活動)\s+-\s+獎金獵人$|\s+-\s+Contest Watchers$", "", t)
    t = re.sub(r"^[^\w「『《【〈〔\[(<\"'“‘]+(?=\S)", "", t)  # 🏆、▋、★ 這類裝飾符號
    t = _WIKI.sub("", _POSTED.sub("", t))
    if (s := _GREET.sub("", t)) != t and has_contest_word(s):
        t = s
    if (s := _GO.sub("", t)) != t and has_contest_word(s) and not _BARE.fullmatch(s):
        t = s
    if (s := _SPONSOR.sub("", t)) != t and has_contest_word(s) and not _BARE.fullmatch(s):
        t = s
    t = re.sub(r"^[【\[〔](?:校外|校內|國際|全國|最新)?(?:論文)?(?:競賽|比賽|徵件|徵稿|徵文|活動)(?:資訊|訊息|公告|快訊)?[】\]〕]\s*(?=\S{4})", "", t)
    t = _PRIZE_DUE.sub("", _TAG.sub("", t))
    if (m := _CUT.search(t)) and re.search(r"20[12]\d|第\s*\S{1,4}\s*屆", m[1]) and not re.search(_NOUN, t[:m.start()]):
        t = m[1].strip()
    t = _pick(t, re.split(r"\s+[|｜–—-]\s+", t), _PAGE)
    t = _pick(t, re.split(r"[!！]\s+", t), _NEWS)
    if m := _HEADLINE.match(t):
        t = _in_headline(m["who"], m["what"]) or t
    if (s := _EXPLAINED.sub("", t)) != t and len(s) >= 6 and (latest_year(s) or has_contest_word(s)) and (t[len(s)] == "," or not _TOPIC_EN.fullmatch(_letters(s))):
        t = s
    if (s := _CALL.sub("", t)) != t and len(s) >= 6 and (has_contest_word(s) or re.search(r"第\s*\S{1,4}\s*屆|盃", s)):
        t = s
    t = re.sub(r"(?<=[-–—|｜:] )Welcome to (?=\S)", "", t)
    if (s := _OPENED.sub("", t).strip()) != t and len(s) >= 6 and has_contest_word(s):  # 「某某 Contest Registration Is Now Open!」
        t = s
    if m := _ARTICLE.search(t):  # 「某某 Challenge 2027: Deadline & How to Enter」是介紹文，只留競賽名稱
        t = t[:m.start()].strip()
    for q in _QUOTED.findall(t):
        if has_contest_word(q) and not re.search(r"(?:訊息|資訊|公告|快訊|活動)$|^(?:校外|校內|國際|全國|最新)?(?:競賽|比賽|徵件)$", q):
            return q.strip()
    kept = _INLINE.sub(lambda m: m[0] if _ORG_END.search(t[:m.end()]) else m[0].translate(_MARK[0]), t)  # 「某某部(某某署)2027…」前面是單位，照樣切開
    for seg in _SPLIT.split(kept):
        seg = seg.translate(_MARK[1]).strip()
        # 「國中小、普技高…簡報比賽」是同一個名稱；「某某獎揭曉 甲大、乙大奪金」到第一個獎為止
        each = [s for s in seg.split("、") if not re.fullmatch(r"\s*(?:論文)?(?:徵稿|徵文|投稿|報名)\s*", s)]
        if m := next((m for n in range(1, len(each) + 1) if (m := _TO_NOUN.match("、".join(each[:n])))), None):
            name = _LABEL.sub("", _LEAD.sub("", m.group()).strip())
            if (y := re.match(r"\s*(20[12]\d)(?!\d|\s*[年./-])", seg[m.end():])) and not latest_year(name):  # 「某某挑戰賽2027」
                name += seg[m.end():m.end() + y.end()]
            if (m := re.search(r"\s(20\d\d\s?\S{2,40})$", name)) and len(re.findall(r"[\u4e00-\u9fff]", name[:m.start()])) >= 8 and _own(m[1], t):  # 前面是一整句新聞，名稱在最後
                name = m[1]
            if _own(name, t):
                name = _with_theme(name, t)
                return re.sub(r"(大賞|[競比大]賽|挑戰賽|黑客松|獎)(?:火熱|熱烈|持續|正式)?(?:徵件|徵選)$", r"\1", name)[:120]
    # 「某公司 - 第8屆某某盃 ... - Facebook」只留有盃名或屆次的那一段。
    parts = re.split(r"\s[-–—|｜]\s", t)
    named = [s.strip(" .…") for s in parts if re.search(r"第[\d一二三四五六七八九十百 ]+屆|[\u4e00-\u9fff]{2}盃", s)]
    if len(parts) > 1 and len(named) == 1 and len(named[0]) >= 5 and sum(has_contest_word(s) for s in parts) <= 1:
        t = named[0]
    while (s := _without_site(t)) != t:
        tail = _letters(t[len(s):])
        if _TOPIC_EN.fullmatch(_letters(s)) and not _TOPIC_EN.fullmatch(tail) and tail not in _letters(s):
            break  # 「National Hackathon 2027 – 某某單位」每個單位都有，留著才看得出是誰辦的
        if latest_year(t[len(s):]) and not latest_year(s) and _DATES.sub("", t[len(s):]):
            break  # 「某某 Hackathon – London 2027」後面是哪一場，不是網站名稱；只寫日期的照樣去掉
        t = s
    return t[:120]


_UNCONFIRMED = re.compile(r"\b(?:dates?|deadlines?|schedule)\b[^.\n]{0,60}\b(?:not (?:yet )?(?:been )?(?:confirmed|announced|published|released)|to be (?:announced|confirmed)|TBA|TBD)\b|"
                          r"(?:has|have) not (?:yet )?(?:announced|published|confirmed)[^.\n]{0,40}\bdates?\b|(?:日期|時程|時間|截止日)[^。\n]{0,10}(?:尚未|還沒|未)(?:公布|公佈|確定|確認)", re.I)
_SIGNUP = re.compile(r"報名|徵件|收件|投稿|申請|截止|regist|appl|submi|deadline|entr(?:y|ies)", re.I)
_EDITION = re.compile(r"第(\d+)屆")
# 比對用名稱沒有空格，「R8 Student」會變成 r8student，所以要是正確的序數才算
_NTH = re.compile(r"第\d+屆|(?:\d*1(?<!11)st|\d*2(?<!12)nd|\d*3(?<!13)rd|\d*(?:1[123]|[04-9])th)(?:annual)?")
_DIGIT = {c: i for i, c in enumerate("〇一二三四五六七八九")} | {"零": 0}


def _arabic(m: re.Match[str]) -> str:
    """「第二十七屆」改成「第27屆」，兩種寫法才會視為同一屆。"""
    total = n = 0
    for c in m[1]:
        if c in "十百":
            total += (n or 1) * (10 if c == "十" else 100)
            n = 0
        else:
            n = n * 10 + _DIGIT[c]
    return f"第{total + n}屆"


_INITIALS = re.compile(r"\(([a-z]{2,8})(?: (cup|prize|award|challenge|competition|contest))?\)[®™]?")
_SMALL = {"of", "and", "in", "the", "for", "on", "to", "with", "a", "an", "at", "by"}


def _spells(before: str, short: str, noun: str | None = None) -> bool:
    """括號前面的字，字首連起來是不是這個縮寫。「Signal Processing Cup (SP Cup)」的 Cup 兩邊都有，先拿掉。"""
    words = re.findall(r"[a-z]+", before.lower())
    if noun:
        if words[-1:] != [noun]:
            return False
        words.pop()
    return any("".join(w[0] for w in ws).endswith(short) for ws in (words, [w for w in words if w not in _SMALL]))


_LOST = re.compile(r"(?:\W|(?:19|20)\d\d|\b[A-Z][A-Z&]{1,9}\b)*")
_SITE_TAIL = re.compile(r"\s*[–—|-]\s+[^\d]{2,40}")


def _worse(new: str, old: str, when: str) -> bool:
    """同一頁重讀出來的名稱反而比較差：少了主辦縮寫或年份，或只是多黏了網站名。年份比截止日還早的是上一屆的，不留。"""
    if new in old and new != old:
        year = latest_year(old)
        return bool(_LOST.fullmatch(old.replace(new, " ", 1))) and (not year or year >= int(when[:4]))
    return new.startswith(old) and new != old and bool(_SITE_TAIL.fullmatch(new[len(old):])) and not has_contest_word(new[len(old):])


def norm_name(name: str) -> str:
    """比對用名稱：去掉年份與公告用語；中文名稱只留含競賽字樣的那一段。"""
    t = re.sub(r"第([〇零一二三四五六七八九十百]+)屆", _arabic, unicodedata.normalize("NFKC", name).lower())
    t = re.sub(r"\bregion (\d{1,2})\b", r"r\1", t)  # 「IEEE Region 8」也寫成「IEEE R8」
    t = re.sub(r"(?<=[\u4e00-\u9fff])杯", "盃", _NOISE.sub("", t.translate(_DASH))).strip()
    t = re.sub(r"(?<=[\u4e00-\u9fff])\s+(?=\([a-z]{2,6}\)[\u4e00-\u9fff])", "", t)  # 「積體電路 (IC)設計競賽」
    t = re.sub(r"(?<=[\u4e00-\u9fff])([暨及與和])\s*([a-z0-9.+-]*)\s*(?=[\u4e00-\u9fff])", r"\1\2", t)  # 「某某競賽暨 AI 協作挑戰賽」的空格不是分段
    t = _INITIALS.sub(lambda m: " " if _spells(t[:m.start()], m[1], m[2]) else m[0], t).strip()  # 「… Student Design Competition (SDC)」的縮寫
    if m := re.search(r"\S*[\u4e00-\u9fff]盃\s.*", t):  # 「某某盃 創新獎」的盃名是名稱的一部分
        t = re.sub(r"\s+", "", m.group())
    before = ""
    for word in t.split():
        if (m := _TO_NOUN.match(word)) and _own(m.group()):
            if topic_only(m.group()) and re.fullmatch(r"[a-z][a-z-]{3,}", before):  # 「FIRST 機器人大賽」：只剩主題時，前面的英文才是名稱
                t = before + m.group()
                break
            # 「第7屆國際太空站KIBO 機器人程式設計挑戰賽」中間有空格時，屆次那一段也是名稱
            ed = _EDITION.search(t)
            gap = t.find(word, ed.end()) - ed.end() if ed and not _EDITION.search(word) else -1
            t = (t[ed.start():ed.end() + gap] if ed and 0 <= gap <= 24 else "") + m.group()
            break
        before = word if re.search(r"\w", word) else before
    t = re.sub(r"[\W_]+", "", t).replace("比賽", "競賽")
    t = re.sub(r"(大賞|大賽|黑客松|駭客松|挑戰賽|(?<![得獲頒首頭])獎)競賽$", r"\1", t)  # 「智慧創新大賞競賽」
    return re.sub(r"^([^\d]{1,10})(第\d+屆)(?=.)", r"\2\1", t)  # 「虎門第8屆尤拉盃」與「第8屆虎門尤拉盃」相同


def name_core(name: str) -> str:
    """競賽名稱中能和別場區分的部分，例如「第27屆旺宏金矽獎」是「旺宏金矽」。"""
    return re.sub(r"盃|論文", "", without_topics(_GENERIC.sub("", _NTH.sub("", norm_name(name)))))


_SENTENCE = re.compile(r"的|可以|適合|有哪|哪裡|想|找|還是|或|以及|關於|[、，,。?？;；]")
_NAMED = re.compile(r"[\u4e00-\u9fffA-Za-z]{2,}[盃杯]|第\s*[\d一二三四五六七八九十百]+\s*屆|獎\s*$")


def as_contest_name(text: str) -> str:
    """需求本身是競賽名稱（而不是主題或描述）時回傳它，否則回傳空字串。"""
    t = re.sub(r"\s+", " ", text).strip(" 「」『』《》【】")
    if len(t) > 40 or _SENTENCE.search(t) or not _NAMED.search(t) or len(name_core(t)) < 2:
        return ""
    return re.sub(r"(?<=[\u4e00-\u9fff])杯", "盃", t)


_ANY_KIND = r"(?:競賽|比賽|黑客松|駭客松|挑戰賽|大賽|徵件|hackathons?|competitions?|contests?|challenges?)"
# 常當成主題用的字，單靠它們不能認定是某場競賽的名字。
_COMMON = re.compile(r"創業|新創|企業|產品|商業|行銷|模擬|分析|數據|資料|環保|永續|教育|醫療|健康|金融|農業|青年|校際|高中|國中|國小|研究|科學|工業|技術|作品|提案|專案|開發|製作|組裝|操作|控制|系統|平台|服務|遊戲|競速|解題|線上|免費|台灣|臺灣|亞洲|世界")


def name_stem(text: str) -> str:
    """去掉結尾的「競賽」等字，剩下的是使用者打的競賽名字。"""
    return re.sub(r"[\W_]+", "", re.sub(rf"\s*{_ANY_KIND}\s*$", "", norm_name(text), flags=re.I))


def maybe_name(text: str) -> bool:
    """短短一句、裡面有不像主題的專名，例如「某某智慧機器手競賽」「RunSpace」。是不是真的競賽名稱要再搜尋確認。"""
    t = text.strip()
    if not 2 <= len(t) <= 40 or _SENTENCE.search(t):
        return False
    core = _COMMON.sub("", name_core(t))
    return bool(re.search(r"[\u4e00-\u9fff]{2}|[a-z][a-z0-9]{4,}", core))


def confirms_name(text: str, titles: list[str]) -> bool:
    """搜尋結果標題裡，至少兩筆原樣寫著這個名字，而且多半是同一場（或同一場的不同屆）。"""
    stem = name_stem(text)
    if len(stem) < 4:
        return False
    names = [n for t in titles if stem in re.sub(r"[\W_]+", "", norm_name(n := clean_name(t))) and (has_contest_word(t) or re.search(r"獎|盃", n))]
    keys = [_NTH.sub("", norm_name(n)) for n in names]
    return any(sum(k == x or same_contest(k, None, x, None) or len(stem) >= 6 and k.startswith(stem) and x.startswith(stem) for x in keys) * 2 >= max(4, len(keys)) for k in keys)


def name_matches(want: str, name: str) -> bool:
    """name 是不是使用者指名的那一場；屆次、年份與公告用語不同沒關係。"""
    a, b = name_core(want), re.sub(r"盃", "", _GENERIC.sub("", norm_name(name)))
    if re.fullmatch(r"[a-z0-9]{2,}", a):  # 「TDK盃」：整個字相符就是
        return _has_word(a, name)
    if a in b and re.search(r"[^a-z0-9]", a):
        return True
    # 中文兩字一組比對；英文要整個字相符，否則「i-ONE」會對到 competition elite 這類字串。
    units = {w[i:i + 2]: 1 for w in re.findall(r"[^a-z0-9]{2,}", a) for i in range(len(w) - 1)}
    got = sum(n for u, n in units.items() if u in b)
    total = sum(units.values())
    for w in set(re.findall(r"[a-z0-9]{2,}", a)):
        total += len(w) - 1
        got += (len(w) - 1) * _has_word(w, name)
    return total >= 3 and got >= 0.6 * total


def _has_word(word: str, name: str) -> bool:
    """name 裡是否有這個英文字；「i-ONE」「i ONE」都算 ione。"""
    words = re.findall(r"[a-z0-9]+", unicodedata.normalize("NFKC", name).lower())
    return any("".join(words[i:j]) == word for i in range(len(words)) for j in range(i + 1, len(words) + 1))


_KINDS = {"hackathon": "黑客松", "competition": "競賽", "contest": "競賽", "challenge": "挑戰賽", "黑客松": "黑客松", "駭客松": "黑客松",
          "挑戰賽": "挑戰賽", "競賽": "競賽", "比賽": "競賽"}
_BRANDED = re.compile(r"([a-z0-9]{12,}?)(?:innovation|innovative|創新|創意)?(hackathon|competition|contest|challenge|黑客松|駭客松|挑戰賽|競賽|比賽)(?:$|open|now|報名|徵件)")


@lru_cache(maxsize=8192)
def brand_key(norm: str) -> str:
    """英文專名加上競賽類型，讓同一場的中英文標題對得起來；專名後面還有地點或組別時回傳空字串。"""
    m = _BRANDED.match(norm)
    return f"{m[1]}|{_KINDS[m[2]]}" if m else ""


_KIND_END = re.compile(r"(?:競賽|大賽|大賞|挑戰賽|獎)$")
_CUP = re.compile(r"^(?:第\d+屆)?([^\W\d_]{2,10}?)盃(.*)$")


def _same_cup(a: str, b: str) -> bool:
    """「虎門尤拉盃」與「虎門尤拉盃CAE創意大賽」、「國研盃i-ONE創新獎」與「國研盃i-ONE儀器科技創新獎」是同一場。"""
    ma, mb = _CUP.match(a), _CUP.match(b)
    if not ma or not mb or ma[1] != mb[1]:
        return False
    ea, eb = _EDITION.search(a), _EDITION.search(b)
    if ea and eb and ea[1] == eb[1] and bool(re.search(_NOUN, ma[2])) != bool(re.search(_NOUN, mb[2])) and "組" not in ma[2] + mb[2]:
        return True  # 「第24屆某某盃創意獎」與新聞標題「第24屆某某盃新增品牌形象類」
    short, long = sorted((ma[2], mb[2]), key=len)
    if "組" in long:
        return False
    if len(rest := _KIND_END.sub("", short)) >= 4 and rest == _KIND_END.sub("", long):  # 「…科技創新獎」與「…科技創新競賽」
        return True
    if not short:
        return len(_GENERIC.sub("", ma[1])) >= 4
    same = next((i for i, (x, y) in enumerate(zip(short, long)) if x != y), len(short))
    return same >= 3 and long.endswith(short[same:])


_HOSTED = re.compile(r"[\u4e00-\u9fff]{1,12}(?:部|署|局|處|院|會|大學|科大|公司|中心|政府)")


def same_contest(a: str, ya: int | None, b: str, yb: int | None) -> bool:
    if ya and yb and ya != yb:
        return False
    if a == b:
        return len(a) >= 3
    if (key := brand_key(a)) and key == brand_key(b):
        return True
    # 只有一邊寫屆次時，去掉屆次再比；名稱太籠統就不併。
    if bool(_NTH.search(a)) != bool(_NTH.search(b)):
        a, b = _NTH.sub("", a), _NTH.sub("", b)
        if a == b and len(_GENERIC.sub("", a)) >= 3 and not topic_only(a):
            return True
    # 數字不同代表不同屆次、組別或場次，不能合併。
    if re.findall(r"\d+", a) != re.findall(r"\d+", b):
        return False
    if _same_cup(a, b):
        return True
    short, long = sorted((a, b), key=len)
    if len(short) >= 7 and long.startswith(short + "暨") or len(short) >= 15 and long.startswith(short + "and"):  # 「某某競賽」與「某某競賽暨某某挑戰賽」
        return True
    if (ed := _EDITION.match(short)) and _EDITION.match(long) and _HOSTED.fullmatch(long[ed.end():len(long) - len(short) + ed.end()]) and long.endswith(short[ed.end():]) and len(short) - ed.end() >= 5:
        return True  # 「第3屆智慧創新大賞」與「經濟部第3屆智慧創新大賞」
    if "盃" in short and len(short) >= 6 and long.endswith(short) and _HOSTED.fullmatch(long[:-len(short)]):
        return True  # 「技職盃黑客松競賽」與「某某大學技職盃黑客松競賽」
    # 「第27屆某某獎」與「第27屆某某獎─副標題」是同一場；多出來的是組別時不算。
    if (_EDITION.match(short) and long.startswith(short) and "組" not in long[len(short):]
            and re.search(rf"{_NOUN}$", short) and len(_GENERIC.sub("", short)) >= 3):
        return True
    if _TOPIC_EN.fullmatch(short):  # 「Design Competition」每個單位都有，不能併進「AIAA Design Competitions」
        return False
    if len(short) >= 7 and short in long and len(short) / len(long) > 0.6:
        return True
    # 長度差太多時相似度不可能到 0.9，先擋掉才不用逐筆細比。
    alike = lambda x, y: SequenceMatcher(None, x, y, autojunk=False).ratio()  # noqa: E731
    if len(short) < 6 or 2 * len(short) < 0.9 * (len(a) + len(b)) or alike(a, b) < 0.9:
        return False
    x, y = (_TOPIC_TAIL.sub("", n) for n in (a, b))  # 「VFS Student Design Competition」與「ASME …」：後半段大家都一樣，前面的字才是區別
    return x == y or alike(x, y) >= 0.8


# 駝峰式英文專名，例如 RunSpace、ActInSpace；平台、語言與公司名稱各家競賽都會提到，不能用來認定同一場。
_CAMEL = re.compile(r"(?<![A-Za-z0-9])[A-Z][a-z]+(?:(?:[A-Z][a-z]+)+|\d{2,3})(?![A-Za-z0-9])|(?<![A-Za-z0-9])[A-Z]+[a-z]+[A-Za-z]*-[A-Z]{2,}(?![A-Za-z0-9])|(?<![A-Za-z0-9])[a-z]-[A-Z]{3,}(?![A-Za-z0-9])")  # CareerHack、Coding101、EBiM-SN、i-ONE
_PLATFORM = re.compile(r"^(?:you\s?tube|face\s?book|git(?:hub|lab)|linked\s?in|tik\s?tok|open(?:ai|cv|source)|chat\s?gpt|solidworks|labview|raspberry|javascript|typescript|powerpoint|tensorflow|pytorch|"
                       r"hackathon|devpost|mathworks|youtube|wechat|whatsapp|autocad|stackoverflow|spacex|mongodb|airasia|mediatek|hacker(?:rank|earth)|taiwan\w*)$", re.I)


def _shortened(x: str, y: str) -> bool:
    """「i-ONE 儀器競賽」是「國研盃 i-ONE 儀器科技創新競賽」的簡稱：每一小段都依序出現，而且除了品牌還有同樣的主題。"""
    short, long = sorted((_KIND_END.sub("", x), _KIND_END.sub("", y)), key=len)  # 「競賽」與「獎」是同一場的不同叫法
    if len(re.sub(r"[a-z0-9]", "", _GENERIC.sub("", short))) < 2:
        return False
    at = blocks = i = 0
    while i < len(short):
        n = next((n for n in range(len(short) - i, 1, -1) if long.find(short[i:i + n], at) >= 0), 0)
        if not n:
            return False
        at = long.find(short[i:i + n], at) + n
        i, blocks = i + n, blocks + 1
    return blocks <= 3


def same_brand(a, b) -> bool:
    """同一年、名稱裡有同一個英文專名（至少一邊是中文名稱）的，是同一場的不同寫法。"""
    na, nb = a["name"], b["name"]
    if a["year"] and b["year"] and a["year"] != b["year"] or not re.search(r"[\u4e00-\u9fff]", na + nb):
        return False
    ea, eb = (_EDITION.search(re.sub(r"第\s*([〇零一二三四五六七八九十百]+)\s*屆", _arabic, n)) for n in (na, nb))  # norm 可能已把屆次切掉
    if ea and eb and ea[1] != eb[1]:
        return False
    if (not (a["year"] or ea) or not (b["year"] or eb)) and not (a["deadline"] and a["deadline"] == b["deadline"]) and not _shortened(a["norm"], b["norm"]):
        return False  # 有一邊看不出是哪一年，只有截止日同一天、或明顯是簡稱時才當作同一場
    words = lambda s: {w.lower() for w in _CAMEL.findall(s) if (len(w) >= 7 or "-" in w and len(w) >= 5) and not _PLATFORM.match(w) and (not is_corporate(w) or w.lower().endswith("hack"))}  # noqa: E731
    return bool(words(na) & words(nb)) and "組" not in na + nb


@lru_cache(maxsize=8192)  # 每次更新清單都要兩兩比對，不快取會隨筆數平方變慢
def series_key(norm: str) -> str:
    """同一競賽不同屆次共用的名稱。太籠統的名稱（如「程式設計競賽」）回傳空字串，避免把不同單位的競賽當成同一系列。"""
    key = _NTH.sub("", norm)
    core = _GENERIC.sub("", key)
    return key if len(core) >= (3 if re.search(r"[\u4e00-\u9fff]", core) else 8) else ""


def newer(a, b) -> bool:
    """a 是否為同系列中比 b 更新的一屆。"""
    ea, eb = _NTH.search(a["norm"]), _NTH.search(b["norm"])
    if ea and eb:
        return int(re.sub(r"\D", "", ea[0])) > int(re.sub(r"\D", "", eb[0]))
    if a["year"] and b["year"]:
        return a["year"] > b["year"]
    return bool(a["deadline"] and b["deadline"] and (date.fromisoformat(a["deadline"]) - date.fromisoformat(b["deadline"])).days > NEXT_EDITION)


_HOST = re.compile(r"[\u4e00-\u9fff]{2,8}?(?:大學|科大|學院|高中|高工|市政府|縣政府)")
_HOST_COMMON = re.compile(r"國立|私立|市立|財團法人|社團法人|中華民國|台灣|臺灣|科技大學|大學|科大|學院|高中|高工|政府|股份有限公司|有限公司|公司|教育|基金會|協會|學會|中心|[市縣部處局\W_a-z\d]")


def hosts_differ(a, b) -> bool | None:
    """兩筆的主辦單位是否明顯不同；看不出來時回傳 None。"""
    ha, hb = (_HOST_COMMON.sub("", f"{r['organizer']}{''.join(_HOST.findall(r['name']))}".lower().replace("臺", "台")) for r in (a, b))
    if len(ha) < 2 or len(hb) < 2:
        return None
    return SequenceMatcher(None, ha, hb, autojunk=False).find_longest_match().size < 2


_TOPIC_EN = re.compile(
    r"(?:the|annual|national|international|global|world|student|undergraduate|graduate|university|college|high|middle|school|youth|open|online|virtual|design|build|project|engineering|"
    r"science|stem|technology|tech|innovation|invention|creative|robotics?|robots?|drones?|uavs?|aerial|autonomous|vehicles?|space|rocket(?:ry)?|cansat|aerospace|aircraft|ai|data|machine|"
    r"learning|programming|coding|software|hardware|electronics?|electrical|circuits?|mechanical|materials?|energy|solar|cyber|security|ctf|defen[cs]e|chip|semiconductor|research|papers?|"
    r"case|business|and|of|for|in|\d)*(?:competitions?|challenges?|contests?|hackathons?|awards?|olympiads?|cup)")


_TOPIC_TAIL = re.compile(f"{_TOPIC_EN.pattern}$")


@lru_cache(maxsize=8192)
def topic_only(norm: str) -> bool:
    """像「無人機競賽」「Design Competition」這種只有主題的名稱，不同單位都會用。"""
    if _TOPIC_EN.fullmatch(norm):
        return True
    latin = re.sub(r"[^a-z]", "", norm)
    if len(latin) >= 4 and not _TOPIC_EN.fullmatch(latin + "contest"):  # 「Asian Try Zero-G 競賽」的英文就是名稱
        return False
    return not _EDITION.search(norm) and len(re.sub(r"[^\u4e00-\u9fff]", "", _GENERIC.sub("", norm))) <= 3 and bool(re.search(r"[\u4e00-\u9fff]", norm))


_LEVEL = re.compile(r"國小|國中|高中|高職|undergraduate|graduate|high ?school|middle ?school|elementary|\b(?:pro|junior|jr|senior|mini|kids|elite)\b", re.I)
_AREA = re.compile(r"(?:新竹|嘉義)[市縣]|台北|新北|基隆|桃園|苗栗|台中|彰化|南投|雲林|台南|高雄|屏東|宜蘭|花蓮|台東|澎湖|金門|[\u4e00-\u9fff]{2}(?=站)")
# 「某某 Student Germany」「某某 Student Spain」是各國分開辦的；「…, Germany」「…（Korea）」只是舉辦地點
_NATION = re.compile(r"(?<=[a-z]) (germany|france|spain|italy|portugal|netherlands|belgium|austria|switzerland|poland|czech(?:ia| republic)?|hungary|romania|greece|croatia|sweden|norway|finland|denmark|ireland|scotland|"
                     r"uk|united kingdom|usa|united states|canada|mexico|brazil|japan|korea|china|taiwan|hong kong|india|bharat|singapore|malaysia|thailand|indonesia|vietnam|philippines|australia|new zealand|"
                     r"turkey|t[uü]rkiye|egypt|jordan|qatar|uae|saudi arabia|israel)(?= *(?:20\d\d)?$)")
_FINALE = re.compile(r"championships?|cup|awards?|league|games|summit|festival|week|expo")
_SAME_TAIL = re.compile(r"(?:registration|register|submissions?|open|now|is|live|official|website|site|home|page|rules|faqs?|about|details?|prizes?|deadlines?|timeline|apply|applications?|finals?|"
                        r"launch|announce(?:d|ment)|overview|info(?:rmation)?|for|students?|series|program(?:me)?|winners?|results?|call|by|devpost|mlh|luma|kaggle|unstop|edition|season|online|virtual|guide|tracks?|event)+")


def _siblings(a, b) -> bool:
    """「某某 Hackathon – Oslo」「某某 Hackathon – Delft」：同一個網站上一場一頁，開頭相同、結尾各寫各的，是各地分開辦的。"""
    (ha, pa), (hb, pb) = (_page_key(r["url"] or "") if "url" in r.keys() else ("", "") for r in (a, b))
    if not ha or ha != hb or pa == pb:
        return False
    wa, wb = (re.findall(r"[a-z0-9]+", re.sub(r"\b20\d\d\b", "", r["name"].lower())) for r in (a, b))
    n = next((i for i, (x, y) in enumerate(zip(wa, wb)) if x != y), min(len(wa), len(wb)))
    tails, head = wa[n:] + wb[n:], "".join(wa[:n])
    if len(head) < 8 or not wa[n:] or not wb[n:] or any(has_contest_word(w) or _SAME_TAIL.fullmatch(w) or _FINALE.fullmatch(w) for w in tails):
        return False
    # 競賽自己的網站也有「某某 – Judges」「某某 – Sponsors」，網址只寫 /judges；一場一頁的網站，網址會寫出整個名稱
    return bool(_LISTS.search(ha)) or all(head in re.sub(r"[\W_]", "", p.lower()) for p in (pa, pb))


def distinct(a, b) -> bool:
    """名稱很像，但組別、縣市或城市不同，是分開報名的競賽；合併會讓其中一場的截止日消失。"""
    if _siblings(a, b):
        return True
    na, nb = (unicodedata.normalize("NFKC", r["name"]).lower().replace("臺", "台") for r in (a, b))
    if re.sub(r"\W+", "", na) == re.sub(r"\W+", "", nb):
        return False  # 「RoboCupJunior」與「RoboCup Junior」只差一個空格
    level = lambda s: {x.replace("高職", "高中").replace(" ", "") for x in _LEVEL.findall(s)}  # noqa: E731
    if level(na) != level(nb):
        return True
    pa, pb = set(_AREA.findall(na)), set(_AREA.findall(nb))
    if pa and pb and not pa & pb:
        return True
    if _NATION.findall(na) != _NATION.findall(nb):
        return True
    # 「Formula Student KSAE」比「Formula Student」多了別的字，是另外辦的分站；多的是「Challenge」「Registration」才是同一場
    x, y = sorted((re.sub(r"\s*\b20\d\d\b", "", n).strip() for n in (na, nb)), key=len)
    if re.match(r"[a-z]", x) and (m := re.fullmatch(re.escape(x) + r"((?: [a-z]{2,15}){1,2})", y)) and not any(
            has_contest_word(w) or _SAME_TAIL.fullmatch(w) or _FINALE.fullmatch(w) for w in m[1].split()):
        return True
    short, long = sorted((a["norm"], b["norm"]), key=len)
    tail = long[len(short):]
    return (long.startswith(short) and bool(re.search(r"(?:hackathon|challenge|competition|contest)$", short))
            and bool(re.fullmatch(r"[a-z]{3,15}", tail)) and not _SAME_TAIL.fullmatch(tail))


# 很多競賽共用的網站；同一個網站不代表同一場
_SHARED = re.compile(r"(?:^|\.)(?:devpost|mlh|luma|lu|kaggle|unstop|beecompete|bhuntr|accupass|kktix|facebook|instagram|threads|x|twitter|youtube|youtu|medium|github|notion|google|wixsite|weebly|blogspot|wordpress|"
                     r"studentcompetitions|contestwatchers|hackerearth|drivendata|ctftime|bsky)\.(?:com|io|org|tw|be|site|ma|app|net)$|\.edu(?:\.\w+)?$|\.ac\.\w+$|\.gov(?:\.\w+)?$")
# 一場一頁的競賽平台：同一天的兩頁是兩個場次
_LISTS = re.compile(r"(?:^|\.)(?:devpost|mlh|luma|lu|kaggle|unstop|beecompete|bhuntr|accupass|kktix|studentcompetitions|contestwatchers|hackerearth|drivendata|ctftime)\.(?:com|io|org|tw|ma|app|net)$")
_LANGUAGE = re.compile(r"^(?:lang|locale|hl|language|lng)$", re.I)
# 「IEEE」「ICRA」是單位或研討會的縮寫，同一個單位會辦很多場
_ORG_WORD = re.compile(r"^(?:society|institutes?|association|engineers?|aeronautics|astronautics|university|college|agency|administration|academy|federation|foundation|council|union|cent(?:er|re)|committee|"
                       r"company|corporation|conference|symposium|congress|workshop|department|ministry|laborator(?:y|ies)|organi[sz]ation)$", re.I)
_SHORT = re.compile(r"(?<![A-Za-z0-9])[A-Z]{2,}(?:-[A-Z]+)*(?![A-Za-z0-9])")


@lru_cache(maxsize=16384)
def _page_key(url: str) -> tuple[str, str]:
    """(網站, 去掉語言參數的網址)。"""
    p = urlsplit(url)
    host = (p.hostname or "").removeprefix("www.")
    query = "&".join(q for q in p.query.split("&") if q and not _LANGUAGE.match(unquote(q.split("=")[0])))
    return host, urlunsplit(("", host, p.path, query, ""))


@lru_cache(maxsize=16384)
def _shorts(name: str) -> frozenset[str]:
    """名稱裡的縮寫：TDTH、ATZ-G、MCM。"""
    return frozenset(s for w in _SHORT.findall(name) if len(s := w.replace("-", "").lower()) >= 3)


@lru_cache(maxsize=16384)
def _initials(name: str) -> tuple[tuple[str, tuple[str, ...]], ...]:
    """每個字的字首連起來；第二種不計 of、in 這類小字。"""
    words = tuple(w.lower() for w in re.findall(r"[A-Za-z]+", name))
    return tuple(("".join(w[0] for w in ws), ws) for ws in (words, tuple(w for w in words if w not in _SMALL)))


def _short_for(short: str, full: str, sure: bool) -> bool:
    """short 名稱裡的縮寫，是不是 full 名稱的字首，例如「TDTH 臺灣國防科技黑客松」與「Taiwan Defense Tech Hackathon」。sure 代表另有主辦、日期或網站相同。"""
    for s in _shorts(short):
        for letters, words in _initials(full):
            i = letters.find(s)
            spelled = words[i:i + len(s)] if i >= 0 else ()
            if not spelled or any(_ORG_WORD.match(w) for w in spelled):
                continue
            if sure:
                return True
            # 沒有其他佐證時：縮寫要夠長、全名不是籠統的主題，而且除了縮寫沒有別的英文字或地名（「ICPC 桃園站」是分站）
            rest = [w for w in re.findall(r"[a-z]{3,}", re.sub(re.escape(s), " ", short.replace("-", "").lower())) if not _TOPIC_EN.fullmatch(w + "contest")]
            # 全名也要剛好拼完，不能把別的縮寫當成一個字：「ASME Extended Reality Challenge」湊巧是 AERC
            rest += [w for w in (*words[:i], *words[i + len(s):]) if len(w) >= 3 and w != s and not _TOPIC_EN.fullmatch(w + "contest")]
            rest += [w for w in spelled if len(w) >= 3 and w.upper() in full] if not full.isupper() else []
            if len(s) >= 4 and not _TOPIC_EN.fullmatch("".join(spelled)) and not rest and not _AREA.search(short.replace("臺", "台")) and not re.search(r"站|[分賽]區", short):
                return True
    return False


def _words(name: str) -> set[str]:
    """能和別場區分的英文字。"""
    return {w for w in re.findall(r"[a-z]{4,}", name.lower()) if not _TOPIC_EN.fullmatch(w + "contest")}


_EVENT_HOST = re.compile(r"cup|hack|challenge|contest|compet|olympi|race|rover|award|prize|jam|games?$")


def linked(a, b) -> bool:
    """名稱寫法差很多，但有別的證據是同一場：同一網頁的不同語言、縮寫與全名、同一天截止、同一個官網。"""
    if a["year"] and b["year"] and a["year"] != b["year"]:
        return False
    na, nb, ea, eb = a["norm"], b["norm"], _EDITION.search(a["norm"]), _EDITION.search(b["norm"])
    if ea and eb and ea[1] != eb[1] or "組" in na + nb:
        return False
    get = lambda r, k: r[k] if k in r.keys() else None  # noqa: E731
    (ha, pa), (hb, pb) = _page_key(get(a, "url") or ""), _page_key(get(b, "url") or "")
    if ha and pa == pb:
        return True
    day = any(get(a, k) and get(a, k) == get(b, k) for k in ("deadline", "event_start"))
    if not day and a["deadline"] and b["deadline"]:
        return False
    site = bool(ha) and ha == hb and not _SHARED.search(ha)  # 同一個官網
    if day and ha == hb and _LISTS.search(ha):
        return False
    host = a["organizer"].strip().lower()
    sure = day or site or len(host) >= 3 and host == b["organizer"].strip().lower()
    if _short_for(a["name"], b["name"], sure) or _short_for(b["name"], a["name"], sure):
        return True
    x, y = (re.sub(r"(?:hackathon|黑客松|駭客松)$", "", n) for n in (na, nb))
    if x == y and x != na and y != nb and len(x) >= 3 and x.isalnum() and x.isascii() and a["year"] and a["year"] == b["year"] and not _TOPIC_EN.fullmatch(x + "hackathon"):
        return True  # 「2026 NASA 黑客松」與「NASA Hackathon 2026」
    if day:
        short, long = sorted((_EDITION.sub("", na), _EDITION.sub("", nb)), key=len)
        if long.startswith(short) and len(_GENERIC.sub("", short)) >= (7 if short.isascii() else 4) and not _TOPIC_EN.fullmatch(short):
            return True  # 「2026 旺宏金矽獎」與「第27屆旺宏金矽獎-半導體設計與應用大賽」
        if long.endswith(short) and len(short) >= 5 and _HOSTED.fullmatch(long[:-len(short)]):
            return True  # 「2027智慧創新大賞」與「2027經濟部第三屆智慧創新大賞」
        if any(len(s) >= 4 and s in (na, nb) for s in _shorts(a["name"]) & _shorts(b["name"])):
            return True  # 標題被截斷，只剩「2027 ATZ-G」
        for me, other in ((a, nb), (b, na)):  # 「NASA 黑客松」的主辦欄寫「NASA Space Apps」，另一場正好叫這個名字
            own = _letters(me["organizer"])
            if len(own) >= 10 and other.startswith(own) and other != own and own.startswith(x if me is a else y) and own != (x if me is a else y):
                return True
        if site and len(_words(a["name"]) & _words(b["name"])) >= 2:
            return True
    # 網域就是競賽名稱的官網（aicup.tw），整個網站都在講這一場
    return site and any(p in (na, nb) and _EVENT_HOST.search(p) for p in (re.sub(r"[\W_]", "", p) for p in ha.split(".")))


_DOCUMENT = re.compile(r"\b(?:manual|handbook|rulebook|guide(?:lines?)?|rules|policy|faqs?|resources)\b|手冊|簡章|辦法", re.I)


def _name_rank(r) -> tuple[bool, bool, bool, bool]:
    """合併後要留哪個名稱：規則手冊的標題最不適合，再看認不認得出是哪一場、有沒有寫明「某某競賽」。"""
    return not _DOCUMENT.search(r["name"]), not topic_only(r["norm"]), bool(re.search(rf"{_NOUN}$", r["norm"])), has_contest_word(r["name"])


def _one_edition(a, b) -> bool:
    """「115學年度某某盃」與「2027某某盃」是不是同一屆：學年度從 2026 年 8 月到隔年 7 月，要看截止日落在哪裡。"""
    if not (a["year"] and b["year"]) or a["year"] == b["year"] or ("學年" in a["name"]) == ("學年" in b["name"]):
        return False
    if "學年" in b["name"]:
        a, b = b, a
    if not (begins := school_year(a["name"])):
        return False
    day = lambda r: r["deadline"] or (r["event_start"] if "event_start" in r.keys() else None)  # noqa: E731
    here, there = day(a), day(b)
    if there:  # 兩邊都有日期、卻差了一個月以上：是同一個學年裡秋天一場、春天一場
        near = not here or abs((date.fromisoformat(here) - date.fromisoformat(there)).days) <= SAME_ROUND
        return near and f"{begins}-08-01" <= there <= f"{begins + 1}-07-31" and b["year"] in (begins, begins + 1)
    # 寫年份的那一筆還沒公布日期：學年度那一場還沒截止，說的才是同一場；已經截止了，就是下一屆
    return bool(here) and here >= date.today().isoformat() and b["year"] in (int(here[:4]), begins + 1)


def same_event(a, b) -> bool:
    """名稱相同，而且不是不同單位、組別或地點，也不是相隔半年以上的另一屆。"""
    common = topic_only(a["norm"]) or topic_only(b["norm"])
    if _one_edition(a, b) and not (common and hosts_differ(a, b) is None):  # 「115學年度專題製作競賽」「2027專題製作競賽」：很多學校都辦，不知道主辦是誰就不併
        a = {**dict(a), "year": b["year"]}
    if not same_contest(a["norm"], a["year"], b["norm"], b["year"]) and not same_brand(a, b) and not linked(a, b):
        return False
    if distinct(a, b):
        return False
    if a["deadline"] and b["deadline"] and abs((date.fromisoformat(a["deadline"]) - date.fromisoformat(b["deadline"])).days) > NEXT_EDITION:
        return False
    return not (common and hosts_differ(a, b))


def succeeds(a, b) -> bool:
    """a 是否為 b 的下一屆（或更後面的一屆）。"""
    key = series_key(a["norm"])
    if not key or key != series_key(b["norm"]) or not newer(a, b) or _one_edition(a, b):
        return False
    differ = hosts_differ(a, b)
    return differ is False or (differ is None and not topic_only(key))  # 「第三屆無人機創意競賽」很多單位都辦，不知道主辦是誰就不能當成前一屆


# 最後一個已知的日子。沒有截止日但活動已結束，也算截止；什麼日期都沒有時看是哪一年的場次：
# 「2026 某某競賽」過了 2026 年就是結束了，「115 學年度」會跨到隔年夏天。學年度可能只寫在合併進來的另一個網頁上。
_LAST_DAY = ("COALESCE(deadline,event_end,event_start,NULLIF(max(COALESCE(last_day(name),year||'-12-31',''),"
             "COALESCE((SELECT max(school_end(t.title)) FROM links t WHERE t.contest_id=id AND (t.title LIKE '%學%' OR t.title LIKE '%year%')),'')),''))")


def _last_day(name: str) -> str | None:
    return day.isoformat() if (day := last_day(name)) else None


def _school_end(name: str) -> str:
    """名稱寫的學年度到哪一天；沒寫學年度就是空字串。"""
    return f"{year + 1}-07-31" if (year := school_year(name)) else ""


class Database:
    def __init__(self, path: Path | str):
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._c = sqlite3.connect(path, check_same_thread=False)
        self._c.row_factory = sqlite3.Row
        self._c.create_function("last_day", 1, _last_day, deterministic=True)
        self._c.create_function("school_end", 1, _school_end, deterministic=True)
        self._lock = threading.RLock()
        with self._lock:
            self._c.execute("PRAGMA foreign_keys=ON")
            self._c.execute("PRAGMA journal_mode=WAL")
            self._c.executescript(_SCHEMA)
            self._migrate()
            self._c.execute("UPDATE runs SET state='interrupted' WHERE state='running'")
            self._c.commit()

    def _migrate(self) -> None:
        """替舊資料庫補上新欄位，並從已讀過的網頁判斷是否例行舉辦。"""
        have = lambda t: {r["name"] for r in self._c.execute(f"PRAGMA table_info({t})")}  # noqa: E731
        for col in ("deadline TEXT", "deadline_quote TEXT NOT NULL DEFAULT ''"):
            if col.split()[0] not in have("links"):
                self._c.execute(f"ALTER TABLE links ADD COLUMN {col}")
        if "daily" not in have("runs"):
            self._c.execute("ALTER TABLE runs ADD COLUMN daily INTEGER NOT NULL DEFAULT 0")
        changed = []
        fresh_rules = self._c.execute("PRAGMA user_version").fetchone()[0] >= RULES
        for r in self._c.execute("SELECT id, name, norm, year FROM contests").fetchall():  # 名稱規則更新後，舊資料要用同一套
            name = clean_name(r["name"]) or r["name"]
            if (name, norm := norm_name(name) or name.lower(), year := latest_year(name) or r["year"]) != (r["name"], r["norm"], r["year"]):
                self._c.execute("UPDATE contests SET name=?, norm=?, year=? WHERE id=?", (name, norm, year, r["id"]))
                changed.append(r["id"])
        if "rounds" not in have("contests"):
            self._c.execute("ALTER TABLE contests ADD COLUMN rounds TEXT NOT NULL DEFAULT '[]'")
            for r in self._c.execute("SELECT l.contest_id, p.url, p.text FROM links l JOIN pages p ON p.url=l.url").fetchall():
                if found := find_rounds(r["text"], since=published(r["text"], r["url"])):
                    self._set_rounds(self._c, r["contest_id"], found)
        if "recur" in have("contests"):
            for cid in changed if fresh_rules else ():
                self._absorb(self._c, cid)
            if not fresh_rules and self._c.execute("SELECT 1 FROM contests").fetchone():  # 規則改過：截止日與領域要重新判斷，沒改名的也可能和別筆是同一場
                print("程式更新過，正在用新的規則重新整理清單，競賽多時約需一分鐘……", flush=True)
                self._redate(self._c)
                self._remerge(self._c)
                self._recheck(self._c)
            self._c.execute(f"PRAGMA user_version={RULES}")  # 最後才記，和整理的結果一起存：整理到一半被關掉，下次要重做
            return
        self._c.execute("ALTER TABLE contests ADD COLUMN recur INTEGER NOT NULL DEFAULT 0")
        self._c.execute("ALTER TABLE contests ADD COLUMN recur_note TEXT NOT NULL DEFAULT ''")
        for r in self._c.execute("SELECT id, name, summary FROM contests").fetchall():
            texts = [p["text"] for p in self._c.execute(
                "SELECT p.text FROM links l JOIN pages p ON p.url=l.url WHERE l.contest_id=?", (r["id"],))] or [r["summary"]]
            level, note = max((recurrence(r["name"], t) for t in texts), key=lambda x: x[0])
            self._c.execute("UPDATE contests SET recur=?, recur_note=? WHERE id=?", (level, note, r["id"]))
        self._c.execute(f"PRAGMA user_version={RULES}")

    def close(self) -> None:
        self._c.close()

    @contextmanager
    def _tx(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            try:
                yield self._c
                self._c.commit()
            except BaseException:
                self._c.rollback()
                raise

    # ---- 搜尋紀錄 ----
    def start_run(self, query: str, daily: bool = False) -> int:
        with self._tx() as c:
            if daily:
                c.execute("DELETE FROM runs WHERE daily=1 AND id NOT IN (SELECT id FROM runs WHERE daily=1 ORDER BY id DESC LIMIT ?)", (KEEP_DAILY - 1,))
            return int(c.execute("INSERT INTO runs(query, started, daily) VALUES(?,?,?)",
                                 (query, time.strftime("%Y-%m-%d %H:%M"), int(daily))).lastrowid or 0)

    def end_run(self, run_id: int, state: str) -> None:
        with self._tx() as c:
            c.execute("UPDATE runs SET state=? WHERE id=?", (state, run_id))
            self._settle(c)

    @staticmethod
    def _settle(c: sqlite3.Connection) -> None:
        """搜尋結束後整理：合併中英文標題，找到兩屆以上的標為歷年舉辦，並清掉不需要再留的過期競賽。收藏的一律保留。"""
        brands: dict[str, list[int]] = {}
        for r in c.execute("SELECT id, norm FROM contests ORDER BY id DESC"):
            if key := brand_key(r["norm"]):
                brands.setdefault(key, []).append(r["id"])
        for ids in brands.values():
            for cid in ids[:-1]:
                Database._absorb(c, cid)
        Database._remerge(c)  # 存進來時還看不出相同、後來補上日期或名稱才相同的
        for r in c.execute("SELECT DISTINCT c.id FROM contests c JOIN links l ON l.contest_id=c.id WHERE c.rounds='[]' AND c.deadline<? AND l.deadline>=?",
                           (date.today().isoformat(),) * 2).fetchall():  # 一校的收件日過了，換下一校的
            Database._agree(c, r["id"])
        groups: dict[str, list[sqlite3.Row]] = {}
        for r in c.execute("SELECT id,name,norm,year,deadline,organizer,recur FROM contests"):
            if key := series_key(r["norm"]):
                groups.setdefault(key, []).append(r)
        old: list[int] = []
        for rows in groups.values():
            for r in rows:
                past = [x for x in rows if succeeds(r, x)]
                if past and r["recur"] < 2:
                    last = max(past, key=lambda x: (x["year"] or 0, x["deadline"] or ""))
                    when = f"，{last['deadline']} 截止" if last["deadline"] else ""
                    c.execute("UPDATE contests SET recur=2, recur_note=? WHERE id=?", (f"找到前一屆「{last['name']}」{when}", r["id"]))
                if any(succeeds(x, r) for x in rows):
                    old.append(r["id"])
        day = lambda n: (date.today() - timedelta(days=n)).isoformat()  # noqa: E731
        # 「116 學年度，6月30日截止」在開學前就截止的，留到那個學年度過完：太早刪掉，重讀同一頁會以為是明年六月
        c.execute(f"DELETE FROM contests WHERE starred=0 AND (({_LAST_DAY}<? AND recur=0 AND school_end(name)<?) OR {_LAST_DAY}<?)",
                  (day(KEEP_CLOSED), day(0), day(KEEP_RECURRING)))
        c.executemany(f"DELETE FROM contests WHERE id=? AND starred=0 AND {_LAST_DAY}<?", [(i, day(KEEP_CLOSED)) for i in old])
        # 已經有更新的一屆，沒寫日期的舊一屆也一定辦完了，不能列成還能報名
        c.executemany("DELETE FROM contests WHERE id=? AND starred=0 AND COALESCE(deadline,event_end,event_start) IS NULL", [(i,) for i in old])
        c.execute("DELETE FROM contests WHERE starred=0 AND COALESCE(deadline,event_end,event_start) IS NULL AND last_seen<?", (day(KEEP_UNDATED),))

    def runs(self, limit: int = 12, daily: int = 3) -> list[dict]:
        """最近的搜尋。每日更新另外計數，才不會把使用者自己的搜尋擠出名單。"""
        with self._lock:
            return [dict(r) for r in self._c.execute(
                "SELECT r.*, (SELECT count(*) FROM run_items i JOIN contests c ON c.id=i.contest_id AND c.hidden=0"
                " WHERE i.run_id=r.id) AS found FROM runs r WHERE id IN (SELECT id FROM runs WHERE daily=0 ORDER BY id DESC LIMIT ?)"
                " OR id IN (SELECT id FROM runs WHERE daily=1 ORDER BY id DESC LIMIT ?) ORDER BY id DESC", (limit, daily))]

    def newest_id(self) -> int:
        with self._lock:
            return self._c.execute("SELECT COALESCE(max(id),0) FROM contests").fetchone()[0]

    def with_ai(self) -> set[str]:
        """AI 已整理過的競賽有哪些網址。"""
        with self._lock:
            return {r["url"] for r in self._c.execute("SELECT l.url FROM links l JOIN contests c ON c.id=l.contest_id WHERE c.ai=1")}

    # ---- 設定 ----
    def get(self, key: str) -> dict:
        with self._lock:
            r = self._c.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        try:
            v = json.loads(r["value"]) if r else {}
        except ValueError:
            v = {}
        return v if isinstance(v, dict) else {}

    def put(self, key: str, value: dict) -> None:
        with self._tx() as c:
            c.execute("INSERT OR REPLACE INTO settings VALUES(?,?)", (key, json.dumps(value, ensure_ascii=False)))

    # ---- 使用回饋 ----
    def add_feedback(self, row: dict) -> None:
        with self._tx() as c:  # 競賽名稱與網址另存一份，競賽之後被清掉也看得懂
            c.execute("INSERT INTO feedback(created,kind,reason,text,name,url,deadline,body) VALUES(?,?,?,?,?,?,?,?)",
                      (time.strftime("%Y-%m-%d %H:%M"), *(row[k] for k in ("kind", "reason", "text", "name", "url", "deadline", "body"))))

    def feedback(self) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self._c.execute("SELECT * FROM feedback ORDER BY id DESC")]

    # ---- 快取 ----
    def page(self, url: str, max_age_days: float = 3) -> tuple[str, str] | None:
        with self._lock:
            r = self._c.execute("SELECT title, text FROM pages WHERE url=? AND fetched>?",
                                (canonical(url), time.time() - max_age_days * 86400)).fetchone()
        return (r["title"], r["text"]) if r and len(r["text"]) >= 80 else None  # 幾乎沒有內容的多半是沒讀成功，重讀一次

    def save_page(self, url: str, title: str, text: str) -> None:
        with self._tx() as c:
            c.execute("INSERT OR REPLACE INTO pages VALUES(?,?,?,?)", (canonical(url), title, text, time.time()))
            c.execute("DELETE FROM pages WHERE fetched<?", (time.time() - 30 * 86400,))

    def cached_ai(self, key: str) -> str | None:
        with self._lock:
            r = self._c.execute("SELECT value FROM ai_cache WHERE key=?", (key,)).fetchone()
        return r["value"] if r else None

    def save_ai(self, key: str, value: str) -> None:
        with self._tx() as c:
            c.execute("INSERT OR REPLACE INTO ai_cache VALUES(?,?)", (key, value))
            c.execute("DELETE FROM ai_cache WHERE rowid<=(SELECT max(rowid) FROM ai_cache)-?", (KEEP_AI,))

    # ---- 競賽 ----
    def save(self, x: Contest, run_id: int | None = None, score: int = 0) -> int:
        """新增或合併一場競賽，回傳 id。"""
        url = canonical(x.url)
        name = clean_name(x.name)
        if re.search(rf"{_NOUN}$", x.organizer):  # 主辦欄寫的是競賽名稱
            x.organizer = ""
        norm = norm_name(name) or name.lower()
        year = latest_year(name) or latest_year(x.name)
        host = x.organizer.strip()
        if 2 <= len(host) <= 40 and host.isascii() and _TOPIC_EN.fullmatch(norm) and host.lower() not in name.lower():
            name = f"{host} {name}"  # 「Design Competition」看不出是誰辦的
            norm = norm_name(name) or name.lower()
        today = date.today().isoformat()
        iso = lambda d: d.isoformat() if d else None  # noqa: E731
        held = iso(x.event_end)
        with self._tx() as c:
            row = c.execute("SELECT c.* FROM links l JOIN contests c ON c.id=l.contest_id WHERE l.url=?", (url,)).fetchone()
            if row is None:
                new = {"name": name, "norm": norm, "year": year, "deadline": iso(x.deadline), "organizer": x.organizer, "url": url, "event_start": iso(x.event_start)}
                row = next((r for r in c.execute(f"SELECT * FROM contests ORDER BY {_NEWEST}") if same_event(new, r)), None)
            if row is None:
                cid = int(c.execute(
                    "INSERT INTO contests(name,norm,year,url,organizer,summary,domains,deadline,deadline_quote,event_start,event_end,"
                    "location,mode,region,eligibility,prize,ai,first_seen,last_seen,recur,recur_note) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (name, norm, year, url, x.organizer, x.summary, json.dumps(x.domains), iso(x.deadline), x.deadline_quote,
                     iso(x.event_start), iso(x.event_end), x.location, x.mode, x.region, x.eligibility, x.prize, int(x.ai),
                     today, today, x.recur, x.recur_note)).lastrowid or 0)
            else:
                cid = row["id"]
                # AI 或平台資料優先，否則只補空欄。
                better = x.ai and (not row["ai"] or row["url"] == url)
                pick = lambda new, old: (new or old) if better else (old or new)  # noqa: E731
                same_page = row["url"] == url
                # 平台寫明的日期比較可靠；官網常常還放著去年的
                given = x.source in _READ and not x.ai and (at := c.execute("SELECT source FROM links WHERE url=?", (url,)).fetchone()) and at["source"] not in _READ
                due, quote = row["deadline"], row["deadline_quote"]
                # 平台沒給截止日、那一天本來就是從網頁讀的：以網頁現在寫的為準，早了半年以上的除外（還放著去年的）。平台給的已經過了，網頁寫得比較晚：延長了，或換成下一屆
                later = x.deadline and due and (iso(x.deadline) > due and due < today or not _BY_PLATFORM.match(quote or "") and (date.fromisoformat(due) - x.deadline).days < 180)
                if x.deadline and (same_page and (not given or later) or not due):
                    due, quote = iso(x.deadline), x.deadline_quote
                quote = quote or x.deadline_quote
                moved = same_page and x.event_start and (x.ai or not row["ai"]) and not (given and row["event_start"] and not (iso(x.event_start) > (row["event_end"] or row["event_start"]) < today))  # 改期，或同一頁換成下一屆：以現在寫的為準
                other = x.event_start and row["event_start"] and iso(x.event_start) != row["event_start"]  # 同名活動的另一站，不能拿它的結束日來配
                if not moved and (other or row["event_end"] and not (same_page and not row["event_start"] and not held)):  # 只知道「某日以前已結束」的，同一頁不再這麼寫就是又開放了
                    held = row["event_end"]
                # 社群貼文的標題常被截斷；有更完整的名稱就換掉。
                fuller = bool(re.search(rf"{_NOUN}$", norm)) and not re.search(rf"{_NOUN}$", row["norm"])
                # 同一頁重新整理出的名稱較新；AI 取過的名稱只由 AI 更新。
                rename = (same_page and (better or not row["ai"]) or fuller) and not _worse(name, row["name"], iso(x.deadline) or iso(x.event_start) or today)
                # 只有這一頁提到、又是規則判斷的，以這次重新判斷的領域為準。
                alone = same_page and not row["ai"] and c.execute("SELECT count(*) FROM links WHERE contest_id=?", (cid,)).fetchone()[0] <= 1
                doms = x.domains if (better or alone) and x.domains else list(dict.fromkeys(json.loads(row["domains"]) + x.domains))[:4]
                c.execute(
                    "UPDATE contests SET name=?,norm=?,year=?,organizer=?,summary=?,domains=?,deadline=?,deadline_quote=?,event_start=?,"
                    "event_end=?,location=?,mode=?,region=?,eligibility=?,prize=?,ai=?,last_seen=? WHERE id=?",
                    (name if rename else row["name"], norm if rename else row["norm"],
                     year if rename and same_page and year else row["year"] or year,
                     pick(x.organizer, row["organizer"]), pick(x.summary, row["summary"]), json.dumps(doms), due, quote,
                     iso(x.event_start) if moved else row["event_start"] or iso(x.event_start), held,
                     pick(x.location, row["location"]), pick(x.mode, row["mode"]), x.region if same_page and x.region else row["region"] or x.region,
                     pick(x.eligibility, row["eligibility"]), pick(x.prize, row["prize"]), int(row["ai"] or x.ai), today, cid))
                if x.recur > row["recur"]:
                    c.execute("UPDATE contests SET recur=?, recur_note=? WHERE id=?", (x.recur, x.recur_note, cid))
                if (rename and norm != row["norm"]) or _EDITION.match(row["norm"]):
                    cid = self._absorb(c, cid)
            c.execute("INSERT INTO links(url,contest_id,source,title,deadline,deadline_quote) VALUES(?,?,?,?,?,?) ON CONFLICT(url) DO UPDATE SET"
                      " source=CASE WHEN source='web' THEN excluded.source ELSE source END,"
                      " deadline=COALESCE(excluded.deadline,deadline),"
                      " deadline_quote=CASE WHEN excluded.deadline IS NULL THEN deadline_quote ELSE excluded.deadline_quote END",
                      (url, cid, x.source, x.name[:200], iso(x.deadline), x.deadline_quote))
            self._agree(c, cid)
            if x.rounds:
                self._set_rounds(c, cid, x.rounds)
            else:
                self._next_round(c, cid)
            if run_id is not None:
                c.execute("INSERT INTO run_items VALUES(?,?,?) ON CONFLICT DO UPDATE SET score=max(score,excluded.score)",
                          (run_id, cid, score))
        return cid

    @staticmethod
    def _set_rounds(c: sqlite3.Connection, cid: int, rounds: list[tuple[date, str]]) -> None:
        """記下各組截止日。較新一屆的優先；同一屆已有就不改，避免來源輪流覆蓋。"""
        row = c.execute("SELECT rounds FROM contests WHERE id=?", (cid,)).fetchone()
        old = json.loads(row["rounds"]) if row else []
        new = [[d.isoformat(), label] for d, label in rounds]
        if not old or (date.fromisoformat(new[-1][0]) - date.fromisoformat(old[-1][0])).days > NEXT_EDITION:
            c.execute("UPDATE contests SET rounds=? WHERE id=?", (json.dumps(new, ensure_ascii=False), cid))
        Database._next_round(c, cid)

    @staticmethod
    def _next_round(c: sqlite3.Connection, cid: int | None = None) -> None:
        """有分組截止日時，清單上的截止日用「下一個還沒過的」；全部過了就用最後一個。"""
        today = date.today().isoformat()
        for r in c.execute("SELECT id, deadline, deadline_quote, rounds FROM contests WHERE rounds<>'[]'" + (" AND id=?" if cid else ""), (cid,) if cid else ()).fetchall():
            rounds = json.loads(r["rounds"])
            due, label = next((x for x in rounds if x[0] >= today), rounds[-1])
            # 別的來源寫的日期晚很多，代表已是新的一屆，舊的分組不再適用。
            if r["deadline"] and (date.fromisoformat(r["deadline"]) - date.fromisoformat(rounds[-1][0])).days > NEXT_EDITION:
                c.execute("UPDATE contests SET rounds='[]' WHERE id=?", (r["id"],))
            elif r["deadline"] != due:
                c.execute("UPDATE contests SET deadline=?, deadline_quote=? WHERE id=?", (due, f"{label}：{due}", r["id"]))

    @staticmethod
    def _agree(c: sqlite3.Connection, cid: int) -> None:
        """來源寫的截止日不一致時，採用至少兩個來源都有的日期；有好幾個就取最晚的，因為常見原因是延長報名。

        各校先收件再送主辦單位，所以比各校都晚的那個是主辦單位的；沒有的話，用最早、還沒過的一校。
        """
        seen: dict[str, list[str]] = {}
        # 去年的轉貼不能蓋過今年的官網，所以只比較和最晚日期相近的。
        for r in c.execute("SELECT deadline, deadline_quote FROM links WHERE contest_id=? AND deadline IS NOT NULL", (cid,)):
            seen.setdefault(r["deadline"], []).append(r["deadline_quote"])
        if seen:
            floor = (date.fromisoformat(max(seen)) - timedelta(days=NEXT_EDITION)).isoformat()
            seen = {d: q for d, q in seen.items() if d >= floor}
        if len(seen) == 1 and len(*seen.values()) == 1 and any(_UNCONFIRMED.search(r["text"]) for r in c.execute(
                "SELECT p.text FROM links l JOIN pages p ON p.url=l.url WHERE l.contest_id=? AND l.deadline IS NULL", (cid,))):
            # 只有一個來源寫日期，別的來源卻說還沒公布：不當成確定的截止日，畫面會列出那個日期供查證。
            c.execute("UPDATE contests SET deadline=NULL, deadline_quote='' WHERE id=?", (cid,))
            return
        shared = [d for d, quotes in seen.items() if len(quotes) >= 2]
        # 入選後才要交的影片、報告也寫「繳交期限」；有報名或收件截止日時以那個為準。
        shared = [d for d in shared if any(_SIGNUP.search(q) for q in seen[d])] or shared
        if len(seen) > 1 and shared:
            c.execute("UPDATE contests SET deadline=?, deadline_quote=? WHERE id=?", (max(shared), seen[max(shared)][0], cid))
        elif len(seen) > 1 and (own := sorted(d for d, quotes in seen.items() if OWN_DEADLINE.search(quotes[0]))):
            host = sorted(d for d in seen if d > own[-1])
            now = c.execute("SELECT deadline FROM contests WHERE id=?", (cid,)).fetchone()["deadline"]
            due = now if now in host else next((d for d in host or own if d >= date.today().isoformat()), (host or own)[-1])
            c.execute("UPDATE contests SET deadline=?, deadline_quote=? WHERE id=?", (due, seen[due][0], cid))

    @staticmethod
    def _absorb(c: sqlite3.Connection, cid: int) -> int:
        """改名後若與另一筆是同一場競賽，把這筆併過去，回傳留下的 id。"""
        me = c.execute("SELECT * FROM contests WHERE id=?", (cid,)).fetchone()
        other = next((r for r in c.execute(f"SELECT * FROM contests WHERE id<>? ORDER BY {_NEWEST}", (cid,)) if same_event(me, r)), None)
        if other is None:
            return cid
        keep = other["id"]
        c.execute("UPDATE links SET contest_id=? WHERE contest_id=?", (keep, cid))
        c.execute("INSERT INTO run_items SELECT run_id, ?, score FROM run_items WHERE contest_id=?"
                  " ON CONFLICT DO UPDATE SET score=max(score,excluded.score)", (keep, cid))
        blanks = [k for k in ("year", "organizer", "summary", "event_start", "event_end", "location", "mode",
                              "eligibility", "prize") if me[k] and not other[k]]
        if me["deadline"] and not other["deadline"]:
            blanks += ["deadline", "deadline_quote"]
        if me["recur"] > other["recur"]:
            blanks += ["recur", "recur_note"]
        if _name_rank(me) > _name_rank(other):  # 貼文與規則頁的標題常不完整
            blanks += ["name", "norm", "url"]
        # 收藏過的不因為併入一筆隱藏的而消失。
        hide = min if me["starred"] or other["starred"] else max
        sets = "".join(f"{k}=?," for k in blanks)  # 欄名來自上方固定清單
        c.execute(f"UPDATE contests SET {sets} starred=max(starred,?), hidden=? WHERE id=?",
                  (*[me[k] for k in blanks], me["starred"], hide(me["hidden"], other["hidden"]), keep))
        c.execute("DELETE FROM contests WHERE id=?", (cid,))
        Database._agree(c, keep)
        if mine := json.loads(me["rounds"]):
            Database._set_rounds(c, keep, [(date.fromisoformat(d), label) for d, label in mine])
        else:
            Database._next_round(c, keep)
        return keep

    @staticmethod
    def _redate(c: sqlite3.Connection) -> None:
        """日期規則改過後，用存下來的網頁重讀截止日、活動日與梯次；寫明已截止又沒有日期的移除。AI 從原文找到、規則讀不到的，以及平台給的照舊。"""
        from .pipeline import opening_day, page_title, read_deadline, read_event, read_rounds
        seen: dict[int, list[sqlite3.Row]] = {}
        for r in c.execute("SELECT c.id, c.name, c.ai, c.event_start, c.rounds, l.source, l.url, l.title, p.title AS page, p.text FROM contests c"
                           " JOIN links l ON l.contest_id=c.id LEFT JOIN pages p ON p.url=l.url WHERE c.event_start IS NOT NULL OR c.rounds<>'[]' ORDER BY l.url<>c.url"):
            seen.setdefault(r["id"], []).append(r)
        for cid, pages in seen.items():
            if not all(r["text"] for r in pages):  # 有一頁沒存下來，日期可能就是從那裡來的
                continue
            ruled = not pages[0]["ai"] and all(r["source"] in ("web", "societies") for r in pages)
            held, rounds = [], []
            for r in pages:
                title = page_title(r["page"], r["title"])
                if when := read_event(r["name"], title, r["text"], read_deadline(title, r["text"], r["url"]).maybe):
                    held.append(tuple(d.isoformat() for d in when))
                elif day := opening_day(r["text"], r["url"]):
                    held.append((day.isoformat(),) * 2)
                if found := read_rounds(r["name"], title, r["text"], r["url"]):
                    rounds.append(json.dumps([[d.isoformat(), label] for d, label in found], ensure_ascii=False))
            if ruled and held and r["event_start"] and r["event_start"] not in (start for start, _ in held):
                c.execute("UPDATE contests SET event_start=?, event_end=? WHERE id=?", (*held[0], cid))
            if r["rounds"] != "[]" and r["rounds"] not in rounds:
                c.execute("UPDATE contests SET rounds=? WHERE id=?", (rounds[0] if rounds else "[]", cid))
                Database._next_round(c, cid)
        for r in c.execute("SELECT c.id, c.name, l.title, p.title AS page, p.text FROM contests c JOIN links l ON l.contest_id=c.id JOIN pages p ON p.url=l.url"
                           " WHERE COALESCE(c.deadline,c.event_start,c.event_end) IS NULL AND l.source IN ('web','societies') ORDER BY l.url<>c.url").fetchall():
            if when := read_event(r["name"], page_title(r["page"], r["title"]), r["text"]):
                c.execute("UPDATE contests SET event_start=?, event_end=? WHERE id=? AND event_start IS NULL", (*(d.isoformat() for d in when), r["id"]))
        grouped: set[int] = set()
        for r in c.execute("SELECT l.url, l.title, l.deadline, l.deadline_quote AS quote, l.contest_id AS id, c.name, p.title AS page, p.text, c.deadline AS due, COALESCE(c.event_end,c.event_start,'9') AS held, c.recur, c.norm, c.starred, c.hidden,"
                           " (SELECT count(*) FROM links x WHERE x.contest_id=c.id) AS n FROM links l JOIN pages p ON p.url=l.url JOIN contests c ON c.id=l.contest_id"
                           " WHERE l.source IN ('web','societies') AND c.rounds='[]'").fetchall():
            if r["id"] in grouped:
                continue
            title = page_title(r["page"], r["title"])
            if r["due"] and r["due"] < date.today().isoformat() and (found := read_rounds(r["name"], title, r["text"], r["url"])):  # 這一組截止了，別組還能報名
                Database._set_rounds(c, r["id"], found)
                grouped.add(r["id"])
                continue
            got = read_deadline(title, r["text"], r["url"])
            if got.closed:
                if not r["due"] and r["held"] >= date.today().isoformat() and r["n"] == 1 and not r["starred"] and not r["hidden"]:
                    if r["held"] == "9" and r["recur"] == 2 and not topic_only(r["norm"]):  # 每年辦的留著等下一屆，標成已結束
                        c.execute("UPDATE contests SET event_end=? WHERE id=?", ((date.today() - timedelta(days=1)).isoformat(), r["id"]))
                    else:
                        c.execute("DELETE FROM contests WHERE id=?", (r["id"],))
                continue
            new = got.due.isoformat() if got.due else None
            if new and new == r["deadline"] and got.quote != r["quote"] and OWN_DEADLINE.search(got.quote) and not OWN_DEADLINE.search(r["quote"]):
                c.execute("UPDATE links SET deadline_quote=? WHERE url=?", (got.quote, r["url"]))
                c.execute("UPDATE contests SET deadline_quote=? WHERE id=? AND deadline=? AND deadline_quote=?", (got.quote, r["id"], new, r["quote"]))
                Database._agree(c, r["id"])
                continue
            if new == r["deadline"] or r["deadline"] and not cut_by_rules(r["deadline"], r["quote"], r["text"]) and verify_quote(r["deadline"], r["quote"], r["text"]):
                continue
            c.execute("UPDATE links SET deadline=?, deadline_quote=? WHERE url=?", (new, got.quote if new else "", r["url"]))
            if r["due"] == r["deadline"]:  # 清單上的日期就是從這一頁來的
                due = c.execute("SELECT l.deadline, l.deadline_quote FROM links l JOIN contests c ON c.id=l.contest_id WHERE l.contest_id=? AND l.deadline IS NOT NULL"
                                " ORDER BY l.url=c.url DESC LIMIT 1", (r["id"],)).fetchone()
                c.execute("UPDATE contests SET deadline=?, deadline_quote=? WHERE id=?", (*(due or (None, got.quote)), r["id"]))
            Database._agree(c, r["id"])

        for r in c.execute("SELECT c.id, c.name, l.title, p.title AS page, p.text FROM contests c JOIN links l ON l.contest_id=c.id JOIN pages p ON p.url=l.url WHERE c.recur<2").fetchall():
            level, note = max(recurrence(name, r["text"]) for name in {r["name"], clean_name(r["title"] or ""), clean_name(r["page"] or "")})
            c.execute("UPDATE contests SET recur=?, recur_note=? WHERE id=? AND recur<?", (level, note, r["id"], level))

    @staticmethod
    def _recheck(c: sqlite3.Connection) -> None:
        """分類規則改過後，用存下來的網頁重新判斷領域，已不相關的移除。收藏、隱藏，以及使用者指名找來的（沒有領域）不動。"""
        from .lists import is_index, not_one
        from .pipeline import _VAGUE, decided, only_news, tidy
        from .sources.societies import owner
        fields = ("organizer", "summary", "prize", "eligibility", "location")
        for r in c.execute(f"SELECT id,{','.join(fields)} FROM contests").fetchall():  # 舊版沒有清掉的標籤與填充字
            if (new := [re.sub(r"\s+", " ", tidy(r[k], 2000)) for k in fields]) != [re.sub(r"\s+", " ", r[k]) for k in fields]:
                c.execute(f"UPDATE contests SET {','.join(f'{k}=?' for k in fields)} WHERE id=?", (*new, r["id"]))
        for r in c.execute("SELECT id,name,organizer,domains,summary,recur,COALESCE(deadline,event_start) AS day FROM contests WHERE starred=0 AND hidden=0 AND domains<>'[]'").fetchall():
            old = json.loads(r["domains"])
            # 要執行程式才有內容的網站，讀到的標題只是網站名稱；這種頁面的資料來自搜尋摘要，用當時的標題判斷
            links = c.execute("SELECT l.source, l.url, CASE WHEN p.text<>'' THEN COALESCE(p.title,l.title) ELSE l.title END AS title, p.text"
                              " FROM links l LEFT JOIN pages p ON p.url=l.url WHERE l.contest_id=?", (r["id"],)).fetchall()
            name = r["name"]
            if vague := bool(_VAGUE.match(name)):  # 「競賽官網」是連結上的字，看頁面標題才知道是什麼
                name = next((t for x in links if (t := clean_name(x["title"] or "")) and not _VAGUE.match(t)), name)
            if is_index(name) or vague and links and not r["day"] and all(only_news(x["text"] or "") for x in links):
                c.execute("DELETE FROM contests WHERE id=?", (r["id"],))
                continue
            over = [decided(f"{r['name']} {x['title']}", x["text"] or "", x["url"]) for x in links] if not r["day"] and all(x["source"] in ("web", "societies") for x in links) else []
            if over and all(d or is_news(x["title"]) for x, d in zip(links, over)):  # 只有賽後新聞，或得獎者早就公布了：每年辦的標成已結束，其餘移除
                ended = r["recur"] and next((d for x, out in zip(links, over) if (d := out or reported(x["text"] or "", x["url"]))), None)
                if ended:
                    c.execute("UPDATE contests SET event_end=? WHERE id=?", (ended.isoformat(), r["id"]))
                else:
                    c.execute("DELETE FROM contests WHERE id=?", (r["id"],))
                    continue
            if any(x["source"] in TOPICAL for x in links):  # 平台本身就只收這個領域
                continue
            if is_camp(r["name"], links[0]["text"] or "" if links else "") or links and all(
                    ends_as_camp(x["title"] or "") or off_field(r["name"], x["text"] or r["summary"] or "", old) or not_one(x["title"] or r["name"], r["name"], x["text"] or "", x["url"], bool(r["day"])) for x in links):
                new = []
            elif links and all(x["source"] in _SOCIAL for x in links):  # 舊的貼文摘要混有別篇的內容
                own = own_post(r["summary"] or "")
                hit = [k for k, p in _PATTERNS.items() if k != "corporate" and p.search(f"{r['name']}\n{own}")]
                new = [d for d in old if d in hit or d == "corporate"] or hit[:3] or (old if own == r["summary"] else [])  # 摘要太短看不出來，不等於不相關
                c.execute("UPDATE contests SET summary=? WHERE id=?", (own, r["id"]))
            elif links and all(x["text"] for x in links):
                field = {x["url"]: home.field for x in links if (home := owner(x["url"]))}
                about = lambda name, x: classify(name, x["text"], field.get(x["url"], ()), r["organizer"], x["source"] == "bhuntr")  # noqa: E731
                new = [d for x in links for d in about(name, x)]
                if not {*old} <= {*new}:  # 收錄時看的是頁面標題，後來名稱可能改短了
                    new += [d for x in links for d in about(clean_name(x["title"] or ""), x)]
            elif old == ["corporate"]:  # 沒有存內文，至少能從名稱與主辦單位判斷
                new = classify(r["name"], organizer=r["organizer"])
            else:
                continue
            if not new:
                c.execute("DELETE FROM contests WHERE id=?", (r["id"],))
            elif (kept := [d for d in old if d in new] or list(dict.fromkeys(new))[:4]) != old:
                c.execute("UPDATE contests SET domains=? WHERE id=?", (json.dumps(kept), r["id"]))

    @staticmethod
    def _remerge(c: sqlite3.Connection) -> None:
        """清掉以前誤收的新聞與徵才，再把全部兩兩比對。合併後補上日期或主辦，可能又和別筆相同，所以比到沒有變動為止。"""
        junk = [(r["id"],) for r in c.execute("SELECT id, name FROM contests WHERE starred=0 AND COALESCE(deadline,event_end,event_start) IS NULL") if is_news(r["name"])]
        c.executemany("DELETE FROM contests WHERE id=?", junk)
        while Database._join_pairs(c):
            pass

    @staticmethod
    def _join_pairs(c: sqlite3.Connection) -> int:
        """全部比對一輪，回傳併掉幾筆。細比很慢，先用共同的字組、縮寫、日期或網站挑出可能相同的。"""
        joined = 0
        seen: dict[str, list[int]] = {}   # 字組 → 前面有哪幾筆含有它
        rows: list[tuple[sqlite3.Row, int]] = []
        # 沒寫年份的最後比，才不會先被往屆併走
        for r in sorted(c.execute("SELECT * FROM contests ORDER BY id").fetchall(), key=lambda r: not (r["year"] or _EDITION.search(r["norm"]))):
            grams = {r["norm"][i:i + 3] for i in range(max(1, len(r["norm"]) - 2))}
            host, page = _page_key(r["url"])
            words = {"\0" + w.lower() for w in _CAMEL.findall(r["name"])} | {"\1" + page} | ({"\1" + host} if not _SHARED.search(host) else set())
            words |= {f"\2{r[k]}" for k in ("deadline", "event_start") if r[k]} | {"\3" + s for s in _shorts(r["name"])}
            words |= {"\3" + t[i:i + n] for t, _ in _initials(r["name"]) for n in range(3, 7) for i in range(len(t) - n + 1)}
            shared = Counter(i for g in grams for i in seen.get(g, ()))
            alike = {i for i, n in shared.items() if n >= 0.4 * min(len(grams), rows[i][1])} | {i for w in words for i in seen.get(w, ())}
            if any(same_event(r, rows[i][0]) for i in sorted(alike)):
                joined += Database._absorb(c, r["id"]) != r["id"]
            for g in grams | words:
                seen.setdefault(g, []).append(len(rows))
            rows.append((r, len(grams)))
        return joined

    def known(self, url: str) -> bool:
        with self._lock:
            return self._c.execute("SELECT 1 FROM links WHERE url=?", (canonical(url),)).fetchone() is not None

    @staticmethod
    def edition_of(name: str) -> tuple[str, int | None]:
        """(同系列共用的名稱, 年份)；名稱太籠統時第一項是空字串。"""
        name = clean_name(name)
        return series_key(norm_name(name)), latest_year(name)

    def undated(self, lapsed: list[tuple[Contest, int]]) -> list[tuple[Contest, int]]:
        """已截止的競賽中，清單裡同一屆還是「截止日未確認」的。頒獎新聞常沒寫截止日，補上才不會讓人以為還能報名。"""
        with self._lock:
            rows = [dict(r) for r in self._c.execute("SELECT name,norm,year,deadline,organizer FROM contests WHERE deadline IS NULL AND year IS NOT NULL")]
            pages = {canonical(r["url"]) for r in self._c.execute("SELECT url FROM contests WHERE COALESCE(deadline,event_end,event_start) IS NULL")}
        out = []
        for c, rank in lapsed:
            if c.deadline and canonical(c.url) in pages:  # 不確定是哪一年時先列著的那一頁，現在知道已經過了
                out.append((c, rank))
                continue
            name = clean_name(c.name)
            me = {"name": name, "norm": norm_name(name) or name.lower(), "year": latest_year(name), "deadline": None, "organizer": c.organizer}
            if c.deadline and me["year"] and any(r["year"] == me["year"] and same_event(me, r) for r in rows):
                out.append((c, rank))
        return out

    def siblings(self, lapsed: list[tuple[Contest, int]]) -> list[tuple[Contest, int]]:
        """已截止的競賽中，另外還找得到前一屆或下一屆的。"""
        iso = lambda d: d.isoformat() if d else None  # noqa: E731
        groups: dict[str, list[dict]] = {}
        for i, (x, _) in enumerate(lapsed):
            name = clean_name(x.name)
            norm = norm_name(name) or name.lower()
            if key := series_key(norm):
                groups.setdefault(key, []).append({"i": i, "name": name, "norm": norm, "year": latest_year(name), "deadline": iso(x.deadline), "organizer": x.organizer})
        with self._lock:
            for r in self._c.execute("SELECT name,norm,year,deadline,organizer FROM contests"):
                if (key := series_key(r["norm"])) in groups:
                    groups[key].append({"i": -1, **dict(r)})
        keep = {a["i"] for rows in groups.values() for a in rows for b in rows if a is not b and (succeeds(a, b) or succeeds(b, a))}
        return [lapsed[i] for i in sorted(keep - {-1})]

    def drop_link(self, url: str, dated: bool = True, unrelated: bool = False) -> None:
        """判定不是競賽時移除該連結；沒有其他來源且未收藏就整筆刪除。

        dated=False 時，已知日期的競賽不動。unrelated 代表是競賽但與領域無關；使用者指名找來的本來就沒有領域，留著。
        """
        u = canonical(url)
        with self._tx() as c:
            r = c.execute("SELECT l.contest_id, COALESCE(c.deadline,c.event_end,c.event_start) AS day, c.domains FROM links l JOIN contests c ON c.id=l.contest_id WHERE l.url=?", (u,)).fetchone()
            if not r or r["day"] and not dated or unrelated and r["domains"] == "[]":
                return
            cid = r["contest_id"]
            others = c.execute("SELECT url FROM links WHERE contest_id=? AND url<>?", (cid, u)).fetchone()
            if others:
                c.execute("DELETE FROM links WHERE url=?", (u,))
                c.execute("UPDATE contests SET url=? WHERE id=? AND url=?", (others["url"], cid, u))
            else:
                c.execute("DELETE FROM contests WHERE id=? AND starred=0", (cid,))

    def flag(self, cid: int, starred: bool | None, hidden: bool | None) -> bool:
        sets = [(k, int(v)) for k, v in (("starred", starred), ("hidden", hidden)) if v is not None]
        with self._tx() as c:
            if not sets:
                return c.execute("SELECT 1 FROM contests WHERE id=?", (cid,)).fetchone() is not None
            sql = ",".join(f"{k}=?" for k, _ in sets)  # 欄名來自上方固定清單
            return c.execute(f"UPDATE contests SET {sql} WHERE id=?", (*[v for _, v in sets], cid)).rowcount > 0

    def query(self, *, run: int | None = None, domains: list[str] | None = None, source: str = "", region: str = "",
              status: str = "open", starred: bool = False, hidden: bool = False, q: str = "", sort: str = "deadline",
              cid: int | None = None, limit: int = 1000) -> list[dict]:
        today = date.today()
        with self._lock:
            stale = self._c.execute("SELECT 1 FROM contests WHERE rounds<>'[]' AND deadline<? LIMIT 1", (today.isoformat(),)).fetchone()
        if stale:  # 前一組截止後，換成下一組的日期
            with self._tx() as c:
                self._next_round(c)
        where, args = [], []
        join = ""
        if run is not None:
            join = "JOIN run_items i ON i.contest_id=c.id AND i.run_id=?"
            args.append(run)
        if cid is not None:
            where.append("c.id=?")
            args.append(cid)
        else:
            where.append("c.hidden=?")
            args.append(int(hidden))
            over = f"{_LAST_DAY}<?"
            t = today.isoformat()
            if status == "open":
                where.append(f"NOT COALESCE({over},0)")  # 日期不明、但已有更新一屆的，由下方 replaced 過濾
                args.append(t)
            elif status == "closed":
                where.append(over)
                args.append(t)
            elif status == "soon":
                where.append("c.deadline BETWEEN ? AND ?")
                args += [t, (today + timedelta(days=14)).isoformat()]
        if domains:
            where.append("(" + " OR ".join("c.domains LIKE ?" for _ in domains) + ")")
            args += [f'%"{d}"%' for d in domains]
        if source:
            where.append("EXISTS(SELECT 1 FROM links l WHERE l.contest_id=c.id AND l.source=?)")
            args.append(source)
        if region:
            where.append("c.region=?")
            args.append(region)
        if starred:
            where.append("c.starred=1")
        for word in q.split():
            where.append("(c.name||' '||c.organizer||' '||c.summary||' '||c.location) LIKE ? ESCAPE '\\'")
            args.append("%" + re.sub(r"([\\%_])", r"\\\1", word) + "%")
        if cid is None and status == "next":
            where.append(f"c.recur>0 AND COALESCE({over},0)")
            args.append(t)
        due = "c.deadline IS NULL, c.deadline, c.event_start IS NULL, c.event_start, c.id"
        order = {"deadline": due, "new": "c.first_seen DESC, c.id DESC",
                 "match": f"i.score DESC, {due}" if run is not None else due}.get(sort, due)
        sql = f"SELECT c.*, {_LAST_DAY} AS last_day{', i.score' if run is not None else ''} FROM contests c {join} WHERE {' AND '.join(where)} ORDER BY {order} LIMIT ?"
        with self._lock:
            rows = [dict(r) for r in self._c.execute(sql, (*args, limit))]
            links: dict[int, list[dict]] = {}
            for r in self._c.execute("SELECT contest_id, url, source, title, deadline FROM links"):
                links.setdefault(r["contest_id"], []).append({k: r[k] for k in ("url", "source", "title", "deadline")})
            series: dict[str, list[sqlite3.Row]] = {}
            for r in self._c.execute("SELECT name, norm, year, deadline, organizer FROM contests"):
                if key := series_key(r["norm"]):
                    series.setdefault(key, []).append(r)
            later = lambda r: any(succeeds(x, r) for x in series.get(series_key(r["norm"]), ()))  # noqa: E731
            if status == "next" and cid is None:  # 已經找到更新的一屆就不必再等
                rows = [r for r in rows if not later(r)]
            for r in rows:  # 日期不明，但已找到更新的一屆，就不是還能報名的
                r["replaced"] = not r["deadline"] and later(r)
            if status == "open" and cid is None:
                rows = [r for r in rows if not r["replaced"]]
        for r in rows:
            r["domains"] = json.loads(r["domains"])
            r["rounds"] = json.loads(r["rounds"])
            r["links"] = links.get(r["id"], [])
            r["days_left"] = (date.fromisoformat(r["deadline"]) - today).days if r["deadline"] else None
            r["own_date"] = bool(r["deadline"] and OWN_DEADLINE.search(r["deadline_quote"]))
            last = r.pop("last_day")
            r["over"] = not r["deadline"] and bool(last) and last < today.isoformat()
            for k in ("starred", "hidden", "ai"):
                r[k] = bool(r[k])
            r.pop("norm")
        return rows
