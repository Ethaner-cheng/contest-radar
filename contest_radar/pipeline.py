"""一次搜尋的完整流程。"""
from __future__ import annotations

import hashlib
import logging
import re
import threading
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field, replace
from typing import NamedTuple
from datetime import date, datetime, timedelta
from urllib.parse import urlsplit

from . import ai
from .config import Settings
from .dates import (Deadline, before_event, deadline_hint, edition, find_deadline, find_event, find_rounds, last_day, latest_year, long_past, normalize, opening_day,
                    published, reported, results_out, says_closed, says_paused, school_year, undate, verify_quote, entry_closed, editions, find_dates)
from .dates import FOOTER as _FOOTER
from .db import KEEP_CLOSED, KEEP_RECURRING, TOPICAL, Database, as_contest_name, clean_name, confirms_name, maybe_name, name_matches, name_stem, norm_name, topic_only
from .domains import BY_KEY, RELATED, classify, default_queries, ends_as_camp, has_contest_word, host_request, is_camp, is_corporate, is_fair, is_news, is_org_home, is_supplied, looks_like_contest, looks_like_open_call, mentions_host, off_field, plain, recent_queries, wants_corporate
from .lists import contest_links, is_index, is_list, is_listing, link_name, list_links, name_on_list, names_contest, names_one, with_org
from .models import Contest, Plan, RawItem
from .net import FetchError, Fetcher, Link, canonical, untag
from .series import AGAIN, ANNUAL, recurrence
from .sources import BY_KEY as SOURCE_BY_KEY
from .sources.platforms import BHUNTR_MAX
from .sources.societies import is_ours, owner
from .sources.web import SOCIAL_DOMAINS, probe

log = logging.getLogger("contest_radar")
LOOK_BACK = 8   # 每次搜尋最多替幾場已截止的競賽查前一屆
LOOK_AGAIN = 60   # 查過沒有前一屆的，幾天內不再查，名額留給還沒查過的
FOLLOW = 40   # 使用者的搜尋最多順著列表頁多讀幾頁
FOLLOW_DAILY = 120
PER_LIST = 15   # 每個列表頁最多跟幾個連結
LISTS_A_DAY = 20   # 每日更新回去看幾個以前找到的列表頁
KEEP_LISTS = 300
STALE_NOTICE = 180   # 公告幾天之後，沒寫截止日的就當作早已結束
SOON_DUE = 120       # 沒寫年份的截止日，再過幾天內會遇到的，才可能是這一次的
YIELD_WAIT = 60   # 使用者的搜尋最多等每日更新收尾幾秒
_CJK = re.compile(r"[\u4e00-\u9fff]")


@dataclass
class Request:
    text: str = ""
    domains: list[str] = field(default_factory=list)
    sources: list[str] = field(default_factory=list)
    region: str = "all"
    use_ai: bool = True
    focus: list[str] = field(default_factory=list)   # 搜尋全部領域時，另外深入查的領域


@dataclass
class Progress:
    """供介面輪詢的進度。只有 pipeline 執行緒寫入，讀取端拿快照。"""
    run_id: int
    phase: str = "planning"   # planning / searching / reading / analyzing / done / failed / stopped
    message: str = "正在規劃搜尋"
    engine: str = ""
    name: str = ""            # 指名搜尋時的競賽名稱
    queries: list[str] = field(default_factory=list)
    sources: dict[str, dict] = field(default_factory=dict)
    done: int = 0
    total: int = 0
    saved: int = 0
    warnings: list[str] = field(default_factory=list)
    daily: bool = False       # 每日自動更新，不是使用者按的
    yielded: bool = False     # 每日更新讓路給使用者的搜尋，稍後要再做
    stop: threading.Event = field(default_factory=threading.Event, repr=False)

    def snapshot(self) -> dict:
        return {k: (dict(v) if isinstance(v, dict) else list(v) if isinstance(v, list) else v)
                for k, v in vars(self).items() if k != "stop"} | {"finished": self.phase in ("done", "failed", "stopped")}


def season(today: date) -> int:
    """第四季起多半在找隔年的競賽。"""
    return today.year + (1 if today.month >= 10 else 0)


_FILLER = re.compile(r"(?:19|20)\d{2}\s*年?|競賽|比賽|黑客松|駭客松|報名|資訊|推薦|論文獎?|最新|所?(?:舉辦|主辦|創辦|開設)的?|大學生|高中生|學生|\b(?:hackathons?|competitions?|contests?|students?|papers?|research)\b", re.I)


def topic(word: str) -> str:
    """小模型常把關鍵字寫成整句，只留主題詞；仍太長就不用。"""
    w = re.sub(r"\s+", " ", _FILLER.sub("", word)).strip()
    return w if 1 < len(w) <= (8 if _CJK.search(w) else 24) else ""


def host_queries(names: tuple[str, ...], hack: bool, today: date, year: int) -> list[tuple[str, str]]:
    """依主辦單位找：同一單位會辦競賽、挑戰賽、黑客松、論文徵選，只查「競賽」會漏掉其他的。"""
    name = names[0]
    years = dict.fromkeys((today.year, year))
    if hack:
        kinds_zh, kinds_en = ("黑客松",), ("hackathon",)
    else:
        kinds_zh, kinds_en = ("競賽", "挑戰賽", "黑客松", "論文競賽 徵件"), ("competition", "challenge", "hackathon")
    out = [("zh", f"{name} {k} {y}") for k in kinds_zh for y in years]
    out += [("zh", f"{name} {kinds_zh[0]} 報名 截止")] + [("zh", f"{n} {kinds_zh[0]}") for n in names[1:2]]
    if name.isascii():  # 英文名稱的單位多半是國外單位，中英文都查
        out = [("en", f"{name} {k} {y}") for k in kinds_en for y in years] + out[:4 if hack else 6]
    return list(dict.fromkeys(out))


def build_plan(req: Request, engine: ai.Engine | None, today: date, warn, ask=None) -> Plan:
    """ask(查詢, 語言) 回傳搜尋結果標題；有給才能確認「RunSpace」這種看不出是競賽名稱的輸入。"""
    text = req.text.strip()[:300]
    year = season(today)
    domains = [d for d in req.domains if d in BY_KEY]
    region = req.region
    queries: list[tuple[str, str]] = []
    keywords: list[str] = []
    host, hack = host_request(text)
    if host:
        return Plan(text, [], host_queries(host, hack, today, year), [host[0]], region, year, host=host, hack=hack)
    name, stem = as_contest_name(text), ""
    if not name and ask and not req.domains and maybe_name(text):
        titles = ask(text, "zh")
        if not confirms_name(text, titles) and not has_contest_word(text):  # 「RunSpace」同時是程式用語，加上「競賽」再確認一次
            titles += ask(f"{text} 競賽", "zh")
        if confirms_name(text, titles):
            name, stem = text, name_stem(text)
    if name:  # 指名找某一場：照原文搜尋，不讓模型改寫或猜主題
        # 英文名稱的可能是國內也可能是國外競賽，中英文各查一半。
        langs = ("zh",) * 4 if _CJK.search(name) else ("zh", "en", "zh", "zh" if stem else "en")
        asks = (name, f"{name} {today.year}", f"{name} {year}", f"{name} 報名 截止" if stem or _CJK.search(name) else f"{name} registration deadline")
        return Plan(text, [], list(dict.fromkeys(zip(langs, asks))), [name], region, year, name=name, stem=stem)
    if text:
        if engine:
            try:
                p = ai.plan_query(engine, text, today.isoformat())
                domains = domains or list(dict.fromkeys(p.domains))[:5]
                keywords = list(dict.fromkeys(k for k in map(topic, p.keywords) if k))[:4]
                for lang, qs in (("zh", p.queries_zh), ("en", p.queries_en)):
                    for q in qs[:3]:
                        # 年份以程式為準；使用者自己寫了年份才照用。
                        q = q if re.search(r"20\d\d", text) else re.sub(r"20\d\d\s*年?", "", q)
                        q = re.sub(r"\s+", " ", q).strip()[:80]
                        if q:
                            queries.append((lang, q if re.search(r"20\d\d", q) else f"{q} {year}"))
            except ai.AIError as e:
                warn(f"AI 無法解讀需求，改用原句搜尋：{e}")
        if not queries:
            zh = bool(_CJK.search(text))
            queries.append(("zh" if zh else "en", f"{text} {year}"))
        if not domains:
            domains = classify(text, text)
        if not keywords:
            keywords = [k for k in (topic(w) for w in re.split(r"[\s,，、。；;]+", text)) if k][:4]
        if not req.domains and wants_corporate(text) and "corporate" not in domains:
            domains.append("corporate")
    # 「無人機黑客松」要的是無人機，不是所有黑客松；使用者自己點選領域時則照選。
    if not req.domains and len(domains) > 1:
        domains = [d for d in domains if d != "hackathon"]
    if not domains and not text:
        domains = list(BY_KEY)
    if text and len(text) <= 30 and not re.search(r"20\d\d", text):  # 短句直接照原文查，模型改寫可能偏題
        lang = "zh" if _CJK.search(text) else "en"
        queries += [q for q in dict.fromkeys([(lang, f"{text} {year}"), (lang, f"{text} {today.year}")]) if q not in queries]
    related = [r for d in domains for r in RELATED.get(d, ()) if r not in domains]
    queries += [q for q in default_queries(domains, year) + default_queries(related, year) if q not in queries]
    if today.year != year:
        queries += recent_queries(domains, today.year) + recent_queries(related, today.year)
    queries = list(dict.fromkeys(queries))
    if region == "tw":
        queries = [q for q in queries if q[0] == "zh"]
    elif region == "intl":
        queries = [q for q in queries if q[0] == "en"] or queries
    # 中英文交錯，避免查詢數上限把其中一種語言切掉。
    zh_q, en_q = [q for q in queries if q[0] == "zh"], [q for q in queries if q[0] == "en"]
    mixed = [q for i in range(max(len(zh_q), len(en_q))) for q in (*zh_q[i:i + 1], *en_q[i:i + 1])]
    deep = default_queries(req.focus, year) + (recent_queries(req.focus, today.year) if today.year != year else [])
    deep = [q for q in dict.fromkeys(deep) if q not in mixed]
    # 社群與活動平台只能逐一領域查。領域太多時每天輪流換一批，不然永遠只查到排在最前面的幾個。
    turn = today.toordinal() * SOCIAL_DOMAINS % len(domains) if len(domains) > SOCIAL_DOMAINS else 0
    social = req.focus or (domains[turn:] + domains[:turn])[:SOCIAL_DOMAINS]
    return Plan(text, domains, mixed + deep, keywords, region, year, related, social=social, extra=len(deep))


def shares_words(text: str, name: str) -> bool:
    """需求去掉「競賽」「大學生」等字後，是否有詞出現在競賽名稱裡。"""
    left, low = _FILLER.sub(" ", text).lower(), name.lower()
    words = re.findall(r"[a-z0-9]{3,}", left) + [w[i:i + 2] for w in re.findall(r"[\u4e00-\u9fff]{2,}", left) for i in range(len(w) - 1)]
    return any(w in low for w in words)


def from_host(plan: Plan, c: Contest, text: str) -> bool:
    """依主辦單位找時，名稱、主辦欄或內文前段要提到該單位；只要黑客松時還要是黑客松。"""
    if not (has_contest_word(c.name) or re.search(r"獎|盃", c.name)):
        return False
    if not mentions_host(plan.host, f"{c.name}\n{c.organizer}\n{text[:2500]}"):
        return False
    return not plan.hack or "hackathon" in c.domains or bool(re.search(r"黑客松|駭客松|hackathon", f"{c.name} {text[:2500]}", re.I))


def score(plan: Plan, title: str, text: str, domains: list[str]) -> int:
    t, b = title.lower(), text[:4000].lower()
    s = sum(4 for d in domains[:3] if d in plan.domains)
    if plan.host and mentions_host(plan.host, title):
        s += 10
    for k in plan.keywords:
        k = k.lower()
        s += 6 if k in t else 2 if k in b else 0
    return s


def balanced(rows: list, region) -> list:
    """國內與國外輪流取，名額有限時才不會只剩其中一邊。"""
    tw, intl = [r for r in rows if region(r) == "tw"], [r for r in rows if region(r) != "tw"]
    return [r for i in range(max(len(tw), len(intl))) for r in (*tw[i:i + 1], *intl[i:i + 1])]


_TAIWAN = re.compile(r"taiwan|taipei|台灣|臺灣|台湾", re.I)
# 看得懂中文不代表在台灣：簡體字、日文、港澳與中國的網域或地名都算國際。
_SIMPLIFIED = re.compile(r"[赛报时间线产车动电开发业创汉广东华团队设计奖项欢参庆国学与个们为这进选级网协区际软实验环节术类优数]")
_KANA = re.compile(r"[ぁ-んァ-ヶ]")
_ABROAD = re.compile(r"香港|澳門|粵港澳|大灣區|中國大陸")
_ABROAD_HOST = re.compile(r"^https?://[^/]*\.(?:cn|hk|mo|jp|sg|my|kr)(?::\d+)?(?:/|$)", re.I)


def region_of(item: RawItem, text: str) -> str:
    if item.source == "bhuntr" or ".tw/" in item.url or item.url.rstrip("/").endswith(".tw") or _TAIWAN.search(f"{item.title} {item.location}"):
        return "tw"
    if not _CJK.search(item.title + text[:300]):
        return "intl"
    place = item.structured and item.location and "online" not in item.location.lower()  # 平台寫明地點，而且不在台灣
    abroad = (place or _ABROAD_HOST.search(item.url) or _ABROAD.search(item.title) or _SIMPLIFIED.search(item.title)
              or len(_SIMPLIFIED.findall(text[:300])) >= 5 or len(_KANA.findall(item.title + text[:300])) >= 5)
    return "intl" if abroad else "tw"


_VAGUE = re.compile(r"^\s*(?:公告|最新消息|最新公告|活動訊息|競賽訊息|競賽資訊|比賽資訊|訊息公告|校外競賽|首頁|home\s*$|competitions?\s*$|robotics competition\s*$|news\b|announcements?\b|學生專區|.{0,10}(?:競賽資訊|競賽訊息|公告事項)\s*(?:[(（|｜-]|$)|\S{2,24}(?:系|大學|學院|研究所|學會|協會|公會|基金會|中心|公司|高中|高級中學|高級中等學校|職業學校|國民[中小]學)\s*$|"
                    r"(?:競賽|比賽|活動|重要)(?:時程|日程|介紹|消息|辦法|規則|規章|報名|宣傳|成果|獎項|查詢).{0,6}$|關於(?:本)?(?:競賽|比賽|活動|大賽|賽事)\s*$|徵件(?:計[畫劃])?(?:資料|資訊|專區)\s*$|"
                    r"(?:競賽|比賽|活動|大會|賽事|報名|徵件|官方)\S{0,2}(?:官網|網站|網頁|專頁|連結|頁面)\s*$|(?:(?:official|event|competition|contest)\s+)+(?:web)?(?:site|page)\s*$|"
                    r"(?:(?:19|20)\d\d\s*)?(?:(?:key|important) dates|(?:competition |event |contest )?(?:overview|schedule|timeline|rules|event list))\s*$)", re.I)
# 社群貼文的標題要看得出是競賽；內文常混進別則貼文的字。
_POST_NAME = re.compile(r"獎|盃|第\s*\S{1,4}\s*屆|thon\b|\bcup\b", re.I)


_PREFIX = re.compile(r"^\s*[【\[(（]?\s*(?:最新)?(?:公告|消息|訊息|轉知|news|announcements?)\s*[】\])）]?\s*[:：｜|–—-]\s*", re.I)


# 「2026 - 2027 Competitions — 某某 Design Competitions」：前半段每個網站都有，後半段才是名稱
_ANY_SITE = re.compile(r"^\s*(?:(?:19|20)\d\d(?:\s*[-–/]\s*(?:(?:19|20)?\d\d))?\s+)?(?:(?:current|upcoming|future|our)\s+)?(?:competition|contest|challenge|hackathon)s?\s*[—–|-]\s+(?=\S)", re.I)

_PRAISE = re.compile(r"獲得|榮獲|恭喜|狂賀|捷報|脫穎而出|勇奪|[金銀銅]牌|佳作")
# 「…於／第 21 屆某某創意獎／中脫穎而出」：名稱有連結時自成一行，那是別人得過的獎
_WON = re.compile(r"[中上裡之的,，、。」』)）\s]{0,3}(?:脫穎而出|榮獲|獲得|獲頒|勇奪|奪[下得冠]|拿下|表現)")
# 「獲得前三名之隊伍將代表臺灣參加世界賽」是競賽辦法；「金牌1名、銀牌2名」「讓你的創意脫穎而出」「獲得教育部補助」「勇奪百萬獎金」是在介紹競賽。都不是誰得了獎
_IF_WON = re.compile(r"獲得?[^。，,]{0,14}(?:隊伍|團隊|同學|作品|學生|選手|者)\s*(?:將|可|得|須|應)|奪[下得冠][^。，,]{0,6}(?:將|可|得|須|應)|表現(?:優異|優良|優秀|傑出|良好)者|"
                     r"(?:[金銀銅]牌獎?|佳作)(?:[、,，及和與\s]{0,2}(?:[金銀銅]牌獎?|佳作)){0,3}\s*(?:獎[金勵狀])?[共各計]{0,2}\s*[:：]?\s*(?:[\d一二三四五六七八九十數]+\s*[名件隊組位]|若干|[\d,]+\s*(?:元|[萬千]))|[讓使助][^。，,]{0,14}脫穎而出|獲得?[^。，,]{0,14}(?:補助|經費|支持|贊助|指導|授權)|(?:勇奪|獲得|贏得|奪[下得])[^。，,]{0,8}(?:獎金|大獎的機會)")
_CALLING = re.compile(r"報名|徵件|收件|截止|組隊")
# 「本系主辦之 2027 某某競賽即日起報名」「本屆某某競賽開始報名」
_OURS = re.compile(r"(?:(?:本屆|[本此]次|本年度|今年度?)(?!的?(?:競賽|比賽|活動|大賽|賽事|徵件|報名|參賽|主題|獎))|由?[本該](?:系|校|院|所|會|中心)(?:主辦|承辦|協辦|舉辦|辦理)[之的]?)\s*")
# 「比賽日期：3月20日」「參賽資格：…皆可參加本競賽」是欄位，不是名稱
_FIELD_ROW = re.compile(r"\S{0,6}(?:日期|時間|地點|項目|資格|對象|辦法|方式|組別|獎項|獎勵|規則|內容|說明|場地|時程|費用|期限|期間|截止日?)\s*[:：]")


# 「本競賽每年舉辦」「歡迎相關科系組隊報名，競賽辦法如附件。」是說明，不是名稱；「歡迎參加某某設計競賽。」裡面有名稱
_SENTENCE = re.compile(r"[本此該這]|(?:歡迎|請|凡|為)(?!.*(?:[「『《【盃獎]|20\d\d|第.{1,4}屆)).*。$")
# 「歡迎參加某某協會智慧機械設計競賽。」「為培育人才，某某協會舉辦某某設計競賽」：句子裡就有名稱，沒有自成一行的名稱時才用
_HOSTED = re.compile(r"(?:歡迎|請|凡|為)[^。]*?(?:舉[辦行]|辦理|[主承]辦|參加)(?!\S{0,20}(?:單位|公[告布佈]|相關|各[項類]|校[內外]|所[訂定]|之|專業競賽|全國性|國際性|此次|下列))[^\s。，,；;：:本此該]{4,30}(?:競賽|大賽|挑戰賽|黑客松)")
_ANY_SENTENCE = re.compile(r"[本此該這]|(?:歡迎|請|凡|為).*。$")
# 句子或欄位裡寫明是哪一場：「本中心與某某協會共同辦理 2027 某某競賽」「活動項目：第 3 屆某某大賽」「說明：辦理『某某盃』」
_NAME_IN = re.compile(r"(?:(?:20\d\d|1\d\d(?=\s?學?年))\s?(?:學?年度?\s?)?(?![學年起至到~/.\d-])|第.{1,4}屆|[「『《【])[^。，,；;：:]{2,30}?(?:競賽|比賽|大賽|挑戰賽|黑客松|[盃獎])|[^\s。，,；;：:本此該]{2,12}(?<!獎)盃")
# 麵包屑的上一層：「首頁／2027 全國某某競賽／關於競賽」。選單上「歷屆競賽成果／最新消息」的上一行不是名稱
_CRUMB = re.compile(r".*(?:競賽|比賽|大賽|挑戰賽|黑客松|[盃獎]|\b(?:competition|contest|challenge|hackathon|olympiad|cup)s?)(?:(?:官方)?網站|官網)?\W*$", re.I)
_DATED = re.compile(r"20\d\d|1\d\d\s?學?年|第.{1,4}屆|盃")
# 「歷年競賽資料」「國際競賽專區」「大專組競賽辦法」「Past Competitions」：整行都是這種字的是選單，不是名稱
_MENU = re.compile(r"(?:歷[屆年]|往[屆年]|[本上下前]屆|過去|國際性?|國內外?|全國性?|校[內外]|系[內上]|各[項類]|相關|其[他它]|更多|最新|近期|熱門|大專|大學|高[中工]職?|國[中小]|研究所|學生|[\u4e00-\u9fff]{1,2}組|競賽|比賽|大賽|挑戰賽|賽事|資[料訊]|辦法|專區|成果|"
                   r"作品|照片|花絮|媒體|報導|新聞|快訊|訊息|影[片音]|社群|動態|觀看|首頁|官網|報名|入口|規[則定章]|簡章|時程|日程|項目|場地|評分|標準|說明|介紹|列表|總覽|活動|公告|消息|表|20\d\d年?|[與及和、的\W_]|\b(?:past|previous|other|all|upcoming|our|more|about|related|the|student|competitions?|contests?|challenges?|hackathons?|events?|results?|rules|info|details)\b)+", re.I)


# 「本系圓滿主辦首屆某某黑客松！」「感謝各校參加某某盃」：辦完了的消息，頁面上的截止日是別場的
_STILL_CALLING = re.compile(r"(?:報名|徵件|收件|投稿|截止)[^。]{0,6}(?:延長|延期|展延|延至|至|到|中|開始|日期|期限)|(?:延長|延至|開放|開始|即日起)[^。]{0,4}(?:報名|徵件|收件|投稿)")  # 「感謝各界踴躍參與，某某競賽報名延長至1月31日！」還在招人
_ASIDES = re.compile(r"[（(][^()（）]*[)）]")
_DONE = re.compile(r"圓滿|落幕|順利(?:舉[辦行]|完成|結束)|感謝[^，。,]{0,12}(?:參[加與賽]|蒞臨|支持)")


# 「本系學生參加某某競賽，獲金牌、銀牌及佳作各1件」：是成績，不是獎項名額
_GOT = re.compile(r"(?:獲得?|得到|成績[^。，,]{0,6}|(?:學生|同學|團隊|隊伍)[^。]{0,24}(?:參加|參與)[^。]{0,40})[\s:：，,]{0,2}(?:[金銀銅]牌|佳作)")
# 「本隊將代表臺灣參加某某競賽」「本系某某教授受邀擔任某某競賽評審」：說的是自己人，不是在招人
_OUR_PEOPLE = re.compile(r"\W{0,3}(?:本(?:中心|公司|團隊|[隊系校院所班社會])|我[系校院])(?:(?!歡迎|邀請|鼓勵|開放|各校|全國|[主承合協]辦|辦理|舉辦)[^，。,「『《]){0,12}?(?:參加|參與|參賽|代表|受邀|擔任|榮獲|獲)")


def _won(rows: list[str], i: int) -> bool:
    """這一行說的是誰得了獎。"""
    row, after = rows[i] if _GOT.search(rows[i]) else _IF_WON.sub("", rows[i]), "".join(rows[i + 1:i + 3])[:24]
    if _CALLING.search(row) and not re.search(r"恭喜|榮獲|狂賀|捷報", row):  # 還在招人
        return False
    return bool(_PRAISE.search(row) or _WON.match(after) and not _IF_WON.search(after) and not _CALLING.search(after))


def real_title(title: str, listed: str, text: str) -> str:
    """學校網頁常把每一頁都叫「公告內容」；這時改用搜尋結果標題或內文第一個像競賽名稱的短句。"""
    rest = _PREFIX.sub("", title)  # 「公告：2027 全國無人機競賽」
    if rest != title and has_contest_word(rest) and len(rest) >= 6 and not _VAGUE.match(rest):
        return rest
    if (m := _ANY_SITE.match(title)) and has_contest_word(rest := title[m.end():].rstrip(" ®™")) and not _VAGUE.match(rest):
        year = latest_year(m[0])  # 年份要留著，才看得出是哪一屆
        return f"{rest} {year}" if year and not latest_year(rest) else rest
    if not _VAGUE.match(title) and not re.fullmatch(r"[A-Z]{2,6}", title):  # 只有「ASME」這種縮寫的，也找找看有沒有全名
        # 有些網站每一頁都用同一個站名當標題；搜尋結果的標題有寫競賽名稱就用它。
        return listed if not has_contest_word(title) and has_contest_word(listed) and title in listed else title
    rows = [ln.strip() for ln in text[:3000].splitlines()]
    # 「本系承辦 2027 某某競賽，歡迎報名」去掉前面幾個字就是名稱
    lines, inside = [listed], []
    first = next((i for i, ln in enumerate(rows) if has_contest_word(ln)), None)
    # 整頁在講誰得了獎、誰去參賽：句子裡提到的名稱不是這一頁的。「賀！本系學生榮獲金牌」下一行才提到競賽的也算
    told = first is not None and (is_news(rows[first]) or _won(rows, first) or bool(_OUR_PEOPLE.match(rows[first])) or first > 0 and len(rows[first - 1]) >= 6 and _won(rows, first - 1))
    for i, ln in enumerate(rows):
        ours, field = _OURS.match(ln), _FIELD_ROW.match(ln)
        done = _DONE.search(_ASIDES.sub("", ln))
        if done and not ours and not (done[0].startswith("感謝") and _STILL_CALLING.search(ln)) or _won(rows, i):  # 「本系承辦 2026 某某競賽，感謝各校參與」整頁說的就是它
            if done and (after := re.split(r"[，,。！!；;]", _ASIDES.sub("", ln)[done.end():])[1:]) and has_contest_word(after[0]) and _STILL_CALLING.search(after[0]):
                lines.append(after[0])  # 「首屆某某黑客松圓滿落幕，第二屆某某黑客松即日起開放報名！」
            continue
        if (ours or not (_ANY_SENTENCE if told else _SENTENCE).match(ln)) and not field:
            lines.append(ln[ours.end():] if ours else ln)
        elif told or _OUR_PEOPLE.match(ln):
            continue
        elif not field and _HOSTED.match(ln):
            inside.append(ln)
        elif _NAME_IN.search(ln, field.end()) if field else _NAME_IN.search(re.split(r"[，,。]", ln, maxsplit=1)[0]):  # 句子只看第一句：「本次競賽屬於國際級實作競賽，吸引…，某某盃協辦單位」說的不是某某盃
            inside.append(ln)
    lines += inside  # 自成一行的優先
    if not _VAGUE.match(title):  # 縮寫本身就是名稱的（USACO），只換成看得出是同一件事的
        lines = [ln for ln in lines if ln.startswith(title) or re.search(r"[\u4e00-\u9fff]盃|第\s*\S{1,4}\s*屆|20\d\d\s*[\u4e00-\u9fff]", ln)]
    above = [a for a, ln in zip(rows, rows[1:]) if ln == title.strip() and _CRUMB.match(a) and (_DATED.search(a) or len(re.sub(r"\W", "", _MENU.sub("", re.sub(r"專題|製作|實[作務]|(?:官方)?網站|官網", "", a)))) >= 4)]
    named = [ln for ln in lines[:1] + above + lines[1:] if 6 <= len(ln) <= 90 and not _VAGUE.match(ln) and has_contest_word(ln) and not is_news(ln) and norm_name(clean_name(ln)) != "競賽"]
    found = next((ln for ln in named if not _MENU.fullmatch(ln)), named[0] if named else title)
    return _next_edition(found, rows)


def _next_edition(name: str, rows: list[str]) -> str:
    """別的網站連過來寫的是「第二十一屆某某競賽」，頁面已經在公告「第22屆某某競賽」：用新的一屆。"""
    if (m := _NTH.search(name)) and len(core := name[m.end():].strip()[:12]) >= 4:
        said = [e for ln in rows if (n := _NTH.search(ln)) and ln[n.end():].strip().startswith(core) for e in editions(n[0])]
        if (mine := editions(m[0])) and said and max(said) > mine[0]:
            return f"{name[:m.start()]}第{max(said)}屆{name[m.end():]}"
    return name


# 列表頁的連結文字是一整張卡片：「06 Jan 2027 → 08 Jan 2027 某某大會 Challenge · Innovation Las Vegas」
_CARD = re.compile(r"\s*\d{1,2} [A-Z][a-z]{2,8} 20\d\d\s*(?:→|[-–—~]|to\b)\s*\d{1,2} [A-Z][a-z]{2,8} 20\d\d\s+")


def awards_page(title: str, text: str) -> bool:
    """標題看不出是哪一場競賽，內文第一次提到競賽就是誰得了獎：單位的得獎消息，沒有一場可以報名。"""
    if names_contest(title):
        return False
    rows = [ln.strip() for ln in text[:3000].splitlines()]
    return any(is_news(rows[i]) or _won(rows, i) for i in [i for i, ln in enumerate(rows) if has_contest_word(ln)][:1])


def only_news(text: str) -> bool:
    """內文提到競賽的句子全是得獎新聞。"""
    said = [ln for ln in text[:3000].splitlines() if has_contest_word(ln)]
    return bool(said) and all(map(is_news, said))


def page_title(title: str, listed: str) -> str:
    """系所網站每一頁的標題都只有系名；這時用連結上寫的名稱，才找得到那一則公告的日期。"""
    return listed if listed and _VAGUE.match(title) and not _VAGUE.match(listed) else title


def comes_soon(d: Deadline | None, today: date, days: int = 60, until: date = date.max) -> bool:
    """沒寫年份的日期，下一次遇到是不是就在這幾天內。until 是這一屆最晚可能到哪一天，再晚就是別屆的。"""
    for year in (today.year, today.year + 1) if d else ():
        try:
            if 0 <= ((day := d.value.replace(year=year)) - today).days <= days:
                return day <= until
        except ValueError:
            pass
    return False


def _next_year(day: date) -> date:
    return date(day.year + 1, day.month, min(day.day, 28) if day.month == 2 else day.day)


def left_over(d: Deadline, url: str, newest: int | None) -> bool:
    """官網首頁會一直更新；頁面有近期的消息，卻是兩年前或更早的日期，是沒刪掉的舊條款。"""
    return bool(newest) and d.value.year < min(newest, date.today().year) - 1 and not urlsplit(url).path.strip("/")


class Reading(NamedTuple):
    due: date | None
    quote: str
    closed: bool         # 寫明已截止，但看不出是哪一天
    ended: date | None   # 沒有日期，提到的年份也都過完好一陣子了：最後一年到哪一天
    maybe: date | None   # 截止日沒寫年份，最可能是哪一天


_BRACKETS = re.compile(r"[\s()\[\]「」『』【】《》〈〉“”\"'_]+")
_PAST_ROW = re.compile(r"得獎|獲獎|優勝|名單|成果|歷屆|往屆|歷年|作品集|花絮|回顧|落幕")
_PAST_HEAD = re.compile(r"\W*(?:歷屆|往屆|歷年|過去|past|previous)", re.I)
_NOT_ITS_YEAR = re.compile(r"招生|入學|行事曆|課程|獎學金")
_YEAR_ROW = re.compile(r"[\d/–—~-]{3,9}學年度?(?:第?[一二12上下]學期)?")
_YEAR_NEXT = re.compile(r"[-–—:]?(?:20[12]\d|1[0-3]\d)(?!\d)")
_STOP = re.compile(r"[。，,；;：:！!|]")


def edition_words(title: str, text: str) -> str:
    """寫明是哪一屆的那幾個字。標題有年份就是標題；沒有就看內文寫在名稱旁邊的：「115 學年度全國某某競賽」「某某競賽（115 學年度）」。

    選單的「115 學年度招生」、消息前面的日期、沿革、往屆的得獎名單，都不是這一場的年份。看不準就回傳空字串。
    """
    if school_year(title):
        return title
    head = normalize(text[:3000])
    said = title if latest_year(title) else _beside(title, head)
    # 內文還提到更新的年份：標題忘了改，或寫的是往屆。頁尾的不算，那常常是自動更新的
    return said if said and last_day(said).year >= (latest_year(_FOOTER.sub(" ", head)) or 0) else ""


def _beside(title: str, head: str) -> str:
    bare = lambda s: _BRACKETS.sub("", s)  # noqa: E731  名稱與內文用同一種整理法再比
    name, rows = bare(normalize(clean_name(title))), [bare(undate(s)) for s in head.split("\n")]
    found, first = [], True
    for i, row in enumerate(rows if len(name) >= 3 else ()):
        if _PAST_HEAD.match(row):
            first = False
        if name[:12] not in row:
            continue
        before, _, after = row.partition(name[:12])
        before, after = _STOP.split(before)[-1][-30:], after.removeprefix(name[12:])
        if _PAST_ROW.search(f"{before}|{after}"):
            continue
        said = "" if _NOT_ITS_YEAR.search(before) else before
        if _YEAR_NEXT.match(after):
            said += " " + after[:20]
        if i and not latest_year(said) and _YEAR_ROW.fullmatch(rows[i - 1]):
            said = rows[i - 1]
        # 第一次提到名稱、而且是標題那樣的一行，才算這一場的；其他地方提到的常是往屆，已經過完的不算
        if (over := last_day(said)) and (over >= date.today() or first and len(after) <= 24 and not _STOP.search(after)):
            found.append(said)
        first = False
    return " ".join(found)


def read_deadline(title: str, text: str, url: str) -> Reading:
    """只用規則從網頁讀出截止日；沒寫年份、無法確定時只留原文片段。"""
    today, since, head = date.today(), published(text, url, title), text[:3000]
    said, newest = edition_words(title, text), latest_year(f"{title} {head}")
    mine, school, span = latest_year(said), school_year(said), edition(said)
    body = latest_year(f"{title} {_FOOTER.sub(' ', head)}")  # 頁尾的年份常常自動更新，或忘了改
    if mine and mine == body:
        newest = mine
    ends = last_day(said) if mine and mine == newest else date(newest, 12, 31) if newest else None
    year = school or mine or (newest if newest == today.year - 1 else today.year)  # 去年的頁面，沒寫年份的日期就是去年的
    d, hint = find_deadline(text, since=since, span=span), ""
    guess = find_deadline(text, default_year=year, span=span) if d is None else None
    if guess and (sure := before_event(text, guess.value.month, guess.value.day)):
        d, guess = replace(guess, value=sure), None
    # 年底看到「報名至1月15日止」，多半是隔年 1 月；不確定就只提示原文，不當成已截止。
    # 去年的年份只出現在頁尾時更難確定，很多網站忘了改，也不能拿來推算這一屆最晚到哪一天。
    until = span[1] if span else date(newest + 1, 12, 31) if newest and newest == body else date.max
    soon = comes_soon(guess, today, SOON_DUE if newest == today.year - 1 and body != newest else 60, until)
    if guess and (mine or newest == year) and guess.value < today and not soon:
        d = guess  # 「2026 某某競賽 7/31 截止」沒寫是哪一年，但 2026 年的這一天已過
        if (rest := find_rounds(text, year, span=span)) and rest[-1][0] > d.value:  # 第一梯次過了，還有第二梯次
            due, group = next((r for r in rest if r[0] >= today), rest[-1])
            hint = f"{group}：{due.month}月{due.day}日"
            d, guess = (None, replace(d, value=due)) if due >= today else (replace(d, value=due, quote=hint), None)
    if d and left_over(d, url, newest):
        d = None
    closed = ((d is None or d.value >= today and d.score < 5) and says_closed(text) or d is None and not soon and entry_closed(text)
              or (d is None or d.value < today) and says_paused(text))
    # 年份剛過完，或半年內才發布的，不算舊；否則一到一月一日，去年底的公告全都變成舊的。
    fresh = since is not None and (today - since).days <= STALE_NOTICE
    old = d is None and ends is not None and long_past(ends) and not fresh and not (soon and newest == today.year - 1)
    return Reading(d.value if d else None, d.quote if d else hint or deadline_hint(text), closed, ends if old else None, guess.value if guess and not d else None)


def decided(title: str, text: str, url: str) -> date | None:
    """這一屆的得獎者早就公布了：回傳頁面上最晚的日期。頁面上還有快到的截止日就不算。"""
    if not (last := results_out(text, title)):
        return None
    got = read_deadline(title, text, url)
    return None if got.due or got.maybe and comes_soon(Deadline(got.maybe, ""), date.today()) else last


def read_event(name: str, title: str, text: str, maybe: date | None = None) -> tuple[date, date] | None:
    """活動日期。沒寫年份的，在名稱或內文寫的那一屆裡找。maybe 是沒寫年份、推測出來的截止日。"""
    said = name if latest_year(name) else edition_words(title, text)
    era, today = edition(said), date.today()
    when = find_event(text, school_year(said) or latest_year(said), era)
    # 都沒寫年份：「12月31日截止，1月20日比賽」，截止日快到、比賽日卻已經過了，比賽是隔年。超出名稱寫的那一屆就不是，是那一屆已經比完了
    if when and maybe and when[1] < min(maybe, today) and (maybe - today).days <= SOON_DUE and not find_event(text):
        later = tuple(_next_year(day) for day in when)
        when = when if era and later[1] > era[1] else later
    return when


def read_rounds(name: str, title: str, text: str, url: str) -> list[tuple[date, str]]:
    """各組、各梯次的截止日；只有一個截止日就是空清單。"""
    return find_rounds(text, since=published(text, url), span=edition(name if latest_year(name) else edition_words(title, text)))


def from_rules(item: RawItem, title: str, text: str, named: bool = False) -> Contest | None:
    """只用規則建立競賽資料；不是競賽、與領域無關或已是舊公告就回傳 None。"""
    page = title or item.title
    if is_index(page) or is_fair(page) or ends_as_camp(page) and item.source not in TOPICAL:
        return None
    home = None if item.structured else owner(item.url)
    if home:
        item = replace(item, organizer=item.organizer or home.org, hints=item.hints or home.field)
    text = plain(untag(text))
    title = real_title(plain(title or item.title), plain(item.title), text)
    nameless = bool(_VAGUE.match(title)) and not item.structured
    if (nameless or re.fullmatch(r"[A-Z]{2,6}", title)) and not item.structured and not item.via and awards_page(title, text) and not (
            (coming := read_deadline(title, text, item.url).due) and coming >= date.today()):  # 還有報名截止日的，是在公告競賽
        return None
    if nameless:
        if item.via and names_contest(item.title) and not _VAGUE.match(item.title):  # 系所網站每一頁都只寫系名，連結上才有名稱
            title, nameless = plain(item.title), False
        else:  # 找不到更好的名稱，至少寫出是哪個網站的
            title = f"{title.strip()} ({(urlsplit(item.url).hostname or '').removeprefix('www.')})"
    name = clean_name(title)
    card = _CARD.match(item.title) if item.via else None
    if card and not names_contest(name) and not any(has_contest_word(ln) for ln in text.splitlines() if len(ln) > 40):  # 只有分類寫 Challenge
        return None
    if item.via and not card and not _VAGUE.match(link_name(item.title)):  # 連結只寫「競賽官網」的，不是名稱
        name = name_on_list(name, item.title)
    if name and home:
        name = with_org(name, home.org)
    elif name and (m := re.search(r"\s[-–—|]\s+([A-Z]{3,8})$", title)) and re.search(rf"(?<![A-Za-z]){m[1]} {re.escape(name)}(?![A-Za-z])", text):
        name = f"{m[1]} {name}"  # 標題寫「Design Challenge - 主辦縮寫」，內文寫「主辦縮寫 Design Challenge」
    if not name or is_org_home(name, item.url, text) or is_camp(name, text) and item.source not in TOPICAL:
        return None
    by_url = names_contest(re.sub(r"[-_/+]+", " ", urlsplit(item.url).path))
    if item.via and not (names_contest(name) or by_url or names_one(item.title)):  # 名稱、網址、連結都沒說是競賽，只是內文提到
        return None
    vouched = False
    if not (item.structured or card or looks_like_contest(name, text) or looks_like_contest(title, text)):
        vouched = bool(item.via) and not is_news(title) and by_url
        if not vouched:  # 「某某 Prize」只看名稱看不出來，但列表頁與網址都說是競賽；下面還要確認仍在收件
            return None
    if not item.fetchable and not (looks_like_open_call(title, text) and (named or has_contest_word(title) or _POST_NAME.search(title))):
        return None
    domains = classify(name, text, item.hints, item.organizer, broad=item.source == "bhuntr")
    if not named and (not domains or off_field(name, text, domains)):
        return None
    due, quote, ended, maybe, shut = item.deadline, item.deadline_quote, None, None, False
    if due and due.year > date.today().year + 5:  # 平台用 9999 年代表「沒有截止日」
        due = None
    if not due and not item.structured:
        got = read_deadline(title, text, item.url)
        if got.closed and not ((held := read_event(name, title, text)) and held[1] < date.today()):
            if held or recurrence(name, text)[0] < ANNUAL or topic_only(norm_name(name)):  # 已截止但日期不明的，列出來只會讓人誤以為還能報名
                return None
            shut = True  # 每年辦的留著等下一屆，下面標成已結束
        due, quote, ended, maybe = got.due, got.quote, got.ended, got.maybe
    if vouched and not (due and due >= date.today()):
        return None
    # 官網把每一屆放在 /2026/ 這種網址，標題卻沒寫年份；補上才不會和別屆混在一起。
    if not latest_year(name) and (m := re.search(r"/(20[12]\d)/?$", item.url)) and has_contest_word(name) and not re.search(r"第\s*\S{1,4}\s*屆", name):
        name = f"{name} {m[1]}"
    # 學年度只寫在內文的也補上，清單才知道這一場要留到什麼時候；太早清掉，重讀同一頁會以為是下一次的六月
    if not latest_year(name) and not item.structured and (school := school_year(edition_words(title, text))):
        name = f"{school - 1911}學年度{name}" if re.search(r"[\u4e00-\u9fff]", name) else f"{name} {school}-{school + 1} Academic Year"
    rounds = [] if item.structured else read_rounds(name, title, text, item.url)
    if rounds and (rounds[-1][0] - rounds[0][0]).days and (not due or rounds[0][0] <= due <= rounds[-1][0]):
        due, group = next((r for r in rounds if r[0] >= date.today()), rounds[-1])
        quote = f"{group}：{due.isoformat()}"
    else:
        rounds = []
    start, end = item.event_start, item.event_end
    if not due and not start and (when := read_event(name, title, text, maybe)):
        start, end = when
    if not due and not start and card and (on := [f.value for f in find_dates(card[0])]):
        start, end = min(on), max(on)
    if not due and not start and not item.structured and (day := opening_day(text, item.url)):
        start = end = day
    if not item.structured and is_listing(page, text, item.url, bool(due or start)):
        return None
    if nameless and not due and not start and only_news(text):  # 標題只寫「最新消息」，內容是恭喜得獎
        return None
    recur, note = recurrence(name, text)
    if recur < 2 and (m := _NTH.search(f"{page} {item.title}" if item.via else page)) and (seen := recurrence(m[0]))[0] > recur:  # 名稱沒留下屆次，但頁面標題有寫
        recur, note = seen
    if (not recur or recur < ANNUAL and AGAIN.search(note)) and not due and not start and not item.structured and (day := published(text, item.url, title)) and (date.today() - day).days > STALE_NOTICE:
        return None  # 半年前的公告，沒寫截止日，也看不出每年辦
    over = None if item.structured or due or start or ended or shut else decided(f"{name} {title}", text, item.url)
    if (over or is_news(page)) and not item.structured and not due and not start:  # 賽後新聞、已公布得獎者的官網：每年辦的留著提醒下一屆，標成已結束；其餘不收
        if not recur or not (end := over or reported(text, item.url)):
            return None
        if not latest_year(name) and not _NTH.search(name):
            name = f"{end.year} {name}"  # 才不會和下一屆混在一起
    if ended:  # 只提到過去的年份：確定每年辦、名稱看得出是哪一場的，和清單一樣留著等下一屆；其餘不收
        if recur < ANNUAL or (date.today() - ended).days > KEEP_RECURRING or topic_only(norm_name(name)):
            return None
        if not (start or end or latest_year(name)):  # 標成那一年的，才不會列成還能報名
            name = f"{ended.year - (ended.month < 12)} {name}"
    summary = item.summary if item.structured else opening(text)
    if shut:
        due, quote, start, end, rounds = None, "", None, date.today() - timedelta(days=1), []
    return Contest(name, item.url, item.source, domains, item.organizer or host_of(text), summary, due, quote, start, end,
                   item.location, item.mode, region_of(item, text), item.eligibility, item.prize, False, recur, note, rounds)


_CHROME = re.compile(r"(?i)[\s|:：▲▼•·/<>«»→]*|[\W_]*(?:loading|skip (?:to|auxiliary)\b.*|search for|sign in|log ?in|menu|english|中文|(?:回)?首頁|跳(?:到|至)主要.{0,8}|搜尋這個協作平台|嵌入的檔案|"
                     r"網站導覽.{0,12}|(?:會員|註冊/)?登入|.*(?:copyright|©|all rights reserved|版權所有|著作權|cookies?\b|隱私權?政策|瀏覽器).*)[\W_]*")
_FULL_LINE = re.compile(r"(?!.*(?:保有|保留).{0,20}(?:權利?|修改))(?=.*(?:[，。,；;]|\.(?:\s|$)))")
_MIDWAY = re.compile(r"[a-z,，。.;；:：()（）」』”’\"&®™]|[A-Z]{2,8}$")  # 句子裡有連結時會被切成好幾行，這一行不是句子的開頭


def opening(text: str) -> str:
    """摘要：從網頁第一句完整的說明開始。最上面的選單都是很短的幾個字；贊助商宣傳自家軟體的那一句也不是競賽說明。"""
    kept = [s for s in map(str.strip, text[:20_000].replace("&nbsp;", " ").split("\n")) if not is_supplied(s) and not _CHROME.fullmatch(s[:200])]
    wide = lambda s: len(s) + sum("\u3000" <= c for c in s)  # noqa: E731  中文一個字抵兩個英文字母
    first = next((i for i, s in enumerate(kept[:120]) if wide(s) >= 40 and _FULL_LINE.match(s[:400])), 0)
    while first and _MIDWAY.match(kept[first]):
        first -= 1
    return re.sub(r"\s+", " ", " ".join(kept[first:])).strip()[:140]


_NTH = re.compile(r"第\s*(?:\d+|[一二三四五六七八九十百零〇]+)\s*屆")
_BLANK = re.compile(r"^(?:未明|未知|未提供|未提及|未公開|待公布|尚未公布|tba|tbd|不明|無|沒有|原文未.*|n/?a|none|null|unknown|not (?:specified|mentioned).*)?[。.]?$", re.I)


def tidy(s: str, limit: int) -> str:
    """清掉小模型常見的標籤殘留與「未提供」類填充字。"""
    s = re.sub(r"[<＜]/?page[>＞]|\*\*", "", untag(s))
    s = re.sub(r"\[([^\[\]\n]{1,120})\]\(https?://[^)\s]*\)?", r"\1", s).strip()  # 「[說明](https://…)」只留文字
    s = s[1:-1].strip() if re.fullmatch(r"<[^<>]+>", s) else s  # <not specified>
    return "" if _BLANK.match(s) else s[:limit]


_HOST_FIELD = re.compile(r"(?<![非共同])主辦(?:單位|機構)\s*[:：|｜\n]\s*([^\n。]{2,160})")
_HOST_STORY = re.compile(r"(?:^|[\n。，,；;\s])(?:轉知|檢送|有關|由)?([\u4e00-\u9fff]{4,24}?)(?:舉辦|主辦|辦理)的?\s*(?:\d{3,4}年?)?\s*(?:第\s*\d+\s*屆)?\s*[「『【]([^」』】\n]{4,40})")
_ORG_END = re.compile(r"(?:會|部|署|局|處|府|院|所|中心|大學|科大|學系|系|高中|高工|國中|國小|學校|公司|集團|科技|電子|銀行|館|社|團隊|辦公室|園區|工會|聯盟|委員會|企業)$")
_NEXT_FIELD = re.compile(r"(?:^|\s)(?:策劃|執行|冠名|贊助|指導|協辦|承辦|合辦|共同|聯絡|連絡|洽詢|經費|合作|支持|特別|評審|頒獎|官方|官網|競賽|活動|參賽|報名|電話|地址|網址|主辦|第\s*\d+\s*屆|"
                         r"[Ee]-?mail|https?:|\(?[一二三四五六七八九十][、)]|[^\w\s(（「《&＆].*).*$|[，,]\s*(?:地址|電話).*$")


def host_of(text: str) -> str:
    """從「主辦單位：」欄位，或「某單位舉辦的第 N 屆「某某競賽」」讀出主辦單位。"""
    for m in _HOST_FIELD.finditer(text):
        name = tidy(_NEXT_FIELD.sub("", m[1]).strip(" ：:、，,"), 80)
        # 欄位值是條文、競賽名稱或另一個標籤時不採用。
        if len(name) >= 2 and not re.match(r"(?i)organizer$|\d+\s*[.、]", name) and not has_contest_word(name) and "主辦單位" not in name:
            return name
    # 敘述句抓到的要像機構名稱，否則「至今持續舉辦「某某獎」」會得到「至今持續」。
    text = re.split(r"\n[^\S\n]*(?:相關文章|延伸閱讀|其他公告|上一[篇則]|下一[篇則])", text)[0]  # 後面是別的競賽
    return next((h for m in _HOST_STORY.finditer(text) if (has_contest_word(m[2]) or "盃" in m[2])
                 and _ORG_END.search(h := re.sub(r"^(?:並|且|以及|再度|共同|協助|攜手|承辦|協辦|接受)+", "", m[1]))), "")


def grounded(organizer: str, text: str) -> str:
    """只留下原文找得到的主辦單位；小模型會自行翻譯或猜測機構名稱。"""
    flat = lambda s: re.sub(r"[\W_]", "", unicodedata.normalize("NFKC", s).lower().replace("臺", "台"))  # noqa: E731
    body, low = flat(text), text.lower()

    def found(part: str) -> bool:
        if len(p := flat(part)) < 2:
            return False
        if p.isascii() and len(p) < 8:  # 短的英文縮寫要整個字相符
            return bool(re.search(rf"(?<![a-z0-9]){re.escape(part.lower())}(?![a-z0-9])", low))
        return p in body

    if found(organizer):
        return organizer
    parts = [s.strip() for s in re.split(r"[、，,;；/()（）]|\s及\s|\sand\s", organizer) if s.strip()]
    kept = [s for s in parts if found(s)]
    return organizer if parts and len(kept) == len(parts) else "、".join(kept)


def merge_ai(base: Contest, x: ai.Extraction, text: str) -> Contest:
    """把 AI 欄位併入。日期必須對得上原文，領域必須有文字依據。"""
    name = clean_name(tidy(x.name, 200))
    # AI 名稱太短，或只是少了年份、屆次時，保留原標題。
    if len(name) < 4 or norm_name(name) == norm_name(base.name) or (latest_year(base.name) and not latest_year(name)):
        name = base.name
    elif base.organizer and base.name.startswith(host := f"{base.organizer} ") and norm_name(name) == norm_name(base.name[len(host):]):
        name = host + name  # 網頁自己只寫「Design Challenge」，留著主辦單位才看得出是哪一場
    due = verify_quote(x.deadline, x.deadline_quote, text)
    # 原文明確標示報名截止時以它為準，避免 AI 挑到決賽日期。
    if base.rounds:  # 各組截止日已由規則對照原文，AI 只會挑其中一個
        due = None
    if due and (sure := find_deadline(text, since=published(text, base.url))) and sure.score >= 5:
        due = sure
    if due and not base.deadline and base.event_start == due.value and base.event_end != due.value and not re.search(r"截止|deadline|clos|due|before", due.quote, re.I):
        due = None  # 「10/30 — 1/30」是活動期間，第一天不是截止日
    if due and not base.deadline and left_over(due, base.url, latest_year(f"{base.name} {text[:3000]}")):
        due = None
    organizer = base.organizer or grounded(tidy(x.organizer, 80), f"{base.name}\n{text}")
    support = {*base.domains, *classify(name, text, broad=base.source == "bhuntr")}  # 摘要是模型自己寫的，不能拿來當依據
    domains = [d for d in dict.fromkeys(x.domains) if d in support and d != "corporate"] or [d for d in base.domains if d != "corporate"]
    domains += [d for d in classify(name) if d not in domains and d != "corporate"]  # 名稱已寫明的領域一定保留
    if "corporate" in base.domains or is_corporate(name, organizer, text):
        domains[1:1] = ["corporate"]
    return Contest(name, base.url, base.source, domains[:4], organizer,
                   tidy(x.summary, 240) or base.summary, due.value if due else base.deadline,
                   due.quote if due else base.deadline_quote, base.event_start, base.event_end,
                   tidy(x.location, 60) or base.location, x.mode or base.mode, base.region,
                   tidy(x.eligibility, 120) or base.eligibility, tidy(x.prize, 120) or base.prize, True, base.recur, base.recur_note, base.rounds)


def closed_note(lapsed: list[tuple[Contest, int]]) -> str:
    """找到了，但已截止又看不出會再辦，所以沒列入清單的那一場。"""
    last = max((c for c, _ in lapsed), key=lambda c: c.deadline or date.min, default=None)
    return f"找到「{last.name}」，但已在 {last.deadline} 截止，也查不到辦過其他屆，所以沒有列入清單。網址：{last.url}" if last else ""


class Runner:
    """執行搜尋。同一時間只跑一個，避免對來源造成負擔。"""

    def __init__(self, db: Database, cfg: Settings):
        self.db, self.cfg = db, cfg
        self.current: Progress | None = None
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()

    def start(self, req: Request, daily: bool = False) -> Progress | None:
        """開始搜尋；已有搜尋在進行就回傳 None。使用者的搜尋優先，會請進行中的每日更新先停下來。"""
        with self._lock:
            before = None
            if self.current and not self.current.snapshot()["finished"]:
                if daily or not self.current.daily:
                    return None
                self.current.yielded = True
                self.current.stop.set()
                before = self._thread
            label = "每日更新" if daily else req.text.strip()[:120] or "、".join(BY_KEY[d].label for d in req.domains if d in BY_KEY) or "全部領域"
            p = self.current = Progress(self.db.start_run(label, daily), daily=daily)
            if before:
                p.message = "正在暫停每日更新"
            self._thread = threading.Thread(target=self._after, args=(before, req, p), daemon=True, name="contest-run")
            self._thread.start()
        return p

    def _after(self, before: threading.Thread | None, req: Request, p: Progress) -> None:
        until = time.monotonic() + YIELD_WAIT
        while before and before.is_alive() and not p.stop.is_set() and time.monotonic() < until:
            before.join(0.2)
        self.run(req, p)

    def run(self, req: Request, p: Progress) -> None:
        net = None
        try:
            net = Fetcher()  # 系統代理設定不支援時會出錯；放在外面的話，進度會一直停在搜尋中
            self._run(req, p, net)
            state = "stopped" if p.stop.is_set() else "done"
            p.message = "已停止，先前找到的結果已保留" if p.stop.is_set() else "搜尋完成"
        except Exception:
            log.exception("搜尋失敗")
            state, p.message = "failed", "搜尋中途發生錯誤，先前找到的結果已保留。詳細原因在終端機記錄"
        finally:
            if net:
                net.close()
            try:
                self.db.end_run(p.run_id, state)
            finally:
                p.phase = state  # 整理完才算結束，畫面最後一次更新才會是整理後的清單

    def _run(self, req: Request, p: Progress, net: Fetcher) -> None:
        today = date.today()
        engine, p.engine = ai.get_engine(self.cfg) if req.use_ai else (None, "本次未使用 AI")
        plan = build_plan(req, engine, today, p.warnings.append, lambda q, lang: [] if p.stop.is_set() else probe(q, lang, self.cfg))
        if p.stop.is_set():
            return
        plan.stop = p.stop
        p.queries, p.name = [q for _, q in plan.queries], plan.name or (plan.host[0] if plan.host else "")
        chosen = [SOURCE_BY_KEY[k] for k in (req.sources or list(SOURCE_BY_KEY)) if k in SOURCE_BY_KEY]
        p.sources = {s.key: {"label": s.label, "state": "waiting", "count": 0, "error": ""} for s in chosen}

        p.phase, p.message = "searching", "正在搜尋各個來源"
        found: dict[str, RawItem] = {}
        flock = threading.Lock()

        def pull(src) -> None:
            st = p.sources[src.key]
            st["state"] = "running"
            try:
                for item in src.run(plan, net, self.cfg):
                    if p.stop.is_set():
                        break
                    if not item.url.startswith(("http://", "https://")):
                        continue
                    try:
                        key = canonical(item.url)
                    except ValueError:  # 網址寫錯的那一筆略過，其餘照常
                        continue
                    if item.structured:
                        try:
                            self._keep(from_rules(item, item.title, item.text, bool(plan.name)), plan, item.text, p)
                        except Exception:  # 一筆資料出錯，不該讓同一個平台的其他競賽都消失
                            log.exception("整理 %s 失敗，略過這一筆", item.url)
                            continue
                    with flock:
                        first = found.setdefault(key, item)
                        first.modified = first.modified or item.modified
                    st["count"] += not item.listing  # 列表頁要讀了才知道上面有幾場
                st["state"] = "done"
            except Exception as e:  # 單一來源失敗不影響其他來源
                log.warning("來源 %s 失敗：%r", src.key, e)
                st["state"], st["error"] = "error", str(e) if isinstance(e, FetchError) else "來源格式改變或暫時無法使用"

        with ThreadPoolExecutor(len(chosen) or 1) as pool:
            list(pool.map(pull, chosen))
        if p.stop.is_set():
            return

        if plan.empty:
            p.warnings.append(f"搜尋引擎對 {len(plan.empty)} 組搜尋詞沒有回應，結果可能不完整，可稍後再搜尋一次：{'、'.join(plan.empty[:4])}{' 等' if len(plan.empty) > 4 else ''}")

        # 讀取網頁
        lists = {} if plan.name else self.db.get("lists")  # 指名找某一場時，不順著列表頁找別場
        back = sorted((v[1], u, v[0]) for u, v in lists.items() if v[1] < today.toordinal() and u not in found)[:LISTS_A_DAY] if p.daily else []
        for _, u, title in back:  # 以前找到的列表頁輪流回去看，有新競賽就會列在上面，不必靠搜尋引擎
            found.setdefault(u, RawItem("web", u, title)).listing = True
        loose = [i for i in found.values() if not i.structured]
        ready: list[tuple[RawItem, str, str, bool]] = [(i, i.title, i.text, False) for i in loose if not i.fetchable]
        todo: list[RawItem] = []
        boards: list[RawItem] = []
        fresh_bhuntr = 0
        for i in (i for i in loose if i.fetchable):
            if i.listing or canonical(i.url) in lists:  # 快取只有文字，要重讀才知道上面有哪些連結
                boards.append(i)
                continue
            age = 14.0 if i.source == "bhuntr" else 3.0
            if i.modified and i.modified <= today:  # 讀過之後網站又改過（例如延長報名）就重讀
                age = min(age, (datetime.now() - datetime(i.modified.year, i.modified.month, i.modified.day)).total_seconds() / 86400)
            if hit := self.db.page(i.url, age):
                ready.append((i, hit[0] or i.title, hit[1], True))
            elif i.source == "bhuntr":
                if fresh_bhuntr < BHUNTR_MAX:
                    todo.append(i)
                    fresh_bhuntr += 1
            elif looks_like_contest(i.title, i.text) or classify(i.title, i.text):
                todo.append(i)
        web = [i for i in todo if i.source != "bhuntr"]
        web.sort(key=lambda i: -score(plan, i.title, i.text, classify(i.title, i.text)))
        web = balanced(web, lambda i: region_of(i, i.text))
        todo = web[:self.cfg.page_limit] + [i for i in todo if i.source == "bhuntr"] + boards
        p.phase, p.message, p.done, p.total = "reading", "正在讀取競賽頁面", 0, len(todo)

        candidates: list[tuple[int, Contest, str]] = []
        listed: dict[str, tuple[str, list[Link]]] = {}   # 這次讀到的列表頁：{網址: (標題, 上面的個別競賽)}
        hinted: dict[str, str] = {}                      # 收錄的競賽所在網站，選單裡寫著「競賽資訊」的那一頁

        def consider(item: RawItem, title: str, text: str, whole: bool = True, links: list[Link] | None = None) -> None:
            """whole 代表 text 是讀到的整頁內容，不是搜尋摘要。"""
            try:
                each = contest_links(item.url, links or []) if not plan.name else []
                if item.listing and whole or is_list(title, item.title, text, item.url, each, bool(item.via)):
                    if not plan.host or mentions_host(plan.host, f"{title}\n{text[:2500]}"):
                        listed[canonical(item.url)] = (title, each)
                        if item.source in p.sources and item.listing:
                            p.sources[item.source]["count"] += len(each)
                    if self.db.known(item.url):  # 以前把列表頁誤當成一場競賽
                        self.db.drop_link(item.url)
                    return
                c = from_rules(item, title, text, bool(plan.name))
                if c is None and whole and self.db.known(item.url):  # 之前收過，照現在的內容不會再收
                    if from_rules(item, title, text, True) is None:
                        self.db.drop_link(item.url, dated=False)  # 網頁寫已截止或已不是競賽，不能一直顯示「截止日未確認」
                    else:
                        self.db.drop_link(item.url, unrelated=True)
                if c and self._keep(c, plan, text, p):
                    candidates.append((score(plan, c.name, text, c.domains), c, text))
                    for x in list_links(item.url, links or [])[:1]:
                        hinted[canonical(x.url)] = x.text
            except Exception:  # 網頁內容千奇百怪，一頁出錯不該讓整次搜尋失敗
                log.exception("整理 %s 失敗，略過這一頁", item.url)

        for row in ready:
            consider(*row)

        def read(item: RawItem) -> tuple[RawItem, str, str, bool, list[Link]] | None:
            if p.stop.is_set():
                return None  # 沒讀內容就存，會變成一堆「截止日未確認」
            try:
                title, text, links = net.open(item.url)
                self.db.save_page(item.url, title, text)
                return item, title or item.title, text, True, links
            except Exception as e:
                log.info("讀取 %s 失敗：%s", item.url, e)
                # 退回搜尋摘要。列表頁和它上面的連結沒有摘要，只憑幾個字看不出是不是競賽、是不是早就辦完，下次再讀
                return (item, item.title, item.text, False, []) if item.text or not (item.listing or item.via) else None

        def read_all(items: list[RawItem]) -> None:
            with ThreadPoolExecutor(8) as pool:
                for fut in as_completed([pool.submit(read, i) for i in items]):
                    if row := fut.result():
                        consider(*row)
                    p.done += 1

        read_all(todo)
        first = dict(listed)
        if first and not p.stop.is_set():
            p.message = "正在順著列表頁找個別競賽"
            rows, more = self._each(first, plan, found, FOLLOW_DAILY if p.daily else FOLLOW)
            p.total += len(more)
            for row in rows:
                consider(*row)
            read_all(more)
        if not p.stop.is_set():
            self._remember(first, [u for _, u, _ in back], {u: t for u, (t, _) in listed.items() if u not in first} | hinted)
        # 單看每一頁都沒寫「每年舉辦」，但同一競賽找到兩屆以上就是例行的。存下來，結束整理時會標註並清掉舊屆。
        for c, rank in self.db.siblings(plan.lapsed):
            self.db.save(c, p.run_id, rank)
            p.saved += 1
        for c, rank in self.db.undated(plan.lapsed):
            self.db.save(c, p.run_id, rank)
        self._look_back(plan, p)
        if plan.name and not p.saved:
            p.warnings.append(closed_note(plan.lapsed) or f"找不到名稱是「{plan.name}」的競賽。請確認名稱，或改用主題搜尋")
        elif plan.text and not plan.name:  # 「2026通訊大賽」像主題也像名稱；同名的那一場已截止就說明，不讓人以為漏掉
            # 已截止又看不出會再辦的，結束整理時會清掉，不算列在清單上。
            kept = {norm_name(c["name"]) for c in self.db.query(run=p.run_id, status="all") if c["recur"] or (c["deadline"] or "9") >= today.isoformat()}
            wanted = norm_name(plan.text)
            if wanted not in kept and (note := closed_note([x for x in plan.lapsed if norm_name(x[0].name) == wanted])):
                p.warnings.append(note)
        if p.stop.is_set() or not engine:
            return
        self._enrich(engine, candidates, plan, today, p)

    def _each(self, listed: dict, plan: Plan, found: dict, limit: int) -> tuple[list, list[RawItem]]:
        """從列表頁挑出個別競賽，回傳 (讀過的頁面, 要去讀的)。每個列表頁輪流取，才不會被連結最多的那一頁占滿。"""
        want = {*plan.domains, *plan.related}
        rows, queues, seen = [], [], set(found)
        for url in sorted(listed):
            new, old, source = [], [], "societies" if is_ours(url) else "web"
            for x in listed[url][1]:
                key = canonical(x.url)
                if key in seen or want and (about := classify(x.text)) and not want & set(about):
                    continue  # 這次已經看過，或連結文字就寫明是別的領域
                seen.add(key)
                item = RawItem(source, x.url, link_name(x.text), via=url)
                known = self.db.known(x.url)
                if hit := self.db.page(x.url, 3 if known else 30):  # 讀過又沒收錄的，用當時的內容再判斷就好
                    rows.append((item, hit[0] or x.text, hit[1], True))
                else:
                    (old if known else new).append(item)
            queues.append((new + old)[:PER_LIST])
        turns = [q[n] for n in range(PER_LIST) for q in queues if n < len(q)]
        return rows, turns[:limit]

    def _remember(self, listed: dict, asked: list[str], hinted: dict[str, str]) -> None:
        """記住列表頁，每日更新會輪流回去看。連續三次都沒有找到收錄的競賽就忘掉。"""
        if not listed and not hinted:  # 斷線時什麼都讀不到，不算
            return
        lists, today = self.db.get("lists"), date.today().toordinal()
        for url in {*listed, *(asked if listed else ())}:
            title, each = listed.get(url) or (lists[url][0], [])
            missed = lists[url][2] if url in lists else 0
            if any(self.db.known(x.url) for x in each):
                missed = 0
            elif not each or any(self.db.page(x.url, 30) for x in each):  # 網路不穩、上面的競賽一頁都沒讀到時，不算
                missed += 1
            if missed < 3:
                lists[url] = [title[:120], today, missed]
            else:
                lists.pop(url, None)
        for url, title in hinted.items():
            lists.setdefault(url, [title[:120], 0, 0])
        self.db.put("lists", dict(sorted(lists.items(), key=lambda x: (x[1][2], -x[1][1]))[:KEEP_LISTS]))

    def _look_back(self, plan: Plan, p: Progress) -> None:
        """頁面沒寫是否每年辦的已截止競賽，用名稱查前一年；查得到同名的前一屆，就是例行競賽。"""
        todo: dict[str, tuple[Contest, int, int]] = {}
        looked = {k: d for k, d in self.db.get("looked").items() if isinstance(d, int) and 0 <= date.today().toordinal() - d < LOOK_AGAIN}
        for c, rank in sorted(plan.lapsed, key=lambda x: (-x[1], -(x[0].deadline or date.min).toordinal())):
            key, year = self.db.edition_of(c.name)
            year = year or (c.deadline.year if c.deadline else None)
            if key and year and c.deadline and (date.today() - c.deadline).days <= KEEP_RECURRING and f"{key} {year}" not in looked and not self.db.known(c.url):
                todo.setdefault(key, (c, rank, year))
        for key, (c, rank, year) in list(todo.items())[:LOOK_BACK]:
            if p.stop.is_set():
                return
            p.message = f"正在確認「{c.name[:30]}」是否每年舉辦"
            title = re.sub(r"\s+", " ", re.sub(r"20\d\d\s*年?|1[01]\d\s*(?:學?年度?)", " ", c.name)).strip()
            titles = probe(f"{title} {year - 1}", "zh" if _CJK.search(title) else "en", self.cfg, attempts=2)
            if titles:  # 搜尋引擎沒回應的不算查過
                looked[f"{key} {year}"] = date.today().toordinal()
                self.db.put("looked", looked)
            for old in titles:
                k, y = self.db.edition_of(old)
                if k == key and y and y != year:
                    c.recur, c.recur_note = 2, f"找到另一屆「{clean_name(old)}」"
                    self.db.save(c, p.run_id, rank)
                    p.saved += 1
                    break

    def _keep(self, c: Contest | None, plan: Plan, text: str, p: Progress) -> bool:
        if c is None:
            return False
        if plan.region != "all" and c.region != plan.region:
            return False
        if plan.stem and plan.stem not in re.sub(r"[\W_]+", "", norm_name(c.name)):
            return False
        if plan.name and not plan.stem and not name_matches(plan.name, c.name):
            return False
        if plan.host and not from_host(plan, c, text):
            return False
        if plan.text and not plan.name and not plan.host and not plan.domains and not shares_words(plan.text, c.name):
            return False  # 看不出領域時，至少名稱要和需求有關
        if plan.domains and not set(c.domains) & {*plan.domains, *plan.related} and not any(k.lower() in c.name.lower() for k in plan.keywords):
            return False
        rank = score(plan, c.name, text, c.domains)
        # 過期的只留可能再辦的，讓人留意下一屆；其餘不收，清單才不會越積越多。
        if c.deadline and (date.today() - c.deadline).days > (KEEP_RECURRING if c.recur else KEEP_CLOSED):
            plan.lapsed.append((c, rank))
            return False
        self.db.save(c, p.run_id, rank)
        p.saved += 1
        return True

    def _enrich(self, engine: ai.Engine, candidates: list, plan: Plan, today: date, p: Progress) -> None:
        # 先處理相關度高、尚未截止的；沒有日期、名稱寫明是去年那一屆的也算結束了。
        ended = lambda c: c.deadline or (None if c.event_start or c.event_end else last_day(c.name))  # noqa: E731
        alive = [x for x in candidates if (ended(x[1]) or today) >= today]
        alive.sort(key=lambda x: -x[0])
        alive = balanced(alive, lambda x: x[1].region)
        # 整理過的直接用快取，不占名額；網頁內容有變的排在還沒整理過的後面。否則每天都在整理同一批，新發現的輪不到。
        key_of = lambda x: hashlib.sha256(f"v2|{engine.name}|{x[1].url}|{x[2]}".encode()).hexdigest()  # noqa: E731
        ready = [x for x in alive if self.db.cached_ai(key_of(x))]
        done = self.db.with_ai()
        todo = sorted((x for x in alive if not self.db.cached_ai(key_of(x))), key=lambda x: canonical(x[1].url) in done)
        batch = ready + todo[:self.cfg.ai_limit]
        p.phase, p.message, p.done, p.total = "analyzing", "AI 正在整理內容並核對截止日", 0, len(batch)
        failures = 0

        def one(row) -> None:
            nonlocal failures
            s, c, text = row
            if p.stop.is_set() or failures >= 3:
                return
            key = key_of(row)
            try:
                x = None
                if hit := self.db.cached_ai(key):
                    try:
                        x = ai.Extraction.model_validate_json(hit)
                    except ValueError:
                        pass  # 舊版留下的格式，重新整理一次
                if x is None:
                    x = ai.extract(engine, c.name, c.url, text, today.isoformat())
                    self.db.save_ai(key, x.model_dump_json())
            except ai.AIError as e:
                failures += 1
                if failures == 3:
                    p.warnings.append(f"AI 連續失敗，其餘競賽保留規則抽取的結果：{e}")
                return
            failures = 0
            try:
                if x.is_contest:
                    self.db.save(merge_ai(c, x, text), p.run_id, s)
                elif not looks_like_contest(c.name) and not (c.source == "bhuntr" and c.deadline):
                    # 標題本身就像競賽，或是競賽平台上寫明截止日的，不因小模型誤判而刪除。
                    self.db.drop_link(c.url)
            except Exception:
                log.exception("合併 %s 的 AI 結果失敗，保留規則整理的內容", c.url)

        with ThreadPoolExecutor(engine.workers) as pool:
            for fut in as_completed([pool.submit(one, r) for r in batch]):
                fut.result()
                p.done += 1
