import { describe, expect, it } from "vitest";
import { buildBodyActionPlanPayload, parseTorqueAxis } from "./MuscleControlPanel";

describe("muscle torque axis input", () => {
  it("parses a finite three-dimensional axis", () => {
    expect(parseTorqueAxis("0, 0, 1")).toEqual([0, 0, 1]);
    expect(parseTorqueAxis("-0.5, 0.5, 0")).toEqual([-0.5, 0.5, 0]);
  });

  it("rejects malformed, zero and unbounded axes", () => {
    expect(() => parseTorqueAxis("0,1")).toThrow();
    expect(() => parseTorqueAxis("0,0,0")).toThrow();
    expect(() => parseTorqueAxis("0,0,Infinity")).toThrow();
    expect(() => parseTorqueAxis("0,0,1.1")).toThrow();
  });
});


describe("沙盒身体动作计划请求校验", () => {
  const base = {
    poseRevision: 7,
    profiles: [{ name: "arm_flexor" }, { name: "shoulder_stabilizer" }],
    excitations: { arm_flexor: 0.4, shoulder_stabilizer: 0 },
    deltaSeconds: 0.02,
    steps: 3,
  };

  it("绑定当前姿态版本和已配置肌肉，并保持主人直接指令来源", () => {
    expect(buildBodyActionPlanPayload(base)).toEqual({
      expected_pose_revision: 7,
      excitations: { arm_flexor: 0.4, shoulder_stabilizer: 0 },
      delta_seconds: 0.02,
      steps: 3,
      source: "owner_directed",
    });
  });

  it("将目标与预期进度增量一并绑定到计划请求", () => {
    expect(buildBodyActionPlanPayload({
      ...base,
      goalId: "goal-123",
      goalProgressDelta: 0.15,
    })).toMatchObject({
      goal_id: "goal-123",
      goal_progress_delta: 0.15,
    });
  });

  it("拒绝无效姿态、全零激励、越界时间步和缺失目标增量", () => {
    expect(() => buildBodyActionPlanPayload({ ...base, poseRevision: 0 })).toThrow();
    expect(() => buildBodyActionPlanPayload({ ...base, excitations: { arm_flexor: 0, shoulder_stabilizer: 0 } })).toThrow();
    expect(() => buildBodyActionPlanPayload({ ...base, deltaSeconds: 0.1 })).toThrow();
    expect(() => buildBodyActionPlanPayload({ ...base, goalId: "goal-123" })).toThrow();
  });
});
