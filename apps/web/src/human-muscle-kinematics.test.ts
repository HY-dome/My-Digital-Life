import { describe, expect, it } from "vitest";
import { evaluateMuscleGeometricMomentArms, evaluateMuscleKinematics, type ArticulatedSegmentDefinition, type MuscleAttachmentDefinition } from "./human-muscle-kinematics";

const segments=(angle:number):ArticulatedSegmentDefinition[]=>[
  {segment_id:"torso",parent_segment_id:null,root_position_world_m:{x:0,y:0,z:0},root_orientation_world:{x:0,y:0,z:0,w:1}},
  {segment_id:"forearm",parent_segment_id:"torso",parent_anchor_local_m:{x:0,y:0,z:0},child_anchor_local_m:{x:0,y:0,z:0},rest_orientation_parent:{x:0,y:0,z:0,w:1},joint_axis_parent_local:{x:0,y:0,z:1},joint_angle_radians:angle}
];
const attachments:MuscleAttachmentDefinition[]=[{muscle_id:"test-muscle",origin_segment_id:"torso",origin_local_m:{x:0,y:2,z:0},insertion_segment_id:"forearm",insertion_local_m:{x:1,y:0,z:0}}];

describe("muscle attachment kinematics",()=>{
  it("computes world attachment points and musculotendon length from joint pose",()=>{
    const result=evaluateMuscleKinematics(segments(0),attachments,[],0.01);
    expect(result.muscles[0].origin_world_m).toEqual({x:0,y:2,z:0});
    expect(result.muscles[0].insertion_world_m).toEqual({x:1,y:0,z:0});
    expect(result.muscles[0].musculotendon_length_m).toBeCloseTo(Math.sqrt(5),12);
    expect(result.muscles[0].musculotendon_length_rate_m_s).toBeNull();
  });

  it("updates muscle length and estimates lengthening/shortening rate across frames",()=>{
    const previousLength=Math.sqrt(5);
    const result=evaluateMuscleKinematics(segments(Math.PI/2),attachments,[{muscle_id:"test-muscle",musculotendon_length_m:previousLength}],0.01);
    expect(result.muscles[0].musculotendon_length_m).toBeCloseTo(1,12);
    expect(result.muscles[0].musculotendon_length_rate_m_s).toBeCloseTo((1-previousLength)/0.01,10);
  });

  it("computes an externally supplied articulated via-point path instead of a straight chord",()=>{
    const routed:MuscleAttachmentDefinition[]=[{...attachments[0],path_points:[{point_id:"wrap-guide",segment_id:"torso",local_m:{x:0,y:1,z:0}}]}];
    const result=evaluateMuscleKinematics(segments(0),routed,[],0.01);
    expect(result.muscles[0].path_points_world_m).toEqual([{x:0,y:1,z:0}]);
    expect(result.muscles[0].musculotendon_length_m).toBeCloseTo(1+Math.sqrt(2),12);
    expect(result.muscles[0].musculotendon_length_m).toBeGreaterThan(Math.sqrt(5));
  });
  it("rejects unknown path-point segments and duplicate path-point IDs",()=>{
    expect(()=>evaluateMuscleKinematics(segments(0),[{...attachments[0],path_points:[{point_id:"guide",segment_id:"missing",local_m:{x:0,y:0,z:0}}]}],[],0.01)).toThrow(/路径点引用未知骨骼段/);
    expect(()=>evaluateMuscleKinematics(segments(0),[{...attachments[0],path_points:[{point_id:"guide",segment_id:"torso",local_m:{x:0,y:0,z:0}},{point_id:"guide",segment_id:"torso",local_m:{x:0,y:1,z:0}}]}],[],0.01)).toThrow(/路径点标识不能为空或重复/);
  });
  it("bounds path-point count and normalizes IDs when checking duplicates",()=>{
    const tooMany=Array.from({length:33},(_,index)=>({point_id:`guide-${index}`,segment_id:"torso",local_m:{x:0,y:index/10,z:0}}));
    expect(()=>evaluateMuscleKinematics(segments(0),[{...attachments[0],path_points:tooMany}],[],0.01)).toThrow(/最多 32 个点/);
    expect(()=>evaluateMuscleKinematics(segments(0),[{...attachments[0],path_points:[{point_id:"guide",segment_id:"torso",local_m:{x:0,y:0,z:0}},{point_id:" guide ",segment_id:"torso",local_m:{x:0,y:1,z:0}}]}],[],0.01)).toThrow(/标识不能为空或重复/);
    expect(()=>evaluateMuscleKinematics(segments(0),[{...attachments[0],path_points:[{point_id:"guide",segment_id:" ",local_m:{x:0,y:0,z:0}}]}],[],0.01)).toThrow(/缺少有效骨骼段标识/);
  });
  it("keeps parent and child joint anchors coincident after rotation",()=>{
    const result=evaluateMuscleKinematics(segments(Math.PI/3),attachments,[],0.01);
    const child=result.segment_frames.find(frame=>frame.segment_id==="forearm")!;
    expect(child.position.x).toBeCloseTo(0,12);
    expect(child.position.y).toBeCloseTo(0,12);
    expect(child.position.z).toBeCloseTo(0,12);
  });

  it("rejects invalid hierarchy, missing attachments, duplicate IDs and invalid time steps",()=>{
    expect(()=>evaluateMuscleKinematics([...segments(0)].reverse(),attachments,[],0.01)).toThrow(/父骨骼段/);
    expect(()=>evaluateMuscleKinematics(segments(0),[{...attachments[0],insertion_segment_id:"missing"}],[],0.01)).toThrow(/未知骨骼段/);
    expect(()=>evaluateMuscleKinematics(segments(0),[attachments[0],attachments[0]],[],0.01)).toThrow(/不能为空或重复/);
    expect(()=>evaluateMuscleKinematics(segments(0),attachments,[],0)).toThrow(/时间步长/);
  });
  it("rejects out-of-range joint angles and stale muscle history IDs",()=>{
    expect(()=>evaluateMuscleKinematics(segments(Math.PI*5),attachments,[],0.01)).toThrow(/角度超出沙盒范围/);
    expect(()=>evaluateMuscleKinematics(segments(0),attachments,[{muscle_id:"removed-muscle",musculotendon_length_m:1}],0.01)).toThrow(/不存在的肌肉/);
  });
  it("derives a signed geometric moment arm from central differences of path length",()=>{
    const result=evaluateMuscleGeometricMomentArms(segments(0),attachments,0.01,1e-4);
    expect(result).toHaveLength(1);
    expect(result[0].muscle_id).toBe("test-muscle");
    expect(result[0].joint_segment_id).toBe("forearm");
    expect(result[0].signed_moment_arm_m).toBeCloseTo(2/Math.sqrt(5),6);
    expect(result[0].musculotendon_length_derivative_m_per_rad).toBeCloseTo(-2/Math.sqrt(5),6);
    expect(result[0].status).toBe("sandbox_geometric_estimate");
  });
  it("derives moment arms from the supplied via-point polyline rather than the endpoint chord",()=>{
    const routed:MuscleAttachmentDefinition[]=[{...attachments[0],path_points:[
      {point_id:"guide",segment_id:"forearm",local_m:{x:0,y:0.5,z:0}}
    ]}];
    const result=evaluateMuscleGeometricMomentArms(segments(0),routed,0.01);
    expect(result).toHaveLength(1);
    expect(Number.isFinite(result[0].signed_moment_arm_m)).toBe(true);
  });
  it("rejects invalid finite-difference steps and joint angles at the sandbox boundary",()=>{
    expect(()=>evaluateMuscleGeometricMomentArms(segments(0),attachments,0.01,0)).toThrow(/有限差分步长/);
    expect(()=>evaluateMuscleGeometricMomentArms(segments(Math.PI*4),attachments,0.01)).toThrow(/接近沙盒边界/);
  });
  it("exposes normalized world joint axes and joint origins for external force projection",()=>{
    const result=evaluateMuscleKinematics(segments(Math.PI/2),attachments,[],0.01);
    expect(result.joint_frames).toHaveLength(1);
    expect(result.joint_frames[0].joint_origin_world_m).toEqual({x:0,y:0,z:0});
    expect(result.joint_frames[0].joint_axis_world.x).toBeCloseTo(0,12);
    expect(result.joint_frames[0].joint_axis_world.y).toBeCloseTo(0,12);
    expect(result.joint_frames[0].joint_axis_world.z).toBeCloseTo(1,12);
  });
});