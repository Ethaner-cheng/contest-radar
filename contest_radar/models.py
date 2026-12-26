from __future__ import annotations

import threading
from dataclasses import dataclass, field
from datetime import date


@dataclass
class RawItem:
    """來源轉接器回傳的一筆線索。structured=True 代表欄位來自平台資料，不需再讀網頁。"""
    source: str
    url: str
    title: str
    text: str = ""
    structured: bool = False
    fetchable: bool = True
    organizer: str = ""
    deadline: date | None = None
    deadline_quote: str = ""
    event_start: date | None = None
    event_end: date | None = None
    location: str = ""
    mode: str = ""          # online / onsite / hybrid
    prize: str = ""
    eligibility: str = ""
    summary: str = ""
    hints: tuple[str, ...] = ()
    modified: date | None = None   # 網站自己標示的最後修改日
    listing: bool = False          # 已知是列表頁：不當成競賽，只順著連結找
    via: str = ""                  # 從哪個列表頁找到的


@dataclass
class Contest:
    name: str
    url: str
    source: str
    domains: list[str] = field(default_factory=list)
    organizer: str = ""
    summary: str = ""
    deadline: date | None = None
    deadline_quote: str = ""
    event_start: date | None = None
    event_end: date | None = None
    location: str = ""
    mode: str = ""
    region: str = ""        # tw / intl
    eligibility: str = ""
    prize: str = ""
    ai: bool = False
    recur: int = 0          # 2 歷年舉辦、1 可能例行舉辦
    recur_note: str = ""
    rounds: list[tuple[date, str]] = field(default_factory=list)   # 各組截止日不同時：(截止日, 組別)


@dataclass
class Plan:
    """一次搜尋的計畫。"""
    text: str
    domains: list[str]
    queries: list[tuple[str, str]]   # (zh|en, 查詢)
    keywords: list[str]
    region: str = "all"              # all / tw / intl
    year: int = 0
    related: list[str] = field(default_factory=list)   # 沒被點選、但主題重疊而一併收錄的領域
    name: str = ""                   # 需求是某個競賽的名稱時，只找這一場
    stem: str = ""                   # 名稱經搜尋確認時，結果的名稱要原樣包含這段字
    host: tuple[str, ...] = ()       # 依主辦單位找時，該單位的各種寫法
    hack: bool = False               # 依主辦單位找，而且只要黑客松
    empty: list[str] = field(default_factory=list)     # 搜尋引擎重試後仍沒有結果的查詢
    social: list[str] = field(default_factory=list)    # 全部領域一起找時，這次輪到用短句查社群與活動平台的領域
    extra: int = 0                   # queries 最後幾句是輪到深入查的領域，不受一般查詢數上限影響
    lapsed: list[tuple[Contest, int]] = field(default_factory=list, repr=False)   # 已截止又看不出會再辦的，留作「辦過兩屆」的證據
    stop: threading.Event = field(default_factory=threading.Event, repr=False)   # 使用者按了停止
