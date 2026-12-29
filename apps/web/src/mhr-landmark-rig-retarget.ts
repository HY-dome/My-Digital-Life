import * as THREE from "three";
import { mhrGlobalSkeletonToLocal, type MhrGlobalSkeleton } from "./mhr-skeleton-transforms";
import type { RigSkeleton } from "./rig-retargeter";
import { solveMhrPoseParametersFromRigPose, type MhrPoseSolveResult } from "./mhr-pose-inverse-solver";
import type { MhrPoseParameter } from "./mhr-pose-influence";

export type MhrLandmarkPoseEstimate = {
  status: "estimated_unverified" | "not_ready";
  world_state_updated?: boolean;
  landmarks?: Record<string, {
    position_m: { x:number; y:number; z:number };
    camera_count:number;
    max_reprojection_error_px:number;
    max_parallax_angle_deg:number;
  }>;
};

export type MhrLandmarkRigMapping = {
  /** Exact joint name returned by the connected MHR runtime. */
  target_joint: string;
  /** Exact direct child joint used to define this bone's rest direction. */
  target_child_joint: string;
  /** Two triangulated landmark IDs defining the observed bone direction. */
  from_landmark: string;
  to_landmark: string;
};

export type MhrLandmarkRetargetProfile = {
  schema: "my-digital-life.mhr-landmark-retarget-profile.v1";
  profile_id: string;
  /** Explicit rigid transform from camera/world coordinates into MHR world coordinates. */
  source_to_mhr_world: {
    rotation_xyzw: [number,number,number,number];
    translation_m: [number,number,number];
  };
  mappings: MhrLandmarkRigMapping[];
  max_reprojection_error_px: number;
  min_parallax_angle_deg: number;
};

export type MhrLandmarkRetargetResult = {
  requestId: string;
  profile_id: string;
  targetRest: RigSkeleton;
  targetCurrent: RigSkeleton;
  mapped_joint_count: number;
  mapped_joints: string[];
  unmapped_joint_count: number;
  rotation_model: "minimum_swing_only_twist_unobserved";
  calibration_status: "explicit_transform_unverified";
  execution: "not_executed";
};

function assertFiniteTuple(value: unknown, length: number, label: string): asserts value is number[] {
  if (!Array.isArray(value) || value.length !== length ||
      value.some(item => typeof item !== "number" || !Number.isFinite(item))) {
    throw new Error(label + " must contain " + length + " finite numbers");
  }
}

function validateProfile(profile: MhrLandmarkRetargetProfile): void {
  if (!profile || profile.schema !== "my-digital-life.mhr-landmark-retarget-profile.v1" ||
      typeof profile.profile_id !== "string" || !profile.profile_id.trim() ||
      !profile.source_to_mhr_world || !Array.isArray(profile.mappings) ||
      profile.mappings.length < 1 || profile.mappings.length > 13 ||
      !Number.isFinite(profile.max_reprojection_error_px) ||
      profile.max_reprojection_error_px <= 0 || profile.max_reprojection_error_px > 20 ||
      !Number.isFinite(profile.min_parallax_angle_deg) ||
      profile.min_parallax_angle_deg <= 0 || profile.min_parallax_angle_deg > 90) {
    throw new Error("MHR landmark retarget profile is invalid");
  }
  assertFiniteTuple(profile.source_to_mhr_world.rotation_xyzw, 4, "source_to_mhr_world.rotation_xyzw");
  assertFiniteTuple(profile.source_to_mhr_world.translation_m, 3, "source_to_mhr_world.translation_m");
  if (Math.hypot(...profile.source_to_mhr_world.rotation_xyzw) < 1e-8) {
    throw new Error("source_to_mhr_world rotation must be non-zero");
  }
  const targets = new Set<string>();
  for (const mapping of profile.mappings) {
    if (!mapping || [mapping.target_joint,mapping.target_child_joint,mapping.from_landmark,mapping.to_landmark]
      .some(value => typeof value !== "string" || !value.trim() || value.length > 128) ||
      mapping.target_joint === mapping.target_child_joint ||
      mapping.from_landmark === mapping.to_landmark || targets.has(mapping.target_joint)) {
      throw new Error("MHR landmark mappings must be explicit, unique and non-empty");
    }
    targets.add(mapping.target_joint);
  }
}


function validateNeutralMhrSkeleton(skeleton: MhrGlobalSkeleton): void {
  if (!skeleton || skeleton.joint_count !== 127 || !Array.isArray(skeleton.joints) ||
      skeleton.joints.length !== 127) {
    throw new Error("A neutral MHR runtime skeleton with exactly 127 joints is required");
  }
  const names = new Set<string>();
  let roots = 0;
  skeleton.joints.forEach((joint, index) => {
    if (!joint || joint.index !== index || typeof joint.name !== "string" ||
        !joint.name.trim() || joint.name.length > 128 || names.has(joint.name)) {
      throw new Error("MHR skeleton joint indices and names must be stable and unique");
    }
    names.add(joint.name);
    if (!Number.isInteger(joint.parent_index) || joint.parent_index < -1 ||
        joint.parent_index >= 127 || joint.parent_index === index) {
      throw new Error("MHR skeleton contains an invalid parent index: " + joint.name);
    }
    if (joint.parent_index === -1) roots += 1;
    if (!Array.isArray(joint.global_position_m) || joint.global_position_m.length !== 3 ||
        joint.global_position_m.some(value => !Number.isFinite(value)) ||
        !Array.isArray(joint.global_rotation_xyzw) || joint.global_rotation_xyzw.length !== 4 ||
        joint.global_rotation_xyzw.some(value => !Number.isFinite(value)) ||
        Math.hypot(...joint.global_rotation_xyzw) < 1e-8 ||
        !Number.isFinite(joint.global_scale) || joint.global_scale <= 0) {
      throw new Error("MHR skeleton contains invalid global transform data: " + joint.name);
    }
  });
  if (roots !== 1) throw new Error("MHR skeleton must contain exactly one root joint");
  buildParentFirstOrder(skeleton);
}

function buildParentFirstOrder(skeleton: MhrGlobalSkeleton): number[] {
  const children: number[][] = Array.from({length:skeleton.joint_count},()=>[]);
  let root = -1;
  skeleton.joints.forEach((joint,index)=>{
    if(joint.parent_index===-1) root=index;
    else children[joint.parent_index].push(index);
  });
  const order=[root];
  for(let cursor=0;cursor<order.length;cursor++){
    for(const child of children[order[cursor]]) order.push(child);
  }
  if(root<0 || order.length!==skeleton.joint_count) throw new Error("MHR rig hierarchy is incomplete");
  return order;
}

/**
 * Converts sparse triangulated bone directions into conservative MHR local
 * rotations. It only estimates the minimum swing that aligns each explicitly
 * mapped bone; axial twist, unmapped anatomy and physical calibration remain
 * unresolved. No MHR deform request is executed here.
 */
export function createMhrLandmarkRigPose(input: {
  requestId: string;
  estimate: MhrLandmarkPoseEstimate;
  neutralMhrSkeleton: MhrGlobalSkeleton;
  profile: MhrLandmarkRetargetProfile;
}): MhrLandmarkRetargetResult {
  const {requestId,estimate,neutralMhrSkeleton,profile}=input;
  if(typeof requestId!=="string" || !requestId.trim()) throw new Error("A unique MHR pose request ID is required");
  validateProfile(profile);
  if(!estimate || estimate.status!=="estimated_unverified" || estimate.world_state_updated===true ||
     !estimate.landmarks || typeof estimate.landmarks!=="object") {
    throw new Error("A read-only unverified multi-camera pose estimate is required");
  }
  validateNeutralMhrSkeleton(neutralMhrSkeleton);
  const localRest=mhrGlobalSkeletonToLocal(neutralMhrSkeleton);
  const targetRest:RigSkeleton={joints:localRest.map(joint=>({
    name:joint.name,parentIndex:joint.parent_index,
    position:joint.local_position_m,
    quaternion:joint.local_rotation_xyzw,
    scale:[joint.local_scale,joint.local_scale,joint.local_scale]
  }))};
  const indexByName=new Map(neutralMhrSkeleton.joints.map((joint,index)=>[joint.name,index]));
  const mappingByIndex=new Map<number,THREE.Quaternion>();
  const sourceRotation=new THREE.Quaternion(...profile.source_to_mhr_world.rotation_xyzw).normalize();
  const sourceTranslation=new THREE.Vector3(...profile.source_to_mhr_world.translation_m);

  for(const mapping of profile.mappings){
    const jointIndex=indexByName.get(mapping.target_joint);
    const childIndex=indexByName.get(mapping.target_child_joint);
    if(jointIndex===undefined || childIndex===undefined ||
       neutralMhrSkeleton.joints[childIndex].parent_index!==jointIndex) {
      throw new Error("Profile target must identify an exact MHR joint and its direct child: "+mapping.target_joint);
    }
    const from=estimate.landmarks[mapping.from_landmark];
    const to=estimate.landmarks[mapping.to_landmark];
    if(!from || !to) throw new Error("Pose estimate is missing mapped landmarks: "+mapping.from_landmark+" / "+mapping.to_landmark);
    for(const [label,point] of [[mapping.from_landmark,from],[mapping.to_landmark,to]] as const){
      const p=point.position_m;
      if(!p || ![p.x,p.y,p.z].every(Number.isFinite) ||
         !Number.isInteger(point.camera_count) || point.camera_count<2 ||
         !Number.isFinite(point.max_reprojection_error_px) ||
         point.max_reprojection_error_px>profile.max_reprojection_error_px ||
         !Number.isFinite(point.max_parallax_angle_deg) ||
         point.max_parallax_angle_deg<profile.min_parallax_angle_deg) {
        throw new Error("Mapped landmark did not pass the profile quality gate: "+label);
      }
    }
    const fromMhr=new THREE.Vector3(from.position_m.x,from.position_m.y,from.position_m.z)
      .applyQuaternion(sourceRotation).add(sourceTranslation);
    const toMhr=new THREE.Vector3(to.position_m.x,to.position_m.y,to.position_m.z)
      .applyQuaternion(sourceRotation).add(sourceTranslation);
    const observedDirection=toMhr.sub(fromMhr);
    const restDirection=new THREE.Vector3(...neutralMhrSkeleton.joints[childIndex].global_position_m)
      .sub(new THREE.Vector3(...neutralMhrSkeleton.joints[jointIndex].global_position_m));
    if(observedDirection.length()<0.02 || observedDirection.length()>3 ||
       restDirection.length()<1e-6) {
      throw new Error("Mapped bone direction has an implausible or degenerate length: "+mapping.target_joint);
    }
    const deltaWorld=new THREE.Quaternion().setFromUnitVectors(
      restDirection.normalize(),observedDirection.normalize()
    ).normalize();
    mappingByIndex.set(jointIndex,deltaWorld);
  }

  const order=buildParentFirstOrder(neutralMhrSkeleton);
  const desiredGlobal:THREE.Quaternion[]=Array(neutralMhrSkeleton.joint_count);
  const currentJoints=targetRest.joints.map(joint=>({...joint,position:[...joint.position] as [number,number,number],
    quaternion:[...joint.quaternion] as [number,number,number,number],scale:[...joint.scale] as [number,number,number]}));
  for(const index of order){
    const joint=neutralMhrSkeleton.joints[index];
    const restGlobal=new THREE.Quaternion(...joint.global_rotation_xyzw).normalize();
    const delta=mappingByIndex.get(index);
    desiredGlobal[index]=delta ? delta.clone().multiply(restGlobal).normalize()
      : joint.parent_index===-1 ? restGlobal
      : desiredGlobal[joint.parent_index].clone().multiply(
          new THREE.Quaternion(...localRest[index].local_rotation_xyzw).normalize()
        ).normalize();
    const parentIndex=joint.parent_index;
    const localRotation=parentIndex===-1 ? desiredGlobal[index].clone()
      : desiredGlobal[parentIndex].clone().invert().multiply(desiredGlobal[index]).normalize();
    currentJoints[index].quaternion=localRotation.toArray() as [number,number,number,number];
  }
  return {
    requestId,profile_id:profile.profile_id,targetRest,
    targetCurrent:{joints:currentJoints},
    mapped_joint_count:mappingByIndex.size,
    mapped_joints:profile.mappings.map(mapping=>mapping.target_joint),
    unmapped_joint_count:127-mappingByIndex.size,
    rotation_model:"minimum_swing_only_twist_unobserved",
    calibration_status:"explicit_transform_unverified",
    execution:"not_executed"
  };
}

/**
 * Adapts the reviewed sparse-landmark result to the existing viewport request
 * contract. Creating this request does not execute it; the caller must still
 * present an explicit user action before passing it to MhrNativeViewport.
 */
export function createMhrLandmarkSimulationPoseRequest(input: {
  requestId: string;
  estimate: MhrLandmarkPoseEstimate;
  neutralMhrSkeleton: MhrGlobalSkeleton;
  profile: MhrLandmarkRetargetProfile;
}): {
  request: import("./mhr-simulation-retarget-request").MhrSimulationPoseRequest;
  retarget: MhrLandmarkRetargetResult;
} {
  const retarget = createMhrLandmarkRigPose(input);
  return {
    request: {
      requestId: retarget.requestId,
      targetRest: retarget.targetRest,
      targetCurrent: retarget.targetCurrent
    },
    retarget
  };
}


export type MhrLandmarkParameterPreview = {
  retarget: MhrLandmarkRetargetResult;
  solve: MhrPoseSolveResult;
  baseline_source: "runtime_parameter_metadata_values";
};

/**
 * Runs the existing 204-parameter inverse estimator on a reviewed landmark
 * retarget candidate. This is a read-only estimate: it never invokes MHR deform.
 */
export function createMhrLandmarkParameterPreview(input: {
  requestId: string;
  estimate: MhrLandmarkPoseEstimate;
  neutralMhrSkeleton: MhrGlobalSkeleton;
  profile: MhrLandmarkRetargetProfile;
  parameters: MhrPoseParameter[];
}): MhrLandmarkParameterPreview {
  if (!Array.isArray(input.parameters) || input.parameters.length !== 204) {
    throw new Error("A complete runtime-derived set of 204 MHR pose parameters is required");
  }
  const retarget = createMhrLandmarkRigPose(input);
  const baseline = input.parameters.map(parameter => parameter.value);
  const solve = solveMhrPoseParametersFromRigPose({
    parameters: input.parameters,
    targetRest: retarget.targetRest,
    targetCurrent: retarget.targetCurrent,
    baseline
  });
  return { retarget, solve, baseline_source: "runtime_parameter_metadata_values" };
}
