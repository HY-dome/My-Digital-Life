[CmdletBinding()]
param(
    [string]$BaseUrl = "http://127.0.0.1:8892",
    [int]$ReadyTimeoutSeconds = 180,
    [string]$ReportPath = (Join-Path $env:TEMP "My-Digital-Life-MHR-http-acceptance.json")
)
$ErrorActionPreference = "Stop"
$BaseUrl = $BaseUrl.TrimEnd("/")
if ($ReadyTimeoutSeconds -lt 1 -or $ReadyTimeoutSeconds -gt 900) { throw "ReadyTimeoutSeconds must be between 1 and 900." }

function Assert-Condition {
    param([bool]$Condition, [string]$Message)
    if (-not $Condition) { throw $Message }
}
function Get-Sha256Hex {
    param([byte[]]$Bytes)
    $sha = [System.Security.Cryptography.SHA256]::Create()
    try { return ([Convert]::ToHexString($sha.ComputeHash($Bytes))).ToLowerInvariant() }
    finally { $sha.Dispose() }
}

Write-Host "[1/5] Waiting for real MHR Runtime readiness: $BaseUrl/health"
$deadline = [DateTimeOffset]::UtcNow.AddSeconds($ReadyTimeoutSeconds)
$health = $null
do {
    try {
        $health = Invoke-RestMethod -Method Get -Uri "$BaseUrl/health" -TimeoutSec 5
        if ($health.status -eq "ready" -and $health.ready -eq $true) { break }
    }
    catch { $health = $null }
    Start-Sleep -Seconds 2
} while ([DateTimeOffset]::UtcNow -lt $deadline)
Assert-Condition ($null -ne $health -and $health.status -eq "ready" -and $health.ready -eq $true) "MHR Runtime did not become ready within $ReadyTimeoutSeconds seconds. Check docker compose logs mhr-runtime and the mounted MHR assets."
Assert-Condition ([int]$health.joint_count -eq 127) "Runtime health did not report the expected 127-joint rig."
Assert-Condition ([int]$health.vertex_count -gt 0) "Runtime health reported no mesh vertices."
Assert-Condition ([int]$health.triangle_count -gt 0) "Runtime health reported no mesh triangles."

Write-Host "[2/5] Checking asset-derived metadata"
$metadata = Invoke-RestMethod -Method Get -Uri "$BaseUrl/api/v1/metadata" -TimeoutSec 30
Assert-Condition ($metadata.model_family -eq "MHR v1.2.2") "Unexpected MHR model family."
Assert-Condition ([int]$metadata.identity_coefficient_count -eq 45) "Expected 45 identity coefficients."
Assert-Condition ([int]$metadata.model_parameter_count -eq 204) "Expected 204 pose parameters."
Assert-Condition ([int]$metadata.face_expression_count -eq 72) "Expected 72 facial expression coefficients."
Assert-Condition ($metadata.pose_metadata_available -eq $true -and $metadata.pose_parameters.Count -eq 204) "Asset-derived pose metadata is unavailable or incomplete."
Assert-Condition ($metadata.rig_skeleton_available -eq $true -and $metadata.rig_joint_count -eq 127 -and $metadata.rig_joints.Count -eq 127) "Asset-derived 127-joint hierarchy is unavailable or incomplete."
Assert-Condition ($metadata.face_expression_names.Count -eq 72) "Facial expression names are incomplete."

Write-Host "[3/5] Checking native topology"
$topology = Invoke-RestMethod -Method Get -Uri "$BaseUrl/api/v1/topology" -TimeoutSec 60
Assert-Condition ([int]$topology.vertex_count -eq [int]$health.vertex_count) "Topology vertex count differs from health metadata."
Assert-Condition ([int]$topology.triangle_count -eq [int]$health.triangle_count) "Topology triangle count differs from health metadata."
Assert-Condition ([int]$topology.index_count -eq ([int]$topology.triangle_count * 3)) "Topology index count is inconsistent."
Assert-Condition ($topology.encoding -eq "base64-uint32-little-endian") "Unexpected topology encoding."
$topologyBytes = [Convert]::FromBase64String([string]$topology.indices)
Assert-Condition ($topologyBytes.Length -eq ([int]$topology.index_count * 4)) "Topology byte length is inconsistent."
Assert-Condition ([BitConverter]::IsLittleEndian) "This acceptance script requires a little-endian host."
for ($offset = 0; $offset -lt $topologyBytes.Length; $offset += 4) {
    $vertexIndex = [BitConverter]::ToUInt32($topologyBytes, $offset)
    Assert-Condition ($vertexIndex -lt [uint32]$topology.vertex_count) "Topology contains an out-of-range vertex index at byte offset $offset."
}

Write-Host "[4/5] Running a real neutral-pose inference request"
$requestBody = @{
    identity_coeffs = @(for ($i = 0; $i -lt 45; $i++) { 0.0 })
    model_parameters = @(for ($i = 0; $i -lt 204; $i++) { 0.0 })
    face_expr_coeffs = @(for ($i = 0; $i -lt 72; $i++) { 0.0 })
}
$deformJson = $requestBody | ConvertTo-Json -Depth 5 -Compress
$deform = Invoke-RestMethod -Method Post -Uri "$BaseUrl/api/v1/deform" -ContentType "application/json" -Body $deformJson -TimeoutSec 300
Assert-Condition ($deform.coordinate_units -eq "meters") "Deformation response is not expressed in meters."
Assert-Condition ($deform.components_per_vertex -eq 3) "Deformation response does not contain XYZ vertices."
Assert-Condition ($deform.encoding -eq "base64-float32-little-endian") "Unexpected deformation encoding."
Assert-Condition ([int]$deform.vertex_count -eq [int]$topology.vertex_count) "Deformation vertex count differs from native topology."
$vertexBytes = [Convert]::FromBase64String([string]$deform.vertices)
$expectedVertexBytes = [int]$deform.vertex_count * 3 * 4
Assert-Condition ($vertexBytes.Length -eq $expectedVertexBytes) "Deformation vertex byte length is inconsistent."
for ($offset = 0; $offset -lt $vertexBytes.Length; $offset += 4) {
    $value = [BitConverter]::ToSingle($vertexBytes, $offset)
    Assert-Condition ([System.Single]::IsFinite($value)) "Deformation contains a non-finite vertex component at byte offset $offset."
}
Assert-Condition ($deform.skeleton.space -eq "global" -and $deform.skeleton.coordinate_units -eq "meters") "Deformation skeleton coordinate contract is invalid."
Assert-Condition ($deform.skeleton.quaternion_order -eq "xyzw") "Deformation skeleton quaternion order is invalid."
Assert-Condition ([int]$deform.skeleton.joint_count -eq 127 -and $deform.skeleton.joints.Count -eq 127) "Deformation response does not contain 127 joints."

Write-Host "[5/5] Verifying a bounded pose parameter changes the real MHR output"
$poseCandidate = $metadata.pose_parameters | Where-Object {
    $_.bounded -eq $true -and
    $null -ne $_.min -and
    $null -ne $_.max -and
    [double]$_.min -le 0.0 -and
    [double]$_.max -ge 0.0 -and
    $_.joint_influences.Count -gt 0 -and
    ([double]$_.min -lt 0.0 -or [double]$_.max -gt 0.0)
} | Select-Object -First 1
Assert-Condition ($null -ne $poseCandidate) "No asset-bounded pose parameter with joint influence supports a zero-baseline sensitivity probe."
if ([double]$poseCandidate.max -gt 0.0) {
    $poseDelta = [Math]::Min(0.05, [double]$poseCandidate.max)
} else {
    $poseDelta = [Math]::Max(-0.05, [double]$poseCandidate.min)
}
Assert-Condition ([Math]::Abs($poseDelta) -ge 1e-8 -and [Math]::Abs($poseDelta) -lt 1.0) "Selected pose parameter does not permit a numerically valid sensitivity delta."
$poseSensitivityBody = @{
    baseline = $requestBody
    parameter_index = [int]$poseCandidate.index
    delta = [double]$poseDelta
}
$poseSensitivityJson = $poseSensitivityBody | ConvertTo-Json -Depth 8 -Compress
$poseSensitivity = Invoke-RestMethod -Method Post -Uri "$BaseUrl/api/v1/pose-sensitivity" -ContentType "application/json" -Body $poseSensitivityJson -TimeoutSec 300
Assert-Condition ($poseSensitivity.verification -eq "model_response_only_not_anatomical_validation") "Pose sensitivity response has an unexpected verification classification."
Assert-Condition ($poseSensitivity.experiment -eq "single_parameter_finite_difference") "Pose sensitivity response does not describe a single-parameter experiment."
Assert-Condition ([int]$poseSensitivity.response.vertex_count -eq [int]$topology.vertex_count) "Pose sensitivity response vertex count differs from native topology."
Assert-Condition ([int]$poseSensitivity.response.changed_joint_count -gt 0) "The selected pose parameter did not change any reported joint transform."
Assert-Condition ([double]::IsFinite([double]$poseSensitivity.response.vertex_displacement_max_m) -and [double]$poseSensitivity.response.vertex_displacement_max_m -gt 0.0) "The selected pose parameter did not produce a finite non-zero mesh displacement."
Assert-Condition ([double]::IsFinite([double]$poseSensitivity.response.vertex_displacement_rms_m)) "Pose sensitivity RMS displacement is non-finite."

$report = [ordered]@{
    schema_version = "mhr-runtime-http-acceptance-v1"
    generated_at_utc = [DateTimeOffset]::UtcNow.ToString("o")
    base_url = $BaseUrl
    result = "passed"
    model_family = $metadata.model_family
    health = @{ joint_count = [int]$health.joint_count; vertex_count = [int]$health.vertex_count; triangle_count = [int]$health.triangle_count }
    metadata = @{ identity_coefficients = [int]$metadata.identity_coefficient_count; pose_parameters = [int]$metadata.model_parameter_count; face_expression_coefficients = [int]$metadata.face_expression_count; rig_joints = [int]$metadata.rig_joint_count }
    topology = @{ vertex_count = [int]$topology.vertex_count; triangle_count = [int]$topology.triangle_count; sha256 = Get-Sha256Hex -Bytes $topologyBytes }
    neutral_pose_inference = @{ vertex_count = [int]$deform.vertex_count; joint_count = [int]$deform.skeleton.joint_count; vertex_payload_bytes = $vertexBytes.Length; vertex_payload_sha256 = Get-Sha256Hex -Bytes $vertexBytes }
    pose_parameter_sensitivity = @{ parameter_index = [int]$poseCandidate.index; parameter_name = [string]$poseCandidate.name; delta = [double]$poseDelta; changed_joint_count = [int]$poseSensitivity.response.changed_joint_count; vertex_displacement_rms_m = [double]$poseSensitivity.response.vertex_displacement_rms_m; vertex_displacement_max_m = [double]$poseSensitivity.response.vertex_displacement_max_m; verification = [string]$poseSensitivity.verification }
    limitations = @(
        "This report proves HTTP readiness, metadata, topology, neutral-pose inference and one asset-bounded pose-parameter response.",
        "It does not prove browser rendering quality, action semantics, anatomical validity or biomechanical validity."
    )
}
$reportDirectory = Split-Path -Parent $ReportPath
if ($reportDirectory -and -not (Test-Path -LiteralPath $reportDirectory)) { New-Item -ItemType Directory -Path $reportDirectory -Force | Out-Null }
$report | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $ReportPath -Encoding utf8
Write-Host ""
Write-Host "MHR Runtime HTTP acceptance PASSED."
Write-Host "Model: $($metadata.model_family)"
Write-Host "Mesh: $($topology.vertex_count) vertices / $($topology.triangle_count) triangles"
Write-Host "Rig: $($deform.skeleton.joint_count) joints"
Write-Host "Pose parameter: $($poseCandidate.name), changed joints: $($poseSensitivity.response.changed_joint_count)"
Write-Host "Evidence report: $ReportPath"
Write-Host "Note: browser visual and biomechanical acceptance remain separate."
