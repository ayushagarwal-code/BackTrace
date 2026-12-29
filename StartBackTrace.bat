@echo off
title BackTrace - Reverse Screenshot Source Finder
cd /d "%~dp0"
if exist "BackTrace-windows.exe" (
  start "" "BackTrace-windows.exe"
) else (
  python -m backtrace web --demo --open
)
