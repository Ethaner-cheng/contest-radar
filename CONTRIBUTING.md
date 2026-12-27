# 一起改進競賽雷達

歡迎回報漏掉的競賽、修正錯誤，或新增領域與來源。不會寫程式也能幫忙：回報「找不到的競賽」並附上網址，就很有用。

## 回報問題

在工具裡按「使用回饋」，或到這個專案的 Issues 頁面新增。Issue 是公開的，請不要貼金鑰、電話或信箱。

安全漏洞請不要在公開的 Issue 寫出細節。專案頁面的 Security 分頁有「Report a vulnerability」按鈕時，請用它私下回報；沒有這個按鈕時，請開一個只寫「想私下回報安全問題」的 Issue，等維護者告訴你怎麼聯絡。

## 改程式

1. 安裝 [uv](https://docs.astral.sh/uv/)，在專案資料夾執行 `uv sync`。
2. 執行 `uv run pytest`，確認修改前測試都通過。
3. 修改程式，並補一個「改之前會失敗」的測試。
4. 再執行一次 `uv run pytest`，通過後送出 Pull Request，說明改了什麼、為什麼。

測試不會連線到外部網站，也不需要金鑰。測試內容寫死年份時（例如「2027 某某競賽」），請在開頭加 `as_of(2026, 12, 26)` 固定日期，否則過幾個月就會失敗；用法見 `tests/conftest.py`。

## 常見的修改

| 想做的事 | 要改的地方 |
|---|---|
| 新增領域或關鍵字 | `contest_radar/domains.py` 的 `DOMAINS`。畫面、分類與搜尋詞會一起更新 |
| 新增來源 | 在 `contest_radar/sources/` 寫一個回傳 `RawItem` 的函式，再加到 `sources/__init__.py` 的 `SOURCES` |
| 新增學會或系所的公告頁 | 在 `contest_radar/sources/societies.py` 的 `SEEDS` 加一行，寫法見下方 |
| 截止日判讀錯誤 | `contest_radar/dates.py`，並把出錯的原文放進測試 |
| 同一場競賽重複出現，或不同場被併在一起 | `contest_radar/db.py` 的 `norm_name`、`same_event` 與 `distinct` |
| 每年都辦卻沒有標出來 | `contest_radar/series.py` |
| 列表頁被當成一場競賽，或上面的競賽沒讀到 | `contest_radar/lists.py` |
| 社群平台找回來的多半不是競賽 | `contest_radar/sources/web.py` 的 `_social_queries`。先用 `site:` 在搜尋引擎試幾種問法，照該平台貼文常見的寫法問 |

### 加上自己科系的公告頁

```python
Seed("https://www.me.ntu.edu.tw/", "臺灣大學機械系", ("mechanical", "engineering")),
```

依序是網址、這是誰的網頁、上面多半是哪些領域（代號見 `domains.py`）。加好後選其中一個領域搜尋，來源只勾「學會與機構」，就看得到讀到了什麼。

- 放「會列出很多場競賽」的公告頁，不要放單一競賽的官網。
- 網站的 robots.txt 不允許，或有防機器人保護的，讀不到也不要繞過。
- 第四個欄位 `org` 只有在整個網站都是該單位自己辦的競賽時才填。它會補在「Design Challenge」這種名稱前面，並把這些競賽算進第一個領域。轉知校外競賽的系所網頁不要填。

## 請遵守的原則

- **不寫死單一競賽的名稱。** 找不到某場競賽時，請修正搜尋詞、分類或日期規則，讓同類的競賽都找得到。
- **日期寧可留空，也不要猜。** 顯示的截止日一定要能對回原文。
- **尊重來源網站。** 遵守 robots.txt、控制連線頻率、不登入、不繞過驗證。
- **外部網頁的文字一律視為不可信。** 畫面只用 `textContent` 顯示，不要用 `innerHTML`。
