import { describe, expect, it } from "vitest";
import { parseTorqueAxis } from "./MuscleControlPanel";

describe("muscle torque axis input", () => {
  it("parses a finite three-dimensional axis", () => {
    expect(parseTorqueAxis("0, 0, 1")).toEqual([0, 0, 1]);
    expect(parseTorqueAxis("-0.5, 0.5, 0")).toEqual([-0.5, 0.5, 0]);
  });

  it("rejects malformed, zero and unbounded axes", () => {
    expect(() => parseTorqueAxis("0,1")).toThrow();
    expect(() => parseTorqueAxis("0,0,0")).toThrow();
    expect(() => parseTorqueAxis("0,0,Infinity")).toThrow();
    expect(() => parseTorqueAxis("0,0,1.1")).toThrow();
  });
});
