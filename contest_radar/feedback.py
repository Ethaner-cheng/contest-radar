"""使用回饋：先存在這台電腦，由使用者自己決定要不要貼到 GitHub 或複製給開發者。"""
from __future__ import annotations

import platform
import re
from pathlib import Path
from urllib.parse import quote

from . import __version__
from .config import REPO, ROOT, Settings

KINDS = {"missing": "找不到某場競賽", "wrong": "競賽資料有誤", "bug": "工具出錯或卡住", "idea": "功能建議", "other": "使用心得"}
REASONS = ("截止日不對", "其實已經結束", "不是競賽", "和另一筆重複", "領域分錯", "連結打不開", "其他")
MAX_URL = 4000   # 再長的話，還沒登入 GitHub 的人會遺失內容，甚至看到錯誤頁（2026-12-26 實測）
_REPO = re.compile(r"[\w.-]+/[\w.-]+")


def repo(cfg: Settings, root: Path = ROOT) -> str:
    """回饋要送到哪個 GitHub 專案（owner/name）：設定值優先，其次是程式內的 REPO，最後看這份程式從哪裡 clone 來。"""
    if name := cfg.feedback_repo or REPO:
        return name if _REPO.fullmatch(name) else ""
    try:
        text = (root / ".git" / "config").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    m = re.search(r'\[remote "origin"\][^\[]*?\burl\s*=\s*\S*github\.com[:/]([\w.-]+/[\w.-]+?)(?:\.git)?/?\s*(?:\n|$)', text)
    return m[1] if m else ""


def _code(s: str) -> str:
    """競賽名稱來自外部網頁，放進程式碼格式，才不會變成標記人名或圖片。"""
    return f"`{re.sub(r'[`\s]+', ' ', s).strip()[:300]}`"


def compose(row: dict, extra: dict | None = None) -> str:
    """回饋的完整文字；使用者看到的、複製的、貼到 GitHub 的都是這一份。"""
    out = [f"類型：{KINDS[row['kind']]}"]
    if row["reason"]:
        out.append(f"哪裡有誤：{row['reason']}")
    if row["name"]:
        out += [f"競賽：{_code(row['name'])}", f"網址：{_code(row['url'])}", f"工具顯示的截止日：{row['deadline'] or '未確認'}"]
    if row["text"]:
        out += ["", row["text"]]
    if extra:
        out += ["", "---", *(f"{k}：{_code(v)}" for k, v in extra.items() if v)]
    return "\n".join(out)


def environment(engine: str, search: str, run: dict | None = None) -> dict[str, str]:
    """協助找問題的資訊。不含使用者名稱、路徑或金鑰。"""
    return {"版本": __version__, "系統": f"{platform.system()} {platform.release()}，Python {platform.python_version()}", "AI": engine,
            "搜尋條件": search, "搜尋詞": "、".join((run or {}).get("queries", [])[:6]), "搜尋時的提醒": "；".join((run or {}).get("warnings", [])[:3])}


def issue_url(name: str, row: dict, body: str) -> str:
    if not name:
        return ""
    title = f"[{KINDS[row['kind']]}] {row['name'] or re.sub(r'\s+', ' ', row['text'])}"[:80]
    base = f"https://github.com/{name}/issues/new?title={quote(title)}&body="
    note = "\n\n（內容過長已截短，請貼上完整文字）"
    if len(base) + len(quote(body)) > MAX_URL:
        while body and len(base) + len(quote(body + note)) > MAX_URL:
            body = body[:-20]
        body += note
    return base + quote(body)
