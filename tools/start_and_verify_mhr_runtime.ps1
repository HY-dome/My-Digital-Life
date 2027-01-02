[CmdletBinding()]
param(
    [string]$BaseUrl = "http://127.0.0.1:8892",
    [int]$ReadyTimeoutSeconds = 180,
    [string]$ReportPath = (Join-Path $env:TEMP "My-Digital-Life-MHR-http-acceptance.json"),
    [switch]$StopAfter
)

$ErrorActionPreference = "Stop"
if ($ReadyTimeoutSeconds -lt 1 -or $ReadyTimeoutSeconds -gt 900) {
    throw "ReadyTimeoutSeconds must be between 1 and 900."
}

$repositoryRoot = Split-Path -Parent $PSScriptRoot
$assetDirectory = Join-Path $repositoryRoot "runtime-assets/mhr/assets"
$requiredAssets = @("rig.npz", "lod1.npz", "LICENSE.txt")
$missingAssets = @($requiredAssets | Where-Object {
    $path = Join-Path $assetDirectory $_
    -not (Test-Path -LiteralPath $path -PathType Leaf) -or
    (Get-Item -LiteralPath $path -ErrorAction SilentlyContinue).Length -le 0
})
if ($missingAssets.Count -gt 0) {
    throw ("真实 MHR 资产缺失或为空：{0}。请将完整 MHR v1.2.2 资产放入 runtime-assets/mhr/assets；不得用模拟文件代替。" -f ($missingAssets -join ", "))
}

$docker = Get-Command docker -ErrorAction SilentlyContinue
if ($null -eq $docker) { throw "未找到 Docker CLI。请安装并启动 Docker Desktop。" }

Push-Location $repositoryRoot
$startedByScript = $false
try {
    Write-Host "[1/4] Checking Docker Engine"
    & docker info --format "{{.ServerVersion}}" | Out-Host
    if ($LASTEXITCODE -ne 0) { throw "Docker Engine 不可用。请启动 Docker Desktop 后重试。" }

    Write-Host "[2/4] Validating Compose configuration"
    & docker compose --profile mhr config --quiet
    if ($LASTEXITCODE -ne 0) {
        throw "Docker Compose 配置验证失败。请检查项目根目录 .env 中的必需配置项。"
    }

    $existingRuntime = & docker compose --profile mhr ps --status running --quiet mhr-runtime
    if ($LASTEXITCODE -ne 0) { throw "无法查询现有 MHR Runtime 容器状态。" }
    $runtimeWasRunning = -not [string]::IsNullOrWhiteSpace(($existingRuntime -join ""))

    Write-Host "[3/4] Building and starting the real MHR Runtime"
    & docker compose --profile mhr up --build -d mhr-runtime
    if ($LASTEXITCODE -ne 0) { throw "MHR Runtime 容器构建或启动失败。" }
    $startedByScript = -not $runtimeWasRunning

    Write-Host "[4/4] Running real HTTP inference and pose-sensitivity acceptance"
    $acceptanceScript = Join-Path $PSScriptRoot "verify_mhr_runtime_http.ps1"
    & $acceptanceScript -BaseUrl $BaseUrl -ReadyTimeoutSeconds $ReadyTimeoutSeconds -ReportPath $ReportPath
    if ($LASTEXITCODE -ne 0) { throw "MHR Runtime HTTP 验收脚本执行失败。" }

    Write-Host "真实 MHR Runtime 验收完成。"
    Write-Host "验收报告：$ReportPath"
    Write-Host "Runtime 保持运行，便于继续进行浏览器检查。"
}
catch {
    Write-Host "MHR Runtime 启动/验收失败：$($_.Exception.Message)" -ForegroundColor Red
    if ($startedByScript) {
        Write-Host "最近 200 行 Runtime 日志：" -ForegroundColor Yellow
        & docker compose --profile mhr logs --tail 200 mhr-runtime
    }
    throw
}
finally {
    if ($StopAfter -and $startedByScript) {
        Write-Host "按 -StopAfter 请求停止 MHR Runtime。"
        & docker compose --profile mhr stop mhr-runtime
        if ($LASTEXITCODE -ne 0) { Write-Warning "MHR Runtime 未能正常停止。" }
    }
    Pop-Location
}
