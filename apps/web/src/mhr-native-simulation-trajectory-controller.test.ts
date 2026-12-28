import { describe, expect, it, vi } from "vitest";
import { MhrNativeSimulationTrajectoryController } from "./mhr-native-simulation-trajectory-controller";
import type { RigSkeleton } from "./rig-retargeter";
import type { TimestampedRigFrame } from "./timestamped-rig-pose-buffer";

function rig(): RigSkeleton {
  return { joints: Array.from({ length: 127 }, (_, index) => ({
    name: index === 0 ? "body_world" : `joint_${index}`,
    parentIndex: index === 0 ? -1 : index - 1,
    position: [0, index === 0 ? 0.9 : 0.01, 0] as [number, number, number],
    quaternion: [0, 0, 0, 1] as [number, number, number, number],
    scale: [1, 1, 1] as [number, number, number]
  })) };
}
function frames(count = 3): TimestampedRigFrame[] {
  const base = rig();
  return Array.from({ length: count }, (_, index) => ({
    timestampMs: 1000 + index * 100,
    skeleton: { joints: base.joints.map(joint => ({ ...joint,
      position: [...joint.position] as [number, number, number],
      quaternion: [...joint.quaternion] as [number, number, number, number],
      scale: [...joint.scale] as [number, number, number]
    })) }
  }));
}
function setup(inputFrames = frames()) {
  const requests: Array<{ requestId: string; frameIndex: number }> = [];
  const onRequest = vi.fn((request: { requestId: string }, frameIndex: number) =>
    requests.push({ requestId: request.requestId, frameIndex }));
  const onCancelRequest = vi.fn();
  const onError = vi.fn();
  const controller = new MhrNativeSimulationTrajectoryController({
    frames: inputFrames, targetRest: rig(),
    options: { requestIdPrefix: "test-run", onRequest, onCancelRequest, onError }
  });
  return { controller, requests, onRequest, onCancelRequest, onError };
}

describe("MHR native simulation trajectory controller", () => {
  it("dispatches frames in timestamp order and completes only after the final acknowledgement", () => {
    const { controller, requests } = setup();
    controller.start(5000);
    expect(controller.pump(5000)).toBe(true);
    expect(requests[0].frameIndex).toBe(0);
    expect(controller.acknowledge({ requestId: requests[0].requestId, status: "applied" })).toBe(true);
    expect(controller.pump(5099)).toBe(false);
    expect(controller.pump(5100)).toBe(true);
    expect(requests[1].frameIndex).toBe(1);
    controller.acknowledge({ requestId: requests[1].requestId, status: "applied" });
    expect(controller.pump(5200)).toBe(true);
    controller.acknowledge({ requestId: requests[2].requestId, status: "applied" });
    expect(controller.state).toBe("completed");
    expect(controller.metrics.appliedFrames).toBe(3);
  });

  it("allows only one request in flight until the matching acknowledgement", () => {
    const { controller, requests } = setup();
    controller.start(0);
    expect(controller.pump(0)).toBe(true);
    expect(controller.pump(10000)).toBe(false);
    expect(requests).toHaveLength(1);
    controller.acknowledge({ requestId: requests[0].requestId, status: "applied" });
    expect(controller.pump(10000)).toBe(true);
    expect(requests).toHaveLength(2);
  });

  it("pauses the playback clock and resumes without skipping the next frame", () => {
    const { controller, requests } = setup();
    controller.start(1000);
    controller.pump(1000);
    controller.acknowledge({ requestId: requests[0].requestId, status: "applied" });
    controller.pause(1050);
    expect(controller.pump(5000)).toBe(false);
    controller.resume(2000);
    expect(controller.pump(2049)).toBe(false);
    expect(controller.pump(2050)).toBe(true);
    expect(requests[1].frameIndex).toBe(1);
  });

  it("stops and invalidates an in-flight request", () => {
    const { controller, requests, onCancelRequest } = setup();
    controller.start(0);
    controller.pump(0);
    controller.stop();
    expect(controller.state).toBe("stopped");
    expect(onCancelRequest).toHaveBeenCalledWith(requests[0].requestId);
    expect(controller.acknowledge({ requestId: requests[0].requestId, status: "applied" })).toBe(false);
    expect(controller.pump(1000)).toBe(false);
  });

  it("ignores stale and duplicate acknowledgements", () => {
    const { controller, requests } = setup();
    controller.start(0);
    controller.pump(0);
    expect(controller.acknowledge({ requestId: "old-request", status: "applied" })).toBe(false);
    expect(controller.acknowledge({ requestId: requests[0].requestId, status: "applied" })).toBe(true);
    expect(controller.acknowledge({ requestId: requests[0].requestId, status: "applied" })).toBe(false);
  });

  it("records round-trip metrics from successful frames", () => {
    const { controller, requests } = setup([frames(1)[0]]);
    controller.start(0);
    controller.pump(0);
    controller.acknowledge({ requestId: requests[0].requestId, status: "applied",
      solveResidualRms: 0.001, roundTripPositionRmsM: 0.002, rotationMaxDegrees: 0.3 });
    expect(controller.metrics).toMatchObject({
      appliedFrames: 1, lastSolveResidualRms: 0.001,
      lastRoundTripPositionRmsM: 0.002, lastRotationMaxDegrees: 0.3
    });
    expect(controller.state).toBe("completed");
  });

  it("enters an error state and reports a failed viewport result", () => {
    const { controller, requests, onError, onCancelRequest } = setup([frames(1)[0]]);
    controller.start(0);
    controller.pump(0);
    controller.acknowledge({ requestId: requests[0].requestId, status: "failed", detail: "solve failed" });
    expect(controller.state).toBe("error");
    expect(onError).toHaveBeenCalledWith(expect.objectContaining({ message: "solve failed" }));
    expect(controller.metrics.failedFrames).toBe(1);
    expect(onCancelRequest).not.toHaveBeenCalled();
  });

  it("rejects empty, unordered, duplicate-time and mismatched-topology trajectories", () => {
    expect(() => setup([])).toThrow(/at least one frame/);
    expect(() => setup([frames(2)[1], frames(2)[0]])).toThrow(/strictly increasing/);
    expect(() => setup([frames(2)[0], { ...frames(2)[1], timestampMs: 1000 }])).toThrow(/strictly increasing/);
    const mismatched = frames(1)[0];
    mismatched.skeleton.joints[40] = { ...mismatched.skeleton.joints[40], name: "unreviewed" };
    expect(() => setup([mismatched])).toThrow(/topology must exactly match/);
  });


  it("rejects non-finite positions, non-normalized rotations and non-positive scales before playback", () => {
    const badPosition = frames(1)[0];
    badPosition.skeleton.joints[12].position[1] = Number.NaN;
    expect(() => setup([badPosition])).toThrow(/invalid position/);

    const badRotation = frames(1)[0];
    badRotation.skeleton.joints[18].quaternion = [0, 0, 0, 0];
    expect(() => setup([badRotation])).toThrow(/quaternion must be normalized/);

    const badScale = frames(1)[0];
    badScale.skeleton.joints[27].scale = [1, 0, 1];
    expect(() => setup([badScale])).toThrow(/invalid positive scale/);
  });

  it("rejects malformed rest-rig hierarchy before creating a playback session", () => {
    const badRest = rig();
    badRest.joints[0].parentIndex = 1;
    expect(() => new MhrNativeSimulationTrajectoryController({
      frames: frames(1), targetRest: badRest, options: { onRequest: vi.fn() }
    })).toThrow(/exactly one root|hierarchy contains a cycle/);
  });

  it("rejects non-finite playback clock values", () => {
    const { controller } = setup();
    expect(() => controller.start(Number.NaN)).toThrow(/clock must be finite/);
  });
});
