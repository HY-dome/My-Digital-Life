import { describe, expect, it } from "vitest";
import { stepHumanJointDynamics, type HumanJointDynamicsParameters } from "./human-joint-dynamics";

const parameters: HumanJointDynamicsParameters = { moment_of_inertia_kg_m2: 2,
  rotational_damping_newton_meter_seconds_per_radian: 0, minimum_angle_radians: -1, maximum_angle_radians: 1 };

describe("sandbox single-DOF joint dynamics", () => {
  it("integrates torque into angular acceleration, velocity, and angle", () => {
    const result = stepHumanJointDynamics(parameters, { angle_radians: 0, angular_velocity_radians_per_second: 0 },
      { muscle_torque_newton_meters: 4, elapsed_seconds: 0.01 });
    expect(result.angular_acceleration_radians_per_second_squared).toBe(2);
    expect(result.next_state.angular_velocity_radians_per_second).toBeCloseTo(0.02, 12);
    expect(result.next_state.angle_radians).toBeCloseTo(0.0002, 12);
    expect(result.constraint_applied).toBe("none");
  });

  it("applies rotational damping opposite to angular velocity", () => {
    const result = stepHumanJointDynamics({ ...parameters, rotational_damping_newton_meter_seconds_per_radian: 3 },
      { angle_radians: 0, angular_velocity_radians_per_second: 2 },
      { muscle_torque_newton_meters: 0, elapsed_seconds: 0.01 });
    expect(result.damping_torque_newton_meters).toBe(-6);
    expect(result.next_state.angular_velocity_radians_per_second).toBeCloseTo(1.97, 12);
  });

  it("combines caller-supplied gravity and external torques without inferring them", () => {
    const result = stepHumanJointDynamics(parameters, { angle_radians: 0, angular_velocity_radians_per_second: 0 },
      { muscle_torque_newton_meters: 1, external_torque_newton_meters: 2, gravity_torque_newton_meters: -1, elapsed_seconds: 0.01 });
    expect(result.applied_torque_newton_meters).toBe(2);
    expect(result.next_state.angular_velocity_radians_per_second).toBeCloseTo(0.01, 12);
  });

  it("clamps angle at hard limits and removes outward velocity", () => {
    const high = stepHumanJointDynamics(parameters, { angle_radians: 0.99, angular_velocity_radians_per_second: 2 },
      { muscle_torque_newton_meters: 0, elapsed_seconds: 0.01 });
    expect(high.next_state.angle_radians).toBe(1);
    expect(high.next_state.angular_velocity_radians_per_second).toBe(0);
    expect(high.constraint_applied).toBe("maximum_angle");
    const low = stepHumanJointDynamics(parameters, { angle_radians: -0.99, angular_velocity_radians_per_second: -2 },
      { muscle_torque_newton_meters: 0, elapsed_seconds: 0.01 });
    expect(low.next_state.angle_radians).toBe(-1);
    expect(low.next_state.angular_velocity_radians_per_second).toBe(0);
    expect(low.constraint_applied).toBe("minimum_angle");
  });

  it("rejects a step that would emit an angular velocity outside the next-step state bounds", () => {
    expect(() => stepHumanJointDynamics({ ...parameters, moment_of_inertia_kg_m2: 0.00001 },
      { angle_radians: 0, angular_velocity_radians_per_second: 0 },
      { muscle_torque_newton_meters: 10000, elapsed_seconds: 0.05 })).toThrow(/预测关节角速度/);
  });

  it("rejects invalid inertia, limits, states, and time steps", () => {
    expect(() => stepHumanJointDynamics({ ...parameters, moment_of_inertia_kg_m2: 0 },
      { angle_radians: 0, angular_velocity_radians_per_second: 0 }, { muscle_torque_newton_meters: 1, elapsed_seconds: 0.01 })).toThrow(/转动惯量/);
    expect(() => stepHumanJointDynamics({ ...parameters, minimum_angle_radians: 1 },
      { angle_radians: 0, angular_velocity_radians_per_second: 0 }, { muscle_torque_newton_meters: 1, elapsed_seconds: 0.01 })).toThrow(/最小角度/);
    expect(() => stepHumanJointDynamics(parameters, { angle_radians: 2, angular_velocity_radians_per_second: 0 },
      { muscle_torque_newton_meters: 1, elapsed_seconds: 0.01 })).toThrow(/超出配置约束/);
    expect(() => stepHumanJointDynamics(parameters, { angle_radians: 0, angular_velocity_radians_per_second: 0 },
      { muscle_torque_newton_meters: 1, elapsed_seconds: 0 })).toThrow(/时间步长/);
  });
});