import { describe, expect, it } from "vitest";
import { buildRetargetPose, type RigSkeleton } from "./rig-retargeter";

const I: [number, number, number, number] = [0, 0, 0, 1];
const joint = (name: string, parentIndex: number, position: [number, number, number] = [0, 0, 0],
  quaternion: [number, number, number, number] = I) => ({
  name, parentIndex, position, quaternion, scale: [1, 1, 1] as [number, number, number]
});
const rig = (...joints: RigSkeleton["joints"]): RigSkeleton => ({ joints });

function config() {
  const sourceRest = rig(joint("root", -1), joint("arm", 0, [0, 1, 0]));
  const sourceCurrent = rig(joint("root", -1), joint("arm", 0, [0, 1, 0]));
  const targetRest = rig(joint("pelvis", -1, [1, 0, 0]), joint("upperArm", 0, [0, 2, 0]));
  return {
    sourceRest, sourceCurrent, targetRest, sourceToTargetBasis: I,
    mappings: [
      { source: "root", target: "pelvis", translationScale: 1, allowTranslation: true },
      { source: "arm", target: "upperArm", translationScale: 2, allowTranslation: false }
    ]
  };
}

describe("buildRetargetPose", () => {
  it("maps identity motion to the exact target rest pose", () => {
    const result = buildRetargetPose(config());
    expect(result.map((j) => j.position)).toEqual([[1, 0, 0], [0, 2, 0]]);
    expect(result[0].quaternion).toEqual(I);
    expect(result[1].quaternion).toEqual(I);
  });

  it("accepts explicit mapping entries in any order", () => {
    const c = config();
    c.mappings.reverse();
    expect(buildRetargetPose(c).map((j) => j.name)).toEqual(["pelvis", "upperArm"]);
  });

  it("maps a rest-relative rotation delta onto a non-identity target rest rotation", () => {
    const c = config();
    const sourceRestRotation = [0, Math.SQRT1_2, 0, Math.SQRT1_2] as [number, number, number, number];
    const delta = [0, 0, Math.SQRT1_2, Math.SQRT1_2] as [number, number, number, number];
    const targetRestRotation = [Math.SQRT1_2, 0, 0, Math.SQRT1_2] as [number, number, number, number];
    c.sourceRest.joints[1].quaternion = sourceRestRotation;
    const sourceRestQ = new (awaitQuaternion())(...sourceRestRotation);
    const deltaQ = new (awaitQuaternion())(...delta);
    c.sourceCurrent.joints[1].quaternion = sourceRestQ.multiply(deltaQ).toArray() as [number, number, number, number];
    c.targetRest.joints[1].quaternion = targetRestRotation;
    const result = buildRetargetPose(c);
    const expected = new (awaitQuaternion())(...targetRestRotation)
      .multiply(new (awaitQuaternion())(...delta)).normalize().toArray();
    result[1].quaternion.forEach((v, i) => expect(v).toBeCloseTo(expected[i]));
  });

  it("converts rotation and root translation through the declared basis", () => {
    const c = config();
    c.sourceCurrent.joints[0].position = [1, 0, 0];
    c.sourceCurrent.joints[1].quaternion = [0, 0, Math.SQRT1_2, Math.SQRT1_2];
    c.sourceToTargetBasis = [0, 0, Math.SQRT1_2, Math.SQRT1_2];
    const result = buildRetargetPose(c);
    expect(result[0].position[0]).toBeCloseTo(1);
    expect(result[0].position[1]).toBeCloseTo(1);
    expect(result[1].quaternion[2]).toBeCloseTo(Math.SQRT1_2);
  });

  it("applies explicit translation scaling only to enabled joints", () => {
    const c = config();
    c.sourceCurrent.joints[0].position = [0.5, 0, 0];
    c.sourceCurrent.joints[1].position = [0, 3, 0];
    const result = buildRetargetPose(c);
    expect(result[0].position).toEqual([1.5, 0, 0]);
    expect(result[1].position).toEqual([0, 2, 0]);
  });

  it("rejects missing mappings, duplicate targets, and mapped hierarchy mismatch", () => {
    const c = config();
    c.mappings[1].source = "missing";
    expect(() => buildRetargetPose(c)).toThrow(/Missing source joint/);
    const d = config();
    d.mappings[1].target = "pelvis";
    expect(() => buildRetargetPose(d)).toThrow(/one-to-one/);

    const sourceRest = rig(joint("root", -1), joint("arm", 0), joint("hand", 1));
    const sourceCurrent = rig(joint("root", -1), joint("arm", 0), joint("hand", 1));
    const targetRest = rig(joint("pelvis", -1), joint("upperArm", 0), joint("handTarget", 0));
    expect(() => buildRetargetPose({
      sourceRest, sourceCurrent, targetRest, sourceToTargetBasis: I,
      mappings: [
        { source: "root", target: "pelvis", translationScale: 1, allowTranslation: true },
        { source: "arm", target: "upperArm", translationScale: 1, allowTranslation: false },
        { source: "hand", target: "handTarget", translationScale: 1, allowTranslation: false }
      ]
    })).toThrow(/Mapped parent hierarchy mismatch/);
  });

  it("rejects invalid quaternions, non-finite values and mismatched source topology", () => {
    const c = config();
    c.sourceRest.joints[0].quaternion = [0, 0, 0, 0];
    expect(() => buildRetargetPose(c)).toThrow(/invalid transform/);
    const d = config();
    d.sourceCurrent.joints[1].position[0] = Number.NaN;
    expect(() => buildRetargetPose(d)).toThrow(/invalid transform/);
    const e = config();
    e.sourceCurrent.joints[1].parentIndex = -1;
    expect(() => buildRetargetPose(e)).toThrow(/exactly one root|does not match/);
    expect(() => buildRetargetPose({ ...config(), mappings: undefined as never }))
      .toThrow(/explicit mappings array/);
  });
});

// Keep the test's quaternion math on the same Three.js convention as production.
import * as THREE from "three";
function awaitQuaternion() { return THREE.Quaternion; }
