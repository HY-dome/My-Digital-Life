import type { MhrDeformRequest, MhrDeformResponse } from "./mhr-deform-client";
import type { MhrPoseParameter } from "./mhr-pose-influence";
import type { RigSkeleton } from "./rig-retargeter";
import {
  measureMhrPoseRoundTrip,
  solveMhrPoseParametersFromRigPose,
  type MhrPoseRoundTripMetrics,
  type MhrPoseSolveOptions,
  type MhrPoseSolveResult
} from "./mhr-pose-inverse-solver";

export type MhrPoseFitThresholds = {
  residual_rms: number;
  residual_max: number;
  position_rms_m: number;
  position_max_m: number;
  rotation_max_degrees: number;
  scale_max_abs: number;
};

export const DEFAULT_MHR_POSE_FIT_THRESHOLDS: MhrPoseFitThresholds = Object.freeze({
  residual_rms: 0.01,
  residual_max: 0.05,
  position_rms_m: 0.005,
  position_max_m: 0.02,
  rotation_max_degrees: 2,
  scale_max_abs: 0.01
});

export type MhrMeshDeformationReport = {
  status: "baseline_missing" | "vertex_count_mismatch" | "not_deformed" | "observed";
  vertex_count: number;
  displacement_rms_m: number | null;
  displacement_max_m: number | null;
  minimum_rms_threshold_m: number;
  verification: "not_performed" | "measured_from_encoded_mesh_vertices";
  note: string;
};

export type MhrPoseReadbackFit = {
  verdict: "fit_accepted" | "fit_rejected";
  reasons: string[];
  thresholds: MhrPoseFitThresholds;
};

export type MhrMeshTransactionStatus =
  | "not_started"
  | "snapshot_failed"
  | "candidate_received"
  | "candidate_applied"
  | "committed"
  | "rolled_back"
  | "rollback_failed"
  | "commit_failed";

export type MhrMeshTransactionReport = {
  status: MhrMeshTransactionStatus;
  snapshot_captured: boolean;
  candidate_apply_attempted: boolean;
  committed: boolean;
  rolled_back: boolean;
  rollback_error: string | null;
};

export type MhrMeshTransaction = {
  captureSnapshot?: () => unknown | Promise<unknown>;
  applyCandidate?: (response: MhrDeformResponse, snapshot: unknown) => void | Promise<void>;
  commitCandidate?: (response: MhrDeformResponse, snapshot: unknown) => void | Promise<void>;
  rollbackCandidate?: (snapshot: unknown, cause: unknown) => void | Promise<void>;
};

export type MhrSimulationPoseRejectionCode =
  | "solve_not_converged"
  | "solve_fit_rejected"
  | "readback_fit_rejected"
  | "mesh_deformation_rejected"
  | "mesh_snapshot_failed"
  | "mesh_apply_failed"
  | "mesh_rollback_failed"
  | "stale_response_after_stop";

export class MhrPoseFitRejectedError extends Error {
  readonly code: MhrSimulationPoseRejectionCode;
  readonly solve: MhrPoseSolveResult | null;
  readonly readback: MhrPoseRoundTripMetrics | null;
  readonly reasons: string[];
  meshTransaction: MhrMeshTransactionReport | null = null;

  constructor(
    code: MhrSimulationPoseRejectionCode,
    message: string,
    solve: MhrPoseSolveResult | null,
    readback: MhrPoseRoundTripMetrics | null,
    reasons: string[]
  ) {
    super(message);
    this.name = "MhrPoseFitRejectedError";
    this.code = code;
    this.solve = solve;
    this.readback = readback;
    this.reasons = reasons;
  }
}

export class MhrMeshRollbackError extends MhrPoseFitRejectedError {
  readonly originalError: unknown;
  readonly rollbackError: unknown;

  constructor(originalError: unknown, rollbackError: unknown, solve: MhrPoseSolveResult | null = null) {
    const originalMessage = originalError instanceof Error ? originalError.message : String(originalError);
    const rollbackMessage = rollbackError instanceof Error ? rollbackError.message : String(rollbackError);
    super(
      "mesh_rollback_failed",
      `MHR 候选网格未通过验收且回滚失败：原始拒绝=${originalMessage}；回滚错误=${rollbackMessage}`,
      solve,
      originalError instanceof MhrPoseFitRejectedError ? originalError.readback : null,
      ["mesh_rollback_failed"]
    );
    this.name = "MhrMeshRollbackError";
    this.originalError = originalError;
    this.rollbackError = rollbackError;
  }
}

export type MhrSimulationPoseBridgeResult = {
  solve: MhrPoseSolveResult;
  roundTrip: MhrPoseRoundTripMetrics;
  readbackFit: MhrPoseReadbackFit;
  meshDeformation: MhrMeshDeformationReport;
  request: MhrDeformRequest;
  response: MhrDeformResponse;
  thresholds: MhrPoseFitThresholds;
  meshTransaction: MhrMeshTransactionReport;
  verification_scope: "rig_readback_and_optional_mesh_displacement";
  motion_verification: "not_performed";
};

function abortError(): DOMException {
  return new DOMException("MHR simulation pose request aborted", "AbortError");
}

function resolveThresholds(override?: Partial<MhrPoseFitThresholds>): MhrPoseFitThresholds {
  const resolved = { ...DEFAULT_MHR_POSE_FIT_THRESHOLDS };
  if (override === undefined) return resolved;
  if (!override || typeof override !== "object" || Array.isArray(override)) {
    throw new Error("MHR pose fit thresholds must be an object");
  }
  for (const [key, value] of Object.entries(override)) {
    if (!(key in resolved)) throw new Error(`Unknown MHR pose fit threshold: ${key}`);
    if (typeof value !== "number" || !Number.isFinite(value) || value <= 0) {
      throw new Error(`MHR pose fit threshold ${key} must be a positive finite number`);
    }
    resolved[key as keyof MhrPoseFitThresholds] = value;
  }
  return resolved;
}

function decodeMhrVertices(response: MhrDeformResponse): Float32Array {
  if (response.coordinate_units !== "meters" || response.components_per_vertex !== 3 ||
      response.encoding !== "base64-float32-little-endian" ||
      !Number.isSafeInteger(response.vertex_count) || response.vertex_count <= 0 ||
      typeof response.vertices !== "string" || !response.vertices) {
    throw new Error("MHR mesh response has invalid vertex metadata");
  }
  const binary = atob(response.vertices);
  const expectedBytes = response.vertex_count * 3 * Float32Array.BYTES_PER_ELEMENT;
  if (!Number.isSafeInteger(expectedBytes) || binary.length !== expectedBytes) {
    throw new Error("MHR mesh response byte length does not match its vertex count");
  }
  const view = new DataView(new ArrayBuffer(binary.length));
  for (let index = 0; index < binary.length; index += 1) {
    view.setUint8(index, binary.charCodeAt(index));
  }
  const vertices = new Float32Array(response.vertex_count * 3);
  for (let index = 0; index < vertices.length; index += 1) {
    const value = view.getFloat32(index * 4, true);
    if (!Number.isFinite(value)) throw new Error("MHR mesh response contains a non-finite vertex");
    vertices[index] = value;
  }
  return vertices;
}

export function measureMhrMeshDeformation(input: {
  response: MhrDeformResponse;
  baselineVertices?: Float32Array | ArrayLike<number> | null;
  minimumRmsM?: number;
}): MhrMeshDeformationReport {
  const minimumRmsM = input.minimumRmsM ?? 1e-6;
  if (!Number.isFinite(minimumRmsM) || minimumRmsM <= 0) {
    throw new Error("MHR mesh deformation threshold must be a positive finite number");
  }
  if (!input.baselineVertices) {
    return {
      status: "baseline_missing",
      vertex_count: input.response.vertex_count,
      displacement_rms_m: null,
      displacement_max_m: null,
      minimum_rms_threshold_m: minimumRmsM,
      verification: "not_performed",
      note: "未提供变形前顶点基线，不能证明网格已按目标姿态发生位移。"
    };
  }
  const current = decodeMhrVertices(input.response);
  const baseline = input.baselineVertices instanceof Float32Array
    ? input.baselineVertices
    : Float32Array.from(input.baselineVertices);
  if (baseline.length !== current.length ||
      current.length !== input.response.vertex_count * 3 ||
      !baseline.every(Number.isFinite)) {
    return {
      status: "vertex_count_mismatch",
      vertex_count: input.response.vertex_count,
      displacement_rms_m: null,
      displacement_max_m: null,
      minimum_rms_threshold_m: minimumRmsM,
      verification: "not_performed",
      note: "变形响应顶点数量、分量长度或基线数值无效，无法建立逐顶点对应关系。"
    };
  }
  let squaredSum = 0;
  let maximum = 0;
  for (let index = 0; index < current.length; index += 3) {
    const dx = current[index] - baseline[index];
    const dy = current[index + 1] - baseline[index + 1];
    const dz = current[index + 2] - baseline[index + 2];
    const squaredDistance = dx * dx + dy * dy + dz * dz;
    if (!Number.isFinite(squaredDistance)) {
      throw new Error("MHR mesh displacement calculation overflowed or became non-finite");
    }
    squaredSum += squaredDistance;
    maximum = Math.max(maximum, Math.sqrt(squaredDistance));
  }
  const rms = Math.sqrt(squaredSum / Math.max(1, input.response.vertex_count));
  return {
    status: rms >= minimumRmsM ? "observed" : "not_deformed",
    vertex_count: input.response.vertex_count,
    displacement_rms_m: rms,
    displacement_max_m: maximum,
    minimum_rms_threshold_m: minimumRmsM,
    verification: "measured_from_encoded_mesh_vertices",
    note: rms >= minimumRmsM
      ? "已测量到相对基线的真实顶点位移；这不等于目标姿态或解剖变形正确。"
      : "网格顶点位移低于最小证据阈值，可能是恒等姿态、缓存响应或变形未生效。"
  };
}

function evaluateReadbackFit(
  metrics: MhrPoseRoundTripMetrics,
  thresholds: MhrPoseFitThresholds
): MhrPoseReadbackFit {
  const reasons: string[] = [];
  if (metrics.joint_count !== 127) reasons.push("readback_joint_count_mismatch");
  if (!Number.isFinite(metrics.position_rms_m) || metrics.position_rms_m > thresholds.position_rms_m) {
    reasons.push("readback_position_rms_exceeds_threshold");
  }
  if (!Number.isFinite(metrics.position_max_m) || metrics.position_max_m > thresholds.position_max_m) {
    reasons.push("readback_position_max_exceeds_threshold");
  }
  if (!Number.isFinite(metrics.rotation_max_degrees) || metrics.rotation_max_degrees > thresholds.rotation_max_degrees) {
    reasons.push("readback_rotation_exceeds_threshold");
  }
  if (!Number.isFinite(metrics.scale_max_abs) || metrics.scale_max_abs > thresholds.scale_max_abs) {
    reasons.push("readback_scale_exceeds_threshold");
  }
  return {
    verdict: reasons.length === 0 ? "fit_accepted" : "fit_rejected",
    reasons,
    thresholds: { ...thresholds }
  };
}


function targetRigHasMotion(rest: RigSkeleton, current: RigSkeleton): boolean {
  for (let index = 0; index < rest.joints.length; index += 1) {
    const a = rest.joints[index];
    const b = current.joints[index];
    if (a.position.some((value, axis) => Math.abs(value - b.position[axis]) > 1e-8) ||
        a.scale.some((value, axis) => Math.abs(value - b.scale[axis]) > 1e-8)) {
      return true;
    }
    const aLength = Math.hypot(...a.quaternion);
    const bLength = Math.hypot(...b.quaternion);
    const orientationDot = Math.abs(
      a.quaternion.reduce((sum, value, axis) => sum + value * b.quaternion[axis], 0) /
      Math.max(1e-16, aLength * bLength)
    );
    if (!Number.isFinite(orientationDot) || 1 - Math.min(1, orientationDot) > 1e-8) {
      return true;
    }
  }
  return false;
}

export async function applyMhrSimulationPoseToSurface(input: {
  parameters: MhrPoseParameter[];
  targetRest: RigSkeleton;
  targetCurrent: RigSkeleton;
  baseline: number[];
  identityCoefficients: number[];
  expressionCoefficients: number[];
  options?: MhrPoseSolveOptions;
  thresholds?: Partial<MhrPoseFitThresholds>;
  signal?: AbortSignal;
  baselineVertices?: Float32Array | ArrayLike<number> | null;
  minimumMeshDisplacementRmsM?: number;
  requireMeshDeformationEvidence?: boolean;
  isStale?: () => boolean;
  meshTransaction?: MhrMeshTransaction;
  deform: (request: MhrDeformRequest, options?: { signal?: AbortSignal }) => Promise<MhrDeformResponse | null>;
}): Promise<MhrSimulationPoseBridgeResult> {
  if (!Array.isArray(input.identityCoefficients) || input.identityCoefficients.length !== 45 ||
      !input.identityCoefficients.every(Number.isFinite) ||
      !Array.isArray(input.expressionCoefficients) || input.expressionCoefficients.length !== 72 ||
      !input.expressionCoefficients.every(Number.isFinite)) {
    throw new Error("MHR simulation bridge requires 45 identity and 72 expression coefficients");
  }
  const thresholds = resolveThresholds(input.thresholds);
  const transaction = input.meshTransaction;
  if (transaction?.applyCandidate &&
      (!transaction.rollbackCandidate ||
       (!transaction.captureSnapshot && (!input.baselineVertices || input.baselineVertices.length === 0)))) {
    throw new MhrPoseFitRejectedError(
      "mesh_snapshot_failed",
      "MHR 网格候选事务必须提供可用快照和回滚回调；已阻止变形请求。",
      null, null, ["mesh_transaction_incomplete"]
    );
  }
  if (transaction?.commitCandidate && !transaction.applyCandidate) {
    throw new MhrPoseFitRejectedError(
      "mesh_apply_failed",
      "MHR 网格提交回调不能脱离候选应用回调单独使用。",
      null, null, ["mesh_commit_without_candidate"]
    );
  }
  if (input.signal?.aborted) throw abortError();
  if (input.isStale?.()) {
    throw new MhrPoseFitRejectedError("stale_response_after_stop",
      "MHR simulation pose request was stopped before the solver ran",
      null, null, ["request_stopped_before_solve"]);
  }

  const solve = solveMhrPoseParametersFromRigPose({
    parameters: input.parameters,
    targetRest: input.targetRest,
    targetCurrent: input.targetCurrent,
    baseline: input.baseline,
    options: input.options
  });
  if (!solve.converged) {
    throw new MhrPoseFitRejectedError(
      "solve_not_converged",
      `MHR pose inverse solver did not converge within ${solve.iterations} iterations`,
      solve, null, ["numeric_iteration_not_converged"]
    );
  }
  if (!Number.isFinite(solve.residual_rms) || solve.residual_rms > thresholds.residual_rms ||
      !Number.isFinite(solve.residual_max) || solve.residual_max > thresholds.residual_max) {
    throw new MhrPoseFitRejectedError(
      "solve_fit_rejected",
      "MHR pose channel-space residual exceeded the configured engineering gate",
      solve, null, ["solve_residual_exceeds_threshold"]
    );
  }

  const request: MhrDeformRequest = {
    identity_coeffs: [...input.identityCoefficients],
    model_parameters: [...solve.model_parameters],
    face_expr_coeffs: [...input.expressionCoefficients]
  };

  let snapshot: unknown = null;
  let snapshotCaptured = false;
  let candidateApplyAttempted = false;
  let committed = false;
  let rolledBack = false;
  let rollbackErrorMessage: string | null = null;
  let transactionStatus: MhrMeshTransactionStatus = "not_started";
  const transactionReport = (): MhrMeshTransactionReport => ({
    status: transactionStatus,
    snapshot_captured: snapshotCaptured,
    candidate_apply_attempted: candidateApplyAttempted,
    committed,
    rolled_back: rolledBack,
    rollback_error: rollbackErrorMessage
  });

  try {
    if (transaction?.captureSnapshot) {
      try {
        snapshot = await transaction.captureSnapshot();
        if (snapshot === null || snapshot === undefined) {
          throw new Error("MHR snapshot callback returned no restorable snapshot");
        }
        snapshotCaptured = true;
      } catch (error) {
        transactionStatus = "snapshot_failed";
        const rejection = new MhrPoseFitRejectedError(
          "mesh_snapshot_failed",
          `MHR 变形前网格快照失败，已阻止候选变形：${error instanceof Error ? error.message : String(error)}`,
          solve, null, ["mesh_snapshot_failed"]
        );
        rejection.meshTransaction = transactionReport();
        throw rejection;
      }
    } else if (input.baselineVertices) {
      snapshot = input.baselineVertices instanceof Float32Array
        ? input.baselineVertices.slice()
        : Float32Array.from(input.baselineVertices);
      snapshotCaptured = true;
    }

    if (input.signal?.aborted) throw abortError();
    if (input.isStale?.()) {
      throw new MhrPoseFitRejectedError("stale_response_after_stop",
        "MHR simulation pose request was superseded before deformation",
        solve, null, ["stale_response_before_deform"]);
    }

    const response = await input.deform(request, { signal: input.signal });
    if (input.signal?.aborted) throw abortError();
    if (input.isStale?.()) {
      throw new MhrPoseFitRejectedError("stale_response_after_stop",
        "MHR deform response arrived after the request was stopped or superseded and was discarded",
        solve, null, ["stale_response_after_stop"]);
    }
    if (!response) {
      throw new MhrPoseFitRejectedError(
        "mesh_deformation_rejected",
        "MHR surface did not accept the simulated pose or returned no mesh response",
        solve, null, ["deform_request_failed"]
      );
    }
    transactionStatus = "candidate_received";

    let meshDeformation: MhrMeshDeformationReport;
    try {
      meshDeformation = measureMhrMeshDeformation({
        response,
        baselineVertices: input.baselineVertices ??
          (snapshot instanceof Float32Array ? snapshot : null),
        minimumRmsM: input.minimumMeshDisplacementRmsM
      });
    } catch (error) {
      throw new MhrPoseFitRejectedError(
        "mesh_deformation_rejected",
        error instanceof Error ? error.message : "MHR mesh payload could not be measured",
        solve, null, ["mesh_decode_failed"]
      );
    }
    const meshEvidenceRequired = targetRigHasMotion(input.targetRest, input.targetCurrent) &&
      input.requireMeshDeformationEvidence !== false;
    if (meshEvidenceRequired && meshDeformation.status !== "observed") {
      throw new MhrPoseFitRejectedError(
        "mesh_deformation_rejected",
        `MHR mesh deformation evidence rejected: ${meshDeformation.status}`,
        solve, null, [meshDeformation.status]
      );
    }

    if (input.signal?.aborted) throw abortError();
    if (input.isStale?.()) {
      throw new MhrPoseFitRejectedError("stale_response_after_stop",
        "MHR candidate became stale before skeleton readback and was discarded",
        solve, null, ["stale_response_after_stop"]);
    }

    let roundTrip: MhrPoseRoundTripMetrics;
    try {
      roundTrip = measureMhrPoseRoundTrip(input.targetCurrent, response.skeleton);
    } catch (error) {
      throw new MhrPoseFitRejectedError(
        "readback_fit_rejected",
        error instanceof Error ? error.message : "MHR skeleton readback could not be measured",
        solve, null, ["readback_measurement_failed"]
      );
    }
    const readbackFit = evaluateReadbackFit(roundTrip, thresholds);
    if (readbackFit.verdict !== "fit_accepted") {
      throw new MhrPoseFitRejectedError(
        "readback_fit_rejected",
        `MHR pose readback rejected: ${readbackFit.reasons.join(", ")}`,
        solve, roundTrip, readbackFit.reasons
      );
    }

    if (input.signal?.aborted) throw abortError();
    if (input.isStale?.()) {
      throw new MhrPoseFitRejectedError("stale_response_after_stop",
        "MHR candidate became stale before commit and was discarded",
        solve, roundTrip, ["stale_response_after_stop"]);
    }

    // Do not touch the visible surface until the independent skeleton readback gate passes.
    if (transaction?.applyCandidate) {
      candidateApplyAttempted = true;
      try {
        await transaction.applyCandidate(response, snapshot);
        transactionStatus = "candidate_applied";
      } catch (error) {
        throw new MhrPoseFitRejectedError(
          "mesh_apply_failed",
          `MHR 候选网格应用失败：${error instanceof Error ? error.message : String(error)}`,
          solve, roundTrip, ["mesh_apply_failed"]
        );
      }
    }

    if (input.signal?.aborted) throw abortError();
    if (input.isStale?.()) {
      throw new MhrPoseFitRejectedError("stale_response_after_stop",
        "MHR candidate became stale before commit and was discarded",
        solve, roundTrip, ["stale_response_after_stop"]);
    }

    if (transaction?.commitCandidate) {
      try {
        await transaction.commitCandidate(response, snapshot);
      } catch (error) {
        transactionStatus = "commit_failed";
        throw new MhrPoseFitRejectedError(
          "mesh_apply_failed",
          `MHR 候选网格提交失败：${error instanceof Error ? error.message : String(error)}`,
          solve, roundTrip, ["mesh_commit_failed"]
        );
      }
    }
    committed = Boolean(transaction?.applyCandidate || transaction?.commitCandidate);
    transactionStatus = committed ? "committed" : "not_started";

    return {
      solve, roundTrip, readbackFit, meshDeformation, request, response,
      thresholds, meshTransaction: transactionReport(),
      verification_scope: "rig_readback_and_optional_mesh_displacement",
      motion_verification: "not_performed"
    };
  } catch (error) {
    const rollback = transaction?.rollbackCandidate;
    if (candidateApplyAttempted && !committed && rollback) {
      try {
        await rollback(snapshot, error);
        rolledBack = true;
        transactionStatus = "rolled_back";
      } catch (rollbackCause) {
        rollbackErrorMessage = rollbackCause instanceof Error
          ? rollbackCause.message
          : String(rollbackCause);
        transactionStatus = "rollback_failed";
        const severe = new MhrMeshRollbackError(error, rollbackCause, solve);
        severe.meshTransaction = transactionReport();
        throw severe;
      }
    }
    if (error instanceof MhrPoseFitRejectedError) {
      error.meshTransaction = transactionReport();
    }
    throw error;
  }
}
