@echo off
setlocal
cd /d "%~dp0"
title YouTube Heatmap Clipper
set "PY=venv\Scripts\python.exe"
if exist "%PY%" goto deps
py -3.11 -V >nul 2>&1
if not errorlevel 1 (
    py -3.11 -m venv venv
    goto deps
)
py -V:Astral/CPython3.11 -V >nul 2>&1
if not errorlevel 1 (
    py -V:Astral/CPython3.11 -m venv venv
    goto deps
)
python -m venv venv
:deps
if not exist "%PY%" goto fail
"%PY%" -c "import sys; sys.exit(sys.version_info < (3, 10))"
if errorlevel 1 (
    echo Install Python 3.11 and recreate venv.
    goto fail
)
if defined YHC_UPDATE goto update
"%PY%" -c "from importlib.metadata import version; assert (4,10) <= tuple(map(int,version('opencv-python-headless').split('.')[:2])) < (5,0)" >nul 2>&1
if errorlevel 1 goto update
"%PY%" -c "import flask, PIL.ImageFont, yt_dlp.version, yt_dlp_ejs; from importlib.metadata import version; assert tuple(map(int,yt_dlp.version.__version__.split('.')[:3])) >= (2026,12,12) and tuple(map(int,version('flask').split('.')[:3])) >= (3,1,3)" >nul 2>&1
if not errorlevel 1 goto optional
:update
"%PY%" -m pip install -U -r requirements.txt
if errorlevel 1 goto fail
:optional
if defined YHC_SKIP_WHISPER goto check
"%PY%" -c "import faster_whisper" >nul 2>&1
if not errorlevel 1 if not defined YHC_UPDATE goto check
"%PY%" -m pip install -U -r requirements-subtitles.txt
if errorlevel 1 echo Whisper unavailable. You can still export without subtitles.
:check
"%PY%" run.py --check
if errorlevel 1 goto fail
if defined YHC_CHECK_ONLY exit /b 0
echo http://127.0.0.1:5000
"%PY%" webapp.py
if errorlevel 1 goto fail
exit /b 0
:fail
if not defined YHC_CHECK_ONLY pause
exit /b 1
