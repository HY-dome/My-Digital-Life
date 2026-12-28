import { useEffect, useMemo, useState, type FormEvent } from "react";

type ApiFetch = (input: RequestInfo | URL, init?: RequestInit) => Promise<Response>;

type MuscleProfile = {
  muscle_id: string;
  name: string;
  origin_joint: string;
  insertion_joint: string;
  target_joint: string;
  max_isometric_force_n: number;
  optimal_fiber_length_m: number;
  tendon_slack_length_m: number;
  pennation_angle_rad: number;
  moment_arm_m: number;
  parameter_provenance: {
    source_type: string;
    source_name?: string | null;
    calibration_status: string;
  };
  actuator_eligibility: string;
};

type MuscleResult = {
  name: string;
  excitation: number;
  activation: number;
  musculotendon_length_m: number;
  force_n: number;
  moment_arm_m: number;
  torque_nm: number;
  target_joint: string;
  parameter_provenance: {
    source_type: string;
    calibration_status: string;
  };
  actuator_eligibility: string;
};

type ActivationFrame = {
  frame_id: string;
  muscle_id: string;
  revision: number;
  body_pose_revision: number | null;
  excitation: number;
  activation: number;
  force_n: number;
  torque_nm: number;
  created_at: string;
};

type ActivationResult = {
  body_pose_revision: number;
  delta_seconds: number;
  muscles: MuscleResult[];
  joint_torque_vectors_nm: Record<string, number[]>;
  actuator_status: string;
  pose_modified: boolean;
  external_actuators_connected: boolean;
};

type RigPose = {
  rig: {
    hierarchy: Array<{ index: number; name: string; parent_index: number }>;
  };
  pose: { revision: number };
};

type GoalOption = {
  goal_id: string;
  title: string;
  status: string;
  progress: number;
  priority: number;
};

type BodyActionPlan = {
  plan_id: string;
  simulation_id: string;
  rig_id: string;
  goal_id: string | null;
  source_pose_revision: number;
  plan_sha256: string;
  status: string;
  plan?: {
    delta_seconds: number;
    duration_seconds: number;
    steps: number;
    excitations: Record<string, number>;
    goal_progress?: {
      goal_id: string;
      expected_progress: number;
      progress_delta: number;
    } | null;
  };
  reviewed_by?: string | null;
  review_note?: string | null;
  resulting_pose_revision?: number | null;
  execution_step: number;
  steps_total?: number;
  execution_result?: {
    steps_completed?: number;
    steps_total?: number;
    final_pose_revision?: number;
    interruption?: string | null;
    goal_progress?: {
      goal_id: string;
      progress_before: number;
      progress_delta: number;
      progress_after: number;
      goal_status_after: string;
      evidence_status: string;
    } | null;
    failure?: string;
  } | null;
  safety_review?: { decision?: string; reasons?: string[]; warnings?: string[] } | null;
  created_at?: string;
};

export function buildBodyActionPlanPayload(input: {
  poseRevision: number;
  profiles: Array<{ name: string }>;
  excitations: Record<string, number>;
  deltaSeconds: number;
  steps: number;
  goalId?: string;
  goalProgressDelta?: number;
}) {
  if (!Number.isSafeInteger(input.poseRevision) || input.poseRevision < 1) {
    throw new Error("身体姿态版本无效，请先同步 MHR 骨架");
  }
  if (!Number.isFinite(input.deltaSeconds) || input.deltaSeconds < 0.001 || input.deltaSeconds > 0.05) {
    throw new Error("动作时间步必须在 0.001 至 0.05 秒之间");
  }
  if (!Number.isSafeInteger(input.steps) || input.steps < 1 || input.steps > 20) {
    throw new Error("动作检查点数量必须在 1 至 20 之间");
  }
  if (input.profiles.length === 0) throw new Error("请先配置至少一条肌肉");
  const excitations = Object.fromEntries(input.profiles.map(profile => {
    const value = input.excitations[profile.name] ?? 0;
    if (!Number.isFinite(value) || value < 0 || value > 1) {
      throw new Error("肌肉激励必须在 0 至 1 之间");
    }
    return [profile.name, value];
  }));
  if (!Object.values(excitations).some(value => value > 0)) {
    throw new Error("至少需要一条非零肌肉激励");
  }
  if (input.goalId) {
    if (!Number.isFinite(input.goalProgressDelta) || (input.goalProgressDelta ?? 0) <= 0 || (input.goalProgressDelta ?? 0) > 1) {
      throw new Error("关联目标时，必须设置大于 0 且不超过 100% 的进度增量");
    }
  } else if (input.goalProgressDelta !== undefined && input.goalProgressDelta !== 0) {
    throw new Error("未选择目标时不能设置目标进度增量");
  }
  return {
    expected_pose_revision: input.poseRevision,
    excitations,
    delta_seconds: input.deltaSeconds,
    steps: input.steps,
    source: "owner_directed" as const,
    ...(input.goalId ? { goal_id: input.goalId, goal_progress_delta: input.goalProgressDelta } : {}),
  };
}

type Props = {
  entityId: string;
  simulationId: string | null;
  rigId: string | null;
  apiFetch: ApiFetch;
};

type ProfileDraft = {
  name: string;
  origin_joint: string;
  insertion_joint: string;
  target_joint: string;
  max_isometric_force_n: string;
  optimal_fiber_length_m: string;
  tendon_slack_length_m: string;
  pennation_angle_rad: string;
  moment_arm_m: string;
};

const emptyDraft: ProfileDraft = {
  name: "",
  origin_joint: "",
  insertion_joint: "",
  target_joint: "",
  max_isometric_force_n: "",
  optimal_fiber_length_m: "",
  tendon_slack_length_m: "",
  pennation_angle_rad: "",
  moment_arm_m: "",
};

export function parseTorqueAxis(value: string): [number, number, number] {
  const parts = value.split(",").map(item => Number(item.trim()));
  if (parts.length !== 3 || parts.some(item => !Number.isFinite(item))) {
    throw new Error("力矩轴必须是三个以逗号分隔的有限数字");
  }
  if (Math.hypot(...parts) < 1e-8 || parts.some(item => Math.abs(item) > 1)) {
    throw new Error("力矩轴不能为零向量，且每个分量绝对值不得超过 1");
  }
  return [parts[0], parts[1], parts[2]];
}

export default function MuscleControlPanel({ entityId, simulationId, rigId, apiFetch }: Props) {
  const [profiles, setProfiles] = useState<MuscleProfile[]>([]);
  const [jointNames, setJointNames] = useState<string[]>([]);
  const [draft, setDraft] = useState<ProfileDraft>(emptyDraft);
  const [torqueAxis, setTorqueAxis] = useState("0,0,1");
  const [excitations, setExcitations] = useState<Record<string, number>>({});
  const [deltaSeconds, setDeltaSeconds] = useState("0.02");
  const [actionDeltaSeconds, setActionDeltaSeconds] = useState("0.02");
  const [result, setResult] = useState<ActivationResult | null>(null);
  const [history, setHistory] = useState<ActivationFrame[]>([]);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("等待 MHR 身体 Rig 注册");
  const [poseRevision, setPoseRevision] = useState(0);
  const [goals, setGoals] = useState<GoalOption[]>([]);
  const [selectedGoalId, setSelectedGoalId] = useState("");
  const [goalProgressDelta, setGoalProgressDelta] = useState("0.05");
  const [actionSteps, setActionSteps] = useState("3");
  const [actionPlans, setActionPlans] = useState<BodyActionPlan[]>([]);
  const [actionPlanBusy, setActionPlanBusy] = useState(false);
  const [actionPlanMessage, setActionPlanMessage] = useState("动作计划尚未创建");

  const basePath = useMemo(() => {
    if (!simulationId || !rigId) return "";
    return "/api/v1/life/" + encodeURIComponent(entityId)
      + "/simulations/" + encodeURIComponent(simulationId)
      + "/mhr-rigs/" + encodeURIComponent(rigId);
  }, [entityId, simulationId, rigId]);

  async function requestJson(path: string, init?: RequestInit): Promise<any> {
    const response = await apiFetch(path, init);
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      const detail = data?.detail;
      throw new Error(typeof detail === "string" ? detail : "请求失败（HTTP " + response.status + "）");
    }
    return data;
  }

  async function refresh() {
    if (!basePath) return;
    const [items, pose, frames, goalItems, planItems] = await Promise.all([
      requestJson(basePath + "/muscle-profiles") as Promise<MuscleProfile[]>,
      requestJson(basePath + "/pose") as Promise<RigPose>,
      requestJson(basePath + "/muscle-activation-frames?limit=30") as Promise<ActivationFrame[]>,
      requestJson("/api/v1/life/" + encodeURIComponent(entityId) + "/goals?status=active") as Promise<GoalOption[]>,
      requestJson("/api/v1/life/" + encodeURIComponent(entityId) + "/body-action-plans?limit=20") as Promise<BodyActionPlan[]>,
    ]);
    setProfiles(items);
    setJointNames(pose.rig.hierarchy.map(item => item.name));
    setPoseRevision(pose.pose.revision);
    setGoals(goalItems);
    setSelectedGoalId(current => current && goalItems.some(goal => goal.goal_id === current) ? current : "");
    setActionPlans(planItems);
    setHistory(frames);
    setExcitations(current => {
      const next: Record<string, number> = {};
      for (const item of items) next[item.name] = current[item.name] ?? 0;
      return next;
    });
    if (items.length === 0) setMessage("Rig 已连接，尚无肌肉配置。请添加参数来源明确的沙盒肌肉配置。");
    else setMessage("已读取 " + items.length + " 个肌肉配置；所有激励默认保持为 0。");
  }

  useEffect(() => {
    let active = true;
    if (!basePath) {
      setProfiles([]);
      setJointNames([]);
      setResult(null);
      setPoseRevision(0);
      setGoals([]);
      setActionPlans([]);
      setSelectedGoalId("");
      setMessage("等待 MHR 身体 Rig 注册");
      return () => { active = false; };
    }
    void (async () => {
      try {
        const [items, pose, frames, goalItems, planItems] = await Promise.all([
          requestJson(basePath + "/muscle-profiles") as Promise<MuscleProfile[]>,
          requestJson(basePath + "/pose") as Promise<RigPose>,
          requestJson(basePath + "/muscle-activation-frames?limit=30") as Promise<ActivationFrame[]>,
          requestJson("/api/v1/life/" + encodeURIComponent(entityId) + "/goals?status=active") as Promise<GoalOption[]>,
          requestJson("/api/v1/life/" + encodeURIComponent(entityId) + "/body-action-plans?limit=20") as Promise<BodyActionPlan[]>,
        ]);
        if (!active) return;
        setProfiles(items);
        setJointNames(pose.rig.hierarchy.map(item => item.name));
        setPoseRevision(pose.pose.revision);
        setGoals(goalItems);
        setSelectedGoalId(current => current && goalItems.some(goal => goal.goal_id === current) ? current : "");
        setActionPlans(planItems);
        setHistory(frames);
        setExcitations(current => {
          const next: Record<string, number> = {};
          for (const item of items) next[item.name] = current[item.name] ?? 0;
          return next;
        });
        setMessage(items.length === 0
          ? "Rig 已连接，尚无肌肉配置。请添加参数来源明确的沙盒肌肉配置。"
          : "已读取 " + items.length + " 个肌肉配置；所有激励默认保持为 0。");
      } catch (error) {
        if (active) setMessage(error instanceof Error ? error.message : "肌肉配置读取失败");
      }
    })();
    return () => { active = false; };
  }, [basePath]);

  function updateDraft(field: keyof ProfileDraft, value: string) {
    setDraft(current => ({ ...current, [field]: value }));
  }

  async function createProfile(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!basePath || busy) return;
    setBusy(true);
    try {
      const axis = parseTorqueAxis(torqueAxis);
      const numeric = (field: keyof ProfileDraft) => {
        const value = Number(draft[field]);
        if (!draft[field].trim() || !Number.isFinite(value)) throw new Error("请填写所有肌肉参数的有限数值");
        return value;
      };
      if (!draft.name.trim() || !draft.origin_joint || !draft.insertion_joint || !draft.target_joint) {
        throw new Error("请填写肌肉名称并选择起点、止点和目标关节");
      }
      await requestJson(basePath + "/muscle-profiles", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          name: draft.name.trim(),
          origin_joint: draft.origin_joint,
          insertion_joint: draft.insertion_joint,
          target_joint: draft.target_joint,
          max_isometric_force_n: numeric("max_isometric_force_n"),
          optimal_fiber_length_m: numeric("optimal_fiber_length_m"),
          tendon_slack_length_m: numeric("tendon_slack_length_m"),
          pennation_angle_rad: numeric("pennation_angle_rad"),
          moment_arm_m: numeric("moment_arm_m"),
          torque_axis_xyz: axis,
          parameter_source_type: "assumed",
        }),
      });
      setDraft(emptyDraft);
      await refresh();
      setMessage("肌肉配置已保存；来源标记为“假设”，尚未校准。");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "肌肉配置保存失败");
    } finally {
      setBusy(false);
    }
  }

  async function refreshPlanContext() {
    if (actionPlanBusy) return;
    setActionPlanBusy(true);
    try {
      await refresh();
      setActionPlanMessage("已刷新当前姿态、active 目标与身体动作计划列表。");
    } catch (error) {
      setActionPlanMessage(error instanceof Error ? error.message : "目标与计划刷新失败");
    } finally {
      setActionPlanBusy(false);
    }
  }

  async function createBodyActionPlan() {
    if (!basePath || actionPlanBusy || profiles.length === 0) return;
    setActionPlanBusy(true);
    try {
      const latestPose = await requestJson(basePath + "/pose") as RigPose;
      const latestPoseRevision = latestPose.pose.revision;
      setPoseRevision(latestPoseRevision);
      const count = Number(actionSteps);
      const delta = selectedGoalId ? Number(goalProgressDelta) : undefined;
      const linkedGoal = goals.find(goal => goal.goal_id === selectedGoalId);
      if (linkedGoal && (delta ?? 0) > 1 - linkedGoal.progress + 1e-9) {
        throw new Error("本次进度增量超过该目标剩余进度；请调低增量或先刷新目标状态");
      }
      const payload = buildBodyActionPlanPayload({
        poseRevision: latestPoseRevision,
        profiles,
        excitations,
        deltaSeconds: Number(actionDeltaSeconds),
        steps: count,
        goalId: selectedGoalId || undefined,
        goalProgressDelta: delta,
      });
      const created = await requestJson(basePath + "/action-plans", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      await refresh();
      setActionPlanMessage("计划已创建，状态：" + created.status + "。请先核对计划摘要与安全检查，再单独审批。");
    } catch (error) {
      setActionPlanMessage(error instanceof Error ? error.message : "身体动作计划创建失败");
    } finally {
      setActionPlanBusy(false);
    }
  }

  async function reviewBodyActionPlan(plan: BodyActionPlan, decision: "approved" | "rejected") {
    if (actionPlanBusy) return;
    setActionPlanBusy(true);
    try {
      const result = await requestJson("/api/v1/life/" + encodeURIComponent(entityId) + "/body-action-plans/" + encodeURIComponent(plan.plan_id) + "/review", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          decision,
          approved_plan_sha256: plan.plan_sha256,
          note: decision === "approved" ? "主人在数字生命工作台审核精确计划哈希后批准沙盒执行" : "主人拒绝该沙盒身体动作计划",
        }),
      });
      await refresh();
      setActionPlanMessage(decision === "approved"
        ? "计划已审批，但尚未执行。请再次检查当前姿态与安全状态，再手动启动。"
        : "计划已拒绝；未执行任何动作。");
      return result;
    } catch (error) {
      setActionPlanMessage(error instanceof Error ? error.message : "计划审核失败");
    } finally {
      setActionPlanBusy(false);
    }
  }

  async function runBodyActionPlan(plan: BodyActionPlan, operation: "execute" | "continue" | "resume" | "pause" | "cancel") {
    if (actionPlanBusy) return;
    setActionPlanBusy(true);
    try {
      const base = "/api/v1/life/" + encodeURIComponent(entityId) + "/body-action-plans/" + encodeURIComponent(plan.plan_id);
      const init: RequestInit = operation === "pause" || operation === "cancel"
        ? { method: "POST" }
        : {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              approved_plan_sha256: plan.plan_sha256,
              ...(operation === "continue" || operation === "resume" ? { expected_execution_step: plan.execution_step } : {}),
            }),
          };
      const result = await requestJson(base + (operation === "execute" ? "/execute" : "/" + operation), init);
      await refresh();
      if (operation === "execute" || operation === "continue") {
        setActionPlanMessage(
          result.status === "executed"
            ? "动作计划已完成。目标进度证据：" + (result.execution_result?.goal_progress ? "已由服务端沙盒检查点确认并更新。" : "本计划未绑定目标。")
            : "已完成一个人工触发的沙盒动作检查点；下一步不会自动运行，请再次检查状态后手动继续。",
        );
      } else {
        setActionPlanMessage("动作计划状态已更新为：" + result.status);
      }
    } catch (error) {
      setActionPlanMessage(error instanceof Error ? error.message : "身体动作执行操作失败");
      await refresh().catch(() => undefined);
    } finally {
      setActionPlanBusy(false);
    }
  }

  async function stepActivation() {
    if (!basePath || busy || profiles.length === 0) return;
    setBusy(true);
    try {
      const dt = Number(deltaSeconds);
      if (!Number.isFinite(dt) || dt <= 0 || dt > 0.25) {
        throw new Error("时间步必须大于 0 且不超过 0.25 秒");
      }
      const payload = Object.fromEntries(profiles.map(item => [item.name, excitations[item.name] ?? 0]));
      const next = await requestJson(basePath + "/muscle-activation-steps", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ excitations: payload, delta_seconds: dt }),
      }) as ActivationResult;
      setResult(next);
      const frames = await requestJson(basePath + "/muscle-activation-frames?limit=30") as ActivationFrame[];
      setHistory(frames);
      setMessage("已计算并保存肌肉激活帧；本次只生成力矩提案，未修改身体姿态。");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "肌肉激活计算失败");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="panel muscle-control-panel">
      <div className="panel-head">
        <span>07 / 肌肉动力学</span>
        <span className="muscle-control-tag">沙盒提案 · 不驱动姿态</span>
      </div>
      <p className="muscle-control-note">
        肌肉参数必须由主人提供并标记来源。当前配置默认标记为“假设、未校准”；激励计算只生成肌肉力与关节力矩提案，不会驱动 MHR 网格或外部设备。
      </p>
      {!basePath ? <p className="muscle-control-message">{message}</p> : <>
        <form className="muscle-profile-editor" onSubmit={createProfile}>
          <h3>添加肌肉参数配置</h3>
          <div className="muscle-profile-grid">
            <label>肌肉名称<input value={draft.name} onChange={event => updateDraft("name", event.target.value)} maxLength={120} required placeholder="例如：arm_flexor" /></label>
            <label>起点关节<select value={draft.origin_joint} onChange={event => updateDraft("origin_joint", event.target.value)} required><option value="">选择起点</option>{jointNames.map(name => <option key={name} value={name}>{name}</option>)}</select></label>
            <label>止点关节<select value={draft.insertion_joint} onChange={event => updateDraft("insertion_joint", event.target.value)} required><option value="">选择止点</option>{jointNames.map(name => <option key={name} value={name}>{name}</option>)}</select></label>
            <label>目标关节<select value={draft.target_joint} onChange={event => updateDraft("target_joint", event.target.value)} required><option value="">选择目标</option>{jointNames.map(name => <option key={name} value={name}>{name}</option>)}</select></label>
            <label>最大等长力（N）<input type="number" min="0.001" max="10000" step="any" value={draft.max_isometric_force_n} onChange={event => updateDraft("max_isometric_force_n", event.target.value)} required /></label>
            <label>最佳纤维长度（m）<input type="number" min="0.000001" max="1" step="any" value={draft.optimal_fiber_length_m} onChange={event => updateDraft("optimal_fiber_length_m", event.target.value)} required /></label>
            <label>肌腱松弛长度（m）<input type="number" min="0" max="2" step="any" value={draft.tendon_slack_length_m} onChange={event => updateDraft("tendon_slack_length_m", event.target.value)} required /></label>
            <label>羽状角（rad）<input type="number" min="0" max="1.498" step="any" value={draft.pennation_angle_rad} onChange={event => updateDraft("pennation_angle_rad", event.target.value)} required /></label>
            <label>力臂（m）<input type="number" min="0.001" max="0.2" step="any" value={draft.moment_arm_m} onChange={event => updateDraft("moment_arm_m", event.target.value)} required /></label>
            <label>力矩轴（X,Y,Z）<input value={torqueAxis} onChange={event => setTorqueAxis(event.target.value)} required placeholder="0,0,1" /></label>
          </div>
          <button className="secondary" type="submit" disabled={busy || jointNames.length === 0}>保存假设参数配置</button>
        </form>

        <div className="muscle-activation-editor">
          <div className="muscle-activation-head">
            <strong>激励控制</strong>
            <label>时间步（秒）<input type="number" min="0.001" max="0.25" step="0.001" value={deltaSeconds} onChange={event => setDeltaSeconds(event.target.value)} /></label>
          </div>
          {profiles.length === 0 ? <p className="muscle-control-message">尚无肌肉配置，保存参数后可进行激活计算。</p> : profiles.map(profile => (
            <div className="muscle-activation-row" key={profile.muscle_id}>
              <div><strong>{profile.name}</strong><small>{profile.origin_joint} → {profile.insertion_joint} · {profile.target_joint}</small></div>
              <label><span>{(excitations[profile.name] ?? 0).toFixed(2)}</span><input type="range" min="0" max="1" step="0.01" value={excitations[profile.name] ?? 0} onChange={event => setExcitations(current => ({ ...current, [profile.name]: Number(event.target.value) }))} /></label>
              <small>参数来源：{profile.parameter_provenance.source_type} · {profile.parameter_provenance.calibration_status}</small>
            </div>
          ))}
          <button className="secondary" type="button" disabled={busy || profiles.length === 0} onClick={() => void stepActivation()}>{busy ? "正在计算…" : "计算一次肌肉激活与力矩提案"}</button>
        </div>

        {history.length > 0 && <div className="muscle-activation-history">
          <strong>持久化激活历史 · 最近 {history.length} 帧</strong>
          {history.slice(0, 12).map(frame => <div className="muscle-history-row" key={frame.frame_id}>
            <span>帧 {frame.revision}</span>
            <span>姿态版本 {frame.body_pose_revision ?? "历史记录未绑定"}</span>
            <span>激励 {frame.excitation.toFixed(2)}</span>
            <span>激活 {frame.activation.toFixed(3)}</span>
            <span>力 {frame.force_n.toFixed(2)} N</span>
            <span>力矩 {frame.torque_nm.toFixed(3)} N·m</span>
          </div>)}
        </div>}
        <div className="muscle-activation-editor body-action-planner">
          <div className="muscle-activation-head">
            <strong>主人审核的身体动作计划</strong>
            <small>姿态版本 {poseRevision || "未就绪"} · 仅沙盒执行</small>
          </div>
          <p className="muscle-control-note">
            计划会锁定当前姿态版本、肌肉激励和检查点数量。创建、审批、启动与每个后续检查点均由主人分别触发；每次执行最多推进一个检查点，不会自动连续运行。
          </p>
          <div className="muscle-profile-grid">
            <label>关联目标（可选）
              <select value={selectedGoalId} onChange={event => setSelectedGoalId(event.target.value)}>
                <option value="">不关联目标</option>
                {goals.map(goal => <option key={goal.goal_id} value={goal.goal_id}>{goal.title} · {Math.round(goal.progress * 100)}%</option>)}
              </select>
            </label>
            {selectedGoalId && <label>计划完成后的目标进度增量（0–1）
              <input type="number" min="0.0001" max="1" step="0.01" value={goalProgressDelta} onChange={event => setGoalProgressDelta(event.target.value)} />
            </label>}
            <label>动作检查点数量（1–20）
              <input type="number" min="1" max="20" step="1" value={actionSteps} onChange={event => setActionSteps(event.target.value)} />
            </label>
            <label>动作单步时长（秒，最多 0.05）
              <input type="number" min="0.001" max="0.05" step="0.001" value={actionDeltaSeconds} onChange={event => setActionDeltaSeconds(event.target.value)} />
            </label>
          </div>
          <button className="secondary" type="button" disabled={actionPlanBusy} onClick={() => void refreshPlanContext()}>
            {actionPlanBusy ? "正在处理…" : "刷新姿态、目标与计划"}
          </button>
          <button className="secondary" type="button" disabled={actionPlanBusy || profiles.length === 0 || poseRevision < 1} onClick={() => void createBodyActionPlan()}>
            {actionPlanBusy ? "正在处理…" : "创建身体动作计划（不执行）"}
          </button>
          <p className="muscle-control-message">{actionPlanMessage}</p>
          {actionPlans.length > 0 && <div className="muscle-activation-history">
            <strong>身体动作计划记录 · 最近 {actionPlans.length} 项</strong>
            {actionPlans.map(plan => {
              const goal = goals.find(item => item.goal_id === plan.goal_id);
              const total = plan.steps_total ?? plan.execution_result?.steps_total ?? 0;
              const complete = plan.execution_step >= total && total > 0;
              return <div className="muscle-action-plan-row" key={plan.plan_id}>
                <div>
                  <strong>{plan.status === "pending" ? "待主人审核" : plan.status === "approved" ? "已审批待启动" : plan.status === "running" ? "执行中（逐步手动）" : plan.status === "executed" ? "已完成" : plan.status === "blocked" ? "安全门禁阻止" : plan.status === "failed" ? "执行失败" : plan.status === "cancelled" ? "已取消" : plan.status}</strong>
                  <small>检查点 {plan.execution_step}/{total || "—"} · 姿态版本 {plan.source_pose_revision} → {plan.resulting_pose_revision ?? "—"}</small>
                  <small>目标：{goal?.title ?? (plan.goal_id ? "关联目标 " + plan.goal_id : "未关联")} · SHA-256 {plan.plan_sha256}</small>
                  {plan.plan && <small>审批摘要：{plan.plan.steps} 步 × {plan.plan.delta_seconds}s（总计 {plan.plan.duration_seconds}s） · 肌肉激励：{Object.entries(plan.plan.excitations).map(([name, value]) => name + " " + value.toFixed(2)).join("；")}</small>}
                  {plan.plan?.goal_progress && <small>目标进度契约：基线 {Math.round(plan.plan.goal_progress.expected_progress * 100)}% · 完成后增加 {Math.round(plan.plan.goal_progress.progress_delta * 100)}%</small>}
                  {plan.safety_review?.decision && <small>独立安全门禁：{plan.safety_review.decision === "cleared_for_owner_review" ? "通过（仍需主人审核）" : plan.safety_review.decision}</small>}
                  {plan.safety_review?.reasons?.length ? <small>安全门禁拒绝原因：{plan.safety_review.reasons.join("；")}</small> : null}
                  {plan.safety_review?.warnings?.length ? <small>安全审查警告：{plan.safety_review.warnings.join("；")}</small> : null}
                  {plan.execution_result?.failure ? <small>失败原因：{plan.execution_result.failure}</small> : null}
                  {plan.execution_result?.goal_progress && <small>目标进度：{Math.round(plan.execution_result.goal_progress.progress_before * 100)}% → {Math.round(plan.execution_result.goal_progress.progress_after * 100)}% · 服务端沙盒证据</small>}
                </div>
                <div className="muscle-action-plan-buttons">
                  {plan.status === "pending" && <>
                    <button className="secondary" type="button" disabled={actionPlanBusy} onClick={() => void reviewBodyActionPlan(plan, "approved")}>审核并批准</button>
                    <button className="secondary" type="button" disabled={actionPlanBusy} onClick={() => void reviewBodyActionPlan(plan, "rejected")}>拒绝</button>
                  </>}
                  {plan.status === "approved" && <button className="secondary" type="button" disabled={actionPlanBusy} onClick={() => void runBodyActionPlan(plan, "execute")}>手动启动第一步</button>}
                  {plan.status === "running" && <>
                    <button className="secondary" type="button" disabled={actionPlanBusy || complete} onClick={() => void runBodyActionPlan(plan, "continue")}>手动执行下一步</button>
                    <button className="secondary" type="button" disabled={actionPlanBusy} onClick={() => void runBodyActionPlan(plan, "pause")}>暂停</button>
                    <button className="secondary" type="button" disabled={actionPlanBusy} onClick={() => void runBodyActionPlan(plan, "cancel")}>取消</button>
                  </>}
                  {plan.status === "paused" && <>
                    <button className="secondary" type="button" disabled={actionPlanBusy} onClick={() => void runBodyActionPlan(plan, "resume")}>恢复</button>
                    <button className="secondary" type="button" disabled={actionPlanBusy} onClick={() => void runBodyActionPlan(plan, "cancel")}>取消</button>
                  </>}
                </div>
              </div>;
            })}
          </div>}
        </div>
        {result && <div className="muscle-activation-result">
          <strong>最近一次服务端结果</strong>
          <small>姿态版本 {result.body_pose_revision} · 时间步 {result.delta_seconds}s · 姿态未修改 · 外部执行器未连接</small>
          {result.muscles.map(item => <div className="muscle-result-row" key={item.name}>
            <span>{item.name}</span><span>激活 {item.activation.toFixed(3)}</span><span>肌肉力 {item.force_n.toFixed(2)} N</span><span>力矩 {item.torque_nm.toFixed(3)} N·m</span>
          </div>)}
          <small>关节力矩提案：{Object.entries(result.joint_torque_vectors_nm).map(([joint, vector]) => joint + " [" + vector.map(value => value.toFixed(3)).join(", ") + "]").join("；")}</small>
        </div>}
      </>}
      <p className="muscle-control-message">{message}</p>
    </section>
  );
}
