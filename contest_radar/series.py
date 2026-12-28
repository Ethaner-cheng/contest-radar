"""判斷競賽是否例行舉辦。只看原文線索並保留依據，不預測下一屆的日期。"""
from __future__ import annotations

import re

from .dates import main_part, normalize

ANNUAL, MAYBE = 2, 1

_NAME_NTH = re.compile(r"第\s*(\d+|[一二三四五六七八九十百零〇]+)\s*屆|(?<!\d)(\d+)(?:st|nd|rd|th)\s+(?:annual|edition)|(?<!\d)(\d+)(?:st|nd|rd|th)\b(?! (?:industrial|generation|gen|grade|century|dimension|floor))", re.I)
_FIRST = re.compile(r"第\s*(?:一|1)\s*屆|首屆|inaugural|first[- ]ever|1st (?:annual|edition)", re.I)
_NAME_FIRST = re.compile(r"(?<!\d)1st\b", re.I)  # 內文的 1st 可能是日期或名次，只看名稱
_CONTEST_EN = r"(?:competitions?|contests?|hackathons?|challenges?|awards?|events?|olympiads?|comp)"
_YEARLY = re.compile(
    r"每年(?:皆|都|均|固定|定期|將|會|舉辦|舉行|辦理|吸引|參與)|一年一度|歷年(?:來|競賽|比賽|賽事|得獎|獲獎|參賽|作品|成果|題庫|考題|試題|題目)|歷屆|"
    r"(?:(?<!\d)\d{1,3}(?:st|nd|rd|th)|first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth) annual|"
    rf"(?<![A-Za-z])annual(?! (?:revenue|income|turnover|sales|budget|fee|report|meeting|salary|growth))(?:[ ,]+[^ ,.\n]+){{0,6}}? {_CONTEST_EN}(?![A-Za-z])|(?:held|hosted|takes place) (?:annually|every year|each year)|annually (?:held|since|on|in)|"
    r"(?:every|each) year(?=[, ](?:since|to|we|the|students?|teams?|thousands|hundreds|\d))", re.I)
_NTH_EN = r"(?:(?<!\d)(?!1st)\d{1,3}(?:st|nd|rd|th)|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth)"
# 「The 12th edition of the … Challenge」；規範與教科書也有版次，所以附近要有競賽字樣
_EDITION_EN = re.compile(rf"(?<![A-Za-z]){_NTH_EN} (?:edition|in (?:the|a|its) (?:\w+ )?series)(?![A-Za-z])", re.I)
# 「5th year of the challenge」「5th Year of ARC」（ARC 是這場的縮寫）；「3rd year of study」說的是參賽者
_YEAR_OF = re.compile(rf"(?<![A-Za-z]){_NTH_EN} year of (?:(?:the|our|this) )?(?:(?P<what>{_CONTEST_EN})(?![A-Za-z])|(?P<short>(?-i:[A-Z]{{3,8}}))(?![A-Za-z]))", re.I)
_BOOK = re.compile(r"manual|code|standard|handbook|textbook|isbn|specification", re.I)
_EDITION = re.compile(r"本屆|下一?[屆届]|本届|今年度?的?(?:競賽|比賽|賽事)|明年再[見會]|(?:this|next) year['’]s " + _CONTEST_EN + r"|\b(?:the|our) next (?:edition|contest|competition|hackathon)\b|\bsee you (?:again )?next year\b", re.I)


AGAIN = re.compile(r"明年再[見會]|\b(?:the|our) next (?:edition|contest|competition|hackathon)\b|\bsee you (?:again )?next year\b", re.I)   # 只說還會再辦，沒說這一屆還收不收


_ABOUT = re.compile(r"賽|競|徵件|徵選|黑客松|駭客松|獎|評選|組隊|隊伍|舉辦|辦理")


_NTH_ZH = r"第\s*(?!(?:一|1)\s*[屆年個])(?:[一二三四五六七八九十百]{1,4}|\d{1,3})\s*"
# 「至今已邁入第12年」「今年已是第四屆舉辦」「已連續舉辦超過 20 年」；公司成立幾年不算
_RUNNING = re.compile(rf"(?:邁入|進入|來到|已是|已經是){_NTH_ZH}(?:個?年頭?(?!級)|屆)|連續(?:舉辦|辦理)(?:了|已|超過|逾|達|\s){{0,4}}(?:[二三四五六七八九十]{{1,3}}|\d{{1,2}})\s*(?:多|餘)?\s*[年屆]")
_EVENT = re.compile(r"賽|獎|[盃杯]|大賞|黑客松|駭客松|徵件|徵選|評選")
_HOSTS = re.compile(r"本[系校院所會]|主辦單位|評審|計[畫劃]|園區|聯盟|公司|集團|企業|品牌|協會|學會|公會|基金會|創業|創立|創校|建校|創辦|成立|課程|營隊|研討會|年會|論壇|展覽|校慶|[週周]年")


def _runs(body: str, m: re.Match[str]) -> bool:
    """「今年已邁入第12年」說的是競賽，不是主辦的系所、公司、計畫、課程或研討會。"""
    if re.search(r"首[次度](?:舉辦|辦理|主辦|開辦)(?:[本此該]|這[項個場])?(?:競賽|比賽|大賽)", re.split(r"[。\n;!]", body[m.end():m.end() + 60])[0]):  # 「某某計畫已邁入第5年，首次辦理本競賽」
        return False
    said = re.split(r"[。\n;!]", body[max(0, m.start() - 80):m.start()])[-1]
    clause = re.split(r"[,、]", said)[-1]
    return not (_HOSTS.search(clause) and not _EVENT.search(clause)) and bool(_EVENT.search(said) or not _HOSTS.search(said))




def _nth_in_text(name: str, body: str) -> re.Match[str] | None:
    """「共同舉辦第三屆「2027 某某盃火箭競賽」」：名稱沒寫第幾屆，內文寫在名稱前面，或後面的括號裡。"""
    core = re.sub(r"^(?:20\d\d|1[01]\d)\s*年?度?\s*|^\W+", "", name)[:10].strip()
    if len(core) < 4:
        return None
    # 「第二十屆某某研討會將於五月舉行」說的是研討會；名稱是「某某研討會專題競賽」時，後面要接著寫到競賽
    core = re.escape(core) + (r"(?=[^\s,。、;:]{0,14}(?:賽|獎|[盃杯]|大賞|松|徵))" if _HOSTS.search(core) and not _EVENT.search(core) else "")
    return re.search(rf"{_NTH_ZH}屆[\s「『《【(]{{0,3}}(?:20\d\d\s*年?\s*)?{core}|{core}[^\s,。、;:]{{0,14}}\s?\({_NTH_ZH}屆\)", body)


def _yearly(body: str, name: str = "") -> re.Match[str] | None:
    """「台灣每年都有十萬噸塑膠流入海洋」不是在講競賽，所以中文的「每年」附近要有競賽字樣。"""
    said = next((m for m in _YEARLY.finditer(body)
                 if not m[0].startswith("每年") or _ABOUT.search(body, max(0, m.start() - 20), m.end() + 25)), None)
    said = said or next((m for m in _RUNNING.finditer(body) if _ABOUT.search(body, max(0, m.start() - 80), m.end() + 40) and _runs(body, m)), None)
    short = "".join(re.findall(r"(?<![A-Za-z])[A-Z]", name))
    said = said or next((m for m in _YEAR_OF.finditer(body) if m["what"] or m["short"] == short), None)
    return said or next((m for m in _EDITION_EN.finditer(body) if re.search(_CONTEST_EN, near := body[max(0, m.start() - 60):m.end() + 60], re.I) and not _BOOK.search(near)), None)


def _quote(text: str, m: re.Match[str]) -> str:
    before, after = text[max(0, m.start() - 12):m.start()], text[m.end():m.end() + 24]
    # 不把英文單字切成半截。
    before = re.sub(r"^[A-Za-z]+(?=[^A-Za-z])", "", before)
    after = re.sub(r"(?<=[^A-Za-z])[A-Za-z]+$", "", after)
    return re.sub(r"\s+", " ", before + m.group() + after).strip()


def recurrence(name: str, text: str = "") -> tuple[int, str]:
    """回傳 (程度, 依據)：2 是歷年舉辦，1 是可能例行舉辦，0 是沒有線索。"""
    name, body = normalize(name), main_part(normalize(text))[:12000]
    if m := _FIRST.search(name) or _NAME_FIRST.search(name):
        return MAYBE, f"名稱標示「{m.group().strip()}」，還沒有舉辦第二次的紀錄"
    if m := _NAME_NTH.search(name):
        return ANNUAL, f"名稱標示「{m.group().strip()}」"
    if m := _nth_in_text(name, body):
        return ANNUAL, f"原文提到「{_quote(body, m)}」"
    # 內文寫明是第一次舉辦時，「歷屆成果」多半只是簡章套話。
    first = _FIRST.search(body[:3000])
    if (m := _yearly(body, name)) and not first:
        return ANNUAL, f"原文提到「{_quote(body, m)}」"
    if m := first or _EDITION.search(body):
        return MAYBE, f"原文提到「{_quote(body, m)}」，但沒有查到其他屆次"
    return 0, ""
