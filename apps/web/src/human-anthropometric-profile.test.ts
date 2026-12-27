import { describe, expect, it } from "vitest";
import {
  buildReviewedAnthropometricRigidBodies,
  getReviewedAnthropometricSegments,
  validateHumanAnthropometricProfile
} from "./human-anthropometric-profile";

const source = {
  evidence_kind: "open_dataset",
  title: "示例人体参数数据集",
  publisher_or_author: "研究团队",
  version_or_publication_date: "版本 1",
  url: "https://example.org/dataset",
  locator: "表 2，第 3 行",
  license_or_terms: "CC BY 4.0",
  retrieved_at: "2026-12-27",
  method_or_derivation: "公开数据集记录",
  sample_description: "仅用于单元测试的示例样本"
};

function makeProfile() {
  return {
    schema_version: 1,
    profile_id: "test-profile",
    profile_label: "测试参数档案",
    reference_population: "仅用于单元测试的虚构群体标签",
    reference_body_mass_kg: 70,
    reference_stature_m: 1.7,
    coverage: "partial_body",
    profile_source: { ...source },
    review_status: "reviewed",
    reviewer: "test-reviewer",
    segments: [{
      segment_id: "test-segment",
      anatomical_label: "测试分段",
      laterality: "midline",
      mass_kg: 2,
      center_of_mass_local_m: { x: 1, y: 0, z: 0 },
      segment_frame_id: "test-segment-local",
      inertia_tensor_com_local_kg_m2: { xx: 1.5, xy: 0, xz: 0, yy: 2, yz: 0, zz: 2.5 },
      review_status: "reviewed",
      reviewer: "test-reviewer",
      source: { ...source }
    }]
  };
}

describe("source-backed anthropometric profile", () => {
  it("validates provenance, mass coverage and review status", () => {
    const result = validateHumanAnthropometricProfile(makeProfile());
    expect(result.validation.total_segment_mass_kg).toBe(2);
    expect(result.validation.mass_coverage_ratio).toBeCloseTo(2 / 70);
    expect(result.validation.usable_for_sandbox_dynamics).toBe(true);
    expect(getReviewedAnthropometricSegments(result)).toHaveLength(1);
  });

  it("does not expose candidate profile data as reviewed dynamics inputs", () => {
    const value = makeProfile();
    value.review_status = "candidate";
    const result = validateHumanAnthropometricProfile(value);
    expect(result.validation.usable_for_sandbox_dynamics).toBe(false);
    expect(getReviewedAnthropometricSegments(result)).toEqual([]);
    expect(() => buildReviewedAnthropometricRigidBodies(result, {})).toThrow(/必须经过审核/);
  });

  it("converts reviewed local COM and inertia into world coordinates with an explicit frame", () => {
    const result = validateHumanAnthropometricProfile(makeProfile());
    const bodies = buildReviewedAnthropometricRigidBodies(result, {
      "test-segment-local": {
        attached_joint_id: "mhr:hip",
        position_world_m: { x: 1, y: 2, z: 3 },
        orientation_world: { x: 0, y: 0, z: Math.SQRT1_2, w: Math.SQRT1_2 }
      }
    });
    expect(bodies[0].attached_joint_id).toBe("mhr:hip");
    expect(bodies[0].center_of_mass_world_m.x).toBeCloseTo(1);
    expect(bodies[0].center_of_mass_world_m.y).toBeCloseTo(3);
    expect(bodies[0].center_of_mass_world_m.z).toBeCloseTo(3);
    expect(bodies[0].inertia_world_kg_m2.xx).toBeCloseTo(2);
    expect(bodies[0].inertia_world_kg_m2.yy).toBeCloseTo(1.5);
  });

  it("rejects missing evidence and non-traceable measured values", () => {
    const value = makeProfile() as unknown as {
      segments: { source: { url: string | null } }[];
    };
    value.segments[0].source.url = null;
    expect(() => validateHumanAnthropometricProfile(value)).toThrow(/可追溯 URL/);
  });

  it("rejects non-physical principal moments, invalid positive definiteness and excessive segment mass", () => {
    const triangle = makeProfile();
    triangle.segments[0].inertia_tensor_com_local_kg_m2 = {
      xx: 1, xy: 0, xz: 0, yy: 1, yz: 0, zz: 3
    };
    expect(() => validateHumanAnthropometricProfile(triangle)).toThrow(/三角不等式/);
    const positive = makeProfile();
    positive.segments[0].inertia_tensor_com_local_kg_m2.xx = 0;
    expect(() => validateHumanAnthropometricProfile(positive)).toThrow(/正定/);
    const excessive = makeProfile();
    excessive.segments[0].mass_kg = 80;
    expect(() => validateHumanAnthropometricProfile(excessive)).toThrow(/超过参考人体总质量/);
  });

  it("accepts physically valid small-segment inertias without a fixed absolute determinant cutoff", () => {
    const value = makeProfile();
    value.segments[0].inertia_tensor_com_local_kg_m2 = {
      xx: 1e-8, xy: 0, xz: 0, yy: 1e-8, yz: 0, zz: 1e-8
    };
    const result = validateHumanAnthropometricProfile(value);
    expect(result.segments[0].inertia_tensor_com_local_kg_m2.xx).toBe(1e-8);
  });

  it("requires near-complete mass coverage when the profile claims full-body coverage", () => {
    const value = makeProfile();
    value.coverage = "full_body";
    expect(() => validateHumanAnthropometricProfile(value)).toThrow(/95%至105%/);
  });

  it("rejects duplicate segment identifiers and missing explicit frame mappings", () => {
    const duplicate = makeProfile();
    duplicate.segments.push({ ...duplicate.segments[0] });
    expect(() => validateHumanAnthropometricProfile(duplicate)).toThrow(/标识重复/);
    const result = validateHumanAnthropometricProfile(makeProfile());
    expect(() => buildReviewedAnthropometricRigidBodies(result, {})).toThrow(/缺少显式/);
  });
});
