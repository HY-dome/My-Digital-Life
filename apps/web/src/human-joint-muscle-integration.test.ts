import { describe, expect, it } from "vitest";
import { advanceJointFromMuscleTorque } from "./human-joint-muscle-integration";
import type { JointMuscleTorqueResult } from "./human-joint-muscle-torque";

const muscleTorque: JointMuscleTorqueResult = { joint_id: "elbow", net_torque_newton_meters: 4,
  positive_torque_newton_meters: 5, negative_torque_newton_meters: -1, contributions: [],
  model_status: "sandbox_estimate", assumptions: ["fixture"] };

describe("muscle torque to joint dynamics integration", () => {
  it("feeds the net muscle torque into the rotational joint solver", () => {
    const result = advanceJointFromMuscleTorque(muscleTorque, { moment_of_inertia_kg_m2: 2,
      rotational_damping_newton_meter_seconds_per_radian: 0, minimum_angle_radians: -1, maximum_angle_radians: 1 },
    { angle_radians: 0, angular_velocity_radians_per_second: 0 }, { elapsed_seconds: 0.01 });
    expect(result.muscle_torque_newton_meters).toBe(4);
    expect(result.dynamics.angular_acceleration_radians_per_second_squared).toBe(2);
    expect(result.dynamics.next_state.angle_radians).toBeCloseTo(0.0002, 12);
  });
});