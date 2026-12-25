import { describe, expect, it } from "vitest";
import {
  calibrateCoordinateBases,
  convertVectorBetweenBases,
  type Basis3
} from "./coordinate-basis-calibration";

const identity: Basis3 = [1, 0, 0, 0, 1, 0, 0, 0, 1];
const rotateZ90: Basis3 = [0, -1, 0, 1, 0, 0, 0, 0, 1];

describe("coordinate basis calibration", () => {
  it("returns identity for matching coordinate bases", () => {
    const result = calibrateCoordinateBases(identity, identity);
    expect(result.sourceToTargetQuaternion[0]).toBeCloseTo(0);
    expect(result.sourceToTargetQuaternion[1]).toBeCloseTo(0);
    expect(result.sourceToTargetQuaternion[2]).toBeCloseTo(0);
    expect(Math.abs(result.sourceToTargetQuaternion[3])).toBeCloseTo(1);
    expect(result.angularCorrectionRadians).toBeCloseTo(0);
    expect(convertVectorBetweenBases([1, 2, 3], result)).toEqual([1, 2, 3]);
  });

  it("converts vectors from source axes into target axes", () => {
    const result = calibrateCoordinateBases(identity, rotateZ90);
    const converted = convertVectorBetweenBases([1, 0, 0], result);
    expect(converted[0]).toBeCloseTo(0);
    expect(converted[1]).toBeCloseTo(-1);
    expect(converted[2]).toBeCloseTo(0);
    expect(result.angularCorrectionRadians).toBeCloseTo(Math.PI / 2);
  });

  it("rejects non-orthogonal, left-handed, and invalid bases", () => {
    expect(() => calibrateCoordinateBases(
      [1, 0.2, 0, 0, 1, 0, 0, 0, 1], identity
    )).toThrow(/orthonormal/);
    expect(() => calibrateCoordinateBases(
      [-1, 0, 0, 0, 1, 0, 0, 0, 1], identity
    )).toThrow(/right-handed/);
    expect(() => calibrateCoordinateBases(
      [1, 0, 0, 0, Number.NaN, 0, 0, 0, 1], identity
    )).toThrow(/finite/);
  });

  it("rejects invalid vectors and tolerance", () => {
    const calibration = calibrateCoordinateBases(identity, identity);
    expect(() => convertVectorBetweenBases([0, Number.POSITIVE_INFINITY, 0], calibration))
      .toThrow(/finite/);
    expect(() => calibrateCoordinateBases(identity, identity, 0)).toThrow(/tolerance/);
  });
});
