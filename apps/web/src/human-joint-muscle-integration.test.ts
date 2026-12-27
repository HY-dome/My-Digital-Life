import { describe, expect, it } from "vitest";
import { advanceJointFromMuscleTorque, advanceJointsFromMuscleTorques } from "./human-joint-muscle-integration";
import type { JointMuscleTorqueResult } from "./human-joint-muscle-torque";

const muscleTorque: JointMuscleTorqueResult = { joint_id: "elbow", net_torque_newton_meters: 4,
  positive_torque_newton_meters: 5, negative_torque_newton_meters: -1, contributions: [],
  model_status: "sandbox_estimate", assumptions: ["fixture"] };

describe("muscle torque to joint dynamics integration", () => {


  it("advances multiple joints in one deterministic batch with matched identifiers",()=>{
    const second:JointMuscleTorqueResult={...muscleTorque,joint_id:"shoulder",net_torque_newton_meters:2};
    const parameters={moment_of_inertia_kg_m2:2,rotational_damping_newton_meter_seconds_per_radian:0,minimum_angle_radians:-1,maximum_angle_radians:1};
    const result=advanceJointsFromMuscleTorques(
      [second,muscleTorque],
      [
        {joint_id:"elbow",parameters,state:{angle_radians:0,angular_velocity_radians_per_second:0},input:{elapsed_seconds:0.01}},
        {joint_id:"shoulder",parameters,state:{angle_radians:0,angular_velocity_radians_per_second:0},input:{elapsed_seconds:0.01}},
      ],
    );
    expect(result.joint_steps.map(item=>item.joint_id)).toEqual(["elbow","shoulder"]);
    expect(result.joint_steps[0].dynamics.angular_acceleration_radians_per_second_squared).toBe(2);
    expect(result.joint_steps[1].dynamics.angular_acceleration_radians_per_second_squared).toBe(1);
    expect(result.joint_count).toBe(2);
  });

  it("rejects missing, duplicate, or mismatched joint states before stepping",()=>{
    const parameters={moment_of_inertia_kg_m2:2,rotational_damping_newton_meter_seconds_per_radian:0,minimum_angle_radians:-1,maximum_angle_radians:1};
    const input={joint_id:"elbow",parameters,state:{angle_radians:0,angular_velocity_radians_per_second:0},input:{elapsed_seconds:0.01}};
    expect(()=>advanceJointsFromMuscleTorques([muscleTorque],[{...input,joint_id:"shoulder"}])).toThrow(/集合必须完全一致/);
    expect(()=>advanceJointsFromMuscleTorques([muscleTorque],[input,input])).toThrow(/不能为空或重复/);
    expect(()=>advanceJointsFromMuscleTorques([muscleTorque,muscleTorque],[input,input])).toThrow(/不能为空或重复/);
    expect(()=>advanceJointsFromMuscleTorques([muscleTorque],[])).toThrow(/非空集合/);
  });

  it("rejects joint batches with different simulation time steps",()=>{
    const parameters={moment_of_inertia_kg_m2:2,rotational_damping_newton_meter_seconds_per_radian:0,minimum_angle_radians:-1,maximum_angle_radians:1};
    const second:JointMuscleTorqueResult={...muscleTorque,joint_id:"shoulder"};
    const input=(joint_id:string,elapsed_seconds:number)=>({joint_id,parameters,state:{angle_radians:0,angular_velocity_radians_per_second:0},input:{elapsed_seconds}});
    expect(()=>advanceJointsFromMuscleTorques([muscleTorque,second],[input("elbow",0.01),input("shoulder",0.02)])).toThrow(/完全一致/);
  });

  it("feeds the net muscle torque into the rotational joint solver", () => {
    const result = advanceJointFromMuscleTorque(muscleTorque, { moment_of_inertia_kg_m2: 2,
      rotational_damping_newton_meter_seconds_per_radian: 0, minimum_angle_radians: -1, maximum_angle_radians: 1 },
    { angle_radians: 0, angular_velocity_radians_per_second: 0 }, { elapsed_seconds: 0.01 });
    expect(result.muscle_torque_newton_meters).toBe(4);
    expect(result.dynamics.angular_acceleration_radians_per_second_squared).toBe(2);
    expect(result.dynamics.next_state.angle_radians).toBeCloseTo(0.0002, 12);
  });
});