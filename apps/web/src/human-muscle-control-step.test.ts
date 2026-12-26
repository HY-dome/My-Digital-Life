import { describe, expect, it } from "vitest";
import type { MuscleCoordinationResult } from "./human-muscle-coordination";
import { advanceCoordinatedMuscleActivations } from "./human-muscle-control-step";

const coordination: MuscleCoordinationResult = { excitation_targets: [
  { muscle_id: "flexor", excitation: 1, estimated_torque_by_joint: [{ joint_id: "elbow", torque_newton_meters: 10 }] },
  { muscle_id: "extensor", excitation: 0, estimated_torque_by_joint: [{ joint_id: "elbow", torque_newton_meters: 0 }] }
], joint_residuals: [{ joint_id: "elbow", desired_torque_newton_meters: 10, estimated_torque_newton_meters: 10, residual_newton_meters: 0 }],
objective_value: 0, iterations: 10, model_status: "sandbox_estimate", assumptions: ["fixture"] };

describe("coordinated muscle activation simulation step", () => {
  it("advances each muscle toward its coordinated excitation target", () => {
    const result = advanceCoordinatedMuscleActivations(coordination, [
      { muscle_id: "flexor", activation: 0, parameters: { activation_time_constant_seconds: 0.04, deactivation_time_constant_seconds: 0.06 } },
      { muscle_id: "extensor", activation: 1, parameters: { activation_time_constant_seconds: 0.04, deactivation_time_constant_seconds: 0.06 } }
    ], 0.04);
    expect(result[0].next_activation).toBeCloseTo(1 - Math.exp(-1), 12);
    expect(result[1].next_activation).toBeCloseTo(Math.exp(-2 / 3), 12);
  });

  it("rejects missing states, duplicate ids, and mismatched coordination results", () => {
    expect(() => advanceCoordinatedMuscleActivations(coordination, [], 0.01)).toThrow(/数量不一致/);
    expect(() => advanceCoordinatedMuscleActivations(coordination, [
      { muscle_id: "flexor", activation: 0, parameters: { activation_time_constant_seconds: 0.04, deactivation_time_constant_seconds: 0.06 } },
      { muscle_id: "flexor", activation: 0, parameters: { activation_time_constant_seconds: 0.04, deactivation_time_constant_seconds: 0.06 } }
    ], 0.01)).toThrow(/不能为空或重复/);
    expect(() => advanceCoordinatedMuscleActivations({ ...coordination, excitation_targets: [] }, [
      { muscle_id: "flexor", activation: 0, parameters: { activation_time_constant_seconds: 0.04, deactivation_time_constant_seconds: 0.06 } },
      { muscle_id: "extensor", activation: 0, parameters: { activation_time_constant_seconds: 0.04, deactivation_time_constant_seconds: 0.06 } }
    ], 0.01)).toThrow(/数量不一致/);
  });
  it("rejects duplicate muscle targets and non-finite or out-of-range excitation", () => {
    expect(() => advanceCoordinatedMuscleActivations({ ...coordination, excitation_targets: [coordination.excitation_targets[0], coordination.excitation_targets[0]] }, [
      { muscle_id: "flexor", activation: 0, parameters: { activation_time_constant_seconds: 0.04, deactivation_time_constant_seconds: 0.06 } },
      { muscle_id: "extensor", activation: 0, parameters: { activation_time_constant_seconds: 0.04, deactivation_time_constant_seconds: 0.06 } }
    ], 0.01)).toThrow(/不能为空或重复/);
    expect(() => advanceCoordinatedMuscleActivations({ ...coordination, excitation_targets: [{ ...coordination.excitation_targets[0], excitation: 1.2 }] }, [
      { muscle_id: "flexor", activation: 0, parameters: { activation_time_constant_seconds: 0.04, deactivation_time_constant_seconds: 0.06 } },
      { muscle_id: "extensor", activation: 0, parameters: { activation_time_constant_seconds: 0.04, deactivation_time_constant_seconds: 0.06 } }
    ], 0.01)).toThrow(/兴奋目标/);
  });
});