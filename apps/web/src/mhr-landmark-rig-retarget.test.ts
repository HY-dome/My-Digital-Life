import { describe,expect,it } from "vitest";
import * as THREE from "three";
import type { MhrGlobalSkeleton } from "./mhr-skeleton-transforms";
import type { MhrPoseParameter } from "./mhr-pose-influence";
import { createMhrLandmarkRigPose,createMhrLandmarkSimulationPoseRequest,createMhrLandmarkParameterPreview,type MhrLandmarkRetargetProfile } from "./mhr-landmark-rig-retarget";

function neutralRig():MhrGlobalSkeleton{
  const joints:MhrGlobalSkeleton["joints"]=[];
  for(let index=0;index<127;index++){
    const parent=index===0?-1:index-1;
    const parentPosition=parent<0?[0,0,0]:joints[parent].global_position_m;
    joints.push({
      index,name:"joint_"+index,parent_index:parent,
      global_position_m:[parentPosition[0],parentPosition[1]+(index===0?0:0.01),parentPosition[2]],
      global_rotation_xyzw:[0,0,0,1],global_scale:1
    });
  }
  return {space:"global",coordinate_units:"meters",quaternion_order:"xyzw",
    scale_semantics:"uniform_multiplicative",joint_count:127,joints};
}
function profile():MhrLandmarkRetargetProfile{
  return {
    schema:"my-digital-life.mhr-landmark-retarget-profile.v1",
    profile_id:"synthetic-reviewed-profile",
    source_to_mhr_world:{rotation_xyzw:[0,0,0,1],translation_m:[0,0,0]},
    mappings:[{target_joint:"joint_10",target_child_joint:"joint_11",
      from_landmark:"left_shoulder",to_landmark:"left_elbow"}],
    max_reprojection_error_px:2,min_parallax_angle_deg:2
  };
}
const estimate={
  status:"estimated_unverified" as const,world_state_updated:false,
  landmarks:{
    left_shoulder:{position_m:{x:0,y:0,z:0},camera_count:2,max_reprojection_error_px:0.4,max_parallax_angle_deg:12},
    left_elbow:{position_m:{x:1,y:0,z:0},camera_count:2,max_reprojection_error_px:0.5,max_parallax_angle_deg:11}
  }
};

describe("createMhrLandmarkRigPose",()=>{
  it("maps an explicitly calibrated 3D bone direction to the named MHR joint",()=>{
    const result=createMhrLandmarkRigPose({
      requestId:"pose-1",estimate,neutralMhrSkeleton:neutralRig(),profile:profile()
    });
    const rotation=new THREE.Quaternion(...result.targetCurrent.joints[10].quaternion);
    const aligned=new THREE.Vector3(0,1,0).applyQuaternion(rotation);
    expect(aligned.x).toBeCloseTo(1,5);
    expect(aligned.y).toBeCloseTo(0,5);
    expect(result.mapped_joint_count).toBe(1);
    expect(result.unmapped_joint_count).toBe(126);
    expect(result.execution).toBe("not_executed");
    expect(result.rotation_model).toBe("minimum_swing_only_twist_unobserved");
  });

  it("preserves child local rotation while inheriting the mapped parent swing",()=>{
    const result=createMhrLandmarkRigPose({
      requestId:"pose-2",estimate,neutralMhrSkeleton:neutralRig(),profile:profile()
    });
    expect(result.targetCurrent.joints[11].quaternion[0]).toBeCloseTo(0,7);
    expect(result.targetCurrent.joints[11].quaternion[1]).toBeCloseTo(0,7);
    expect(result.targetCurrent.joints[11].quaternion[2]).toBeCloseTo(0,7);
    expect(result.targetCurrent.joints[11].quaternion[3]).toBeCloseTo(1,7);
  });

  it("rejects a mapping whose target child is not an actual direct MHR child",()=>{
    const invalid=profile();
    invalid.mappings[0].target_child_joint="joint_12";
    expect(()=>createMhrLandmarkRigPose({
      requestId:"pose-3",estimate,neutralMhrSkeleton:neutralRig(),profile:invalid
    })).toThrow(/direct child/);
  });

  it("rejects poor triangulation evidence and uncalibrated implicit profiles",()=>{
    const poor={...estimate,landmarks:{...estimate.landmarks,
      left_elbow:{...estimate.landmarks.left_elbow,max_reprojection_error_px:9}}};
    expect(()=>createMhrLandmarkRigPose({
      requestId:"pose-4",estimate:poor,neutralMhrSkeleton:neutralRig(),profile:profile()
    })).toThrow(/quality gate/);
    const implicit=profile();
    implicit.source_to_mhr_world.rotation_xyzw=[0,0,0,0];
    expect(()=>createMhrLandmarkRigPose({
      requestId:"pose-5",estimate,neutralMhrSkeleton:neutralRig(),profile:implicit
    })).toThrow(/non-zero/);
  });

  it("rejects single-camera, missing-landmark and non-127-joint inputs",()=>{
    const single={...estimate,landmarks:{...estimate.landmarks,
      left_elbow:{...estimate.landmarks.left_elbow,camera_count:1}}};
    expect(()=>createMhrLandmarkRigPose({
      requestId:"pose-6",estimate:single,neutralMhrSkeleton:neutralRig(),profile:profile()
    })).toThrow(/quality gate/);
    const missing={...estimate,landmarks:{left_shoulder:estimate.landmarks.left_shoulder}};
    expect(()=>createMhrLandmarkRigPose({
      requestId:"pose-7",estimate:missing,neutralMhrSkeleton:neutralRig(),profile:profile()
    })).toThrow(/missing mapped landmarks/);
    const short=neutralRig();short.joints.pop();short.joint_count=126;
    expect(()=>createMhrLandmarkRigPose({
      requestId:"pose-8",estimate,neutralMhrSkeleton:short,profile:profile()
    })).toThrow(/127 joints/);
  });


  it("adapts a reviewed sparse estimate to the existing viewport request without executing it",()=>{
    const result=createMhrLandmarkSimulationPoseRequest({
      requestId:"viewport-pose-1",estimate,neutralMhrSkeleton:neutralRig(),profile:profile()
    });
    expect(result.request.requestId).toBe("viewport-pose-1");
    expect(result.request.targetRest.joints).toHaveLength(127);
    expect(result.request.targetCurrent.joints).toHaveLength(127);
    expect(result.retarget.execution).toBe("not_executed");
    expect(result.retarget.calibration_status).toBe("explicit_transform_unverified");
  });

  it("rejects a request if the estimate is not ready instead of creating a viewport request",()=>{
    expect(()=>createMhrLandmarkSimulationPoseRequest({
      requestId:"viewport-pose-2",
      estimate:{status:"not_ready"},
      neutralMhrSkeleton:neutralRig(),
      profile:profile()
    })).toThrow(/read-only unverified multi-camera pose estimate/);
  });

  it("rejects malformed MHR parent indices before traversing the hierarchy",()=>{
    const invalid=neutralRig();
    invalid.joints[20].parent_index=999;
    expect(()=>createMhrLandmarkRigPose({
      requestId:"pose-invalid-parent",estimate,neutralMhrSkeleton:invalid,profile:profile()
    })).toThrow(/invalid parent index/);
  });

  it("rejects duplicate joint names and non-finite global transforms",()=>{
    const duplicate=neutralRig();
    duplicate.joints[12].name=duplicate.joints[11].name;
    expect(()=>createMhrLandmarkRigPose({
      requestId:"pose-duplicate-name",estimate,neutralMhrSkeleton:duplicate,profile:profile()
    })).toThrow(/stable and unique/);
    const nonFinite=neutralRig();
    nonFinite.joints[12].global_position_m[1]=Number.NaN;
    expect(()=>createMhrLandmarkRigPose({
      requestId:"pose-non-finite",estimate,neutralMhrSkeleton:nonFinite,profile:profile()
    })).toThrow(/invalid global transform/);
  });

  it("rejects multiple roots and disconnected cyclic skeletons",()=>{
    const multipleRoots=neutralRig();
    multipleRoots.joints[8].parent_index=-1;
    expect(()=>createMhrLandmarkRigPose({
      requestId:"pose-multiple-roots",estimate,neutralMhrSkeleton:multipleRoots,profile:profile()
    })).toThrow(/exactly one root/);
    const cycle=neutralRig();
    cycle.joints[1].parent_index=2;
    expect(()=>createMhrLandmarkRigPose({
      requestId:"pose-cycle",estimate,neutralMhrSkeleton:cycle,profile:profile()
    })).toThrow(/hierarchy is incomplete/);
  });


  it("runs the 204-parameter inverse estimator on a retarget candidate without executing deform",()=>{
    const parameters:MhrPoseParameter[]=Array.from({length:204},(_,index)=>({
      index,name:"pose_"+index,label:"姿态参数 "+index,category:"test",
      min:index===0?-1:null,max:index===0?1:null,bounded:index===0,value:0,
      joints:index===0?["joint_10"]:[],
      joint_influences:index===0?[{joint:"joint_10",channels:[{channel:"rotation_euler_z",coefficient:1}]}]:[]
    }));
    const result=createMhrLandmarkParameterPreview({
      requestId:"pose-204-preview",estimate,neutralMhrSkeleton:neutralRig(),
      profile:profile(),parameters
    });
    expect(result.solve.model_parameters).toHaveLength(204);
    expect(result.solve.execution).toBe("not_executed");
    expect(result.solve.verification).toBe("requires_mhr_deform_round_trip");
    expect(result.baseline_source).toBe("runtime_parameter_metadata_values");
  });

  it("rejects incomplete runtime parameter metadata before solving",()=>{
    expect(()=>createMhrLandmarkParameterPreview({
      requestId:"pose-204-incomplete",estimate,neutralMhrSkeleton:neutralRig(),
      profile:profile(),parameters:[]
    })).toThrow(/204 MHR pose parameters/);
  });

});
