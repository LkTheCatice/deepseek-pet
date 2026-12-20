@echo off
chcp 65001 >nul
cd /d "%~dp0"

rem 从网络下载的 zip 解压后会带“来自 Internet”标记，先清掉再启动。
powershell -NoProfile -ExecutionPolicy Bypass -Command "Get-ChildItem -LiteralPath '%~dp0' -Recurse -File -ErrorAction SilentlyContinue | Unblock-File -ErrorAction SilentlyContinue" >nul 2>nul

if exist "DeepSeekPet.exe" (
  start "" "DeepSeekPet.exe"
  exit /b 0
)
if exist "DeepSeekPet\DeepSeekPet.exe" (
  start "" "DeepSeekPet\DeepSeekPet.exe"
  exit /b 0
)
if exist "dist\DeepSeekPet.exe" (
  start "" "dist\DeepSeekPet.exe"
  exit /b 0
)

where pythonw.exe >nul 2>nul
if errorlevel 1 (
  echo.
  echo 没有找到可用的 Python。
  echo 请直接双击 dist\DeepSeekPet\DeepSeekPet.exe，或安装 Python 3.10+ 后运行：
  echo   pip install -r requirements.txt
  echo   pythonw app.py
  echo.
  pause
  exit /b 1
)

python.exe -c "import PIL" >nul 2>nul
if errorlevel 1 (
  echo.
  echo 缺少 Pillow。请先运行：
  echo   python -m pip install -r requirements.txt
  echo.
  pause
  exit /b 1
)

start "" pythonw.exe app.py
