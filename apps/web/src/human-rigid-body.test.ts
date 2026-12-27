import { describe, expect, it } from "vitest";
import { stepHumanRigidBody, type RigidBodyParameters, type RigidBodyState } from "./human-rigid-body";

const parameters: RigidBodyParameters = { mass_kg: 2, inertia_tensor_world_kg_m2: { xx: 2, xy: 0, xz: 0, yy: 3, yz: 0, zz: 4 } };
const state: RigidBodyState = { position_world_m: { x: 0, y: 0, z: 0 }, velocity_world_m_per_s: { x: 0, y: 0, z: 0 },
  orientation_world: { x: 0, y: 0, z: 0, w: 1 }, angular_velocity_world_rad_per_s: { x: 0, y: 0, z: 0 } };

describe("sandbox free rigid body dynamics", () => {
  it("integrates linear force and translation using semi-implicit Euler", () => {
    const result = stepHumanRigidBody(parameters, state, { force_world_newtons: { x: 4, y: 0, z: 0 },
      torque_world_newton_meters: { x: 0, y: 0, z: 0 }, elapsed_seconds: 0.01 });
    expect(result.linear_acceleration_world_m_per_s2.x).toBe(2);
    expect(result.next_state.velocity_world_m_per_s.x).toBeCloseTo(0.02, 12);
    expect(result.next_state.position_world_m.x).toBeCloseTo(0.0002, 12);
  });

  it("integrates angular acceleration and keeps orientation quaternion normalized", () => {
    const result = stepHumanRigidBody(parameters, state, { force_world_newtons: { x: 0, y: 0, z: 0 },
      torque_world_newton_meters: { x: 0, y: 0, z: 4 }, elapsed_seconds: 0.01 });
    expect(result.angular_acceleration_world_rad_per_s2.z).toBe(1);
    expect(result.next_state.angular_velocity_world_rad_per_s.z).toBeCloseTo(0.01, 12);
    expect(Math.hypot(result.next_state.orientation_world.x, result.next_state.orientation_world.y,
      result.next_state.orientation_world.z, result.next_state.orientation_world.w)).toBeCloseTo(1, 12);
  });

  it("includes the gyroscopic torque term for nonzero angular velocity", () => {
    const result = stepHumanRigidBody(parameters, { ...state, angular_velocity_world_rad_per_s: { x: 1, y: 1, z: 0 } },
      { force_world_newtons: { x: 0, y: 0, z: 0 }, torque_world_newton_meters: { x: 0, y: 0, z: 0 }, elapsed_seconds: 0.01 });
    expect(result.gyroscopic_torque_world_newton_meters.z).toBe(1);
    expect(result.angular_acceleration_world_rad_per_s2.z).toBeCloseTo(-0.25, 12);
  });

  it("rejects non-positive mass, non-positive-definite inertia, invalid quaternion, and unsafe time step", () => {
    expect(() => stepHumanRigidBody({ ...parameters, mass_kg: 0 }, state, { force_world_newtons: { x: 0, y: 0, z: 0 }, torque_world_newton_meters: { x: 0, y: 0, z: 0 }, elapsed_seconds: 0.01 })).toThrow(/质量/);
    expect(() => stepHumanRigidBody({ ...parameters, inertia_tensor_world_kg_m2: { xx: 1, xy: 2, xz: 0, yy: 1, yz: 0, zz: 1 } }, state, { force_world_newtons: { x: 0, y: 0, z: 0 }, torque_world_newton_meters: { x: 0, y: 0, z: 0 }, elapsed_seconds: 0.01 })).toThrow(/正定/);
    expect(() => stepHumanRigidBody(parameters, { ...state, orientation_world: { x: 0, y: 0, z: 0, w: 0 } }, { force_world_newtons: { x: 0, y: 0, z: 0 }, torque_world_newton_meters: { x: 0, y: 0, z: 0 }, elapsed_seconds: 0.01 })).toThrow(/四元数/);
    expect(() => stepHumanRigidBody(parameters, state, { force_world_newtons: { x: 0, y: 0, z: 0 }, torque_world_newton_meters: { x: 0, y: 0, z: 0 }, elapsed_seconds: 0.1 })).toThrow(/时间步长/);
  });
});