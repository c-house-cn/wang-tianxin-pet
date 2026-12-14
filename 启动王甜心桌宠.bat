@echo off
chcp 65001 >nul
cd /d "%~dp0"

REM 1) 若已存在免Python独立编译包 dist\WangTianxinPet\WangTianxinPet.exe，直接秒开
if exist "%~dp0dist\WangTianxinPet\WangTianxinPet.exe" (
    start "" /D "%~dp0dist\WangTianxinPet" "%~dp0dist\WangTianxinPet\WangTianxinPet.exe"
    exit /b 0
)

REM 2) 若本机已安装 Python 且具备 cv2/numpy/PIL，直接无黑框秒开源码版
where python >nul 2>&1
if %ERRORLEVEL% EQU 0 (
    python -c "import cv2, numpy, PIL" >nul 2>&1
    if %ERRORLEVEL% EQU 0 (
        start "" /D "%~dp0" pythonw -B "%~dp0wang_tianxin_widget_v3.py"
        exit /b 0
    )
)

REM 3) 若无 Python 环境（或缺少依赖），自动下载 GitHub Release v1.0.0 免安装独立运行包并启动
echo 正在首次拉取王甜心桌宠 Windows 免安装运行包，请稍候...
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$ErrorActionPreference='Stop'; " ^
  "$zip = Join-Path $env:TEMP 'WangTianxinPet-win64-v1.0.0.zip'; " ^
  "$url = 'https://github.com/c-house-cn/wang-tianxin-pet/releases/download/v1.0.0/WangTianxinPet-win64-v1.0.0.zip'; " ^
  "Invoke-WebRequest -Uri $url -OutFile $zip; " ^
  "New-Item -ItemType Directory -Force -Path '%~dp0dist' | Out-Null; " ^
  "Expand-Archive -Path $zip -DestinationPath '%~dp0dist' -Force; " ^
  "Get-ChildItem -Path '%~dp0dist' -Recurse -File | Unblock-File -ErrorAction SilentlyContinue"

if exist "%~dp0dist\WangTianxinPet\WangTianxinPet.exe" (
    start "" /D "%~dp0dist\WangTianxinPet" "%~dp0dist\WangTianxinPet\WangTianxinPet.exe"
    exit /b 0
)

REM 4) 兜底：若本机有 Python，自动 pip 安装轻量依赖并启动
where python >nul 2>&1
if %ERRORLEVEL% EQU 0 (
    python -m pip install -r "%~dp0requirements.txt" -i https://pypi.tuna.tsinghua.edu.cn/simple
    start "" /D "%~dp0" pythonw -B "%~dp0wang_tianxin_widget_v3.py"
)
exit /b 0
