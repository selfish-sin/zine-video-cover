@echo off
chcp 65001 >nul
title 智排版 - 本地服务
cd /d "%~dp0"

echo ============================================
echo   智排版 一键启动
echo ============================================
echo.

where python >nul 2>nul
if errorlevel 1 (
    echo [错误] 未找到 python，请先安装 Python 3 并加入 PATH。
    echo 下载: https://www.python.org/downloads/
    pause
    exit /b 1
)

python server.py --open
if errorlevel 1 (
    echo.
    echo [错误] 服务异常退出，请检查上方错误信息。
    pause
)
