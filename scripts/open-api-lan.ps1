#requires -version 5.1
<#
.SYNOPSIS
    让同一局域网内的手机能访问团子账本后端（微信小程序真机 / 手机 H5 联调）。
.DESCRIPTION
    只放行 TCP 8000 且来源限本地子网；如果 Windows 防火墙里存在针对当前后端 python.exe 的入站阻止规则，
    会停用冲突的 TCP 阻止规则（Block 规则优先于 Allow，否则只新增放行规则不会生效）。
    只修改防火墙，不启动或重启后端。需要管理员权限。
.EXAMPLE
    .\scripts\open-api-lan.cmd
.EXAMPLE
    .\scripts\open-api-lan.cmd -Port 8010 -LanIp 192.168.0.6
#>
[CmdletBinding()]
param(
    [int]$Port = 8000,
    [string]$LanIp
)

$ErrorActionPreference = 'Stop'
$principal = [Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw '需要以管理员身份运行：右键 scripts\open-api-lan.cmd 选择“以管理员身份运行”，或在管理员 PowerShell 中执行。'
}

$repo = Split-Path -Parent $PSScriptRoot
$venvPython = Join-Path $repo 'dango-backend\.venv\Scripts\python.exe'
$candidates = @()
foreach ($conn in Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue) {
    $proc = Get-CimInstance Win32_Process -Filter ('ProcessId=' + $conn.OwningProcess) -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($proc -and $proc.ExecutablePath) { $candidates += $proc.ExecutablePath }
}
if (Test-Path -LiteralPath $venvPython) { $candidates += (Resolve-Path -LiteralPath $venvPython).Path }
$candidates = @($candidates | ForEach-Object { [IO.Path]::GetFullPath($_) } | Sort-Object -Unique)

function Get-NormalizedProgram([string]$program) {
    if (-not $program) { return '' }
    try { return [IO.Path]::GetFullPath([Environment]::ExpandEnvironmentVariables($program.Trim('"'))).ToLowerInvariant() } catch { return $program.ToLowerInvariant() }
}

$candidateKeys = @($candidates | ForEach-Object { $_.ToLowerInvariant() })
$disabled = @()
foreach ($rule in (Get-NetFirewallRule -DisplayName '*python*' -ErrorAction SilentlyContinue)) {
    if ($rule.Direction -ne 'Inbound' -or $rule.Action -ne 'Block' -or -not $rule.Enabled) { continue }
    $portFilter = $rule | Get-NetFirewallPortFilter
    if ($portFilter.Protocol -ne 'TCP') { continue }
    $appFilter = $rule | Get-NetFirewallApplicationFilter
    $program = Get-NormalizedProgram $appFilter.Program
    if ($candidateKeys -contains $program) {
        Disable-NetFirewallRule -Name $rule.Name
        $disabled += $rule.DisplayName
    }
}

$allowName = 'Dango Ledger API LAN'
Get-NetFirewallRule -DisplayName $allowName -ErrorAction SilentlyContinue | Remove-NetFirewallRule
New-NetFirewallRule -DisplayName $allowName -Direction Inbound -Enabled True -Action Allow -Protocol TCP -LocalPort $Port -RemoteAddress LocalSubnet -Profile Any | Out-Null
Write-Host ('已放行入站 TCP ' + $Port + '（仅本网段），规则：' + $allowName) -ForegroundColor Green
if ($disabled.Count -gt 0) {
    Write-Host ('已停用冲突的 TCP 阻止规则：' + ($disabled -join '；')) -ForegroundColor Yellow
} else {
    Write-Host '没有发现需要停用的 Python 入站阻止规则。' -ForegroundColor DarkGray
}

Write-Host '手机浏览器验证（需与电脑同一 WiFi）：' -ForegroundColor Cyan
$ips = Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
    Where-Object { $_.AddressState -eq 'Preferred' -and $_.IPAddress -notlike '127.*' -and $_.IPAddress -notlike '169.254.*' } |
    Sort-Object InterfaceMetric
if ($LanIp) {
    Write-Host ('  http://' + $LanIp + ':' + $Port + '/api/health')
} elseif ($ips) {
    foreach ($ip in $ips) { Write-Host ('  http://' + $ip.IPAddress + ':' + $Port + '/api/health   ' + $ip.InterfaceAlias) }
} else {
    Write-Host '未找到局域网 IPv4，请用 -LanIp 指定。' -ForegroundColor Yellow
}
