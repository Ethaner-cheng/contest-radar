import re

import pytest

from contest_radar.domains import DOMAINS, classify, default_queries, looks_like_contest, wants_corporate


@pytest.mark.parametrize("title,key", [
    ("2027台灣盃火箭競賽", "space"), ("AIAA Aircraft Design Competition", "aerospace"),
    ("全國大專程式設計競賽", "programming"), ("全國機械設計競賽", "mechanical"),
    ("TDK盃機器人競賽", "robotics"), ("機電整合競賽", "mechatronics"), ("RoboCup Asia-Pacific", "robotics"),
    ("自駕車競賽", "autonomous"), ("RoboBoat autonomous surface competition", "autonomous"), ("總統盃無人機競賽", "drones"),
    ("SUAS drone competition", "drones"), ("國防科技創新競賽", "defense"), ("NATO Innovation Challenge", "defense"), ("電力電子競賽", "electrical"),
    ("IC設計 半導體競賽", "semiconductor"), ("嵌入式系統競賽", "electronics"), ("旺宏金矽獎", "semiconductor"),
    ("RISC-V chip design contest", "semiconductor"), ("綠能創新競賽", "energy"), ("Solar Decathlon", "energy"), ("Student Energy Challenge", "energy"), ("土木工程競賽", "engineering"),
    ("全國力學競賽", "mechanics"), ("材料科學競賽", "materials"),
    ("學生論文競賽", "paper"), ("梅竹黑客松", "hackathon"), ("金盾獎資安競賽", "security"),
])
def test_classify(title, key):
    assert key in classify(title)


@pytest.mark.parametrize("title", ["攝影比賽 請寄電子郵件", "美食節 工程款", "Creative Photo Awards 2027", "Spacious living photo contest"])
def test_unrelated(title):
    assert classify(title) == []


def test_contest_vs_news():
    assert looks_like_contest("2027 台灣盃火箭競賽 開始報名")
    assert looks_like_contest("HackMIT 2027 Hackathon")
    assert not looks_like_contest("賀！本校學生榮獲機械競賽第一名")
    assert not looks_like_contest("系所簡介")


def test_queries_cover_every_domain():
    qs = default_queries([d.key for d in DOMAINS], 2027)
    assert len(qs) == 2 * len(DOMAINS) + sum(len(d.extra) for d in DOMAINS) and all("2027" in q for _, q in qs)


def test_rules_text_is_not_domain_evidence():
    rule = "本比賽不接受任何由自動化程式、演算法、圖像生成系統完成的作品。"
    body = f"{rule}\n請使用手繪工具或數位繪圖軟體。\n作品格式 JPG/PNG/AI。\n{rule}\n作品格式 JPG/PNG/AI。"
    assert classify("2026 聖誕節藝術比賽", body) == []


def test_e_certificate_is_not_electronics():
    assert classify("國際奧數邀請賽", "頒發電子獎狀。提供電子證書。電子報通知。電子參賽證下載") == []
    assert classify("創意競賽", "歡迎電子工程系學生。電子設計作品") == ["electronics"]


@pytest.mark.parametrize("title", ["美中軍備競賽升溫", "核武競賽再起", "The new arms race in space"])
def test_arms_race_is_not_a_contest(title):
    assert not looks_like_contest(title, "軍備競賽 國防 軍備競賽 arms race")


def test_near_misses_of_new_domains():
    assert classify("Drone Photo Awards 2027") == []
    assert "robotics" not in classify("聊天機器人設計競賽")
    assert "defense" not in classify("2027八牙盃 國防醫學院")
    assert "autonomous" in classify("34th Intelligent Ground Vehicle Competition")
    assert "defense" in classify("TDTH 臺灣國防科技黑客松")
    assert "defense" in classify("European Defence Hackathons 2027")


@pytest.mark.parametrize("title,organizer,text", [
    ("NVIDIA Developer Challenge", "", ""), ("旺宏金矽獎", "旺宏教育基金會", ""), ("AI Hackathon", "Twilio", ""),
    ("創新設計競賽", "", "主辦單位\n彰化縣體育會、台灣柏釧企業股份有限公司\n協辦／執行\n彰化縣政府"),
    ("Robot Challenge", "", "Hosted by Acme Robotics, Inc. in Austin"),
])
def test_corporate_contests(title, organizer, text):
    assert "corporate" in classify(title, text, organizer=organizer)


@pytest.mark.parametrize("title,organizer,text", [
    ("設計競賽", "", "主辦單位：南投縣政府原住民族行政處 執行單位：嘉晉數位有限公司"),
    ("機器人競賽", "", "主辦單位｜教育部、國立臺灣大學\n贊助單位｜達明機器人股份有限公司"),
    ("Kiro Build", "AWS Student Builder Group", ""), ("HackX", "University of Delaware", ""),
    ("ELLE 公益路跑", "台灣華特迪士尼股份有限公司", ""), ("企業管理個案競賽", "", ""),
    ("程式競賽", "", "主辦單位保有修改權利。參賽者不得為本公司員工"),
])
def test_not_corporate(title, organizer, text):
    assert "corporate" not in classify(title, text, organizer=organizer)


def test_corporate_request_in_plain_words():
    assert wants_corporate("企業所開設、創辦的競賽") and not wants_corporate("無人機競賽")


def test_styled_letters_and_timing_chips():
    assert "corporate" in classify("2027 𝙏𝙎𝙈𝘾 𝙄𝙏 𝘾𝙖𝙧𝙚𝙚𝙧𝙃𝙖𝙘𝙠")
    assert classify("國家地理路跑-RUN FOR EARTH", "晶片計時。晶片保證金。歸還晶片。有晶片。無晶片。") == []
    assert "corporate" not in classify("企業資源規劃學會 E化創意競賽")


def test_green_slogans_are_not_energy():
    assert "energy" not in classify("木家具設計競賽", "呼應淨零。節能減碳。淨零排放。")
    assert "energy" in classify("Net Zero Tech 國際競賽")
    assert "energy" in classify("創意實作競賽", "主題為再生能源。作品須結合太陽能")


def test_paper_award_searches_name_a_technical_field():
    # 只寫「論文獎 基金會」找來的多半是管理、教育、人文類的論文獎
    asks = [q for _, q in default_queries(["paper"], 2027) if "論文獎" in q]
    assert asks and [q for q in asks if not re.search(r"工程|機械|電機|材料|理工", q)] == []


@pytest.mark.parametrize("key", ["paper", "materials", "mechanics"])
def test_thin_fields_are_searched_deeper_in_both_languages(key):
    # 這三個領域的競賽少、常只公告在學會網站，要多幾種問法；只選一個領域時才會用到
    plain, alone = default_queries([d.key for d in DOMAINS], 2027), default_queries([key], 2027)
    deeper = [lang for lang, q in alone if (lang, q) not in plain]
    assert deeper.count("en") >= 3 and deeper.count("zh") >= 4


def test_event_programming_and_officers_employers_are_not_the_topic():
    """學會頁面的「議程安排（programming）」不是寫程式；幹部的服務單位也不代表主題。"""
    text = ("The council represents ceramics and materials science students.\nTo coordinate student-focused ceramic programming at technical meetings.\n"
            "Conference Programming and Contests\nOrganize official conference programs.\nPromote ceramic materials science.\n"
            "Chair\nPat Doe, Air Force Research Laboratory and Example University\nVice Chair\nSam Roe, Air Force Research Laboratory\nConference Programming Committee Chair\nKim Poe, Example School of Mines")
    got = classify("Example Ceramic Society Creativity Contest", text)
    assert "materials" in got and not {"programming", "defense"} & set(got)


def test_real_programming_and_defense_contests_keep_their_topic():
    assert "programming" in classify("Example Collegiate Contest", "A student programming contest.\nTeams solve programming problems in five hours.")
    assert "defense" in classify("Example Research Laboratory Challenge", "The Air Force Research Laboratory invites teams.\nSolutions for the Air Force and Army.\nMilitary users will judge.")
    assert "defense" in classify("Example Open Challenge", "Run by the Air Force Research Laboratory.\nContact the Air Force Research Laboratory office.")  # 沒有別的線索時，主辦單位就是線索


MATERIALS = """Complimentary Software
MathCorp provides complimentary software and self-paced online training for this competition.
Competition Resources
Deep Learning for 3D Object Detection
Machine Learning Tutorials and Examples
Managing Code in the Software Library
General Programming
Embedded Electronics Coder
Aerospace Blockset
Satellite Communications Toolbox"""
PLUG = "Participate in Zorvex and elevate your technical skills with complimentary software and expert training resources from MathCorp."


@pytest.mark.parametrize("intro,domains", [
    ("Teams participating will design the first Emergency Response Flyer, a high-tech aircraft that will help response teams reach people faster than ever before.", ["aerospace"]),
    ("The event is the leading embedded systems competition, designed to discover the nation's top university talents through a project-based challenge.", ["electronics"]),
    ("The competition challenges students to perform cutting-edge research in the field of synthetic biology. Using MATLAB and Simulink products helps your team model complex biological systems.", []),
])
def test_teaching_materials_from_a_sponsor_are_not_the_topic(intro, domains):
    """軟體公司替各種競賽開的介紹頁：介紹之後全是自家教材的標題，主題只看介紹；介紹很短，提到一次就算。"""
    assert classify("Zorvex", f"{PLUG}\nCompetitions We Support\nZorvex\n{intro}\n{MATERIALS}") == domains


def test_a_menu_named_resources_does_not_hide_the_page():
    """選單裡的「General Resources」在內文前面，後面才是競賽說明。"""
    text = "Home\nAbout\nGeneral Resources\nNews\nStudents design, build and fly a rocket. The rocket carries a satellite payload. Rocket launch in June."
    assert "space" in classify("Zorvex", text)


def test_aerial_robots_are_drones():
    assert "drones" in classify("Zorvex Aerial Robotics Competition")
    assert "drones" in classify("Zorvex Aerial Robot Challenge")


def test_a_short_introduction_needs_less_proof_than_a_long_page():
    """標題的「IEEE」算電機；介紹只有兩三句，提到兩次機器人就該算機器人。"""
    intro = "Competitions at the conferences cover a wide range of expertise, offering opportunities for most robotics students. Learn more about the Robotic Grasping Competition here."
    assert "robotics" in classify("Competitions in IEEE ZRS Conferences", f"{PLUG}\n{intro}\n{MATERIALS}")
