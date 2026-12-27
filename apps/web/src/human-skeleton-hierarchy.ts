import type { Quaternion, Vector3 } from "./human-rigid-body-transform";
import { rotateBodyLocalVectorToWorld } from "./human-rigid-body-transform";

export type SkeletonJointDefinition = {
  joint_id: string;
  parent_joint_id: string | null;
  local_position_m: Vector3;
  local_orientation: Quaternion;
};
export type SkeletonJointWorldPose = {
  joint_id: string;
  parent_joint_id: string | null;
  position_world_m: Vector3;
  orientation_world: Quaternion;
  depth: number;
};

function normalize(q: Quaternion): Quaternion {
  const n=Math.hypot(q.x,q.y,q.z,q.w);
  if(!Number.isFinite(n)||n<1e-10) throw new Error("关节局部姿态四元数必须是有限且非零的向量");
  return {x:q.x/n,y:q.y/n,z:q.z/n,w:q.w/n};
}
function multiplyQuaternion(a:Quaternion,b:Quaternion):Quaternion {
  return normalize({x:a.w*b.x+a.x*b.w+a.y*b.z-a.z*b.y,
    y:a.w*b.y-a.x*b.z+a.y*b.w+a.z*b.x,
    z:a.w*b.z+a.x*b.y-a.y*b.x+a.z*b.w,
    w:a.w*b.w-a.x*b.x-a.y*b.y-a.z*b.z});
}
function validateVector(v:Vector3,jointId:string):void {
  for(const [axis,value] of Object.entries(v)) if(!Number.isFinite(value)||Math.abs(value)>10) throw new Error(`关节 ${jointId} 的局部位置 ${axis} 分量必须是有限且不超过10米`);
}

/** Forward kinematics for a single-root articulated skeleton. Input order does not need to be topological. */
export function evaluateSkeletonWorldPoses(definitions:SkeletonJointDefinition[]):SkeletonJointWorldPose[] {
  if(definitions.length===0||definitions.length>512) throw new Error("骨骼关节数量必须在1到512之间");
  const byId=new Map<string,SkeletonJointDefinition>();
  for(const joint of definitions){
    if(!joint.joint_id.trim()) throw new Error("关节标识不能为空");
    if(byId.has(joint.joint_id)) throw new Error(`存在重复关节标识：${joint.joint_id}`);
    validateVector(joint.local_position_m,joint.joint_id);
    normalize(joint.local_orientation);
    byId.set(joint.joint_id,joint);
  }
  const roots=definitions.filter(j=>j.parent_joint_id===null);
  if(roots.length!==1) throw new Error("骨骼层级必须且只能有一个根关节");
  const children=new Map<string,SkeletonJointDefinition[]>();
  for(const joint of definitions){
    if(joint.parent_joint_id===null) continue;
    if(!byId.has(joint.parent_joint_id)) throw new Error(`关节 ${joint.joint_id} 引用了不存在的父关节 ${joint.parent_joint_id}`);
    const list=children.get(joint.parent_joint_id)??[]; list.push(joint); children.set(joint.parent_joint_id,list);
  }
  const result:SkeletonJointWorldPose[]=[];
  const visiting=new Set<string>(),visited=new Set<string>();
  const visit=(joint:SkeletonJointDefinition,parent:SkeletonJointWorldPose|null):void=>{
    if(visiting.has(joint.joint_id)) throw new Error(`骨骼层级存在循环依赖：${joint.joint_id}`);
    if(visited.has(joint.joint_id)) return;
    visiting.add(joint.joint_id);
    const localOrientation=normalize(joint.local_orientation);
    const orientation=parent?multiplyQuaternion(parent.orientation_world,localOrientation):localOrientation;
    const rotated=parent?rotateBodyLocalVectorToWorld(joint.local_position_m,parent.orientation_world):joint.local_position_m;
    const pose:SkeletonJointWorldPose={joint_id:joint.joint_id,parent_joint_id:joint.parent_joint_id,
      position_world_m:parent?{x:parent.position_world_m.x+rotated.x,y:parent.position_world_m.y+rotated.y,z:parent.position_world_m.z+rotated.z}:{...rotated},
      orientation_world:orientation,depth:parent?parent.depth+1:0};
    result.push(pose); visited.add(joint.joint_id); visiting.delete(joint.joint_id);
    for(const child of children.get(joint.joint_id)??[]) visit(child,pose);
  };
  visit(roots[0],null);
  if(visited.size!==definitions.length) throw new Error("骨骼层级存在无法从根关节到达的循环或断开分支");
  return result;
}