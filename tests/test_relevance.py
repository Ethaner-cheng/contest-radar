"""不相關的競賽不可以混進來，相關的也不可以被誤刪。資料取自實際網頁的寫法。"""
from datetime import date

import pytest

from contest_radar.db import Database
from contest_radar.domains import classify
from contest_radar.models import Contest, RawItem
from contest_radar.pipeline import from_rules, merge_ai, opening
from tests.test_pipeline import extraction

AI_TOOL = "活動簡介 在 AI 大量生成影音的時代，歡迎運用 AI 協作完成作品。\n作品可使用生成式 AI。\n特別獎：最佳 AI 創意獎。\nAI 素養很重要。\n如何在 AI 時代保有創意。\n善用 AI 工具。"


@pytest.mark.parametrize("title", [
    "新詩圖文暨創意出題競賽", "迷因梗圖徵件大賽", "2027 全國雙語創意短片競賽", "2026 全國永續旅遊 AI 圖像創作競賽", "金魚AI短劇大獎", "AI音樂創作募集", "漫界 AI創作漫畫",
    "反詐騙AI公益創作大賽", "116年原創漫畫創作補助", "臺北市建築管理工程處 LOGO 設計徵選", "英語社會解決方案競賽", "第一屆台灣設計與插畫競賽", "全國人文社會永續行動創新應用競賽",
])
def test_creative_contest_that_allows_ai_is_not_an_ai_contest(title):
    assert classify(title, AI_TOOL, broad=True) == []


@pytest.mark.parametrize("title", ["2027 Agentic AI 創意設計競賽", "2027 AI TAIWAN 創新應用獎", "2027年 ITSA生成式AI應用網頁設計競賽", "2026 全國 AI 專題創意競賽", "AI CUP 2026 人工智慧公開挑戰賽"])
def test_real_ai_contest_stays(title):
    assert "ai" in classify(title, "", broad=True)


@pytest.mark.parametrize("title,organizer,text", [
    ("2027 ELLE RUN With Style", "ELLE Taiwan、台灣赫斯特媒體(股)公司", "賽道是伸展台，跑者是主角。"),
    ("握力鳥 全國排名賽", "上盈通訊股份有限公司", "使用握力環遊玩，比拼單場最高分。"),
    ("M Designs Collections 家具設計競賽", "M Designs Collections LLC", "徵求可製造的家具設計。"),
    ("公民提案競賽", "今日傳媒股份有限公司", "培養青年參與公共事務。"),
    ("環境教育電競大賽", "慈濟慈善事業基金會、幫你優股份有限公司", "環保防災。"),
    ("NYX Awards 2027", "International Awards Associate Inc.", "國際行銷、廣告與傳播創意競賽"),
    ("Banking & Financial Systems", "Future Business Leaders of America, Inc.", ""),
    ("Science Olympiad", "Science Olympiad, Inc.", ""),
    ("American Protégé International Piano and Strings Competition", "American Protégé, Inc.", ""),
    ("2027閱讀科學找樂子", "旺宏教育基金會", "鼓勵高中生科普閱讀與心得寫作。"),
    ("GeForce NVIDIA Reflex Campaign 競賽", "NVIDIA Corporation", "錄製遊戲畫面，於社群平台投稿。"),
    ("麵包與愛情徵文比賽", "歐立食品股份有限公司", ""),
])
def test_company_promotion_or_leisure_event_is_not_listed(title, organizer, text):
    assert classify(title, text, organizer=organizer, broad=True) == []


@pytest.mark.parametrize("title,organizer,text", [
    ("2027 SYM 三陽創新設計大賽", "三陽工業股份有限公司", "機車載具設計"),
    ("敏翔第二屆-創新應用車燈設計競賽", "敏翔股份有限公司", ""),
    ("Huawei ICT Competition 2026–2027", "Huawei", ""),
    ("Microsoft Imagine Cup", "Microsoft", ""),
    ("Conrad Challenge", "", "The Conrad Challenge, presented by Equinor, is an innovation competition for students."),
    ("厝客松不動產商業個案分析競賽", "國泰人壽保險股份有限公司", ""),
    ("2027全國大專院校槓桿保證金模擬交易競賽", "元大期貨、輔仁大學經濟學系", ""),
    ("2027 L'Oréal Brandstorm 萊雅全球商業競賽", "L'ORÉAL", ""),
    ("2026第十三屆我是接班人全國企業創新競賽 大專組", "", ""),
])
def test_company_contest_for_students_stays(title, organizer, text):
    assert classify(title, text, organizer=organizer, broad=True) == ["corporate"]


@pytest.mark.parametrize("title,text", [
    ("2027 勤美術館 EDA Platform 徵件", "以藝術介入草悟道，徵求裝置與展演提案。"),
    ("澤帕內堡壘 鄂圖曼軍事園區活化國際競圖", "Military architecture. 將軍事遺產活化為文化空間，歷史軍事要塞。"),
    ("薩薩里新司法中心國際設計競賽", "具執業資格之建築師、工程師。結構與機電工程。環境工程等領域之專家。"),
    ("布魯涅拉未來城 都市再生國際競圖", "擋土工程為基礎。邀請建築師、工程師、藝術家。"),
    ("巴拉尼夫卡永續村落再生計畫 國際設計競賽", "能生產食物與能源。減少能源消耗。再生系統：水、能源、食物。"),
    ("世界前瞻設計獎", "視覺傳達、產品設計、室內設計、時尚設計。使用者介面（例如應用程式介面、網站等）。服務（例如銀行應用程式、遠距醫療）。"),
    ("世界綠色永續設計獎", "視覺傳達、產品設計、室內設計、建築設計。以綠能為主題的公共空間。綠能永續中心。"),
    ("2027育達觀休盃-創意遊程設計暨專題製作競賽", "觀光休閒相關科系。"),
    ("2026年Chithink App台股模擬交易大賽", "模擬交易投資軟體，體驗投資。\n使用投資軟體下單。\n程式競賽"),
    ("性別平等補助金申請", "全球性別不平等數據分析專題。資訊公開申請費、數據分析費用。"),
])
def test_word_with_another_meaning_is_not_evidence(title, text):
    assert classify(title, text, broad=True) == []


def test_labels_do_not_come_from_who_hosts_it():
    text = "主辦單位：國立成功大學資訊工程學系、中華民國航空太空學會、國家儀器科技研究中心\n承辦單位：成功大學資訊工程學系、航空太空學會、儀器科技研究中心\n比賽採 ACM ICPC 規則"
    assert classify("2027 高中生程式設計邀請賽", text) == ["programming"]
    # 沒有其他線索時，主辦系所仍可說明主題
    assert "mechanical" in classify("2027 全國學生競賽", "主辦：某大學機械工程學系。地點：某大學機械工程學系館。")


def test_robot_track_is_not_a_satellite_orbit():
    assert "space" not in classify("2026 亞洲智慧型機器人大賽", "項目：輪型機器人軌道挑戰、軌道挑戰賽、飛越障礙")
    assert "space" in classify("2027 學生設計競賽", "設計衛星軌道與任務軌道")


def test_event_named_in_the_rules_is_enough():
    assert "drones" in classify("2026高雄盃機器人挑戰賽", "競賽項目：全國自駕車創客賽、無人機產業概念賽")


@pytest.mark.parametrize("title", ["【營隊】2027程式冬令營 全球最夯的麥塊程式營", "半導體AI科學營2027", "AI-HDL 2027 Webinar 2"])
def test_camp_or_webinar_is_not_a_contest(title):
    assert from_rules(RawItem("web", "https://a.tw/1", title), title, "報名截止 2027/3/1 競賽 比賽 程式 晶片 半導體") is None


def test_model_summary_is_not_evidence():
    base = Contest("青年創意競賽", "https://a.tw/1", "web", ["engineering"])
    made_up = merge_ai(base, extraction(name="青年創意競賽", summary="太空與程式設計相關的競賽", domains=["space", "programming"]), "青年創意競賽 工程 工程 報名")
    assert made_up.domains == ["engineering"]


def test_old_entries_are_checked_again_when_the_rules_change(tmp_path):
    f = tmp_path / "x.db"
    d = Database(f)
    rows = [("新詩圖文競賽", "1", ["ai"], AI_TOOL), ("2027 火箭競賽", "2", ["space", "corporate"], "火箭 衛星"), ("短片競賽", "3", ["ai"], AI_TOOL), ("自己找的展覽競賽", "4", [], "展覽")]
    for name, n, doms, text in rows:
        d.save(Contest(name, f"https://bhuntr.com/tw/competitions/{n}", "bhuntr", doms, deadline=date(2099, 1, 1), deadline_quote="x"))
        d.save_page(f"https://bhuntr.com/tw/competitions/{n}", name, text)
    d._c.execute("UPDATE contests SET starred=1 WHERE name='短片競賽'")
    d._c.execute("PRAGMA user_version=1")
    d._c.commit()
    d.close()
    d = Database(f)
    got = {r["name"]: r["domains"] for r in d.query(status="all")}
    assert "新詩圖文競賽" not in got and got["2027 火箭競賽"] == ["space"]
    assert {"短片競賽", "自己找的展覽競賽"} <= set(got)  # 收藏的、使用者指名找來的不動
    d.close()


def test_search_snippet_keeps_only_its_own_text(monkeypatch):
    """Yahoo 的版面是巢狀的：每一筆摘要後面都黏著後面所有結果的摘要，廣告選拔就這樣變成太空競賽，還抄到別人的截止日。"""
    import ddgs

    from contest_radar.sources import web
    own = ["Jul 31, 2026 · 說明會介紹 Young Lotus 台灣代表隊選拔賽", "Nov 29, 2025 · 為培育太空科技人才，舉辦台灣盃火箭競賽", "三大競賽主題 智慧科技類、無人載具與機器人 報名截止：116年3月31日", "短"]
    rows = [{"title": f"標題{i}", "href": f"https://a.tw/{i}", "body": " ".join(own[i:])} for i in range(4)]

    class Fake:
        def __init__(self, **k): pass
        def text(self, *a, **k): return [rows[2], rows[0], rows[3], rows[1]]  # 套件會重新排序

    monkeypatch.setattr(ddgs, "DDGS", Fake)
    monkeypatch.setattr(web, "_GAP", 0)
    got = {r["url"][-1]: r["text"] for r in web._ddgs("q", "zh", 10)}
    assert got["0"] == own[0] and got["1"] == own[1] and "116年3月31日" in got["2"] and "Young" not in got["2"]


def test_ic_layout_and_design_engineering_contests_stay():
    assert "semiconductor" in classify("2027 奇景盃 佈局競賽", "增進我國半導體產業之IC佈局設計競爭力。題目為IC佈局。", organizer="奇景光電股份有限公司")
    assert "semiconductor" in classify("VLSID 2027 Design Contest")
    dyson = "鼓勵工程與設計領域的年輕世代。工程學相關科系。取得工程科系學位。外部設計和工程專業人士。機械工程背景。以工程解決問題。工程原型。"
    assert classify("2026 James Dyson 設計大獎", dyson, broad=True)[0] == "engineering"
    assert classify("崇越行銷大賞", "\n".join(f"{w}領域運用AI模型{w}分析" for w in "食品 交通 醫療 零售 金融 保險 農業 航運 紡織 建材 家電 百貨 物流 出版 通訊".split()), broad=True) == ["ai"]


def test_travel_contest_with_project_work_is_not_engineering():
    text = "\n".join(f"{i}專題製作組作品規範第{i}條" for i in range(10)) + "觀光休閒"
    assert classify("2027育達觀休盃-創意遊程設計暨專題製作競賽", text, broad=True) == []


def test_old_social_posts_lose_fields_copied_from_other_posts(tmp_path):
    f = tmp_path / "x.db"
    d = Database(f)
    for n, name, doms, text in (("1", "青年創意競賽", ["space", "programming"], "Jul 31, 2026 · Young Lotus 選拔賽說明會。 Nov 29, 2025 · 為培育台灣太空科技人才"),
                                ("2", "共善創新競賽", ["space", "ai"], "特色類（無人載具與機器人） 參賽資格"), ("3", "無人機競賽", ["space", "drones"], "Oct 1, 2026 · 開始報名"), ("4", "CareerHack 競賽", ["hackathon"], "一起來")):
        d.save(Contest(name, f"https://www.youtube.com/watch?v={n}", "youtube", doms, summary=text))
    d._c.execute("PRAGMA user_version=1")
    d._c.commit()
    d.close()
    d = Database(f)
    got = {r["name"]: r for r in d.query(status="all")}
    assert "青年創意競賽" not in got and set(got["共善創新競賽"]["domains"]) == {"robotics", "autonomous"} and got["無人機競賽"]["domains"] == ["drones"]
    assert got["CareerHack 競賽"]["domains"] == ["hackathon"]  # 摘要太短看不出領域，不等於不相關
    d.close()


@pytest.mark.parametrize("url,title,text", [
    ("https://x.edu.tw/news?id=1", "國立某某高級中等學校", "「自動化機械手臂」高中冬令營\n2027年冬令營以機電整合為主題\n競賽\n比賽\n程式設計\n冬令營報名"),
    ("https://camp.org/2027/about", "IOICamp 2027", "程式解題競賽集訓營 程式設計 比賽 競賽 集訓內容 演算法 程式"),
    ("https://www.assoc.org.tw/", "台灣智慧自動化與機器人協會", "機器人\n競賽相關\n自動化工程師\n證照\n比賽\n機器人工程師"),
    ("https://biz.tw/", "台灣商業競賽列表：報名截止日、獎金與找隊友", "收錄 17 個競賽 黑客松 黑客松 比賽"),
    ("https://h.space/month/2027-01", "2027 年 1 月黑客松 — 当月赛事日程与报名截止", "黑客松 黑客松 比賽 競賽"),
])
def test_page_that_is_not_one_contest_is_not_listed(url, title, text):
    assert from_rules(RawItem("web", url, title), title, text) is None


def test_contest_with_camp_or_association_in_its_name_stays(as_of):
    as_of(2026, 12, 26)
    for url, title in (("https://a.tw/", "2027 臺科盃機器人競賽暨冬令營"), ("https://a.tw/n/1", "台灣機器人協會 2027 機器人大賽")):
        assert from_rules(RawItem("web", url, title), title, "機器人 競賽 報名 冬令營 冬令營 冬令營")


def test_contest_announced_on_the_home_page_of_a_foundation_stays(as_of):
    as_of(2026, 12, 26)
    c = from_rules(RawItem("web", "https://www.found.org/", "某某教育基金會"), "某某教育基金會", "第24屆某某盃創意獎 徵件中\nAI 應用組\n人工智慧 競賽 報名 比賽")
    assert c and "某某盃" in c.name and "ai" in c.domains
    ctf = "AIS3 EOF CTF 2027 報名時間、截止日與歷年時程"
    assert from_rules(RawItem("web", "https://s.tw/event/1", ctf), ctf, "資安 CTF 競賽 camp camp camp 資安 比賽 AIS3 Camp")


def test_inc_alone_is_not_a_company_name():
    from contest_radar.domains import is_corporate
    assert not is_corporate("Business Management", "Future Business Leaders of America, Inc.") and is_corporate("Robotics Challenge", "Acme Robotics, Inc.")


def test_mechanical_as_an_adjective_and_case_study_topics():
    assert classify("2027國際數理菁英物理挑戰盃", "洞察卻無法機械複製，機械式背誦。洞察無法機械複製。", broad=True) == []
    assert classify("2026全國創業管理個案專題競賽", "主題：AI應用、ESG綠能科技、AI行銷、綠能科技、文化創意", broad=True) == []


def test_camp_from_a_platform_is_not_a_contest_but_a_hack_camp_is():
    camp = "科林研發 x 清華大學半導體AI科學營2027"
    assert from_rules(RawItem("bhuntr", "https://bhuntr.com/tw/competitions/a", camp, structured=True), camp, "半導體 半導體製程 晶片 AI 實作 課程") is None
    assert from_rules(RawItem("mlh", "https://mlh.io/e/1", "Hack Camp 2027", structured=True, hints=("hackathon",)), "Hack Camp 2027", "")


@pytest.mark.parametrize("title,text", [
    ("2027臺阿青年交流計劃徵選", "專業領域：高科技、人工智慧、再生能源。報名截止 2027/1/2 徵選 徵選"),
    ("GitHub - someone/list_of_ml_competitions: List of Data Science Competition Platforms", "machine learning competition data science competition"),
    ("AI Competitions Directory - Latest Artificial Intelligence Contests", "machine learning contests hackathon hackathon"),
])
def test_exchange_programme_and_directories_are_not_contests(title, text):
    assert from_rules(RawItem("web", "https://a.tw/x", title), title, text) is None


def test_public_relations_award_is_not_an_ai_contest():
    assert classify("第8屆華文公關獎", "回應 AI、數據與數位科技重塑傳播。數位、數據與 AI 公關。D 數位、數據與 AI 公關獎。", broad=True) == []


@pytest.mark.parametrize("a,b", [("AIAA Design Competitions", "2027 Design Competition"), ("VEX Robotics Competition", "Robotics Competition"), ("ASHRAE Student Design Competition", "Student Design Competition")])
def test_generic_english_name_does_not_overwrite_a_named_contest(a, b):
    d = Database(":memory:")
    d.save(Contest(a, "https://a.org/1", "web", ["aerospace"], organizer="First Org"))
    d.save(Contest(b, "https://b.org/1", "web", ["energy"], organizer="Another Society"))
    got = {r["name"]: r["domains"] for r in d.query(status="all")}
    assert len(got) == 2 and got[a] == ["aerospace"]
    d.close()


def test_same_named_english_contest_is_still_joined():
    d = Database(":memory:")
    d.save(Contest("NASA Student Launch Challenge", "https://a.org/1", "web", ["space"]))
    d.save(Contest("2027 NASA Student Launch Challenge", "https://b.org/1", "web", ["space"]))
    assert len(d.query(status="all")) == 1
    d.close()


@pytest.mark.parametrize("title", ["NTU e-Newsletter", "50+ STEM Competitions for Students (2027)", "某某大學校訊電子報"])
def test_newsletter_and_numbered_list_are_not_contests(title):
    assert from_rules(RawItem("web", "https://a.tw/x", title), title, "淨零 能源 工程 競賽 比賽 淨零排放 engineering competition engineering contest") is None


def test_drawing_or_drama_about_a_field_is_not_that_field():
    for title in ("115年度節約能源創意小劇場創作競賽", "2026 生物力學四格漫畫創作競賽", "太空主題繪畫比賽", "台北101國際繪畫比賽"):
        assert classify(title, "能源 電子 力學 太空 節約能源 電子 火箭 太空", broad=True) == []
    assert "programming" in classify("育秀盃創意獎 軟體應用、工業設計、微電影競賽", "")


@pytest.mark.parametrize("norm", ["2027" * 40 + "x", "robotsdrones" * 30 + "x", "studentdesign" * 30, "ai" * 100 + "data", "123456789012345678901234567890競賽"])
def test_generic_name_check_stays_fast_on_odd_names(norm):
    import time

    from contest_radar.db import topic_only
    t = time.process_time()
    topic_only(norm)
    assert time.process_time() - t < 0.2


@pytest.mark.parametrize("title", ["首屆台灣機器人競賽開跑 總獎金千萬元決戰高雄 - 生活 - 自由時報電子報", "第一屆台灣機器人競賽｜某某電子報"])
def test_newspaper_named_dianzibao_is_not_a_newsletter_page(title):
    text = "第一屆「台灣機器人競賽」總獎金達千萬元，目前已開放報名。機器人競賽決賽於高雄舉行，機器人產業夥伴共襄盛舉。"
    got = from_rules(RawItem("web", "https://news.a.tw/1", title), title, text)
    assert got and "robotics" in got.domains


def test_weather_data_from_satellites_is_not_a_space_contest():
    text = ("ASHRAE student design competition for energy-efficient HVAC systems. Net Zero Energy Design category. Solar radiation derived from 2011-2019 "
            "satellite observations by the national laboratory, followed by 2020-2024 satellite observations by the climate service.")
    assert "space" not in classify("2027 Design Competition", text)
    assert "space" in classify("Student Satellite Design Competition", "Build a small satellite and launch it.")


def test_ai_as_opening_background_is_not_an_ai_contest():
    text = ("在人工智慧與前沿科技加速演進的當下，頂尖學術領域更看重洞察。With the rapid advance of artificial intelligence and frontier technology, insight matters. "
            "競賽運用力學、熱學、波動等核心規律進行定量分析。Core principles such as mechanics and thermodynamics. 力學題以選擇題方式進行。")
    assert "ai" not in classify("2027國際菁英物理挑戰盃", text)
    assert "ai" in classify("智慧應用競賽", "因應人工智慧浪潮，參賽者須訓練人工智慧模型，並以機器學習方法解題，繳交AI模型。")


def test_generic_english_name_shows_who_runs_it():
    d = Database(":memory:")
    d.save(Contest("2027 Design Competition", "https://a.org/1", "web", ["energy"], organizer="ASHRAE"))
    d.save(Contest("ASME Student Design Competition", "https://b.org/1", "web", ["mechanical"], organizer="ASME"))
    d.save(Contest("Robotics Competition", "https://c.org/1", "web", ["robotics"]))
    assert {r["name"] for r in d.query(status="all")} == {"ASHRAE 2027 Design Competition", "ASME Student Design Competition", "Robotics Competition"}
    d.close()


@pytest.mark.parametrize("text, want", [
    # 網頁最上面是選單，說明在後面
    ("Skip to content\nSearch for:\nZorvex Drone Race\nThe army is seeking innovative, field-ready drones from students.\nDESCRIPTION", "The army is seeking innovative, field-ready drones"),
    ("跳到主要內容\n:::\n甲乙大學 電機工程學系\n首頁\n2099甲乙盃競賽總獎金28萬元\n2099-09-17\n為推動無人機技術之應用，本校辦理甲乙盃競賽，歡迎踴躍報名。", "為推動無人機技術之應用"),
    # 第一行就是說明的照舊
    ("Teams design, build and launch a rocket.\nMenu\nHome", "Teams design, build and launch a rocket."),
    # 找不到完整的句子時，至少不要留下選單
    ("Loading...\nSkip to page content\nSkip to page content", ""),
    ("網站導覽\n|\nEnglish\n登入\n甲乙盃機器人競賽\n報名截止 2099/3/1", "甲乙盃機器人競賽 報名截止 2099/3/1"),
    # 句子中間有連結時會被切成好幾行，要從句子的開頭算
    ("Zorvex\nHome\nThe Zorvex Rocket Event\n(\nZRE\n®\n), launched in 2014, is one of the largest student events.", "The Zorvex Rocket Event ( ZRE ® ), launched in 2014"),
    ("甲乙盃機器人挑戰賽\n日期：2099年9月19日\n其他：主辦單位保有最終修改、變更、活動解釋及取消本活動之權利，恕不另行通知。", "甲乙盃機器人挑戰賽 日期：2099年9月19日"),
    ("甲乙盃作業通知\n&nbsp;&nbsp;&nbsp;\n一、為提升學生英文能力，&nbsp;舉辦英文論文發表競賽，歡迎報名。", "一、為提升學生英文能力， 舉辦英文論文發表競賽"),
    # 頁尾的版權與隱私聲明不是說明
    ("甲乙盃機器人競賽\n報名截止 2099/3/1\nCopyright © 2099 Zorvex Society, all rights reserved.", "甲乙盃機器人競賽 報名截止 2099/3/1"),
])
def test_the_summary_starts_with_the_description(text, want):
    got = opening(text)
    assert got.startswith(want) and bool(got) == bool(want)


@pytest.mark.parametrize("title, want", [
    # 「哪一年的競賽｜網站名稱」：前半段是每個網站都有的字，後半段才是名稱
    ("2026 - 2027 Competitions — Zorvex Settlement Design Competitions ®", "Zorvex Settlement Design Competitions 2027"),
    ("Upcoming Challenges | Zorvex Rover Challenge", "Zorvex Rover Challenge"),
    ("2027 Competition - Zorvex Robotics Challenge", "Zorvex Robotics Challenge 2027"),
    # 後半段不是競賽名稱，或前半段本身就是名稱，照原來的
    ("Zorvex Rover Challenge | Upcoming Challenges", "Zorvex Rover Challenge"),
    ("Zorvex Design Competition 2027 - Zorvex Society Awards", "Zorvex Design Competition 2027"),
])
def test_generic_words_before_the_name(title, want):
    text = ("The robotics competition invites university students to build autonomous robots. Teams design a robot and compete in the final. "
            "Robotics engineers judge every robot. Registration deadline: March 5, 2027. First prize: $5,000.")
    c = from_rules(RawItem("web", "https://zorvex.org/competitions-2027", title), title, text)
    assert c and c.name.startswith(want), c and c.name
