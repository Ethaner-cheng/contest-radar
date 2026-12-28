"""頁面上有得獎名單，不代表這一場辦完了：可能是上一屆的、只是其中一季的，或頁面說還在收件。"""
import pytest

from tests.test_layouts import state, wrong  # noqa: F401

BOT = "甲乙盃機器人競賽"
ZOR = "Zorvex Robotics Challenge"
AIM = "以自主移動機器人設計為主題。\n"
BUILD = "The challenge invites university students to design and build an autonomous robot.\n"
SUMMER, WINTER = (2026, 8, 10), (2026, 12, 28)
OPEN, GONE = "可報名", ("已截止", "不收")


def finished(state, pages):
    """應該算辦完了，卻還列成可報名的。"""
    return [(args[1][-70:], got) for args in pages if not (got := state(*args)).startswith(GONE)]


def test_list_of_the_school_year_before(state):
    """「115學年度某某競賽」的頁面放著「114學年度得獎名單」：那是上一屆的。"""
    pages = [(f"115學年度{BOT}", f"115學年度{BOT}\n{AIM}{x}\n{year}得獎名單\n2026/6/5", day) for x in ("報名日期將於開學後公布", "報名表下載", "本競賽每年舉辦\n報名表下載")
             for year in ("114學年度", "114學年", "2025學年度") for day in ((2026, 10, 10), WINTER)]
    pages += [(f"2026 {BOT}", f"2026 {BOT}\n{AIM}報名表下載\n2025得獎名單\n2026/1/20", WINTER), (f"{ZOR} 2026", f"{ZOR} 2026\n{BUILD}2025 Winners Announcement\nJanuary 20, 2026", WINTER)]
    assert not wrong(state, pages, OPEN)
    same = [(f"114學年度{BOT}", f"114學年度{BOT}\n{AIM}114學年度得獎名單\n2026/6/5", (2026, 10, 10)), (f"2026 {BOT}", f"2026 {BOT}\n{AIM}2026得獎名單\n2026/5/20", WINTER),
            (f"2026 {BOT}", f"2026 {BOT}\n{AIM}114學年度得獎名單\n2026/5/20", WINTER)]
    assert not finished(state, same)


def test_entries_opened_after_the_year_of_the_list(state):
    """去年的「2025得獎名單」，今年已經公告新一屆或開始報名，只是沒寫截止日。"""
    pages = [(t, f"{t}\n{AIM}{x}", WINTER) for t in (BOT, f"第11屆{BOT}", f"2026 {BOT}") for x in ("2026/10/15 開始報名\n報名網址：https://forms.example/1\n2025得獎名單", "報名表下載\n2025得獎名單\n2026/9/20 公告競賽辦法",
                                                                                                "2025得獎名單\n2026/9/20 簡章公告", "2025年得獎名單公告\n2026/10/1 競賽說明會", "2026/10/15 開始報名\n第10屆得獎名單")]
    pages += [(t, f"{t}\n{BUILD}Registration opened October 15, 2026\nCongratulations to our 2025 winners!", WINTER) for t in (ZOR, f"{ZOR} 2026")]
    assert not wrong(state, pages, OPEN)
    done = [(BOT, f"{BOT}\n{AIM}2026/3/1 開始報名\n2026得獎名單\n決賽 2026/6/20", WINTER), (BOT, f"{BOT}\n{AIM}2025得獎名單\n頒獎典禮 2026/3/20", WINTER), (BOT, f"{BOT}\n{AIM}2026得獎名單\n網站維護公告 2026/9/1", WINTER)]
    assert not finished(state, done)


@pytest.mark.parametrize("said", [
    "徵件至額滿", "常年收件", "長期徵件", "隨到隨收", "不設截止日", "無截止日期", "每月評選一次，隨時可投件", "目前仍可報名", "報名人數額滿即停止收件", "歡迎大專校院學生組隊報名", "報名日期另行公告", "報名時間將另行通知", "尚有名額",
    "投件中", "作品募集中", "現在就報名", "快來報名", "每季收件一次", "高中組仍可報名", "還可以報名", "報名尚未截止", "高中組尚在收件",
    "不限期收件", "報名從速", "先到先得，報滿為止", "招募參賽隊伍中", "本屆競賽正在籌備中", "熱烈徵求作品", "作品上傳系統開放中", "新年度競賽辦法已公告", "報名至寒假結束前", "採隨時受理方式", "點此報名", "前往報名", "報名延長"])
def test_still_taking_entries_beside_the_last_list(state, said):
    assert state(BOT, f"{BOT}\n{AIM}{said}\n2026年得獎名單公告\n2026/5/20", WINTER) == OPEN


@pytest.mark.parametrize("said", [
    "Submit your project anytime.", "Submissions are accepted throughout the year.", "No submission deadline", "Registration dates to be announced", "Register to compete", "We are currently accepting new teams",
    "The challenge is always open.", "There is no closing date.", "Status: Open", "Registration opening soon", "Registration will open in spring", "The next season starts soon", "Register a team", "Submissions are still being accepted.",
    "The challenge is ongoing", "A new challenge starts every month", "Registration begins in January"])
def test_still_taking_entries_in_english(state, said):
    assert state(ZOR, f"{ZOR}\n{BUILD}{said}\nNews\nCongratulations to our 2026 winners!\nFinals photos, May 20, 2026", WINTER) == OPEN


@pytest.mark.parametrize("said", ["下屆比賽預計春季舉行", "下一屆競賽將於明年春天公告", "明年再見！", "Next year's competition will be announced soon", "Details on the next contest will be shared this coming spring.", "See you next year!"])
def test_next_edition_is_not_open_yet(state, said):
    """這一屆辦完了，頁面只提到下一屆：列在「可等下一屆」，不是還能報名，也不能整場拿掉。"""
    if said.isascii():
        pages = [(ZOR, f"{ZOR}\n{BUILD}{said}\nNews\nCongratulations to our 2026 winners!\nFinals photos, May 20, 2026", WINTER), (ZOR, f"{ZOR}\n{BUILD}The competition was held on October 20, 2026 in Trondheim.\n{said}", WINTER)]
    else:
        pages = [(BOT, f"{BOT}\n{AIM}{said}\n2026年得獎名單公告\n2026/5/20", WINTER)]
    assert not wrong(state, pages, "已截止")


def test_not_closed_yet_is_not_a_deadline(state):
    """「2026/5/20 大專組得獎名單公告／高中組尚未截止」：5/20 是公布名單的日子。"""
    said = ("高中組尚未截止", "報名尚未截止", "高中組收件尚未截止", "高中組還沒截止")
    assert not wrong(state, [(BOT, f"{BOT}\n{AIM}{x}", WINTER) for s in said for x in (f"大專組得獎名單公告\n2026/5/20\n{s}", f"2026/5/20 大專組得獎名單公告\n{s}", f"{s}\n2026/5/20 大專組得獎名單公告")], OPEN)


def test_words_left_on_a_finished_page(state):
    """辦完的頁面留著的選單、簡章條文、寫明過去哪一天的句子，不能當成還在收件。"""
    zh = ("報名方式\n報名系統\n報名資格", "報名後不得更換隊員。", "2026/3/1 開始報名", "報名截止後恕不受理補件。", "報名時間：2026年3月1日至4月15日", "未完成報名者不得參賽。", "受理中心電話：02-1234-5678")
    en = ("Registration opened March 1, 2026", "Winners were selected from projects submitted throughout the year.", "We are not currently accepting applications.", "Teams could not change members after registration.", "Registration closed April 15, 2026")
    pages = [(BOT, f"{BOT}\n{AIM}{x}\n2026年得獎名單公告\n2026/5/20", WINTER) for x in zh] + [(ZOR, f"{ZOR}\n{BUILD}{x}\nNews\nCongratulations to our 2026 winners!\nFinals photos, May 20, 2026", WINTER) for x in en]
    assert not finished(state, pages)
    # 按鈕、小標題與報名規定，辦完了通常也不會拿掉
    left = ("Submit your project!", "Submit a Project", "Submit an entry", "Join now", "Create a team", "Enter the competition", "Register for the competition", "Call for entries", "First come, first served", "Limited spots available")
    assert not finished(state, [(ZOR, f"{ZOR}\n{BUILD}{x}\nNews\nCongratulations to our 2026 winners!\nFinals photos, May 20, 2026", WINTER) for x in left])
    status = "CONTEST STATUS\nSubmissions closed.\nTIMELINE\nLaunch\nDec 29, 2025 at 6:12 PM IST\nFinal Submissions\nJun 30, 2026 at 6:00 PM IST\nWinners Announcement\nAug 13, 2026 at 6:00 PM IST"
    shut = "The period to submit projects for the challenge has closed."
    assert not finished(state, [(f"{ZOR} 2026", f"{ZOR} 2026\n{BUILD}Submissions\nWinners\nSign Up / Log In\n{x}\n{y}", WINTER) for x, y in (("Submit your project!", status), ("Submit a Project", status), ("Submit a Project", shut))])


@pytest.mark.parametrize("which", ["2026春季", "2026 秋季賽", "第3週", "第12回", "第5場", "本週", "LOGO徵選", "北區", "南區", "Q2", "資格賽", "熱身賽", "校內賽", "早鳥抽獎", "海報徵選", "最佳人氣獎"])
def test_list_of_only_a_part(state, which):
    """一季、一週、一區或附屬活動的得獎名單，不是整場辦完了。"""
    assert state(BOT, f"{BOT}\n{AIM}報名網址：https://forms.example/a1\n最新消息\n{which}得獎名單公布\n2026/5/20", SUMMER) == OPEN


def test_next_season_announced_under_the_list(state):
    head = f"{BOT}，每年舉辦。\n【甲乙盃 2026】得獎名單－機器手臂控制競賽\n恭喜得獎的參賽者！\n頒獎典禮 2026/6/20\n"
    pages = [("AI " + BOT, head + x, (2026, 8, 25)) for x in ("甲乙盃 2026 秋季賽競賽主題搶先公開！\n競賽相關資訊與報名時程將陸續公布，敬請持續關注官網。", "秋季賽即將開始", "下半場競賽即將展開", "秋季賽報名資訊將於官網公布")]
    assert not wrong(state, pages, OPEN)
    whole = [(BOT, f"{BOT}\n{AIM}{x}\n2026/5/20", SUMMER) for x in ("2026年得獎名單公告", "大專組得獎名單公告\n高中組得獎名單公告", "【甲乙盃 2026】得獎名單")]
    assert not finished(state, whole)


def test_season_that_is_already_over(state):
    """12 月底看到「2026 秋季賽競賽主題搶先公開」：秋天過完了，不是快開始了。"""
    page = f"{BOT}，每年舉辦。\n【甲乙盃 2026】得獎名單－機器手臂控制競賽\n恭喜得獎的參賽者！\n頒獎典禮 2026/6/20\n{{}}"
    soon = ("甲乙盃 {} 秋季賽競賽主題搶先公開！\n本次秋季賽將推出兩項競賽主題：棋力預測、瑕疵檢測。\n競賽相關資訊與報名時程將陸續公布，敬請持續關注官網。", "{} 秋季賽即將開始", "{}年春季賽報名資訊將於官網公布")
    assert not finished(state, [("AI " + BOT, page.format(x.format(2026)), WINTER) for x in soon])
    assert not wrong(state, [("AI " + BOT, page.format(x.format(2027)), WINTER) for x in soon], OPEN)


def test_topic_revealed_is_not_the_result(state):
    pages = [(f"{BOT} 第11屆{x}揭曉", f"發布日期：2026/9/20\n{BOT}第11屆{x}揭曉\n今年以自主移動機器人設計為題。\n報名網址：https://forms.example/1", WINTER) for x in ("主題", "賽題", "題目", "評審", "獎金", "命題")]
    assert not wrong(state, pages, OPEN)
    assert not finished(state, [(f"{BOT} 第11屆{x}揭曉", f"發布日期：2026/9/20\n{BOT}第11屆{x}揭曉\n恭喜得獎團隊。", WINTER) for x in ("", "得獎名單", "得主")])


def test_another_track_is_open_beside_a_closed_button(state):
    head = f"{ZOR}\nUniversity students design and build an autonomous robot. This annual robotics competition runs in 2026-2027.\n"
    pages = [(ZOR, f"{head}High school division: Submit Now (Closed)\n{x}", WINTER) for x in ("Submissions for the university track are still being accepted.", "The university track remains open.", "University track: open", "Late registration is available.", "University track open until spring", "On-site registration available")]
    assert not wrong(state, pages, OPEN)
    assert not finished(state, [(ZOR, f"{head}{x}Submit Now (Closed)\nRules\nContact", WINTER) for x in ("", "The competition is open to all university students.\n", "Open track\n")])
