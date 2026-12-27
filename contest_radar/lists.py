"""列表頁：本身不是一場競賽，但上面列著很多場。不收錄，順著連結去找每一場。"""
from __future__ import annotations

import re
from datetime import date
from urllib.parse import unquote, urlsplit

from .dates import last_day, latest_year, long_past
from .db import _BARE, _SPONSOR, _letters, clean_name, norm_name, topic_only
from .domains import has_contest_word, is_news, is_org_home, without_topics
from .net import Link, canonical
from .sources.web import _SKIP, social_of

# 搜尋結果頁與入口網站，不是單一競賽。
_INDEX = re.compile(r"^[\w\s-]{0,30}newsletter\s*$|^[^|｜–—-]*電子報\s*$|全文檢索|搜尋結果|新聞通訊社|search results", re.I)
# 排名頁、行事曆（「Advent Calendar」是連續出題的競賽，不算），以及別人在平台上測試用的假活動
_NO_NOTICE = re.compile(r"^\W*(?:standings|leaderboards?|scoreboards?|rankings?|排行榜|積分榜|計分板|排名)\s*(?:$|[|｜:：]|[–—-]\s)|"
                        r"\b(?<!advent )calendar\s*(?:(?:19|20)\d\d(?:\s*[-–/]\s*\d{2,4})?)?\s*(?:$|[|｜:：]|[–—-]\s)|"
                        r"^\W*(?:(?:hacks?|hackathon|contest|competition|challenge|event)\s+)?test(?:\s+(?:hacks?|hackathon|contest|competition|challenge|event))?\W*\d*\s*$", re.I)
_EXAM = re.compile(r"(?<![A-Za-z])(?:re-?)?exams?(?![A-Za-z])|補考|期[中末]考", re.I)
# 「Top 10 Hackathons」「黑客松.com」這類總整理，列的是很多場競賽。
_EVENTS = r"\b(?:competitions|hackathons|contests|quizzes|events)\b"
_ROUNDUP = re.compile(rf"^\W*(?:the\s+)?(?:top|best|upcoming|\d{{1,3}}\+?)\s(?!.*\b(?:competition|hackathon|contest|challenge)\b).*{_EVENTS}|{_EVENTS}.*\bcalendar\b|"
                      rf"{_EVENTS}\s*(?:,|&|and)\s*(?:\w+\s){{0,2}}{_EVENTS}|(?:競賽|比賽|黑客松)\S{{0,6}}(?:總整理|懶人包|一覽|行事曆|列表)|\b(?:competitions|challenges|contests|hackathons|prizes),\s+(?:\w+\s+){{0,2}}(?:competitions|challenges|contests|hackathons|prizes)\b|\blist of\b.{{0,80}}(?:competition|hackathon|contest)|{_EVENTS}\s+directory\b|\b(?:our|these)\s+(?:[\w-]+\s+){{0,4}}{_EVENTS}|(?:競賽|比賽|黑客松|賽事|赛事)\S{{0,3}}[聚整]合|\d\s*月\s*(?:黑客松|競賽|比賽)\s*(?:[—–|｜-]|$)|^\S+\.(?:com|org|net|io)\s+[·|–—-]", re.I)
_PORTAL = re.compile(r"(?:^|\s*[-–—|｜:：]\s*|\s)[^-–—|｜:：\s]*全球資訊網\s*$")


# 名稱只寫「某某共創平台」「Game Manual」的，是平台首頁或規則文件
_SITE_OR_FILE = re.compile(r"^[^|｜:：–—-]{2,24}(?:平[台臺]|入口網站?)\s*$|\b(?:manual|handbook|rulebook)\s*(?:v(?:ersion)?\s*[\d.]+)?\s*$", re.I)


def is_index(title: str) -> bool:
    """搜尋結果頁、入口網站、平台首頁、規則文件、排名頁、行事曆或考試。站名是「某某全球資訊網」的單一公告不算。"""
    if _NO_NOTICE.search(title) or _EXAM.search(title) and not has_contest_word(title):
        return True
    if _INDEX.search(title) or _ROUNDUP.search(title) or _SITE_OR_FILE.search(title) and not has_contest_word(title):
        return True
    m = _PORTAL.search(title)
    return bool(m) and (not has_contest_word(title[:m.start()]) or bool(re.search(r"(?:專區|資訊|訊息|列表|公告)\s*$", title[:m.start()])))


_PLURAL = re.compile(r"\b(?:competitions|hackathons|contests|challenges|quizzes|olympiads|tournaments|events)\b", re.I)
# 內文寫明列了很多場：「965 hackathons」「Browse upcoming …」「sorted by date」
_LISTED = re.compile(r"\b(?!(?:19|20)\d\d\b)\d[\d,]*\+?\s+(?:[\w&/-]+\s+){0,5}?(?:competitions|hackathons|contests|events)\b|\ball events\b|\b\d+ min read\b|"
                     r"\b(?:browse|discover|find|upcoming|sorted by|every)\b[^.\n]{0,50}\b(?:competitions|hackathons|contests|events|deadlines?|date)\b", re.I)
_CALENDAR = re.compile(r"行事曆|日曆|總整理|懶人包|彙整")
_CALENDAR_TEXT = re.compile(r"總整理|懶人包|整理自各|(?:競賽|比賽|黑客松|活動)(?:行事曆|彙整)")
# 「Major Hackathons in India Q4 2027」去掉這些字和領域字就什麼都不剩，沒有自己的名稱
_ORDINARY = re.compile(r"\b(?:upcoming|major|top|best|all|latest|new|current|online|free|worldwide|europe(?:an)?|asian?|african?|american?|ml|q[1-4]|(?:19|20)\d\d|"
                       r"(?:jan|feb|apr|aug|sept?|oct|nov|dec)[a-z]*|march|may|june?|july?)\b|\bin\s+[\w&.-]+|\bfor\s.*$", re.I)


_PAGE_WORDS = re.compile(r"\b(?:dates?|details?|deadlines?|schedule|registration|prizes?|cities|locations?|list|guide|home|upcoming|and|the)\b|[\W\d_]+", re.I)


def is_listing(title: str, text: str, url: str, dated: bool) -> bool:
    """彙整很多場競賽的頁面：標題是複數又沒有自己的名稱，或是平台、公司、協會列出好幾場的那一頁。"""
    parts = [s for s in re.split(r"\s*[|｜·•:：]\s*|\s+[-–—]\s+", title) if s.strip()]
    if _CALENDAR.search(title) and _CALENDAR_TEXT.search(text[:600]) and (topic_only(norm_name(parts[0])) or re.search(r"活動[、與及和]|研討會", parts[0])):
        return True
    many = [s for s in parts if _PLURAL.search(s)]
    page = re.fullmatch(r"(?:.*/)?(?!page/)([^/]+)/(?:page/)?\d{1,3}", urlsplit(url).path.strip("/"))
    if many and page and _letters(page[1].replace("-", " ")) == _letters(many[0]):  # 「Design Competitions」在 /design-competitions/2：分類列表的第幾頁
        return True
    guide = [s for s in parts if re.search(r"\bguide\b", s, re.I)]
    rest = [s for s in parts if s not in many + guide and _PAGE_WORDS.sub("", s)]
    if not many or any(latest_year(s) for s in rest):  # 「某某研討會 2027 · Competitions」講的是同一個活動
        return False
    listed = bool(guide or _LISTED.search(text[:600]))
    general = topic_only(re.sub(r"and$", "", re.sub(r"[\W\d_]+", "", _ORDINARY.sub(" ", many[0]).lower())).replace("events", "contests"))
    if general and listed:
        return True
    if any(has_contest_word(s) for s in rest):
        return False
    if general and not dated and not rest:
        return True
    path = urlsplit(url).path.strip("/")
    return not dated and not latest_year(title) and (listed or not path or bool(_PLURAL.search(path.rsplit("/", 1)[-1].replace("-", " "))))


def not_one(title: str, name: str, text: str, url: str, dated: bool) -> bool:
    """這一頁講的不是單一競賽。"""
    return is_index(title) or is_org_home(name, url, text) or is_listing(title, text, url, dated)


# ---- 順著連結找個別競賽 ----
_FILE = re.compile(r"\.(?:pdf|docx?|pptx?|xlsx?|od[ts]|zip|rar|7z|jpe?g|png|gif|webp|svg|mp[34]|ics)$", re.I)
# 表單、雲端硬碟、短網址，不是介紹競賽的網頁
_NO_PAGE = re.compile(r"(?:^|\.)(?:docs\.google\.com|drive\.google\.com|forms\.gle|wufoo\.com|surveycake\.com|dropbox\.com|goo\.gl|bit\.ly|reurl\.cc|lihi\d?\.(?:cc|com)|linktr\.ee)$")
_AWARD = re.compile(r"獎(?!學|助|勵|狀|品|金)|盃|第\s*\S{1,4}\s*屆|thon\b|\b(?:cup|prize|bowl)\b", re.I)
# 得獎、規則、表單、歷屆回顧、說明會，不是競賽本身
_ASIDE = re.compile(r"\b(?:winners?|winning|congrat\w*|results?|rules|score ?sheets?|judg(?:es?|ing)|forms?|templates?|archives?|past|previous|recap|gallery|photos?|sponsors?(?:hip)?|"
                    r"volunteers?|faqs?|newsletter|webinars?|workshops?|eligibility|questions?|committee|contact(?: us)?|for students? competitions)\b|"
                    # 表揚個人、會務、證照與獎學金，名稱帶「獎」「屆」但不是競賽
                    r"教授獎|教師獎|工程師獎|貢獻獎|學術獎|獎章|會士|傑出\S{0,4}青年|人選|遴選|理、?監事|會議紀錄|委員會|證照|考試|考場|科學營|獎學金|助學金|"
                    r"得獎|獲獎|入選|入圍|恭喜|名單|成果|花絮|評審|評分|常見問題|歷屆|歷年|表單|下載|檔案|說明會|講座|研習|工作坊|培訓", re.I)
_KEEPSAKE = re.compile(r"/[^/?#]*(?:highlights?|gallery|albums?)(?![a-z])", re.I)  # 活動花絮、相簿的網址
_PAGE_LABEL = re.compile(r"\b(?:how to|apply|eligib\w*|timeline|schedule|contact|about|partners?|overview|news|blog|home|log ?in|sign|team|more|read|register|registration|download)\b", re.I)
_MANY = r"(?:competitions|contests|challenges|hackathons)"
# 「Competitions」「競賽資訊」這種連結，連到的還是列表頁
_TO_LIST = re.compile(rf"\W*(?:(?:see|view|browse|explore|all|our|open|more|other|students?|upcoming|current|complete|full|list|of|and|the|global|international|national|about|for|collegiate)\W+)*"
                      rf"{_MANY}(?:\W+(?:{_MANY}|and|awards|prizes|events|for|students?|list|page|calendar))*\W*|"
                      r"(?:校外|校內|最新|學生|國際|全國|各項|各類|相關|其他|專業|活動|[/／、&與及和])*(?:競賽|比賽)(?:活動|相關)?(?:最新)?(?:資訊|訊息|公告|消息|快訊|專區|專欄|列表|一覽|網站|[布佈]告欄)?", re.I)
_SEGMENT = re.compile(r"\s*[|｜·•:：]\s*|\s+[-–—]\s+")
_ORG = re.compile(r"(?:學會|協會|公會|基金會|大學|學院|學系|系|研究所|中心|公司|委員會)$|\b(?:society|association|institut(?:e|ion)|university|college|department|foundation|council)\b", re.I)
_COMMON = re.compile(r"\b(?:the|and|for|with|from|news|home|official|website|student|students|team|national|international|annual|global|taiwan|open)\b|[\W\d_]+", re.I)
ENOUGH = 4    # 連到幾場不同的競賽才算列表頁


def names_contest(text: str) -> bool:
    return has_contest_word(text) or bool(_AWARD.search(text))


def contest_links(url: str, links: list[Link]) -> list[Link]:
    """頁面上連到個別競賽的連結。選單、檔案、表單、社群貼文、得獎報導、早就辦完的不算。"""
    here, year, out = canonical(url), date.today().year, {}
    own = {s for s in urlsplit(url).path.split("/") if s}
    for x in links:
        p = urlsplit(x.url)
        host = (p.hostname or "").lower()
        key = canonical(x.url)
        if not x.main or key == here or key in out or _FILE.search(p.path) or _NO_PAGE.search(host) or _SKIP.search(host) or social_of(x.url):
            continue
        if _TO_LIST.fullmatch(x.text) or _ASIDE.search(x.text) or _KEEPSAKE.search(p.path) or is_news(x.text) or is_index(x.text):
            continue
        path = [re.sub(r"[-_+.]+", " ", unquote(s)) for s in p.path.split("/") if s and s not in own]
        if not names_contest(x.text):  # 「xTech|Live」這種看不出來的，網址要寫明是競賽，而且講的是同一件事
            words = re.findall(r"[a-z]{4,}", x.text.lower())
            if _PAGE_LABEL.search(x.text) or not path or not names_contest(" ".join(path)) or not any(w in path[-1].lower() for w in words):
                continue
        years = [int(y) for s in path for y in re.findall(r"(?<!\d)20[12]\d(?!\d)", s)]
        if (said := last_day(x.text)) and long_past(said) or not said and years and max(years) < year - 1:
            continue
        out[key] = x
    return list(out.values())


def list_links(url: str, links: list[Link]) -> list[Link]:
    """同一個網站上「競賽資訊」「Student Competitions」這種列表頁，多半在選單裡。"""
    host, here = urlsplit(url).netloc, canonical(url)
    return [x for x in links if urlsplit(x.url).netloc == host and canonical(x.url) != here and _TO_LIST.fullmatch(x.text) and not _FILE.search(urlsplit(x.url).path)]


# 「Learn More about the 某某 Challenge about 某某」「某某 Challenge Details Here」：連結文字裡不是名稱的部分
_READ_MORE = re.compile(r"^(?:(?:learn|read|find out|see)\s+more|details)\s+(?:about\s+|on\s+)?(?:the\s+)?", re.I)
_CLICK_HERE = re.compile(r"(?<=\w)\s+(?:(?:details|information|info)?\s*(?:click\s+)?here|details|information|info)$", re.I)


def link_name(text: str) -> str:
    """連結文字裡的競賽名稱。"""
    rest = _READ_MORE.sub("", text)
    if rest != text:
        rest = re.split(r"\s+about\s+", rest, maxsplit=1, flags=re.I)[0]
    return _SPONSOR.sub("", _CLICK_HERE.sub("", rest)).strip()


def name_on_list(name: str, listed: str) -> str:
    """學會的網頁標題常只寫「Best Paper Contest」「AI | Qatar 2027」，列表上反而寫得清楚。"""
    listed = clean_name(link_name(listed))
    first = _SEGMENT.split(name)[0]
    unclear = not has_contest_word(name) or _BARE.fullmatch(first) and _letters(first) in _letters(listed)
    if unclear and has_contest_word(listed) and not _BARE.fullmatch(listed) and not _PLURAL.search(listed):
        year = latest_year(name)
        name = listed if not year or latest_year(listed) else f"{listed} {year}"
    return name


def with_org(name: str, org: str) -> str:
    """「Design Challenge」每個學會都有，補上是誰辦的。「Best Paper Contest | TMS」也改成單位在前，同一場才不會有兩種寫法。"""
    parts = [s.strip() for s in _SEGMENT.split(name) if s.strip()]
    if len(parts) == 2 and _letters(parts[1]) == _letters(org):
        name = parts[0]
    return name if _letters(org) in _letters(name) else f"{org} {name}"


def names_one(title: str) -> bool:
    """標題寫的是某一場競賽，不是「競賽資訊」「Competitions」。"""
    return any(names_contest(s) and not _TO_LIST.fullmatch(s) and not _PLURAL.search(s) for s in _SEGMENT.split(title) if s.strip())


def _family(text: str) -> set[str]:
    """名稱裡看得出是哪一家的字：「ZRO 2099 全國賽」的 zro。單位名稱不算。"""
    parts = [s for s in _SEGMENT.split(text) if s.strip() and not _ORG.search(s.strip())]
    words = _COMMON.sub(" ", " ".join(without_topics(s) for s in parts)).lower()
    return {w for w in re.findall(r"[a-z]{3,}", words) if not has_contest_word(w)}


def is_list(title: str, listed: str, text: str, url: str, each: list[Link], single: bool = False) -> bool:
    """這一頁是不是列表頁。listed 是搜尋結果或連結上寫的標題，each 是 contest_links() 找到的連結。

    single 代表是從列表頁的個別競賽連結來的：除非標題自己寫著是列表，否則旁邊列了幾場別的競賽都不算。
    """
    if not each:
        return False
    if is_index(title) or is_listing(title, text, url, False):
        return True
    if single or len(each) < ENOUGH or names_one(title) or names_one(listed):
        return False
    own = _family(title)  # 競賽官網連到自己的各個子頁，不是列表
    return sum(not own & _family(x.text) for x in each) >= ENOUGH
