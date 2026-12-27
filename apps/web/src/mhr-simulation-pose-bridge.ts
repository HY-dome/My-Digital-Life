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

export type MhrSimulationPoseBridgeResult = {
  solve: MhrPoseSolveResult;
  roundTrip: MhrPoseRoundTripMetrics;
  request: MhrDeformRequest;
  response: MhrDeformResponse;
};

/**
 * Convert an explicitly retargeted 127-joint local rig pose into bounded MHR
 * coefficients, execute one real deform callback, and measure the returned rig.
 * The callback must be the live MHR surface deform method for a real model round-trip.
 */
export async function applyMhrSimulationPoseToSurface(input: {
  parameters: MhrPoseParameter[];
  targetRest: RigSkeleton;
  targetCurrent: RigSkeleton;
  baseline: number[];
  identityCoefficients: number[];
  expressionCoefficients: number[];
  options?: MhrPoseSolveOptions;
  signal?: AbortSignal;
  deform: (request: MhrDeformRequest, options?: { signal?: AbortSignal }) => Promise<MhrDeformResponse | null>;
}): Promise<MhrSimulationPoseBridgeResult> {
  if (!Array.isArray(input.identityCoefficients) || input.identityCoefficients.length !== 45 ||
      !input.identityCoefficients.every(Number.isFinite) ||
      !Array.isArray(input.expressionCoefficients) || input.expressionCoefficients.length !== 72 ||
      !input.expressionCoefficients.every(Number.isFinite)) {
    throw new Error("MHR simulation bridge requires 45 identity and 72 expression coefficients");
  }
  if (input.signal?.aborted) throw new DOMException("MHR simulation pose request aborted", "AbortError");
  const solve = solveMhrPoseParametersFromRigPose({
    parameters: input.parameters,
    targetRest: input.targetRest,
    targetCurrent: input.targetCurrent,
    baseline: input.baseline,
    options: input.options
  });
  if (!solve.converged) {
    throw new Error(`MHR pose inverse solver did not converge within ${solve.iterations} iterations`);
  }
  const request: MhrDeformRequest = {
    identity_coeffs: [...input.identityCoefficients],
    model_parameters: [...solve.model_parameters],
    face_expr_coeffs: [...input.expressionCoefficients]
  };
  const response = await input.deform(request, { signal: input.signal });
  if (input.signal?.aborted) throw new DOMException("MHR simulation pose request aborted", "AbortError");
  if (!response) throw new Error("MHR surface did not accept the simulated pose");
  const roundTrip = measureMhrPoseRoundTrip(input.targetCurrent, response.skeleton);
  return { solve, roundTrip, request, response };
}
