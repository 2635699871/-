@echo off
chcp 65001 >nul
cd /d "%~dp0"
call venv\Scripts\activate.bat
echo 正在扫描 docs 目录并建立索引...
python chunk_and_store.py
pause
