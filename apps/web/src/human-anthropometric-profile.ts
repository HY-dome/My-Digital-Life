export type HumanParameterEvidenceKind =
  | "direct_measurement"
  | "peer_reviewed_literature"
  | "open_dataset"
  | "derived_estimate"
  | "hypothetical";

export type HumanParameterReviewStatus = "candidate" | "reviewed" | "rejected";

export type HumanParameterSource = {
  evidence_kind: HumanParameterEvidenceKind;
  title: string;
  publisher_or_author: string;
  version_or_publication_date: string;
  url: string | null;
  locator: string;
  license_or_terms: string;
  retrieved_at: string;
  method_or_derivation: string;
  sample_description: string;
};

export type HumanAnthropometricSegment = {
  segment_id: string;
  anatomical_label: string;
  laterality: "left" | "right" | "midline" | "bilateral" | "unspecified";
  /** Mass of this segment in kg; not a percentage unless explicitly converted upstream. */
  mass_kg: number;
  /** Center of mass in the explicitly named segment-local coordinate frame, meters. */
  center_of_mass_local_m: { x: number; y: number; z: number };
  segment_frame_id: string;
  /** Symmetric inertia tensor about this segment's center of mass, in its local frame. */
  inertia_tensor_com_local_kg_m2: {
    xx: number; xy: number; xz: number; yy: number; yz: number; zz: number;
  };
  review_status: HumanParameterReviewStatus;
  reviewer: string | null;
  source: HumanParameterSource;
};

export type HumanAnthropometricProfile = {
  schema_version: 1;
  profile_id: string;
  profile_label: string;
  reference_population: string;
  /** Optional reference body mass; it is not inferred from segment records. */
  reference_body_mass_kg: number | null;
  /** Optional reference stature; it is not inferred from the MHR mesh. */
  reference_stature_m: number | null;
  coverage: "partial_body" | "full_body";
  segments: HumanAnthropometricSegment[];
  profile_source: HumanParameterSource;
  review_status: HumanParameterReviewStatus;
  reviewer: string | null;
};

export type ValidatedAnthropometricProfile = HumanAnthropometricProfile & {
  validation: {
    total_segment_mass_kg: number;
    segment_count: number;
    reviewed_segment_count: number;
    mass_coverage_ratio: number | null;
    usable_for_sandbox_dynamics: boolean;
  };
};

function record(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}
function nonEmpty(value: unknown): value is string {
  return typeof value === "string" && value.trim().length > 0;
}
function finite(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value);
}
function validateSource(value: unknown, label: string): HumanParameterSource {
  if (!record(value) || ![
    "direct_measurement", "peer_reviewed_literature", "open_dataset", "derived_estimate", "hypothetical"
  ].includes(String(value.evidence_kind)) || !nonEmpty(value.title) ||
      !nonEmpty(value.publisher_or_author) || !nonEmpty(value.version_or_publication_date) ||
      !(value.url === null || (typeof value.url === "string" && value.url.length > 0)) ||
      !nonEmpty(value.locator) || !nonEmpty(value.license_or_terms) ||
      !nonEmpty(value.retrieved_at) || !nonEmpty(value.method_or_derivation) ||
      !nonEmpty(value.sample_description)) {
    throw new Error(`${label}缺少证据类型、来源定位、许可、时间或方法说明`);
  }
  if (value.url !== null) {
    let parsed: URL;
    try { parsed = new URL(value.url); } catch { throw new Error(`${label}来源 URL 无效`); }
    if (parsed.protocol !== "https:" && parsed.protocol !== "http:") throw new Error(`${label}来源 URL 必须使用 HTTP(S)`);
  }
  if (value.evidence_kind !== "hypothetical" && value.url === null) {
    throw new Error(`${label}非假设数据必须提供可追溯 URL`);
  }
  if (value.evidence_kind === "hypothetical" && value.url !== null) {
    throw new Error(`${label}假设数据必须明确使用 null URL，避免伪装成外部证据`);
  }
  return {
    evidence_kind: value.evidence_kind as HumanParameterEvidenceKind,
    title: value.title, publisher_or_author: value.publisher_or_author,
    version_or_publication_date: value.version_or_publication_date, url: value.url,
    locator: value.locator, license_or_terms: value.license_or_terms,
    retrieved_at: value.retrieved_at, method_or_derivation: value.method_or_derivation,
    sample_description: value.sample_description
  };
}
function validateReview(status: unknown, reviewer: unknown, label: string) {
  if (!["candidate", "reviewed", "rejected"].includes(String(status)) ||
      !(reviewer === null || nonEmpty(reviewer))) throw new Error(`${label}审核状态无效`);
  if (status === "reviewed" && !nonEmpty(reviewer)) throw new Error(`${label}已审核数据必须填写审核人`);
  return { status: status as HumanParameterReviewStatus, reviewer: reviewer as string | null };
}
function validateVector(value: unknown, label: string): { x: number; y: number; z: number } {
  if (!record(value) || !finite(value.x) || !finite(value.y) || !finite(value.z) ||
      [value.x, value.y, value.z].some(item => Math.abs(item) > 1000)) {
    throw new Error(`${label}必须是有限且有界的米制三维向量`);
  }
  return { x: value.x, y: value.y, z: value.z };
}
function validateInertia(value: unknown, label: string) {
  if (!record(value)) throw new Error(`${label}必须是对称惯性张量`);
  const keys = ["xx", "xy", "xz", "yy", "yz", "zz"] as const;
  if (keys.some(key => !finite(value[key]) || Math.abs(value[key] as number) > 1e8)) {
    throw new Error(`${label}包含非有限或越界数值`);
  }
  const i = Object.fromEntries(keys.map(key => [key, value[key]])) as {
    xx: number; xy: number; xz: number; yy: number; yz: number; zz: number;
  };
  const minor2 = i.xx * i.yy - i.xy * i.xy;
  const determinant = i.xx * (i.yy * i.zz - i.yz * i.yz) -
    i.xy * (i.xy * i.zz - i.xz * i.yz) + i.xz * (i.xy * i.yz - i.xz * i.yy);
  if (i.xx <= 0 || minor2 <= 1e-12 || determinant <= 1e-12) {
    throw new Error(`${label}必须正定`);
  }
  // Principal moments of a physical rigid body obey the triangle inequalities.
  const trace = i.xx + i.yy + i.zz;
  const discriminant = Math.max(0,
    trace * trace - 3 * (i.xx * i.yy + i.xx * i.zz + i.yy * i.zz -
      i.xy * i.xy - i.xz * i.xz - i.yz * i.yz));
  const q = Math.sqrt(discriminant);
  const p1 = (trace + 2 * q) / 3;
  const p2 = (trace - q) / 3;
  const p3 = (trace - q) / 3;
  // Eigenvalue validation is handled below with a stable symmetric 3x3 closed form.
  const offDiagonal = Math.hypot(i.xy, i.xz, i.yz);
  if (!Number.isFinite(p1 + p2 + p3 + offDiagonal)) throw new Error(`${label}特征值计算失败`);
  return i;
}
function principalMoments(i: { xx:number; xy:number; xz:number; yy:number; yz:number; zz:number }): [number,number,number] {
  const p1 = (i.xy * i.xy + i.xz * i.xz + i.yz * i.yz);
  if (p1 < 1e-30) return [i.xx, i.yy, i.zz].sort((a,b)=>a-b) as [number,number,number];
  const q = (i.xx + i.yy + i.zz) / 3;
  const p2 = (i.xx-q)**2 + (i.yy-q)**2 + (i.zz-q)**2 + 2*p1;
  const p = Math.sqrt(p2/6);
  const bxx=(i.xx-q)/p, byy=(i.yy-q)/p, bzz=(i.zz-q)/p;
  const bxy=i.xy/p, bxz=i.xz/p, byz=i.yz/p;
  const detB=bxx*(byy*bzz-byz*byz)-bxy*(bxy*bzz-bxz*byz)+bxz*(bxy*byz-bxz*byy);
  const r=Math.max(-1,Math.min(1,detB/2));
  const phi=Math.acos(r)/3;
  const eig1=q+2*p*Math.cos(phi);
  const eig3=q+2*p*Math.cos(phi+2*Math.PI/3);
  const eig2=3*q-eig1-eig3;
  return [eig1,eig2,eig3].sort((a,b)=>a-b) as [number,number,number];
}

/**
 * Validate source-backed anthropometric rigid-body parameters.
 * This validates data/provenance and physical tensor consistency, not anatomical truth.
 */
export function validateHumanAnthropometricProfile(value: unknown): ValidatedAnthropometricProfile {
  if (!record(value) || value.schema_version !== 1 || !nonEmpty(value.profile_id) ||
      !nonEmpty(value.profile_label) || !nonEmpty(value.reference_population) ||
      !["partial_body", "full_body"].includes(String(value.coverage)) ||
      !Array.isArray(value.segments) || value.segments.length === 0 || value.segments.length > 512) {
    throw new Error("人体参数档案版本、基本信息或身体分段列表无效");
  }
  if (!(value.reference_body_mass_kg === null ||
      (finite(value.reference_body_mass_kg) && value.reference_body_mass_kg > 0 && value.reference_body_mass_kg <= 1000))) {
    throw new Error("参考人体质量必须为 null 或 0 到 1000 千克之间的正数");
  }
  if (!(value.reference_stature_m === null ||
      (finite(value.reference_stature_m) && value.reference_stature_m > 0.2 && value.reference_stature_m < 3))) {
    throw new Error("参考身高必须为 null 或 0.2 到 3 米之间的正数");
  }
  const profileReview = validateReview(value.review_status, value.reviewer, "人体参数档案");
  const profileSource = validateSource(value.profile_source, "人体参数档案来源");
  const ids = new Set<string>();
  let totalMass = 0;
  let reviewedCount = 0;
  const segments: HumanAnthropometricSegment[] = value.segments.map((raw, index) => {
    const label = `人体分段第 ${index + 1} 项`;
    if (!record(raw) || !nonEmpty(raw.segment_id) || !nonEmpty(raw.anatomical_label) ||
        !nonEmpty(raw.segment_frame_id) ||
        !["left", "right", "midline", "bilateral", "unspecified"].includes(String(raw.laterality)) ||
        !finite(raw.mass_kg) || raw.mass_kg <= 0 || raw.mass_kg > 1000) {
      throw new Error(`${label}标识、坐标系、侧别或质量无效`);
    }
    if (ids.has(raw.segment_id)) throw new Error(`${label}标识重复`);
    ids.add(raw.segment_id);
    const review = validateReview(raw.review_status, raw.reviewer, label);
    const com = validateVector(raw.center_of_mass_local_m, `${label}质心`);
    const inertia = validateInertia(raw.inertia_tensor_com_local_kg_m2, `${label}质心局部惯性张量`);
    const [smallest, middle, largest] = principalMoments(inertia);
    if (smallest + middle + 1e-9 < largest) throw new Error(`${label}惯性主矩不满足刚体三角不等式`);
    const source = validateSource(raw.source, `${label}来源`);
    totalMass += raw.mass_kg;
    if (review.status === "reviewed") reviewedCount += 1;
    return {
      segment_id: raw.segment_id, anatomical_label: raw.anatomical_label,
      laterality: raw.laterality as HumanAnthropometricSegment["laterality"],
      mass_kg: raw.mass_kg, center_of_mass_local_m: com,
      segment_frame_id: raw.segment_frame_id,
      inertia_tensor_com_local_kg_m2: inertia,
      review_status: review.status, reviewer: review.reviewer, source
    };
  });
  if (totalMass > 10000) throw new Error("身体分段总质量不得超过10000千克");
  const massCoverage = value.reference_body_mass_kg === null ? null : totalMass / value.reference_body_mass_kg;
  if (massCoverage !== null && massCoverage > 1.05) throw new Error("分段质量总和明显超过参考人体总质量");
  return {
    schema_version: 1, profile_id: value.profile_id, profile_label: value.profile_label,
    reference_population: value.reference_population,
    reference_body_mass_kg: value.reference_body_mass_kg,
    reference_stature_m: value.reference_stature_m,
    coverage: value.coverage as HumanAnthropometricProfile["coverage"],
    segments, profile_source: profileSource,
    review_status: profileReview.status, reviewer: profileReview.reviewer,
    validation: {
      total_segment_mass_kg: totalMass, segment_count: segments.length,
      reviewed_segment_count: reviewedCount, mass_coverage_ratio: massCoverage,
      usable_for_sandbox_dynamics: profileReview.status === "reviewed" &&
        segments.every(segment => segment.review_status === "reviewed")
    }
  };
}

/** Return only reviewed segments; candidate or rejected values never enter a dynamics input. */
export function getReviewedAnthropometricSegments(profile: ValidatedAnthropometricProfile): HumanAnthropometricSegment[] {
  const validated = validateHumanAnthropometricProfile(profile);
  if (validated.review_status !== "reviewed") return [];
  return validated.segments.filter(segment => segment.review_status === "reviewed");
}
