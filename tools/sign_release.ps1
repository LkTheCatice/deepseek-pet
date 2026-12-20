param(
    [string]$Pfx = "",
    [string]$PfxPassword = "",
    [string]$Thumbprint = "",
    [string]$Timestamp = "http://timestamp.digicert.com"
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$exe = Join-Path $root "release\DeepSeekPet-v2.0.0-win64\DeepSeekPet\DeepSeekPet.exe"

if (-not (Test-Path -LiteralPath $exe)) {
    Write-Host "找不到待签名文件：$exe" -ForegroundColor Red
    exit 1
}

$signtool = Get-ChildItem "${env:ProgramFiles(x86)}\Windows Kits\10\bin" `
    -Recurse -Filter signtool.exe -ErrorAction SilentlyContinue |
    Where-Object { $_.FullName -match "\\x64\\signtool\.exe$" } |
    Select-Object -Last 1 -ExpandProperty FullName

if (-not $signtool) {
    Write-Host "找不到 signtool.exe，请安装 Windows SDK。" -ForegroundColor Red
    exit 1
}

if (-not $Pfx -and -not $Thumbprint) {
    Write-Host "当前没有指定证书。可用的代码签名证书：" -ForegroundColor Yellow
    Get-ChildItem Cert:\CurrentUser\My,Cert:\LocalMachine\My -CodeSigningCert -ErrorAction SilentlyContinue |
        Select-Object Subject, NotAfter, Thumbprint, HasPrivateKey
    Write-Host ""
    Write-Host "用法："
    Write-Host "  .\tools\sign_release.ps1 -Pfx C:\path\codesign.pfx -PfxPassword 密码"
    Write-Host "  或"
    Write-Host "  .\tools\sign_release.ps1 -Thumbprint 证书指纹"
    exit 0
}

if ($Pfx) {
    & $signtool sign /fd SHA256 /f $Pfx /p $PfxPassword /tr $Timestamp /td SHA256 $exe
} else {
    & $signtool sign /fd SHA256 /sha1 $Thumbprint /tr $Timestamp /td SHA256 $exe
}

if ($LASTEXITCODE -ne 0) {
    Write-Host "签名失败，exit=$LASTEXITCODE" -ForegroundColor Red
    exit $LASTEXITCODE
}

$sig = Get-AuthenticodeSignature -LiteralPath $exe
$sig | Select-Object Status, StatusMessage, SignerCertificate
if ($sig.Status -ne "Valid") {
    Write-Host "签名已写入，但状态不是 Valid；请检查证书链/时间戳。" -ForegroundColor Yellow
}

