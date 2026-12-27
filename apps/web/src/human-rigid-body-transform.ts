export type Vector3 = { x: number; y: number; z: number };
export type Quaternion = { x: number; y: number; z: number; w: number };
export type SymmetricInertiaTensor = { xx: number; xy: number; xz: number; yy: number; yz: number; zz: number };
type Matrix3 = [[number,number,number],[number,number,number],[number,number,number]];

function normalized(q: Quaternion): Quaternion {
  const n=Math.hypot(q.x,q.y,q.z,q.w);
  if (!Number.isFinite(n) || n<1e-10) throw new Error("姿态四元数必须是有限且非零的向量");
  return {x:q.x/n,y:q.y/n,z:q.z/n,w:q.w/n};
}
function rotationMatrix(input: Quaternion): Matrix3 {
  const q=normalized(input), {x,y,z,w}=q;
  return [
    [1-2*(y*y+z*z),2*(x*y-z*w),2*(x*z+y*w)],
    [2*(x*y+z*w),1-2*(x*x+z*z),2*(y*z-x*w)],
    [2*(x*z-y*w),2*(y*z+x*w),1-2*(x*x+y*y)]
  ];
}
function matrixTensor(i: SymmetricInertiaTensor): Matrix3 {
  const values=[i.xx,i.xy,i.xz,i.yy,i.yz,i.zz];
  if (values.some(v=>!Number.isFinite(v)||Math.abs(v)>1e8)) throw new Error("局部惯性张量必须是有限且有界的数值");
  const scale=Math.max(...values.map(v=>Math.abs(v)));
  const det2=i.xx*i.yy-i.xy*i.xy;
  const det3=i.xx*(i.yy*i.zz-i.yz*i.yz)-i.xy*(i.xy*i.zz-i.xz*i.yz)+i.xz*(i.xy*i.yz-i.xz*i.yy);
  if (scale<=0||i.xx<=scale*1e-12||det2<=scale*scale*1e-12||det3<=scale*scale*scale*1e-12)
    throw new Error("局部惯性张量必须对称正定");
  return [[i.xx,i.xy,i.xz],[i.xy,i.yy,i.yz],[i.xz,i.yz,i.zz]];
}
function transpose(m: Matrix3): Matrix3 { return [[m[0][0],m[1][0],m[2][0]],[m[0][1],m[1][1],m[2][1]],[m[0][2],m[1][2],m[2][2]]]; }
function multiply(a: Matrix3,b: Matrix3): Matrix3 {
  return a.map((row,r)=>row.map((_,c)=>row.reduce((sum,v,k)=>sum+v*b[k][c],0)) as [number,number,number]) as Matrix3;
}
function multiplyVector(m: Matrix3,v: Vector3): Vector3 {
  return {x:m[0][0]*v.x+m[0][1]*v.y+m[0][2]*v.z,y:m[1][0]*v.x+m[1][1]*v.y+m[1][2]*v.z,z:m[2][0]*v.x+m[2][1]*v.y+m[2][2]*v.z};
}
function checkVector(v: Vector3,label:string):void {
  for(const [axis,value] of Object.entries(v)) if(!Number.isFinite(value)||Math.abs(value)>1e6) throw new Error(`${label}的${axis}分量必须是有限且有界的数值`);
}

/** Converts a body-local point into world coordinates using a normalized orientation quaternion. */
export function transformBodyLocalPointToWorld(localPoint:Vector3,positionWorld:Vector3,orientation:Quaternion):Vector3 {
  checkVector(localPoint,"局部位置"); checkVector(positionWorld,"世界位置");
  const rotated=multiplyVector(rotationMatrix(orientation),localPoint);
  return {x:positionWorld.x+rotated.x,y:positionWorld.y+rotated.y,z:positionWorld.z+rotated.z};
}

/** Rotates a symmetric body-local inertia tensor into the world frame: I_world = R I_local R^T. */
export function rotateInertiaTensorToWorld(localTensor:SymmetricInertiaTensor,orientation:Quaternion):SymmetricInertiaTensor {
  const rotation=rotationMatrix(orientation);
  const world=multiply(multiply(rotation,matrixTensor(localTensor)),transpose(rotation));
  return {xx:world[0][0],xy:(world[0][1]+world[1][0])/2,xz:(world[0][2]+world[2][0])/2,
    yy:world[1][1],yz:(world[1][2]+world[2][1])/2,zz:world[2][2]};
}

/** Rotates a body-local direction into world coordinates without applying translation. */
export function rotateBodyLocalVectorToWorld(localVector:Vector3,orientation:Quaternion):Vector3 {
  checkVector(localVector,"局部向量");
  return multiplyVector(rotationMatrix(orientation),localVector);
}