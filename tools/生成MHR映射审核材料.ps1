[CmdletBinding()]
param(
    [string]$SourceModelFile = "",
    [string]$OutputDirectory = "..\My-Digital-Life-本地全面验收交付\MS-Human-700映射审核",
    [string]$MhrBaseUrl = "http://127.0.0.1:8892",
    [string]$PythonExecutable = "python",
    [ValidateRange(1, 100000)]
    [int]$Steps = 10,
    [ValidateRange(1, 100000)]
    [int]$FrameStride = 2,
    [ValidatePattern("^[0-9a-fA-F]{40}$")]
    [string]$SourceCommit = "2d686957aefd5739cf4d2859a6acfd94c8f84400"
)

$ErrorActionPreference = "Stop"
$repoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $repoRoot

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

function Invoke-Git {
    param([Parameter(Mandatory = $true)][string[]]$ArgumentList)
    $output = & git @ArgumentList 2>&1
    if ($LASTEXITCODE -ne 0) {
        throw "Git 命令执行失败：git $($ArgumentList -join ' ')；输出：$($output -join ' | ')"
    }
    return $output
}

if ([string]::IsNullOrWhiteSpace($SourceModelFile)) {
    $sourceRepository = "https://github.com/LNSGroup/MS-Human-700.git"
    $sourceDirectory = Join-Path $repoRoot "runtime-assets\ms-human-700-$($SourceCommit.Substring(0, 12))"
    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $sourceDirectory) | Out-Null

    if (-not (Test-Path -LiteralPath $sourceDirectory)) {
        Write-Host "未提供源模型路径，正在从官方仓库获取固定版本 MS-Human-700..."
        Invoke-Git -ArgumentList @("clone", "--filter=blob:none", "--no-checkout", $sourceRepository, $sourceDirectory) | Out-Host
    }
    if (-not (Test-Path -LiteralPath (Join-Path $sourceDirectory ".git"))) {
        throw "固定版本源模型目录已存在但不是 Git 仓库：$sourceDirectory。为避免覆盖本地文件，请先自行检查该目录。"
    }

    $currentHead = & git -C $sourceDirectory rev-parse --verify HEAD 2>$null
    $headExitCode = $LASTEXITCODE
    if ($headExitCode -eq 0) {
        $workingTree = & git -C $sourceDirectory status --porcelain
        if ($LASTEXITCODE -ne 0) {
            throw "无法检查源模型仓库状态：$sourceDirectory"
        }
        if ($workingTree) {
            throw "源模型仓库存在未提交或未跟踪文件，为避免覆盖用户数据，已停止：$sourceDirectory"
        }
    }

    Invoke-Git -ArgumentList @("-C", $sourceDirectory, "fetch", "--depth", "1", "origin", $SourceCommit) | Out-Host
    Invoke-Git -ArgumentList @("-C", $sourceDirectory, "checkout", "--detach", $SourceCommit) | Out-Host
    $actualCommit = (& git -C $sourceDirectory rev-parse HEAD).Trim()
    if ($LASTEXITCODE -ne 0 -or $actualCommit -ne $SourceCommit.ToLowerInvariant()) {
        throw "源模型检出版本不匹配：期望 $SourceCommit，实际 $actualCommit"
    }
    $SourceModelFile = Join-Path $sourceDirectory "MS-Human-700.xml"
    Write-Host "固定源模型提交：$actualCommit"
}

if (-not (Test-Path -LiteralPath $SourceModelFile -PathType Leaf)) {
    throw "找不到 MS-Human-700 主模型文件：$SourceModelFile"
}
$modelPath = (Resolve-Path -LiteralPath $SourceModelFile).Path

$outputPath = if ([System.IO.Path]::IsPathRooted($OutputDirectory)) {
    $OutputDirectory
} else {
    Join-Path $repoRoot $OutputDirectory
}
New-Item -ItemType Directory -Force -Path $outputPath | Out-Null

$sourceLicensePath = Join-Path (Split-Path -Parent $modelPath) "LICENSE"
if (Test-Path -LiteralPath $sourceLicensePath -PathType Leaf) {
    Copy-Item -LiteralPath $sourceLicensePath -Destination (Join-Path $outputPath "MS-Human-700-LICENSE") -Force
    Write-Host "已将上游 LICENSE 原文复制到审核材料目录。"
} else {
    Write-Warning "源模型目录中未找到 LICENSE；请在使用或分发审核材料前单独核验并保留上游许可文件。"
}

Write-Host "[1/4] 检查 MuJoCo Python 运行环境..."
Invoke-CheckedCommand -FilePath $PythonExecutable -ArgumentList @("-c", "import mujoco; print('MuJoCo', mujoco.__version__)")

Write-Host "[2/4] 检查本机 MHR Runtime..."
try {
    $health = Invoke-RestMethod -Uri "$($MhrBaseUrl.TrimEnd('/'))/health" -TimeoutSec 15
} catch {
    throw "无法访问 MHR Runtime 健康检查接口：$MhrBaseUrl/health。请先启动本机真实权重 Runtime。详情：$($_.Exception.Message)"
}
if ($health.status -ne "ready" -or $health.ready -ne $true -or
    $health.joint_count -ne 127 -or $health.vertex_count -le 0 -or $health.triangle_count -le 0) {
    throw "MHR Runtime 尚未通过真实模型就绪门禁：$(ConvertTo-Json -InputObject $health -Compress -Depth 6)"
}
Write-Host "MHR Runtime 已就绪：127 关节 · $($health.vertex_count) 顶点 · $($health.triangle_count) 三角面"

$trajectoryPath = Join-Path $outputPath "ms-human-700-trajectory.json"
$mhrOutputPath = Join-Path $outputPath "mhr-reference"
$bundlePath = Join-Path $outputPath "MS-Human-700到MHR人工审核工作表.json"

Write-Host "[3/4] 导出 MuJoCo 轨迹..."
Invoke-CheckedCommand -FilePath $PythonExecutable -ArgumentList @(
    (Join-Path $PSScriptRoot "export_mujoco_trajectory.py"),
    $modelPath,
    "--steps", "$Steps",
    "--frame-stride", "$FrameStride",
    "--output", $trajectoryPath
)

Write-Host "[4/4] 导出 MHR 静息 Rig 并生成审核工作表..."
Invoke-CheckedCommand -FilePath $PythonExecutable -ArgumentList @(
    (Join-Path $PSScriptRoot "export_mhr_retarget_reference.py"),
    "--base-url", $MhrBaseUrl,
    "--output-dir", $mhrOutputPath
)

Invoke-CheckedCommand -FilePath $PythonExecutable -ArgumentList @(
    (Join-Path $PSScriptRoot "build_mhr_mapping_review_bundle.py"),
    "--trajectory", $trajectoryPath,
    "--mhr-rig", (Join-Path $mhrOutputPath "mhr-rest-rig.json"),
    "--mhr-report", (Join-Path $mhrOutputPath "export-report.json"),
    "--source-commit", $SourceCommit,
    "--source-model-file", $modelPath,
    "--output", $bundlePath
)

$bundle = Get-Content -LiteralPath $bundlePath -Raw -Encoding UTF8 | ConvertFrom-Json
if ($bundle.mappings.Count -ne 0) {
    throw "安全检查失败：新生成的人工审核工作表必须保持空映射清单。"
}
if (-not $bundle.source_model.sha256) {
    throw "安全检查失败：源 MJCF SHA-256 缺失。"
}
if ($bundle.target_rig.joint_count -ne 127) {
    throw "安全检查失败：审核工作表目标 Rig 不是 127 关节。"
}

Write-Host ""
Write-Host "审核材料生成完成。"
Write-Host "源 body 数量：$($bundle.source_body_count)"
Write-Host "MHR 目标关节数量：$($bundle.target_rig.joint_count)"
Write-Host "映射数量：$($bundle.mappings.Count)（必须人工审核后填写）"
Write-Host "源模型 SHA-256：$($bundle.source_model.sha256)"
Write-Host "工作表：$bundlePath"
Write-Warning "该文件仅是待人工审核工作表，不代表已建立解剖映射或完成真实动作验证。"
