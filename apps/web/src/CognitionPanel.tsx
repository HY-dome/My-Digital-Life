import { useState } from "react";

type ApiFetch = (input: RequestInfo | URL, init?: RequestInit) => Promise<Response>;

type CognitionProposal = {
  proposal_id: string;
  role: string;
  status: string;
  review_status: string;
  proposal: {
    summary?: string;
    confidence?: number;
    plan_steps?: Array<{ action: string; description: string }>;
    findings?: Array<{ statement?: string; kind?: string }>;
  } | null;
};

export type CognitionAudit = {
  cycle_id: string;
  status: string;
  objective: string;
  deterministic_safety_review?: {
    decision?: string;
    plan_creation_authorized?: boolean;
    execution_authorized?: boolean;
    blockers?: string[];
    missing_evidence?: string[];
  } | null;
  proposals: CognitionProposal[];
};

type DraftPlan = {
  plan_id: string;
  title: string;
  status: string;
  approval_required: boolean;
  steps: Array<{ step_id: string; ordinal: number; action: string; description: string }>;
};

type Props = {
  entityId: string;
  apiFetch: ApiFetch;
  onPlansChanged: () => Promise<void>;
};

const roleLabels: Record<string, string> = {
  perception: "感知智能体",
  memory: "记忆智能体",
  planner: "规划智能体",
  safety: "安全智能体",
  reflection: "反思智能体",
};

const reviewLabels: Record<string, string> = {
  pending: "等待主人审核",
  approved: "主人已批准",
  rejected: "主人已拒绝",
  not_applicable: "不适用",
};

export function canCreateDraftPlan(audit: CognitionAudit | null): boolean {
  if (!audit || audit.status !== "completed") return false;
  const planner = audit.proposals.find(item => item.role === "planner");
  const safety = audit.proposals.find(item => item.role === "safety");
  const gate = audit.deterministic_safety_review;
  return Boolean(
    planner?.status === "completed" &&
    planner.review_status === "approved" &&
    safety?.status === "completed" &&
    safety.review_status === "approved" &&
    gate?.decision === "cleared_for_owner_review" &&
    gate.plan_creation_authorized === true &&
    gate.execution_authorized === false
  );
}

export default function CognitionPanel({ entityId, apiFetch, onPlansChanged }: Props) {
  const [objective, setObjective] = useState("结合当前模拟环境、身体状态、驱动力与记忆，提出下一步安全行动。");
  const [audit, setAudit] = useState<CognitionAudit | null>(null);
  const [draftPlan, setDraftPlan] = useState<DraftPlan | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("认知周期仅生成提案，不会自动修改记忆或启动动作。");

  async function requestJson(path: string, init?: RequestInit): Promise<any> {
    const response = await apiFetch(path, init);
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      const detail = data?.detail;
      throw new Error(typeof detail === "string" ? detail : "请求失败（HTTP " + response.status + "）");
    }
    return data;
  }

  async function refreshAudit(cycleId: string) {
    const data = await requestJson(
      "/api/v1/life/" + encodeURIComponent(entityId) + "/cognition/cycles/" + encodeURIComponent(cycleId)
    );
    setAudit(data as CognitionAudit);
  }

  async function runCycle() {
    if (!objective.trim() || busy) return;
    setBusy(true);
    setDraftPlan(null);
    setAudit(null);
    setMessage("正在读取本生命的记忆、目标、驱动力与模拟环境上下文…");
    try {
      const data = await requestJson(
        "/api/v1/life/" + encodeURIComponent(entityId) + "/cognition/cycles",
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ objective: objective.trim(), observations: {}, outcome: {} })
        }
      );
      await refreshAudit(data.cycle_id as string);
      setMessage("认知周期完成。所有智能体输出均为待审核提案，尚未执行任何副作用。");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "认知周期运行失败");
    } finally {
      setBusy(false);
    }
  }

  async function reviewProposal(proposal: CognitionProposal, decision: "approved" | "rejected") {
    if (!audit || busy || proposal.review_status !== "pending") return;
    setBusy(true);
    try {
      await requestJson(
        "/api/v1/life/" + encodeURIComponent(entityId) + "/cognition/proposals/" + encodeURIComponent(proposal.proposal_id) + "/review",
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            decision,
            note: decision === "approved" ? "主人在数字生命控制中心明确审核通过。" : "主人在数字生命控制中心拒绝该提案。"
          })
        }
      );
      await refreshAudit(audit.cycle_id);
      setMessage(decision === "approved" ? "提案审核已记录；批准提案不会自动创建或执行计划。" : "提案已拒绝并写入审核记录。");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "提案审核失败");
    } finally {
      setBusy(false);
    }
  }

  async function createDraftPlan() {
    if (!audit || !canCreateDraftPlan(audit) || busy) return;
    const planner = audit.proposals.find(item => item.role === "planner");
    if (!planner) return;
    setBusy(true);
    try {
      const plan = await requestJson(
        "/api/v1/life/" + encodeURIComponent(entityId) + "/cognition/proposals/" + encodeURIComponent(planner.proposal_id) + "/plan",
        { method: "POST" }
      );
      setDraftPlan(plan as DraftPlan);
      setMessage("已将通过安全门禁的规划提案转换为草案；仍需主人单独审核计划。");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "计划草案创建失败");
    } finally {
      setBusy(false);
    }
  }

  async function reviewDraftPlan(decision: "approved" | "rejected") {
    if (!draftPlan || busy || draftPlan.status !== "draft") return;
    setBusy(true);
    try {
      const result = await requestJson(
        "/api/v1/life/" + encodeURIComponent(entityId) + "/plans/" + encodeURIComponent(draftPlan.plan_id) + "/review",
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            decision,
            note: decision === "approved" ? "主人在控制中心明确批准该模拟计划。" : "主人在控制中心拒绝该模拟计划。"
          })
        }
      );
      setDraftPlan(current => current ? {
        ...current,
        status: result.plan_status as string,
        approval_required: result.approval_required as boolean
      } : current);
      if (decision === "approved") await onPlansChanged();
      setMessage(decision === "approved"
        ? "计划已由主人批准并加入待执行列表；仍不会自动启动。"
        : "计划已被主人拒绝，步骤不会执行。");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "计划审核失败");
    } finally {
      setBusy(false);
    }
  }

  const gate = audit?.deterministic_safety_review;
  const plannerApproved = audit?.proposals.some(item => item.role === "planner" && item.review_status === "approved") ?? false;
  const safetyApproved = audit?.proposals.some(item => item.role === "safety" && item.review_status === "approved") ?? false;

  return (
    <section className="cognition-panel" aria-label="多智能体认知工作台">
      <div className="cognition-panel-head">
        <strong>认知周期工作台</strong>
        <span>仅提案 · 人工审核</span>
      </div>
      <label className="cognition-objective-label" htmlFor="cognition-objective">本轮认知目标</label>
      <textarea
        id="cognition-objective"
        value={objective}
        onChange={event => setObjective(event.target.value)}
        maxLength={2000}
        rows={3}
        disabled={busy}
      />
      <button className="secondary wide" type="button" onClick={() => void runCycle()} disabled={busy || !objective.trim()}>
        {busy ? "正在处理…" : "运行一次认知周期"}
      </button>
      {message && <p className="cognition-message" role="status">{message}</p>}

      {audit && (
        <div className="cognition-audit">
          <div className="cognition-audit-title">
            <strong>认知审计记录</strong>
            <small>{audit.cycle_id.slice(0, 8)} · {audit.proposals.length} 个角色结果</small>
          </div>
          <div className="cognition-gate">
            <strong>确定性安全门禁：{gate?.decision === "cleared_for_owner_review" ? "允许进入主人审核" : gate?.decision ?? "未生成"}</strong>
            <small>计划创建授权：{gate?.plan_creation_authorized ? "是" : "否"} · 执行授权：{gate?.execution_authorized ? "是" : "否"}</small>
            {!!gate?.blockers?.length && <small>阻断项：{gate.blockers.join("、")}</small>}
            {!!gate?.missing_evidence?.length && <small>缺少证据：{gate.missing_evidence.join("、")}</small>}
          </div>
          <div className="cognition-proposals">
            {audit.proposals.map(proposal => (
              <article className="cognition-proposal" key={proposal.proposal_id}>
                <div className="cognition-proposal-title">
                  <strong>{roleLabels[proposal.role] ?? proposal.role}</strong>
                  <span>{reviewLabels[proposal.review_status] ?? proposal.review_status}</span>
                </div>
                <p>{proposal.proposal?.summary ?? "该角色未返回摘要。"}</p>
                {proposal.proposal?.plan_steps?.length ? (
                  <small>计划步骤建议：{proposal.proposal.plan_steps.map(step => step.action).join(" → ")}</small>
                ) : null}
                {proposal.review_status === "pending" && (
                  <div className="cognition-review-actions">
                    <button type="button" className="secondary" disabled={busy} onClick={() => void reviewProposal(proposal, "approved")}>审核通过</button>
                    <button type="button" className="secondary" disabled={busy} onClick={() => void reviewProposal(proposal, "rejected")}>拒绝</button>
                  </div>
                )}
              </article>
            ))}
          </div>
          {canCreateDraftPlan(audit) && !draftPlan && (
            <button type="button" className="secondary wide" disabled={busy} onClick={() => void createDraftPlan()}>
              将已审核规划提案转换为计划草案
            </button>
          )}
          {audit.proposals.some(item => item.role === "planner") && (
            <small className="cognition-requirements">
              计划草案条件：规划提案已批准（{plannerApproved ? "满足" : "未满足"}）、安全提案已批准（{safetyApproved ? "满足" : "未满足"}）、确定性安全门禁允许创建（{gate?.plan_creation_authorized ? "满足" : "未满足"}）。
            </small>
          )}
        </div>
      )}

      {draftPlan && (
        <div className="cognition-draft-plan">
          <strong>计划草案：{draftPlan.title}</strong>
          <small>{draftPlan.steps.length} 个步骤 · 当前状态：{draftPlan.status === "draft" ? "待主人审核" : draftPlan.status === "approved" ? "已批准" : "已拒绝或取消"}</small>
          <ol>{draftPlan.steps.map(step => <li key={step.step_id}>{step.action} · {step.description}</li>)}</ol>
          {draftPlan.status === "draft" && (
            <div className="cognition-review-actions">
              <button type="button" className="secondary" disabled={busy} onClick={() => void reviewDraftPlan("approved")}>主人批准计划</button>
              <button type="button" className="secondary" disabled={busy} onClick={() => void reviewDraftPlan("rejected")}>拒绝计划</button>
            </div>
          )}
          {draftPlan.status === "approved" && <small>计划已获主人批准并进入待执行列表。但服务端动作分发器与独立执行验证尚未实现，当前暂不可执行；不会启动动作或伪造执行状态。</small>}
        </div>
      )}
    </section>
  );
}
