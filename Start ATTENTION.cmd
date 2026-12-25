@echo off
cd /d "%~dp0"
py -3 -B server.py --open --data "Private studio"
if errorlevel 1 pause
