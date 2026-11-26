@echo off
setlocal
cd /d "%~dp0"
title YouTube Desktop Subtitles
py -3.11 desktop_subtitle_overlay.py
if errorlevel 1 pause
