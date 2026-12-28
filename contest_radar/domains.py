"""競賽領域詞庫：分類、競賽判斷與內建搜尋詞。"""
from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from urllib.parse import urlsplit


@dataclass(frozen=True)
class Domain:
    key: str
    label: str
    # 每個關鍵字都是正規表示式片段；英文會自動加上字界。
    zh: tuple[str, ...]
    en: tuple[str, ...]
    query_zh: str
    query_en: str
    # 社群搜尋用的英文短詞；中文短詞預設用 label。
    term_en: str
    term_zh: str = ""
    # 額外搜尋詞：(語言, 查詢)。
    extra: tuple[tuple[str, str], ...] = ()


# 子題搜尋詞：領域名稱查不到、但常自成一類的題目。只選少數領域時才用。
_MORE: dict[str, tuple[tuple[str, str], ...]] = {
    "space": (("en", "rover challenge university teams"), ("zh", "太空 酬載 探測車 學生 競賽")),
    "aerospace": (("en", "student UAV vertical flight design build competition"), ("zh", "飛機設計 風洞 模型飛機 競賽")),
    "programming": (("en", "student supercomputing HPC competition"), ("en", "mathematical modeling contest undergraduate")),
    "ai": (("zh", "生成式AI 雲端 應用 黑客松"), ("en", "mathematical modeling data contest undergraduate")),
    "security": (("zh", "工控資安 攻防 新秀 競賽"), ("en", "student cyber defense competition")),
    "mechanical": (("zh", "創思設計 製作 競賽 大專"), ("en", "student vehicle design rover competition")),
    "mechatronics": (("zh", "智慧製造 機械手臂 感測 專題 競賽"),),
    "robotics": (("en", "university rover challenge robotics teams"), ("zh", "自走車 機器人 格鬥 競賽")),
    "autonomous": (("en", "university rover autonomous navigation challenge"),),
    "drones": (("en", "student vertical flight eVTOL drone design competition"),),
    "electrical": (("en", "IEEE student design contest"), ("zh", "電力電子 馬達控制 專題 競賽")),
    "electronics": (("zh", "通訊 微電腦 應用 設計 競賽"), ("en", "student circuit design contest")),
    "semiconductor": (("en", "EDA CAD contest"), ("zh", "電子設計自動化 晶片設計 競賽 大專")),
    "energy": (("en", "sustainability energy company student challenge"), ("zh", "淨零 永續 科技 國際競賽")),
    "engineering": (("zh", "結構 抗震 橋梁 模型 競賽"), ("en", "engineering invention award students")),
    "mechanics": (("zh", "結構 抗震 模型 製作 競賽"), ("en", "structural mechanics student paper competition"), ("en", "seismic design steel bridge student competition")),
    "materials": (("zh", "材料學會 論文 海報 競賽"), ("en", "materials society student paper poster contest"), ("en", "composite materials student design competition")),
    "paper": (("zh", "機械 電機 材料 碩士論文獎"), ("zh", "工程學會 年會 學生論文競賽"),
              ("en", "engineering student technical paper contest"), ("en", "IEEE ASME student paper competition")),
}

DOMAINS: tuple[Domain, ...] = (
    Domain("space", "太空",
           ("太空", "衛星", "火箭", "立方衛星", "月球", "火星", "軌道(?!挑戰|車|運輸|交通|工程|建設|捷運|燈)", "零重力", "微重力"),
           ("space (?:apps|science|technology|exploration|crops?|design|settlement|industry|agency)", "outer space", "in space",
            r"satellites?(?!\s+(?:observations?|offices?|tv|radio|campus|events?))", "cubesats?", "cansat", "rockets?", "rocketry", "lunar", "orbital", "microgravity", "spacecraft", "nasa", "esa"),
           "太空 衛星 火箭 競賽", "space cubesat rocket student competition", "cubesat rocket"),
    Domain("aerospace", "航太",
           ("航太", "航空", "飛行器", "飛機", "空氣動力", "風洞"),
           ("aerospace", "aeronautics?", "aeronautical", "aviation", "aircraft", "aerodynamics?", "aiaa"),
           "航太 飛行器 航空 競賽", "aerospace aircraft design competition students", "aerospace"),
    Domain("programming", "程式",
           ("(?<!小)(?<!word)程式(?!單|繕打)", "軟體", "演算法", "資訊應用", "資訊服務", "資訊競賽", "寫程式", "應用開發", "開源", "超級電腦", "高[效性]能[運計]算"),
           ("programming", "coding", "software", "algorithms?", "developers?", "icpc", "supercomput(?:ers?|ing)", "hpc", "high[- ]performance computing", "open source", "web apps?", "apis?"),
           "程式設計 軟體 競賽", "programming coding contest", "programming"),
    Domain("ai", "AI 與資料",
           ("人工智慧", "機器學習", "深度學習", "生成式", "大數據", "資料科學", "數據分析", "數學建模", r"(?<![A-Za-z])AI(?![A-Za-z])"),
           ("artificial intelligence", "math(?:ematical)?(?: contest in)? modell?ing", "machine learning", "deep learning", "data science", "llms?", "generative ai", "ai", "computer vision"),
           "AI 人工智慧 資料科學 競賽", "machine learning data science competition", "AI"),
    Domain("security", "資安",
           ("資安", "資訊安全", "網路安全", "駭客攻防", "金盾獎"),
           ("cybersecurity", "cyber security", "cyber (?:defen[cs]e|attacks?|threats?|warfare|range)", "ctf", "capture the flag", "infosec"),
           "資安 CTF 競賽", "cybersecurity CTF competition", "cybersecurity"),
    Domain("mechanical", "機械",
           (r"機械(?!式?(?:複製|背誦|記憶|重複|地|化地))", "機構設計", "創思設計", "模具", "賽車", "車輛工程", "精密製造", "3D列印"),
           ("mechanical", "machine design", "manufacturing", "formula sae", "formula student", "baja sae", "3d printing", "asme", r"cad(?!\s*(?:圖|檔|files?|contest))"),
           "機械 機構設計 競賽", "mechanical engineering design competition students", "mechanical engineering"),
    Domain("mechatronics", "機電",
           ("機電", "自動化", "自動控制", "智慧製造", "機械手臂", "機器手", "儀器", "量測", "感測器"),
           ("mechatronics?", "automation", "control systems?", "instrumentation", "metrology"),
           "機電 自動化 控制 競賽", "mechatronics automation control competition students", "mechatronics",
           extra=(("zh", "儀器 競賽"),)),
    Domain("robotics", "機器人",
           ("(?<!聊天)(?<!對話)(?<!客服)機器人", "機器狗", "機械手臂", "機器手"),
           ("robots?", "robotics?", "rovers?", "robocup", "robomaster", "humanoids?"),
           "機器人 競賽", "robotics competition", "robotics", extra=(("zh", "機械手臂 自動化 競賽"),)),
    Domain("autonomous", "自主載具",
           ("自主載具", "自駕車?", "自動駕駛", "無人載具", "無人車", "自走車", "無人船", "無人艇", "水下載具", "無人潛"),
           ("autonomous (?:vehicles?|driving|cars?|racing|boats?|navigation|systems?|underwater|surface|ground)", "self-driving",
            "auvs?", "ugvs?", "unmanned (?:ground|surface|underwater|systems?)", "ground vehicles?", "robosub", "roboboat", "robotx", "f1tenth", "roboracer"),
           "自駕車 自主載具 無人載具 競賽", "autonomous vehicle self-driving competition", "autonomous vehicle"),
    Domain("drones", "無人機",
           ("無人機", "無人飛行", "無人航空", "多旋翼", "四旋翼", "穿越機"),
           ("drones?", "uavs?", "uas", "suas", "quadcopters?", "multirotors?", "(?:unmanned|uncrewed) (?:aerial|aircraft)", "aerial robot(?:s|ics?)?"),
           "無人機 競賽", "drone UAV competition", "drone"),
    Domain("defense", "國防軍事科技",
           ("國防(?!醫|大學)", "軍事(?!新聞|園區|遺產|遺址|要塞|建築|基地活化|博物館)", "軍工", "國軍", "軍民", "中山科學研究院", "中科院", "反無人機", "飛彈"),
           ("defen[cs]e (?:technology|tech(?:connect)?|(?:&|and) security|innovation|industry|hackathons?|challenges?|applications?|research|systems?)", "department of defen[cs]e",
            "national security", "military", "army", "navy", "air force", "darpa", "nato", "counter-?(?:uas|drone)", "xtech(?:search)?", "dual-use"),
           "國防科技 黑客松 競賽", "defense tech hackathon challenge", "defense tech hackathon", "國防科技 黑客松"),
    Domain("electrical", "電機",
           ("電機", "電力", "馬達", "電網"),
           ("electrical", "power systems?", "power electronics", "motors?", "smart grid", "ieee"),
           "電機 電力 馬達 競賽", "electrical engineering power competition students", "electrical engineering"),
    Domain("electronics", "電子",
           ("電子(?!獲獎|獎狀|手冊|徽章|鍋|郵|信箱|檔|文檔|報|表單|發票|書|票|商務|支付|公文|化|獎|證|參賽證|入選證|完賽證|禮券|畫集|版|列印|媒體|學習|/實體)", r"IC\s?(?:設計|佈局|布局)", "積體電路", "晶片", "嵌入式", "微控制器", "天線", "射頻", "物聯網", "電路", "微電腦", "通訊大賽", "(?:無線|行動|衛星|光)通訊", "訊號處理"),
           ("electronics", "signal processing", "integrated circuits?", "chip design", "antennas?", "radio[- ]frequency", "embedded", "microcontrollers?", "eda", "electronic design automation", "iot", "fpga", "pcb", "hardware", r"stm32\w*", r"esp32\w*", "raspberry pi", "arduino"),
           "電子 電路 嵌入式 競賽", "electronics embedded hardware contest", "electronics"),
    Domain("semiconductor", "半導體",
           ("半導體", "積體電路", r"IC\s?(?:設計|佈局|布局)", "電子設計自動化", "晶片", "晶圓", "先進封裝", "矽智財", "金矽獎"),
           ("semiconductors?", "integrated circuits?", "chip design", "chips", "eda", "electronic design automation", "vlsi(?:d|thon)?", "asics?", "tape-?outs?", "risc-v", "wafers?", "lithography"),
           "半導體 IC設計 競賽", "semiconductor chip design competition students", "chip design"),
    Domain("energy", "能源",
           ("能源", "綠能", "綠電", "儲能", "節能", "太陽能", "太陽光電", "風力發電", "離岸風電", "氫能", "地熱", "核能", "核融合", "淨零", "減碳", "電池"),
           ("(?<!department of )energy(?! (?:drinks?|levels?))", "renewables?", "solar (?:power|cells?|panels?|cars?|decathlon|challenge)", "photovoltaics?", "wind (?:power|turbines?)",
            "hydrogen", "geothermal", "nuclear (?:power|fusion|reactors?)", "batter(?:y|ies)", "net[- ]zero", "decarboni[sz]ation", "clean-?tech", "power grid"),
           "能源 綠能 儲能 淨零 競賽", "renewable energy student competition", "renewable energy"),
    Domain("engineering", "工程",
           ("技能競賽", "抗震", "實務專題", "專題製作", "(?:科技|科技教育|工程|機械|電機|能源|永續)創意實作", "工程(?!款|費|總投資|預算|處|局|隊)", "土木", "結構設計", "橋梁", "化工", "專題實作", "發明展", "創新發明(?!聯盟|協會|學會)", "儀器"),
           ("engineering", "engineers?", "matlab", "simulink", "civil", "structural", "invention", "stem"),
           "工程 專題實作 發明 競賽", "engineering student design challenge", "engineering",
           extra=(("zh", "儀器 競賽"),)),
    Domain("mechanics", "力學",
           ("力學", "有限元素", "流體", "結構分析", "CAE", "電腦輔助工程", "工程模擬"),
           ("mechanics", "finite element", "computer[- ]aided engineering", "engineering simulation", "fluid dynamics", "cfd", "fea", "solid mechanics"),
           "力學 CAE 有限元素 競賽", "mechanics finite element CFD student competition", "CFD simulation"),
    Domain("materials", "材料",
           ("(?<!具及)(?<!具與)材料(?:科學|工程|力學|創新|競賽|論文|應用|學會|分析|設計|與)", "複合材料", "奈米", "金屬材料", "高分子", "陶瓷材料", "新材料"),
           ("materials science", "materials engineering", "composites?", "nanotechnology", "metallurg(?:y|ical)", "(?:metallo|ceramo)graph\\w*", "microstructur\\w+", "polymers?", "advanced materials"),
           "材料科學 複合材料 競賽", "materials science student contest", "materials science"),
    Domain("paper", "論文競賽",
           ("論文(?:競賽|比賽|獎|徵選|徵件|徵稿|發表|甄選)", "(?:學生|碩士|博士|優秀|最佳|學位|研究)論文", "研究海報"),
           ("paper (?:competition|contest|award|prize)", "student papers?", "best paper", "thesis (?:award|competition)", "call for papers", "essay competition"),
           "論文競賽 論文獎 工程", "student paper competition engineering", "student paper"),
    Domain("hackathon", "黑客松",
           ("黑客松", "駭客松", "黑克松"),
           ("hackathons?", "hack ?days?", "hackfest", "hacks"),
           "黑客松 報名", "hackathon registration", "hackathon"),
    # 這一類看主辦者而不是主題，由 is_corporate 判斷；關鍵字只比對標題。
    Domain("corporate", "企業競賽",
           ("企業(?:命題|出題|競賽|挑戰賽|黑客松|創新競賽)",),
           ("corporate (?:challenge|hackathon|innovation challenge)", "company[- ](?:sponsored|hosted)"),
           "股份有限公司 主辦 競賽 大專院校", "student innovation competition sponsored by company", "corporate innovation challenge", "企業 創新競賽",
           (("zh", "企業 校園 創新競賽 大專"), ("zh", "台達 聯發科 鴻海 台積電 校園 黑客松"),
            ("en", "global student competition Siemens Bosch Airbus"), ("en", "NVIDIA Huawei student contest register"))),
)
BY_KEY = {d.key: d for d in DOMAINS}
# 找前者時一併收錄後者：IC 設計就是電子競賽，但頁面常只寫「半導體」；機械系的 CAE、有限元素競賽常只寫「力學」。
RELATED = {"electronics": ("semiconductor",), "mechanical": ("mechanics",)}


def _compile(d: Domain) -> re.Pattern[str]:
    en = "|".join(d.en)
    return re.compile("|".join(d.zh) + rf"|(?<![A-Za-z0-9])(?:{en})(?![A-Za-z0-9])", re.I)


_PATTERNS = {d.key: _compile(d) for d in DOMAINS}

_CONTEST = re.compile(
    r"競賽|比賽|徵賽|黑客松|駭客松|徵件|徵文|徵選|徵稿|挑戰賽|大賽|公開賽|錦標賽|格鬥賽|競速賽|聯賽|創作賽|積木賽|[^\W\d_]{1,6}盃|第\s*[\d一二三四五六七八九十百]+\s*屆[^\s\d,，。]{2,18}獎(?![金勵項學助品狀])|創作獎(?![金勵項學助品狀])|(?-i:(?<![A-Za-z])(?:Hack|Make)[A-Z]{2,}[a-z]*)|論文獎|創意賽|發明展|"
    r"(?<![A-Za-z])(?:competitions?|contests?|hackathons?|challenges?|tournaments?|call for papers|paper award|olympiads?|ctf|\w*hacks?)(?![A-Za-z])",
    re.I)
# 得獎新聞、賽後報導不是可報名的競賽。
_RESULT = re.compile(
    r"實習生|徵才|招考|招募員工|職缺|(?:冠軍|得獎|名單|結果|優勝)\S{0,4}揭曉|得獎(?:名單|公告|結果)|獲獎(?:名單|公告)|榮獲|獲獎|奪冠|(?:學生|同學|團隊|師生|[校系]隊)\S{0,4}[奪獲摘]\S{0,30}(?:冠軍|亞軍|季軍|[金銀銅]牌|[金銀銅首]獎|第[一二三]名)|賀[本我][校系所院]|展現\S{0,4}成果|奪下|勇奪|奪得|摘[金銀銅]|抱回|賀[!！\s]|恭賀|狂賀|恭喜|頒獎典禮|閉幕|成果發表|圓滿落幕|賽後|(?:今|昨|明)(?:日|天|晚)?(?:登場|開幕|舉行|落幕)|\d+\s*(?:支|組)?隊伍?\S{0,4}(?:比拚|比拼|角逐|較勁|競逐|對決|比(?!賽))|得主|摘下|摘冠|人氣(?:評選|投票)|沿革|頒獎.{0,6}實錄|(?:取得|拿下|晉級|闖進|闖入|挺進).{0,6}決賽|決賽門票|備戰|"
    r"(?<![A-Za-z])(?:winners? announced|(?:awards?|competition|contest|challenge|hackathon) winners(?=\s*(?:$|[|｜–—-]))|wins? (?:first|second|third|the|at)|students? wins?|won (?:first|the)|recap|welcomes|br(?:eaks|oke) (?:\w+ ){0,4}records?|selects? (?:\w+ ){0,2}teams|(?:secures?|secured|clinch(?:es|ed)?|earn(?:s|ed)?|br(?:ings?|ought) home) (?:\w+ ){0,3}(?:medals?|prizes?|awards?|titles?|gold|silver|bronze))(?![A-Za-z])", re.I)
_OPEN = re.compile(r"報名|徵件|收件|截止|簡章|即日起|歡迎.{0,8}(?:參加|參賽)|register|registration|apply|applications?|deadline|submissions?|sign up", re.I)


# 「不得使用自動化程式」、「JPG/PNG/AI 檔」這類文字和競賽領域無關。
_BANNED = re.compile(r"不接受|不得|不可|禁止|嚴禁|must not|may not|prohibited|not (?:be )?(?:allowed|accepted|permitted)|ineligible", re.I)
# 贊助商提供的軟體與線上課程，不是競賽主題：「complimentary software」「Deep Learning Onramp | Self-Paced Online Course」
_SUPPLIED = re.compile(r"\b(?:complimentary|free|donated|discounted)\s+(?:[\w-]+\s+){0,2}(?:software|licen[cs]es?)|\bsoftware (?:requests?|licen[cs]es?|donations?|sponsors?(?:hip)?)\b|"
                       r"\bneeds? software\b|\bonramp\b|\bself-paced\b|\bonline (?:courses?|training)\b|免費(?:提供)?\S{0,6}軟體(?:授權)?", re.I)
# 介紹之後的「Complimentary Software」「Competition Resources」底下，全是贊助商的軟體與教材標題，不是競賽主題
_MATERIALS = re.compile(r"^[^\w\n]*(?:(?:complimentary|free) software|(?:competition|general|training|learning|software|additional) resources|tutorials?(?: and videos)?|webinar series)[^\w\n]*$", re.I | re.M)
_TOOL = re.compile(r"(?<![A-Za-z])(?:matlab|simulink)(?![A-Za-z])", re.I)
_FILETYPE = re.compile(r"(?:JPE?G|PNG|PDF|PSD|EPS|TIFF?|AI|CAD|DWG)(?:\s*[/、,]\s*(?:JPE?G|PNG|PDF|PSD|EPS|TIFF?|AI|CAD|DWG))+", re.I)
_ART = re.compile(r"藝術|影音|影片|(?<!衛星)影像(?:大賽|創作|徵件)|短片|微電影|紀錄片|漫畫|(?:古典|現代|童|新)詩|詩[作歌]|教案|建築(?:設計|競賽|與設計)|住宅設計|時尚|美學|廚|葡萄酒|繪畫|畫展|美術|插畫|攝影|音樂|歌唱|舞蹈|作文|散文|新詩|朗讀|演講|美食|烘焙|路跑|馬拉松|歌喉|文學|法學|寫作|繪本|成語|書法|短劇|歌曲|圖文|圖像|梗圖|迷因|劇本|電影|戲劇|徵文|美展|家具|LOGO|吉祥物|視覺設計|包裝設計|(?<!軟體)(?<!整合)(?<!設備)(?<!科技)(?<!程式)(?<!應用)(?<!實作)創作(?:大賽|競賽|比賽|募集|徵件|補助)|(?<![A-Za-z])(?:piano|violin|strings|music|singing|dance|poetry|choir|culinary)(?![A-Za-z])", re.I)

# 攝影、路跑、選美的內文常有空拍機、計時晶片等字，但不是技術競賽。Photonics（光電）、Photovoltaic（太陽能）不是攝影。
_PHOTO = re.compile(r"攝影|路跑|(?<![客式發A-Za-z])(?<!編程)馬拉松|公路賽|選美|夫人|(?<![A-Za-z])photo(?:s|shoot|graph\w*|journal\w*)?(?![A-Za-z])|(?<![A-Za-z])(?:fun|color|colour|charity|road|trail|night|virtual|\d+\s?k)[ -]run(?![A-Za-z])|(?<![A-Za-z])run(?:ning)? (?:race|event)|(?-i:(?<![A-Za-z])RUN(?![A-Za-z]))", re.I)
# 系上辦的球賽，網頁上到處都是系所的領域。「無人機足球」「機器人拳擊」才是技術競賽
_SPORT = re.compile(r"[籃排足壘棒羽桌網撞]球|球賽|運動會|田徑|游泳|拔河|龍舟|(?<![A-Za-z])(?:basketball|football|soccer|volleyball|baseball|softball|tennis|badminton|rugby|hockey)(?![A-Za-z])", re.I)
# 語文、觀光、投資、教學等題目常順帶提到 AI 或軟體；仍可能是企業辦的學生競賽，所以和藝文類分開。
_DRAWN = re.compile(r"漫畫|繪畫|畫畫|劇場|徵文|作文|歌唱|歌曲|書法|舞蹈")
# 英文名稱要緊接著「… Contest」才算；「Photo Editing App Challenge」是寫程式，工程製圖、金屬抽製也不是畫圖
_DRAWN_EN = re.compile(r"(?<!engineering )(?<!technical )(?<!mechanical )(?<!cad )(?<!deep )(?<!wire )(?<![a-z])(?:drawing|painting|sketching|illustration|photo(?:graphy)?|poetry|poem|"
                       r"singing|songwriting|dance|calligraphy|cosplay|creative writing|short story) (?:challenge|contest|competition|awards?|prize)(?![a-z])", re.I)
# 「invites photographers …」：一開頭就說找的是攝影師、漫畫家，規則再怎麼提到 AI 也不是技術競賽；同一句還找工程師的不算
_ARTISTS = re.compile(r"\b(?:invit(?:es?|ing)|call(?:s|ing)? (?:for|on|upon)|open to|welcomes?|seek(?:s|ing)?)\s+(?:[\w’'-]+,?\s+){0,6}?(?:photographers?|illustrators?|cartoonists?|painters?|poets?|film-?makers?|musicians?|composers?|"
                      r"sculptors?|(?:comics?|visual|graphic|digital|street)\s+artists?|artists)\b", re.I)
_BUILDERS = re.compile(r"\b(?:engineer|developer|programmer|coder|scientist|researcher|technolog|maker|inventor|hacker|roboticist|start-?up)", re.I)
_SOFT = re.compile(r"個案|公關|傳播|廣告|英語|英文|雙語|口說|人文|遊程|觀光|旅遊|餐飲|教育創新|教學創新|模擬交易|股市|台股|期貨|理財|零售|行銷|性別|(?<!研究)補助|公益")
# 國際設計獎與建築競圖：什麼作品都收，簡章會順帶提到能源、軟體、工程。
_STYLE = re.compile(r"競圖|都市再生|新銳設計|國際設計(?:競賽|大獎|獎)|設計(?:大)?獎|(?<![A-Za-z])(?:product design|design awards?)(?![A-Za-z])", re.I)
_GENRE = re.compile(r"視覺傳達|平面設計|室內設計|建築設計|景觀設計|時尚設計|服裝設計|產品設計|包裝設計|海報設計|品牌設計|空間設計|珠寶|工藝設計|傳達設計|廣告設計")


def for_artists(text: str) -> bool:
    """介紹的第一段就寫明徵求的是攝影師、插畫家或漫畫家。"""
    return any(_ARTISTS.search(s) and not _BUILDERS.search(s) for s in re.split(r"[\n.!?。]+", text[:800]))


def plain(s: str) -> str:
    """把「𝙏𝙎𝙈𝘾」這類裝飾用粗斜體字還原成一般英數字。"""
    return "".join(unicodedata.normalize("NFKC", c) if "\U0001d400" <= c <= "\U0001d7ff" else c for c in s)


_WANT_FIRM = re.compile(r"企業|公司|廠商|業界|財團|(?<![A-Za-z])(?:corporate|company|companies|enterprise|industry[- ]sponsored)(?![A-Za-z])", re.I)


def wants_corporate(request: str) -> bool:
    """使用者的需求是否指定要企業辦的競賽。"""
    return bool(_WANT_FIRM.search(request))


# 主辦者是不是企業。只看主辦欄位與標題，贊助、執行單位不算。
_FIRM = re.compile(r"(?:公司|企業|集團|金控|控股)(?=[^\u4e00-\u9fff]|主辦|舉辦|$)|[(（]股[)）]|(?<![A-Za-z])(?:inc|llc|ltd|gmbh|corp(?:oration)?|co\.,? ltd|plc|s\.a\.|pte)(?![A-Za-z])", re.I)
_BRAND = re.compile(
    r"台積電|聯發科|旺宏|上銀科技|鴻海|富士康|台達(?:電|盃|集團)|聯電|華碩|宏碁|廣達|緯創|和碩|仁寶|英業達|研華|日月光|瑞昱|聯詠|友達|群創|中華電信|台灣大哥大|遠傳|"
    r"台塑|中鋼|中油|台電|趨勢科技|微軟|輝達|英特爾|高通|三星|華為|騰訊|阿里巴巴|字節跳動|大疆|西門子|博世|施耐德|達梭|國泰金|玉山銀|中信金|富邦|永豐|"
    r"奇景|原相|元大|CareerHack|Imagine Cup|Swift Student Challenge|Schneider Go Green|Fly Your Ideas|Brandstorm|"
    r"(?<![A-Za-z])(?:TSMC|PixArt|Himax|MediaTek|Macronix|Foxconn|Delta Electronics|ASUS|Acer|Advantech|NVIDIA|Intel|AMD|Qualcomm|Texas Instruments|Infineon|NXP|STMicroelectronics|"
    r"Synopsys|Cadence Design|Analog Devices|Micron|Samsung|Huawei|Tencent|Alibaba|ByteDance|Microsoft|Google|Amazon|AWS|IBM|Oracle Cloud|Salesforce|SAP|Cisco|Atlassian|"
    r"Twilio|Stripe|JetBrains|Cloudflare|MongoDB|OpenAI|Anthropic|Mistral AI|Hugging Face|Databricks|Snowflake|Nebius|ElevenLabs|Cognizant|Accenture|Devpost|DevNetwork|"
    r"Siemens|Bosch|Schneider Electric|Honeywell|General Electric|Hitachi|Mitsubishi|Toyota|Hyundai|Tesla|Airbus|Boeing|Lockheed Martin|Northrop Grumman|Raytheon|RTX|"
    r"BAE Systems|Rolls-Royce|SpaceX|DJI|MathWorks|Ansys|Dassault|Autodesk|SolidWorks|Altair|Red Bull|L'Or[eé]al|Unilever|TotalEnergies|ExxonMobil|Equinor)(?![A-Za-z])", re.I)
# 學校、政府、社團即使名稱裡有公司名，也不是企業主辦。
_NOT_FIRM = re.compile(
    r"大學|學院|學校|高中|高職|國中|國小|學系|社團|政府|公所|[市縣]府|教育部|經濟部|國防部|協會|學會|公會|"
    r"基金會|universit|college|school|student|(?<![A-Za-z])(?:clubs?|societ(?:y|ies)|associat\w+|olympiads?|leagues?|council|federation|foundation|leaders|awards?|prot[eé]g[eé]|academy|institute|chapter|government|ministry|department)(?![A-Za-z])", re.I)
# 頁面上的主辦欄位，到換行或下一個欄位為止。
_HOST = re.compile(
    r"(?<!非)主辦(?:單位|機構|公司|企業|方)?\s*[：:｜|\n]\s*(?P<a>[^\n。]{2,80})|"
    r"(?<![A-Za-z])(?:organi[sz]ed|hosted|presented) by[:\s]+(?P<b>[^\n.;]{2,60})", re.I)
_NEXT_FIELD = re.compile(r"\s*(?:[(（]?[一二三四五六七八九十][)）]?、|協辦|執行|承辦|贊助|指導|合作|聯絡)")


def _is_firm(names: str) -> bool:
    return any((_FIRM.search(n) or _BRAND.search(n)) and not _NOT_FIRM.search(n) for n in re.split(r"[、，;；/&]|,(?!\s*(?i:inc|llc|ltd|co|corp)(?![A-Za-z]))|\s+(?:and|with|x)\s+", names))


def is_corporate(title: str, organizer: str = "", text: str = "") -> bool:
    """由企業主辦。藝文、路跑等行銷活動不算。"""
    if _ART.search(title) or _PHOTO.search(title):
        return False
    if _BRAND.search(title) or (organizer and _is_firm(organizer)):
        return True
    return any(_is_firm(_NEXT_FIELD.split(m["a"] or m["b"], maxsplit=1)[0]) for m in _HOST.finditer(text[:12000]))


# 企業辦的活動要是技術、創新、商業或學生競賽才算；抽獎、集氣、休閒活動不算。
_SERIOUS = re.compile(r"創新|創業|科技|技術|智慧|數位|應用|工程|研發|專題|資訊|實習|商業|零售|行銷|企劃|個案|管理|企業競賽|接班人|大專|大學|校園|學生|(?<![A-Za-z])(?:ict|innovat\w+|tech\w*|engineering|start-?ups?|business|student|campus|developers?|digital|global)(?![A-Za-z])", re.I)
_PROMO = re.compile(r"抽獎|集氣|按讚|(?<![A-Za-z])(?:campaign|giveaway|sweepstakes?)(?![A-Za-z])", re.I)
_SERIOUS_TEXT = re.compile(r"(?<![A-Za-z])(?:innovation|technology|tech|engineering|ict|start-?up|coding|software)(?![A-Za-z])[^.\n]{0,30}(?:competition|challenge|contest)", re.I)


def _serious(title: str, text: str) -> bool:
    return not _PROMO.search(title) and bool(_BRAND.search(title) or _SERIOUS.search(title) or _SERIOUS_TEXT.search(text[:1500]))


_STAMP = re.compile(r"(?<=\S)\s+(?:(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]* \d{1,2}, 20\d\d|20\d\d年\d+月\d+日|\d+ (?:minutes?|hours?|days?) ago) · ")


def own_post(text: str) -> str:
    """搜尋摘要若接著另一個「日期 ·」，後面就是別篇貼文了。"""
    m = _STAMP.search(text)
    return text[:m.start()] if m else text


def is_supplied(line: str) -> bool:
    return bool(_SUPPLIED.search(line))


def _intro(text: str) -> str:
    """教材清單之前的競賽介紹；沒有教材清單就回傳空字串。選單裡的同名項目前面還沒有成段的文字，不算。"""
    heads = (text[:m.start()] for m in _MATERIALS.finditer(text))
    return next((h for h in heads if any(len(line) >= 80 for line in h.split("\n"))), "")


def _evidence(text: str) -> str:
    """留下可判斷領域的句子：去掉重複句、禁止條款、贊助商提供的軟體與檔案格式。"""
    parts = dict.fromkeys(p.strip() for p in re.split(r"[\n。;；!！?？]+", text))
    return "\n".join(_FILETYPE.sub("", p) for p in parts if p and not _BANNED.search(p) and not is_supplied(p))


# 設計類簡章常見的永續口號；出現在內文時不足以證明是能源競賽，出現在標題才算。
_SLOGAN = re.compile(r"節能|淨零|減碳|net[- ]zero|energy[- ](?:saving|efficient)", re.I)


# 「conference programming」是安排議程，不是寫程式。
_AGENDA = re.compile(r"(?:conference|event|outreach|educational)\s+programming(?!\s+(?:contest|competition|challenge))|programming\s+(?:at|for)\s+(?:\w+\s+)?(?:meetings|conferences|events|members)", re.I)


# 「使用 AI 須揭露」「線上 AI 監考」是作品規範，不是競賽主題。
_AI = r"(?:生成式\s*)?(?:(?<![A-Za-z])AI(?![A-Za-z])|人工智慧)(?:\s*[(（]\s*(?:AI|人工智慧)\s*[)）])?"
_AI_RULE = re.compile(rf"(?:使用|經|非由)\s*(?:任何|到|各種|了)?\s*{_AI}(?:\s*或\s*{_AI})?|(?:揭露|聲明|標註|註明)[^\n。]{{0,12}}?{_AI}|{_AI}[^\n。]{{0,12}}?(?:揭露|聲明|標註|註明)|"
                      rf"{_AI}\s*(?:技術)?\s*(?:可做為|作為|可作為|僅可)?\s*(?:使用|工具|軟體|生成|輔助|協助|監考|產出|產生|資源|對戰|贊助|協作(?!挑戰|競賽|組)|共創|創作|素養|倫理|浪潮|時代|創意類|影音|假訊息|行銷)|"
                      rf"(?:在|當|面對|隨著|因應)\s*{_AI}[^\n。，,]{{0,20}}?(?:當下|今日|今天|趨勢|快速發展|蓬勃發展)|(?:rapid|recent)\s+(?:advances?|advancements?|development|rise|growth|evolution)\s+(?:of|in)\s+(?:{_AI}|artificial\s+intelligence)|"
                      # 「AI-generated images」「Declare any AI use」「Use of AI tools must be disclosed」
                      r"\bAI[- ](?:generated|assisted|transformed|created|made|enhanced|altered|edited)\b[^.\n]{0,40}?\b(?:image|photo|picture|art|illustration|editing|content|text|work|submission|entr(?:y|ies)|material|music|video|writing|essay)\w*|"
                      r"\b(?:use|usage) of (?:generative |any )?AI(?: tools?)?(?=\s*(?:[.,;)\n]|$|is\b|are\b|must\b|should\b|may\b|or\b|to (?:generate|create|write|produce)|in (?:your|the|any|this) (?:submission|entry|work|essay|application)))|"
                      r"\bAI (?:use|usage|entries|policy|detection|detectors?|statement|declaration|disclosure)\b|\b(?:declare|disclose|declaration|disclosure)\b[^.\n]{0,30}\bAI\b|\bwithout (?:the (?:use|help) of )?(?:generative )?AI\b", re.I)
# 「參賽類別：包裝設計｜機電工程設計｜AI 運用」：明寫的類別提到一次就夠；「電機工程系」是科系，不算。
_TRACK = re.compile(r"(?:機電|機械|電機|電子|航太|材料|土木)(?:工程)?(?:設計|應用|創作)?(?:類|組(?!件|裝|成|合|織))|(?:機電|機械|電機|航太)工程(?:設計|應用|創作)")
_SKILL = re.compile(r"技能競賽|實務專題|專題製作|專題實作|\S{0,4}創意實作")
_MAKER = re.compile(r"創新|創意|新創|科技|技術|實作|專題|發明|工程")


def _mentions(found: Iterable[re.Match], body: str) -> int:
    """內文提到幾次，前後文都一樣的只算一次。"""
    near = lambda s: re.sub(r"\s+", "", s)  # noqa: E731
    return len({(near(body[max(0, m.start() - 12):m.start()])[-4:], m[0].lower(), near(body[m.end():m.end() + 12])[:4]) for m in found})


# 網址與信箱不是內容：「ghsa.org.tw/esa/home」不是歐洲太空總署。「Node.js/Python」則是技術名稱，不是網址。
_ADDRESS = re.compile(r"https?://[^\s\u4e00-\u9fff]+|(?<![\w.@-])[\w.-]+@[\w.-]+|(?<![\w.-])(?!(?:\w+\.js|(?:asp|ado|vb)\.net)/)[a-z0-9-]+(?:\.[a-z0-9-]+)+/[^\s\u4e00-\u9fff]*", re.I | re.A)


# 「資訊工程學系」「自動化與機器人協會」是主辦單位，不是競賽主題。
_ORG_AFTER = re.compile(r"(?:(?!賽|由|是|為|的|參|組|類)[\u4e00-\u9fffA-Za-z]){0,10}?(?:學系|系所|研究所|學會|協會|公會|研究中心|研發中心|研究院|實驗室|學院|系友|基金會|聯盟|系(?=[\s、，,）)]|$))|"
                        r"\s+(?:(?:and|&)\s+)?(?:\w+\s+)?(?:college|university|school|department|society|club|institute|association|laborator(?:y|ies))(?![A-Za-z])", re.I)
_ORG_BEFORE = re.compile(r"(?:department|school|college|institut(?:e|ion)|faculty|society) of (?:\w+ ){0,3}$", re.I)
# 「無人機產業概念賽」「仿生機器人組」：項目名稱寫明的，提到一次就夠。
_ITEM_AFTER = re.compile(r"(?!競賽|比賽|大賽)[^\s、，,。；;：:（(）)｜|]{0,8}?(?:賽(?!車|道|事|程|制|前|後|果)|組(?!件|裝|成|合|織|別)|類(?!似|別|型))")
_ITEM_BEFORE = re.compile(r"項目|賽項|組別|類別|分組|分為|包含|包括")
# 本來就常一起出現的領域，內文提到兩次就夠。
_NEAR = ({"semiconductor", "electronics", "electrical"}, {"mechanical", "mechatronics", "robotics", "mechanics", "engineering"}, {"space", "aerospace"},
         {"drones", "aerospace", "autonomous", "defense"}, {"robotics", "autonomous", "drones"}, {"programming", "ai"}, {"mechanics", "engineering", "materials"})
_EDA = re.compile(r"(?<![A-Za-z0-9])EDA(?![A-Za-z0-9])")
_CHIP = re.compile(r"晶片|積體電路|半導體|電路|電子設計自動化|(?<![A-Za-z])(?:ic|chips?|circuits?|cad|vlsi|electronic|semiconductors?)(?![A-Za-z])", re.I)


def _hits(pat: re.Pattern, body: str) -> tuple[list[re.Match], list[re.Match]]:
    """(全部, 去掉單位名稱後的)。"""
    every = list(pat.finditer(body))
    return every, [m for m in every if not _ORG_AFTER.match(body, m.end()) and not _ORG_BEFORE.search(body, max(0, m.start() - 60), m.start())]


# 論文競賽什麼學科都有，這裡只收理工的。標題寫明是下列領域，或內文談這些比談技術多，就不收。
_OTHER_FIELD = re.compile(
    r"(?<!工程)(?<!工程與)(?<!工程及)(?<!工程暨)管理(?![員者局處費]|中心|系統|平[台臺]|辦法|規則|要點)|經營|經濟(?!部)|社會(?:福利|科學|工作|學)|社福|保險|壽險|金融|財經|財務|會計|行銷|彩券|體育|運動(?!科技)|"
    r"人文|法律|法學|勞資|勞動(?!部)|歷史|哲學|政治|心理學|神學|傳播|文學|護理|醫學(?!工程)|醫療(?!器材)|癌|牙[體醫]|臨床|藥學|公共安全|消防|水產|漁業|農業|食品|高齡|長照|"
    r"(?<![A-Za-z])(?:(?<!engineering )(?<!operations )management|business|econom(?:y|ics)|financ(?:e|ial)|insurance|law|legal|philosophy|history|politics|psychology|theology|humanities|"
    r"social (?:sciences?|work|policy)|labor|employment|medicine|medical|clinical|cancer|nursing|dental|literature)(?![A-Za-z])", re.I)
_ESSAY = re.compile(r"小論文|(?<![A-Za-z])essays?(?![A-Za-z])", re.I)
_TECHNICAL = re.compile(r"科技(?!管理|法律)|理工|(?<![A-Za-z])(?:technical|technology|scientific)(?![A-Za-z])", re.I)


def off_field(title: str, text: str, domains: list[str]) -> bool:
    """論文競賽，但主題不是理工。使用者搜尋「論文競賽」時的分類不受影響，只在決定要不要收錄時用。"""
    if "paper" not in domains or not (_PATTERNS["paper"].search(title) or set(domains) <= {"paper", "corporate"}):
        return False
    fields = [p for k, p in _PATTERNS.items() if k not in ("paper", "hackathon", "corporate")]
    if any(p.search(title) for p in fields):
        return False
    if _OTHER_FIELD.search(title) or _ESSAY.search(title):
        return True
    body = _AI_RULE.sub("", _evidence(_ADDRESS.sub(" ", plain(text)[:4000])))
    return not _TECHNICAL.search(title) and not 0 < sum(len(p.findall(body)) for p in fields) >= len(_OTHER_FIELD.findall(body))


def classify(title: str, text: str = "", hints: tuple[str, ...] = (), organizer: str = "", broad: bool = False) -> list[str]:
    """回傳相關領域，最相關的在前。標題命中即算；內文要提到兩次以上，題目明顯屬於別類時要更多佐證。

    broad 代表頁面來自什麼比賽都收的平台：那裡的摘要會和內文重複，同一句話不能算兩次，否則「電子鍋」也成了電子競賽。
    """
    title, text = plain(title), plain(text)
    if _DRAWN_EN.search(title):  # 連平台預設的「黑客松」也不採用
        return []
    if _PHOTO.search(title) or _DRAWN.search(title) and not re.search(r"黑客松|駭客松|hackathon", title, re.I):  # 空拍攝影比賽不是無人機技術競賽，太空繪畫比賽也不是太空競賽
        return list(hints)
    if not any(p.search(title) for k, p in _PATTERNS.items() if k not in ("ai", "corporate")) and for_artists(text):
        return list(hints)
    if intro := _intro(text):
        text = _TOOL.sub(" ", intro)
    body = _evidence(_ADDRESS.sub(" ", text[:4000]))
    if _ART.search(title) and not _CHIP.search(f"{_EDA.sub(' ', title)}\n{body}"):  # 有些展演平台也叫 EDA
        title, body = _EDA.sub(" ", title), _EDA.sub(" ", body)
    named = {k: len(p.findall(title)) for k, p in _PATTERNS.items() if k != "corporate" and p.search(title)}
    if _SPORT.search(title) and not named.keys() & {"drones", "robotics", "autonomous", "ai", "programming", "hackathon"}:
        return list(hints)
    mixed = not named and len(set(_GENRE.findall(text))) >= 3
    style = mixed or bool(_STYLE.search(title))
    soft = style or bool(_ART.search(title) or _SOFT.search(title))
    if soft and _SKILL.search(title):  # 「遊程設計暨專題製作競賽」的專題製作不代表工程
        named = {k: n for k, n in named.items() if k != "engineering" or _PATTERNS[k].search(_SKILL.sub(" ", title))}
        body = _SKILL.sub(" ", body)
    # 其他領域已寫在標題時，內文順帶提到的要更明確，否則資安競賽也會因為一句「軟體」變成程式競賽。
    near = {k for group in _NEAR if group & named.keys() for k in group}
    count = _mentions if style or broad and not _MAKER.search(title) else lambda found, s: len(found)
    scores: dict[str, int] = {}
    spare: dict[str, int] = {}
    once: dict[str, int] = {}
    for key, pat in _PATTERNS.items():
        if key == "corporate":
            continue
        need = 6 if style else 5 if soft else 3 if named and key not in near and not intro else 2
        clean = _SLOGAN.sub("", body) if key == "energy" else _AGENDA.sub(" ", body) if key == "programming" else _AI_RULE.sub("", body) if key == "ai" and key not in named else body
        every, real = _hits(pat, clean)
        seen = count(every, clean)
        n = min(len(real), seen) if len(real) < len(every) else seen
        if n < need and (named and not soft and key != "ai" and any(_ITEM_AFTER.match(clean, m.end()) and _ITEM_BEFORE.search(clean, max(0, m.start() - 80), m.start()) for m in real)
                         or n and (mixed or not soft) and any(pat.search(m.group()) for m in _TRACK.finditer(clean))):
            n = need
        if key in named or n >= need or key in hints:
            scores[key] = named.get(key, 0) * 5 + min(n, 6) + (8 if key in hints else 0)
        elif len(real) < len(every) and seen >= need:
            spare[key] = min(seen, 6)
        elif intro and n:
            once[key] = n
    if soft and set(scores) == {"ai"} and "ai" not in hints and (style or _ART.search(title) or _mentions(_PATTERNS["ai"].finditer(ai := _AI_RULE.sub("", body)), ai) < 12):
        scores = {}  # 詩文、影片、設計獎只是「可以用 AI 創作」
    if not scores and not soft:  # 沒有其他線索時，由哪個系所或學會主辦仍可說明主題
        scores = spare or once  # 介紹只有一兩句時，提到一次就算
    out = sorted(scores, key=lambda k: -scores[k])[:5]
    if (_PATTERNS["corporate"].search(title) and not _ART.search(title)) or is_corporate(title, organizer, text) and (out or _serious(title, text)):
        out[1:1] = ["corporate"]  # 放第二位，後續截短清單時不會被切掉
    return out[:5]


# 「軍備競賽」是新聞用語，不是競賽活動。
_ARMS = re.compile(r"(?:軍備|軍武|核武)\)?\s*競賽|(?:arms|space) race|新一輪\S{0,6}競賽|(?:美中|中美|全球)(?:太空|科技|晶片|AI|軍事)\S{0,3}競賽", re.I)


# 研討會、大會的內文常提到附帶的競賽，但頁面本身不是競賽。
_EVENT = re.compile(r"技術大會|用戶大會|博覽會|研討會|論壇|年會")
_EVENT_EN = re.compile(r"(?<![A-Za-z])(?:conference|symposium|webinar|workshop)(?![A-Za-z])", re.I)


# 「(中央社記者某某台北6日電)」「6組團隊獲得優勝」：標題就算有「徵件」也是賽後新聞。
_PRESS = re.compile(r"^\W*(?:中央社|記者)[^)）\n]{0,24}(?:電|報導)[)）]|獲得(?:優勝|冠軍|首獎)")


# 「台電僱員招考 1月5日開放報名」：有「報名」也不是競賽。
_CAMP = re.compile(r"交流(?:計[劃畫]|團)|參訪團|志工|營隊|[冬夏]令營|科學營|集訓營|培訓營|體驗營|(?<![A-Za-z])webinar(?![A-Za-z])|camp(?![A-Za-z])", re.I)
# 「…暑期競技營」「…2027 臺大工科營」：名稱以營結尾；「經營」「民營」不是
_CAMP_END = re.compile(r"(?<![經民國公陣露軍運])營\s*(?:(?:19|20)\d\d)?\s*(?:$|[|｜(（!！—–·•-])|營隊(?:課程|活動|報名|資訊)")
_ORG_NAME = re.compile(r"(?:協會|學會|公會|基金會|聯盟)(?![\u4e00-\u9fff])|(?<![A-Za-z])(?:association|society|foundation|club)(?![A-Za-z])", re.I)
_CONFERENCE = re.compile(r"(?:premier|international|annual|flagship) conference|conference (?:on|in|for)\b|研討會", re.I)
_JOB = re.compile(r"招考|徵才|僱員|雇員|月薪|起薪|職缺|招聘|實習生|(?:甄選|甄試|招募)[^，,。!！?？]{0,12}\d+\s*[名人]")


def is_news(title: str) -> bool:
    """得獎、賽後新聞或徵才的標題。"""
    if _JOB.search(title) and not re.search(r"競賽|比賽|挑戰賽|大賽|黑客松|駭客松", title):
        return True
    return bool(_PRESS.search(title) or _RESULT.search(title) and not _OPEN.search(title))


def ends_as_camp(title: str) -> bool:
    """標題以「某某營」收尾；「某某競賽暨培訓營」仍是競賽。"""
    return bool(_CAMP_END.search(title)) and not re.search(r"(?:賽|黑客松)\s*(?:暨|及|與|和|&|\+)", title)


def is_camp(title: str, text: str = "") -> bool:
    """營隊、線上講座、交流計畫，而不是競賽。標題只寫學校名稱時看內文。"""
    if ends_as_camp(title):
        return True
    if re.search(r"[賽盃獎]|大賞|黑客松|駭客松|hackathon|competition|contest|challenge|award|(?<![A-Za-z])ctf(?![A-Za-z])", _CAMP.sub("", title), re.I):
        return False
    return bool(_CAMP.search(title)) or len(re.findall(r"營隊|[冬夏]令營|科學營|集訓營|體驗營", text[:3000])) >= 3


def is_org_home(title: str, url: str, text: str = "") -> bool:
    """協會、學會、社團與研討會的首頁只是提到競賽，不是一場競賽。"""
    if urlsplit(url).path.strip("/") or has_contest_word(title):
        return False
    return bool(_ORG_NAME.search(title) or _CONFERENCE.search(text[:300]) and not re.search(r"(?:cup|games|race|rally)\b|盃|賽", title, re.I))


# 研討會徵稿、系慶紀念品徵稿：有「徵稿」但不是競賽。
_NOT_A_CONTEST = re.compile(r"(?:會議|研討會|年會)\S{0,8}\s*\S{0,4}(?:徵稿|徵文|投稿)|紀念品|系徽|校徽|系服|班服|校歌")
_RIVALRY = re.compile(r"競賽|比賽|挑戰|大賽|獎|盃|黑客松|competition|contest|challenge|award", re.I)


def is_fair(title: str) -> bool:
    """「某某黑客松｜線上書展」：書商借競賽的名稱賣書。"""
    return bool(re.search(r"(?:線上|主題|聯合)書展|書展\s*(?:[，,|｜!！]|$)", title))


def looks_like_contest(title: str, text: str = "") -> bool:
    """看起來是可以參加的競賽，而不是得獎新聞或無關頁面。"""
    title, text = _ARMS.sub("", title), _ARMS.sub("", text)
    if _NOT_A_CONTEST.search(title) and not _RIVALRY.search(title):
        return False
    if not _CONTEST.search(title) and len(_CONTEST.findall(text[:1500])) < 2:
        return False
    if not _CONTEST.search(title) and (_EVENT.search(title) or _EVENT_EN.search(title) and sum(not w.lower().startswith("call") for w in _CONTEST.findall(text[:1500])) < 2):
        return False
    if is_camp(title, text):
        return False
    return not is_news(title)


# 新聞常用的比喻，不是真的競賽。
_METAPHOR = re.compile(r"(?:軍備|太空|晶片|半導體|能源|科技|AI|人工智慧|美中|中美)\)?\s*競賽(?!.{0,20}(?:報名|簡章|徵件))|space race|arms race", re.I)


def looks_like_open_call(title: str, text: str) -> bool:
    """社群貼文雜訊多，必須同時提到競賽與報名資訊。"""
    both = _METAPHOR.sub("", f"{title}\n{text}")
    return bool(_CONTEST.search(both) and _OPEN.search(both)) and looks_like_contest(title, both)


def without_topics(text: str) -> str:
    """去掉各領域的主題詞，剩下的才是競賽自己的名字。"""
    gone = {i for key, pat in _PATTERNS.items() if key != "corporate" for m in pat.finditer(text) for i in range(*m.span())}
    return "".join(ch for i, ch in enumerate(text) if i not in gone)


def has_contest_word(text: str) -> bool:
    return bool(_CONTEST.search(text))


def recent_queries(keys: list[str], year: int) -> list[tuple[str, str]]:
    """第四季主要找隔年的競賽，但例行賽常只有今年的資訊，所以少數領域時也查今年。"""
    if len(keys) > 4:
        return []
    return [("zh", f"{year} {q}") for k in keys if k in BY_KEY for q in (BY_KEY[k].query_zh, *(x for lang, x in BY_KEY[k].extra if lang == "zh"))]


def default_queries(keys: list[str], year: int) -> list[tuple[str, str]]:
    """每個領域各一組中英文搜尋詞，回傳 (語言, 查詢)。"""
    out: list[tuple[str, str]] = []
    for d in (BY_KEY[k] for k in keys if k in BY_KEY):
        out.append(("zh", f"{year} {d.query_zh}" + ("" if "報名" in d.query_zh else " 報名")))
        out.append(("en", f"{d.query_en} {year}"))
        out += [(lang, f"{year} {q}" if lang == "zh" else f"{q} {year}") for lang, q in d.extra]
        # 只選少數領域時多用一種問法，不讓結果全靠單一查詢；領域多時略過以控制時間。
        if len(keys) <= 4 and d.key != "corporate":
            name = d.label.split("與")[0].strip()
            out.append(("zh", f"{name} {year}" if re.search(r"競賽|黑客松", name) else f"{name}競賽 {year}"))
            if not re.search(r"競賽|黑客松", name):  # 名稱叫「獎」的，用「競賽」常搜不到
                out.append(("zh", f"{name} 創意獎 創新獎 徵件 {year}"))
            # 學校公告的常見寫法：「115年度全國大專校院某某競賽」；國外的例行賽常叫 challenge
            out.append(("zh", f"全國大專校院 {'' if name == '工程' else name} 競賽 {year - 1911}年度"))
            out.append(("en", f"annual {d.term_en} student challenge {year}"))
            out += [(lang, f"{q} {year}") for lang, q in _MORE.get(d.key, ())]
    return out


# 主辦單位的不同寫法；第一個用來搜尋，其餘用來比對。
_HOST_ALIASES = (("國家太空中心", "TASA"), ("NASA", "美國太空總署", "美國航太總署"), ("ESA", "歐洲太空總署"), ("JAXA", "日本宇宙航空研究開發機構"),
                 ("中山科學研究院", "中科院", "NCSIST"), ("工業技術研究院", "工研院", "ITRI"), ("國家實驗研究院", "國研院", "NARLabs"), ("國家科學及技術委員會", "國科會", "NSTC"),
                 ("IEEE",), ("ASME",), ("AIAA",), ("SAE",), ("DARPA",), ("NATO",), ("CERN",))
_HOST_WORD = re.compile(r"[\u4e00-\u9fffA-Za-z ]{0,16}(?:中心|大學|科大|學院|基金會|協會|學會|公會|公司|集團|研究院|研究所|[^\s]部|[^\s]署|[^\s]局|市政府|縣政府)")
_MINISTRY = re.compile(r"(?:教育|國防|經濟|數位發展|內政|外交|交通|環境|農業|文化|勞動|衛生福利)部")
_VAGUE_HOST = re.compile(r"中心|科技大學|大學|科大|學院|基金會|協會|學會|公會|公司|集團|研究院|研究所|研究|市政府|縣政府|政府|高中|國中|國小|大專|"
                         r"國立|私立|公立|上市|上櫃|外商|本土|知名|大型|民間|企業|科技|技術|工業|產業|新創|創業|教育|相關|國內|國外|台灣|臺灣|國際|全國|各|[部署局處]$")
_HOST_ASK = re.compile(r"^\s*(?P<host>.+?)\s*(?P<link>相關|有關|所?(?:舉辦|主辦|辦理|承辦))?\s*的?\s*(?:所有|全部|各種|相關)?\s*的?\s*"
                       r"(?P<kind>競賽|比賽|挑戰賽|黑客松|駭客松|hackathons?|competitions?|contests?|challenges?)\s*$", re.I)


def host_request(text: str) -> tuple[tuple[str, ...], bool]:
    """「國家太空中心相關的競賽」「NASA 黑客松」是依主辦單位找。回傳 (單位的各種寫法, 是否只要黑客松)；不是就回傳空的。"""
    m = _HOST_ASK.match(text)
    if not m:
        return (), False
    host, hack = m["host"].strip(" 的"), bool(re.match(r"黑客松|駭客松|hackathon", m["kind"], re.I))
    for names in _HOST_ALIASES:
        if host.lower() in (n.lower() for n in names):
            return names, hack
    known = _HOST_WORD.fullmatch(host) or _BRAND.fullmatch(host)
    if not _BRAND.fullmatch(host) and not _MINISTRY.fullmatch(host) and len(_VAGUE_HOST.sub("", without_topics(host))) < 2:
        return (), False  # 「科技公司」「無人機協會」是泛稱，照主題找
    return ((host,), hack) if known and len(host) >= 3 else ((), False)


def mentions_host(names: tuple[str, ...], text: str) -> bool:
    low = text.lower().replace("臺", "台")
    return any(re.search(rf"(?<![a-z0-9]){re.escape(n.lower())}(?![a-z0-9])", low) if n.isascii() else n.replace("臺", "台") in low for n in names)
