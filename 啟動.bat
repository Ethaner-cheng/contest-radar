@echo off
cd /d "%~dp0"
where uv >nul 2>nul || (echo uv is required: https://docs.astral.sh/uv/ & pause & exit /b 1)
uv run python -m contest_radar
pause
