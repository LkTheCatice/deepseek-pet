$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if (-not (Test-Path ".builddeps\bin\pyinstaller.exe")) {
    Write-Host "Installing PyInstaller into .builddeps ..."
    $env:TMP = Join-Path $PSScriptRoot ".piptmp"
    $env:TEMP = $env:TMP
    New-Item -ItemType Directory -Force $env:TMP | Out-Null
    python -m pip install --disable-pip-version-check --no-cache-dir --target ".builddeps" pyinstaller
}

$env:PYTHONPATH = (Resolve-Path ".builddeps").Path
$env:TMP = Join-Path $PSScriptRoot ".piptmp"
$env:TEMP = $env:TMP
New-Item -ItemType Directory -Force $env:TMP | Out-Null

& ".builddeps\bin\pyinstaller.exe" --noconfirm --clean "DeepSeekPetOnedir.spec"
if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller failed with exit code $LASTEXITCODE"
}

Copy-Item "dsh-bridge" "dist\DeepSeekPet\dsh-bridge" -Recurse -Force

Write-Host ""
Write-Host "Built: $PSScriptRoot\dist\DeepSeekPet\DeepSeekPet.exe"

