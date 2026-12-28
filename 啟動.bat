@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist "contest_radar\__main__.py" (echo 找不到程式檔案。請先把下載的 ZIP 全部解壓縮，再打開解壓縮後的資料夾，點兩下裡面的「啟動.bat」。 & pause & exit /b 1)
where uv >nul 2>nul || (echo 還沒有安裝 uv。請照 README「開始使用」的第 1 步安裝，再重新開啟這個檔案。 & echo uv is required: https://docs.astral.sh/uv/ & pause & exit /b 1)
uv run python -m contest_radar
pause
