"""學會、政府單位與系所公告自己的競賽、或轉知校外競賽的那一頁。

這些競賽常常只寫在主辦單位自己的網站，搜尋引擎排得很後面甚至查不到。這裡只記「去哪一頁看」，
頁面上有哪些競賽由 pipeline 順著連結去讀。要加自己科系的公告頁，在 SEEDS 加一行就好。
"""
from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from urllib.parse import urlsplit

from ..config import Settings
from ..domains import mentions_host
from ..models import Plan, RawItem
from ..net import Fetcher


@dataclass(frozen=True)
class Seed:
    url: str
    label: str                  # 這是誰的網頁
    domains: tuple[str, ...]    # 上面多半是哪些領域的競賽；選到其中一個就會去看
    org: str = ""               # 整個網站都是這個單位自己辦的競賽時，填它的簡稱：會補在「Design Challenge」這種名稱前面，並算作第一個領域的競賽

    @property
    def region(self) -> str:
        return "tw" if (urlsplit(self.url).hostname or "").endswith(".tw") else "intl"

    @property
    def field(self) -> tuple[str, ...]:
        """這個單位自己辦的競賽算作哪個領域。"""
        return self.domains[:1] if self.org else ()


SEEDS: tuple[Seed, ...] = (
    # 國外學會與單位
    Seed("https://www.asme.org/conferences-events/competitions", "ASME 美國機械工程師學會", ("mechanical", "engineering"), "ASME"),
    Seed("https://www.imeche.org/events/challenges", "IMechE 英國機械工程師學會", ("mechanical", "mechatronics", "drones"), "IMechE"),
    Seed("https://www.asce.org/communities/student-members/conferences", "ASCE 美國土木工程師學會", ("engineering", "mechanics", "materials"), "ASCE"),
    Seed("https://www.emi-conference.org/student-competitions", "EMI 工程力學學會", ("mechanics", "paper", "engineering"), "EMI"),
    Seed("https://newhome.vtol.org/get-involved/contests-and-awards", "VFS 垂直飛行學會", ("aerospace", "drones"), "VFS"),
    Seed("https://www.nasa.gov/prizes-challenges-and-crowdsourcing/", "NASA 獎金與挑戰賽", ("space", "aerospace"), "NASA"),
    Seed("https://www.nasa.gov/aeronautics-innovation-challenges", "NASA 航空創新挑戰", ("aerospace", "drones"), "NASA"),
    Seed("https://www.nianet.org/challenges/", "NIA 美國國家航空太空研究院", ("space", "aerospace")),
    Seed("https://materialadvantage.org/financial-opportunities/contests", "Material Advantage 材料學生聯盟", ("materials", "paper")),
    Seed("https://www.tms.org/portal/MEMBERSHIP/For_Students", "TMS 礦物、金屬與材料學會", ("materials", "paper"), "TMS"),
    Seed("https://www.asminternational.org/students/", "ASM 國際材料學會", ("materials",), "ASM"),
    Seed("https://students.ieee.org/student-opportunities/contests-for-students/", "IEEE 學生競賽", ("electrical", "electronics", "paper", "semiconductor")),
    Seed("https://www.nlr.gov/about/compete", "NLR 美國國家再生能源實驗室", ("energy",)),
    Seed("https://xtech.army.mil/competitions/", "xTech 美國陸軍創新競賽", ("defense", "drones"), "xTech"),
    Seed("https://www.mathworks.com/academia/students/competitions/global-competitions.html", "MathWorks 學生競賽", ("programming", "engineering", "aerospace", "autonomous", "robotics")),
    # 國內學會與單位
    Seed("https://www.mrst.org.tw/", "中國材料科學學會", ("materials", "paper")),
    Seed("https://www.hiwin.org.tw/", "上銀科技教育基金會", ("mechanical", "mechatronics", "robotics", "paper")),
    Seed("https://www.ncree.niar.org.tw/", "國家地震工程研究中心", ("engineering", "mechanics")),
    Seed("https://www.tairoa.org.tw/", "台灣智慧自動化與機器人協會", ("robotics", "mechatronics")),
    Seed("https://www.teema.org.tw/", "台灣區電機電子工業同業公會", ("electronics", "electrical")),
    Seed("https://www.csme.org.tw/", "中國機械工程學會", ("mechanical", "engineering", "paper"), "CSME"),
    Seed("https://www.aasrc.org.tw/news/all/1", "中華民國航空太空學會", ("aerospace", "space", "drones")),
    Seed("https://www.acw.org.tw/News/Default.aspx", "資安產業跨域聯防推動計畫", ("security",)),
    # 系所的公告，轉知的多半是同領域的校外競賽
    Seed("https://www.mse.ntu.edu.tw/", "臺灣大學材料系", ("materials", "paper")),
    Seed("https://mse.ncku.edu.tw/", "成功大學材料系", ("materials", "semiconductor")),
    Seed("https://www.mse.nchu.edu.tw/", "中興大學材料系", ("materials", "semiconductor")),
    Seed("https://mse.site.nthu.edu.tw/p/412-1298-16776.php?Lang=zh-tw", "清華大學材料系", ("materials", "paper")),
    Seed("https://www.me.ntu.edu.tw/", "臺灣大學機械系", ("mechanical", "engineering")),
    Seed("https://www.me.ntust.edu.tw/p/412-1005-5572.php?Lang=zh-tw", "臺灣科技大學機械系", ("mechanical", "mechatronics")),
    Seed("https://me.ncu.edu.tw/", "中央大學機械系", ("mechanical", "mechanics", "paper")),
    Seed("https://www.me.nchu.edu.tw/", "中興大學機械系", ("mechanical", "robotics")),
    Seed("https://www.ee.ncku.edu.tw/", "成功大學電機系", ("electrical", "electronics", "semiconductor")),
    Seed("https://ece.nycu.edu.tw/", "陽明交通大學電機學院", ("electrical", "electronics", "semiconductor")),
    Seed("https://ee.ncu.edu.tw/announcements?category=event", "中央大學電機系", ("electrical", "electronics", "semiconductor")),
    Seed("https://www.iecs.fcu.edu.tw/", "逢甲大學資訊系", ("programming", "ai")),
    Seed("https://csie.nqu.edu.tw/p/403-1038-11-1.php?Lang=zh-tw", "金門大學資工系", ("programming", "ai", "electronics")),
    Seed("https://www.ss.ncu.edu.tw/", "中央大學太空系", ("space",)),
    Seed("https://www.aero.tku.edu.tw/aero/?page_id=222", "淡江大學航太系", ("aerospace", "space", "defense", "drones")),
)


def _on(url: str, seed: Seed) -> bool:
    """這一頁在不在它的網站上。"""
    host = lambda u: "." + (urlsplit(u).hostname or "").removeprefix("www.")  # noqa: E731
    return host(url).endswith(host(seed.url))


def owner(url: str) -> Seed | None:
    """這一頁是不是某個學會或單位自己的網站。不管是從列表頁還是搜尋引擎找到，都要認得是誰辦的，判斷才會一致。"""
    return next((s for s in SEEDS if s.org and _on(url, s)), None)


def is_ours(board: str) -> bool:
    """這個列表頁是不是在上面某個單位的網站。從這裡找到的競賽，來源記成「學會與機構」。"""
    return any(_on(board, s) for s in SEEDS)


def societies(plan: Plan, net: Fetcher, cfg: Settings) -> Iterator[RawItem]:
    """只交出要去看的頁面。指名找某一場時不看：那一場的消息要到處找，不是到固定的地方找。"""
    if plan.name:
        return
    want = {*plan.domains, *plan.related}
    for s in SEEDS:
        if plan.host:
            if not mentions_host(plan.host, f"{s.label} {s.org}"):
                continue
        elif want and not want & set(s.domains):
            continue
        if plan.region in ("all", s.region):
            yield RawItem("societies", s.url, s.label, listing=True)
