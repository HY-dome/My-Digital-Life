import type { MhrDeformRequest } from "./mhr-deform-client";

export type MhrPoseSensitivityResponse = {
  model_family: string;
  experiment: "single_parameter_finite_difference";
  verification: "model_response_only_not_anatomical_validation";
  parameter: {
    index: number;
    name: string;
    baseline_value: number;
    perturbed_value: number;
    delta: number;
    asset_min: number;
    asset_max: number;
  };
  response: {
    changed_joint_count: number;
    joint_deltas: Array<{
      joint_index: number;
      joint_name: string;
      translation_delta_m: [number, number, number];
      rotation_delta_degrees: number;
      scale_delta: number;
    }>;
    vertex_count: number;
    vertex_displacement_rms_m: number;
    vertex_displacement_max_m: number;
  };
  limitations: string[];
};

export type MhrPoseSensitivityClientOptions = {
  endpoint?: string;
  timeoutMs?: number;
  fetchImpl?: typeof fetch;
};

function finite(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value);
}

function validateResult(value: unknown, expected: { parameterIndex: number; baselineValue: number; delta: number }): MhrPoseSensitivityResponse {
  if (!value || typeof value !== "object") {
    throw new Error("MHR pose sensitivity response must be an object");
  }
  const data = value as Record<string, unknown>;
  const parameter = data.parameter as Record<string, unknown> | undefined;
  const response = data.response as Record<string, unknown> | undefined;
  if (data.experiment !== "single_parameter_finite_difference" ||
      data.verification !== "model_response_only_not_anatomical_validation" ||
      typeof data.model_family !== "string" || !data.model_family.trim() ||
      !parameter || !response || !Array.isArray(data.limitations) ||
      !data.limitations.every((item) => typeof item === "string")) {
    throw new Error("MHR pose sensitivity response has invalid metadata");
  }
  for (const key of ["index", "baseline_value", "perturbed_value", "delta", "asset_min", "asset_max"]) {
    if (!finite(parameter[key])) throw new Error(`MHR pose sensitivity parameter field ${key} is invalid`);
  }
  if (!finite(parameter.index) || !Number.isInteger(parameter.index) || (parameter.index as number) < 0 ||
      (parameter.index as number) > 203 || typeof parameter.name !== "string" ||
      !parameter.name.trim() || (parameter.asset_min as number) > (parameter.asset_max as number) ||
      (parameter.baseline_value as number) < (parameter.asset_min as number) ||
      (parameter.baseline_value as number) > (parameter.asset_max as number) ||
      (parameter.perturbed_value as number) < (parameter.asset_min as number) ||
      (parameter.perturbed_value as number) > (parameter.asset_max as number)) {
    throw new Error("MHR pose sensitivity parameter metadata is inconsistent");
  }
  const tolerance = Math.max(1e-7, Math.abs(expected.baselineValue) * 1e-6);
  if (parameter.index !== expected.parameterIndex ||
      Math.abs((parameter.baseline_value as number) - expected.baselineValue) > tolerance ||
      Math.abs((parameter.delta as number) - expected.delta) > 1e-8 ||
      Math.abs((parameter.perturbed_value as number) - (expected.baselineValue + expected.delta)) > tolerance) {
    throw new Error("MHR pose sensitivity response does not match the requested parameter experiment");
  }
  if (!Array.isArray(response.joint_deltas) || !response.joint_deltas.every((joint) => {
        if (!joint || typeof joint !== "object") return false;
        const item = joint as Record<string, unknown>;
        return finite(item.joint_index) && Number.isInteger(item.joint_index) && item.joint_index >= 0 && item.joint_index < 127 &&
          typeof item.joint_name === "string" && item.joint_name.trim().length > 0 &&
          Array.isArray(item.translation_delta_m) && item.translation_delta_m.length === 3 && item.translation_delta_m.every(finite) &&
          finite(item.rotation_delta_degrees) && item.rotation_delta_degrees >= 0 &&
          finite(item.scale_delta);
      }) || new Set(response.joint_deltas.map((joint) => (joint as Record<string, unknown>).joint_index)).size !== response.joint_deltas.length ||
      !finite(response.changed_joint_count) || !Number.isInteger(response.changed_joint_count) || (response.changed_joint_count as number) < 0 ||
      !finite(response.vertex_count) || !Number.isInteger(response.vertex_count) || (response.vertex_count as number) < 1 ||
      !finite(response.vertex_displacement_rms_m) || (response.vertex_displacement_rms_m as number) < 0 ||
      !finite(response.vertex_displacement_max_m) || (response.vertex_displacement_max_m as number) < 0 ||
      (response.changed_joint_count as number) > 127 ||
      response.joint_deltas.length !== response.changed_joint_count ||
      (response.vertex_displacement_rms_m as number) > (response.vertex_displacement_max_m as number) + 1e-9) {
    throw new Error("MHR pose sensitivity response metrics are invalid");
  }
  return value as MhrPoseSensitivityResponse;
}

/** Explicit, one-shot finite-difference experiment; never changes the live viewport. */
export class MhrPoseSensitivityClient {
  private readonly endpoint: string;
  private readonly timeoutMs: number;
  private readonly fetchImpl: typeof fetch;

  constructor(options: MhrPoseSensitivityClientOptions = {}) {
    this.endpoint = options.endpoint ?? "http://127.0.0.1:8892/api/v1/pose-sensitivity";
    this.timeoutMs = options.timeoutMs ?? 60_000;
    this.fetchImpl = options.fetchImpl ?? ((input, init) => globalThis.fetch(input, init));
    if (!Number.isFinite(this.timeoutMs) || this.timeoutMs <= 0) {
      throw new Error("MHR pose sensitivity timeout must be a positive finite number");
    }
  }

  async run(
    baseline: MhrDeformRequest,
    parameterIndex: number,
    delta: number,
    options: { signal?: AbortSignal } = {}
  ): Promise<MhrPoseSensitivityResponse> {
    if (!Array.isArray(baseline.identity_coeffs) || baseline.identity_coeffs.length !== 45 ||
        !Array.isArray(baseline.model_parameters) || baseline.model_parameters.length !== 204 ||
        !Array.isArray(baseline.face_expr_coeffs) || baseline.face_expr_coeffs.length !== 72 ||
        ![...baseline.identity_coeffs, ...baseline.model_parameters, ...baseline.face_expr_coeffs].every(Number.isFinite)) {
      throw new Error("MHR pose sensitivity baseline has invalid coefficient dimensions or values");
    }
    if (!Number.isInteger(parameterIndex) || parameterIndex < 0 || parameterIndex > 203) {
      throw new Error("MHR pose sensitivity parameter index must be between 0 and 203");
    }
    if (!Number.isFinite(delta) || Math.abs(delta) < 1e-8 || Math.abs(delta) >= 1) {
      throw new Error("MHR pose sensitivity delta magnitude must be at least 1e-8 and less than 1");
    }
    if (options.signal?.aborted) throw new DOMException("MHR pose sensitivity request aborted", "AbortError");

    const controller = new AbortController();
    let timedOut = false;
    const abortFromCaller = () => controller.abort(options.signal?.reason);
    options.signal?.addEventListener("abort", abortFromCaller, { once: true });
    const timeout = setTimeout(() => {
      timedOut = true;
      controller.abort();
    }, this.timeoutMs);
    try {
      const result = await this.fetchImpl(this.endpoint, {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify({ baseline, parameter_index: parameterIndex, delta }),
        signal: controller.signal
      });
      if (!result.ok) {
        const detail = await result.text().catch(() => "");
        throw new Error(`MHR pose sensitivity failed with HTTP ${result.status}${detail ? `: ${detail.slice(0, 300)}` : ""}`);
      }
      const payload = await result.json();
      if (controller.signal.aborted) throw new DOMException("MHR pose sensitivity request aborted", "AbortError");
      return validateResult(payload, {
        parameterIndex,
        baselineValue: baseline.model_parameters[parameterIndex],
        delta
      });
    } catch (error) {
      if (timedOut) throw new Error(`MHR pose sensitivity request timed out after ${this.timeoutMs} ms`);
      throw error;
    } finally {
      clearTimeout(timeout);
      options.signal?.removeEventListener("abort", abortFromCaller);
    }
  }
}
