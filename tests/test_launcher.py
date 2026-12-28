"""Windows 的啟動檔：出錯時要用中文說明下一步，視窗也不能一閃就關。"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="只有 Windows 用得到")
BAT = Path(__file__).parent.parent / "啟動.bat"


def run(folder: Path, *path: Path) -> str:
    system = Path(os.environ["SystemRoot"]) / "System32"
    env = {k: v for k, v in os.environ.items() if k.upper() != "PATH"} | {"PATH": os.pathsep.join(map(str, [*path, system]))}
    shutil.copy(BAT, folder)
    r = subprocess.run(["cmd", "/c", str(folder / BAT.name)], cwd=folder.parent, env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=30)
    return (r.stdout + r.stderr).decode("utf-8", "replace")


def test_opened_inside_the_zip(tmp_path):
    """在 ZIP 裡直接點兩下時，Windows 只會解出這一個檔案。"""
    said = run(tmp_path)
    assert "解壓縮" in said and "No module" not in said


def test_uv_is_not_installed(tmp_path):
    folder = tmp_path / "我的 資料夾"
    shutil.copytree(BAT.parent / "contest_radar", folder / "contest_radar", ignore=shutil.ignore_patterns("__pycache__"))
    said = run(folder)
    assert "還沒有安裝 uv" in said and "https://docs.astral.sh/uv/" in said


def test_starts_the_program(tmp_path):
    folder, tools = tmp_path / "我的 資料夾", tmp_path / "tools"
    shutil.copytree(BAT.parent / "contest_radar", folder / "contest_radar", ignore=shutil.ignore_patterns("__pycache__"))
    tools.mkdir()
    (tools / "uv.cmd").write_text("@echo uv got: %*\n", encoding="ascii")
    assert "uv got: run python -m contest_radar" in run(folder, tools)
