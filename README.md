# 競賽雷達

用一句話描述想找的競賽，工具會同時搜尋競賽平台、一般網頁與社群貼文，整理成去重、已分類、按截止日排序的清單。

涵蓋領域：太空、航太、程式、AI 與資料、資安、機械、機電、機器人、自主載具、無人機、國防軍事科技、電機、電子、半導體、能源、工程、力學、材料、論文競賽、黑客松、企業競賽。

「企業競賽」看的是主辦者：主辦單位或競賽名稱是公司才算，只有贊助、執行，或由學校社團主辦的不算。

資料來源共 16 個：一般網頁、學會與機構、獎金獵人、Devpost、Luma、MLH、CTFtime、DrivenData、ContestWatchers、BeeCompete、Facebook、Instagram、Threads、X、YouTube、Bluesky。

「學會與機構」不靠搜尋引擎，直接看 ASME、NASA、IEEE、中國機械工程學會、中國材料科學學會與各校材料、機械、電機系等 38 個公告頁，再順著連結讀每一場競賽。材料、力學這類不常出現在搜尋結果的競賽，多半從這裡找到。想加自己科系的公告頁，只要加一行，做法見 [CONTRIBUTING.md](CONTRIBUTING.md)。

國內與國外競賽都會搜尋，每個領域都有中英文搜尋詞；要縮小範圍時，搜尋前可在畫面選「台灣」或「國際」，搜尋後也可以用清單上方的「地區」篩選。

## 開始使用

**1. 安裝 [uv](https://docs.astral.sh/uv/getting-started/installation/)。** 它會自動準備 Python 與需要的套件，不用另外安裝 Python。

Windows（在 PowerShell 執行，裝完請重新開一個視窗）：

```powershell
winget install --id=astral-sh.uv -e
```

macOS：

```sh
brew install uv
```

Linux 請照 uv 官網的說明安裝。

**2. 下載這個專案。** 到 [專案頁面](https://github.com/Ethaner-cheng/contest-radar) 按上方的「Code」→「Download ZIP」再解壓縮，或執行：

```sh
git clone https://github.com/Ethaner-cheng/contest-radar.git
```

**3. 啟動。** Windows 雙擊 `啟動.bat`；其他系統在專案資料夾執行：

```sh
uv run python -m contest_radar
```

瀏覽器會開啟 http://127.0.0.1:8765 。第一次會先安裝套件。按 Ctrl+C 結束。如果連接埠被其他程式占用，改執行 `uv run python -m contest_radar serve --port 8766`。

**更新到新版。** 先關掉程式，用 git 下載的執行 `git pull`；下載 ZIP 的重新下載，再把舊資料夾裡的 `data` 與 `.env` 複製過去。判斷規則有改時，更新後第一次開啟會重新整理清單，競賽多時約需一分鐘，整理完才會開啟瀏覽器。

### 搜尋與查看

1. 輸入需求，例如「大學生可以參加的衛星或火箭競賽」，或直接點選領域。
2. 按「搜尋競賽」。平台資料先出現，AI 整理完的內容會陸續補上。使用本機 AI 時第一次約 3 到 7 分鐘，領域越多越久；網頁與 AI 結果會快取，重複搜尋較快。
3. 點開競賽查看主辦、資格、獎金、截止日原文與全部來源連結。可以收藏、隱藏、把截止日加入行事曆，或匯出 CSV。
   已經知道競賽名稱時，直接輸入名稱（例如「旺宏金矽獎」），工具只會找那一場，並列出它的所有狀態，包含已截止的；「杯」和「盃」都可以。
   看不出是不是競賽名稱的字（例如「RunSpace」「上銀智慧機器手競賽」），工具會先搜尋一次確認，再決定照名稱找還是照主題找。
   也可以直接找某個單位的競賽，例如「國家太空中心相關的競賽」「NASA 黑客松」。
4. 有「歷年舉辦」或「可能例行舉辦」標籤的競賽，通常會再辦。已截止的可在「狀態」選「已截止，可等下一屆」查看；其他過期競賽在截止 60 天後自動清除，收藏的會保留。

也可以在終端機搜尋：

```powershell
uv run python -m contest_radar search "火箭或衛星競賽" -r tw
```

```powershell
uv run python -m contest_radar doctor
```

`doctor` 會列出目前使用的 AI 與搜尋方式。

### 每日自動更新

勾選左側的「每日自動更新」並選好時間，工具每天會自動搜尋一次全部領域，完成後顯示新發現幾場。預設是關閉的。

- **程式要開著才會更新。** 時間到了卻沒開，下次開啟時會自動補上。兩次更新至少隔 12 小時。第一次開啟這個功能時會馬上更新一次。
- 更新時可以照常使用。你按「搜尋競賽」時，更新會先暫停，10 分鐘後再接著做。
- 沒有網路時每隔 30 分鐘再試，最多 3 次。
- 每次除了搜尋全部領域，還會輪流替 3 個領域查得更仔細，更新 7 次輪完一遍。
- 使用 Claude 會產生費用，所以要另外勾選「更新時使用 Claude」才會用到；使用本機的 Ollama 不用另外設定。

想在程式沒開時也更新，可以請作業系統每天執行這個指令，兩種方式選一種就好：

```sh
uv run python -m contest_radar update
```

Windows 在專案資料夾開 PowerShell，執行下面兩行，就會加到「工作排程器」。電腦要開機並登入；錯過時間會在之後補做。

```powershell
$do = New-ScheduledTaskAction -Execute (Get-Command uv).Source -Argument "run python -m contest_radar update" -WorkingDirectory (Get-Location).Path
Register-ScheduledTask -TaskName "競賽雷達每日更新" -Action $do -Trigger (New-ScheduledTaskTrigger -Daily -At 8:00) -Settings (New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries)
```

不想要時執行 `Unregister-ScheduledTask -TaskName "競賽雷達每日更新"`。macOS 與 Linux 可用 `crontab -e` 加上 `0 8 * * * cd 專案資料夾 && uv run python -m contest_radar update`，其中 `uv` 可能要寫完整路徑。

## AI 與金鑰（都是選填）

不設定任何金鑰也能使用。要設定時，把 `.env.example` 複製成 `.env` 再填入，然後重新啟動。`.env` 已排除在版本控制之外。

| 設定 | 作用 |
|---|---|
| `ANTHROPIC_API_KEY` | 改用 Claude 整理內容，品質較好，依用量計費 |
| `TAVILY_API_KEY` | 改用官方搜尋 API，比免金鑰搜尋穩定 |
| `YOUTUBE_API_KEY` | 改用 YouTube 官方 API |

沒有 Claude 金鑰時會用本機的 [Ollama](https://ollama.com/)；兩者都沒有就只用規則整理。

使用 Claude 前請留意：

- 預設模型是 `claude-opus-5-6`，每次搜尋最多整理 30 筆，粗估 1 美元上下，整理過的頁面不會重複計費；每日更新也勾選 Claude 的話，每天都會多一次。實際費用以 Claude Console 為準，可用 `AI_LIMIT` 調低筆數，或用 `ANTHROPIC_MODEL` 換模型。
- 這個模型要求保留資料 30 天；需要零保留的組織請改用 `claude-opus-5-5`。
- 送出的內容是你的需求文字與公開網頁文字。

## 使用回饋

按左側的「使用回饋」，或在競賽旁邊按「回報有誤」。

1. 回饋先存在你的電腦，不會自動傳給任何人。
2. 按「到 GitHub 送出」會開啟已填好內容的 GitHub 頁面，看過再按送出。需要 GitHub 帳號，內容會公開。
3. 沒有帳號時按「複製內容」，直接傳給開發者。

「附上版本與搜尋條件」包含版本、作業系統、AI 引擎、搜尋文字與搜尋時的提醒，不含帳號名稱、檔案路徑或金鑰。送出前可以看到完整內容，也可以取消勾選。

## 隱私

- 工具沒有帳號、沒有追蹤，也不會把使用紀錄傳給開發者。
- 你的搜尋文字會送到搜尋引擎與 Bluesky、Devpost 等來源。設定 Tavily、YouTube 或 Claude 金鑰後，也會送到該服務。
- 使用 Ollama 時，AI 整理在你的電腦上完成。

## 使用前要知道的限制

- **報名前一定要看官方頁面。** 「整理方式」寫「截止日已由程式對照原文」，只代表日期確實出現在該網頁，不代表主辦單位之後沒有改期。
- 各組或各梯次（早鳥、一般）截止日不同時，清單顯示最近、還沒過的那一個，並在名稱下方全部列出。
- 詳細資料標「日期待確認」時請到官網核對：可能是三個以上來源裡只有一個寫了那個截止日，也可能是有來源說日期尚未公布（這時清單不會把那個日期當成截止日）。各來源寫的截止日不同時，會標「日期不一致」。
- 沒有標示不代表一定正確：來源只有一兩個，或各組截止日不同時，工具不會檢查是不是只有一個來源這樣寫。
- 找不到明確截止日時會顯示「截止日未確認」。原文沒寫年份時，工具只在有把握時才推算（例如依公告的發布日期），沒把握就只附上原文。
- 新公布的競賽要再搜尋一次才會出現，可以自己按「搜尋競賽」，或開啟每日自動更新。每日更新涵蓋的領域多、每個領域查得較淺，特別在意某個領域時，單獨搜尋它會找到更多。
- 沒有任何工具能找齊所有競賽。資訊只放在 PDF、圖片或校內公告的競賽最容易漏掉，知道名稱時請直接用名稱搜尋，並歡迎用「使用回饋」回報。
- 例行舉辦的標籤依原文線索，或找到另一屆的紀錄來判斷，點開詳細資料可看依據。工具不會預測下一屆的日期，也不保證會再辦。
- Facebook、Instagram、Threads、X 只涵蓋搜尋引擎收錄的公開貼文，拿到的是標題與摘要，不完整也不即時。其中 X 和 Threads 被收錄的競賽貼文特別少（2026-12-26 的清單裡 X 有 7 場、Threads 只有 1 場），不要只勾這兩個來源。
- Luma 沒有公開搜尋 API，只找得到搜尋引擎已收錄的活動。
- 免金鑰搜尋用的是非官方套件，常對部分搜尋詞回空白。工具會換寫法重試，仍沒結果時會在畫面上提醒；這時可稍後再搜尋一次。需要穩定時請設定 Tavily。
- 國外競賽可能限制國籍或在學身分，國防類尤其常見，請先確認參賽資格。
- 小型本機模型的摘要偶爾不準，領域分類也可能誤判。
- 伺服器只綁在本機，沒有登入功能，不要直接公開到網路上。

## 資料放在哪裡

所有搜尋結果、收藏、回饋與快取都在 `data/contests.db`。刪除這個檔案就會清空全部紀錄。`data/` 與 `.env` 已排除在版本控制之外，不會跟著程式碼上傳。

## 開發

```powershell
uv run pytest
```

想一起改進，請看 [CONTRIBUTING.md](CONTRIBUTING.md)。設計理由、來源實測與程式結構在 [docs/規劃.md](docs/規劃.md)。

另外複製一份（fork）自己維護時，請把 `contest_radar/config.py` 的 `REPO` 改成你的專案，回饋才會送到你那裡。

## 授權

[MIT](LICENSE)。各競賽資料的權利屬於原網站，工具只顯示連結、日期與簡短摘要。
