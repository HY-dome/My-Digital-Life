import { describe, expect, it } from "vitest";
import { getImportantPoseLandmarkIndices, summarizePoseLandmarks } from "./pose-landmark";

describe("pose landmark projection", () => {
  it("maps named body landmarks to source-image pixel coordinates", () => {
    const landmarks = Array.from({ length: 33 }, () => ({ x: 0.5, y: 0.25, visibility: 0.9 }));
    landmarks[11] = { x: 0.2, y: 0.3, visibility: 0.95 };
    const summary = summarizePoseLandmarks(landmarks, 1280, 720);
    const shoulder = summary.find(point => point.key === "left_shoulder");
    expect(shoulder).toMatchObject({
      index: 11, label: "左肩", xPx: 256, yPx: 216, visible: true,
    });
    expect(getImportantPoseLandmarkIndices()).toContain(11);
  });

  it("marks low-visibility points without silently discarding their coordinates", () => {
    const landmarks = Array.from({ length: 33 }, () => ({ x: 0.4, y: 0.6, visibility: 0.1 }));
    const wrist = summarizePoseLandmarks(landmarks, 640, 480).find(point => point.key === "left_wrist");
    expect(wrist?.visible).toBe(false);
    expect(wrist?.xPx).toBe(256);
  });

  it("rejects invalid source image dimensions", () => {
    expect(() => summarizePoseLandmarks([], 0, 480)).toThrow("图像宽高");
  });
});
