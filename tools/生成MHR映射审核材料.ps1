[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$SourceModelFile,

    [string]$OutputDirectory = "artifacts\MS-Human-700映射审核",

    [string]$MhrBaseUrl = "http://127.0.0.1:8892",

    [ValidateRange(1, 100000)]
    [int]$Steps = 10,

    [ValidateRange(1, 100000)]
    [int]$FrameStride = 2,

    [ValidatePattern("^[0-9a-fA-F]{40}$")]
    [string]$SourceCommit = "2d686957aefd5739cf4d2859a6acfd94c8f84400"
)

$ErrorActionPreference = "Stop"
$repoRoot = Split-Path -Parent $PSScriptRoot
$modelPath = (Resolve-Path -LiteralPath $SourceModelFile).Path
$outputPath = if ([System.IO.Path]::IsPathRooted($OutputDirectory)) {
    $OutputDirectory
} else {
    Join-Path $repoRoot $OutputDirectory
}
New-Item -ItemType Directory -Force -Path $outputPath | Out-Null

Write-Host "[1/4] 检查 MuJoCo Python 运行环境..."
& python -c "import mujoco; print('MuJoCo', mujoco.__version__)"
if ($LASTEXITCODE -ne 0) {
    throw "未能导入 MuJoCo。请先按 tools/mujoco-runtime-requirements.txt 安装固定版本依赖。"
}

Write-Host "[2/4] 检查本机 MHR Runtime..."
try {
    $health = Invoke-RestMethod -Uri "$($MhrBaseUrl.TrimEnd('/'))/health" -TimeoutSec 15
} catch {
    throw "无法访问 MHR Runtime 健康检查接口：$MhrBaseUrl/health。请先启动本机真实权重 Runtime。详情：$($_.Exception.Message)"
}
Write-Host "MHR Runtime 健康检查已响应：$($health | ConvertTo-Json -Compress -Depth 5)"

$trajectoryPath = Join-Path $outputPath "ms-human-700-trajectory.json"
$mhrOutputPath = Join-Path $outputPath "mhr-reference"
$bundlePath = Join-Path $outputPath "MS-Human-700到MHR人工审核工作表.json"

Write-Host "[3/4] 导出 MuJoCo 轨迹..."
& python (Join-Path $PSScriptRoot "export_mujoco_trajectory.py") $modelPath --steps $Steps --frame-stride $FrameStride --output $trajectoryPath
if ($LASTEXITCODE -ne 0) {
    throw "MuJoCo 轨迹导出失败，退出代码：$LASTEXITCODE"
}

Write-Host "[4/4] 导出 MHR 静息 Rig 并生成审核工作表..."
& python (Join-Path $PSScriptRoot "export_mhr_retarget_reference.py") --base-url $MhrBaseUrl --output-dir $mhrOutputPath
if ($LASTEXITCODE -ne 0) {
    throw "MHR 真实静息 Rig 导出失败，退出代码：$LASTEXITCODE"
}

& python (Join-Path $PSScriptRoot "build_mhr_mapping_review_bundle.py") --trajectory $trajectoryPath --mhr-rig (Join-Path $mhrOutputPath "mhr-rest-rig.json") --mhr-report (Join-Path $mhrOutputPath "export-report.json") --source-commit $SourceCommit --source-model-file $modelPath --output $bundlePath
if ($LASTEXITCODE -ne 0) {
    throw "映射审核工作表生成失败，退出代码：$LASTEXITCODE"
}

$bundle = Get-Content -LiteralPath $bundlePath -Raw -Encoding UTF8 | ConvertFrom-Json
if ($bundle.mappings.Count -ne 0) {
    throw "安全检查失败：新生成的人工审核工作表必须保持空映射清单。"
}
if (-not $bundle.source_model.sha256) {
    throw "安全检查失败：源 MJCF SHA-256 缺失。"
}

Write-Host ""
Write-Host "审核材料生成完成。"
Write-Host "源 body 数量：$($bundle.source_body_count)"
Write-Host "MHR 目标关节数量：$($bundle.target_rig.joint_count)"
Write-Host "映射数量：$($bundle.mappings.Count)（必须人工审核后填写）"
Write-Host "源模型 SHA-256：$($bundle.source_model.sha256)"
Write-Host "工作表：$bundlePath"
Write-Warning "该文件仅是待人工审核工作表，不代表已建立解剖映射或完成真实动作验证。"
