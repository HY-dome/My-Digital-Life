import * as THREE from "three";

export type Basis3 = [
  number, number, number,
  number, number, number,
  number, number, number
];

export type BasisCalibration = {
  /** Proper rotation mapping source-coordinate vectors into target coordinates. */
  sourceToTargetQuaternion: [number, number, number, number];
  /** Row-major 3x3 source-to-target rotation matrix. */
  sourceToTargetMatrix: Basis3;
  angularCorrectionRadians: number;
};

const determinant3 = (m: Basis3): number =>
  m[0] * (m[4] * m[8] - m[5] * m[7]) -
  m[1] * (m[3] * m[8] - m[5] * m[6]) +
  m[2] * (m[3] * m[7] - m[4] * m[6]);

function validateBasis(matrix: Basis3, label: string, tolerance: number): void {
  if (!Array.isArray(matrix) || matrix.length !== 9 || !matrix.every(Number.isFinite)) {
    throw new Error(`${label} basis must contain nine finite row-major values`);
  }
  const rows = [
    [matrix[0], matrix[1], matrix[2]],
    [matrix[3], matrix[4], matrix[5]],
    [matrix[6], matrix[7], matrix[8]]
  ];
  for (let i = 0; i < 3; i++) {
    for (let j = 0; j < 3; j++) {
      const dot = rows[i].reduce((sum, value, k) => sum + value * rows[j][k], 0);
      const expected = i === j ? 1 : 0;
      if (Math.abs(dot - expected) > tolerance) {
        throw new Error(`${label} basis must be orthonormal`);
      }
    }
  }
  const determinant = determinant3(matrix);
  if (Math.abs(determinant - 1) > tolerance * 3) {
    throw new Error(`${label} basis must be a right-handed rotation (determinant +1)`);
  }
}

/**
 * Computes the coordinate rotation C = targetBasis^T * sourceBasis.
 * Each basis is row-major and describes its coordinate axes in a shared
 * reference frame. Reflections are rejected: quaternion conjugation can
 * represent proper rotations only, not handedness changes.
 */
export function calibrateCoordinateBases(
  sourceBasis: Basis3,
  targetBasis: Basis3,
  tolerance = 1e-5
): BasisCalibration {
  if (!Number.isFinite(tolerance) || tolerance <= 0 || tolerance > 0.01) {
    throw new Error("Basis tolerance must be greater than zero and at most 0.01");
  }
  validateBasis(sourceBasis, "Source", tolerance);
  validateBasis(targetBasis, "Target", tolerance);

  const source = new THREE.Matrix3().set(...sourceBasis);
  const target = new THREE.Matrix3().set(...targetBasis);
  const sourceToTarget = target.clone().transpose().multiply(source);
  const elements = sourceToTarget.elements;
  const rowMajor: Basis3 = [
    elements[0], elements[3], elements[6],
    elements[1], elements[4], elements[7],
    elements[2], elements[5], elements[8]
  ];
  const rotationMatrix = new THREE.Matrix4().set(
    rowMajor[0], rowMajor[1], rowMajor[2], 0,
    rowMajor[3], rowMajor[4], rowMajor[5], 0,
    rowMajor[6], rowMajor[7], rowMajor[8], 0,
    0, 0, 0, 1
  );
  const quaternion = new THREE.Quaternion().setFromRotationMatrix(rotationMatrix).normalize();
  const angle = 2 * Math.acos(Math.min(1, Math.abs(quaternion.w)));
  return {
    sourceToTargetQuaternion: quaternion.toArray() as [number, number, number, number],
    sourceToTargetMatrix: rowMajor,
    angularCorrectionRadians: angle
  };
}

/** Applies a calibrated proper basis rotation to a vector. */
export function convertVectorBetweenBases(
  vector: [number, number, number],
  calibration: BasisCalibration
): [number, number, number] {
  if (!Array.isArray(vector) || vector.length !== 3 || !vector.every(Number.isFinite)) {
    throw new Error("Vector must contain three finite values");
  }
  const q = new THREE.Quaternion(...calibration.sourceToTargetQuaternion);
  if (!Number.isFinite(q.lengthSq()) || q.lengthSq() < 1e-12) {
    throw new Error("Calibration contains an invalid quaternion");
  }
  return new THREE.Vector3(...vector).applyQuaternion(q.normalize())
    .toArray() as [number, number, number];
}
