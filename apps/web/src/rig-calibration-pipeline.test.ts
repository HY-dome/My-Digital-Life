import { describe, expect, it } from "vitest";
import {
  buildRigCalibrationReport,
  createApprovedRetargetConfig
} from "./rig-calibration-pipeline";
import type { RigSkeleton } from "./rig-retargeter";

const joint = (name: string, parentIndex: number, position: [number, number, number],
  quaternion: [number, number, number, number] = [0, 0, 0, 1]) => ({
  name, parentIndex, position, quaternion, scale: [1, 1, 1] as [number, number, number]
});
const rig = (...joints: RigSkeleton["joints"]): RigSkeleton => ({ joints });
const sourceRest = rig(
  joint("root", -1, [0, 0, 0]),
  joint("arm", 0, [0, 1, 0])
);
const targetRest = rig(
  joint("pelvis", -1, [0, 0, 0]),
  joint("upperArm", 0, [0, 2, 0], [0, 0, Math.SQRT1_2, Math.SQRT1_2])
);
const pairs = [
  { source: "root", target: "pelvis" },
  { source: "arm", target: "upperArm" }
];
const calibration = {
  sourceToTargetQuaternion: [0, 0, 0, 1] as [number, number, number, number],
  sourceToTargetMatrix: [1, 0, 0, 0, 1, 0, 0, 0, 1] as [
    number, number, number, number, number, number, number, number, number
  ],
  angularCorrectionRadians: 0
};

describe("rig calibration pipeline", () => {
  it("reports structure compatibility and rest-rotation differences", () => {
    const report = buildRigCalibrationReport(sourceRest, targetRest, pairs);
    expect(report.structure.compatible).toBe(true);
    expect(report.canGenerateConfig).toBe(true);
    expect(report.restRotations[0].differenceRadians).toBeCloseTo(0);
    expect(report.restRotations[1].differenceRadians).toBeCloseTo(Math.PI / 2);
  });

  it("creates config only from approved pairs and explicit translation policies", () => {
    const config = createApprovedRetargetConfig(
      sourceRest, sourceRest, targetRest, pairs,
      {
        root: { translationScale: 1, allowTranslation: true },
        arm: { translationScale: 0, allowTranslation: false }
      },
      calibration
    );
    expect(config.mappings).toEqual([
      { source: "root", target: "pelvis", translationScale: 1, allowTranslation: true },
      { source: "arm", target: "upperArm", translationScale: 0, allowTranslation: false }
    ]);
    expect(config.sourceToTargetBasis).toEqual([0, 0, 0, 1]);
  });

  it("refuses config generation for incompatible hierarchy or missing policies", () => {
    const mismatched = rig(
      joint("pelvis", -1, [0, 0, 0]),
      joint("helper", 0, [0, 1, 0]),\n      joint("upperArm", 1, [0, 1, 0])
    );
    expect(() => createApprovedRetargetConfig(
      sourceRest, sourceRest, mismatched, pairs,
      { root: { translationScale: 1, allowTranslation: true },
        arm: { translationScale: 1, allowTranslation: false } },
      calibration
    )).toThrow(/calibration failed/);

    expect(() => createApprovedRetargetConfig(
      sourceRest, sourceRest, targetRest, pairs,
      { root: { translationScale: 1, allowTranslation: true } },
      calibration
    )).toThrow(/explicit valid translation policy/);
  });

  it("refuses an empty mapping set and invalid basis calibration", () => {
    expect(buildRigCalibrationReport(sourceRest, targetRest, []).canGenerateConfig).toBe(false);
    expect(() => createApprovedRetargetConfig(
      sourceRest, sourceRest, targetRest, pairs,
      { root: { translationScale: 1, allowTranslation: true },
        arm: { translationScale: 1, allowTranslation: false } },
      { ...calibration, sourceToTargetQuaternion: [0, 0, 0, 0] }
    )).toThrow(/basis calibration/);
  });
});
