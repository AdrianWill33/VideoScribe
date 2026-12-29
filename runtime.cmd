@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
set "PYTHONHOME="
set "PYTHONPATH="
set "TCL_LIBRARY="
set "TK_LIBRARY="
set "PY=.venv\Scripts\python.exe"
set "VERIFY=import sys;sys.exit(0 if sys.maxsize>2**32 and sys.version_info[:2]==(3,14) else 1)"
if /i "%~1"=="check" goto check
if exist "%PY%" goto existing
py -3.14 -I -c "%VERIFY%" 2>nul
if errorlevel 1 goto onpath
py -3.14 -I -m venv .venv
if errorlevel 1 goto failed
goto install
:onpath
python -I -c "%VERIFY%"
if errorlevel 1 goto missing
python -I -m venv .venv
if errorlevel 1 goto failed
goto install
:existing
"%PY%" -I -c "%VERIFY%"
if errorlevel 1 goto missing
if /i "%~1"=="repair" goto install
"%PY%" -E -s -B -X utf8 -c "import tkinter, requests, yt_dlp, yt_dlp_ejs" 2>nul
if not errorlevel 1 goto launch
:install
echo 正在从 PyPI 安装 Python 3.14 依赖到 .venv，不会下载语音模型。
"%PY%" -I -m ensurepip
if errorlevel 1 goto failed
"%PY%" -I -m pip install --disable-pip-version-check --only-binary=:all: --index-url https://pypi.org/simple -r requirements-win314.lock
if errorlevel 1 goto failed
"%PY%" -E -s -B -X utf8 -m tools.selfcheck
if errorlevel 1 goto failed
:launch
start "" ".venv\Scripts\pythonw.exe" -E -s -B -X utf8 start.pyw
exit /b 0
:check
"%PY%" -I -c "%VERIFY%"
if errorlevel 1 exit /b 1
"%PY%" -E -s -B -X utf8 -m tools.selfcheck
exit /b %errorlevel%
:missing
echo 请安装带 Tcl/Tk 的 64 位 Python 3.14。若 .venv 是旧环境，请先将它改名保留。
pause
exit /b 1
:failed
echo 环境准备失败，请检查网络和磁盘空间后双击“修复依赖”。
pause
exit /b 1
