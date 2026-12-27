"""從中英文公告擷取日期與截止日。原則：寧可留空也不猜。"""
from __future__ import annotations

import re
import unicodedata
from bisect import bisect_left, bisect_right
from dataclasses import dataclass, replace
from datetime import date, timedelta
from functools import lru_cache

_MONTHS = {m: i for i, m in enumerate(
    ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}
_MON = r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?"

_TH = r"(?:\s?(?:st|nd|rd|th)(?![A-Za-z]))?"
_DATE = re.compile(
    # 2027年1月15日、民國116年1月15日、本(116)年1月15日、2027/1/15、116.01.15
    r"(?<!\d)(?P<y>(?:19|20)\d{2}|1[0-3]\d)(?:\s*\)(?=\s*年))?\s*(?:年度?|[-/.])\s*(?P<m>1[0-2]|0?[1-9])\s*(?:月|[-/.])\s*(?P<d>3[01]|[12]\d|0?[1-9])(?!\d)\s*日?"
    # 2027 Jan 15、31/12/2026、12/31/2026、31.12.2026
    rf"|(?<!\d)(?P<y6>20\d{{2}})[ \-](?P<m6>{_MON})[ \-](?P<d6>3[01]|[12]\d|0?[1-9])(?!\d){_TH}(?!,?\s*20\d\d)"
    r"|(?<![\d/.\-])(?P<a7>\d{1,2})(?P<sep>[/.]|(?<=\d\d)-(?=\d\d-))(?P<b7>\d{1,2})(?P=sep)(?P<y7>20\d{2})(?![\d/])"
    rf"|(?<![A-Za-z])(?P<m2>{_MON})\s+(?P<d2>3[01]|[12]\d|0?[1-9])(?!\d){_TH}(?:(?:\s+\d{{1,2}}:\d{{2}}|\s*[-–—~]\s*(?P<to>3[01]|[12]\d|0?[1-9])(?!\d){_TH})?(?:\s*,\s*|\s+)(?P<y2>20\d{{2}}))?"
    rf"|(?<!\d)(?P<d3>3[01]|[12]\d|0?[1-9]){_TH}(?:\s+(?:of\s+)?|-)(?P<m3>{_MON})(?![A-Za-z])(?:(?:,?\s+|-)(?P<y3>20\d{{2}}))?"
    r"|(?<!\d)(?P<m4>1[0-2]|0?[1-9])\s*月\s*(?P<d4>3[01]|[12]\d|0?[1-9])(?:\s*日|(?=\s*[-–~至]\s*\d{1,2}\s*日))"
    r"|(?<![\d/.\-])(?P<m5>1[0-2]|0?[1-9])/(?P<d5>3[01]|[12]\d|0?[1-9])(?![\d/])",
    re.I)
_YEAR = re.compile(r"(?<!\d)(20[12]\d)(?!\d)|(?<!\d)(1[0-3]\d)\s*(?:年|學年|-\s*[12]\s*學期)")
_SCHOOL_YEAR = re.compile(r"(?<!\d)20([12]\d)\s*[-–—/]\s*([1-4]\d)(?![\d/.]|-\d)|(?<![A-Za-z])CY([12]\d)(?!\d)")  # 「2026–27」「CY27」

# (樣式, 權重)。權重越高越像「報名截止」。
_LABELS: tuple[tuple[re.Pattern[str], int], ...] = (
    (re.compile(r"(?:registrations?|applications?|submissions?|entries|entry (?:window|period)) open(?:s|ed)? [^.\n]{0,50}?\bclos(?:es?|ed)(?: on)?|(?:applications?|entries|submissions?|proposals?|registrations?) must be (?:received|submitted|completed) (?:by|before|no later than)", re.I), 6),
    (re.compile(r"作品收件\s*(?:收件中|尚未收件|已截止|即將截止)|報名截止|截止報名|报名截止|截止报名|報名期限|報名至|(?:registration|application|entry) (?:deadline|closes?|ends?)|(?:register|apply) (?:by|before|no later than)", re.I), 6),
    (re.compile(r"(?:報名|徵件|收件|投稿|徵稿|繳件|送件)的?最後(?:一天|一日|期限|日期)|最後(?:報名|徵件|收件|投稿|徵稿|繳件|送件)(?:日期?|期限|一天)"), 6),
    (re.compile(r"(?:報名|徵件|收件|投稿|徵稿|申請)(?:日期|時間|期間|期限|時程)|報名申請(?=\s*[:：])", re.I), 5),
    (re.compile(r"(?:徵件|收件|投稿|徵稿|繳件|送件|申請)(?:截止|至)|(?:作品|提案|企劃書?|計[畫劃]書|摘要|論文)(?:繳交|上傳|提交)(?:期限|截止|日期|時間)|proposal deadline|submissions?\s(?:\| ?)?(?:deadline|due|closes?|period)|deadline (?:for|to) (?:registration|submission|apply|submit)|(?:registration|application|entry) (?:period|window|dates?)|(?:open|accepted|extended) (?:until|till|through)|(?:registrations?|applications?|submissions?|entries) (?:is|are) (?:now )?open from|(?:last (?:day|date)|closing date) (?:to|for)|(?:applications?|entries|registrations?|submissions?|proposals?) (?:are |is )?(?:closes?|due)", re.I), 5),
    (re.compile(r"即日[起期]", re.I), 4),
    # 「Full Paper Submission:」「Paper and repository due: 」。Final、Camera-ready 是錄取之後才要交的
    (re.compile(r"^[^\w\n]{0,6}(?:full |initial |extended )?(?:(?:papers?|abstracts?|designs?|videos?)(?: (?:and|&) [a-z]+(?: [a-z]+)?)? due\b|(?:papers?|abstracts?|manuscripts?|proposals?|designs?|videos?) submissions?(?=\s*:))", re.I | re.M), 4),
    (re.compile(r"\baccept(?:s|ing|ed)?(?: \w+){0,3} (?:abstracts?|submissions?|entries|applications?|proposals?|registrations?|papers?) (?:through|until|till|up to)\b", re.I), 5),
    (re.compile(r"\b(?:proposals?|submissions?|entries|applications?|abstracts?|papers?|videos?|designs?|registrations?)\b[^.\n]{0,110}?\b(?:are|is|must be) due(?: (?:on|by|no later than))?", re.I), 3),
    (re.compile(r"截止|deadline|due date|closes? on", re.I), 3),
)
# 決賽、公布名單、活動當天等日期，都不是報名截止日。
_LATER_STAGE = re.compile(r"決賽|决赛|決選|决选|複賽|复赛|複選|第二階段|入圍|入围|得獎|获奖|獲獎|頒獎|颁奖|公布|結果公告|公告日期|揭曉|(?:比賽|競賽|活動|舉辦|评审|評審)(?:日期|時間|期間)|"
                          r"announce|shortlist|finalists?|winners?|awards? ceremony|(?:event|hackathon|competition|contest) dates?|(?<![A-Za-z])judging(?![A-Za-z])|(?<![A-Za-z])(?:finals?|final-round|stage (?:ii|2)|round (?:two|2))(?![A-Za-z])", re.I)
# 頁尾列出的其他競賽，日期與本頁無關。
_OTHERS = re.compile(r"(?<=\n)[^\S\n]*(?:其[他它](?:正在報名|正在报名|熱門|相關)?的?(?:競賽|比賽|賽事|赛事|比赛)|(?:相關|熱門|推薦|最新|更多)(?:的)?(?:競賽|比賽|賽事|活動|文章)|(?:相关|热门|推荐|更多)(?:赛事|比赛|活动)|延伸閱讀|你可能(?:也|會)[^\n]{0,12}|"
                     r"(?:related|other|similar|more)(?: (?:competition|contest|student|open|upcoming))? (?:contests?|competitions?|hackathons?|challenges?|events?|articles?|posts?|opportunities|scholarships)"
                     r"(?: (?:you|in|near|from|for)\b[^\n]{0,24})?|you (?:might|may) also (?:like|be interested in))(?:推薦|列表|一覽)?[^\S\n]*[:：>»→]*[^\S\n]*\n", re.I)
_CLOSED = re.compile(r"(?:報名|报名|徵件|投稿|賽事|赛事|活動|活动|競賽|竞赛|比賽|比赛|大賽|大赛|黑客松)(?:通道)?已(?:經|经)?(?:截止|結束|结束|關閉|关闭|落幕)|(?:狀態|状态)\s*:?\s*已(?:截止|結束|结束)|(?:registration|applications?)\s(?:for|to)\s[^.!?:;]{3,90}?\s(?:is|are|has|have)\s(?:now |been |officially )*closed|(?:registration|submissions?|entries|applications?)(?: (?:form|portal|period|window))? (?:is |are |has |have )?(?:now |been |officially )*closed|"
                     r"\bthis (?:event|hackathon|competition|contest|challenge) (?:has|is) (?:now |already )?(?:ended|over|closed|concluded)(?=\s*(?:[.!,;)\n]|$))", re.I)
_AFTER = re.compile(r"^\s*(?:[（(][^）)]{1,8}[）)])?\s*(?:(?:上午|下午|中午|晚上|凌晨)?\s*\d{1,2}\s*[:：時點]\s*\d{0,2}\s*分?)?\s*(?:23:59)?\s*(?:\((?:GMT|UTC|CST|TPE)\s*[+-]?\s*\d{0,2}(?::\d{2})?\)|\(台[灣北]時間\))?\s*(?:(?P<what>報名|徵件|收件|投稿)?截止|止(?!境)|(?:以|之)?前(?!往|瞻|言|\s*(?:公布|公告|通知|揭曉|寄|頒|匯))|為止)")
_RANGE = re.compile(r"^(?:\s*\d{1,2}:\d{2}(?::\d{2})?\s*UTC[+-]\d{1,2}:\d{2})?[\s（(）)一二三四五六日星期週周上下中正午早晚凌晨點整\d:：時分起,A-Za-z.+]{0,24}?(?:~|～|–|—|-|至|到|\bto\b|until|through|till)\s*", re.I)


# 「報名延長至 1 月 15 日」：延長後的日期取代原本的截止日。
_EXTENDED = re.compile(r"(?<!展覽)(?<!活動)(?<!計畫)(?<!展期)(?<!比賽)(?<!競賽)(?<!賽事)(?:延長|展延|延期|順延|延後|延(?=[至到]))(?:報名|收件|徵件|投稿|期限|時間|日期|截止|日)*\s*(?:至|到|為|:)|\bextended (?:to|until|till|through)|\bextended (?:registration |submission |application )?deadline\s*:?", re.I)
_ENTRY = re.compile(r"即日[起期]|enroll|報名|徵件|收件|繳件|投稿|送件|申請|截止|deadline|regist|submi|appl(?:y|ic)|entr(?:y|ies)|\bdue\b|closes?\b", re.I)
_SPAN = re.compile(r"\b(?:registration|applications?|submissions?)(?: (?:dates?|period|window))?\s*:?\s*$", re.I)
# 「8月28日(五)至9月17日(四)開放報名」：前面沒有標籤，期間寫完才說是報名
_SPAN_AFTER = re.compile(r"\s*(?:\([^)]{1,3}\))?\s*(?:止)?[,，]?\s*(?:開放|受理|接受)(?:線上|網路)?(?:報名|收件|徵件|投稿|申請)")
# 時程表的一列只寫「線上報名」，下一格是期間；或「開放線上報名：9月1日~9月23日」
_SPAN_ROW = re.compile(r"(?:^|\n)[^\S\n]*(?:\d{1,2}[.、]\s?)?(?:開放|受理)?(?:線上|網路|團隊|隊伍)?(?:報名|徵件|收件|投稿)(?:階段|作業)?[^\S\n]*[|｜:：]?\s{0,3}$")
_CLOSING_DAY = re.compile(r"\s*\((?:報名|徵件|收件|投稿|徵稿|申請)?截止(?:日期?)?\)")  # 「116年4月24日(收件截止日)」
_DAY = r"(?:mon|tues?|wed(?:nes)?|thu(?:rs)?|fri|sat(?:ur)?|sun)(?:day)?\b\.?"
_WHEN = re.compile(rf"\d{{1,2}}(?::\d{{2}})?\s*[ap]\.?m\.?|\([^()]{{0,24}}\)|\b(?:noon|midnight)\b|\b{_DAY},?", re.I)
# 「Submit a paper to … by March 13, 2027」「teams must send a video no later than 5 pm ET on Friday, March 5, 2027」
_BY = re.compile(rf"\b(?:by|before|no(?:t)? later than)\s+(?:\d{{1,2}}(?::\d{{2}})?\s*(?:[ap]\.?m\.?)?\s*)?(?:\(?(?-i:[A-Z]{{2,4}}T?)\)?\s*)?(?:on\s+)?(?:{_DAY},?\s*)?$", re.I)
_SEND = re.compile(r"\b(?:submit(?:ted)?|send|sent|e-?mail(?:ing|ed)?|upload(?:ed)?|register(?:ed)?|apply|enter|fill(?:ing|ed)? (?:out|in))\b", re.I)
_NOT_AN_ENTRY = re.compile(r"\b(?:questions?|receipts?|invoices?|reports?|refunds?|reimburse\w*|slides|payments?|comments?|feedback|selected|awardees?|recipients?)\b", re.I)
_SENTENCE = re.compile(r"\n|[!?;]\s|(?<!\bProf)(?<!\bDr)(?<!\bMr)(?<!\bMs)(?<!\bMrs)(?<!\bNo)\.\s+(?=[A-Z\d])")
# 「March 1, 2027 — Notify … of your intent／April 1, 2027 — Submit the full paper」：日期在前的時程表
_ROW = re.compile(r"\s*[-–—:|]\s*(?=[A-Z])")
# 「teams that register before February 1 will receive …」：早報名的好處，不是截止日
_PERK = re.compile(r"[^.\n]{0,12}\s(?:will |can |may )?(?:also )?(?:receive|get|earn|win|save|enjoy|qualify for|be entered|the (?:opportunity|chance)|a (?:free|discount)|free|discount)", re.I)
_WHO_ENTERS = re.compile(r"\b(?:that|who|which)\s+(?:register|apply|sign up|submit|enter)\b[^.\n]{0,40}$", re.I)
_TO_DO = re.compile(r"(?:please )?(?:submit|register|apply|upload|send|enter|(?:notify|inform|email)[^\n]{0,80}?\b(?:intent|intention|interest)|express interest|declare)\b(?![^.\n]{0,40}\b(?:opens?|begins?|starts?)\b)", re.I)
_EARLY = re.compile(r"早鳥|早鸟|early[- ]?bird", re.I)
_PRE = re.compile(r"pre-?registration", re.I)
_EXTRA_STEP = re.compile(r"\boptional pre-?registration", re.I)
_OPTIONAL = re.compile(r"\boptional[^\n.]{0,24}$", re.I)  # 「The optional pre-registration window closed on …」之後仍可報名
_EARLY_LABEL = re.compile(r"\bearly\b[^\n.。,;\d]{0,40}$", re.I)  # 「Early registration deadline: 」
_BEGINNING = re.compile(r"\b(?:begin|start|open|launch|commence)|開始|開放|啟動", re.I)
_BEGINNING_AFTER = re.compile(r"\s*(?:period\s+|window\s+)?(?:opens?\b|begins?\b|starts?\b|開始|開放|啟動)", re.I)
_NOT_ENTRY = re.compile(r"執行|計[畫劃]|活動|展|補助|課程|培訓|效期|有效|決賽|比賽|event|project|program", re.I)
_FULL = re.compile(r"額滿|名額有限")
# 補助申請、領獎單據的期限是給已參賽或得獎的人看的，不是報名截止。
_ADJOINS = re.compile(r"\s*(?:\([^)]{1,3}\))?\s*(?:\d{1,2}:\d{2})?\s*")
_CLOCK = r"(?:\s*(?:at\s+)?\d{1,2}(?::\d{2})?\s*(?:[ap]\.?m\.?)?(?:\s*[A-Z]{2,4}T?)?)?"
_DATE_FIRST = re.compile(r"\s*[:：]\s*(?:[^\s:：\d,，。]{0,6}|[A-Za-z ,&/-]{0,40})")
_ADJOINS_EN = re.compile(rf"\s*\(?(?:(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)[a-z]*\.?)?\)?{_CLOCK}\s*", re.I)
_OPENS = re.compile(rf"{_CLOCK}\s*(?:(?:registrations?|applications?|submissions?|entries)\s+)?opens?\b", re.I)
_SAME_MONTH = re.compile(r"\s*[-–—~]?\s*")
_ISSUED = re.compile(r"發[布佈]|更新|published|posted|updated", re.I)
_BEGINS = re.compile(r"(?:(?:開始|開放|啟動)(?:報名|徵件|收件|投稿|日期|時間|日)*\s*(?:\([^)\n]*\))?\s*[|:：]?\s*(?:自|從)?\s*|說明會[^\n。,，]{0,8})$")
_STARTS = re.compile(r"\s*(?:\([^)]{1,3}\))?\s*(?:(?:上午|下午|中午)?\s*\d{1,2}[:：時]\d{0,2}分?)?\s*(?:起(?!\s*(?:至|到|~|-))|開始|(?:through|until|till|to|onwards?)\b)")
# 「須至 116 年 9 月 30 日止維持在學身分」是參賽資格
_STATUS = re.compile(r"在學|學籍|學生身[分份]|年滿|未滿|出生|有效|效期")
_PAPERWORK = re.compile(r"單據|簽收|核銷|領獎|領取|領款|匯款|憑證|放棄領|完賽|參賽經費|授權|(?:更換|更改|變更|異動)(?:隊員|成員|組員|隊伍|團隊|指導|報名資料)|退費|退賽|取消報名")


@dataclass(frozen=True)
class Found:
    value: date
    start: int
    end: int
    sure: bool = True   # 原文寫了年份；False 是從前後文推得的


@dataclass(frozen=True)
class Deadline:
    value: date
    quote: str
    score: int = 0   # 5 以上代表原文明確寫著報名或收件截止


_DIGITS = {c: str(i) for i, c in enumerate("〇一二三四五六七八九")} | {"零": "0", "○": "0"}
_ZH_DATE = re.compile(r"([〇零○一二三四五六七八九]{3,4})\s*年\s*([一二三四五六七八九十]{1,2})\s*月\s*([一二三四五六七八九十]{1,3})\s*日")


def _zh_date(m: re.Match[str]) -> str:
    def small(s: str) -> int:
        tens, ten, ones = s.rpartition("十")
        return (int(_DIGITS.get(tens, "1")) * 10 if ten else 0) + int(_DIGITS.get(ones, "0"))
    return f"{''.join(_DIGITS[c] for c in m[1])}年{small(m[2])}月{small(m[3])}日"


MAX_TEXT = 120_000  # 一個「ﷺ」換成一般寫法是 18 個字，換完要再限制一次長度


# 從 Word 貼上的「2026／年／7／月／10／日」，每個字自成一行。空白的長度要有上限，否則一長串空白會很慢。
_PIECES = re.compile(r"[ \n]{0,3}\n[ \n]{0,3}(\d{1,4})[ \n]{1,4}(?=[年月日])")


@lru_cache(maxsize=16)  # 同一頁會依序找截止日、梯次、活動日期等，整理一次就好
def normalize(text: str) -> str:
    """全形轉半形、合併空白，「一一六年一月三十一日」改成數字。"""
    text = unicodedata.normalize("NFKC", text)[:MAX_TEXT]
    # 空白有二十幾種寫法，都要合併：下面的樣式遇到一長串空白會很慢，網頁可以藉此卡住整個搜尋。
    text = re.sub(r"(?:\n ?){3,}", "\n\n", re.sub(r"[^\S\n]+", " ", text.replace("**", "")))  # ** 是沒轉成粗體的記號
    text = _PIECES.sub(r"\1", text)
    return re.sub(r"(?:中華)?民國\s*(?=1\d\d\s*[年./-])", "", _ZH_DATE.sub(_zh_date, text))  # 「活動日期：民國115年…」標籤才會緊接日期


def main_part(text: str) -> str:
    """去掉頁尾「其他競賽」之後的內容。"""
    for m in _OTHERS.finditer(text):
        # 開頭的導覽列也會有「熱門競賽」；前面還沒出現日期或截止字樣就不是頁尾。
        if m.start() >= 200 or _DATE.search(text, 0, m.start()) or _CLOSED.search(text, 0, m.start()):
            return text[:m.start()]
    return text


def _later_stage(text: str, dates: list[Found], at: int) -> bool:
    """at 之前的那一小段（前一個日期或標點之後）是否在講決賽、公布名單等。"""
    k = bisect_right(dates, at, key=lambda f: f.end)
    begin = max(at - 30, 0, dates[k - 1].end if k else 0)
    return bool(_LATER_STAGE.search(re.split(r"[\n,，。;；、）]|\.\s", text[begin:at])[-1]))


_NOT_ALL = re.compile(r"早鳥|早鸟|梯次|early|[上前]一?[屆届]|去年|往[屆届]|第\s*[一二三四五\d]\s*(?:階段|阶段|場|场|輪|轮|波|期)|[初預预][賽赛]|previous|last year|"
                      r"workshop|webinar|session|volunteer|mentor|judge|sponsor|scholarship|grant|exhibit|booth|housing", re.I)


def says_closed(text: str) -> bool:
    """網頁開頭寫明報名已截止或已經結束。早鳥、某一梯次、上一屆，或志工、工作坊的報名截止不算。"""
    head = main_part(normalize(text))[:1500]
    return any(not _NOT_ALL.search(head[max(0, m.start() - 12):m.end()]) for m in _CLOSED.finditer(head))


# 「The Department will not hold a … competition for the 2025–2026 academic year」「今年停辦一次」
_PAUSED = re.compile(
    r"\b(?:will|does|did) not (?:hold|host|offer|run|organi[sz]e)\b[^.\n]{0,80}\b(?:competition|contest|challenge|prize|hackathon|round|edition)\b|"
    r"\bthere will (?:not be|be no) (?:(?!(?:fees?|costs?|charges?|limits?|for|in|to|of|on)\b)[\w–-]+\s+){0,4}(?:round|edition|competition|contest|challenge|hackathon)\b(?!\s+(?:fee|cost|charge))|"
    r"\b(?:competition|contest|challenge|prize|hackathon)\s+(?:has been|is|was|will be) (?:cancel+ed|discontinued|suspended|paused|retired)\b|"
    r"(?:競賽|比賽|大賽|黑客松|本屆|今年|本年度)[^。\n]{0,10}(?:停辦|暫停(?:辦理|舉辦)|取消(?:辦理|舉辦))", re.I)


def says_paused(text: str) -> bool:
    """寫明這一屆不辦。好幾年前停辦過一次的不算。"""
    text = main_part(normalize(text))
    for m in _PAUSED.finditer(text):
        year = latest_year(re.split(r"[.\n。]", text[max(0, m.start() - 60):m.start()])[-1] + re.split(r"[.\n。]", text[m.start():m.end() + 60])[0])
        if year and year >= date.today().year - 1 or not year and m.start() < 1500:
            return True
    return False


def _year(raw: str) -> int:
    n = int(raw)
    return n + 1911 if n < 200 else n


_UNSAID_CLOSE = re.compile(r"報名(?:截止|期限)(?:日期?|時間)?\s*[到至為:：]?\s*((?<!\d)\d{1,2}\s?[/月]\s?\d{1,2}(?![\d/]))")
_NOT_A_STAGE = re.compile(r"公告|發[布佈]|報名")
_STAGE_AFTER = re.compile(r"決賽|複賽|頒獎|上傳|繳交|提交|\bfinals?\b", re.I)


_KICKOFF = re.compile(r"開始|開放|啟動|受理|起跑")


def _carry_year(text: str, anchor: Found | None, pos: int, month: int, day: int, span: tuple[date, date] | None = None) -> int | None:
    if anchor is None or pos - anchor.end > 200:
        return None
    later = (month, day) > (anchor.value.month, anchor.value.day)
    if _RANGE.fullmatch(text[anchor.end:pos]):  # 「2026年10月1日至12月31日」是同一段期間；跨年的由 _range_end 補
        return anchor.value.year
    label = text[max(0, anchor.start - 15):anchor.start]
    event = re.search(r"決賽|活動|舉辦|舉行|頒獎|比賽|競賽|初賽|event|final|held", label, re.I)
    # 「程式上傳 2027/1/20 截止，報名截止 10/14」：報名在那個階段之前，不會是 2027 年 10 月
    if (month - anchor.value.month) * 30 + day - anchor.value.day > 183 and not _NOT_A_STAGE.search(label) and _STAGE_AFTER.search(text, max(0, anchor.start - 40), anchor.start):
        return None
    # 活動日之後才截止不合理，多半是前一年，無法確定就不猜。
    if later and event:
        return None
    # 「說明會 2026年12月20日，報名至1月15日止」是隔年的 1 月。開始報名、說明會之後才會截止；名稱寫明是哪一屆的，也不會在那一屆之前。
    year, gap = anchor.value.year, (anchor.value.month - month) * 30 + anchor.value.day - day
    if not later and (not event or re.search(r"說明會|公告|發[布佈]|報名", label)):
        begins = _KICKOFF.search(label) or re.match(r"\s*(?:\([^)]{1,3}\))?\s*(?:起|開始|開放)", text[anchor.end:anchor.end + 12])
        early = span and (year, month, day) < span[0].timetuple()[:3] and span[0] <= anchor.value
        if gap > (45 if begins else 60 if "說明會" in label or early else 183) and not (span and (year + 1, month, day) > span[1].timetuple()[:3]):
            return year + 1
    return year


_POSTED = re.compile(r"(?:發[布佈]|公告|張貼|刊登|上稿|posted|published)\s*(?:日期|時間|日|on|date)?\s*[:：]?\s*$", re.I)
# 「得獎名單公告 2026-11-04」是公布成績的日期，不是網頁的發布日
_RESULTS = re.compile(r"(?:得獎|獲獎|入圍|入選|錄取|晉級|名單|結果|成績|審核|試題|初選|複選)[^\n。;；]{0,6}$")
_URL_DAY = re.compile(r"/(20[12]\d)[-/]?(0[1-9]|1[0-2])[-/]?(0[1-9]|[12]\d|3[01])")


_DAY_LINE = re.compile(r"\s*(?:(?:20\d\d|1[01]\d)\s*[./年-]\s*\d{1,2}\s*[./月-]\s*\d{1,2}\s*日?|[A-Z][a-z]{2,8}\.? \d{1,2}, 20\d\d|\d{1,2} [A-Z][a-z]{2,8}\.? 20\d\d)\s*")


def _next_to(title: str, head: str) -> list[date]:
    """公告系統常把日期單獨放在標題的上一兩行或下一兩行，不寫「發布日期」。

    整行就是標題（頁面標題常再加上「– 某某學系」）、而且頁面上沒有別的日期，才看得出是這一頁的；首頁「最新消息」裡各則新聞的日子不算。
    """
    title, lines = normalize(title).strip(), [s.strip() for s in head.split("\n") if s.strip()]
    if len(title) < 6 or len({s for s in lines if _DAY_LINE.fullmatch(s)}) > 2:
        return []
    same = lambda s: title in s and len(s) <= 2 * len(title) + 8 or s in title and len(title) <= 2 * len(s) + 8  # noqa: E731
    near = [x for i, s in enumerate(lines) if same(s) for x in lines[max(0, i - 2):i + 3] if _DAY_LINE.fullmatch(x)]
    return [f.value for x in near for f in find_dates(x)]


def published(text: str, url: str = "", title: str = "") -> date | None:
    """網頁的發布日期：開頭標示的「發布日期」、標題旁邊單獨一行的日期，或網址裡的日期。"""
    head = normalize(text)[:1500]
    if (first := next(iter(find_dates(head)), None)) and first.start <= 1 and re.match(r"\s*·\s", head[first.end:]):  # 搜尋引擎在摘要最前面附上的日期
        return first.value if first.value <= date.today() else None
    days = [f.value for f in find_dates(head) if (m := _POSTED.search(head, max(0, f.start - 20), f.start)) and not _RESULTS.search(head, max(0, m.start() - 12), m.start())]
    days = days or _next_to(title, head)
    if not days and (m := _URL_DAY.search(url)):
        try:
            days = [date(int(m[1]), int(m[2]), int(m[3]))]
        except ValueError:
            pass
    return days[0] if days and days[0] <= date.today() else None


def reported(text: str, url: str = "") -> date | None:
    """賽後新聞是哪一天的：有標示刊登日就用，沒有就用開頭第一個完整日期。"""
    head = normalize(text)[:600]
    return published(text, url) or next((f.value for f in find_dates(head) if f.value <= date.today() and re.match(r"\D*(?:19|20)\d\d|\D*1[01]\d\s*年", head[f.start:f.end])), None)


def opening_day(text: str, url: str = "") -> date | None:
    """新聞說競賽今天登場：活動日就是刊登的那一天。"""
    return reported(text, url) if _TODAY.search(normalize(text)[:3000]) else None


def _year_after(since: date, month: int, day: int) -> int:
    """公告裡沒寫年份的日期，是發布後第一次遇到的那一天；發布前兩個月內的仍算同一年。"""
    try:
        return since.year if date(since.year, month, day) >= since - timedelta(days=60) else since.year + 1
    except ValueError:
        return since.year


def _parts(m: re.Match[str]) -> tuple[int | None, int, int] | None:
    """日期的年（沒寫就是 None）、月、日；分不出哪個是月、哪個是日時回傳 None。"""
    g = m.groupdict()
    if g["y"]:
        return _year(g["y"]), int(g["m"]), int(g["d"])
    if g["y6"]:
        return int(g["y6"]), _MONTHS[g["m6"][:3].lower()], int(g["d6"])
    if g["y7"]:
        a, b = int(g["a7"]), int(g["b7"])
        if a <= 12 and b <= 12 and a != b:
            return None  # 01/02/2027 分不出是一月二日還是二月一日，不猜
        return (int(g["y7"]), b, a) if a > 12 else (int(g["y7"]), a, b)
    for y, mo, d in (("y2", "m2", "d2"), ("y3", "m3", "d3")):
        if g[mo]:
            return int(g[y]) if g[y] else None, _MONTHS[g[mo][:3].lower()], int(g[d])
    return (None, int(g["m4"]), int(g["d4"])) if g["m4"] else (None, int(g["m5"]), int(g["d5"]))


_TO = re.compile(r"\s*(?:\([^)]{1,3}\))?\s*(?:[-–—~～至到]|to|through|until)\s*", re.I)


def _year_ahead(text: str, m: re.Match[str], nxt: re.Match[str] | None, month: int, day: int) -> int | None:
    """「Dec 8 - Dec 28, 2026」「12月1日至2027年1月31日」：年份只寫在期間的結尾。"""
    if nxt is None or not _TO.fullmatch(text, m.end(), nxt.start()) or not (end := _parts(nxt)) or not end[0]:
        return None
    return end[0] - ((month, day) > end[1:])


_WEEK = {c: i for i, c in enumerate("一二三四五六日")} | {"天": 6} | {d: i for i, d in enumerate(("mon", "tue", "wed", "thu", "fri", "sat", "sun"))}
_WEEK_NAME = r"(mon|tue|wed|thu|fri|sat|sun)(?:s|nes|rs|ur)?(?:day)?"
_WEEK_AFTER = re.compile(rf"\s*[(（]\s*(?:(?:星期|週|周|禮拜)?\s*([一二三四五六日天])|{_WEEK_NAME}\.?)\s*[)）]|[^\S\n]*(?:星期|週|周|禮拜)([一二三四五六日天])", re.I)
_WEEK_BEFORE = re.compile(rf"\b{_WEEK_NAME}\b\.?,?[^\S\n]*(?:the[^\S\n]+)?$", re.I)


def _year_by_weekday(text: str, m: re.Match[str], month: int, day: int, newest: int | None) -> int | None:
    """「報名至 12/7 (一)」：頁面提到的最新年份或前一年裡，哪一年的這一天是星期一。都不是就不猜（主辦偶爾會寫錯）。"""
    if not newest:  # 先看這個：整頁沒寫年份時，不必對每個日期都找一次星期
        return None
    w = _WEEK_AFTER.match(text, m.end()) or _WEEK_BEFORE.search(text[max(0, m.start() - 16):m.start()])
    if not w:
        return None
    want = _WEEK[next(g for g in w.groups() if g).lower()]
    for y in (newest, newest - 1):
        try:
            if date(y, month, day).weekday() == want:
                return y
        except ValueError:
            pass
    return None


@lru_cache(maxsize=4)  # 同一頁會用不同的預設年份解析好幾次，原文寫的日期找一次就好
def _written(text: str) -> tuple[tuple[re.Match[str], int | None, int, int, int | None], ...]:
    """原文裡的每個日期：(比對結果, 寫明的年份, 月, 日, 從星期幾推得的年份)。"""
    hits = list(_DATE.finditer(text))
    newest = latest_year(text)
    rows = []
    for m, nxt in zip(hits, [*hits[1:], None]):
        if parts := _parts(m):
            y, mo, d = parts
            y = y or _year_ahead(text, m, nxt, mo, d)
            rows.append((m, y, mo, d, None if y else _year_by_weekday(text, m, mo, d, newest)))
    return tuple(rows)


def undate(text: str) -> str:
    """拿掉完整或只寫月日的日期。「2026-12-20 某某競賽開始報名」的 2026 是消息的日期，不是競賽的年份。"""
    return _DATE.sub("|", text)


def find_dates(text: str, default_year: int | None = None, since: date | None = None, span: tuple[date, date] | None = None) -> list[Found]:
    """找出所有日期。

    沒寫年份時，只沿用前文 200 字內「完整日期」的年份。競賽名稱裡的年份不算數：
    「2027 某某競賽 報名11月13日截止」通常指 2026 年 11 月。
    仍無法判斷時使用 default_year，沒有給就略過。span 是名稱寫明的那一屆落在哪段期間（見 edition）。
    """
    out: list[Found] = []
    unsaid: list[tuple[int, int, int, int]] = []  # (月, 日, 起, 迄)：看不出是哪一年
    anchor: Found | None = None
    for m, y, mo, d, by_week in _written(text):
        sure = bool(y)
        if since and anchor and _RANGE.fullmatch(text[anchor.end:m.start()]):  # 「115年4月15日至6月5日」是同一段期間
            y = y or anchor.value.year
        y = y or by_week
        if not y and since:
            y = _year_after(since, mo, d)
            if span and (y, mo, d) > max(span[1], since + timedelta(days=240)).timetuple()[:3]:  # 十二月才發布、寫「10月15日截止」：是兩個月前，不是下一屆的十月
                y -= 1
        elif not y and not (y := _carry_year(text, anchor, m.start(), mo, d, span)) and default_year:
            # 「115 學年度」的 1 到 7 月是 2027 年；開學前就公告的才是 2026 年
            y = default_year + bool(span and (default_year, mo, d) < span[0].timetuple()[:3] and span[0] <= date.today())
        if not y:
            unsaid.append((mo, d, m.start(), m.end()))
            continue
        try:
            found = Found(date(y, mo, d), m.start(), m.end(), sure)
        except ValueError:
            continue
        if m["to"] and int(m["to"]) > d:  # 「Feb 12-13, 2027」是兩個日期
            try:
                out += [Found(found.value, m.start(), m.end("to") - len(m["to"]) - 1), Found(date(y, mo, int(m["to"])), m.start("to"), m.end())]
                anchor = out[-1]
                continue
            except ValueError:
                pass
        out.append(found)
        if found.sure:
            anchor = found
    if since:  # 依發布日期推得的年份已經可靠，不受同頁提到的往年日期影響
        return out
    # 「報名至 2026/12/31，初賽交件 2027/01/15 …（12/31 截止）」：同一天在別處寫過年份，以寫明的為準。
    years: dict[tuple[int, int], set[int]] = {}
    for f in out:
        if f.sure:
            years.setdefault((f.value.month, f.value.day), set()).add(f.value.year)
    # 標題寫「8 月 3 日報名截止」，下面的時程表才有「2026 年 08 月 03 日」
    out += [Found(date(next(iter(ys)), mo, d), a, b) for mo, d, a, b in unsaid if len(ys := years.get((mo, d), set())) == 1]
    out.sort(key=lambda f: f.start)
    for mo, d, a, b in unsaid:  # 期間的另一端跟著同一年：「徵件時間:4月10日 – 7月10日」
        k = bisect_left(out, a, key=lambda f: f.start)
        if k < len(out) and out[k].start == a:
            continue
        if k and _TO.fullmatch(text, out[k - 1].end, a):
            near = out[k - 1].value
            y = near.year + ((mo, d) < (near.month, near.day))
        elif k < len(out) and _TO.fullmatch(text, b, out[k].start):
            near = out[k].value
            y = near.year - ((mo, d) > (near.month, near.day))
        else:
            continue
        try:
            out.insert(k, Found(date(y, mo, d), a, b))
        except ValueError:
            pass
    return [replace(f, value=f.value.replace(year=next(iter(ys)))) if not f.sure and len(ys := years.get((f.value.month, f.value.day), set())) == 1 else f for f in out]


_DAY_END = re.compile(r"\s*(?:\([^)]{1,3}\))?\s*(?:[~～–—-]|至|到)\s*(3[01]|[12]\d|0?[1-9])\s*日")


_SHORT_END = re.compile(r"\s*(?:\([^)]{1,3}\))?\s*[~～–—-]\s*(1[0-2]|0?[1-9])\.(3[01]|[12]\d|0?[1-9])(?![\d.])(?!\s*[萬元%])")


def _range_end(text: str, dates: list[Found], i: int) -> Found:
    """若 dates[i] 是區間起點，回傳區間終點。跨年但沒寫年份的終點會補到隔年。"""
    # 「3月1日~31日」：終點只寫日。
    if (m := _DAY_END.match(text, dates[i].end)) and int(m[1]) > dates[i].value.day:
        try:
            return Found(dates[i].value.replace(day=int(m[1])), dates[i].start, m.end())
        except ValueError:
            pass
    if m := _SHORT_END.match(text, dates[i].end):  # 「2026.12.01 – 01.31」
        for y in (dates[i].value.year, dates[i].value.year + 1):
            try:
                if (end := date(y, int(m[1]), int(m[2]))) >= dates[i].value:
                    return Found(end, dates[i].start, m.end())
            except ValueError:
                pass
    if i + 1 < len(dates):
        cur, nxt = dates[i], dates[i + 1]
        m = _RANGE.match(text[cur.end:nxt.start])  # 只看兩個日期之間，否則會把「2022-10-17」裡的橫線當成「至」
        if m and cur.end + m.end() >= nxt.start - 6 and nxt.start - cur.end < 40:
            if nxt.value < cur.value:  # 跨年沒寫年份，或主辦忘了改年份（114年11月24日至112年12月12日）
                for y in (cur.value.year, cur.value.year + 1):
                    try:
                        if (end := nxt.value.replace(year=y)) >= cur.value:
                            return Found(end, nxt.start, nxt.end)
                    except ValueError:
                        pass
            return nxt
    return dates[i]


def find_deadline(text: str, default_year: int | None = None, since: date | None = None, span: tuple[date, date] | None = None) -> Deadline | None:
    """找最像報名截止日的日期，連同原文片段。"""
    text = _CLOSED_THEN_DATE.sub(lambda m: " " * len(m[0]), main_part(normalize(text)))
    dates = find_dates(text, default_year, since, span)
    # 「報名時間: 2026-08-29 ~ 2026-08-29」起訖相同，多半是平台自動帶入的張貼日。
    same = {i for i, (a, b) in enumerate(zip(dates, dates[1:])) if a.value == b.value and re.fullmatch(r"\s*[~～-]\s*", text[a.end:b.start])}
    dates = [f for i, f in enumerate(dates) if i not in same and i - 1 not in same]
    if not dates:
        return None
    best: tuple[int, int, Found, int] | None = None  # (權重, -位置, 日期, 片段起點)
    extra = _EXTRA_STEP.search(text)  # 事先登記可做可不做，錯過了仍可參加

    every: list[tuple[int, int, Found, int]] = []

    def offer(score: int, f: Found, begin: int, later: bool = False, first: bool = False) -> None:
        nonlocal best
        if _OPTIONAL.search(text[max(0, begin - 30):begin]) or extra and _PRE.search(text[max(0, begin - 80):f.start]):
            return
        if not first and (_EARLY.search(text[max(0, f.start - 14):f.start]) or _EARLY_LABEL.search(text[max(0, f.start - 48):f.start])) or re.match(r"[ :：]*(?:早鳥|早鸟|early\b)", text[f.end:f.end + 16], re.I):
            score = min(score, 3)  # 早鳥之後仍可報名，有其他截止日就用其他的
        cand = (score, begin if later else -begin, f, begin)  # 延長兩次時以後面那次為準
        every.append(cand)
        if best is None or cand[:2] > best[:2]:
            best = cand

    def stage(at: int) -> int:
        return -7 if _later_stage(text, dates, at) else 0

    def paperwork(f: Found) -> bool:
        return bool(_PAPERWORK.search(text[max(0, f.start - 40):f.start].split("。")[-1] + "\n" + text[f.end:f.end + 60].split("。")[0]))

    def perk(f: Found) -> bool:
        return bool(_PERK.match(text, f.end) and _WHO_ENTERS.search(text[max(0, f.start - 70):f.start]))

    def closes_here(f: Found, end: int) -> bool:
        """「3月13日報名截止」的截止屬於前面的日期；「開始報名｜4月27日 報名截止｜8月3日」則屬於後面的。"""
        return not (re.match(r"\s*(?:日期|時間|期限|日)?\s*[:：|]", text[end:end + 8]) or _BEGINS.search(text[max(0, f.start - 24):f.start]))

    def near(m: re.Match[str]) -> tuple[Found | None, int | None]:
        """標籤前面最近的日期，與後面第一個日期的位置。"""
        k = bisect_right(dates, m.start(), key=lambda f: f.end)
        i = bisect_left(dates, m.end(), key=lambda f: f.start)
        return dates[k - 1] if k else None, i if i < len(dates) else None

    for m in _EXTENDED.finditer(text):
        before, i = near(m)
        # 英文會先寫出競賽全名：「The submission deadline for the 某某 Challenge has been extended to …」
        about = re.split(r"[。\n]|[a-z)]\. ", text[max(0, m.start() - (120 if m[0].isascii() else 40)):m.start()])[-1] + m[0]
        if before and not text[before.end:m.start()].strip(" \n,，("):  # 「報名截止到／10/14／延長到11/04」：說明在前一個日期的前面
            about += text[max(0, before.start - 16):before.start]
        if i is not None and dates[i].start - m.end() <= 12 and _ENTRY.search(about):
            offer(9 + stage(m.start()), _range_end(text, dates, i), m.start(), later=True)
    for i, f in enumerate(dates):
        if (end := _range_end(text, dates, i)).value != f.value and (_SPAN.search(lead := text[max(0, f.start - 30):f.start]) or _SPAN_ROW.search(lead) or _SPAN_AFTER.match(text, end.end)):
            offer(5, end, f.start)
        if _CLOSING_DAY.match(text, f.end):
            offer(6 + stage(f.start), f, max(0, f.start - 12))
    for pat, weight in _LABELS:
        for m in pat.finditer(text):
            before, after = near(m)
            if "截止" in m[0] and before and _ADJOINS.fullmatch(text[before.end:m.start()]) and closes_here(before, m.end()):
                continue  # 「3月13日報名截止」說的是前面那個日期，由下方處理
            if "最後" in m[0] and before and re.fullmatch(r"\s?(?:\([^)]{1,3}\))?\s?[為是]\s?", text[before.end:m.start()]):
                offer(weight + stage(m.start()), before, before.start)  # 「3月5日為報名最後一天，3月20日公布」
                continue
            if before and _DATE_FIRST.fullmatch(text[before.end:m.start()]) and (after is None or re.match(r"(?:\s*[-–~]\s*\d+)?(?:,?\s*20\d\d)?\s*[:：]", text[dates[after].end:dates[after].end + 16])):
                if not (_BEGINNING.search(text[before.end:m.start()]) or _BEGINNING.search(m[0]) or _BEGINNING_AFTER.match(text[m.end():m.end() + 24])):  # 「10.1：開始報名」是起日
                    offer(weight + stage(m.start()), before, before.start, first=True)  # 「4.30：正式報名截止 7.23：開幕」整串都是日期在前
                continue
            if before and re.search(r"deadline|closes?|ends?|due", m[0], re.I) and not text[m.end():m.end() + 1].isalpha() and (
                    "\n" in (gap := text[before.end:m.start()]) and _ADJOINS_EN.fullmatch(gap) or re.fullmatch(r"\s*[-–—|]\s*", gap)) and (
                    after is None or dates[after].start - m.end() > 40 or not text[m.end():dates[after].start].strip()
                    and _SAME_MONTH.fullmatch(text[dates[after].end:dates[after + 1].start] if after + 1 < len(dates) else "x")):
                # 「Dec 27 2026 Sun／Registration Deadline／Feb 12-13 2027／Hack Day」是日期在前、說明在後的時程表；也有寫成「Jan 15, 2027 - Registration Closes」的
                offer(weight + stage(m.start()), before, before.start)
                continue
            if after is None or dates[after].start - m.end() > 90:
                continue
            f = dates[after]
            if perk(f):
                continue
            between = text[m.end():f.start]
            if len(_WHEN.sub("", between)) > 40:  # 「is 1:00 pm (eastern time, US) on Wednesday,」的時刻與星期不算
                continue
            if "。" in between or _ISSUED.search(between) or _LATER_STAGE.search(between) or _DATE.search(between) or _FULL.search(between):
                continue  # 中間隔著別的項目或沒寫年份的日期，這個日期不屬於這個標籤
            end = _range_end(text, dates, after)
            if end is f and (_STARTS.match(text[f.end:f.end + 24]) or re.search(r"\bopen(?:s|ed|ing)?\b", between, re.I)):
                continue  # 「10月1日起」「opens on Oct 1」只寫了開始日
            if re.search(r"dates?|period|window", m[0], re.I) and _OPENS.match(text, f.end):
                continue  # 「Registration Dates／Aug 10, 2026／Registration Opens」
            colon = 1 if re.match(r"\s*[:：]", text[m.end():m.end() + 3]) else 0
            offer(weight + colon + stage(m.start()), end, m.start())
    for f in dates:
        if not _BY.search(text[max(0, f.start - 48):f.start]) or perk(f):
            continue
        said = _SENTENCE.split(text[max(0, f.start - 240):f.start])[-1]
        if _SEND.search(said) and not _LATER_STAGE.search(said) and not _NOT_AN_ENTRY.search(said):
            offer(3, f, max(0, f.start - 24))
    rows = [f for f in dates if _ROW.match(text, f.end)]
    for a, b in zip(rows, rows[1:]):
        if 0 < b.start - a.end < 400 and a.value < b.value:  # 由早到晚才是時程表；新聞列表是由新到舊
            for f in (a, b):
                if _TO_DO.match(text, _ROW.match(text, f.end).end()):
                    offer(4, f, f.start)
    for f in dates:
        if m := _AFTER.match(text[f.end:f.end + 40]):
            if paperwork(f):
                continue
            if m["what"] and not closes_here(f, f.end + m.end()):
                continue
            boost = 6 if m["what"] or re.search(r"報名|徵件|收件|投稿|申請|送審", text[max(0, f.start - 25):f.start]) or "前" in m[0] and re.match(r"[^\n。,，]{0,10}(?:報名|徵件|投稿|繳件|收件|申請)", text[f.end + m.end():f.end + m.end() + 16]) else 4
            clause = re.split(r"[\n。;,，]", text[max(0, f.start - 25):f.start])[-1] + re.split(r"[\n。;,，]", text[f.end + m.end():f.end + m.end() + 12])[0]
            if boost == 4 and _STATUS.search(clause):
                continue
            offer(boost + stage(f.start), f, max(0, f.start - 12))
    if best is None or best[0] <= 0:
        return None
    if best[0] < 5 and any((k := bisect_left(dates, m.start(1), key=lambda f: f.start)) == len(dates) or dates[k].start > m.end() for m in _UNSAID_CLOSE.finditer(text)):
        return None  # 寫了「報名截止 10/14」但看不出年份時，不能拿「程式上傳截止 2027/1/27」頂替
    # 同一頁寫了好幾屆：以最新一屆為準。旁邊寫著競賽名稱的，可能是公告列表上的另一場，不採用。
    newer = [c for c in every if c[0] >= best[0] - 1 and c[0] > 0 and c[2].sure and (c[2].value - best[2].value).days > 300
             and not _NAMED_NEAR.search(text[max(0, min(c[3], c[2].start) - 40):c[2].end])]
    if newer:
        top = max(c[2].value.year for c in newer)
        best = max((c for c in newer if c[2].value.year == top), key=lambda c: c[:2])
    f, begin = best[2], best[3]
    # 主辦沿用去年的網頁時，常有一處忘了改年份；同一天另有隔年的寫法就以隔年為準。
    # 那個日期本身也要在講報名，「計畫執行期間：1月1日至12月31日」不算。
    if fixed := next((x for x in dates if x.sure and (x.value.year, x.value.month, x.value.day) == (f.value.year + 1, f.value.month, f.value.day)
                      and (_AFTER.match(text[x.end:x.end + 40]) or _ENTRY.search(text[max(0, x.start - 60):x.end + 12]) and not _NOT_ENTRY.search(text[max(0, x.start - 40):x.start].split("\n")[-1]))), None):
        f, begin = fixed, max(0, fixed.start - 20)
    quote = text[max(0, min(begin, f.start)):f.end + 12]
    return Deadline(f.value, re.sub(r"\s+", " ", quote).strip(), best[0])


def deadline_hint(text: str) -> str:
    """原文有截止日但沒寫年份時，回傳原文片段供使用者自行判斷。"""
    found = find_deadline(text, default_year=2000)
    return found.quote[:80] if found else ""


def _squash(s: str) -> str:
    return re.sub(r"\s+", "", normalize(s)).lower()


def verify_quote(value: str | None, quote: str | None, text: str) -> Deadline | None:
    """AI 給的日期只有在原文片段確實存在、且程式從原文解析得到同一天時才採信。"""
    if not value or not quote or len(_squash(quote)) < 4:
        return None
    try:
        want = date.fromisoformat(value)
    except ValueError:
        return None
    sq = _squash(quote)
    if sq not in _squash(text):
        return None
    norm = main_part(normalize(text))
    dates = find_dates(norm)
    for f in dates:
        if f.value == want and _squash(norm[f.start:f.end]) in sq and not _later_stage(norm, dates, f.start):
            return Deadline(want, re.sub(r"\s+", " ", normalize(quote)).strip()[:160])
    return None


def cut_by_rules(value: str, quote: str, text: str) -> bool:
    """這段引文是不是 find_deadline 剪下來的（剪到日期後 12 個字）；AI 給的引文長短不一。"""
    norm = main_part(normalize(text))
    return any(f.value.isoformat() == value and quote.endswith(re.sub(r"\s+", " ", norm[f.start:f.end + 12]).strip()) for f in find_dates(norm))


def latest_year(text: str) -> int | None:
    text = normalize(text)
    years = [_year(a or b) for a, b in _YEAR.findall(text)]
    years += [2000 + int(c or b) for a, b, c in _SCHOOL_YEAR.findall(text) if c or int(b) == int(a) + 1]  # 「2026-12」是月份
    years = [y for y in years if 2010 <= y <= 2040]
    return max(years) if years else None


_TWO_YEARS = r"(20[12]\d)\s*[-–—/~]\s*(?:20)?([1-4]\d)(?!\d)"
# 「115 學年度」「115 年度第 2 學期」「115-2 學期」；前面可以是「某某大學-」，但「114-115 學年度」的 115 不能單獨看
_SCHOOL = re.compile(rf"(?<!\d)(?<!\d[/–—-])(?:{_TWO_YEARS}\s*學年|(20[12]\d|1[0-3]\d)\s*(?:學年|(?:年度?)?\s*第?\s*[一二12上下]\s*學期|-\s*[12]\s*學期))"
                     rf"|{_TWO_YEARS}\s*(?:academic|school) year|(?:academic|school) year\s*{_TWO_YEARS}|(?<![\d/–—-])(20[12]\d)\s*(?:academic|school) year", re.I)
AFTER_NEW_YEAR = 90   # 年份過完後這幾天內還不算舊：下一屆多半還沒公布，頁尾的年份也常常還沒改


def school_year(text: str) -> int | None:
    """最新的學年度從哪一年的八月開始：「115 學年度」「2026 學年」「2026-27 academic year」都是 2026。"""
    years = [_year(one or g) if one or g else int(a or c or e) for a, b, one, c, d, e, f, g in _SCHOOL.findall(normalize(text))
             if one or g or int(b or d or f) == int(a or c or e) % 100 + 1]
    return max(years, default=None)


def last_day(text: str) -> date | None:
    """提到的年份到哪一天才算過完：「2026」到年底，「115 學年度」到隔年 7 月底。清單也用這一套。"""
    school, year = school_year(text), latest_year(_SCHOOL.sub(" ", normalize(text)))
    return max(([date(school + 1, 7, 31)] if school else []) + ([date(year, 12, 31)] if year else []), default=None)


def edition(name: str) -> tuple[date, date] | None:
    """名稱寫明是哪一屆時，那一屆的日期會落在哪段期間：「115 學年度」是 2026 年 8 月到隔年 7 月；「2026」最早從前一年 8 月，最晚到隔年 3 月。"""
    if school := school_year(name):
        return date(school, 8, 1), date(school + 1, 7, 31)
    return (date(year - 1, 8, 1), date(year + 1, 3, 31)) if (year := latest_year(name)) else None


def long_past(day: date) -> bool:
    """那一年不只過完，而且過完好一陣子了。一月一日一到，去年底的頁面不會突然變舊。"""
    return (date.today() - day).days > AFTER_NEW_YEAR


_CATEGORY = re.compile(r"[^\s\n。;；:：,，•●▍■◆※【】\[\]!！?？~～]{1,16}(?:組(?!隊)|類)別?")
_BATCH = re.compile(r"最終(?=報名|截止|收件)|第\s*[一二三四五六\d]\s*(?:梯次?|波|期|輪|次(?=報名|徵件|收件))|第\s*[一二12]\s*學期|[上下]學期|早鳥|晚鳥|一般(?=報名)|early[- ]bird|(?:regular|late|standard)(?= (?:registration|deadline|submission|entry|application))", re.I)
_CLOSE_WORD = re.compile(r"報名|徵件|收件|繳件|投稿|送件|截止|初賽")
_CATEGORY_HEAD = re.compile(r"^(?:\(?\d+[.)、]|[-‧・*]|各|本|報名|徵件|以及|及|與|和|、)+")


def find_rounds(text: str, default_year: int | None = None, since: date | None = None, span: tuple[date, date] | None = None) -> list[tuple[date, str]]:
    """各組截止日不同時，回傳 [(截止日, 組別)]，由早到晚；只有一個截止日就回傳空清單。

    「數位應用類、工業設計類：12月31日；品牌形象類：2月16日」只取其中一個日期，會讓另一組的人錯過報名。
    """
    text = main_part(normalize(text))
    dates = find_dates(text, default_year, since, span)
    rounds: dict[date, dict[str, None]] = {}
    used, batches = -1, True
    for i, f in enumerate(dates):
        if f.start < used:
            continue
        end = _range_end(text, dates, i)
        used = end.end
        # 日期前面、同一句裡的組別名稱。
        begin = max(0, f.start - 60, dates[i - 1].end if i else 0)
        lead = re.sub(r"\s*\([^)]*\)", "", re.split(r"[\n。;；•●]", text[begin:f.start])[-1])
        names = [_CATEGORY_HEAD.sub("", n) for c in _CATEGORY.findall(lead) for n in re.split(r"[、,，/及與和]", c)]
        names = [n for n in names if len(n) >= 2 and re.search(r"(?<!分)(?:組|類)$", n)]
        grouped = bool(names)
        if not names and _ENTRY.search(lead):  # 「第一梯次報名截止」「早鳥報名截止」：第一批截止後仍可報名
            names = [m[0] for m in _BATCH.finditer(lead)]
        if not names or _LATER_STAGE.search(re.sub(r"初賽", "", lead)):
            continue
        # 句子裡要寫明是報名或收件；只有「組別：日期」時，看前面最近的小標題。
        near = _CLOSE_WORD.search(lead) or _AFTER.match(text[end.end:end.end + 40])
        if not near:
            head = text[max(0, f.start - 150):f.start]
            words = [m.end() for m in _CLOSE_WORD.finditer(head)]
            later = [m.end() for m in _LATER_STAGE.finditer(head)]
            near = bool(words) and (not later or max(later) < max(words)) and not _FULL.search(head[max(words):])
        if near:
            rounds.setdefault(end.value, {}).update(dict.fromkeys(names))
            batches = batches and not grouped
    if len(rounds) < 2 or (max(rounds) - min(rounds)).days > (300 if batches else 180):  # 相隔快一年的是不同屆
        return []
    labels = ["、".join(v) for v in rounds.values()]
    if len(set(labels)) < len(labels):
        return []  # 同一組出現兩個日期，多半是不同階段
    return sorted((d, "、".join(v)[:40]) for d, v in rounds.items())


_EVENT_LEAD = re.compile(rf"(?:將於|訂於|定於|活動日期|舉辦日期|競賽日期|比賽日期|(?:will )?(?:be held|takes? place)(?: [a-z]+ly| online| in[- ]person| live)?(?: on)?|\b(?:event|competition|contest|challenge|hackathon) dates?(?=\s*:))\s*[:：]?\s*(?:{_DAY},?\s*)?$", re.I)
# 「online hackathon, 29 Jan – 1 Feb 2027」。只寫「from 1 Jan 2027」的看不出哪天結束，不採用
_PLAIN_LEAD = re.compile(r"\b(?:hackathon|competition|contest|challenge)(?: in [^.\n:]{2,40})?, $", re.I)
_FROM_DAY = re.compile(r"(?<![\d/.:-])(\d{1,2})\s?(?:[-–—]|to)\s?$")
_WHEN_LABEL = re.compile(r"(?:^|\s)when\s*:?\s*$", re.I)
_WHERE = re.compile(r".{0,80}?\bwhere\b", re.I | re.S)
# 新聞寫「某某競賽今天在某地登場」；「今年」「今日起」不算
_TODAY = re.compile(r"(?:賽|黑客松|駭客松|盃|獎)[^。\n]{0,24}?今(?:天|日|\(\d{1,2}\)日?|(?=[於在]))(?!起)[^。,\n]{0,16}?(?:登場|開幕|開賽|展開|揭幕|舉行|落幕|閉幕)")
_DATE_LABEL = re.compile(rf"(?:(?:^|\s)dates?\s*:|[📅🗓]\ufe0f?)\s*(?:{_DAY},?\s*)?$", re.I)
_PLACE = re.compile(r"[^\n]{0,30}\s*(?:(?:location|venue|where)\s*:|📍)", re.I)
_SIDE_EVENT = re.compile(r"ceremony|workshop|webinar|info(?:rmation)? session|meeting|deadline|due|posted|published", re.I)
# 標籤自己一行、日期在下一行：「Date:」「Dates」「比赛时间」。只寫「日期」又只有一天的，要接著寫地點才算，否則可能是張貼日期
_DATE_ROW = re.compile(r"\W{0,6}(?:(?P<own>(?:event|competition|contest|hackathon|challenge)\s+dates?|(?:the\s+)?dates?\s+of\s+the\s+(?:event|competition|contest|hackathon|challenge)|"
                       r"(?:活動|活动|比賽|比赛|競賽|竞赛|賽事|赛事|舉辦|举办)(?:日期|時間|时间))|dates?|日期|時間|时间)\s*:?\s*", re.I)
_PLACE_ROW = re.compile(r"(?:(?![^\n]{0,30}(?:類別|分類|categor|瀏覽|點閱|views|作者|author))[^\n]{0,30}\n){0,4}?\W{0,6}(?:location|venue|where|地[点點]|[場场]地|會場)", re.I)
_LAST_HAND_IN = re.compile(r"\bfinal (?:[\w-]+ ){0,4}(?:submissions?|proposals?|reports?|papers?)\s(?:are |is )?due\s*(?:on |by )?$", re.I)
# 日期加了粗體或排成表格時會自己一行，要和上一行合起來看：「will be held remotely on／January 14, 2027」「Finals:／May 5, 2027」
_HELD_ON = re.compile(r"\b(?:held|takes? place)\b[^.]{0,20}\bon\s*$", re.I)
_SIDE_HELD = re.compile(r"\b(?:ceremony|workshops?|webinars?|info(?:rmation)? sessions?|orientation|office hours?|briefings?)\b[^.\n]{0,40}\b(?:held|takes? place)\b", re.I)
# 「Registration closed」的下一行是「Date:」：那是活動日，不是截止日
_CLOSED_THEN_DATE = re.compile(rf"(?:{_CLOSED.pattern})(?=[^\S\n]*\n{_DATE_ROW.pattern}(?:\n|(?<=\n)))", re.I)
_SIDE_HEAD = re.compile(rf"{_SIDE_EVENT.pattern}|registration|submission|application|說明會|講座|工作坊|課程|培訓|頒獎|報名|徵件|收件|投稿|截止", re.I)
_EVENT_TAIL = re.compile(r"^[^。]{0,14}?(?:舉行|舉辦|登場|展開|開賽)")


_FINALS = re.compile(rf"(?:^|\s)(?:grand )?finals?(?: showcase| event| round)?\s*:\s*(?:{_DAY},?\s*)?$", re.I)
_CONTEST_LINE = re.compile(r"\b(?:competition|contest|challenge|hackathon|championship|games|cup)\b(?!.*\b(?:winners?|results?)\b)|競賽|比賽|挑戰賽|黑客松|大賽", re.I)


_NAMED_NEAR = re.compile(r"競賽|比賽|挑戰賽|大賽|黑客松|駭客松|獎(?!金|狀|品|勵)|盃|competition|contest|challenge|hackathon|championship|\b(?:cup|award|prize)\b", re.I)


def before_event(text: str, month: int, day: int) -> date | None:
    """截止日沒寫年份，但寫了這一場的活動日期：截止日是活動之前最近的那一天。"""
    if not (when := find_event(text)) or when[0] < date.today():
        return None
    try:
        return date(when[0].year - ((month, day) > (when[0].month, when[0].day)), month, day)
    except ValueError:
        return None


def find_event(text: str, year: int | None = None, span: tuple[date, date] | None = None) -> tuple[date, date] | None:
    """活動本身的日期，例如「將於 11 月 14-15 日登場」。頒獎、說明會等附帶活動不算。"""
    text = main_part(normalize(text))
    dates = find_dates(text, year, span=span)
    finals = None

    def at(i: int) -> tuple[date, int, Found, str]:
        """第 i 個日期的起日、從哪裡開始、迄日，以及同一行前面的字。"""
        f = dates[i]
        first, begin = f.value, f.start
        if (m := _FROM_DAY.search(text[max(0, f.start - 6):f.start])) and 0 < int(m[1]) < f.value.day:  # 「2–6 June 2027」的起日只寫了日
            first, begin = f.value.replace(day=int(m[1])), f.start - len(m[0])
        return first, begin, _range_end(text, dates, i), re.split(r"[\n。]", text[max(0, begin - 40):begin])[-1]

    def under_name(i: int) -> bool:
        """「某某 Challenge 2027」的下一行就是「28 June - 1 July 2027」。"""
        first, begin, end, lead = at(i)
        return (not lead.strip() and end.value > first and bool(re.match(r"\s*(?:\n|$)", text[end.end:]))
                and bool(_CONTEST_LINE.search(text[max(0, begin - 120):begin].rstrip().rsplit("\n", 1)[-1])))

    for i, f in enumerate(dates):
        first, begin, end, lead = at(i)
        if under_name(i):  # 有三個以上就是一整排場次的清單，看不出是哪一場
            return (first, end.value) if sum(map(under_name, range(i, len(dates)))) < 3 else None
        if re.fullmatch(rf"\s*(?:{_DAY},?\s*)?", lead, re.I):  # 日期自己一行
            rows = [x.strip() for x in text[max(0, begin - 200):begin - len(lead)].split("\n") if x.strip()][-2:]
            if rows and (m := _DATE_ROW.fullmatch(rows[-1])):
                if (m["own"] or end.value > first or _PLACE_ROW.match(text, end.end)) and not (len(rows) > 1 and re.fullmatch(r"\D{1,30}", rows[0]) and _SIDE_HEAD.search(rows[0])):
                    return first, max(f.value, end.value)
                continue
            if rows and (rows[-1].endswith(":") and len(rows[-1]) <= 40 or _HELD_ON.search(rows[-1])):
                lead = f"{rows[-1]} {lead}"
        if _FINALS.search(lead) or f.sure and f.value < date.today() and _LAST_HAND_IN.search(text[max(0, begin - 100):begin]):  # 連最後繳件日都過了，就一定結束了
            finals = finals or (first, max(f.value, end.value))
        if _SIDE_HELD.search(re.split(r"[\n。]|\.\s", text[max(0, begin - 160):begin])[-1] or lead) or _SIDE_HELD.search(lead):
            continue
        placed = (_DATE_LABEL.search(lead) and _PLACE.match(text, end.end) or _WHEN_LABEL.search(text[max(0, begin - 12):begin]) and _WHERE.match(text, end.end)
                  or _PLAIN_LEAD.search(lead)) and not _SIDE_EVENT.search(text[max(0, f.start - 80):f.start])
        if not (placed or _EVENT_LEAD.search(lead)) or _LATER_STAGE.search(re.sub(r"(?:活動|舉辦|競賽|比賽)日期|\b(?:event|competition|contest|challenge|hackathon) dates?", "", lead, flags=re.I)) or re.search(r"說明會|講座|工作坊|課程|培訓", lead + text[f.end:f.end + 30]):
            continue
        if re.search(r"將於|訂於|定於", lead) and not _EVENT_TAIL.match(text[end.end:end.end + 30]):
            continue
        return first, max(f.value, end.value)
    return finals
