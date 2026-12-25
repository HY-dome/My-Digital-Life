import type { RigSkeleton } from "./rig-retargeter";

export type JointMatchConfidence = "high" | "review" | "weak";

export type JointMappingSuggestion = {
  source: string;
  target: string;
  confidence: JointMatchConfidence;
  score: number;
  reason: "normalized-name" | "known-alias" | "token-overlap";
};

export type JointSuggestionOptions = {
  /** Optional domain-specific aliases; keys and values are canonical joint concepts. */
  aliases?: Record<string, string[]>;
  /** Maximum candidates returned for each source joint. */
  limitPerSource?: number;
};

const BUILTIN_ALIASES: Record<string, string[]> = {
  pelvis: ["hips", "hip", "pelvis"],
  spine: ["spine", "spine1", "spine2", "spine3", "torso"],
  chest: ["chest", "upperchest", "thorax"],
  neck: ["neck"],
  head: ["head", "skull"],
  shoulder: ["shoulder", "clavicle"],
  upperarm: ["upperarm", "uparm", "arm"],
  lowerarm: ["lowerarm", "forearm", "loarm"],
  hand: ["hand", "wrist"],
  thigh: ["thigh", "upleg", "upperleg"],
  calf: ["calf", "shin", "lowerleg"],
  foot: ["foot", "ankle"],
  toe: ["toe", "toebase"]
};

const SIDE_ALIASES: Record<string, "left" | "right"> = {
  left: "left", l: "left", lt: "left",
  right: "right", r: "right", rt: "right"
};

function parseJointName(input: string): { normalized: string; side?: "left" | "right" } {
  const normalized = input
    .replace(/([a-z0-9])([A-Z])/g, "$1_$2")
    .replace(/::|\\\\|\//g, "_")
    .replace(/[^a-zA-Z0-9]+/g, "_")
    .replace(/^_+|_+$/g, "")
    .toLowerCase()
    .replace(/^(mixamorig|armature|skeleton|rig)_?/, "");

  const parts = normalized.split("_").filter(Boolean);
  let side: "left" | "right" | undefined;
  if (parts.length > 1) {
    const first = SIDE_ALIASES[parts[0]];
    const last = SIDE_ALIASES[parts[parts.length - 1]];
    if (first) {
      side = first;
      parts.shift();
    } else if (last) {
      side = last;
      parts.pop();
    }
  }
  return { normalized: parts.join(""), side };
}

function canonicalize(name: string, aliases: Record<string, string[]>): string | undefined {
  for (const [canonical, variants] of Object.entries(aliases)) {
    if (variants.includes(name)) return canonical;
  }
  return undefined;
}

function tokenSet(name: string): Set<string> {
  return new Set(name.replace(/([a-z])([0-9])/g, "$1_$2")
    .split(/[^a-z0-9]+/).filter(Boolean));
}

/**
 * Produces review-only name-based mapping suggestions. It never creates a
 * RigJointMapping and must not be treated as anatomical correspondence proof.
 * Side mismatches are excluded rather than guessed.
 */
export function suggestJointMappings(
  source: RigSkeleton,
  target: RigSkeleton,
  options: JointSuggestionOptions = {}
): JointMappingSuggestion[] {
  if (!source || !Array.isArray(source.joints) || !target ||
      !Array.isArray(target.joints)) {
    throw new Error("Source and target skeletons must contain joint arrays");
  }
  const limit = options.limitPerSource ?? 3;
  if (!Number.isInteger(limit) || limit < 1 || limit > 20) {
    throw new Error("limitPerSource must be an integer between 1 and 20");
  }

  const aliases: Record<string, string[]> = { ...BUILTIN_ALIASES };
  for (const [canonical, variants] of Object.entries(options.aliases ?? {})) {
    if (!canonical.trim() || !Array.isArray(variants) ||
        variants.some((variant) => typeof variant !== "string" || !variant.trim())) {
      throw new Error("Custom aliases must contain non-empty names");
    }
    aliases[canonical.toLowerCase()] = [canonical.toLowerCase(), ...variants.map((v) => v.toLowerCase())];
  }

  const sourceNames = new Set<string>();
  source.joints.forEach((joint) => {
    if (!joint || typeof joint.name !== "string" || !joint.name.trim() || sourceNames.has(joint.name)) {
      throw new Error("Source skeleton contains an invalid or duplicate joint name");
    }
    sourceNames.add(joint.name);
  });
  const targetNames = new Set<string>();
  target.joints.forEach((joint) => {
    if (!joint || typeof joint.name !== "string" || !joint.name.trim() || targetNames.has(joint.name)) {
      throw new Error("Target skeleton contains an invalid or duplicate joint name");
    }
    targetNames.add(joint.name);
  });

  const targets = target.joints.map((joint) => ({
    name: joint.name,
    parsed: parseJointName(joint.name)
  }));

  return source.joints.flatMap((sourceJoint) => {
    const parsedSource = parseJointName(sourceJoint.name);
    const sourceCanonical = canonicalize(parsedSource.normalized, aliases);
    const sourceTokens = tokenSet(parsedSource.normalized);
    const candidates: JointMappingSuggestion[] = [];

    for (const targetJoint of targets) {
      if (parsedSource.side !== targetJoint.parsed.side) continue;
      if ((parsedSource.side === undefined) !== (targetJoint.parsed.side === undefined)) continue;

      const targetCanonical = canonicalize(targetJoint.parsed.normalized, aliases);
      let score = 0;
      let reason: JointMappingSuggestion["reason"] | undefined;
      let confidence: JointMatchConfidence = "weak";

      if (parsedSource.normalized === targetJoint.parsed.normalized) {
        score = 1;
        reason = "normalized-name";
        confidence = "high";
      } else if (sourceCanonical && sourceCanonical === targetCanonical) {
        score = 0.92;
        reason = "known-alias";
        confidence = "review";
      } else {
        const targetTokens = tokenSet(targetJoint.parsed.normalized);
        const union = new Set([...sourceTokens, ...targetTokens]);
        const intersection = [...sourceTokens].filter((token) => targetTokens.has(token)).length;
        const similarity = union.size ? intersection / union.size : 0;
        if (similarity >= 0.5 && sourceTokens.size > 0) {
          score = Number((similarity * 0.6).toFixed(3));
          reason = "token-overlap";
          confidence = "weak";
        }
      }

      if (reason) candidates.push({
        source: sourceJoint.name,
        target: targetJoint.name,
        confidence,
        score,
        reason
      });
    }

    candidates.sort((a, b) => b.score - a.score || a.target.localeCompare(b.target));
    return candidates.slice(0, limit);
  });
}
