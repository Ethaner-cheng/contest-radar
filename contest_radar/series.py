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
_EDITION = re.compile(r"本屆|下一?[屆届]|本届|今年度?的?(?:競賽|比賽|賽事)|(?:this|next) year['’]s " + _CONTEST_EN, re.I)


_ABOUT = re.compile(r"賽|競|徵件|徵選|黑客松|駭客松|獎|評選|組隊|隊伍|舉辦|辦理")


def _yearly(body: str, name: str = "") -> re.Match[str] | None:
    """「台灣每年都有十萬噸塑膠流入海洋」不是在講競賽，所以中文的「每年」附近要有競賽字樣。"""
    said = next((m for m in _YEARLY.finditer(body)
                 if not m[0].startswith("每年") or _ABOUT.search(body, max(0, m.start() - 20), m.end() + 25)), None)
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
    # 內文寫明是第一次舉辦時，「歷屆成果」多半只是簡章套話。
    first = _FIRST.search(body[:3000])
    if (m := _yearly(body, name)) and not first:
        return ANNUAL, f"原文提到「{_quote(body, m)}」"
    if m := first or _EDITION.search(body):
        return MAYBE, f"原文提到「{_quote(body, m)}」，但沒有查到其他屆次"
    return 0, ""
