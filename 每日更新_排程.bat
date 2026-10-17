@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
echo. >> logs\daily.log
echo ===== %date% %time% ===== >> logs\daily.log
python src\daily.py >> logs\daily.log 2>&1
