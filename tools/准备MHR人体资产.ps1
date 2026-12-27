#Requires -Version 5.1
$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $RepoRoot

function Invoke-CheckedCommand {
    param(
        [Parameter(Mandatory = $true)][string]$FilePath,
        [Parameter(Mandatory = $false)][string[]]$ArgumentList = @()
    )
    & $FilePath @ArgumentList
    if ($LASTEXITCODE -ne 0) {
        throw "命令执行失败（退出码 $LASTEXITCODE）：$FilePath $($ArgumentList -join ' ')"
    }
}

$PythonLauncher = Get-Command py -ErrorAction SilentlyContinue
if ($PythonLauncher) {
    $PythonCommand = $PythonLauncher.Source
    $PythonPrefix = @("-3.12")
    Invoke-CheckedCommand -FilePath $PythonCommand -ArgumentList ($PythonPrefix + @("--version"))
} else {
    $PythonExecutable = Get-Command python -ErrorAction SilentlyContinue
    if (-not $PythonExecutable) {
        throw "未找到 Python。请先安装 Python 3.12，并勾选将 Python Launcher 添加到 PATH。"
    }
    $PythonCommand = $PythonExecutable.Source
    $PythonPrefix = @()
    $VersionOutput = & $PythonCommand --version 2>&1
    if ($VersionOutput -notmatch "Python 3\.12\.") {
        throw "需要 Python 3.12，当前检测到：$VersionOutput"
    }
    Write-Host $VersionOutput
}

$VenvPath = Join-Path $RepoRoot ".venv-mhr"
$VenvPython = Join-Path $VenvPath "Scripts\python.exe"
$VenvScripts = Join-Path $VenvPath "Scripts"
$Downloader = Join-Path $VenvScripts "mhr-download-assets.exe"
$AssetsRoot = Join-Path $RepoRoot "runtime-assets\mhr"
$PreflightReport = Join-Path $RepoRoot "runtime-assets\mhr-preflight.json"

if (-not (Test-Path $VenvPython)) {
    Write-Host "正在创建隔离的 Python 3.12 环境……"
    Invoke-CheckedCommand -FilePath $PythonCommand -ArgumentList ($PythonPrefix + @("-m", "venv", $VenvPath))
}

Write-Host "正在安装固定版本的 MHR 运行依赖……"
Invoke-CheckedCommand -FilePath $VenvPython -ArgumentList @("-m", "pip", "install", "--upgrade", "pip")
Invoke-CheckedCommand -FilePath $VenvPython -ArgumentList @("-m", "pip", "install", "-r", "services/mhr-runtime/requirements.txt")

if (-not (Test-Path $Downloader)) {
    throw "未找到 MHR 官方下载命令：$Downloader。请检查 mhr==1.2.2 是否安装成功。"
}

Write-Host "正在下载 MHR v1.2.2 LOD 1 官方资产（下载器会校验发行清单中的 SHA-256）……"
Invoke-CheckedCommand -FilePath $Downloader -ArgumentList @("--lod", "1", "--release", "v1.2.2", "--dest", $AssetsRoot)

Write-Host "正在执行本地资产、中性姿态推理和文件哈希预检……"
Invoke-CheckedCommand -FilePath $VenvPython -ArgumentList @(
    "tools/verify_mhr_runtime_assets.py",
    "--assets", (Join-Path $AssetsRoot "assets"),
    "--json-out", $PreflightReport
)

Write-Host ""
Write-Host "MHR 资产准备与预检成功。"
Write-Host "预检报告：$PreflightReport"
Write-Host "模型文件位于：$(Join-Path $AssetsRoot 'assets')"
Write-Host "注意：预检成功不等于浏览器视觉、解剖质量或再分发许可验收通过。"
