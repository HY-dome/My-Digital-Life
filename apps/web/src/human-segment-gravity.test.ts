import { describe, expect, it } from "vitest";
import { evaluateWholeBodyGravity } from "./human-segment-gravity";

describe("sandbox whole-body gravity and center of mass", () => {
  it("computes weighted whole-body center of mass and total gravity force", () => {
    const result = evaluateWholeBodyGravity({ gravity_world_m_per_s2: { x: 0, y: -9.81, z: 0 }, segments: [
      { segment_id: "upper", mass_kg: 2, center_of_mass_world_m: { x: 0, y: 2, z: 0 } },
      { segment_id: "lower", mass_kg: 6, center_of_mass_world_m: { x: 0, y: 0, z: 0 } }
    ] });
    expect(result.total_mass_kg).toBe(8);
    expect(result.whole_body_center_of_mass_world_m.y).toBeCloseTo(0.5, 12);
    expect(result.total_gravity_force_newtons.y).toBeCloseTo(-78.48, 12);
  });

  it("computes signed gravity torque from lever arm cross force", () => {
    const result = evaluateWholeBodyGravity({ gravity_world_m_per_s2: { x: 0, y: -10, z: 0 },
      reference_point_world_m: { x: 0, y: 0, z: 0 }, segments: [
        { segment_id: "arm", mass_kg: 2, center_of_mass_world_m: { x: 0.5, y: 0, z: 0 } }
      ] });
    expect(result.segment_results[0].gravity_force_newtons.y).toBe(-20);
    expect(result.total_gravity_torque_about_reference_newton_meters.z).toBe(-10);
  });

  it("translates reference points without changing total mass or center of mass", () => {
    const segments = [{ segment_id: "a", mass_kg: 1, center_of_mass_world_m: { x: 1, y: 0, z: 0 } }];
    const origin = evaluateWholeBodyGravity({ gravity_world_m_per_s2: { x: 0, y: -9.81, z: 0 }, segments });
    const shifted = evaluateWholeBodyGravity({ gravity_world_m_per_s2: { x: 0, y: -9.81, z: 0 }, segments,
      reference_point_world_m: { x: 1, y: 0, z: 0 } });
    expect(shifted.total_mass_kg).toBe(origin.total_mass_kg);
    expect(shifted.whole_body_center_of_mass_world_m.x).toBe(origin.whole_body_center_of_mass_world_m.x);
    expect(shifted.total_gravity_torque_about_reference_newton_meters.z).toBe(0);
  });

  it("rejects missing segments, invalid mass, duplicate ids, and non-finite vectors", () => {
    expect(() => evaluateWholeBodyGravity({ gravity_world_m_per_s2: { x: 0, y: -9.81, z: 0 }, segments: [] })).toThrow(/不能为空/);
    expect(() => evaluateWholeBodyGravity({ gravity_world_m_per_s2: { x: 0, y: -9.81, z: 0 },
      segments: [{ segment_id: "a", mass_kg: 0, center_of_mass_world_m: { x: 0, y: 0, z: 0 } }] })).toThrow(/质量必须/);
    expect(() => evaluateWholeBodyGravity({ gravity_world_m_per_s2: { x: 0, y: -9.81, z: 0 }, segments: [
      { segment_id: "a", mass_kg: 1, center_of_mass_world_m: { x: 0, y: 0, z: 0 } },
      { segment_id: "a", mass_kg: 1, center_of_mass_world_m: { x: 1, y: 0, z: 0 } }
    ] })).toThrow(/不能为空或重复/);
    expect(() => evaluateWholeBodyGravity({ gravity_world_m_per_s2: { x: 0, y: Number.NaN, z: 0 },
      segments: [{ segment_id: "a", mass_kg: 1, center_of_mass_world_m: { x: 0, y: 0, z: 0 } }] })).toThrow(/有限且有界/);
  });
});