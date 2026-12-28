import { describe, expect, it } from "vitest";
import {
  createMhrNativeIdentityMappings,
  createMhrNativeSimulationPoseRequest,
  createMhrNativeSimulationPoseRequestFromRigFrame,
  createMhrNativeSimulationPoseRequestFromPersistedPose,
  createMhrNativeSimulationSkeleton,
  createMhrNativeSimulationSkeletonFromGlobal,
  mhrGlobalSkeletonToRigSkeleton
} from "./mhr-native-simulation-rig";
import type { MhrGlobalSkeleton } from "./mhr-skeleton-transforms";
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


  it("converts the actual MHR global runtime contract into a local rig without changing the basis", () => {
    const global: MhrGlobalSkeleton = {
      space: "global",
      coordinate_units: "meters",
      quaternion_order: "xyzw",
      scale_semantics: "uniform_multiplicative",
      joint_count: 127,
      joints: Array.from({ length: 127 }, (_, index) => ({
        index,
        name: index === 0 ? "body_world" : `joint_${index}`,
        parent_index: index === 0 ? -1 : index - 1,
        global_position_m: [0, 0.9 + index * 0.01, 0],
        global_rotation_xyzw: [0, 0, 0, 1],
        global_scale: 1
      }))
    };
    const rig = mhrGlobalSkeletonToRigSkeleton(global);
    expect(rig.joints).toHaveLength(127);
    expect(rig.joints[0].position[1]).toBeCloseTo(0.9);
    expect(rig.joints[1].position[1]).toBeCloseTo(0.01);
    expect(rig.joints[126].parentIndex).toBe(125);
    expect(createMhrNativeSimulationSkeletonFromGlobal(global).skeleton).toHaveLength(127);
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


  describe("timestamped native trajectory frame adapter", () => {
    it("accepts one frame only when it matches the reviewed native MHR rig topology", () => {
      const rest = makeMhrRig();
      const current: RigSkeleton = {
        joints: rest.joints.map((joint, index) => index === 8
          ? { ...joint, quaternion: [0, 0, Math.sin(0.2), Math.cos(0.2)] }
          : { ...joint })
      };
      const request = createMhrNativeSimulationPoseRequestFromRigFrame({
        requestId: "native-trajectory-0008",
        frame: { timestampMs: 1080, skeleton: current },
        targetRest: rest
      });
      expect(request.requestId).toBe("native-trajectory-0008");
      expect(request.targetCurrent.joints).toHaveLength(127);
      expect(request.targetCurrent.joints[8].quaternion[2]).toBeCloseTo(Math.sin(0.2));
    });

    it("rejects missing frames, invalid timestamps, and cross-topology rigs", () => {
      const rest = makeMhrRig();
      const base = { requestId: "native-trajectory-invalid", targetRest: rest };
      expect(() => createMhrNativeSimulationPoseRequestFromRigFrame({
        ...base, frame: null as never
      })).toThrow(/finite timestamp/);
      expect(() => createMhrNativeSimulationPoseRequestFromRigFrame({
        ...base, frame: { timestampMs: Number.POSITIVE_INFINITY, skeleton: rest }
      })).toThrow(/finite timestamp/);
      const mismatched = makeMhrRig();
      mismatched.joints[30] = { ...mismatched.joints[30], name: "unreviewed_joint" };
      expect(() => createMhrNativeSimulationPoseRequestFromRigFrame({
        ...base, frame: { timestampMs: 1200, skeleton: mismatched }
      })).toThrow(/topology must exactly match/);
      expect(() => createMhrNativeSimulationPoseRequestFromRigFrame({
        ...base, frame: { timestampMs: 1200, skeleton: { joints: rest.joints.slice(1) } }
      })).toThrow(/127 joints/);
    });
  });


describe("persisted server body-pose bridge", () => {
  function makeDocument(rest: RigSkeleton) {
    const current = rest.joints.map((joint, index) => ({
      index,
      name: joint.name,
      parent_index: joint.parentIndex,
      local_position_m: [...joint.position],
      local_rotation_xyzw: index === 4
        ? [0, 0, Math.sin(0.15), Math.cos(0.15)]
        : [...joint.quaternion],
      local_scale: joint.scale[0]
    }));
    return {
      schema: "digital-life.body-rig-pose.v1",
      rig: {
        joint_count: 127,
        hierarchy: rest.joints.map((joint, index) => ({
          index, name: joint.name, parent_index: joint.parentIndex
        })),
        rest_pose: rest.joints.map((joint) => ({
          local_position_m: [...joint.position],
          local_rotation_xyzw: [...joint.quaternion],
          local_scale: joint.scale[0]
        }))
      },
      pose: {
        revision: 3,
        root_position_m: [0, 0, 0],
        local_transforms: current
      }
    };
  }

  it("builds a native MHR viewport request from a matching persisted 127-joint pose", () => {
    const rest = makeMhrRig();
    const request = createMhrNativeSimulationPoseRequestFromPersistedPose({
      requestId: "persisted-body-pose-3",
      document: makeDocument(rest),
      targetRest: rest
    });
    expect(request.requestId).toBe("persisted-body-pose-3");
    expect(request.targetCurrent.joints).toHaveLength(127);
    expect(request.targetCurrent.joints[4].quaternion[2]).toBeCloseTo(Math.sin(0.15));
  });

  it("rejects foreign topology, mismatched rest pose and root translation", () => {
    const rest = makeMhrRig();
    const topology = makeDocument(rest);
    topology.rig.hierarchy[40].name = "unreviewed_joint";
    expect(() => createMhrNativeSimulationPoseRequestFromPersistedPose({
      requestId: "bad-topology", document: topology, targetRest: rest
    })).toThrow(/topology must exactly match/);

    const restMismatch = makeDocument(rest);
    restMismatch.rig.rest_pose[8].local_position_m[1] += 0.02;
    expect(() => createMhrNativeSimulationPoseRequestFromPersistedPose({
      requestId: "bad-rest", document: restMismatch, targetRest: rest
    })).toThrow(/rest pose does not match/);

    const translated = makeDocument(rest);
    translated.pose.root_position_m = [0.1, 0, 0];
    expect(() => createMhrNativeSimulationPoseRequestFromPersistedPose({
      requestId: "root-translation", document: translated, targetRest: rest
    })).toThrow(/root translation is not supported/);
  });

  it("rejects incomplete or non-native persisted rigs", () => {
    const rest = makeMhrRig();
    const document = makeDocument(rest);
    document.rig.joint_count = 126;
    expect(() => createMhrNativeSimulationPoseRequestFromPersistedPose({
      requestId: "short-rig", document, targetRest: rest
    })).toThrow(/complete 127-joint/);
  });
});
