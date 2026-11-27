# HBuilderX 三端正式发行（web / mp-weixin / app-android）
#
# 前置：本机装了 HBuilderX，并且已在 HBuilderX 里登录 DCloud 账号（发行必须登录）。
# 用法：
#   .\scripts\publish.cmd                       # 三端全发
#   .\scripts\publish.cmd -Platforms web         # 只发 H5
#   .\scripts\publish.cmd -Cli D:\HBuilderX\cli.exe
#
# 说明：mp-weixin 发行会把 manifest.json 的 mp-weixin.appid 写成 null，脚本会自动还原成 ""。

param(
    [string]$Platforms = "web,mp-weixin,app-android",
    [string]$Cli = ""
)

$ErrorActionPreference = "Stop"

$root = Split-Path -Parent $PSScriptRoot
$frontend = Join-Path $root "dango-frontend"
if (-not (Test-Path $frontend)) { throw "找不到前端项目：$frontend" }

if ([string]::IsNullOrWhiteSpace($Cli)) {
    $candidates = @("C:\Software\Code\HBuilderX\cli.exe", "C:\Program Files\HBuilderX\cli.exe")
    $Cli = $candidates | Where-Object { Test-Path $_ } | Select-Object -First 1
    if (-not $Cli) { throw "找不到 HBuilderX 的 cli.exe，请用 -Cli 指定路径" }
}
Write-Host "cli: $Cli"

$info = & $Cli user info 2>&1
if ($LASTEXITCODE -ne 0 -or ($info -join " ") -match "^\s*$") {
    throw "HBuilderX CLI 拿不到登录用户：先在 HBuilderX 里登录 DCloud 账号（免费），再重跑本脚本"
}
Write-Host "当前登录：$($info -join ' ')"

$failed = @()
$notLoggedIn = $false

foreach ($platform in ($Platforms -split ",")) {
    $p = $platform.Trim()
    if ([string]::IsNullOrWhiteSpace($p)) { continue }
    Write-Host ""
    Write-Host "==> 发行 $p"

    switch ($p) {
        "web" { $out = & $Cli publish web --project $frontend 2>&1 }
        "mp-weixin" { $out = & $Cli publish mp-weixin --project $frontend 2>&1 }
        "app-android" { $out = & $Cli publish app-android --type appResource --project $frontend 2>&1 }
        default { Write-Host "未知平台，跳过：$p"; continue }
    }

    $out | ForEach-Object { Write-Host $_ }

    if ($p -eq "mp-weixin") {
        node (Join-Path $root "scripts\patch-dist.mjs") --fix-appid | ForEach-Object { Write-Host $_ }
    }

    if (($out -join " ") -match "需要先登录") {
        $notLoggedIn = $true
        $failed += $p
    } elseif ($LASTEXITCODE -ne 0) {
        $failed += $p
    }
}

$dist = Join-Path $frontend "unpackage\dist\build"
foreach ($dir in @("web", "mp-weixin", "app-android\__UNI__3556FD4\www")) {
    $target = Join-Path $dist $dir
    if (Test-Path $target) {
        $size = (Get-ChildItem -Recurse -File $target | Measure-Object -Property Length -Sum).Sum
        Write-Host ("产物 {0}：{1:N1} KB" -f $dir, ($size / 1KB))
    }
}

if ($notLoggedIn) {
    Write-Host ""
    Write-Host "发行被拦在登录这一关：HBuilderX 的 CLI 还没拿到可用的登录态。"
    Write-Host "处理办法（任选一条）："
    Write-Host "  1) 打开 HBuilderX，右上角登录 DCloud 账号，然后重跑 .\scripts\publish.cmd"
    Write-Host "  2) 在 HBuilderX 菜单里手动 发行 -> 网站-PC / 网站-手机 / 小程序-微信 / App-Android"
    Write-Host "  3) 命令行登录：cli.exe user login --username <账号> --password <密码>"
    exit 1
}

if ($failed.Count -gt 0) {
    Write-Host ""
    Write-Host "发行失败：$($failed -join ', ')"
    exit 1
}

Write-Host ""
Write-Host "三端发行完成。产物在 dango-frontend\unpackage\dist\build\"
Write-Host "建立漂移基线：node scripts\patch-dist.mjs --stamp"
