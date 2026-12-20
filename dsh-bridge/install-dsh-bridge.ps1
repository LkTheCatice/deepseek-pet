[CmdletBinding()]
param(
  [string]$DshHome = $(if ($env:DSH_HOME) { $env:DSH_HOME } else { Join-Path $env:USERPROFILE ".dsh" }),
  [string]$Profile = "desktop",
  [switch]$Force
)

$ErrorActionPreference = "Stop"
$src = $PSScriptRoot
$profileDir = Join-Path $DshHome "profiles\$Profile"
$patchFile = Join-Path $profileDir "cordis.patch.yml"
$dest = Join-Path $profileDir "node_modules\dsh-pet-bridge"

if (-not (Test-Path $profileDir)) {
  throw "找不到 DSH profile：$profileDir。请确认 DSH 已安装并启动过一次。"
}

$running = Get-Process -ErrorAction SilentlyContinue | Where-Object {
  $_.ProcessName -match "DeepSeek" -and $_.MainWindowTitle -notmatch "小蓝鱼"
}
if ($running -and -not $Force) {
  throw "检测到 DeepSeek Harness 正在运行。请先完全退出 DSH，再运行安装器；或加 -Force 强制写入（不推荐）。"
}

Write-Host "DSH profile: $profileDir"
Write-Host "安装桥接到: $dest"

New-Item -ItemType Directory -Force $dest | Out-Null
New-Item -ItemType Directory -Force (Split-Path $dest -Parent) | Out-Null
Copy-Item (Join-Path $src "index.js") $dest -Force
Copy-Item (Join-Path $src "package.json") $dest -Force
Copy-Item (Join-Path $src "README.md") $dest -Force -ErrorAction SilentlyContinue

$marker = Join-Path $DshHome "pet-bridge\installed.json"
New-Item -ItemType Directory -Force (Split-Path $marker -Parent) | Out-Null
@{
  installedAt = (Get-Date).ToString("o")
  profile = $Profile
  source = $dest
} | ConvertTo-Json | Set-Content $marker -Encoding UTF8

if (Test-Path $patchFile) {
  $patch = Get-Content $patchFile -Raw -Encoding UTF8
  $backup = "$patchFile.pet-bridge-backup-$(Get-Date -Format yyyyMMddHHmmss)"
  Copy-Item $patchFile $backup -Force
  Write-Host "已备份原配置: $backup"
} else {
  $patch = ""
}

$hasInsert = $patch -match "(?ms)^- insert:\s*\r?\n\s+- id:\s*pet-bridge\b"

# 清理旧版顶层 patch（它是覆盖项，不是插入项，DSH 会报 entry not found）。
$patch = [regex]::Replace($patch, "(?ms)^# DeepSeek 小蓝鱼桌宠桥接[^\r\n]*\r?\n- id:\s*pet-bridge\b.*?(?=^- |\z)", "")
$patch = [regex]::Replace($patch, "(?ms)^- id:\s*pet-bridge\b.*?(?=^- |\z)", "")

if (-not $hasInsert) {
  # 清理旧的 insert 块，稍后写入带相对 index.js 路径的新块。
  $patch = [regex]::Replace($patch, "(?ms)^# DeepSeek 小蓝鱼桌宠桥接[^\r\n]*\r?\n- insert:\s*\r?\n(?:[ \t]+.*\r?\n)*?(?=^- |\z)", "")
} else {
  # 语法正确但可能仍用裸包名；改成 patch 相对路径，绕过 runtime resolution。
  $patch = [regex]::Replace(
    $patch,
    "(?ms)(- insert:\s*\r?\n\s+- id:\s*pet-bridge\s*\r?\n\s+name:\s*)[^\r\n]+",
    '${1}"./node_modules/dsh-pet-bridge/index.js"'
  )
}

if (-not $hasInsert) {
  $patch = $patch.TrimEnd()
  if ($patch.Length -gt 0) { $patch += "`n" }
  $patch += @"

# DeepSeek 小蓝鱼桌宠桥接（可运行 uninstall-dsh-bridge.ps1 移除）
- insert:
    - id: pet-bridge
      name: "./node_modules/dsh-pet-bridge/index.js"
      config:
        model: deepseek-flash
"@
  $utf8 = New-Object System.Text.UTF8Encoding($false)
  [IO.File]::WriteAllText($patchFile, $patch, $utf8)
  Write-Host "已写入 cordis.patch.yml（insert + 相对文件路径）。"
} else {
  $utf8 = New-Object System.Text.UTF8Encoding($false)
  [IO.File]::WriteAllText($patchFile, $patch.TrimEnd() + "`n", $utf8)
  Write-Host "cordis.patch.yml 中已有 pet-bridge insert，已校正为相对文件路径。"
}

Write-Host ""
Write-Host "安装完成。请重新启动 DeepSeek Harness。"
Write-Host "重启后桥接会在本机 loopback 上启动，小蓝鱼会在几秒内自动连接。"
Write-Host "如果桌宠仍显示未连接，请查看 DSH 控制台中的 [pet-bridge] 日志。"
Write-Host "卸载：运行本目录下的 uninstall-dsh-bridge.ps1。"
