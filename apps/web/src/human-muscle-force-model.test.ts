import { describe, expect, it } from "vitest";
import { evaluateHillMuscleForce, type HillMuscleParameters } from "./human-muscle-force-model";

const parameters: HillMuscleParameters = { maximum_isometric_force_newtons: 1000, optimal_fiber_length_m: 0.1,
  active_length_width: 0.5, passive_slack_length_ratio: 1.05, passive_stiffness: 3,
  maximum_eccentric_force_ratio: 1.4, eccentric_saturation_velocity_ratio: 1,
  concentric_hill_shape: 0.25, pennation_angle_radians: 0.2, tendon_force_transmission: 0.9 };

describe("sandbox Hill-type muscle force approximation", () => {
  it("returns maximum active isometric force near optimal length with full activation", () => {
    const result = evaluateHillMuscleForce(parameters, { activation: 1, normalized_fiber_length: 1, normalized_shortening_velocity: 0 });
    expect(result.active_force_newtons).toBeCloseTo(1000, 8);
    expect(result.passive_force_newtons).toBe(0);
    expect(result.tendon_force_newtons).toBeCloseTo(1000 * Math.cos(0.2) * 0.9, 8);
    expect(result.model_status).toBe("sandbox_estimate");
  });

  it("reduces active force with zero activation and non-optimal fiber length", () => {
    const result = evaluateHillMuscleForce(parameters, { activation: 0, normalized_fiber_length: 1.5, normalized_shortening_velocity: 0 });
    expect(result.active_force_newtons).toBe(0);
    expect(result.passive_force_newtons).toBeGreaterThan(0);
  });

  it("models concentric shortening as lower force and eccentric lengthening as higher force", () => {
    const concentric = evaluateHillMuscleForce(parameters, { activation: 1, normalized_fiber_length: 1, normalized_shortening_velocity: 0.5 });
    const isometric = evaluateHillMuscleForce(parameters, { activation: 1, normalized_fiber_length: 1, normalized_shortening_velocity: 0 });
    const eccentric = evaluateHillMuscleForce(parameters, { activation: 1, normalized_fiber_length: 1, normalized_shortening_velocity: -1 });
    expect(concentric.active_force_newtons).toBeLessThan(isometric.active_force_newtons);
    expect(eccentric.active_force_newtons).toBeGreaterThan(isometric.active_force_newtons);
    expect(eccentric.active_force_newtons).toBeCloseTo(1400, 8);
  });

  it("bounds invalid physiological parameters and state inputs", () => {
    expect(() => evaluateHillMuscleForce({ ...parameters, pennation_angle_radians: 2 },
      { activation: 1, normalized_fiber_length: 1, normalized_shortening_velocity: 0 })).toThrow(/羽状角/);
    expect(() => evaluateHillMuscleForce(parameters,
      { activation: 1.1, normalized_fiber_length: 1, normalized_shortening_velocity: 0 })).toThrow(/神经激活比例/);
    expect(() => evaluateHillMuscleForce(parameters,
      { activation: 1, normalized_fiber_length: Number.NaN, normalized_shortening_velocity: 0 })).toThrow(/归一化肌纤维长度/);
  });
});