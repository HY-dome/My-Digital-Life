export type PoseLandmark = {
  x: number;
  y: number;
  z?: number;
  visibility?: number;
  presence?: number;
};

export type PoseLandmarkSummary = {
  index: number;
  key: string;
  label: string;
  xPx: number;
  yPx: number;
  visibility: number | null;
  visible: boolean;
};

const IMPORTANT_LANDMARKS: Array<[number, string, string]> = [
  [0, "nose", "鼻尖"],
  [11, "left_shoulder", "左肩"],
  [12, "right_shoulder", "右肩"],
  [13, "left_elbow", "左肘"],
  [14, "right_elbow", "右肘"],
  [15, "left_wrist", "左腕"],
  [16, "right_wrist", "右腕"],
  [23, "left_hip", "左髋"],
  [24, "right_hip", "右髋"],
  [25, "left_knee", "左膝"],
  [26, "right_knee", "右膝"],
  [27, "left_ankle", "左踝"],
  [28, "right_ankle", "右踝"],
];

export function summarizePoseLandmarks(
  landmarks: PoseLandmark[],
  imageWidth: number,
  imageHeight: number,
): PoseLandmarkSummary[] {
  if (!Number.isFinite(imageWidth) || !Number.isFinite(imageHeight) || imageWidth <= 0 || imageHeight <= 0) {
    throw new Error("图像宽高必须是正的有限数值");
  }
  if (!Array.isArray(landmarks)) throw new Error("人体关键点必须是数组");
  return IMPORTANT_LANDMARKS.flatMap(([index, key, label]) => {
    const point = landmarks[index];
    if (!point) return [];
    if (!Number.isFinite(point.x) || !Number.isFinite(point.y)) return [];
    const visibility = Number.isFinite(point.visibility) ? Number(point.visibility) : null;
    return [{
      index,
      key,
      label,
      xPx: point.x * imageWidth,
      yPx: point.y * imageHeight,
      visibility,
      visible: visibility === null || visibility >= 0.35,
    }];
  });
}

export function getImportantPoseLandmarkIndices(): number[] {
  return IMPORTANT_LANDMARKS.map(([index]) => index);
}
