#requires -version 5.1
<#
.SYNOPSIS
    同一 WiFi 下用手机 / 另一台电脑预览团子账本（后端 + H5 产物）。
.DESCRIPTION
    - 自动取局域网 IPv4（多网卡用 -LanIp 指定）
    - 管理员运行时自动放行入站端口（幂等）
    - 后端监听 0.0.0.0:\$ApiPort（通过 DANGO_PORT/DANGO_HOST 注入），H5 静态服务监听 0.0.0.0:\$WebPort
    - 打印手机可访问的 URL；Ctrl+C 结束
.EXAMPLE
    .\lan-preview.cmd
.EXAMPLE
    .\lan-preview.cmd -LanIp 192.168.0.6 -Rebuild
#>
[CmdletBinding()]
param(
    [int]$ApiPort = 8000,
    [int]$WebPort = 4173,
    [string]$LanIp,
    [switch]$Rebuild
)

$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$backend = Join-Path $repo 'dango-backend'
$frontend = Join-Path $repo 'dango-frontend'
$webDist = Join-Path $frontend 'unpackage\dist\build\web'
$venvPython = Join-Path $backend '.venv\Scripts\python.exe'

if (-not (Test-Path $venvPython)) { throw "找不到虚拟环境：$venvPython" }
if (-not (Test-Path (Join-Path $webDist 'index.html'))) { throw "找不到 H5 产物：$webDist（先在 HBuilderX 里发行 Web，或加 -Rebuild）" }

if (-not $LanIp) {
    $candidates = Get-NetIPAddress -AddressFamily IPv4 |
        Where-Object { $_.IPAddress -notlike '127.*' -and $_.IPAddress -notlike '169.254.*' -and $_.PrefixOrigin -ne 'WellKnown' } |
        Sort-Object -Property InterfaceMetric |
        Select-Object -ExpandProperty IPAddress
    $LanIp = $candidates | Select-Object -First 1
    if (-not $LanIp) { throw '没有找到局域网 IPv4，请用 -LanIp 指定。' }
    if (@($candidates).Count -gt 1) { Write-Host ('可选网卡地址：' + ($candidates -join ', ')) -ForegroundColor DarkGray }
}

$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
foreach ($port in @($ApiPort, $WebPort)) {
    $name = 'Dango Ledger ' + $port
    if (Get-NetFirewallRule -DisplayName $name -ErrorAction SilentlyContinue) {
        Write-Host ('防火墙规则已存在：' + $name) -ForegroundColor DarkGray
        continue
    }
    if (-not $isAdmin) {
        Write-Warning ('未以管理员运行，跳过防火墙放行；手机访问超时就在管理员 PowerShell 里执行： New-NetFirewallRule -DisplayName ''' + $name + ''' -Direction Inbound -Protocol TCP -LocalPort ' + $port + ' -Action Allow -Profile Any -RemoteAddress LocalSubnet')
        continue
    }
    New-NetFirewallRule -DisplayName $name -Direction Inbound -Protocol TCP -LocalPort $port -Action Allow -Profile Any -RemoteAddress LocalSubnet | Out-Null
    Write-Host ('已放行入站端口：' + $port) -ForegroundColor Green
}

foreach ($port in @($ApiPort, $WebPort)) {
    if (Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue) {
        throw ('端口 ' + $port + ' 已被占用，换一个： -ApiPort 8010 -WebPort 4180')
    }
}

if ($Rebuild) {
    $cli = 'C:\Software\Code\HBuilderX\cli.exe'
    if (-not (Test-Path $cli)) { throw "找不到 HBuilderX cli：$cli" }
    Write-Host '重新编译 H5 产物…' -ForegroundColor Cyan
    & $cli open --project $frontend | Out-Null
    Start-Sleep -Seconds 50
    & $cli publish web --project $frontend | Out-Null
    $manifest = Join-Path $frontend 'manifest.json'
    $text = Get-Content $manifest -Raw
    if ($text -match '"appid"\s*:\s*null,') {
        Set-Content $manifest -Value ($text -replace '"appid"\s*:\s*null,', '"appid" : "",') -NoNewline
    }
}

$env:DANGO_HOST = '0.0.0.0'
$env:DANGO_PORT = "$ApiPort"
$api = Start-Process -FilePath $venvPython -ArgumentList 'run.py' -WorkingDirectory $backend -PassThru -NoNewWindow
$web = Start-Process -FilePath $venvPython -ArgumentList @('-m', 'http.server', "$WebPort", '--bind', '0.0.0.0') -WorkingDirectory $webDist -PassThru -NoNewWindow

$ready = $false
for ($i = 0; $i -lt 20; $i++) {
    Start-Sleep -Milliseconds 500
    if ($api.HasExited) { break }
    $l1 = Get-NetTCPConnection -State Listen -LocalPort $ApiPort -ErrorAction SilentlyContinue
    $l2 = Get-NetTCPConnection -State Listen -LocalPort $WebPort -ErrorAction SilentlyContinue
    if ($l1 -and $l2) { $ready = $true; break }
}

$webUrl = 'http://' + $LanIp + ':' + $WebPort
$apiUrl = 'http://' + $LanIp + ':' + $ApiPort + '/api/health'
Write-Host ''
if ($ready) {
    Write-Host '服务已就绪，手机（同一 WiFi）：' -ForegroundColor Cyan
    Write-Host ('  H5      ' + $webUrl) -ForegroundColor Green
    Write-Host ('  API     ' + $apiUrl) -ForegroundColor Green
}
else {
    Write-Host ('服务未能同时监听端口（后端已退出：' + $api.HasExited + '），看下面日志。') -ForegroundColor Red
}
Write-Host ''
Write-Host '小程序 / App 真机：把 dango-frontend\config.uts 的 #ifndef H5 分支改成' -ForegroundColor Yellow
Write-Host ("  export const API_BASE = 'http://" + $LanIp + ':' + $ApiPort + "'") -ForegroundColor Yellow
Write-Host '（H5 分支会自动跟随当前访问 hostname，不用改）' -ForegroundColor DarkGray
Write-Host ''
Write-Host 'Ctrl+C 结束服务。' -ForegroundColor DarkGray

try {
    Wait-Process -Id $api.Id
}
finally {
    foreach ($j in @($api, $web)) { if (-not $j.HasExited) { Stop-Process -Id $j.Id -Force -ErrorAction SilentlyContinue } }
}
