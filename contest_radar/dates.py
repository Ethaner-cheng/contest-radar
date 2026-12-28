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
    r"(?<!\d)(?P<y>(?:19|20)\d{2}|1[0-3]\d)(?:\s*\)(?=\s*年))?\s*(?:年度?|[-/.])\s*(?P<m>1[0-2]|0?[1-9])\s*(?:月|[-/.])\s*(?P<d>3[01]|[12]\d|0?[1-9])(?!\d)(?:\s*日)?"
    # 2027 Jan 15、31/12/2026、12/31/2026、31.12.2026
    rf"|(?<!\d)(?P<y6>20\d{{2}})[ \-](?P<m6>{_MON})[ \-](?P<d6>3[01]|[12]\d|0?[1-9])(?!\d){_TH}(?!,?\s*20\d\d)"
    r"|(?<![\d/.\-])(?P<a7>\d{1,2})(?P<sep>[/.]|(?<=\d\d)-(?=\d\d-))(?P<b7>\d{1,2})(?P=sep)(?P<y7>20\d{2})(?![\d/])"
    rf"|(?<![A-Za-z])(?P<m2>{_MON})\s+(?P<d2>3[01]|[12]\d|0?[1-9])(?!\d){_TH}(?:(?:\s+\d{{1,2}}:\d{{2}}|\s*[-–—~]\s*(?P<to>3[01]|[12]\d|0?[1-9])(?!\d){_TH})?(?:\s*,\s*|\s+)(?P<y2>20\d{{2}}))?"
    rf"|(?<![A-Za-z\d])(?<!UTC[-+−])(?<!GMT[-+−])(?P<d3>3[01]|[12]\d|0?[1-9]){_TH}(?:[^\S\n]+(?:of\s+)?|-|\s*\n\s*(?!{_MON}\s+(?:3[01]|[12]\d|0?[1-9])(?![\d:])))(?P<m3>{_MON})(?![A-Za-z])(?:(?:,?\s+|-)(?P<y3>20\d{{2}}))?"
    r"|(?<!\d)(?P<m4>1[0-2]|0?[1-9])\s*月\s*(?P<d4>3[01]|[12]\d|0?[1-9])(?:\s*日|(?=\s*[-–~至]\s*\d{1,2}\s*日))"
    r"|(?<![\d/.\-])(?P<m5>1[0-2]|0?[1-9])/(?P<d5>3[01]|[12]\d|0?[1-9])(?![\d/])",
    re.I)
_YEAR = re.compile(r"(?<!\d)(20[12]\d)(?!\d)|(?<!\d)(1[0-3]\d)\s*(?:年|學年|-\s*[12]\s*學期)")
_SCHOOL_YEAR = re.compile(r"(?<!\d)20([12]\d)\s*[-–—/]\s*([1-4]\d)(?![\d/.]|-\d)|(?<![A-Za-z])CY([12]\d)(?!\d)")  # 「2026–27」「CY27」

# (樣式, 權重)。權重越高越像「報名截止」。
_LABELS: tuple[tuple[re.Pattern[str], int], ...] = (
    (re.compile(r"(?:registrations?|applications?|submissions?|entries|entry (?:window|period)) open(?:s|ed)? [^.\n]{0,50}?\bclos(?:es?|ed)(?: on)?|(?:applications?|entries|submissions?|proposals?|registrations?) must be (?:received|submitted|completed) (?:by|before|no later than)|\bcomplete (?:[a-z]+ ){0,3}?registration (?:by|before|no later than)", re.I), 6),
    (re.compile(r"作品收件\s*(?:收件中|尚未收件|已截止|即將截止)|報名截止|截止報名|报名截止|截止报名|報名期限|報名至|(?:registration|application|entry)(?: forms?)? (?:will )?(?:deadline|closes?|ends?|due)|registration (?:for|to) [^.\n:;,]{3,60}? closes?\b|(?:register|apply) (?:by|before|no later than)(?! click)", re.I), 6),
    (re.compile(r"(?:報名|徵件|收件|投稿|徵稿|繳件|送件)的?最後(?:一天|一日|期限|日期)|最後(?:報名|徵件|收件|投稿|徵稿|繳件|送件)(?:日期?|期限|一天)"), 6),
    (re.compile(r"(?:報名|徵件|收件|投稿|徵稿|申請)(?:日期|時間|期間|期限|時程)|報名申請(?=\s*[:：])", re.I), 5),
    (re.compile(r"(?:徵件|收件|投稿|徵稿|繳件|送件|申請)(?:截止|至)|(?:作品|提案|企劃書?|計[畫劃]書|摘要|論文)(?:繳交|上傳|提交)(?:期限|截止|日期|時間)|proposal deadline|submissions?\s(?:\| ?)?(?:deadline|due|closes?|ends?|period)|deadline (?:for|to) (?:registration|submission|apply|submit|register|enter)|(?:registration|application|entry) (?:period|window|dates?)|(?:open|accepted|extended) (?:until|till|through)|(?:registrations?|applications?|submissions?|entries) (?:is|are) (?:now )?open from|(?:last (?:day|date)|closing date) (?:to|for)|(?:applications?|entries|registrations?|submissions?|proposals?) (?:are |is |will )?(?:closes?|due)", re.I), 5),
    (re.compile(r"即日[起期]", re.I), 4),
    # 「Full Paper Submission:」「Paper and repository due: 」。Final、Camera-ready 是錄取之後才要交的
    (re.compile(r"^[^\w\n]{0,6}(?:full |initial |extended )?(?:(?:papers?|abstracts?|designs?|videos?)(?: (?:and|&) [a-z]+(?: [a-z]+)?)? due\b|(?:papers?|abstracts?|manuscripts?|proposals?|designs?|videos?) submissions?(?=\s*:))", re.I | re.M), 4),
    (re.compile(r"\baccept(?:s|ing|ed)?(?: \w+){0,3} (?:abstracts?|submissions?|entries|applications?|proposals?|registrations?|papers?) (?:through|until|till|up to)\b", re.I), 5),
    (re.compile(r"\b(?:proposals?|submissions?|entries|applications?|abstracts?|papers?|videos?|designs?|registrations?)\b[^.\n]{0,110}?\b(?:are|is|must be) due(?: (?:on|by|no later than))?", re.I), 3),
    (re.compile(r"初賽(?:交件|繳件|收件|送件|投件)"), 3),  # 只寫了什麼時候開始報名，要交件才算參賽
    (re.compile(r"截止|deadline|due date|closing date|closes? on", re.I), 3),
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
_EXTENDED = re.compile(r"(?<!展覽)(?<!活動)(?<!計畫)(?<!展期)(?<!比賽)(?<!競賽)(?<!賽事)(?:延長|展延|延期|順延|延後|延(?=[至到]))(?:報名|收件|徵件|投稿|期限|時間|日期|截止|日)*\s*(?:至|到|為|:)|\bextended (?:to|until|till|through)|\bextended (?:registration |submission |application )?deadline\s*:?|"
                       r"\b(?:new|revised|updated) (?:registration |submission |application |entry )?deadline\s*(?:is\b|:|[–—-])|(?:(?<=\n)|^)\W{0,4}new\W{0,3}:|(?<!更)新的?(?:報名|收件|徵件|投稿|繳件)?(?:截止(?:日期?|時間)?|期限)\s*(?:為|是|:)|(?:改|變更|調整|修正)(?:為|至|到)(?=[^\S\n]?(?:\d|民國))", re.I)
_ALONE = re.compile(r"[ \-–—*•(]*(?:(?:now|further|has been|is|been) ?)*[ \-–—*•(]*", re.I)  # 「Now extended to …」自成一行
_DAY_TAIL = re.compile(r"\s*(?:\([^)\n]{1,6}\))?\s*(?:(?:[上下中]午|晚[上間])?\s*\d{1,2}[:時點]\d{0,2}分?)?\s*(?:截?止|前)?[\s,，、;；(]*")  # 日期後面的「(五) 17:00止」
_PUT_OFF = re.compile(rf"{_DAY_TAIL.pattern}(?:(?:現|已|再次?|並|將|因故|now|has been|and|was)\s*)*", re.I)
_CHEAPER = re.compile(r"早鳥|早鸟|early[- ]?bird|優惠|优惠|折扣|discount", re.I)
_OTHER_EVENT = re.compile(r"(?:(?:比賽|競賽|賽事|活動|展覽|大會|舉辦)(?=日期|時間)|說明會|講座|課程|工作坊|[初複決]賽|頒獎(?:典禮)?|workshop|webinar|(?<!hackathon )(?<!competition )(?<!contest )(?<!challenge )session|ceremony)(?:日期|時間)?\s*(?:將|已|因故|has been|is|was)?[\s(•*–—-]*$", re.I)  # 延期的是說明會，不是報名
_MOVED = re.compile(r"(?:報名|徵件|收件|投稿|繳件|交件|送件|徵稿|申請|作品|繳交|上傳)\S{0,4}(?:截止|期限|期間)\S{0,3}$|截止(?:日期?|時間)?$|(?<!開放)(?<!開始)(?:報名|徵件|收件|投稿|繳件|交件|送件|徵稿|申請)(?:時間|日期|日)?$")  # 「調整為」「改為」前面寫著這些，改的才是截止日
_NOT_MOVED = re.compile(r"補[件正繳]|退[費件]|維護|開[放始]")
_ENTRY = re.compile(r"即日[起期]|enroll|報名|徵件|收件|繳件|投稿|送件|申請|截止|deadline|regist|submi|appl(?:y|ic)|entr(?:y|ies)|\bdue\b|closes?\b", re.I)
_SPAN = re.compile(r"\b(?:registration|applications?|submissions?)(?: (?:dates?|period|window|phase|open(?:s|ing)?))?\s*:?\s*$", re.I)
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
_NOT_AN_ENTRY = re.compile(r"\b(?:questions?|receipts?|invoices?|reports?|refunds?|reimburse\w*|slides|payments?|comments?|feedback|selected|awardees?|recipients?)\b|\b(?:optional|non-?binding|encouraged)\b[^.\n]{0,60}?\bintent\b|\bintent\b[^.\n]{0,20}?\b(?:optional|non-?binding)\b", re.I)  # 可交可不交的意向書
_SENTENCE = re.compile(r"\n|[!?;]\s|(?<!\bProf)(?<!\bDr)(?<!\bMr)(?<!\bMs)(?<!\bMrs)(?<!\bNo)\.\s+(?=[A-Z\d])")
# 「March 1, 2027 — Notify … of your intent／April 1, 2027 — Submit the full paper」：日期在前的時程表
_ROW = re.compile(r"\s*[-–—:|]\s*(?=[A-Z])")
# 「forwarding your abstract acceptance notification」：摘要先被接受才能做的，是第二步。「we provide notification of acceptance」、附上大學錄取信的不算
_ACCEPTED = re.compile(r"(?<!\bwe )(?<!\bwill )\b(?:forward|attach|includ|enclos|provid)\w{0,4}\b[^.;\n]{0,60}?\b(?:(?:abstract|paper|proposal|manuscript)(?:['’]s)? acceptance (?:notification|notice|letter|e-?mail)|"
                       r"(?:notification|notice|letter|proof) of (?:your |the )?(?:abstract|paper|proposal|manuscript)(?:['’]s)? acceptance)\b(?! (?:will|is|are)\b)", re.I)
_TEAM_REPORT = re.compile(r"\b(?:each|every|all) (?:participating )?teams? (?:must|should|shall|will) submit (?:their|a|an|the|its) (?:written |technical |design )?reports?\b|\bsubmit (?:your|a|the) (?:design|technical) reports?\b", re.I)  # 參賽作品就是報告
_GOES_ON = re.compile(r"(?:\b(?:the|an?|our|your|their|this|to|on|at|via|of|in|from|and|or|using|through|with|for)|[,(])\s*$", re.I)


def _said_before(text: str, at: int) -> str:
    """日期前面的那一句話。句子裡有連結時會被切成好幾行：「listed on the／Resources／page by January 8」要接回去。"""
    rows = text[max(0, at - 240):at].split("\n")
    said = rows.pop()
    for _ in range(3):
        if not rows or not (_GOES_ON.search(rows[-1]) or re.match(r"(?:by|before|no later)\b", said) and not re.search(r"[.:;!?。]\s*$", rows[-1])
                            or len(rows) > 1 and re.match(r"[a-z]", said) and _GOES_ON.search(rows[-2])):
            break
        said = f"{rows.pop()} {said}"
    return _SENTENCE.split(said)[-1]


# 「四、徵件說明會資訊：」底下的報名時間，是說明會的
_ORDINAL = re.compile(r"\s*(?:(?P<a>[一二三四五六七八九十]{1,3}、)|(?P<b>\([一二三四五六七八九十]{1,3}\))|(?P<c>\d{1,2}[.、](?!\d))|(?P<d>\(\d{1,2}\)))")
_BRIEFING = re.compile(r"(?!參加|出席|含|辦理|舉辦|結合)[^\s、,及與和]{0,10}?(?:說明會|工作坊|講座|研習營?|培訓)(?:線上)?(?:報名|活動)?(?:資訊|時間|日期|地點|場次|方式|(?:及|與|、)(?:時間|地點)|\s)*$")
_FOR_BRIEFING = re.compile(r"(?:說明會|工作坊|講座|研習營?|培訓)(?:線上)?報名")
_FOR_CONTEST = re.compile(r"(?:競賽|比賽|參賽|作品|徵件)(?:報名|收件|截止|繳交)")


def _days_after(parts: tuple[int | None, int, int], day: date) -> int:
    """那個日期在 day 之後幾天；只寫月日的，看離 day 最近的那一年。"""
    y, mo, d = parts
    try:
        gap = (date(y or day.year, mo, d) - day).days
    except ValueError:
        return -1
    return gap if y else (gap + 183) % 365 - 183


def _for_briefing(text: str, at: int, day: date) -> bool:
    """at 的日期 day 是說明會、講座的報名截止：那一段的標題就是說明會，而且寫著說明會在那之後的哪一天。沒寫哪一天，或說明會都辦完了，就是競賽的。"""
    begin = max(0, at - 500)
    rows = text[begin:at].split("\n")
    if _FOR_CONTEST.search(rows[-1]):
        return False
    title = lambda row, m: re.split(r"[:。]", row[m.end():])[0].strip()  # noqa: E731
    own = _ORDINAL.match(rows[-1])
    if own and ":" in rows[-1] and _BRIEFING.match(title(rows[-1], own)):  # 「四、線上說明會報名：即日起至12月29日止」
        return "報名" in title(rows[-1], own)
    start = top = at - len(rows[-1])   # 這一行從哪裡開始
    for row in rows[-2:-10:-1]:
        start -= len(row) + 1
        if (m := _ORDINAL.match(row)) and (not own or m.lastgroup != own.lastgroup):
            if not _BRIEFING.match(title(row, m)):
                return False
            return bool(_FOR_BRIEFING.search(title(row, m))) or any(_days_after(p, day) >= 0 for x in _DATE.finditer(text, start, top) if (p := _parts(x)))
    return False


# 「teams that register before February 1 will receive …」：早報名的好處，不是截止日
_PERK = re.compile(r"[^.\n]{0,12}\s(?:will |can |may )?(?:also )?(?:receive|get|earn|win|save|enjoy|qualify for|be entered|the (?:opportunity|chance)|a (?:free|discount)|free|discount)", re.I)
_WHO_ENTERS = re.compile(r"\b(?:that|who|which)\s+(?:register|apply|sign up|submit|enter)\b[^.\n]{0,40}$", re.I)
_TO_DO = re.compile(r"(?:please )?(?:submit|register|apply|upload|send|enter|(?:notify|inform|email)[^\n]{0,80}?\b(?:intent|intention|interest)|express interest|declare)\b(?![^.\n]{0,40}\b(?:opens?|begins?|starts?)\b)", re.I)
_EARLY = re.compile(r"早鳥|早鸟|early[- ]?bird", re.I)
_PRE = re.compile(r"pre-?registration", re.I)
_EXTRA_STEP = re.compile(r"\boptional pre-?registration", re.I)
_OPTIONAL = re.compile(r"\b(?:optional|non-?binding)[^\n.]{0,24}$", re.I)  # 「The optional pre-registration window closed on …」之後仍可報名
_OPTIONAL_AFTER = re.compile(r"\s*\((?:optional|non-?binding)(?:[,;]? (?:but|and|though) [a-z ]{0,30})?\)", re.I)  # 「(optional kit order included)」說的是別的
_NOT_BIRD = r"(?![ -]?(?:stage|career|childhood|years?|learning|education|phase|access|modern|warning|detection|intervention|adopter|decision)|[^\n]{0,12}(?:sold out|ended|is over|closed|full\b))"  # 「early-stage startups」「Early Childhood Education」
_EARLY_LABEL = re.compile(rf"(?<!register )(?<!apply )(?<!submit )(?<!enter )(?<!sign up )(?<!as )\bearly\b{_NOT_BIRD}[^\n.。,;!?\d]{{0,40}}$", re.I)  # 「Early registration deadline: 」
_EARLY_ONLY = re.compile(rf"(?:{_EARLY.pattern})(?!\S{{0,3}}(?:一般|正式))", re.I)  # 「早鳥及一般報名截止」說的是全部
_BIRD = rf"(?:早鳥|早鸟)(?!\S{{0,3}}(?:一般|正式)|\S{{0,6}}(?:額滿|結束|停止))(?:[^\n,，。;；!！?？、\d]|\d[\d,]*\s*(?:元|折|%)){{0,14}}|(?<![a-z])(?<!register )(?<!apply )(?<!submit )(?<!enter )(?<!sign up )(?<!as )early(?![a-z]){_NOT_BIRD}[^\n.。,;:!?\d]{{0,40}}"
_EARLY_TITLE = re.compile(rf"(?:{_BIRD})[:：|｜]?[^\S\n]*$", re.I)  # 「早鳥報名期間」「早鳥優惠報名時間：」緊接在標籤、期間或日期的前面
_SINCE = re.compile(r"即日[起期]?|[自從由至到]|\b(?:from|until|till|by|on)\b", re.I)
_NOT_THE_END = re.compile(r"更新|發[布佈]|公告|刊登|張貼|說明會|起|開始|開放|\b(?:updated|posted|published|from|opens?|begins?|starts?|session|webinar)\b", re.I)   # 刊登日、「12/21 起一般報名」過了，不表示辦完了
_REGULAR = re.compile(r"[,，。;；][^\d\n]*?(?:一般|正式|報名|截止|\b(?:regular|standard|general)\b)", re.I)   # 「早鳥已截止，一般報名至」
_EARLY_ABOVE = re.compile(rf"\n[^\w\n]{{0,4}}(?:{_BIRD})[:：|｜]?\s*\n\s*$", re.I)  # 自成一行的「早鳥優惠」才是下一行的標題；「報名費500元，提供早鳥優惠」不是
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
# 「報名截止（更新）：」「deadline has been updated to」：截止日改過了；「更新日期：」才是刊登日
_RENEWED = re.compile(r"(?:日期?|時間)?[^\S\n]*[(（\[【–—-]?[^\S\n]*(?:(?:已|最新)?更新(?![日時於])|(?:(?:has|have|is) )?(?:been )?updated\b(?! (?:on|at)\b))", re.I)
_BEGINS = re.compile(r"(?:(?:開始|開放|啟動)(?:報名|徵件|收件|投稿|日期|時間|日)*\s*(?:\([^)\n]*\))?\s*[|:：]?\s*(?:自|從)?\s*|說明會[^\n。,，]{0,8})$")
_STARTS = re.compile(r"[^\S\n]*(?:\([^)]{1,3}\))?[^\S\n]*(?:(?:上午|下午|中午)?\s*\d{1,2}[:：時]\d{0,2}分?)?[^\S\n]*開始|"  # 下一行的「開始報名」是另一個項目
                     r"\s*(?:\([^)]{1,3}\))?\s*(?:(?:上午|下午|中午)?\s*\d{1,2}[:：時]\d{0,2}分?)?\s*(?:起(?!\s*(?:至|到|~|-))|(?:through|until|till|to|onwards?)\b)")
_START_FIELD = re.compile(r"(?:開始|開放|起始|啟動)(?:線上|網路|接受|受理)?\s?(?:報名|徵件|收件|投稿|徵稿|申請)(?:日期|時間|時程)$")
# 「須至 116 年 9 月 30 日止維持在學身分」是參賽資格
_STATUS = re.compile(r"在學|學籍|學生身[分份]|年滿|未滿|出生|有效|效期|保留|保存|採認")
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


_SHORT_SPAN = re.compile(r"(?<![\d/.-])((?:(?:20\d\d|1[0-3]\d)/)?(?:1[0-2]|0?[1-9])/(?:3[01]|[12]\d|0?[1-9])) ?[-–—] ?(?=(?:1[0-2]|0?[1-9])/(?:3[01]|[12]\d|0?[1-9])(?![\d/]))")  # 「3/15-5/31」


@lru_cache(maxsize=16)  # 同一頁會依序找截止日、梯次、活動日期等，整理一次就好
def normalize(text: str) -> str:
    """全形轉半形、合併空白，「一一六年一月三十一日」改成數字。"""
    text = unicodedata.normalize("NFKC", text)[:MAX_TEXT]
    # 空白有二十幾種寫法，都要合併：下面的樣式遇到一長串空白會很慢，網頁可以藉此卡住整個搜尋。
    text = re.sub(r"(?:\n ?){3,}", "\n\n", re.sub(r"[^\S\n]+", " ", text.replace("**", "")))  # ** 是沒轉成粗體的記號
    text = _SHORT_SPAN.sub(r"\1~", _PIECES.sub(r"\1", text))
    return re.sub(r"(?:中華)?民國\s*(?=1\d\d\s*[年./-])", "", _ZH_DATE.sub(_zh_date, text))  # 「活動日期：民國115年…」標籤才會緊接日期


def main_part(text: str) -> str:
    """去掉頁尾「其他競賽」之後的內容。"""
    for m in _OTHERS.finditer(text):
        # 開頭的導覽列也會有「熱門競賽」；前面還沒出現日期或截止字樣就不是頁尾。
        if m.start() >= 200 or _DATE.search(text, 0, m.start()) or _CLOSED.search(text, 0, m.start()):
            return text[:m.start()]
    return text


_LAST_CALL = re.compile(r"\bfinal (?=(?:registration|application|entry)\b)", re.I)  # 「Final registration deadline」是早鳥、一般之後的最後一段報名，不是決賽


def _later_stage(text: str, dates: list[Found], at: int) -> bool:
    """at 之前的那一小段（前一個日期或標點之後）是否在講決賽、公布名單等。"""
    k = bisect_right(dates, at, key=lambda f: f.end)
    begin = max(at - 30, 0, dates[k - 1].end if k else 0)
    if _LAST_CALL.match(text, max(0, at - 6)):
        at -= 6
    return bool(_LATER_STAGE.search(re.split(r"[\n,，。;；、）]|\.\s", text[begin:at])[-1]))


_NOT_ALL = re.compile(r"早鳥|早鸟|梯次|early|[上前]一?[屆届]|去年|往[屆届]|第\s*[一二三四五\d]\s*(?:階段|阶段|場|场|輪|轮|波|期)|[初預预][賽赛]|previous|last year|"
                      r"workshop|webinar|session|volunteer|mentor|judge|sponsor|scholarship|grant|exhibit|booth|housing", re.I)

_SHUT = re.compile(r"\b(?:submit|apply|register|enter|sign up)(?: (?:now|here|online|today))? ?\(closed\)", re.I)  # 按鈕上寫「Submit Now (Closed)」
# 另一個還開著的按鈕：「Register now」，或自成一行的「Register」
_BUTTON = re.compile(r"\b(?:submit|apply|register|enter|sign up) (?:now|here|online|today)\b(?! ?\(closed)|(?:^|\n)[^\w\n]{0,4}(?:submit|apply|register|enter|sign up)(?: your (?:team|entry|project))?[^\w\n(]{0,4}(?=\n|$)", re.I)
_SHUT_PERIOD = re.compile(r"\bthe period to (?:register|apply|enter|submit (?:your |an? |the )?(?:entr(?:y|ies)|proposals?|applications?|designs?|projects?|papers?))"
                          r"(?: (?:for|to|in) (?:the |this )?(?:\w+ ){0,3}(?:competition|contest|challenge|hackathon))? has (?:now )?(?:closed|ended)\b", re.I)
_SHUT_SOFTWARE = re.compile(r"\bthe period to request (?:\w+ ){0,3}software\b[^.\n]{0,20} has (?:now )?(?:closed|ended)\b", re.I)  # 贊助軟體不再受理
SEASON_LEFT = 120   # 頁面講的那一年剩不到幾天，才把贊助軟體不再受理當成這一屆已截止
FOOTER = re.compile(r"(?:20\d\d\s*)?(?:©|\(c\)|copyright|版權所有|著作權)[^\n]{0,80}", re.I)  # 頁尾的年份常常自動更新，或忘了改


def says_closed(text: str) -> bool:
    """網頁開頭寫明報名已截止或已經結束。早鳥、某一梯次、上一屆，或志工、工作坊的報名截止不算。"""
    head = main_part(normalize(text))[:1500]
    return any(not _NOT_ALL.search(head[max(0, m.start() - 12):m.end()]) for m in _CLOSED.finditer(head))


def entry_closed(text: str) -> bool:
    """頁面上讀不到截止日時才看：唯一的報名按鈕寫著 (Closed)，或寫明收件期間已結束，而且沒有別的組別還開著；或贊助軟體不再受理，那一年也快過完了。"""
    text = main_part(normalize(text))
    shut = _SHUT.search(text) or any(not _NOT_ALL.search(text[max(0, m.start() - 40):m.end()]) for m in _SHUT_PERIOD.finditer(text))
    if shut and not _BUTTON.search(text) and not still_open(text) and not deadline_hint(text):
        return True
    year = latest_year(FOOTER.sub(" ", text)) if _SHUT_SOFTWARE.search(text) else None
    return year is not None and (date(year, 12, 31) - date.today()).days <= SEASON_LEFT


_ENTER = r"(?:報名|徵件|收件|投稿)"
_FROM_WHEN = re.compile(rf"(?:開始|開放|啟動|開跑|即日[起期]|opens?){_ENTER}?$", re.I)
_ENTRIES = r"(?:registrations?|applications?|submissions?|entries)"
_EVENT = r"(?:challenge|competition|contest|hackathon)"
_STILL_OPEN = re.compile(r"(?:報名|徵件|收件|投稿|受理|投件|徵稿|徵選|募集|招募)(?:進行)?中(?![心獎])|額滿(?:為止|截止|即止|即?停止)|至額滿|報滿為止|先到先得|名額有限|尚有名額|(?:尚未|還沒有?)(?:額滿|截止)|籌備中|開放中|從速報名|報名從速|(?:招募|徵求)[^\n。,;中]{0,8}中(?!心)|熱烈徵求|不限期|隨時受理|新(?:年度|一?[屆届])[^\n。]{0,10}(?:公[布佈告]|開始|啟動)|即日[起期]|隨時歡迎|開跑|隨到隨[審收評辦]|"
                         r"敬請(?:持續)?(?:期待|關注|鎖定)|敬請(?:持續)?留意(?=[^\n。]{0,12}(?:公告|官網|網[站頁]|報名|消息|下一?[屆届]|粉絲))|(?<!授權)(?<!永久)(?:不設|沒有|無)(?:報名|收件|投稿|徵件)?(?:截止|期限)(?![^\n。]{0,6}(?:授權|使用|公開))|不限(?:報名|收件|投稿|徵件)(?:期限|時間)|(?:常年|長期|終年|整年|不定期|每[季月週])[^\n。,;]{0,3}(?:徵件|收件|受理|招募|徵稿|評選)|"
                         r"(?:開放|歡迎|受理|接受|踴躍|熱烈|線上|立即|我要|[點按]此|前往|隨時(?:都|皆|均)?(?:可以?)?|現正|正在|持續|全年度?(?:都|皆|均)?可?|(?<![體表呈展出實發])現在就?|立刻|馬上|快來|趕快|趕緊)(?:報名|投稿|徵件|收件|投件|參賽|招募|組隊)|"
                         rf"[仍尚還](?:在|可以?|能|接受|受理|開放|持續){{1,2}}{_ENTER}|歡迎[^\n。,;]{{0,16}}報名|"
                         r"(?:[春夏秋冬]季|下[一半][季場回])賽?(?:(?![得獲]獎)[^\n。]){0,16}(?:即將|搶先|開始|展開|啟動|登場|公[布佈告])|(?<![展禮會營])即將(?:開始|展開|登場|開放|啟動)|陸續公[布佈告]|搶先公開|"
                         rf"開始{_ENTER}|{_ENTER}[^\n。,;\d截止]{{0,6}}(?:開始|開放|啟動)|{_ENTER}[^\n。]{{0,6}}明年|{_ENTER}[^\n。,;\d截止]{{0,4}}延長|(?:\d{{1,2}}\s?日|\d/\d{{1,2}}\s?起|[上中下]旬|月初|月底)起?(?:開始|開放)?{_ENTER}(?!\s?截止)|"
                         rf"{_ENTER}(?:時間|期限|期間|日期)?\s?:?\s?(?:至|到)[^\n。\d]{{1,6}}[底初旬末前]|{_ENTER}(?:時間|期限|期間|日期|資訊|辦法)\s?:?\s?(?:將於?|會|即將|近期|尚未|待|另行?|陸續){{1,2}}[^\n。,;\d]{{0,6}}(?:公[布佈告]|通知)|"
                         rf"\b{_ENTRIES}\b[^.\n]{{0,30}}\b(?:is|are|now)\b[^.\n]{{0,12}}\bopen\b|(?<!when )\b{_ENTRIES}(?: (?:for|to) [^.\n]{{3,40}}?)?:? opens?\b|\b{_ENTRIES} closes? (?:in|at|by) [^.\n\d]{{3,24}}(?=[.\n]|$)|"
                         rf"\b{_ENTRIES} (?:is|are) due\b|\bnow (?:accepting|open)\b|\baccepting {_ENTRIES}|\baccepted continuously\b|\bopen (?:for|to) (?:all |new )?(?:{_ENTRIES}|entrants|teams)\b|"
                         rf"(?<!how to )\b(?:apply|register|enter|submit|sign up) (?:now|here|today|your team)\b(?! ?\(closed)|(?<!period to )\bsubmit your (?:entry|team|design|video|proposal|solution|idea)\b|\bjoin the {_EVENT}\b|"
                         rf"\b{_ENTRIES} (?:begins?|starts?) (?:in(?! the (?!spring|summer|fall|autumn|winter|new\b))|this|next)\b|\bongoing {_EVENT}\b|\b{_EVENT} is ongoing\b|\bopen-ended (?:entr|submission|registration|deadline|call)|\bnew {_EVENT}s?\b[^.\n]{{0,12}}\bevery (?:week|month|quarter)\b|"
                         r"(?<!may )(?<!must )(?<!should )(?<!can )(?<!could )(?<!how to )(?<!to )\b(?:register|sign up) (?:to (?:compete|participate|enter|join)|(?:a|your) team)\b(?! of\b)|\b(?:currently|still) (?:being )?(?:accept(?:ed|ing)|open|recruiting)\b|\balways open\b|\bremains? open\b(?! for \w+ (?:hour|minute|day))|\bstatus: ?open\b|"
                         rf"\b(?:open|start|begin|launch)(?:s|es|n?ing)? soon\b|\b(?:{_ENTRIES}|{_EVENT}|season|portal) will (?:re)?open\b(?! (?:at|from) \d{{1,2}}(?::\d\d)? ?[ap]\.?m)|\b(?:track|division|category)(?: is (?:now |still )?| now | still )open\b(?! to\b)|(?<=[a-z] )(?:track|division|category): ?open\b(?! to\b)|\b(?:track|division|category) open (?:until|till|through)\b|\bregistration (?:is |still )?available\b(?! (?:at|in|from) the\b)|\bwait(?:ing)?[- ]?list (?:is )?(?:now )?open\b|"
                         r"\blate registration (?:is |now )?(?:open|available|until|through|ends|closes)\b(?! (?:at )?\d{1,2}(?::\d\d)? ?[ap]\.?m)|(?<!ceremony )(?<!award )(?<!awards )(?<!exhibition )\b(?:dates?|deadlines?|schedule|timeline) (?:(?:is|are) )?(?:to be (?:announced|confirmed|determined)|tb[acd])\b|"
                         rf"\bcalls? for\b[^.\n]{{0,60}}\b(?:is|are) (?:now )?open\b|\brolling basis\b|\bongoing basis\b|\b(?:all )?year[- ]round\b|\ball year\b|\bno (?:\w+ ){{0,2}}(?:deadline|closing date)\b|\buntil\b[^.\n]{{0,30}}\b(?:filled|full)\b|"
                         rf"\b(?:appl(?:y|ied|ications?)|submi\w+|regist\w+|enter(?:ed)?|entr(?:y|ies)|join (?:the )?{_EVENT})\b(?![^.\n]{{0,30}}\bquestions?\b)[^.\n]{{0,40}}\b(?:at )?any ?time\b|"
                         r"\b(?:accept(?:ed|ing)?|submit|apply|enter|register|open)\b[^.\n]{0,24}\bthroughout the (?:year|season)\b|"
                         rf"\bnext (?:submission |entry |application )?deadline\b|\b(?:registration|entry|application) form\b|\bcoming soon\b|\b(?:next|upcoming) (?:{_EVENT}|edition|season|round) (?:starts|begins|opens|will (?:start|begin|open|be held|take place))\b|"
                         r"\b(?:phase|round|stage) (?:\d|two|three|ii|iii) (?:is (?:now )?open|opens|will open|begins|starts)\b", re.I)
# 「不再受理報名」「We are not currently accepting applications」；「not yet open」是還沒開始
_NO_MORE = re.compile(r"(?:不再|停止|恕不|不予|暫不)(?:接受|受理|開放)?$|(?<!why )\b(?:not(?! yet)|no longer)\b[^.!?:;,\n]{0,14}$|n['’]t\b(?! (?:forget|miss|wait|delay|hesitate))[^.!?:;,\n]{0,14}$", re.I)


_SHUT_NOW = re.compile(r"\b(?:no longer|not(?! yet))\b[^.\n]{0,12}\bopen$", re.I)   # 「Registration is no longer open」
# 「2026 秋季賽競賽主題搶先公開，報名時程將陸續公布」：那一季過完了，就不是快開始了
_SEASON = re.compile(r"(20\d\d)\s*年?\s?([春夏秋冬])季")
_SOON = re.compile(r"[春夏秋冬]季|即將|陸續|搶先|敬請")
_NEXT_SEASON = {"春": 6, "夏": 9, "秋": 12, "冬": 15}   # 下一季從幾月開始


def _season_over(text: str, m: re.Match[str]) -> bool:
    """這一則（前後三行之內）寫的是哪一年的哪一季，而且那一季已經過完了。"""
    last = None
    for last in _SEASON.finditer(text, max(0, m.start() - 400), m.end()):
        pass
    if last is None or text.count("\n", last.start(), m.start()) > 2 or (after := re.findall(r"[春夏秋冬](?=季)", text[last.end():m.end()])) and after[-1] != last[2]:  # 「感謝參與 2026 秋季賽，春季賽即將展開」說的是下一季
        return False
    month = _NEXT_SEASON[last[2]]
    return date(int(last[1]) + (month > 12), (month - 1) % 12 + 1, 1) <= date.today()


def still_open(text: str, since: date | None = None) -> bool:
    """頁面說還在收件，或下一次快開始了。「Registration opens January 5, 2026」寫著過去哪一天的不算；那一天在 since（公布得獎者的日子）之後的，是下一屆。"""
    for m in _STILL_OPEN.finditer(text):
        line, _, below = text[m.end():m.end() + 60].partition("\n")
        begin = max(text.rfind("\n", 0, m.start()) + 1, m.start() - 24)
        if _NO_MORE.search(text[begin:m.start()]) or _SHUT_NOW.search(m[0]) and not re.match(r"\s*yet\b", line, re.I) or _SOON.match(m[0]) and _season_over(text, m):
            continue
        found = [f.value for f in _dates_in(line) if f.start <= 24][:1] or [f.value for f in _dates_in(_STOP.split(text[begin:m.end()])[-1])][-1:]
        if not found and ("延長" in m[0] or _FROM_WHEN.search(m[0]) and not re.search(r"\w", line + text[begin:m.start()])):  # 時程表、消息列表：日期自成一行，在下面或上面
            above = text[max(0, m.start() - 60):m.start()].rstrip().rsplit("\n", 1)[-1]
            found = [f.value for s in (below.split("\n")[0], above) if _cell(s) == "D" for f in _dates_in(s)]
        if not found or max(found) >= date.today() or since and max(found) > since:
            return True
    return False


# 上一屆的事：「上屆得獎名單」「Past winners」「Last year's competition was held on …」
_LAST_TIME = re.compile(r"[上前]一?[屆届]|去年|[往歷][屆届年]|\b(?:past|previous|last year|archives?|hall of fame)\b", re.I)
# 「2027報名」「Stay tuned for the Zorb Challenge 2027」講的是下一屆；獎狀明年才寄、選單上別的會議寫的年份不是
_THIS_KIND = re.compile(r"賽|[盃杯]|大賞|獎(?![狀金品項])|黑客松|駭客松|徵[件選稿]|報名|"
                        r"\b(?:contests?|competitions?|challenges?|hackathons?|awards?|prizes?|seasons?|regist\w+|appl(?:y|ications?)|entries|submissions?)\b", re.I)
_ORDINAL_NAME = re.compile(r"第\s*(?:\d{1,3}|[一二三四五六七八九十]{1,3})\s*[屆届]|(?<!\d)\d{1,3}(?:st|nd|rd|th)\b", re.I)
_SENT_LATER = re.compile(r"[核頒寄補][發送]|領取|匯款|撥款|頒獎|\bcertificates?\b|\bceremony\b", re.I)
_NTH_NO = re.compile(r"第\s*(\d{1,3}|[一二三四五六七八九十]{1,3})\s*[屆届]")
# 已經公布得獎者。「得獎名單將於十二月公布」「Winners will be announced」是還沒發生的事
_ALREADY = r"[得獲]獎(?:名單|作品|者)?業?已經?(?:於[^\n。;,]{0,20})?(?:公[告布佈]|揭曉|出爐)"   # 「得獎名單已於5月20日公告」：明說已經公布了
_RESULTS_OUT = re.compile(_ALREADY + r"|\bhas been won by\b|\bwinners?['’]? announcement\b|\bwinners? (?:(?:have|has) been|were|was) (?:announced|selected|named|crowned)\b|\bcongratulations to (?:all )?(?:of )?(?:the|our)\b[^.\n]{0,40}\bwinners?\b|"
                          r"恭喜(?!本[校系院所]|我[校系院])[^\n。]{0,12}[得獲]獎|[得獲]獎(?:名單)?(?:公告|公[布佈]|出爐|揭曉)|(?:^|\n)[^\n。,;]{0,30}[得獲]獎名單(?=[】》」\])]|[^\S\n]{0,3}(?:[-–—:|]|\n|$))", re.I)
_NOT_OUT_YET = re.compile(r"將|預計|另行|核定|評定|決定|產生|選出|確認|方式|時間|日期|公[告布佈]後|揭曉後|於[^\n]{0,20}公[告布佈]|\b(?:after|once|when|until|before|if|as soon as)\b[^.\n]{0,40}\bwinners?\b", re.I)  # 競賽辦法在說明怎麼評選、公布以後的事
# 初賽的名單、每個月或每一階段各公布一次的，不是整場結束了
_PARTLY = re.compile(rf"[初複預區]賽|[初複]選|第\s*[一二三四五六\d]\s*(?:階段|[季梯波輪期])|第\s*[一二三四五六七八九十\d]{{1,3}}\s*[週周回場次]|[上下]半年|[春夏秋冬]季|[本上每][週周月季]|[北中南東]區(?!域|\S{{0,4}}(?:局|署|處|所|中心|公司|辦公室|分會|校區))|(?:資格|熱身|校內)賽|"
                     rf"早鳥|抽獎|摸彩|問卷|滿意度|票選|人氣獎|(?:logo|標誌|吉祥物|標語|口號|海報)\S{{0,2}}徵選|(?<![a-z\d])q[1-4](?![a-z\d])|\b(?:spring|summer|fall|autumn|winter|regional|qualif\w+)\b|(?:\d{{1,2}}|[一二三四五六七八九十]{{1,2}})\s*月份?\s*(?:[得獲]獎|優勝)|\b(?:phase|round|stage|week|quarter|month)\b|\bmonthly\b|(?<![a-z]){_MON} (?:\d{{4}} )?winners?\b", re.I)
_EARLIER_STAGE = re.compile(r"[初複預區]賽|[初複]選")
_STOP = re.compile(r"[。;!?]|\.\s")
_REVEALED = re.compile(r"[屆届](?![^\n。]{0,4}(?:[主賽命議]題|題目|評審|獎[金項]|日期|時程|地點))[^\n。]{0,4}揭曉")   # 「第11屆主題揭曉」是在徵件
# 公布得獎者之後才出現的這些，是下一屆的
_NEW_CALL = re.compile(r"說明會|(?:簡章|辦法|[主賽]題|題目|規則)\s?(?:公[告布佈]|發[布佈]|上線|出爐)|(?:公[告布佈]|發[布佈])[^\n。]{0,8}(?:簡章|辦法|[主賽]題|題目|規則)|\bregistrations? (?:opened|opens|started|begins)\b|\bcall for (?:entries|teams|submissions|proposals)\b", re.I)
_FOR_WINNERS = re.compile(r"[得獲]獎|入[選圍]|錄取|晉級|行前|領獎|輔導|出國|培訓|參展")   # 公布名單以後辦給得獎者的說明會
_WON_BY = re.compile(r"\bhas been won by\b", re.I)
_WINNER = re.compile(r"特優|優等|佳作|[冠亞季]軍|第一名|[金銀銅]牌|頒獎|\b(?:won|wins|first (?:prize|place)|winners?)\b", re.I)
_REVISED = re.compile(r"更新|修[訂正改]|通過|生效|實施|核備|\b(?:updated?|revised|effective|amended|modified)\b", re.I)  # 競賽辦法是哪一天改的
RESULTS_OLD = 60   # 公布得獎者、頁面上最晚的日期也過了幾天之後，就當作辦完了


def editions(text: str) -> list[int]:
    """文字裡提到第幾屆：「第九屆」「第 10 屆」是 [9, 10]，「11th」是 [11]。"""
    small = lambda s: int(s) if s.isdecimal() else (int(_DIGITS.get(s[0], "1")) * 10 + int(_DIGITS.get(s[-1], "0")) if "十" in s else int(_DIGITS[s[-1]]))  # noqa: E731
    return [small(m[1]) for m in _NTH_NO.finditer(text)]


def _span(text: str) -> tuple[int, int] | None:
    """文字裡寫的是哪一年：「114學年度」是 (2025, 2026)，「2025」是 (2025, 2025)。日期裡的年份不算。"""
    text = undate(text)
    if school := school_year(text):
        return school, school + 1
    return (year, year) if (year := latest_year(text)) else None


def _before(a: tuple[int, int] | None, b: tuple[int, int] | None) -> bool:
    """a 是不是比 b 早的一屆。「114學年度」和「2026」可能是同一屆。"""
    return bool(a and b) and (a[1] < b[0] or a[0] < a[1] and b[0] < b[1] and a[0] < b[0])


def _of_a_part(line: str, title: str) -> bool:
    """只公布了一部分：初賽、北區、第三週的名單。名稱裡本來就有的「北區」「第12回」不算。"""
    return any(_EARLIER_STAGE.match(m[0]) or m[0].lower() not in title.lower() for m in _PARTLY.finditer(line))


def _new_call(said: str) -> bool:
    """日期旁邊寫著新一屆的說明會、簡章公告。"""
    return any(_NEW_CALL.search(s) and not ("說明會" in s and _FOR_WINNERS.search(s)) for s in said.split("\n"))


def _says_beside(text: str, f: Found) -> str:
    """日期那一行；日期自成一行的，加上前後各一行。"""
    a, b = text.rfind("\n", 0, f.start) + 1, text.find("\n", f.end)
    b = len(text) if b < 0 else b
    return text[a:b] if _cell(text[a:b]) != "D" else "\n".join((text[max(0, a - 60):a].rstrip().rsplit("\n", 1)[-1], text[b:b + 60].lstrip().split("\n", 1)[0]))


def results_out(text: str, title: str = "") -> date | None:
    """網頁已公布這一屆的得獎者，之後也沒有別的日子、沒說還在報名：回傳頁面上最晚的日期。

    要看得出真的公布了：同一行或緊鄰的一行寫著哪一天，或寫明是哪一年、第幾屆的。選單上的「得獎名單」、去年的、分階段公布的都不算。
    """
    text, title = main_part(normalize(text)), normalize(title)
    today, ever, mine = date.today(), 9999, _span(title)
    said, when, seen, dates = [(title, ever)] if _REVEALED.search(title) else [], None, -1, None  # said 是（那一行, 哪一年的；看不出來是 ever）
    for m in _RESULTS_OUT.finditer(text):
        begin, end = text.rfind("\n", 0, m.start() + 1) + 1, text.find("\n", m.end())
        end = len(text) if end < 0 else end
        if end - begin > 200:  # 一整段話，只看那一句
            begin, end = max(begin, m.start() - 200), min(end, m.end() + 200)
            begin = max((x.end() for x in _STOP.finditer(text, begin, m.start())), default=begin)
            end = x.start() if (x := _STOP.search(text, m.end(), end)) else end
        if begin == seen:  # 同一行看一次就好
            continue
        seen = begin
        line, above = text[begin:end], text[max(0, begin - 90):begin].rstrip().rsplit("\n", 1)[-1]
        if _NOT_OUT_YET.search(line) and not re.search(_ALREADY, line) or _of_a_part(line, title) or _LAST_TIME.search(line) or len(above) <= 30 and _LAST_TIME.search(above) or _before(_span(line), mine):  # 「往屆成果／得獎名單」；名稱寫115學年度，這裡是114的
            continue
        dates = find_dates(text) if dates is None else dates
        below = text[end:end + 90].lstrip().split("\n", 1)[0]
        on = [f for f in dates[bisect_left(dates, begin, key=lambda f: f.start):] if f.end <= end][:1] or [f for s in (above, below) if _cell(s) == "D" or _WINNER.search(s) for f in _dates_in(s)]
        if past := [f.value for f in on if f.value <= today]:
            when = max(past + [when or date.min])
            said.append((line, max(past).year))
        elif (year := latest_year(undate(line))) and year <= today.year or editions(line) or _WON_BY.search(line):
            said.append((line, year or ever))
    lines = "\n".join(line for line, _ in said)
    year = max((y for _, y in said), default=ever)
    since = when or (date(year, 12, 31) if year < ever else None)  # 只寫「2025得獎名單」：2026 年開始報名的是下一屆
    if not said or still_open(text, since) or _ORDINAL_NAME.search(title) and not editions(lines) and not latest_year(undate(lines)):  # 名稱寫第十一屆，那一則沒說是第幾屆的：多半是上一屆
        return None
    last = max((f.value for f in dates or find_dates(text) if not _REVISED.search(text[max(text.rfind("\n", 0, f.start) + 1, f.start - 60):f.end + 12].split("\n")[0])), default=None)
    if not last or (today - last).days <= RESULTS_OLD or year < last.year - 1 or not when and year < last.year and last.month > (8 if "學年" in lines else 6):  # 選單上「2023競賽得獎名單」，頁面在講 2026 年的
        return None
    if not since and still_open(text, last - timedelta(1)):  # 「第10屆得獎名單」沒說是哪一年，頁面上最晚的日子是「開始報名」：在報名的是下一屆
        return None
    if any(f.value > (since or last - timedelta(1)) and _new_call(_says_beside(text, f)) for f in dates or find_dates(text)):
        return None
    words = set(re.findall(r"[a-z]{4,}", title.lower()))
    page = "\n".join([title] + [ln for ln in FOOTER.sub(" ", text).split("\n") if not _SENT_LATER.search(ln)
                                and (_THIS_KIND.search(ln) or words & set(re.findall(r"[a-z]{4,}", ln.lower())))])
    if (year := latest_year(page) or 0) > last.year and year >= today.year or max(editions(page), default=0) > max(editions(lines), default=999):  # 已經在講下一屆了
        return None
    return last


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
_STAGE_AFTER = re.compile(r"決賽|複賽|頒獎|上傳|繳交|提交|\bfinals?\b", re.I)


# 日期旁邊的字說的是哪一種日子；兩種都有時看靠後的：「競賽報名日期」是報名，「開放報名的比賽日期」是比賽
_HELD_WORD = re.compile(r"決賽|活動|舉辦|舉行|頒獎|比賽|競賽|初賽|event|final|held|\b(?:competition|contest|hackathon|challenge)\b", re.I)
_OTHER_WORD = re.compile(r"報名|徵件|收件|投稿|徵稿|受理|申請|\b(?:regist|appl|submi|entr(?:y|ies)\b)", re.I)
_NOTICE_WORD = re.compile(r"公告|發[布佈]|說明會")
_KICKOFF = re.compile(r"開始|開放|啟動|受理|起跑|(?:^|\s)起|\b(?:open|begin|start)(?:s|n?ing)?\b", re.I)
_CLAUSE = re.compile(r"[\n，,。;；|｜]")
_NO_LABEL = re.compile(r"[\W_]*(?:日期|時間|date|time|when)?[\W_]*", re.I)
_CLOCK_AFTER = re.compile(r" ?(?:\([^)\n]{1,3}\))? ?(?:(?:上午|下午|中午)? ?\d{1,2}[:：時]\d{0,2}分?)?[ :：–—-]{0,4}")


def _said_of(text: str, f: Found) -> str:
    """日期旁邊寫的是什麼日子：「比賽日期：」「(二)開始報名」。只看同一行、同一句；日期自成一行時看上一行；上一行是表頭就看下一行。"""
    lead = text[max(0, f.start - 40):f.start]
    before = _CLAUSE.split(undate(lead))[-1]
    after = _CLAUSE.split(undate(text[_CLOCK_AFTER.match(text, f.end).end():f.end + 40]))[0]
    if re.search(r"[:：]", after) or not _NO_LABEL.fullmatch(before) and not re.match(r"起|開始|開放|啟動|受理", after):  # 後面是下一個日期的標籤
        after = ""
    if _NO_LABEL.fullmatch(before) and _NO_LABEL.fullmatch(after):
        before = undate(lead).rstrip("\n :：").rsplit("\n", 1)[-1]
        if _TABLE_HEAD.search(before) or _kind(before) < 0:  # 「活動時程／2026/12/1／開始報名」：上一行是表頭，說的是什麼寫在下一行
            below = undate(text[f.end:f.end + 100]).lstrip("\n :：").split("\n", 1)[0]
            before = below if _kind(below) > 0 else before
    return f"{before.strip()} {after}"


def _carry_year(text: str, anchor: Found | None, pos: int, month: int, day: int, span: tuple[date, date] | None = None) -> int | None:
    if anchor is None or pos - anchor.end > 200:
        return None
    later = (month, day) > (anchor.value.month, anchor.value.day)
    if _RANGE.fullmatch(text[anchor.end:pos]):  # 「2026年10月1日至12月31日」是同一段期間；跨年的由 _range_end 補
        return anchor.value.year
    said = _said_of(text, anchor)
    last = lambda p: max((m.start() for m in p.finditer(said)), default=-1)  # noqa: E731
    entry, notice = last(_OTHER_WORD), last(_NOTICE_WORD)
    event = last(_HELD_WORD) > max(entry, notice)
    # 「程式上傳 2027/1/20 截止，報名截止 10/14」：報名在那個階段之前，不會是 2027 年 10 月
    if (month - anchor.value.month) * 30 + day - anchor.value.day > 183 and max(entry, notice) < 0 and _STAGE_AFTER.search(text, max(0, anchor.start - 40), anchor.start):
        return None
    # 活動日之後才截止不合理，多半是前一年，無法確定就不猜。
    if later and event:
        return None
    # 公告列表上一列「報名至 2027/1/31 止」，下一列「另一場報名至 12 月 31 日止」：多半是今年底，不是再過一年
    if (month - anchor.value.month) * 30 + day - anchor.value.day > 183 and entry >= 0 and not _KICKOFF.search(said) and "\n" in text[anchor.end:pos] and (
            _OTHER_WORD.search(_said_of(text, Found(anchor.value, pos, _DATE.match(text, pos).end())))):
        return None
    year, gap = anchor.value.year, (anchor.value.month - month) * 30 + anchor.value.day - day
    if later or event:
        return year
    # 「說明會 2026年12月20日，報名至1月15日止」是隔年的 1 月：開始報名、說明會之後才會截止。這時不看名稱寫哪一屆，「2026 某某競賽」也可能十二月才開始報名。
    after = not _LATER_STAGE.search(said) and (45 if entry >= 0 and _KICKOFF.search(said) else 60 if "說明會" in said else 0)
    early = span and (year, month, day) < span[0].timetuple()[:3] and span[0] <= anchor.value  # 名稱寫明是哪一屆的，不會在那一屆之前
    if gap > (after or (60 if early else 183)) and (after or not (span and (year + 1, month, day) > span[1].timetuple()[:3])):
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


def _next_spring(text: str, rows, i: int, year: int) -> bool:
    """四月就公告「115 學年度，3月31日截止」：今年的那一天已經過了，說的是隔年春天。「3月1日~5月31日」這種跨到五月以後的，就是今年的。"""
    m, _, *day, _ = rows[i]
    if i + 1 < len(rows) and (end := [*rows[i + 1][2:4]]) >= day and _TO.fullmatch(text, m.end(), rows[i + 1][0].start()):
        day = end
    return day[0] <= 4 and (year, *day) < date.today().timetuple()[:3]


_WEEK = {c: i for i, c in enumerate("一二三四五六日")} | {"天": 6} | {d: i for i, d in enumerate(("mon", "tue", "wed", "thu", "fri", "sat", "sun"))}
_WEEK_NAME = r"(mon|tue|wed|thu|fri|sat|sun)(?:s|nes|rs|ur)?(?:day)?"
_WEEK_AFTER = re.compile(rf"\s*[(（]\s*(?:(?:星期|週|周|禮拜)?\s*([一二三四五六日天])|{_WEEK_NAME}\.?)\s*[)）]|[^\S\n]*(?:星期|週|周|禮拜)([一二三四五六日天])", re.I)
_WEEK_BEFORE = re.compile(rf"\b{_WEEK_NAME}\b\.?,?[^\S\n]*(?:the[^\S\n]+)?$", re.I)


def _weekday(text: str, m: re.Match[str]) -> int | None:
    """日期旁邊寫的是星期幾；沒寫就是 None。"""
    w = _WEEK_AFTER.match(text, m.end()) or _WEEK_BEFORE.search(text[max(0, m.start() - 16):m.start()])
    return _WEEK[next(g for g in w.groups() if g).lower()] if w else None


def _old_year(text: str, m: re.Match[str], year: int, month: int, day: int, begins: date) -> bool:
    """「2027年某某競賽」寫「115年2月19日(五)」：比這一屆還早，星期卻對得上隔年的同一天，是年份忘了改。"""
    try:
        wrong, right = date(year, month, day), date(year + 1, month, day)
    except ValueError:
        return False
    return wrong < begins <= right and (said := _weekday(text, m)) is not None and wrong.weekday() != said == right.weekday()


def _year_by_weekday(text: str, m: re.Match[str], month: int, day: int, newest: int | None) -> int | None:
    """「報名至 12/7 (一)」：頁面提到的最新年份或前一年裡，哪一年的這一天是星期一。都不是就不猜（主辦偶爾會寫錯）。"""
    if not newest:  # 先看這個：整頁沒寫年份時，不必對每個日期都找一次星期
        return None
    if (want := _weekday(text, m)) is None:
        return None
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


def _dates_in(text: str) -> list[Found]:
    """短短一行裡寫明年份的日期。不經過整頁的快取，以免把整頁的結果擠掉。"""
    found = []
    for m in _DATE.finditer(text):
        if (p := _parts(m)) and p[0]:
            try:
                found.append(Found(date(*p), m.start(), m.end()))
            except ValueError:
                pass
    return found


@lru_cache(maxsize=8192)
def _day_in(line: str) -> date | None:
    return next((f.value for f in _dates_in(line)), None)


def undate(text: str) -> str:
    """拿掉完整或只寫月日的日期。「2026-12-20 某某競賽開始報名」的 2026 是消息的日期，不是競賽的年份。"""
    return _DATE.sub("|", text)


_NOW_IS = re.compile(r"[\s)\]>→⇒:,、;~–—-]*(?:(?:已|現|再|又|並|因故)*(?:延長|展延|延期|順延|延後|延|改|變更|調整|更新|新)\S{0,8}?\s*[至到為:]?|(?:(?:has|have|been|is|now|new|further|final|deadline|date|extended|updated|changed|moved|revised|postponed|to|until|till)\W+)+)?[\s(:]*(?:(?:mon|tue|wed|thu|fri|sat|sun)[a-z]*\.?,?\s+)?", re.I)


def new_day_after(old: str, new: str) -> bool:
    """old 是劃掉的字，new 是緊接在後面的：後面是不是寫了取代它的新日期。「延長至1/15」「報名截止：1/15」是；「初賽：1/20」是另一個項目。"""
    old, new = normalize(old), normalize(new)
    if not (was := [*_DATE.finditer(old)]) or not (now := _DATE.search(new)):
        return False
    before, after = (re.sub(r"[\W_]+", "", s) for s in (old[:was[0].start()], old[was[-1].end():]))
    gap, said = new[:now.start()], re.sub(r"[\W_]+", "", new[now.end():now.end() + 40])
    if len(before) > 1 and re.sub(r"[\W_]+", "", gap) == before:  # 同一個項目再寫一次
        return True
    return bool(_NOW_IS.fullmatch(gap)) and (len(after) < 2 or said.startswith(after))


def find_dates(text: str, default_year: int | None = None, since: date | None = None, span: tuple[date, date] | None = None) -> list[Found]:
    """找出所有日期。

    沒寫年份時，只沿用前文 200 字內「完整日期」的年份。競賽名稱裡的年份不算數：
    「2027 某某競賽 報名11月13日截止」通常指 2026 年 11 月。
    仍無法判斷時使用 default_year，沒有給就略過。span 是名稱寫明的那一屆落在哪段期間（見 edition）。
    """
    out: list[Found] = []
    unsaid: list[tuple[int, int, int, int]] = []  # (月, 日, 起, 迄)：看不出是哪一年
    anchor: Found | None = None
    rows = _written(text)
    for i, (m, y, mo, d, by_week) in enumerate(rows):
        sure = bool(y)
        if y and span and _old_year(text, m, y, mo, d, span[0]):
            y += 1
        if since and anchor and _RANGE.fullmatch(text[anchor.end:m.start()]):  # 「115年4月15日至6月5日」是同一段期間
            y = y or anchor.value.year
        y = y or by_week
        if not y and since:
            y = _year_after(since, mo, d)
            if span and (y, mo, d) > max(span[1], since + timedelta(days=240)).timetuple()[:3]:  # 十二月才發布、寫「10月15日截止」：是兩個月前，不是下一屆的十月
                y -= 1
        elif not y and not (y := _carry_year(text, anchor, m.start(), mo, d, span)) and default_year:
            # 「115 學年度」的 1 到 7 月是 2027 年；開學前就公告的才是 2026 年
            y = default_year + bool(span and (default_year, mo, d) < span[0].timetuple()[:3] and (span[0] <= date.today() or _next_spring(text, rows, i, default_year)))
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
    for (mo, d, a, b), then in zip(unsaid, [*unsaid[1:], None]):  # 期間的另一端跟著同一年：「徵件時間:4月10日 – 7月10日」
        k = bisect_left(out, a, key=lambda f: f.start)
        if k < len(out) and out[k].start == a:
            continue
        if k and _TO.fullmatch(text, out[k - 1].end, a):
            near = out[k - 1].value
            y = near.year + ((mo, d) < (near.month, near.day))
        elif k < len(out) and _TO.fullmatch(text, b, out[k].start):
            near = out[k].value
            y = near.year - ((mo, d) > (near.month, near.day))
        elif k < len(out) and out[k].sure and out[k].start - b <= 120 and _is_final(text, out[k]):  # 「12月31日 報名截止／2027/2/20 決賽」：決賽之前最近的那一天
            near = out[k].value
            y = near.year - ((mo, d) > (near.month, near.day))
            if not 7 <= (near.year - y) * 365 + (near.month - mo) * 30 + near.day - d <= 270 or span and near < span[0]:  # 名稱寫 2027，決賽卻在 2025：那是往屆的
                continue
            if then and then[:2] < (mo, d) and _TO.fullmatch(text, b, then[2]) and (y + 1, *then[:2]) > (near.year, near.month, near.day):  # 「12月1日至1月31日」不會在 12/20 決賽
                continue
        else:
            continue
        try:
            out.insert(k, Found(date(y, mo, d), a, b))
        except ValueError:
            pass
    return [replace(f, value=f.value.replace(year=next(iter(ys)))) if not f.sure and len(ys := years.get((f.value.month, f.value.day), set())) == 1 else f for f in out]


_FINAL_ROW = re.compile(r"\W*(?:現場|實體|全國)?(?:總?決賽|頒獎典禮|成果發表會?|(?:grand )?finals?(?: (?:event|round|competition))?|awards? ceremony)(?:暨\S{2,8})?(?:日期|時間)?\W*", re.I)


def _is_final(text: str, f: Found) -> bool:
    """時程表裡這一天是決賽、頒獎：同一行或上下一行只寫著這幾個字。「決賽名單公告」是消息，不算。"""
    a, b = text.rfind("\n", 0, f.start) + 1, text.find("\n", f.end)
    b = len(text) if b < 0 else b
    if row := (text[a:f.start] + text[f.end:b]).strip(" :：(（)）,，"):
        return bool(_FINAL_ROW.fullmatch(re.sub(r"^\([^)]{1,3}\)\s*", "", row)))
    return any(_FINAL_ROW.fullmatch(s) for s in (text[max(0, a - 30):a].rstrip().rsplit("\n", 1)[-1], text[b:b + 30].lstrip().split("\n", 1)[0]))


_DAY_END = re.compile(r"\s*(?:\([^)]{1,3}\))?\s*(?:[~～–—-]|至|到)\s*(3[01]|[12]\d|0?[1-9])\s*日")


_SHORT_END = re.compile(r"\s*(?:\([^)]{1,3}\))?\s*[~～–—-]\s*(1[0-2]|0?[1-9])\.(3[01]|[12]\d|0?[1-9])(?![\d.])(?!\s*[萬元%])")


_NEXT_ITEM = re.compile(r"[^\S\n]*(?:\([^)\n]{1,6}\))?[^\S\n]*(?:[初複決][賽審選]|頒獎|比賽|競賽|公[布佈告]|評[審選]|成果|入圍|(?:semi-?)?finals?\b|demo\b|results?\b|awards?\b|winners?\b|judging\b)", re.I)  # 「報名截止 1/15 → 3/6 決賽」的箭頭是下一個項目
_ARROW = re.compile(r"\s*(?:\([^)\n]{1,6}\))?[^\S\n]*(?:→|➔|➜|⇒|=>|->)[^\S\n]*")  # 「報名截止：2027/1/5 → 2027/1/15」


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
        if nxt.value > cur.value and _ARROW.fullmatch(text, cur.end, nxt.start):
            return cur if _NEXT_ITEM.match(text, nxt.end) else nxt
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


# ---- 時程表：標籤和日期誰在前面 ----
# 「8月1日／開始報名／9月30日／報名截止／10月20日」拆成一行一行後，報名截止的前後都是日期，要看整張表的頭尾才知道說的是哪一個
_FILLER = re.compile(r"[\W\d_]+|[上中下]午|午夜|凌晨|晚上|星期|禮拜|[週周一二三四五六日至到止起年月時點分]|"
                     r"(?<![a-z])(?:(?:mon|tues?|wed(?:nes)?|thu(?:rs)?|fri|sat(?:ur)?|sun)(?:day)?|[ap]\.?m|noon|midnight|eastern|pacific|central|mountain|standard|daylight|local|time|"
                     r"utc|gmt|aoe|[ecmpj][sd]?t|cest|at|on|by|to|from|until)(?![a-z])", re.I)
_VAGUE = re.compile(rf"(?:20\d\d\s*年\s*)?\d{{1,2}}\s*月(?:[上中下]旬|底|初)?|(?<![a-z])(?:early|mid|late)?[ -]?{_MON}(?![a-z])(?:,?\s*20\d\d)?|(?<![a-z])(?:tb[acd]|to be (?:announced|confirmed|determined))(?![a-z])|待定|未定|即日|(?:另行|擇[期日]|待)(?:公[告布佈]|通知|舉[辦行])", re.I)
_STAGE = re.compile(r"報名|徵件|收件|投稿|徵稿|繳[交件]|送件|申請|截止|開[始放跑幕]|啟動|說明會|[初複決][賽審選]|公[布佈告]|揭曉|頒獎|入圍|得獎|錄取|通知|結果|名單|比賽|競賽|國際賽|活動|展[覽出期]|成果展|工作坊|營|發表|評[審選]|面試|測驗|[集培]訓|輔導|寄發|"
                    r"regist|applica|submi|deadline|(?<![a-z])due(?![a-z])|open|clos|final|winner|announc|notif|kick|award|demo|judg|competition|contest|hackathon|workshop|session|ceremony|"
                    r"result|round|launch|releas|begin|start|(?<![a-z])ends?(?![a-z])|conference|presentation|qualif", re.I)
_HEADING = re.compile(r"第\s?[\d一二三四五六七八九十]{1,4}\s?屆|(?<!\d)20[12]\d(?!\d)|時程|日程|賽程|流程|行程|時間表|方式|辦法|規則|資格|對象|地點|場地|獎[項勵金]|簡章|費用|單位\s*(?:[:：]|$)|說明(?!會)|須知|事項|資訊|網[址站]|連結|聯絡|附件|下載|表單|名額|人數|主題|"
                      r"^\W*(?:重要|相關|主要)?(?:日期|時間)\W*$|schedule|timeline|(?:important|key|critical|upcoming|main) (?:dates|deadlines)|^\W*dates|milestone|calendar|how to|guideline|eligib|contact|"
                      r"about|faq|sponsor|location|venue|(?<![a-z])(?:now|here|your)(?![a-z])|^\W*(?:registration|register|submissions?|submit|apply|prizes?|awards?|rules|events?|competitions?|contests?|results?|deadlines)\W*$|"
                      r"[.。!！?？]\s*$", re.I)
# 資料卡的下一欄或按鈕，不是時程表的項目：「活動類型」「Registration fee」「立即報名」
_FIELD = re.compile(r"(?:類型|類別|類組|種類|名稱|內容|性質|形式|型態|項目|組別|主題|領域|簡介|介紹|語言|狀態|標籤|官網|網頁|海報|圖片|獎金)\W*$|^\W*(?:立即|我要|馬上|前往|點我|點此)|"
                    r"(?<![a-z])(?:types?|formats?|links?|status|fees?|themes?|categor(?:y|ies)|names?|details?|info|languages?|levels?|modes?|topics?|tags?|website|description|overview|tracks?|criteria)\W*$|"
                    r"^\W*(?:open to|view|see|visit|read|share|follow|download|more|learn|click|go to|back to)(?![a-z])|^\W*(?:registration|application|entry|submission) forms?\W*$", re.I)
# 一定寫在日期前面的欄位名稱
_DATE_NAME = re.compile(r"(?:刊登|張貼|發[布佈]|更新|公告|上架)(?:日期?|時間)|(?<![a-z])(?:event|posted|posting|published|updated|start|end) (?:dates?|on)(?![a-z])|(?<![a-z])(?:runs? from|held on|date posted)(?![a-z])|^\W*when\W*$", re.I)
_PROSE = re.compile(r"[。;；!！?？]|[,，]\s*\S{6}|截止[後前]|公告|通知|消息|提醒|延長|展延|延[期後]|順延|(?-i:[a-z]{2}\. [A-Z])|(?<![a-z])(?:extended|soon|reminder|approach\w*|has|have|is|are|was|were|will|still)(?![a-z])", re.I)
_ELSEWHERE = re.compile(r"(?:尚未|還沒有?|仍未)(?:截止|公[布佈告]|確定|決定)|(?:期限|時間|日期?|[止件稿])\s*[:：]?\s*(?:[請詳]見|請參)|另[行定訂]|[待未]定|"
                        r"(?<![a-z])(?:tb[acd]|to be (?:announced|confirmed)|not (?:yet )?(?:been )?(?:closed|announced|confirmed|set)|see (?:the|our|website|details|below|rules|flyer|brochure|guidelines))(?![a-z])", re.I)
_COUNTDOWN = re.compile(r"倒數|(?<![a-z])(?:countdown|coming)(?![a-z])", re.I)
_UNSAID = re.compile(rf"(?<!或)(?:額滿|報滿)|(?<![a-z])(?:(?:when|until|once|if|is|are) full|rolling|(?:hours?|days?|weeks?) (?:before|prior)|on (?:our |the )?web ?site|by the deadline)(?![a-z])|{_COUNTDOWN.pattern}", re.I)
_NO_DAY = re.compile(rf"即日|{_ELSEWHERE.pattern}|{_UNSAID.pattern}", re.I)
_REMARK = re.compile(r"(?<=截止)[\s、,，/;；|｜–—-]*[(（]?\s*(?:或)?(?:名額|人數|隊數)?(?:已?額滿|報滿)[^\n。,，;；]{0,8}|\(?\bor (?:when|until|once|if) (?:\w+ ){0,3}full\b\)?", re.I)  # 「報名截止、額滿為止」「Registration closes (or when full)」只是附註
# 日期和「報名截止」寫在同一列時，後面的「詳見簡章」「（若額滿則提前截止）」「(see website)」只是附註。要隔開才算：「報名截止日請見簡章」是沒說哪一天
_ROW_REMARK = re.compile(r"(?:(?<=截止)|(?<=截止日)|(?<=截止日期)|(?<=截止時間))[\s、,，/;；|｜–—(（-]+(?:(?:名額|人數|隊數)?(?:有限)?[\s,，、]*[若如或]?(?:已?額滿|報滿)|敬?請?(?:[詳參][見閱情]|見)(?!面))[^\n]*|"
                         r"(?<=[a-z])(?:\s*[|–—(-]|[.;,])\s*(?:please )?(?:see|check|visit|refer to)\b[^\n]*", re.I)
_PERIOD = re.compile(r"^(?!.*(?:截止|\b(?:end|clos|last))).*(?:(?:期間|時間|時程|時段)\W*$|\b(?:period|window|dates)\W*$)", re.I)  # 「受理報名期間」旁邊只有一個日期：那不是期間
_ROW_HEAD = re.compile(r"[\W\d_]*|[^\n]{0,30}[|｜]\s*")  # 這一列的日期前面只有編號，或是另一格
_CLOSES = re.compile(r"(?:報名|徵件|收件|投稿)?截止")
_AT_TIME = re.compile(r"\bat (?:midnight|noon|\d)", re.I)  # 「March 6／Submissions close at midnight」：上面可能是比賽日
_LED = re.compile(r"[|｜:：–—-]\s*$")  # 「January 13, 2027 |」「October 30, 2026:」：日期後面接的就是說明
_DASH = re.compile(r"\s*[–—-]\s")
_ONLY_OPENS = re.compile(r"(?!.*(?:截止|結束|最後|clos|deadline|due|(?<![a-z])ends?(?![a-z])|last))(?=.*(?:開始|開放|啟動|begin|start|open|launch))", re.I)
# 研討會另外徵求的、錄取或晉級之後才要辦的登記，不是參賽。may：有的參賽者就是展出者、發表者，沒有別的截止日才用；crowd：黑客松的 attendee 就是參賽者，研討會的才是聽眾
_ASIDE = re.compile(r"(?:special session|workshop|tutorial|panel|symposium)s? (?:organi[sz]ation )?proposals?|"
                    r"(?<![a-z])(?:(?P<may>expo|exhibitor|presenter|author|mentor|coach)|(?P<crowd>attendee)|conference|visitor|spectator|audience|volunteer|judge|sponsor|finalist|hotel|banquet|vendor|media|press|guest|staff)s?'? registration", re.I)
_WITH_TEAM = re.compile(r"\b(?:team|student|participant|competitor)s?(?: (?:leader|captain|member)s?)?\s?(?:[/&+,]|and|or)\s?$", re.I)
_GATHERING = re.compile(r"\b(?:conference|symposium|summit|congress|annual meeting|expo(?:sition)?)\b", re.I)
_PARENS = re.compile(r"[(（][^()（）\n]*[)）]")
_HAN = re.compile(r"[\u3040-\u9fff]")
# 日期那一格常多寫幾個字：「即日起至2027/1/15止」「台灣時間 2027/1/15 23:59」「2027/1/15止，採線上報名」
_CELL_LEAD = re.compile(r"\s*(?:即日[起期]?\s*[至到]?|[自從由]|台[灣北]時間|(?:by|until|till|before|from|through|on|now)(?![a-z]))?\s*", re.I)
_STOPS = re.compile(r"\s*(?:\([^)]{1,6}\))?\s*(?:(?:[上下中]午|晚[上間])?\s*\d{1,2}[:時點]\d{0,2}分?)?\s*(?:為?止|前)\s*(?=$|[,、;(])")
_NEWS = re.compile(r"[^\S\n]*(?:日期?|時間)?(?:公告|通知|消息|提醒|soon\b|reminder|(?:延長|展延|延[期後]|順延)(?!\s*(?:至|到|為|[:：]|\d)))", re.I)  # 「報名截止公告」「Registration closes soon」是一則消息，旁邊的日期是刊登日


@lru_cache(maxsize=8192)
def _cell(line: str) -> str:
    """時程表的一行是日期（D）還是文字（T）；只有時刻或符號是空字串。"""
    if len(line) > 90:
        return "T"
    rest = _DATE.sub("", line)
    if dated := rest != line:
        if (m := _DATE.match(line, _CELL_LEAD.match(line).end())) and _STOPS.match(line, m.end()):
            return "D"
    else:
        rest = _VAGUE.sub("", line)
    words = _FILLER.sub("", rest)
    if not words:
        return "D" if rest != line else ""
    # 「2027/1/15前」「Jan 15, 2027 or when full」「2026/12/20 延長至 2027/1/15」：多寫的字很短，也沒說是哪一個階段
    # 「2027/11/16(日)，四強賽」寫的是那天有什麼活動
    return "D" if dated and m and len(words) <= (6 if _HAN.search(words) else 20) and not _STAGE.search(rest) and not re.search(r"[賽會營禮課]", rest) else "T"


# 簡體網頁的時程表，換成繁體後用同一套字來認（一個字換一個字，位置不變）
_TRAD = str.maketrans("赛报间时获奖开启结单评审复决颁礼关闭优说会进级选发线动队组项规则办费联络讲训营终阶证书资讯题论征试验实应学术网页师导须约预计划后个为种类额满录绩闻简围缴检现场热门历届园区与创业产传输节点协机构电话详请读览问变战杯轮备内过参团体图晋辩仪汇总胜",
                      "賽報間時獲獎開啟結單評審複決頒禮關閉優說會進級選發線動隊組項規則辦費聯絡講訓營終階證書資訊題論徵試驗實應學術網頁師導須約預計劃後個為種類額滿錄績聞簡圍繳檢現場熱門歷屆園區與創業產傳輸節點協機構電話詳請讀覽問變戰盃輪備內過參團體圖晉辯儀匯總勝")
# 時程表的標題。標題和第一個日期之間有字的，那是第一個項目；標題底下就是日期的，是日期在前
_TABLE_HEAD = re.compile(r"(?:時程|日程|賽程|行程|流程|期程|時間(?:軸|表|線|安排|節點)|(?:重要|關鍵|主要)(?:日期|時間))\S{0,4}\W*$|\b(?:schedule|time ?line|(?:important|key|critical|main|upcoming) dates|dates (?:and|&) deadlines|deadlines|milestones|calendar)\W*$", re.I)
# 一定在表格外面的字：競賽名稱、「最新消息」「活動快訊」「報名系統」「競賽規章」「歡迎踴躍報名」「Previous winners」
_OUTSIDE = re.compile(r"(?!現場|正式|實體|線上|開始|舉[辦行]|進行)\S{4,}(?:競賽|比賽|大賽|挑戰賽|黑客松|[盃杯])\W*$|(?:全國|相關|歷屆|往屆|其[他它]|更多|校[內外]|國[內外]|熱門|近期|最新)\S{0,8}(?:競賽|比賽|大賽|活動|賽事)\W*$|"
                      r"(?:^|\s)(?:最新|重要|校[內外園]|系所?|學生|一般|焦點|活動|競賽|比賽|徵件|賽事|榮譽){0,3}(?:公告|快訊|訊息|消息|新聞|專區|花絮|報導|規章|回顧|剪影|相簿|影片|照片)\W*$|(?:歷屆|往屆|優秀|得獎)\S{0,4}作品\W*$|歡迎|踴躍|敬[邀請]|系統\W*$|(?<![發代填])表\W*$|^\W*(?:本|凡|請|點閱|瀏覽|主旨|附件)|"
                      r"^\W*(?:previous|past|meet|about|see|how)\b|^\W*(?:judges|jury|mentors|sponsors|speakers|partners|prizes?|eligibility|faqs?|contact(?: us)?|venue|location|teams)\W*$|\b(?:rules|brief|rulebook|handbook|gallery|photos|news|partners|organi[sz]ers?|committee)\W*$|"
                      r"(?-i:(?:[A-Z][\w&'’-]*\s+){2,}(?:Competition|Contest|Challenge|Hackathon|Cup|Prize|Award)s?)\W*$", re.I)
_WHEN_HEAD = re.compile(r"(?:競賽|比賽|活動|徵件|大會|賽事)(?:時間|階段|期間)\W*$")   # 底下的日期比標籤旁邊的都早，是標題；「活動時間／3月6日」是項目
_NOTE = re.compile(r"[。;；!！?？]|\.\s*$|為準|[皆均]為|(?<![a-z])(?:are|is|all times)(?![a-z])", re.I)  # 標題下面的附註：「All deadlines are 23:59 AoE」
_COLUMN = re.compile(r"\W*(?:階段|說明|時間|日期|項目|工作項目|內容|備註|事項|events?|dates?|times?|items?|activit(?:y|ies)|stages?|phases?|milestones?|descriptions?|notes?|details?)\W*", re.I)
_BRIEF_OUT = re.compile(r"\W*(?:競賽|活動|比賽)?(?:(?:簡章|辦法|題目|規則)\s?(?:公[告布佈]|發[布佈])|(?:公[告布佈]|發[布佈])\s?(?:競賽|活動|比賽)?(?:簡章|辦法|題目|規則))\W*")  # 「簡章公告」是第一個項目
# 表格下面的「線上報名」「Submit entry」「Launch site」是按鈕
_SIGN_UP_LINK = re.compile(r"\W*(?:線上|網路|我要|立即|馬上)?報名(?:連結|網址|入口|表單)?\W*$|\W*(?:(?:register|apply|sign up|enter|join|visit|view|download|learn|click|explore|contact|share|back to|add to)\b|"
                           r"submit (?:now|here|online|(?:an? |the |your )?(?:entry|idea))\W*$|launch (?:the )?(?:site|website|app|portal)\W*$)", re.I)
_FIELD_NAME = re.compile(r"(?:期限|期間|時間|日期|[止件稿]日)\W*$|\b(?:period|window|dates?)\W*$", re.I)  # 「報名期限」是欄位名稱，日期寫在它後面


# 「簡章公告，開放報名」「第五屆報名開始」是表格的第一個項目；「2027 某某盃開始報名」是整場競賽的消息標題
_OPENING = re.compile(r"(?!.{4,}(?:[盃杯獎]|賽|黑客松)\W*(?:正式|即日起|現正|熱烈)?\s?(?:報名)?(?:開始|開放|啟動)).*(?:(?:開始|開放|啟動|受理)\s?(?:線上)?(?:報名|徵件|收件|投稿)|(?:報名|徵件|收件|投稿)\S{0,3}(?:開始|開放|啟動))")
# 有「網站」「官網」卻是項目的：「成果網站公布」「結果公布於官網」；「正式賽」「校內說明」
_RESULT_ROW = re.compile(r"(?:結果|名單|成果|作品|入圍|得獎|錄取)\S{0,4}公[布佈告]於|獎[項金]\s?(?:公[布佈告]|揭曉)|(?:資格|書面|文件|作品)\S{0,2}審[查核]\W*$|(?:成果|作品)\S{0,2}網[站頁]\S{0,2}(?:公[布佈告]|上線)|^\W*[\u4e00-\u9fff]{1,3}(?<![競比大])賽\W*$|^\W*(?:校內|校園|線上|實體|巡迴)說明\W*$")
# 表格上下常見的字：「回上頁」「上一則」「電話：…」「Back to list」
_PAGE_ROW = re.compile(r"^\W*(?:回(?:上[一頁層]|首頁|列表)|返回|[上下]一[則篇頁]|分享(?!會|交流|活動)|友善列印|列印|轉寄|字級|電話|傳真|手機|地址|信箱|承辦人|洽詢|瀏覽|點閱|人氣(?!票選|獎|投票)|觀看|更多|關於|搜尋|選單|網站導覽|歡迎|誠[摯邀]|敬邀)|"
                       r"^\W*(?:back|share|print|phone|tel|fax|e-?mail|address|all rights|copyright|privacy|terms|subscribe|newsletter|search|menu|tags?|categor(?:y|ies)|views?)\b", re.I)
# 「圖書館閉館公告」是下面另一則消息；「入圍名單公告」才是項目
_OTHER_NEWS = re.compile(r"(?!.*(?:名單|結果|成績|入[圍選]|得獎|錄取|[正備]取|通過|晉級|[決初複]賽|隊伍|作品|簡章|辦法|題目|資格|審查)).{5,}(?:公告|通知)\W*$")

# 表格下面日期突然變早，是另一則消息；這時只有寫著這些的才看得出仍是競賽的項目
_LAST_ROW = re.compile(r"^\W*\S{0,6}(?:交流會?|參訪|媒合會?|工作坊|集訓|[閉開]幕[式典禮]*|座談會?|分享會|展[示覽出]會?|見面會|晚宴|撥款|寄送)\W*$|[初複決][賽審選]|頒獎|入圍|得獎|錄取|晉級|成績|成果|結果|名單|發表|評[審選]|審查|報到|上傳|繳交|報名|徵件|收件|投稿|截止|final|award|winner|result|demo|pitch|judg|submi|regist|deadline|ceremony|present", re.I)


@lru_cache(maxsize=8192)
def _kind(line: str, tail: bool = False) -> int:
    """表格最外面那個日期外側的一行字：1 是表格裡的項目，-1 在表格外面，0 看不出來。tail 是表格的尾端。"""
    line = _PARENS.sub("", line).strip() or line  # 「頒獎典禮(地點：甲乙大樓)」
    if _BRIEF_OUT.fullmatch(line) or len(line) <= 24 and (_OPENING.match(line) or _RESULT_ROW.search(line)):
        return 1
    if _HEADING.search(line) or _FIELD.search(line) or _OUTSIDE.search(line) or _PAGE_ROW.search(line) or tail and (_SIGN_UP_LINK.match(line) or _OTHER_NEWS.match(line)):
        return -1
    return int(len(line) <= (24 if _HAN.search(line) else 70) and bool(_STAGE.search(line) or _DATE_NAME.search(line)))


@lru_cache(maxsize=8192)
def _heads(line: str, numbered: bool) -> bool:
    """表格的標題：「競賽時程」「一、報名」。numbered 是標籤自己也有編號，那編號就只是項目的順序。"""
    return len(line) <= 40 and bool(_TABLE_HEAD.search(line) or not numbered and _ORDINAL.match(line) and len(line) <= 24)


@lru_cache(maxsize=8192)
def _apart(line: str, numbered: bool) -> bool:
    """同一個項目的日期和名稱之間不會夾著的一行：標題、競賽名稱、整句話。"""
    return len(line) > 120 or _kind(line) < 0 or _heads(line, numbered) or bool(_NOTE.search(line))


def _outer(lines: list[str], n: int, tail: bool, numbered: bool = False, until: date | None = None) -> tuple[int, date | None]:
    """從標籤旁邊往外走到表格的頭（或尾），看最外面那個日期的外側是不是還有一個項目，以及那是哪一天。每個項目 n 行。

    1 有，-1 沒有，-2 確定沒有（日期就在表格標題底下），0 看不出來。日期不照先後順序，就是走到表格外面了（刊登日、下一則消息）。until 是標籤另一邊的日期。
    """
    edge: list[str] = []
    last, seen = None, False
    for line in lines:
        if (kind := _cell(line)) == "D":
            day = _day_in(line)
            if last and day and (day < last if tail else day > last):
                if tail:  # 緊鄰著它的那一行是另一則消息的標題，再往前的才是表格的最後一項
                    edge = edge[:-1] or [s for s in edge if _kind(s, True) < 0 or _LAST_ROW.search(s)] or ["?"]
                break
            if seen and (day is None) != (last is None) and any(_kind(s, tail) < 0 or _apart(s, numbered) for s in edge):  # 表格沒寫年份，隔著競賽名稱的刊登日有寫
                return _kind(edge[0], tail), last
            edge, last, seen = [], day or last, True
        elif kind:
            edge.append(line)
            if not tail and (_heads(line, numbered) or last and until and last < until and _WHEN_HEAD.search(line)):
                inner = [s for s in edge[:-1] if not _NOTE.search(s) and not _COLUMN.fullmatch(s)]
                if len(inner) <= n:
                    return (1 if inner or not seen else -2), last
                break
            if len(edge) > 3:
                break
    return next((kind for s in edge[:n] if (kind := _kind(s, tail))), 0) if edge else -1, last


@lru_cache(maxsize=4)
def _rows_of(text: str) -> tuple[list[int], list[str]]:
    """看得出是日期或文字的每一行，與它從哪裡開始。"""
    starts, rows, at = [], [], 0
    for line in text.split("\n"):
        if _cell(line):
            starts.append(at)
            rows.append(line.translate(_TRAD))
        at += len(line) + 1
    return starts, rows


def _side(text: str, start: int, end: int, before: Found | None, after: Found | None) -> int:
    """時程表裡，start 到 end 的標籤說的是前面那個日期（-1）還是後面那個（1）。不是時程表，或看不出來是 0。

    那一格只寫到月份（「June 2027」）時是 -2 或 2：不能拿隔壁那一格的日期頂替。
    """
    a, b = text.rfind("\n", max(0, start - 121), start) + 1, text.find("\n", end, end + 121)
    if not a and start > 121 or b < 0 and len(text) > end + 121:  # 一整行都是字，不是表格；不往外找，否則一行有幾千個標籤時會很慢
        return 0
    b = len(text) if b < 0 else b
    line = text[a:b].translate(_TRAD)
    if after and after.start < b and (k := text.rfind("(", end, after.start)) >= 0 and re.search(r"^[^)]*(?:open|begin|start|開放|開始)[^)]*$", text[k:after.start], re.I):
        after = None  # 「submission deadline (submission opens November 13, 2026)」
    if after and after.start < b or len(line) > 120 or re.search(r"[:：]\s*$", line) or re.match(r"[\s\"'”」）)\]]*\n\s*[:：]", text[end:b + 4]):
        return 0
    if before and before.end > a:  # 「2026/9/30 | 報名截止」：同一列，日期在前
        gap, cell = text[before.end:start], re.split(r"[|｜]", _ROW_REMARK.sub("", text[start:b]))[0]
        return -1 if len(gap) <= 40 and _ROW_HEAD.fullmatch(text, min(a, before.start), before.start) and not re.search(r"[。;；!！?？]|\S\s*[,，]", gap) and not _PROSE.search(cell) and not _NO_DAY.search(_REMARK.sub("", gap + cell)) else 0
    line = _REMARK.sub("", _PARENS.sub("", line))  # 「報名截止 額滿提前截止」
    if len(line) > (30 if _HAN.search(line) else 90) or _PROSE.search(line) or _NO_DAY.search(line):
        return 0
    starts, rows = _rows_of(text)
    here = bisect_left(starts, a)
    first = here + (here < len(starts) and starts[here] == a)   # 標籤的下一行
    up, down = rows[max(0, here - 40):here][::-1], rows[first:first + 40]
    over, under = (next((i for i, s in enumerate(side[:4]) if _cell(s) == "D"), 4) for side in (up, down))  # 往上、往下第幾行是日期；一個項目可能中英文各一行
    if min(over, under):  # 前後都沒有緊鄰的日期
        return 0
    numbered = bool(_ORDINAL.match(line))
    if 0 < under < 4 and any(_LATER_STAGE.search(s) or _apart(s, numbered) for s in down[:under]):  # 「1/15／報名截止／決賽日期／3/6」：下面那天是決賽
        under = 4
    # 刊登日和表格之間隔著名稱或標題。行事曆每一項都寫著競賽名稱的除外
    if 0 < over < 4 and any(_apart(s, numbered) for s in up[:over]) and not (any(map(_OUTSIDE.search, up[:over])) and any(map(_OUTSIDE.search, down[under + 1:under + 2]))):
        over = 4
    if over == 0 and (_LED.search(up[0]) and not _LED.search(line) or _DASH.match(line) and not _DASH.match(up[0]) or re.search(r"[a-z]\.\s*$", line)):
        way = -1
    elif max(over, under) == 4:  # 只有一邊有日期。上面那個有自己的名稱（「發布日期／2026/12/10」）就不是這個標籤的；整張表都是日期在前的除外
        way = 1 if over else -1 if _outer(up, 1, False, numbered)[0] == -2 else -(not (_FIELD_NAME.search(line) or _AT_TIME.search(line) or len(up) > 1 and not _heads(up[1], numbered) and (_FIELD_NAME.search(up[1]) or _DATE_NAME.search(up[1]))))
    else:
        n = over + 1 + under  # 每個項目幾行：「報名截止／線上填表／2027/1/15」是兩行字加一個日期
        today, near, far = date.today(), _day_in(up[over]), _day_in(down[under])
        (head, top), (tail, _) = _outer(up, n, False, numbered, far), _outer(down, n, True, numbered)  # 頭端多一個項目，是標籤在前；尾端多一個，是日期在前
        few = [*map(_cell, up[:12] + down[:12])].count("D") < 3  # 前後只有這兩個日期：一個可能是刊登日
        if head == -1 and tail < 1:  # 最上面的日期上面是競賽名稱、「最新消息」：過去的可能是刊登日。尾端也是日期，多出來的就是它；尾端看不出來時，不拿過去的日期當截止日
            old = top is not None and top <= today
            way = int(old) if tail else 1 if old and few and near and far and near <= today < far else -1
        else:
            way = (head > tail) - (head < tail)
        way = way or (over > under) - (over < under)
        if over != under and (gone := far if over < under else near) and gone <= today and ((beside := near if over < under else far) is None or beside > today):
            way = 1 if under < over else -1  # 緊鄰的日期還沒到，隔著一行字的那個已經過了：那是刊登日，或下面另一則消息
        if way < 0 and _FIELD_NAME.search(line) and not ((near is None or near >= today) and (head == -2 or tail == 1 and not few)):  # 「報名期限」的日期多半寫在後面，整張表都是日期在前才不是
            alike = re.sub(r"[\d\s]|\([^)]*\)", "", up[over]) == re.sub(r"[\d\s]|\([^)]*\)", "", down[under])
            others = "截止" in line and not (under + 1 < len(down) and _FIELD_NAME.search(down[under + 1]))  # 下一項也叫「決賽時間」，整張表都是欄位名稱，日期寫在後面
            way = int(not under and near is not None and near < today and not (others and (tail == 1 and (alike or not few) or not tail and not few)))  # 上面那天已經過了，多半是刊登日。「2026/12/20／報名截止日／2027/1/15／決賽」整張表寫法一致，就不是
    if way < 0:
        return -1 if before and before.end > starts[here - 1 - over] else -2
    return way and (1 if after and after.start < starts[first + under] + len(down[under]) else 2)


# 「報名截止提醒：2027/1/15」「Registration closes soon, on Friday, January 15, 2027」：寫明是哪一天
_TELLS_COLON = re.compile(r"[^\S\n]*:[^\S\n]*")
_TELLS = re.compile(rf"[^\S\n]*(?:[:,–—-][^\S\n]*)?(?:(?:on|by|[是為])[^\S\n]*)?(?:{_DAY},?[^\S\n]*)?", re.I)
# 「延期公告：改至2027/1/15」「last day is January 15」；後面寫著半夜或整點幾分的，也是截止日
_TELLS_DAY = re.compile(rf"(?:[至到為是]|最後(?:一[天日]|期限)|\b(?:(?:last|final) day|until|till|through|to|on|by|is))[^\S\n]*(?:{_DAY},?[^\S\n]*)?$", re.I)
_UP_TO = re.compile(r"(?:以|之)?前|止|或|[,，]")
_TELLS_AFTER = re.compile(r"\s*(?:\([^)\n]{1,6}\))?,?\s*(?:at |@ ?)?(?:(?:[01]?\d|2[0-4]):(?:00|59)(?!\d)|(?:1[0-2]|\d)(?::[0-5]\d)?\s*[ap]\.?m\b|[上下中]午|midnight\b|noon\b)|\s*(?:is|為|是)\s*(?:the )?(?:last|final|最後)", re.I)
_OPEN_STATE = re.compile(r"(?:^|\n)\W{0,4}(?:open for (?:registrations?|submissions?|applications?|entries)|registrations? (?:is|are) (?:now )?open|(?:報名|徵件|受理)中)\W{0,4}(?=\n)", re.I)
# 時程表的一列：「2026/8/1~2026/9/30 | 線上報名」，日期在前、下一格只寫報名
_SPAN_LABEL = re.compile(r"[^\S\n]*(?:\([^)\n]{1,6}\))?[^\S\n]*止?[^\S\n]*[|｜:：]?[^\S\n]*\n?[^\S\n]*(?P<what>(?:線上|網路|團隊|隊伍|開放|受理|活動|競賽|初賽|一般|正式)*(?:報名|徵件|收件|投稿|徵稿)(?:階段|作業|期間|時間|期)?|"
                         r"(?:team |online |student )?(?:registrations?|applications?|submissions?|entries)(?: (?:is |are )?open(?:s|ing)?| period| window| phase)?)[^\S\n]*[(\[]?[^\S\n]*(?=\n|[|｜]|$)", re.I)


# 學校或系所自己的收件日：各校不同，也比主辦單位的早。「系辦主辦的競賽」「本系統」「本系列」「校內初選後」不算
OWN_DEADLINE = re.compile(r"(?:校內(?!外)|院內|系內|系上|系辦|本系(?![統列所])|本校統一)(?:(?![辦後])[^。;,、\s]){0,4}(?:報名|收件|徵件|送件|繳件|交件|申請|截止|(?:初選|甄選)(?=報名|收件|截止|日期|時間|期限|\s?[:：\d]))")


@lru_cache(maxsize=4096)
def _how_unsaid(said: str) -> int:
    """標籤旁邊有沒有說不出是哪一天：2 另行公告、請見簡章，1 額滿為止、倒數，0 沒有。"""
    said = _REMARK.sub("", said)
    return 2 if _ELSEWHERE.search(said) else 1 if _UNSAID.search(said) else 0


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
    rows = [f for f in dates if _ROW.match(text, f.end)]
    second = next((f for f, nxt in zip(rows, [*rows[1:], None]) if _TO_DO.match(text, _ROW.match(text, f.end).end())
                   and _ACCEPTED.search(text, f.end, min(f.end + 300, nxt.start if nxt else len(text)))), None)

    def early(f: Found, begin: int, sure: bool = False) -> bool:
        """早鳥的日期：之後仍可報名。期間要看起日前面寫什麼。sure 時只算緊接著的：「早鳥已額滿，報名至」「提供早鳥優惠／報名截止」說的不是這個日期。"""
        k = bisect_left(dates, f.start, key=lambda x: x.start)
        at = dates[k - 1].start if k and k < len(dates) and dates[k] is f and _range_end(text, dates, k - 1) is f else f.start
        row = {x: text[max(0, x - 60):x].rsplit("\n", 1)[-1] for x in (at, f.start, *([] if _REGULAR.search(text[begin:at]) else [begin]))}
        if any(_EARLY_TITLE.search(s) or _EARLY_LABEL.search(s) for s in row.values()):
            return True
        if not (sure and _AFTER.match(text[f.end:f.end + 40])) and any(_EARLY_ABOVE.search("\n" + text[max(0, x - len(s) - 60):x - len(s)]) for x, s in row.items() if not re.search(r"\w", _SINCE.sub("", s))):
            return True
        return not sure and any(_EARLY_ONLY.search(text[max(0, x - 14):x]) for x in (at, f.start))

    def offer(score: int, f: Found, begin: int, later: bool = False, first: bool = False) -> None:
        nonlocal best
        if span and (min(span[0], date.today()) - f.value).days > 366:  # 名稱寫 2027 年，日期卻在 2022 年：網頁沿用舊公告，往屆的沒刪掉
            return
        if _OPTIONAL.search(text[max(0, begin - 30):begin]) or _OPTIONAL_AFTER.match(text, f.end) or extra and _PRE.search(text[max(0, begin - 80):f.start]):
            return
        if second and f.start >= second.start and not (score >= 5 and f.value < second.value) or _for_briefing(text, f.start, f.value):
            return
        if not first and early(f, begin) or re.match(r"[ :：]*(?:早鳥|早鸟|early\b)", text[f.end:f.end + 16], re.I):
            score = min(score, 3)  # 早鳥之後仍可報名，有其他截止日就用其他的
        cand = (score, begin if later else -begin, f, begin)  # 延長兩次時以後面那次為準
        every.append(cand)
        if best is None or cand[:2] > best[:2]:
            best = cand

    def stage(at: int) -> int:
        return -7 if _later_stage(text, dates, at) else int(bool(_LAST_CALL.match(text, max(0, at - 6))))

    def paperwork(f: Found) -> bool:
        return bool(_PAPERWORK.search(text[max(0, f.start - 40):f.start].split("。")[-1] + "\n" + text[f.end:f.end + 60].split("。")[0]))

    def perk(f: Found) -> bool:
        return bool(_PERK.match(text, f.end) and _WHO_ENTERS.search(text[max(0, f.start - 70):f.start]))

    def closes_here(f: Found, end: int) -> bool:
        """「3月13日報名截止」的截止屬於前面的日期；「開始報名｜4月27日 報名截止｜8月3日」則屬於後面的。"""
        return not (re.match(r"\s*(?:日期|時間|期限|日)?\s*[:：|]", text[end:end + 8]) or _BEGINS.search(text[max(0, f.start - 24):f.start]))

    def side(start: int, end: int, before: Found | None) -> int:
        i = bisect_left(dates, end, key=lambda f: f.start)
        return _side(text, start, end, before, dates[i] if i < len(dates) else None)

    def near(m: re.Match[str]) -> tuple[Found | None, int | None]:
        """標籤前面最近的日期，與後面第一個日期的位置。"""
        k = bisect_right(dates, m.start(), key=lambda f: f.end)
        i = bisect_left(dates, m.end(), key=lambda f: f.start)
        return dates[k - 1] if k else None, i if i < len(dates) else None

    def notice(end: int) -> bool:
        """標籤後面接「公告」「soon」：是一則消息，旁邊的日期是刊登日。日期還沒到，或寫明「改至」「最後一天是」、幾點截止的，才是截止日。"""
        if not (m := _NEWS.match(text, end)):
            return False
        i = bisect_left(dates, m.end(), key=lambda f: f.start)
        if i == len(dates) or _range_end(text, dates, i).value > (today := date.today()):  # 「報名期間延長公告：12/1~1/15」
            return False
        f, gap = dates[i], text[m.end():dates[i].start]
        if gap.strip() and (_TELLS_COLON if re.search(r"公告|通知|消息", m[0]) else _TELLS).fullmatch(gap) or _TELLS_DAY.search(gap) or _TELLS_AFTER.match(text, f.end):
            return False
        return not (re.search(r"soon|remind|提醒", m[0], re.I) and (today - f.value).days > 30)  # 「快截止了」過了一個月還沒改：不管寫的是哪一天，都截止了

    def posted(f: Found, word: re.Match[str]) -> bool:
        """「2026-12-20 報名截止提醒」：日期自成一格，後面是消息的標題，那是刊登日。日期還沒到的不是。"""
        gap = text[f.end:word.start()]
        alone = "\n" in gap or f.sure and gap.isspace() and not text[text.rfind("\n", 0, f.start) + 1:f.start].strip()
        return alone and f.value <= date.today() and bool(_NEWS.match(text, word.end())) or unsaid(f, word)

    def unsaid(f: Found, word: re.Match[str]) -> bool:
        """「[2026-12-10] 額滿即截止」「2026-12-10／報名截止日另行公告」：日期自成一格，後面那句沒說是哪一天，那是刊登日。「12/10 截止，額滿提前截止」不是。"""
        if f.value > date.today() or text[text.rfind("\n", 0, f.start) + 1:f.start].strip(" [(【"):
            return False
        gap = text[f.end:word.start()].strip(" \n])】|｜")
        said = _REMARK.sub("", word[0] + text[word.end():word.end() + 40].split("\n")[0])
        said = said if "\n" in text[f.end:word.start()] else _ROW_REMARK.sub("", said)
        return not _UP_TO.match(gap) and bool(_NO_DAY.search(gap.rsplit("\n", 1)[-1] + re.split(r"[,，。;；(（]", said)[0]))

    for m in _EXTENDED.finditer(text):
        if _OTHER_EVENT.search(text[max(0, m.start() - 40):m.start()]):
            continue
        before, i = near(m)
        # 英文會先寫出競賽全名：「The submission deadline for the 某某 Challenge has been extended to …」
        about = re.split(r"[。\n]|[a-z)]\. ", text[max(0, m.start() - (120 if m[0].isascii() else 40)):m.start()])[-1] + m[0]
        if _ALONE.fullmatch(text, (top := text.rfind("\n", 0, m.start()) + 1), m.start()):  # 「12月15日 報名截止／延長至 1月15日」：上一行說的是哪一種日子
            about += text[max(0, top - 240):top].rstrip().split("\n")[-1][-120:]
        if before and _DAY_TAIL.fullmatch(text, before.end, m.start()):  # 「報名截止到／10/14／延長到11/04」：說明在前一個日期的前面
            k = bisect_left(dates, before.start, key=lambda f: f.start)
            top = dates[k - 1] if k and _range_end(text, dates, k - 1) is before else before  # 「報名日期／12/1 ~ 1/5／延長至1/15」：說明在期間的前面
            lead = text[max(0, top.start - 24):top.start].rstrip().split("\n")
            about += lead[-1] if len(re.sub(r"即日[起期]?[至到]?", "", lead[-1]).strip()) > 3 else "".join(lead[-2:])  # 「報名時間／由12/20延長至1/15」
        if m[0][0] in "改變調修":
            what = next((s for x in reversed(re.split(r"[。\n,，;；、:：]", text[max(0, m.start() - 48):m.start()])) if (s := re.sub(r"^[由從自原]|[由從自原訂定的]+$", "", _PARENS.sub("", _DATE.sub("", x)).strip()))), "")
            if not _MOVED.search(what) or _NOT_MOVED.search(what):
                continue
        if i is not None and dates[i].start - m.end() <= 12 and _ENTRY.search(about) and not ((last := _range_end(text, dates, i)) is dates[i] and _STARTS.match(text[last.end:last.end + 24])):  # 「報名時間調整為1/5起」改的是開始的日子
            cheaper = _CHEAPER.search(re.split(r"[,，;；、]", _DATE.sub("", about))[-1])  # 早鳥、優惠延長：之後仍可報名
            offer(min(9 + stage(m.start()), 3 if cheaper else 9), _range_end(text, dates, i), m.start(), later=True)
    for i, f in enumerate(dates):
        if (end := _range_end(text, dates, i)).value != f.value and (_SPAN.search(lead := text[max(0, f.start - 30):f.start]) or _SPAN_ROW.search(lead) or _SPAN_AFTER.match(text, end.end)
                                                                        or (r := _SPAN_LABEL.match(text, end.end)) and side(*r.span("what"), end) < 0):
            offer(5, end, f.start)
        if _CLOSING_DAY.match(text, f.end):
            offer(6 + stage(f.start), f, max(0, f.start - 12))
    for pat, points in _LABELS:
        for m in pat.finditer(text):
            aside = next((x for x in _ASIDE.finditer(text, max(0, m.start() - 40, text.rfind("\n", max(0, m.start() - 40), m.start()) + 1), m.end())
                          if not text[x.end():m.start()].strip() and not _WITH_TEAM.search(text[max(0, x.start() - 24):x.start()])), None)  # 要緊接著標籤：「Panel proposals and student contest submissions due」說的是競賽
            if aside and aside["crowd"] and not _GATHERING.search(text):
                aside = None
            before, after = near(m)
            lead = re.split(r"[\n,，。;；]", text[max(before.end if before else 0, m.start() - 30):m.start()])[-1]
            tail = text[m.end():m.end() + 40]
            if before and m.start() - before.end <= 24 and "\n" not in text[before.end:m.start()] and _ROW_HEAD.fullmatch(text[max(0, before.start - 60):before.start].rsplit("\n", 1)[-1]):  # 「12/20 報名截止 詳見簡章」
                tail = _ROW_REMARK.sub("", m[0] + tail)[len(m[0]):]
            rest = re.split(r"[\n,，。;；]", _PARENS.sub("", tail))[0]
            if notice(m.end()) or aside and not aside["may"] or (kind := _how_unsaid(said := lead + m[0] + rest)) and not _DATE.search(rest) and (kind == 2 or not (
                    _DATE.search(re.split(r"[\n。;；]|[.!?]\s", text[m.end():m.end() + 160])[0]) or _COUNTDOWN.search(said) and after is not None and (dates[after].value > date.today() or _TELLS_AFTER.match(text, dates[after].end)))):  # 「報名截止倒數／1/15 23:59」寫了幾點，就是截止的時刻
                continue  # 「報名截止日請見簡章」下面的日期說的是別的事。「closes one week before the event, on January 15」同一句就寫了
            weight = min(points, 2) if aside else points
            if (where := side(m.start(), m.end(), before)) == -1:  # 「2026/9/30 | 報名截止」：日期在前的時程表
                said = text[max(before.end, text.rfind("\n", 0, m.start()) + 1):m.end() + len(text[m.end():m.end() + 121].split("\n")[0])]
                k = bisect_left(dates, before.start, key=lambda f: f.start)
                single = not k or _range_end(text, dates, k - 1) is not before
                if not (_EARLY.search(said) or _EARLY_LABEL.search(said[:said.find(m[0])]) or single and (_ONLY_OPENS.match(said) or _PERIOD.search(said))):  # 早鳥之後仍可報名；「開始報名日期」是起日
                    offer(weight + stage(m.start()), before, before.start)
                continue
            if abs(where) == 2:
                continue
            if where == 0 and "截止" in m[0] and before and _ADJOINS.fullmatch(text[before.end:m.start()]) and closes_here(before, m.end()) and not posted(before, m):
                continue  # 「3月13日報名截止」說的是前面那個日期，由下方處理
            if "最後" in m[0] and before and re.fullmatch(r"\s?(?:\([^)]{1,3}\))?\s?[為是]\s?", text[before.end:m.start()]):
                offer(weight + stage(m.start()), before, before.start)  # 「3月5日為報名最後一天，3月20日公布」
                continue
            if before and _DATE_FIRST.fullmatch(text[before.end:m.start()]) and (after is None or re.match(r"(?:\s*[-–~]\s*\d+)?(?:,?\s*20\d\d)?\s*[:：]", text[dates[after].end:dates[after].end + 16])):
                if not (_BEGINNING.search(text[before.end:m.start()]) or _BEGINNING.search(m[0]) or _BEGINNING_AFTER.match(text[m.end():m.end() + 24])):  # 「10.1：開始報名」是起日
                    offer(weight + stage(m.start()), before, before.start, first=True)  # 「4.30：正式報名截止 7.23：開幕」整串都是日期在前
                continue
            if where == 0 and before and re.search(r"deadline|closes?|ends?|due", m[0], re.I) and not text[m.end():m.end() + 1].isalpha() and (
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
            if between.startswith("d") and "\n" in between:  # 「Registration closed」下一行的日期說的是別的事
                continue
            if len(_WHEN.sub("", between)) > 40:  # 「is 1:00 pm (eastern time, US) on Wednesday,」的時刻與星期不算
                continue
            if "。" in between or _ISSUED.search(between) and not _RENEWED.match(between) or _LATER_STAGE.search(between) or _DATE.search(between) or _FULL.search(between):
                continue  # 中間隔著別的項目或沒寫年份的日期，這個日期不屬於這個標籤
            end = _range_end(text, dates, after)
            if end is f and (_STARTS.match(text[f.end:f.end + 24]) or re.search(r"\bopen(?:s|ed|ing)?\b", between, re.I)
                             or _START_FIELD.search(text[max(0, m.start() - 8):m.end()]) and not re.search(r"[至到~–—-]", between) and not _AFTER.match(text[f.end:f.end + 40].split("\n")[0])):
                continue  # 「10月1日起」「opens on Oct 1」「開始報名時間：10/1」只寫了開始日
            if re.search(r"dates?|period|window", m[0], re.I) and _OPENS.match(text, f.end):
                continue  # 「Registration Dates／Aug 10, 2026／Registration Opens」
            colon = 1 if re.match(r"\s*[:：]", text[m.end():m.end() + 3]) else 0
            offer(weight + colon + stage(m.start()), end, m.start())
    for f in dates:
        if not _BY.search(text[max(0, f.start - 48):f.start]) or perk(f):
            continue
        said = _said_before(text, f.start)
        if _SEND.search(said) and not _LATER_STAGE.search(said) and not _NOT_AN_ENTRY.search(_TEAM_REPORT.sub("", said)):
            offer(3, f, max(0, f.start - 24))
    for a, b in zip(rows, rows[1:]):
        if 0 < b.start - a.end < 400 and a.value < b.value:  # 由早到晚才是時程表；新聞列表是由新到舊
            for f in (a, b):
                if _TO_DO.match(text, _ROW.match(text, f.end).end()):
                    offer(4, f, f.start)
    for f in dates:
        if m := _AFTER.match(text[f.end:f.end + 40]):
            if paperwork(f):
                continue
            word = _CLOSES.search(text, f.end, f.end + m.end())
            where = side(*word.span(), f) if word else 0
            if where > 0 or where == 0 and m["what"] and not closes_here(f, f.end + m.end()) or word and posted(f, word):
                continue
            boost = 6 if m["what"] or re.search(r"報名|徵件|收件|投稿|申請|送審", text[max(0, f.start - 25):f.start]) or "前" in m[0] and re.match(r"[^\n。,，]{0,10}(?:報名|徵件|投稿|繳件|收件|申請)", text[f.end + m.end():f.end + m.end() + 16]) else 4
            lead = re.split(r"[\n。;,，]", text[max(0, f.start - 25):f.start])  # 「成績保留期限／至12月31日止」：說的是什麼寫在上一行
            clause = "".join(lead[-2:] if len(lead[-1].strip()) <= 2 else lead[-1:]) + re.split(r"[\n。;,，]", text[f.end + m.end():f.end + m.end() + 12])[0]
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
    # 最上面寫著「Open for Registration／Deadline／30 Apr 2027」，下面時程表的報名日期卻過了：以最上面的為準
    if best[2].value < date.today() and (m := _OPEN_STATE.search(text)):
        best = max((c for c in every if c[0] >= 3 and m.end() <= c[2].start < best[2].start and c[2].value >= date.today()), key=lambda c: c[:2], default=best)
    f, begin = best[2], best[3]
    if (m := _EXTENDED.match(text, _PUT_OFF.match(text, f.end).end())) and (i := near(m)[1]) is not None and dates[i].start - m.end() <= 12 and (moved := _range_end(text, dates, i)).value > f.value:
        f = moved  # 「作品繳交期限：2027/1/5（延長至2027/1/15）」
    if f.value < date.today() <= f.value + timedelta(days=60) and best[0] <= 3 and early(f, begin, True):
        later = [x for x in dates if x.value > f.value]
        gone = [said for x in later if x.value < date.today() and not _NOT_THE_END.search(said := text[text.rfind("\n", 0, x.start) + 1:x.end + 24].split("\n")[0] + "\n" + _says_beside(text, x))]
        if not (gone and max(x.value for x in later) < date.today() or any(re.search(r"截止|deadline|closes?\b|\bdue\b", s, re.I) for s in gone)):  # 比賽日、一般報名的截止日也過了，就是辦完了
            return None  # 只找得到剛過的早鳥日期：之後仍可報名，不能當成已截止
    # 主辦沿用去年的網頁時，常有一處忘了改年份；同一天另有隔年的寫法就以隔年為準。
    # 那個日期本身也要在講報名，「計畫執行期間：1月1日至12月31日」不算。
    if fixed := next((x for x in dates if x.sure and (x.value.year, x.value.month, x.value.day) == (f.value.year + 1, f.value.month, f.value.day)
                      and (_AFTER.match(text[x.end:x.end + 40]) or _ENTRY.search(text[max(0, x.start - 60):x.end + 12]) and not _NOT_ENTRY.search(text[max(0, x.start - 40):x.start].split("\n")[-1]))), None):
        f, begin = fixed, max(0, fixed.start - 20)
    lead = re.split(r"[。;]", text[max(0, begin - 40):f.start])[-1]
    if m := OWN_DEADLINE.search(lead):  # 引用到「校內」「本系」，才看得出是某一校自己訂的
        begin = min(begin, f.start - len(lead) + m.start())
    quote = text[max(0, min(begin, f.start)):f.end + 12]
    return Deadline(f.value, re.sub(r"\s+", " ", quote).strip().lstrip(" 、,，。;；:：)）」』》】"), best[0])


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
    return any(f.value.isoformat() == value and quote.endswith(re.sub(r"\s+", " ", norm[f.start:f.end + n]).strip()) for f in find_dates(norm) for n in (12, 13))  # 以前會多算一個空白


def latest_year(text: str) -> int | None:
    text = normalize(text)
    years = [_year(a or b) for a, b in _YEAR.findall(text)]
    years += [2000 + int(c or b) for a, b, c in _SCHOOL_YEAR.findall(text) if c or int(b) == int(a) + 1]  # 「2026-12」是月份
    years = [y for y in years if 2010 <= y <= 2040]
    return max(years) if years else None


_TWO_YEARS = r"(20[12]\d)\s*[-–—/~]\s*(?:20)?([1-4]\d)(?!\d)"
# 「115 學年度」「115 年度第 2 學期」「115-2 學期」；前面可以是「某某大學-」，但「114-115 學年度」的 115 不能單獨看
_SCHOOL = re.compile(rf"(?<!\d)(?<!\d[/–—-])(?:{_TWO_YEARS}\s*學年|(20[12]\d|1[0-3]\d)\s*(?:學年|(?:年度?)?\s*第?\s*[一二12上下]\s*學期|-\s*[12]\s*學期))"
                     rf"|{_TWO_YEARS}\s*(?:academic|school)\s?year|(?:academic|school)\s?year\s*{_TWO_YEARS}|(?<![\d/–—-])(20[12]\d)\s*(?:academic|school)\s?year", re.I)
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
# 「第二輪」「下學期」也要是徵求新的參賽者，才是另一次機會；要交作品或成果、限入選隊伍的，是已經報名的人的下一個階段
_AGAIN = re.compile(r"[波期輪次]|學期")
_CALL = re.compile(r"報名|徵件|收件|繳件|送件|投稿|徵稿|申請|(?:投件|交件|提案|甄選|招募|[波期輪次])\s?截止")
_HAND_IN = re.compile(r"^(?!.*(?:報名|申請|徵件)).*(?:(?:作品|論文|摘要|影片|提案|企劃書?)(?:收件|投稿|繳交|上傳|提交|送件)|繳件|送件|交件)")  # 「第二波報名及作品上傳」也是在收新的隊伍
_ALREADY_IN = re.compile(r"成果|報告|簡報|晉級|錄取|入選|入圍")
_ONLY_FOR = re.compile(r"\([^)]*(?:限(?!\s?[量額時前\d])|晉級|錄取(?!\s?[前約共]?\s?[\d一二三四五六七八九十]+\s?[隊組名件])|入選|入圍)[^)]*\)?")  # 括號裡寫「繳交簡報」是報名要附的東西；「錄取30隊」是名額
# 「January 21, 2027 – Registration closes for single-semester participation.」
_FOR_GROUP = re.compile(r"(?:[^\S\n]{0,3}\n)?[^\S\n]{0,3}[-–—:|]\s{0,3}(?:registration|applications?)(?: (?:period|window))? closes for (?P<who>[^\n.;:,]{3,40})", re.I)
_NOT_A_GROUP = re.compile(r"\b(?:phase|stage|round|finals?|semi-?finals?|qualif\w+|early|late|abstracts?|papers?|posters?|workshops?|webinars?|exhibitors?|volunteers?|judges?|mentors?|sponsors?|spectators?|guests?|visitors?)\b", re.I)
_CATEGORY_HEAD = re.compile(r"^(?:\(?\d+[.)、]|[-‧・*]|各|本|報名|徵件|以及|及|與|和|、)+")


def find_rounds(text: str, default_year: int | None = None, since: date | None = None, span: tuple[date, date] | None = None) -> list[tuple[date, str]]:
    """各組截止日不同時，回傳 [(截止日, 組別)]，由早到晚；只有一個截止日就回傳空清單。

    「數位應用類、工業設計類：12月31日；品牌形象類：2月16日」只取其中一個日期，會讓另一組的人錯過報名。
    """
    text = main_part(normalize(text))
    dates = find_dates(text, default_year, since, span)
    rounds: dict[date, dict[str, None]] = {}
    used, batches, hands = -1, True, None
    for i, f in enumerate(dates):
        if f.start < used:
            continue
        end = _range_end(text, dates, i)
        used = end.end
        if end is f and _STARTS.match(text[f.end:f.end + 24]):  # 「一般報名：12/21 起」是開始的日子
            continue
        # 日期前面、同一句裡的組別名稱。
        begin = max(0, f.start - 60, dates[i - 1].end if i else 0)
        full = re.split(r"[\n。;；•●]", text[begin:f.start])[-1]
        lead = re.sub(r"\s*\([^)]*\)", "", full)
        names = [_CATEGORY_HEAD.sub("", n) for c in _CATEGORY.findall(lead) for n in re.split(r"[、,，/及與和]", c)]
        names = [n for n in names if len(n) >= 2 and re.search(r"(?<!分)(?:組|類)$", n)]
        grouped = bool(names)
        if not names and _ENTRY.search(lead):  # 「第一梯次報名截止」「早鳥報名截止」：第一批截止後仍可報名
            names = [m[0] for m in _BATCH.finditer(lead)]
            if any(_AGAIN.search(n) and "梯" not in n for n in names):
                hand = bool(_HAND_IN.search(lead))
                if not _CALL.search(lead) or _ALREADY_IN.search(lead) or _ONLY_FOR.search(full) or hand and hands is False:
                    continue
                hands = hand if hands is None else hands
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
    if not rounds:
        for f in dates:
            if (m := _FOR_GROUP.match(text, f.end)) and not _NOT_A_GROUP.search(m["who"]):
                rounds.setdefault(f.value, {})[m["who"].strip()] = None
        batches = False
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
_SIDE_HELD = re.compile(r"\b(?:ceremony|workshops?|webinars?|info(?:rmation)? sessions?|orientation|office hours?|briefings?)\b[^.\n]{0,40}\b(?:held|hosted|takes? place)\b", re.I)
# 「The competition was hosted in person on Sept. 29, 2026」。說的要是競賽本身，不是開幕、區賽，也不是往屆
_WAS_HELD = re.compile(rf"\b(?:the|this)\s+(?P<what>(?:[\w'’&.-]+\s+){{0,6}}?)(?:competition|contest|challenge|hackathon|championship)\s+was\s+(?:held|hosted)\b[^.\n]{{0,40}}\bon\s*(?:{_DAY},?\s*)?$", re.I)
_NOT_ITSELF = re.compile(r"\b(?:kick-?off|launch\w*|opening|press|regional|local|national|qualif\w+|preliminary|recent|last|latest|previous|past|first|second|third|inaugural|\d+(?:st|nd|rd|th)|practice|pilot|demo|final\w*)\b", re.I)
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
    finals, newest = None, max((f.value for f in dates), default=date.min)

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
        if finals is None and f.sure and newest < date.today() and (date.today() - f.value).days < 400 and not (span and f.value < span[0]) and (
                m := _WAS_HELD.search(re.split(r"[\n。]|\.\s", text[max(0, begin - 160):begin])[-1])) and not _NOT_ITSELF.search(m["what"]) and not still_open(text):
            finals = first, max(f.value, end.value)
        placed = (_DATE_LABEL.search(lead) and _PLACE.match(text, end.end) or _WHEN_LABEL.search(text[max(0, begin - 12):begin]) and _WHERE.match(text, end.end)
                  or _PLAIN_LEAD.search(lead)) and not _SIDE_EVENT.search(text[max(0, f.start - 80):f.start])
        if not (placed or _EVENT_LEAD.search(lead)) or _LATER_STAGE.search(re.sub(r"(?:活動|舉辦|競賽|比賽)日期|\b(?:event|competition|contest|challenge|hackathon) dates?", "", lead, flags=re.I)) or re.search(r"說明會|講座|工作坊|課程|培訓", lead + text[f.end:f.end + 30]):
            continue
        if re.search(r"將於|訂於|定於", lead) and not _EVENT_TAIL.match(text[end.end:end.end + 30]):
            continue
        return first, max(f.value, end.value)
    return finals
