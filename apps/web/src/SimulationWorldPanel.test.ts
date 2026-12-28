import { describe, expect, it } from "vitest";
import { worldPositionToPercent } from "./SimulationWorldPanel";

describe("simulation world coordinate projection", () => {
  it("maps the origin to the center of the top-down stage", () => {
    expect(worldPositionToPercent({ x: 0, z: 0 })).toEqual({ left: 50, top: 50 });
  });

  it("maps positive X right and positive Z upward", () => {
    expect(worldPositionToPercent({ x: 2, z: 1 })).toEqual({ left: 66, top: 42 });
  });

  it("clamps coordinates to the visible five-metre range", () => {
    expect(worldPositionToPercent({ x: 100, z: -100 })).toEqual({ left: 90, top: 90 });
  });

  it("treats missing or non-finite coordinates as the origin", () => {
    expect(worldPositionToPercent({ x: Number.NaN, z: Number.POSITIVE_INFINITY })).toEqual({ left: 50, top: 50 });
  });
});
