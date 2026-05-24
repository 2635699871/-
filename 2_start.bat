@echo off
chcp 65001 >nul
cd /d "%~dp0"

if not exist "venv\Scripts\activate.bat" (
    echo 虚拟环境不存在，请先运行 "1_install.bat"
    pause
    exit /b 1
)

call venv\Scripts\activate.bat

echo 启动知源助手...
echo 关闭窗口即可停止服务
echo.
python desktop_app.py
