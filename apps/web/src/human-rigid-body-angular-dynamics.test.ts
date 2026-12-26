import { describe, expect, it } from "vitest";
import { integrateRigidBodyAngularDynamics } from "./human-rigid-body-angular-dynamics";

const identity={x:0,y:0,z:0,w:1};
const inertia={xx:1,xy:0,xz:0,yy:2,yz:0,zz:3};

describe("rigid body angular dynamics",()=>{
  it("integrates constant-axis torque for a principal-axis rotation",()=>{
    const result=integrateRigidBodyAngularDynamics({orientation_world:identity,angular_velocity_world_rad_s:{x:0,y:0,z:0},torque_world_nm:{x:0,y:0,z:3},inertia_local_kg_m2:inertia,elapsed_seconds:0.01});
    expect(result.angular_acceleration_world_rad_s2.z).toBeCloseTo(1,12);
    expect(result.angular_velocity_world_rad_s.z).toBeCloseTo(0.01,12);
    expect(result.orientation_world.z).toBeCloseTo(Math.sin(0.00005),12);
    expect(result.rotational_kinetic_energy_j).toBeCloseTo(0.00015,12);
  });

  it("includes the gyroscopic cross-product for an asymmetric inertia tensor",()=>{
    const result=integrateRigidBodyAngularDynamics({orientation_world:identity,angular_velocity_world_rad_s:{x:1,y:1,z:0},torque_world_nm:{x:0,y:0,z:0},inertia_local_kg_m2:inertia,elapsed_seconds:0.01});
    expect(result.gyroscopic_torque_world_nm.z).toBeCloseTo(1,12);
    expect(result.angular_acceleration_world_rad_s2.z).toBeCloseTo(-1/3,12);
    expect(result.angular_velocity_world_rad_s.z).toBeCloseTo(-1/300,12);
  });

  it("preserves constant spin about a principal axis and normalizes orientation",()=>{
    const result=integrateRigidBodyAngularDynamics({orientation_world:{x:0,y:0,z:0,w:2},angular_velocity_world_rad_s:{x:0,y:0,z:2},torque_world_nm:{x:0,y:0,z:0},inertia_local_kg_m2:inertia,elapsed_seconds:0.01});
    expect(result.angular_velocity_world_rad_s.z).toBeCloseTo(2,12);
    expect(Math.hypot(result.orientation_world.x,result.orientation_world.y,result.orientation_world.z,result.orientation_world.w)).toBeCloseTo(1,12);
    expect(result.angular_momentum_after_world_kg_m2_s.z).toBeCloseTo(6,12);
  });

  it("rejects invalid time steps, vectors, and non-positive inertia",()=>{
    const base={orientation_world:identity,angular_velocity_world_rad_s:{x:0,y:0,z:0},torque_world_nm:{x:0,y:0,z:0},inertia_local_kg_m2:inertia,elapsed_seconds:0.01};
    expect(()=>integrateRigidBodyAngularDynamics({...base,elapsed_seconds:0})).toThrow(/时间步长/);
    expect(()=>integrateRigidBodyAngularDynamics({...base,torque_world_nm:{x:Infinity,y:0,z:0}})).toThrow(/有限/);
    expect(()=>integrateRigidBodyAngularDynamics({...base,inertia_local_kg_m2:{...inertia,xx:0}})).toThrow(/正定/);
    expect(()=>integrateRigidBodyAngularDynamics({...base,orientation_world:{x:0,y:0,z:0,w:0}})).toThrow(/四元数/);
  });
});