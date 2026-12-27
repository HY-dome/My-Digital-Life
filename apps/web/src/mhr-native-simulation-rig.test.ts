import { describe, expect, it } from "vitest";
import {
  createMhrNativeIdentityMappings,
  createMhrNativeSimulationPoseRequest,
  createMhrNativeSimulationSkeleton
} from "./mhr-native-simulation-rig";
import type { RigSkeleton } from "./rig-retargeter";

function makeMhrRig(): RigSkeleton {
  return {
    joints: Array.from({ length: 127 }, (_, index) => ({
      name: index === 0 ? "body_world" : `joint_${index}`,
      parentIndex: index === 0 ? -1 : index - 1,
      position: [0, index === 0 ? 0.9 : 0.01, 0],
      quaternion: [0, 0, 0, 1],
      scale: [1, 1, 1]
    }))
  };
}

describe("MHR native simulation rig adapter", () => {
  it("converts the actual MHR rig contract without changing its hierarchy or local transforms", () => {
    const rig = makeMhrRig();
    const result = createMhrNativeSimulationSkeleton(rig);
    expect(result.skeleton).toHaveLength(127);
    expect(result.skeleton[0]).toMatchObject({
      joint_id: "mhr:body_world",
      parent_joint_id: null,
      local_position_m: { x: 0, y: 0.9, z: 0 }
    });
    expect(result.skeleton[1].parent_joint_id).toBe("mhr:body_world");
    expect(result.rigJointNames["mhr:joint_126"]).toBe("joint_126");
  });

  it("creates a complete identity mapping for the same MHR rig only", () => {
    const mappings = createMhrNativeIdentityMappings(makeMhrRig());
    expect(mappings).toHaveLength(127);
    expect(mappings[0]).toEqual({
      source: "body_world", target: "body_world",
      translationScale: 1, allowTranslation: false
    });
    expect(new Set(mappings.map(item => item.target)).size).toBe(127);
  });

  it("builds a viewport request with an identity MHR-to-MHR retarget", () => {
    const rest = makeMhrRig();
    const current: RigSkeleton = {
      joints: rest.joints.map((joint, index) => index === 2
        ? { ...joint, quaternion: [0, 0, Math.SQRT1_2, Math.SQRT1_2] }
        : { ...joint })
    };
    const request = createMhrNativeSimulationPoseRequest({
      requestId: "native-mhr-frame-1", targetRest: rest, targetCurrent: current
    });
    expect(request.requestId).toBe("native-mhr-frame-1");
    expect(request.targetCurrent.joints).toHaveLength(127);
    expect(request.targetCurrent.joints[2].quaternion[2]).toBeCloseTo(Math.SQRT1_2);
    expect(request.targetCurrent.joints[1].quaternion).toEqual([0, 0, 0, 1]);
  });

  it("rejects non-unit scale rather than silently dropping it in the dynamics skeleton", () => {
    const rig = makeMhrRig();
    rig.joints[12] = { ...rig.joints[12], scale: [1, 1.1, 1] };
    expect(() => createMhrNativeSimulationSkeleton(rig)).toThrow(/non-unit-scaled/);
  });

  it("rejects a non-127 rig", () => {
    const rig = makeMhrRig();
    rig.joints.pop();
    expect(() => createMhrNativeIdentityMappings(rig)).toThrow(/127-joint/);
  });
});
