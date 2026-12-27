import { describe, expect, it } from "vitest";
import * as THREE from "three";
import type { RigJointMapping, RigSkeleton } from "./rig-retargeter";
import { createMhrSimulationPoseRequest } from "./mhr-simulation-retarget-request";

function rig(prefix: string): RigSkeleton {
  return {
    joints: Array.from({ length: 127 }, (_, index) => ({
      name: `${prefix}_${index}`,
      parentIndex: index === 0 ? -1 : index - 1,
      position: [0, index === 0 ? 0 : 0.01, 0] as [number, number, number],
      quaternion: [0, 0, 0, 1] as [number, number, number, number],
      scale: [1, 1, 1] as [number, number, number]
    }))
  };
}

function mappings(): RigJointMapping[] {
  return Array.from({ length: 127 }, (_, index) => ({
    source: `source_${index}`,
    target: `mhr_${index}`,
    translationScale: 1,
    allowTranslation: false
  }));
}

describe("createMhrSimulationPoseRequest", () => {
  it("builds a viewport request through a complete explicit retarget profile", () => {
    const sourceRest = rig("source");
    const sourceCurrent = rig("source");
    const targetRest = rig("mhr");
    sourceCurrent.joints[12].quaternion = new THREE.Quaternion()
      .setFromEuler(new THREE.Euler(0.2, -0.1, 0.3, "XYZ"))
      .toArray() as [number, number, number, number];

    const request = createMhrSimulationPoseRequest({
      requestId: "sim-frame-0001",
      sourceRest, sourceCurrent, targetRest,
      sourceToTargetBasis: [0, 0, 0, 1],
      mappings: mappings()
    });

    expect(request.requestId).toBe("sim-frame-0001");
    expect(request.targetCurrent.joints).toHaveLength(127);
    expect(request.targetCurrent.joints[12].name).toBe("mhr_12");
    expect(request.targetCurrent.joints[12].quaternion[3]).toBeCloseTo(
      sourceCurrent.joints[12].quaternion[3], 6
    );
  });

  it("rejects incomplete mappings, duplicate IDs and non-127 target rigs", () => {
    const sourceRest = rig("source");
    const sourceCurrent = rig("source");
    const targetRest = rig("mhr");
    expect(() => createMhrSimulationPoseRequest({
      requestId: "x", sourceRest, sourceCurrent, targetRest,
      sourceToTargetBasis: [0, 0, 0, 1], mappings: mappings().filter(mapping => mapping.source !== "source_125")
    })).toThrow(/Missing source joint mapping|Mapped parent hierarchy mismatch/);

    expect(() => createMhrSimulationPoseRequest({
      requestId: " ", sourceRest, sourceCurrent, targetRest,
      sourceToTargetBasis: [0, 0, 0, 1], mappings: mappings()
    })).toThrow(/unique request ID/);

    expect(() => createMhrSimulationPoseRequest({
      requestId: "x", sourceRest, sourceCurrent,
      targetRest: { joints: targetRest.joints.slice(1) },
      sourceToTargetBasis: [0, 0, 0, 1], mappings: mappings()
    })).toThrow(/127-joint/);
  });
});
