import { describe, expect, it } from "vitest";
import { createMhrNativeActuatorsFromAuditedMappings } from "./mhr-biomechanical-actuator-bridge";
import type { MhrBiomechanicalJointMapping } from "./mhr-biomechanical-joint-mapping-audit";
import type { RigSkeleton } from "./rig-retargeter";
import type { SkeletonJointDefinition } from "./human-skeleton-hierarchy";

const identity = { x: 0, y: 0, z: 0, w: 1 };
const sourceSkeleton: SkeletonJointDefinition[] = [
  { joint_id: "pelvis", parent_joint_id: null, local_position_m: { x: 0, y: 0, z: 0 }, local_orientation: identity },
  { joint_id: "hip_l", parent_joint_id: "pelvis", local_position_m: { x: 0, y: 0.1, z: 0 }, local_orientation: identity }
];
const targetMhrRig: RigSkeleton = {
  joints: Array.from({ length: 127 }, (_, index) => ({
    name: index === 0 ? "body_world" : `joint_${index}`,
    parentIndex: index === 0 ? -1 : index - 1,
    position: [0, 0, 0], quaternion: [0, 0, 0, 1], scale: [1, 1, 1]
  }))
};
function mapping(sourceJointId: string, targetMhrJointName: string, axisLocal = { x: 1, y: 0, z: 0 },
  sourceToTargetBasis: [number, number, number, number] = [0, 0, 0, 1]): MhrBiomechanicalJointMapping {
  return {
    sourceJointId, targetMhrJointName, axisLocal,
    minimumAngleRadians: -1, maximumAngleRadians: 1,
    coordinateFrame: "source_joint_local", sourceToTargetBasis,
    evidence: {
      sourceName: "Synthetic bridge fixture", sourceVersion: "test-1",
      sourceLocator: `fixture://${sourceJointId}`, method: "unit-test-only",
      reviewedAt: "2026-12-28", reviewer: "test", status: "verified"
    },
    validationStatus: "passed"
  };
}
const mappings = [
  mapping("pelvis", "body_world", { x: 0, y: 0, z: 1 }),
  mapping("hip_l", "joint_1", { x: 1, y: 0, z: 0 }, [0, 0, Math.SQRT1_2, Math.SQRT1_2])
];

describe("MHR biomechanical actuator bridge", () => {
  it("builds MHR-native actuators and rotates source axes through the explicit basis", () => {
    const result = createMhrNativeActuatorsFromAuditedMappings({
      sourceSkeleton, targetMhrRig, mappings,
      sourceAnglesRadians: { pelvis: 0, hip_l: 0.25 }
    });
    expect(result.audit.status).toBe("ready");
    expect(result.targetSkeleton).toHaveLength(127);
    expect(result.actuators).toHaveLength(2);
    expect(result.actuators[1].joint_id).toBe("mhr:joint_1");
    expect(result.actuators[1].axis_local.x).toBeCloseTo(0, 6);
    expect(result.actuators[1].axis_local.y).toBeCloseTo(1, 6);
    expect(result.actuators[1].angle_radians).toBe(0.25);
    expect(result.execution).toBe("not_executed");
  });

  it("rejects missing source angles and angles outside audited limits", () => {
    expect(() => createMhrNativeActuatorsFromAuditedMappings({
      sourceSkeleton, targetMhrRig, mappings,
      sourceAnglesRadians: { pelvis: 0 }
    })).toThrow(/缺少有限的源关节角度/);
    expect(() => createMhrNativeActuatorsFromAuditedMappings({
      sourceSkeleton, targetMhrRig, mappings,
      sourceAnglesRadians: { pelvis: 0, hip_l: 2 }
    })).toThrow(/超出审核限位/);
  });

  it("rejects incomplete mappings and target rigs without the MHR 127-joint contract", () => {
    expect(() => createMhrNativeActuatorsFromAuditedMappings({
      sourceSkeleton, targetMhrRig, mappings: [mappings[1]],
      sourceAnglesRadians: { hip_l: 0.1 }
    })).toThrow(/未完整通过/);
    expect(() => createMhrNativeActuatorsFromAuditedMappings({
      sourceSkeleton, targetMhrRig: { joints: targetMhrRig.joints.slice(0, 126) }, mappings,
      sourceAnglesRadians: { pelvis: 0, hip_l: 0.1 }
    })).toThrow(/127/);
  });

  it("rejects a mapped target joint absent from the MHR rig", () => {
    const invalidMappings = [
      mappings[0],
      mapping("hip_l", "unknown_mhr_joint")
    ];
    expect(() => createMhrNativeActuatorsFromAuditedMappings({
      sourceSkeleton, targetMhrRig, mappings: invalidMappings,
      sourceAnglesRadians: { pelvis: 0, hip_l: 0.1 }
    })).toThrow(/目标关节不存在/);
  });
});
