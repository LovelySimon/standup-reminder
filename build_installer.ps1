# 一键重新编译 StandUpReminder.exe 并生成 Windows 安装包（版本号自动从 version.py 同步）
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$ver = (python -c "from version import APP_VERSION; print(APP_VERSION)").Trim()
if (-not $ver) {
    throw "无法从 version.py 读取 APP_VERSION"
}
Write-Host "当前构建版本: v$ver" -ForegroundColor Yellow

Write-Host "[1/3] 生成多分辨率品牌图标..." -ForegroundColor Cyan
python -c "from pathlib import Path; from ui_kit import save_brand_ico; assert save_brand_ico(Path('assets/app_icon.ico'))"

Write-Host "[2/3] 使用 PyInstaller 编译 StandUpReminder.exe..." -ForegroundColor Cyan
python -m PyInstaller --noconfirm --clean --windowed --onedir `
    --name StandUpReminder `
    --icon assets\app_icon.ico `
    --add-data "assets\ambient\campfire_loop.webp;assets\ambient" `
    --add-data "assets\ambient\campfire_poster.png;assets\ambient" `
    --add-data "assets\ambient\campfire_dusk.png;assets\ambient" `
    --exclude-module matplotlib `
    --exclude-module numpy `
    --exclude-module scipy `
    --exclude-module pandas `
    --exclude-module pytest `
    --exclude-module IPython `
    main.py

Write-Host "[3/3] 使用 Inno Setup 制作安装包 (v$ver)..." -ForegroundColor Cyan
$iscc = @(
    "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe",
    "C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
    "C:\Program Files\Inno Setup 6\ISCC.exe"
) | Where-Object { Test-Path $_ } | Select-Object -First 1

if (-not $iscc) {
    throw "未找到 Inno Setup 6 (ISCC.exe)，请先安装 JRSoftware.InnoSetup"
}

& $iscc "/DMyAppVersion=$ver" installer.iss
Write-Host "打包完成！安装包位于: $PSScriptRoot\release\StandUpReminder_Setup_v$ver.exe" -ForegroundColor Green
