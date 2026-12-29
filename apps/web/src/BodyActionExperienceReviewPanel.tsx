import { useEffect, useState } from "react";

type ApiFetch = (input: RequestInfo | URL, init?: RequestInit) => Promise<Response>;

export type ExperienceCandidate = {
  candidate_id: string;
  plan_id: string;
  candidate_sha256: string;
  failed_step: number;
  candidate: {
    failure_reason?: string;
    completed_steps?: number[];
    world_revision?: number;
    pose_revision?: number;
    [key: string]: unknown;
  };
  status: "pending_review" | "approved" | "rejected" | "archived" | string;
  review_note?: string | null;
  reviewed_at?: string | null;
  promoted_memory_id?: string | null;
  created_at?: string;
};

type Props = { entityId: string; apiFetch: ApiFetch };

export function experienceCandidateStatusLabel(status: string): string {
  return ({
    pending_review: "等待主人审核",
    approved: "已审核通过",
    rejected: "已拒绝",
    archived: "已归档"
  } as Record<string, string>)[status] ?? status;
}

export function canPromoteExperienceCandidate(candidate: ExperienceCandidate): boolean {
  return candidate.status === "approved" && !candidate.promoted_memory_id;
}

export default function BodyActionExperienceReviewPanel({ entityId, apiFetch }: Props) {
  const [candidates, setCandidates] = useState<ExperienceCandidate[]>([]);
  const [loading, setLoading] = useState(false);
  const [workingId, setWorkingId] = useState<string | null>(null);
  const [message, setMessage] = useState("失败动作经验仅作为待审核证据，不会自动成为长期记忆或动作规则。");

  async function requestJson(path: string, init?: RequestInit): Promise<any> {
    const response = await apiFetch(path, init);
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      const detail = data?.detail;
      throw new Error(typeof detail === "string" ? detail : "请求失败（HTTP " + response.status + "）");
    }
    return data;
  }

  async function refreshCandidates() {
    setLoading(true);
    try {
      const data = await requestJson(
        "/api/v1/life/" + encodeURIComponent(entityId) + "/body-action-experience-candidates?limit=50"
      );
      if (!Array.isArray(data)) throw new Error("经验候选接口返回格式无效");
      setCandidates(data as ExperienceCandidate[]);
      setMessage(data.length ? "已读取失败动作经验候选；审核和记忆提升均需主人主动操作。" : "暂无待审核的失败动作经验候选。");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "读取经验候选失败");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void refreshCandidates();
  }, [entityId]);

  async function reviewCandidate(candidate: ExperienceCandidate, decision: "approved" | "rejected") {
    if (workingId) return;
    setWorkingId(candidate.candidate_id);
    try {
      await requestJson(
        "/api/v1/life/" + encodeURIComponent(entityId) + "/body-action-experience-candidates/" +
          encodeURIComponent(candidate.candidate_id) + "/review",
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            decision,
            note: decision === "approved"
              ? "主人在数字生命控制中心审核通过该失败经验候选；仅允许作为短期情景记忆。"
              : "主人在数字生命控制中心拒绝该失败经验候选。"
          })
        }
      );
      setMessage(decision === "approved"
        ? "审核已通过。系统没有自动创建记忆；如确有需要，可单独执行“写入短期情景记忆”。"
        : "候选已拒绝，未创建记忆。");
      await refreshCandidates();
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "经验候选审核失败");
    } finally {
      setWorkingId(null);
    }
  }

  async function promoteCandidate(candidate: ExperienceCandidate) {
    if (workingId || !canPromoteExperienceCandidate(candidate)) return;
    setWorkingId(candidate.candidate_id);
    try {
      const result = await requestJson(
        "/api/v1/life/" + encodeURIComponent(entityId) + "/body-action-experience-candidates/" +
          encodeURIComponent(candidate.candidate_id) + "/promote",
        { method: "POST" }
      );
      const memoryId = result?.memory?.memory_id;
      setMessage(result?.memory_promotion === "already_promoted"
        ? "该候选此前已写入短期情景记忆，未重复创建。"
        : "已写入短期情景记忆" + (memoryId ? "（" + memoryId.slice(0, 8) + "…）" : "") +
          "；没有推断通用动作规则，也没有连接外部执行器。");
      await refreshCandidates();
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "写入短期情景记忆失败");
    } finally {
      setWorkingId(null);
    }
  }

  return (
    <section className="cognition-panel experience-review-panel" aria-label="失败动作经验审核">
      <div className="cognition-panel-head">
        <strong>失败动作经验审核</strong>
        <span>主人审核 · 不自动学习</span>
      </div>
      <div className="experience-review-toolbar">
        <small>{candidates.length} 条候选记录</small>
        <button type="button" className="secondary" onClick={() => void refreshCandidates()} disabled={loading || !!workingId}>
          {loading ? "正在读取…" : "刷新候选"}
        </button>
      </div>
      <p className="cognition-message" role="status">{message}</p>
      {candidates.length === 0 && !loading && <small className="cognition-requirements">失败计划只有在服务端形成完整检查点和证据后，才会出现在这里。</small>}
      <div className="experience-review-list">
        {candidates.map(candidate => {
          const evidence = candidate.candidate ?? {};
          const reason = typeof evidence.failure_reason === "string" ? evidence.failure_reason : "未提供失败原因";
          const completed = Array.isArray(evidence.completed_steps) ? evidence.completed_steps.join("、") : "—";
          return (
            <article className="experience-review-card" key={candidate.candidate_id}>
              <div className="cognition-proposal-title">
                <strong>失败步骤 {candidate.failed_step} · {experienceCandidateStatusLabel(candidate.status)}</strong>
                <span>{candidate.candidate_id.slice(0, 8)}</span>
              </div>
              <p>{reason}</p>
              <small>计划：{candidate.plan_id.slice(0, 8)} · 已完成步骤：{completed}</small>
              <small>姿态版本：{typeof evidence.pose_revision === "number" ? evidence.pose_revision : "—"} · 世界版本：{typeof evidence.world_revision === "number" ? evidence.world_revision : "—"}</small>
              <small>证据 SHA-256：<code>{candidate.candidate_sha256}</code></small>
              {candidate.review_note && <small>审核意见：{candidate.review_note}</small>}
              {candidate.promoted_memory_id && <small>已关联短期记忆：{candidate.promoted_memory_id}</small>}
              {candidate.status === "pending_review" && (
                <div className="cognition-review-actions">
                  <button type="button" className="secondary" disabled={!!workingId} onClick={() => void reviewCandidate(candidate, "approved")}>审核通过</button>
                  <button type="button" className="secondary" disabled={!!workingId} onClick={() => void reviewCandidate(candidate, "rejected")}>拒绝候选</button>
                </div>
              )}
              {canPromoteExperienceCandidate(candidate) && (
                <button type="button" className="secondary wide" disabled={!!workingId} onClick={() => void promoteCandidate(candidate)}>
                  {workingId === candidate.candidate_id ? "正在写入…" : "写入短期情景记忆"}
                </button>
              )}
            </article>
          );
        })}
      </div>
      <small className="cognition-requirements">写入后只形成有来源链的短期情景记忆（默认保留期由服务端控制）；不会自动提升为长期记忆、技能或通用动作规则。拒绝、审核和记忆写入均受当前生命所有者权限及服务端证据校验约束。</small>
    </section>
  );
}
