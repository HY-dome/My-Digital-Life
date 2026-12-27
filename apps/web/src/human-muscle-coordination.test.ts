import { describe, expect, it } from "vitest";
import { allocateMuscleExcitation, type ReviewedMuscleActuator } from "./human-muscle-coordination";

function actuator(muscle_id: string, maxForce: number, current = 0, arms: ReviewedMuscleActuator["moment_arms"] = []): ReviewedMuscleActuator {
  return { muscle_id, maximum_tendon_force_newtons: maxForce, current_excitation: current, effort_weight: 1, moment_arms: arms };
}
function arm(joint_id: string, signed_moment_arm_m: number): ReviewedMuscleActuator["moment_arms"][number] {
  return { joint_id, signed_moment_arm_m, review_status: "reviewed", source_url: "https://example.org/arm",
    source_title: "测试占位来源", source_license: "测试占位许可", source_evidence: "虚构证据，不代表真实人体数据", reviewer: "test-reviewer" };
}

describe("sandbox multi-joint muscle coordination allocator", () => {
  it("allocates excitation toward a single-joint torque target", () => {
    const result = allocateMuscleExcitation([actuator("agonist", 1000, 0, [arm("elbow", 0.05)])],
      [{ joint_id: "elbow", torque_newton_meters: 20 }]);
    expect(result.excitation_targets[0].excitation).toBeGreaterThan(0.39);
    expect(result.excitation_targets[0].excitation).toBeLessThanOrEqual(1);
    expect(result.joint_residuals[0].estimated_torque_newton_meters).toBeGreaterThan(19);
    expect(result.model_status).toBe("sandbox_estimate");
  });

  it("uses antagonistic muscles to reduce net torque and respects excitation bounds", () => {
    const result = allocateMuscleExcitation([
      actuator("flexor", 1000, 0, [arm("elbow", 0.04)]),
      actuator("extensor", 1000, 0, [arm("elbow", -0.04)])
    ], [{ joint_id: "elbow", torque_newton_meters: 10 }]);
    const byId = new Map(result.excitation_targets.map((item) => [item.muscle_id, item.excitation]));
    expect(byId.get("flexor")).toBeGreaterThan(byId.get("extensor") ?? 0);
    expect([...byId.values()].every((value) => value >= 0 && value <= 1)).toBe(true);
  });

  it("allocates across multiple joints with explicit moment-arm records", () => {
    const result = allocateMuscleExcitation([
      actuator("elbow-muscle", 1000, 0, [arm("elbow", 0.04), arm("shoulder", 0)]),
      actuator("shoulder-muscle", 1000, 0, [arm("elbow", 0), arm("shoulder", 0.05)])
    ], [{ joint_id: "elbow", torque_newton_meters: 8 }, { joint_id: "shoulder", torque_newton_meters: 10 }]);
    expect(result.joint_residuals.every((item) => Math.abs(item.residual_newton_meters) < 0.2)).toBe(true);
  });

  it("rejects missing, duplicate, unreviewed, or unsupported moment-arm evidence", () => {
    expect(() => allocateMuscleExcitation([actuator("m", 1000)], [{ joint_id: "elbow", torque_newton_meters: 2 }])).toThrow(/必须恰有一条/);
    expect(() => allocateMuscleExcitation([actuator("m", 1000, 0, [arm("elbow", 0.03), arm("elbow", 0.04)])],
      [{ joint_id: "elbow", torque_newton_meters: 2 }])).toThrow(/必须恰有一条/);
    expect(() => allocateMuscleExcitation([actuator("m", 1000, 0, [arm("elbow", 0.03)])],
      [{ joint_id: "elbow", torque_newton_meters: 2 }], { iterations: 10.5 })).toThrow(/必须为整数/);
    expect(() => allocateMuscleExcitation([actuator("m", 1000, 0, [{ ...arm("elbow", 0.03), source_url: "" }])],
      [{ joint_id: "elbow", torque_newton_meters: 2 }])).toThrow(/来源证据/);
  });
});