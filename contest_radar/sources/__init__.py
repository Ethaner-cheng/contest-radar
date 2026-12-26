"""所有來源的登錄表。"""
from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass

from ..config import Settings
from ..models import Plan, RawItem
from ..net import Fetcher
from . import luma, platforms, societies, web


@dataclass(frozen=True)
class Source:
    key: str
    label: str
    group: str   # platform / web / social
    run: Callable[[Plan, Fetcher, Settings], Iterable[RawItem]]
    note: str = ""


SOURCES: tuple[Source, ...] = (
    Source("web", "一般網頁", "web", web.search_web, "學校公告、主辦官網、新聞"),
    Source("societies", "學會與機構", "web", societies.societies, "ASME、NASA、IEEE、材料學會與各校系所的競賽公告頁"),
    Source("bhuntr", "獎金獵人", "platform", platforms.bhuntr, "台灣競賽平台"),
    Source("devpost", "Devpost", "platform", platforms.devpost, "國際黑客松，讀取全部開放中的場次"),
    Source("luma", "Luma", "platform", luma.luma, "黑客松與科技活動"),
    Source("mlh", "MLH", "platform", platforms.mlh, "學生黑客松"),
    Source("ctftime", "CTFtime", "platform", platforms.ctftime, "資安競賽"),
    Source("drivendata", "DrivenData", "platform", platforms.drivendata, "資料科學競賽"),
    Source("contestwatchers", "ContestWatchers", "platform", platforms.contestwatchers, "國際競賽彙整"),
    Source("beecompete", "BeeCompete", "platform", platforms.beecompete, "國際學生競賽目錄"),
    Source("facebook", "Facebook", "social", web.social("facebook"), "公開貼文摘要"),
    Source("instagram", "Instagram", "social", web.social("instagram"), "公開貼文摘要"),
    Source("threads", "Threads", "social", web.social("threads"), "公開貼文摘要"),
    Source("x", "X", "social", web.social("x"), "公開貼文摘要"),
    Source("youtube", "YouTube", "social", web.youtube, "影片標題與說明"),
    Source("bluesky", "Bluesky", "social", platforms.bluesky, "公開貼文"),
)
BY_KEY = {s.key: s for s in SOURCES}
