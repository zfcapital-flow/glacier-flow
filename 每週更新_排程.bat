@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
echo. >> logs\weekly.log
echo ===== %date% %time% ===== >> logs\weekly.log
python src\weekly.py >> logs\weekly.log 2>&1
