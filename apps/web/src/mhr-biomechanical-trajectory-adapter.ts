import type { RigSkeleton } from "./rig-retargeter";
import type { SkeletonJointDefinition } from "./human-skeleton-hierarchy";
import type { MhrBiomechanicalJointMapping } from "./mhr-biomechanical-joint-mapping-audit";
import { createMhrNativeActuatorsFromAuditedMappings } from "./mhr-biomechanical-actuator-bridge";
import { createTimestampedRigFramesFromTrajectory } from "./human-revolute-trajectory-playback";

/**
 * Adapts a completed revolute-coordinate trajectory into timestamped MHR-native
 * rig frames. The declared source coordinate order must exactly match the
 * independently audited mapping order. No anatomical mapping is inferred.
 */
export function createMhrNativeFramesFromBiomechanicalTrajectory(input: {
  trajectoryStatus: "completed" | "aborted";
  startTimestampMs: number;
  sourceSkeleton: SkeletonJointDefinition[];
  targetMhrRig: RigSkeleton;
  mappings: MhrBiomechanicalJointMapping[];
  trajectoryCoordinateOrder: string[];
  trajectoryFrames: Array<{ generalized_position_radians: number[] }>;
  elapsedSecondsPerFrame: number[];
}) {
  if (input.trajectoryStatus !== "completed") {
    throw new Error("只有完整完成的生物力学轨迹才能转换为 MHR 原生帧");
  }
  if (!Array.isArray(input.trajectoryFrames) || input.trajectoryFrames.length === 0) {
    throw new Error("生物力学轨迹必须包含至少一帧");
  }
  if (!Array.isArray(input.trajectoryCoordinateOrder) ||
      input.trajectoryCoordinateOrder.length === 0 ||
      new Set(input.trajectoryCoordinateOrder).size !== input.trajectoryCoordinateOrder.length) {
    throw new Error("轨迹广义坐标顺序必须是非空且唯一的关节 ID 列表");
  }
  if (!Array.isArray(input.elapsedSecondsPerFrame) ||
      input.elapsedSecondsPerFrame.length !== input.trajectoryFrames.length) {
    throw new Error("轨迹时间步数量必须与轨迹姿态帧数量一致");
  }

  const initialPositions = input.trajectoryFrames[0].generalized_position_radians;
  if (!Array.isArray(initialPositions) || initialPositions.length !== input.trajectoryCoordinateOrder.length) {
    throw new Error("首帧广义坐标维度与显式轨迹坐标顺序不一致");
  }
  const sourceAnglesRadians = Object.fromEntries(
    input.trajectoryCoordinateOrder.map((jointId, index) => [jointId, initialPositions[index]])
  );
  const bridge = createMhrNativeActuatorsFromAuditedMappings({
    sourceSkeleton: input.sourceSkeleton,
    targetMhrRig: input.targetMhrRig,
    mappings: input.mappings,
    sourceAnglesRadians
  });

  if (bridge.sourceCoordinateOrder.length !== input.trajectoryCoordinateOrder.length ||
      bridge.sourceCoordinateOrder.some((jointId, index) => jointId !== input.trajectoryCoordinateOrder[index])) {
    throw new Error("轨迹广义坐标顺序必须与通过审核的 MHR 映射顺序完全一致");
  }

  const converted = createTimestampedRigFramesFromTrajectory({
    trajectory_status: input.trajectoryStatus,
    start_timestamp_ms: input.startTimestampMs,
    skeleton: bridge.targetSkeleton,
    actuators: bridge.actuators,
    rig_joint_names: bridge.rigJointNames,
    trajectory_frames: input.trajectoryFrames,
    elapsed_seconds_per_frame: input.elapsedSecondsPerFrame
  });

  return {
    ...converted,
    mappingAudit: bridge.audit,
    sourceCoordinateOrder: bridge.sourceCoordinateOrder,
    targetCoordinateOrder: bridge.targetCoordinateOrder,
    model_status: "sandbox_estimate" as const,
    execution: "not_executed" as const,
    assumptions: [
      ...converted.assumptions,
      "源轨迹坐标顺序必须与映射清单顺序逐项一致；不按名称猜测或自动重排。",
      "映射必须包含经审核的源到 MHR 局部坐标基变换；目标 MHR 骨架来自真实 127 关节 Rig 输入。",
      "输出是 MHR 原生局部姿态帧，可交给现有时间戳缓冲区和单请求播放控制器；本函数不执行渲染或真实权重推理。",
      "轨迹的生物力学真实性取决于上游模型、参数和积分器；本适配器不对动作生理真实性作出额外保证。"
    ]
  };
}


/** 直接适配 runRevoluteChainTrajectory 的完整输出，保留每步实际积分时长。 */
export function createMhrNativeFramesFromCompletedRevoluteTrajectory(input: {
  trajectory: {
    status: "completed" | "aborted";
    completed_frames: Array<{
      generalized_position_radians: number[];
      elapsed_seconds: number;
    }>;
  };
  startTimestampMs: number;
  sourceSkeleton: SkeletonJointDefinition[];
  targetMhrRig: RigSkeleton;
  mappings: MhrBiomechanicalJointMapping[];
  trajectoryCoordinateOrder: string[];
}) {
  if (!input.trajectory || input.trajectory.status !== "completed") {
    throw new Error("只有完整完成的旋转关节动力学轨迹才能转换为 MHR 帧");
  }
  if (!Array.isArray(input.trajectory.completed_frames) || input.trajectory.completed_frames.length === 0) {
    throw new Error("已完成的旋转关节轨迹没有可转换的积分帧");
  }
  return createMhrNativeFramesFromBiomechanicalTrajectory({
    trajectoryStatus: "completed",
    startTimestampMs: input.startTimestampMs,
    sourceSkeleton: input.sourceSkeleton,
    targetMhrRig: input.targetMhrRig,
    mappings: input.mappings,
    trajectoryCoordinateOrder: input.trajectoryCoordinateOrder,
    trajectoryFrames: input.trajectory.completed_frames,
    elapsedSecondsPerFrame: input.trajectory.completed_frames.map(frame => frame.elapsed_seconds)
  });
}
