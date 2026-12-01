# 后端检查脚本。
# 前端编译/运行在 HBuilderX 中完成（HBuilderX 自带 cli.exe，需先启动 HBuilderX）；
# -Frontend 只做前端静态检查（manifest / pages.json / 页面文件），不代表已编译。

param(
    [switch]$Frontend
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$backend = Join-Path $root 'dango-backend'
$python = Join-Path $backend '.venv\Scripts\python.exe'

if (-not (Test-Path -LiteralPath $python)) {
    throw "Python venv not found: $python`nCreate it first: cd dango-backend; py -3.15 -m venv .venv; .\.venv\Scripts\python.exe -m pip install -r requirements.txt"
}

Push-Location $backend
try {
    Write-Host '== python ==' -ForegroundColor Cyan
    & $python -c "import sys"
    if ($LASTEXITCODE -ne 0) {
        throw 'Python venv is broken. Recreate it: Rename-Item .venv .venv.broken; py -3.15 -m venv .venv; .venv/Scripts/python.exe -m pip install -r requirements.txt'
    }

    Write-Host '== ruff format --check ==' -ForegroundColor Cyan
    & $python -m ruff format --check .
    if ($LASTEXITCODE -ne 0) { throw 'ruff format failed; run: python -m ruff format .' }

    Write-Host '== ruff check ==' -ForegroundColor Cyan
    & $python -m ruff check .
    if ($LASTEXITCODE -ne 0) { throw 'ruff check failed' }

    # 覆盖率门禁：阈值在 dango-backend/pyproject.toml 的 [tool.coverage.report] fail_under
    Write-Host '== pytest (coverage gate) ==' -ForegroundColor Cyan
    & $python -m pytest -q --cov=app --cov-report=term-missing
    if ($LASTEXITCODE -ne 0) { throw 'pytest failed' }
}
finally {
    Pop-Location
}

if ($Frontend) {
    $frontendRoot = Join-Path $root 'dango-frontend'
    Write-Host '== frontend static checks ==' -ForegroundColor Cyan
    & node --no-warnings (Join-Path $root 'scripts\check-frontend.mjs')
    if ($LASTEXITCODE -ne 0) { throw 'frontend static checks failed' }

    Write-Host '== frontend unit tests ==' -ForegroundColor Cyan
    & node --no-warnings (Join-Path $root 'scripts\test-frontend.mjs')
    if ($LASTEXITCODE -ne 0) { throw 'frontend unit tests failed' }

    $distRoot = Join-Path $frontendRoot 'unpackage\dist\build'
    if (Test-Path -LiteralPath $distRoot) {
        Write-Host '== dist patches / drift ==' -ForegroundColor Cyan
        & node (Join-Path $root 'scripts\patch-dist.mjs') --check
        if ($LASTEXITCODE -ne 0) { throw 'dist patches are out of date; run: node scripts/patch-dist.mjs' }
    }

    Write-Host 'Frontend checks passed.' -ForegroundColor Green
    Write-Host 'Compile in HBuilderX (发行 -> web / mp-weixin / app-android), then: node scripts/patch-dist.mjs --stamp' -ForegroundColor Yellow
}

Write-Host 'All checks passed.' -ForegroundColor Green