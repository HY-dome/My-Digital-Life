import { validateHumanAnatomyGraph, type HumanAnatomyGraph } from "./human-anatomy-graph";

export type HumanMuscleStructuralTopology = {
  muscle_id: string;
  muscle_label: string;
  origin_bone_ids: string[];
  insertion_bone_ids: string[];
  spanned_joint_ids: string[];
  topology_status: "structurally_connected" | "incomplete";
  evidence_relationship_ids: string[];
};

/**
 * Derive a structural muscle-to-bone/joint view from reviewed graph edges only.
 * This is an anatomy graph query, not a muscle-force or activation model.
 */
export function buildReviewedHumanMuscleTopology(graph: HumanAnatomyGraph): HumanMuscleStructuralTopology[] {
  // Validate again at this public boundary: TypeScript types do not protect runtime JSON or cast inputs.
  const validatedGraph = validateHumanAnatomyGraph(graph);
  const reviewedNodes = new Map(validatedGraph.nodes.filter((node) => node.review_status === "reviewed").map((node) => [node.id, node]));
  const reviewedEdges = validatedGraph.relationships.filter((edge) => edge.review_status === "reviewed" &&
    reviewedNodes.has(edge.from_node) && reviewedNodes.has(edge.to_node));

  return [...reviewedNodes.values()]
    .filter((node) => node.structure_type === "muscle")
    .map((muscle) => {
      const origins = new Set<string>();
      const insertions = new Set<string>();
      const joints = new Set<string>();
      const evidence = new Set<string>();

      for (const edge of reviewedEdges) {
        if (edge.from_node !== muscle.id) continue;
        const target = reviewedNodes.get(edge.to_node);
        if (!target) continue;
        if (edge.relationship === "originates_at" && target.structure_type === "bone") {
          origins.add(target.id); evidence.add(edge.id);
        } else if (edge.relationship === "inserts_at" && target.structure_type === "bone") {
          insertions.add(target.id); evidence.add(edge.id);
        } else if (edge.relationship === "spans" && target.structure_type === "joint") {
          joints.add(target.id); evidence.add(edge.id);
        }
      }

      return {
        muscle_id: muscle.id, muscle_label: muscle.label,
        origin_bone_ids: [...origins].sort(), insertion_bone_ids: [...insertions].sort(),
        spanned_joint_ids: [...joints].sort(),
        topology_status: origins.size > 0 && insertions.size > 0 && joints.size > 0
          ? "structurally_connected" : "incomplete",
        evidence_relationship_ids: [...evidence].sort()
      };
    });
}