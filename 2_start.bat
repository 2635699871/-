@echo off
chcp 65001 >nul
cd /d "%~dp0"

if not exist "venv\Scripts\activate.bat" (
    echo 虚拟环境不存在，请先运行 "1_install.bat"
    pause
    exit /b 1
)

call venv\Scripts\activate.bat

echo RAG 问答系统启动中...
echo 浏览器将自动打开 http://localhost:8000
echo 关闭此窗口即可停止服务
echo.
start http://localhost:8000
python rag_api.py
pause
