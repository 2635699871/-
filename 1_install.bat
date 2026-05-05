@echo off
chcp 65001 >nul
echo =====================================
echo   RAG 知识库问答系统 - 一键安装
echo =====================================
echo.

:: Check Python
python --version >nul 2>&1
if errorlevel 1 (
    echo [错误] 未检测到 Python，请先安装 Python 3.10+
    echo 下载地址: https://www.python.org/downloads/
    pause
    exit /b 1
)
echo [1/4] Python 已就绪
python --version

:: Check Ollama
curl -s http://localhost:11434/api/tags >nul 2>&1
if errorlevel 1 (
    echo.
    echo [警告] Ollama 未运行！
    echo 请先: 1.下载安装 https://ollama.com/download/windows
    echo        2.终端运行 ollama pull qwen2.5:7b
    echo.
    choice /c yn /m "已装好Ollama？(y=继续 n=退出)"
    if errorlevel 2 exit /b 1
)
echo [2/4] Ollama 已就绪

:: Venv
if not exist "venv" (
    echo [3/4] 创建虚拟环境并安装依赖...
    python -m venv venv
    call venv\Scripts\activate.bat
    pip install -r requirements.txt -q
) else (
    echo [3/4] 虚拟环境已存在
)

:: Index
echo [4/4] 扫描 docs 建立索引...
call venv\Scripts\activate.bat
python chunk_and_store.py

echo.
echo =====================================
echo   安装完成！
echo   当前使用: Ollama + qwen2.5:7b
echo   完全免费，不消耗 API 费用
echo =====================================
echo.
echo 启动方式：双击 "2_start.bat"
pause
