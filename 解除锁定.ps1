# 解除当前目录及子目录里所有文件的“来自 Internet”标记。
# 右键“使用 PowerShell 运行”，或在 PowerShell 中执行：
#   powershell -ExecutionPolicy Bypass -File .\解除锁定.ps1
$root = $PSScriptRoot
Get-ChildItem -LiteralPath $root -Recurse -File -ErrorAction SilentlyContinue |
    Unblock-File -ErrorAction SilentlyContinue
Write-Host "已解除锁定：$root" -ForegroundColor Green
Write-Host "现在可以双击 run.bat 或 DeepSeekPet\DeepSeekPet.exe 启动。"
Read-Host "按回车关闭"
