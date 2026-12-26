"""設定：全部可用環境變數或專案根目錄的 .env 覆寫。"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

_SOURCE = Path(__file__).resolve().parent.parent
# 從下載的原始碼執行時，資料放在同一個資料夾；裝成套件時放在使用者目錄，更新套件才不會弄丟。
ROOT = _SOURCE if (_SOURCE / "pyproject.toml").exists() else Path.home() / ".contest-radar"
load_dotenv(ROOT / ".env")

# 收回饋的 GitHub 專案，格式 "帳號/專案"。另外複製一份自己維護時，請改成你的專案；留空就看這份程式從哪裡 clone 來。
REPO = "Ethaner-cheng/contest-radar"


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, "").strip() or default


def _int(name: str, default: int) -> int:
    try:
        return max(0, int(_env(name, str(default))))
    except ValueError:
        return default


@dataclass
class Settings:
    db_path: Path = field(default_factory=lambda: Path(_env("CONTEST_DB", str(ROOT / "data" / "contests.db"))))
    ai_provider: str = field(default_factory=lambda: _env("AI_PROVIDER", "auto").lower())
    anthropic_model: str = field(default_factory=lambda: _env("ANTHROPIC_MODEL", "claude-opus-5-6"))
    ollama_url: str = field(default_factory=lambda: _env("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/"))
    ollama_model: str = field(default_factory=lambda: _env("OLLAMA_MODEL"))
    tavily_key: str = field(default_factory=lambda: _env("TAVILY_API_KEY"), repr=False)
    youtube_key: str = field(default_factory=lambda: _env("YOUTUBE_API_KEY"), repr=False)
    ai_limit: int = field(default_factory=lambda: _int("AI_LIMIT", 30))
    feedback_repo: str = field(default_factory=lambda: _env("FEEDBACK_REPO"))
    page_limit: int = field(default_factory=lambda: _int("PAGE_LIMIT", 60))
