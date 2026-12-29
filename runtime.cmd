@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
set "PYTHONHOME="
set "PYTHONPATH="
set "PYTHONUTF8=1"
set "PYTHONNOUSERSITE=1"
if exist ".lab\rc1-runtime\python.exe" if exist ".lab\rc1-runtime\pythonw.exe" (
    set "TCL_LIBRARY="
    set "TK_LIBRARY="
    if /i "%~1"=="check" goto check_bundled
    if /i "%~1"=="repair" goto check_bundled
    start "" ".lab\rc1-runtime\pythonw.exe" -E -s -B -X utf8 start.pyw
    exit /b 0
)
if /i "%~1"=="check" (
    ".venv\Scripts\python.exe" -E -s -B -X utf8 -m tools.selfcheck
    if errorlevel 1 exit /b 1
    exit /b 0
)
set "BASE="
if exist ".venv\pyvenv.cfg" for /f "tokens=1,2,*" %%A in (.venv\pyvenv.cfg) do if /I "%%A"=="home" set "BASE=%%C"
if not exist "%BASE%\python.exe" set "BASE="
if not defined BASE for /f "delims=" %%P in ('py -3.11 -c "import sys; print(sys.base_prefix)" 2^>nul') do set "BASE=%%P"
if not defined BASE for /f "delims=" %%P in ('py -3.10 -c "import sys; print(sys.base_prefix)" 2^>nul') do set "BASE=%%P"
if not defined BASE for /f "delims=" %%P in ('where python.exe 2^>nul ^| findstr /v /i WindowsApps') do if not defined BASE set "BASE=%%~dpP"
if not defined BASE set "BASE=%USERPROFILE%\anaconda3"
if not exist "%BASE%\python.exe" goto missing
"%BASE%\python.exe" -c "import sys;sys.exit(0 if sys.maxsize>2**32 and sys.version_info[:2] in ((3,10),(3,11)) else 1)"
if errorlevel 1 goto missing
set "PATH=%BASE%;%BASE%\Library\bin;%BASE%\DLLs;%PATH%"
if exist "%BASE%\Library\lib\tcl8.6" set "TCL_LIBRARY=%BASE%\Library\lib\tcl8.6"
if exist "%BASE%\Library\lib\tk8.6" set "TK_LIBRARY=%BASE%\Library\lib\tk8.6"
if /i "%~1"=="repair" goto install
if exist ".venv\Scripts\pythonw.exe" goto launch
:install
echo 正在准备独立运行环境。此步骤需要联网，不会下载语音模型。
"%BASE%\python.exe" -m venv .venv
if errorlevel 1 goto failed
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check --retries 1 --only-binary=:all: -r requirements.txt
if not errorlevel 1 goto launch
echo 正在改用清华大学 PyPI 镜像……
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check --only-binary=:all: -i https://pypi.tuna.tsinghua.edu.cn/simple -r requirements.txt
if errorlevel 1 goto failed
:launch
".venv\Scripts\python.exe" -E -s -B -X utf8 -c "import tkinter, requests, yt_dlp, yt_dlp_ejs" 2>nul
if errorlevel 1 goto failed
start "" ".venv\Scripts\pythonw.exe" -E -s -B -X utf8 start.pyw
exit /b 0
:check_bundled
".lab\rc1-runtime\python.exe" -E -s -B -X utf8 -m tools.selfcheck
if /i "%~1"=="check" exit /b %errorlevel%
if errorlevel 1 (
    echo 自带运行环境自检失败，请恢复完整的 .lab\rc1-runtime 目录。
    pause
    exit /b 1
)
start "" ".lab\rc1-runtime\pythonw.exe" -E -s -B -X utf8 start.pyw
exit /b 0
:missing
echo 请安装 64 位 Python 3.11 或 3.10，勾选 Tcl/Tk 和添加到 PATH。
pause
exit /b 1
:failed
echo 依赖缺失或安装失败，请检查网络和磁盘空间后双击“修复依赖”。
pause
exit /b 1
