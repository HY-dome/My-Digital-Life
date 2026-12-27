import { describe, expect, it } from "vitest";
import {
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
  sample_description: "示例样本说明"
};

function profile() {
  return {
    schema_version: 1,
    profile_id: "test-profile",
    profile_label: "测试参数档案",
    reference_population: "仅用于单元测试的虚构群体标签",
    reference_body_mass_kg: 70,
    reference_stature_m: 1.7,
    coverage: "partial_body",
    profile_source: source,
    review_status: "reviewed",
    reviewer: "test-reviewer",
    segments: [{
      segment_id: "test-segment",
      anatomical_label: "测试分段",
      laterality: "midline",
      mass_kg: 2,
      center_of_mass_local_m: { x: 0, y: 0.2, z: 0 },
      segment_frame_id: "test-segment-local",
      inertia_tensor_com_local_kg_m2: { xx: 1, xy: 0, xz: 0, yy: 1, yz: 0, zz: 1 },
      review_status: "reviewed",
      reviewer: "test-reviewer",
      source
    }]
  };
}

describe("source-backed anthropometric profile", () => {
  it("validates provenance, units, segment mass and mass coverage without inventing values", () => {
    const result = validateHumanAnthropometricProfile(profile());
    expect(result.validation.total_segment_mass_kg).toBe(2);
    expect(result.validation.mass_coverage_ratio).toBeCloseTo(2 / 70);
    expect(result.validation.usable_for_sandbox_dynamics).toBe(true);
    expect(getReviewedAnthropometricSegments(result)).toHaveLength(1);
  });

  it("keeps candidate profiles out of dynamics-ready reviewed segment output", () => {
    const value = profile();
    value.review_status = "candidate";
    const result = validateHumanAnthropometricProfile(value);
    expect(result.validation.usable_for_sandbox_dynamics).toBe(false);
    expect(getReviewedAnthropometricSegments(result)).toEqual([]);
  });

  it("rejects non-reviewed records without a reviewer being marked reviewed", () => {
    const value = profile();
    value.segments[0].review_status = "reviewed";
    value.segments[0].reviewer = null;
    expect(() => validateHumanAnthropometricProfile(value)).toThrow(/审核人/);
  });

  it("rejects missing provenance and non-traceable non-hypothetical values", () => {
    const value = profile();
    value.segments[0].source.url = null;
    expect(() => validateHumanAnthropometricProfile(value)).toThrow(/可追溯 URL/);
  });

  it("allows explicit hypothetical records only when clearly labeled and URL-free", () => {
    const value = profile();
    const hypothetical = {
      ...source,
      evidence_kind: "hypothetical",
      title: "假设参数",
      url: null,
      license_or_terms: "仅限内部沙盒假设"
    };
    value.profile_source = hypothetical;
    value.segments[0].source = hypothetical;
    const result = validateHumanAnthropometricProfile(value);
    expect(result.segments[0].source.evidence_kind).toBe("hypothetical");
    expect(result.validation.usable_for_sandbox_dynamics).toBe(true);
  });

  it("rejects positive-definite but physically impossible principal moments", () => {
    const value = profile();
    value.segments[0].inertia_tensor_com_local_kg_m2 = {
      xx: 1, xy: 0, xz: 0, yy: 1, yz: 0, zz: 3
    };
    expect(() => validateHumanAnthropometricProfile(value)).toThrow(/三角不等式/);
  });

  it("rejects duplicate segments, invalid inertia and mass exceeding the reference body mass", () => {
    const duplicate = profile();
    duplicate.segments.push({ ...duplicate.segments[0] });
    expect(() => validateHumanAnthropometricProfile(duplicate)).toThrow(/标识重复/);
    const invalidInertia = profile();
    invalidInertia.segments[0].inertia_tensor_com_local_kg_m2.xx = 0;
    expect(() => validateHumanAnthropometricProfile(invalidInertia)).toThrow(/正定/);
    const excessive = profile();
    excessive.segments[0].mass_kg = 80;
    expect(() => validateHumanAnthropometricProfile(excessive)).toThrow(/超过参考人体总质量/);
  });
});
