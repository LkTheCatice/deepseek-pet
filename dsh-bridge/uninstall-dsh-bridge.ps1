[CmdletBinding()]
param(
  [string]$DshHome = $(if ($env:DSH_HOME) { $env:DSH_HOME } else { Join-Path $env:USERPROFILE ".dsh" }),
  [string]$Profile = "desktop",
  [switch]$Force
)

$ErrorActionPreference = "Stop"
$profileDir = Join-Path $DshHome "profiles\$Profile"
$patchFile = Join-Path $profileDir "cordis.patch.yml"
$dest = Join-Path $profileDir "node_modules\dsh-pet-bridge"

$running = Get-Process -ErrorAction SilentlyContinue | Where-Object {
  $_.ProcessName -match "DeepSeek" -and $_.MainWindowTitle -notmatch "小蓝鱼"
}
if ($running -and -not $Force) {
  throw "检测到 DeepSeek Harness 正在运行。请先完全退出 DSH，再运行卸载；或加 -Force。"
}

if (Test-Path $patchFile) {
  $backup = "$patchFile.pet-bridge-remove-backup-$(Get-Date -Format yyyyMMddHHmmss)"
  Copy-Item $patchFile $backup -Force
  $patch = Get-Content $patchFile -Raw -Encoding UTF8
  # 新格式：注释 + insert 块
  $new = [regex]::Replace($patch, "(?ms)^# DeepSeek 小蓝鱼桌宠桥接[^\r\n]*\r?\n- insert:\s*\r?\n(?:[ \t]+.*\r?\n)*?(?=^- |\z)", "")
  # 旧格式：注释 + 顶层 id 覆盖项
  $new = [regex]::Replace($new, "(?ms)^# DeepSeek 小蓝鱼桌宠桥接[^\r\n]*\r?\n- id:\s*pet-bridge\b.*?(?=^- |\z)", "")
  # 无注释的旧顶层 id
  $new = [regex]::Replace($new, "(?ms)^- id:\s*pet-bridge\b.*?(?=^- |\z)", "")
  if ($new -match "(?m)^\s+- id:\s*pet-bridge\b") {
    Write-Warning "cordis.patch.yml 中仍有未识别的 pet-bridge 条目，请手动检查。"
  }
  $value = $new.TrimEnd() + "`n"
  $utf8 = New-Object System.Text.UTF8Encoding($false)
  [IO.File]::WriteAllText($patchFile, $value, $utf8)
  Write-Host "已从 cordis.patch.yml 移除 pet-bridge。备份: $backup"
}

if (Test-Path $dest) {
  Remove-Item $dest -Recurse -Force
  Write-Host "已删除桥接文件: $dest"
}
$runtime = Join-Path $DshHome "pet-bridge"
if (Test-Path $runtime) {
  Remove-Item $runtime -Recurse -Force
  Write-Host "已删除桥接运行时目录: $runtime"
}
Write-Host "卸载完成。重新启动 DSH 后生效。"
