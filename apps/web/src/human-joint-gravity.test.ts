import { describe, expect, it } from "vitest";
import { evaluateGravityTorqueAboutJointAxis } from "./human-joint-gravity";

describe("sandbox gravity torque projection onto a joint axis", () => {
  it("projects the summed segment gravity torque onto the supplied joint axis", () => {
    const result = evaluateGravityTorqueAboutJointAxis({ joint_id: "shoulder",
      joint_origin_world_m: { x: 0, y: 0, z: 0 }, joint_axis_world: { x: 0, y: 0, z: 1 },
      gravity_world_m_per_s2: { x: 0, y: -10, z: 0 },
      segments: [{ segment_id: "arm", mass_kg: 2, center_of_mass_world_m: { x: 0.5, y: 0, z: 0 } }] });
    expect(result.gravity_torque_newton_meters).toBe(-10);
    expect(result.total_mass_kg).toBe(2);
  });

  it("projects zero torque when the joint axis is perpendicular to gravity torque", () => {
    const result = evaluateGravityTorqueAboutJointAxis({ joint_id: "joint",
      joint_origin_world_m: { x: 0, y: 0, z: 0 }, joint_axis_world: { x: 1, y: 0, z: 0 },
      gravity_world_m_per_s2: { x: 0, y: -10, z: 0 },
      segments: [{ segment_id: "arm", mass_kg: 2, center_of_mass_world_m: { x: 0.5, y: 0, z: 0 } }] });
    expect(result.gravity_torque_newton_meters).toBe(0);
  });

  it("rejects non-unit axes and missing joint identifiers", () => {
    const input = { joint_id: "joint", joint_origin_world_m: { x: 0, y: 0, z: 0 },
      joint_axis_world: { x: 0, y: 0, z: 1 }, gravity_world_m_per_s2: { x: 0, y: -9.81, z: 0 },
      segments: [{ segment_id: "arm", mass_kg: 2, center_of_mass_world_m: { x: 0.5, y: 0, z: 0 } }] };
    expect(() => evaluateGravityTorqueAboutJointAxis({ ...input, joint_axis_world: { x: 0, y: 0, z: 0.5 } })).toThrow(/单位向量/);
    expect(() => evaluateGravityTorqueAboutJointAxis({ ...input, joint_id: " " })).toThrow(/关节标识不能为空/);
  });
});