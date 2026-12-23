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

# web / mp-weixin 在 unpackage/dist/build 下；app-android 的 wgt 资源在 unpackage/resources 下
$dist = Join-Path $frontend "unpackage\dist\build"
$appDist = Join-Path $frontend "unpackage\resources\app-android\__UNI__3556FD4\www"

$failed = @()
$notLoggedIn = $false
$compileFailed = $false

foreach ($platform in ($Platforms -split ",")) {
    $p = $platform.Trim()
    if ([string]::IsNullOrWhiteSpace($p)) { continue }
    Write-Host ""
    Write-Host "==> 发行 $p"

    # 每次发布前清空旧产物：HBuilderX 的增量编译偶尔会留下新 wxml + 旧 js，
    # 小程序端表现为 {{插值}} 渲染成编译器内部 id（如 e34_4a），必须全量重编。
    $cleanTarget = switch ($p) {
        "web" { Join-Path $dist "web" }
        "mp-weixin" { Join-Path $dist "mp-weixin" }
        "app-android" { $appDist }
        default { "" }
    }
    if ($cleanTarget -and (Test-Path $cleanTarget)) {
        try {
            Remove-Item -Recurse -Force $cleanTarget -ErrorAction Stop
            Write-Host "  已清理旧产物：$cleanTarget"
        } catch {
            Write-Host "  旧产物清理失败（多半是微信开发者工具占用），先执行 cli.bat close --project <产物目录> 再重发：$cleanTarget"
            $failed += $p
            continue
        }
    }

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

    # cli.exe 在「编译失败」时仍然返回 0，只能靠输出里的关键字判断，
    # 否则脚本会在产物缺失的情况下打印「三端发行完成」。
    $joined = $out -join "`n"
    if ($joined -match "需要先登录") {
        $notLoggedIn = $true
        $failed += $p
    } elseif ($LASTEXITCODE -ne 0 -or $joined -match "编译失败|Build failed|编译错误|导出 .* 失败") {
        $failed += $p
        $compileFailed = $true
    }
}

foreach ($dir in @("web", "mp-weixin")) {
    $target = Join-Path $dist $dir
    if (Test-Path $target) {
        $size = (Get-ChildItem -Recurse -File $target | Measure-Object -Property Length -Sum).Sum
        Write-Host ("产物 {0}：{1:N1} KB" -f $dir, ($size / 1KB))
    }
}
if (Test-Path $appDist) {
    $size = (Get-ChildItem -Recurse -File $appDist | Measure-Object -Property Length -Sum).Sum
    Write-Host ("产物 app-android：{0:N1} KB" -f ($size / 1KB))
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
    if ($compileFailed) { Write-Host "发行失败（编译没通过，产物可能已缺失）：$($failed -join ', ')" }
    else { Write-Host "发行失败：$($failed -join ', ')" }
    exit 1
}

Write-Host ""
Write-Host "三端发行完成。web / mp-weixin 在 unpackage\dist\build\，app-android 在 unpackage\resources\app-android\"
Write-Host "建立漂移基线：node scripts\patch-dist.mjs --stamp"
