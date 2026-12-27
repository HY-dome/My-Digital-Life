import { describe, expect, it } from "vitest";
import { rotateBodyLocalVectorToWorld, rotateInertiaTensorToWorld, transformBodyLocalPointToWorld } from "./human-rigid-body-transform";

const half=Math.SQRT1_2;
const quarterTurn={x:0,y:0,z:half,w:half};

describe("body-local and world coordinate transforms",()=>{
  it("rotates a local vector by the body orientation without translation",()=>{
    const result=rotateBodyLocalVectorToWorld({x:1,y:0,z:0},quarterTurn);
    expect(result.x).toBeCloseTo(0,12);
    expect(result.y).toBeCloseTo(1,12);
    expect(result.z).toBeCloseTo(0,12);
  });

  it("transforms a local point using rotation followed by world translation",()=>{
    const result=transformBodyLocalPointToWorld({x:1,y:0,z:0},{x:3,y:4,z:5},quarterTurn);
    expect(result.x).toBeCloseTo(3,12);
    expect(result.y).toBeCloseTo(5,12);
    expect(result.z).toBeCloseTo(5,12);
  });

  it("rotates the local inertia tensor using R I R transpose",()=>{
    const result=rotateInertiaTensorToWorld({xx:1,xy:0,xz:0,yy:2,yz:0,zz:3},quarterTurn);
    expect(result.xx).toBeCloseTo(2,12);
    expect(result.yy).toBeCloseTo(1,12);
    expect(result.zz).toBeCloseTo(3,12);
    expect(result.xy).toBeCloseTo(0,12);
  });

  it("preserves isotropic inertia under arbitrary orientation and rejects invalid inputs",()=>{
    const result=rotateInertiaTensorToWorld({xx:2,xy:0,xz:0,yy:2,yz:0,zz:2},{x:0.2,y:0.3,z:0.1,w:0.9});
    expect(result.xx).toBeCloseTo(2,10);
    expect(result.yy).toBeCloseTo(2,10);
    expect(result.zz).toBeCloseTo(2,10);
    expect(()=>rotateInertiaTensorToWorld({xx:1,xy:2,xz:0,yy:1,yz:0,zz:1},quarterTurn)).toThrow(/正定/);
    expect(()=>rotateBodyLocalVectorToWorld({x:1,y:0,z:0},{x:0,y:0,z:0,w:0})).toThrow(/四元数/);
  });
});