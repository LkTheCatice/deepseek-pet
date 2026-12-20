@echo off
chcp 936 >nul
setlocal
set "LOG=%~dp0downgrade_log.txt"
break > "%LOG%"
set "INSTALL=E:\dsharness"
set "PKG=D:\Documents\deepseek-harness\default-workspace\deepseek-pet\backups\rc3-backup\deepseek-harness-0.2.1-rc.2-win-x64.exe"

echo ============================================
echo  DeepSeek Harness 降级  rc.3  ->  rc.2
echo  用户数据 C:\Users\acer\.dsh 不动
echo ============================================
echo.
echo 日志: "%LOG%"
echo.

if not exist "%PKG%" (
  echo [FAIL] 找不到安装包
  echo %PKG%
  goto :end
)

echo [1/4] 结束 Harness 进程...
taskkill /F /IM "DeepSeek Harness.exe" >nul 2>&1
ping -n 5 127.0.0.1 >nul

echo [2/4] 卸载当前版本...
set "UN=%INSTALL%\Uninstall DeepSeek Harness.exe"
if exist "%UN%" (
  "%UN%" /currentuser /S
  ping -n 9 127.0.0.1 >nul
  echo   卸载程序已返回
) else (
  echo   未找到卸载程序，直接清理
)

echo [3/4] 清理安装目录...
if exist "%INSTALL%" (
  rmdir /S /Q "%INSTALL%" >nul 2>&1
  ping -n 4 127.0.0.1 >nul
)
if exist "%INSTALL%" (
  echo   [WARN] 目录仍存在，可能被占用
) else (
  echo   已清理
)

echo [4/4] 安装 rc.2 ...
start /wait "" "%PKG%" /S
ping -n 11 127.0.0.1 >nul

echo.
echo ---- 结果 ----
if exist "%INSTALL%\resources\app\package.json" (
  findstr /C:"version" "%INSTALL%\resources\app\package.json"
) else (
  echo   [WARN] 未检测到安装目录
)
echo.
echo 用户数据仍在: C:\Users\acer\.dsh

:end
echo.
echo 按任意键关闭...
pause >nul
