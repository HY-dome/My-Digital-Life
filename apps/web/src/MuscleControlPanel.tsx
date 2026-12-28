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
};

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
  const [result, setResult] = useState<ActivationResult | null>(null);
  const [history, setHistory] = useState<ActivationFrame[]>([]);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("等待 MHR 身体 Rig 注册");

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
    const [items, pose, frames] = await Promise.all([
      requestJson(basePath + "/muscle-profiles") as Promise<MuscleProfile[]>,
      requestJson(basePath + "/pose") as Promise<RigPose>,
      requestJson(basePath + "/muscle-activation-frames?limit=30") as Promise<ActivationFrame[]>,
    ]);
    setProfiles(items);
    setJointNames(pose.rig.hierarchy.map(item => item.name));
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
      setMessage("等待 MHR 身体 Rig 注册");
      return () => { active = false; };
    }
    void (async () => {
      try {
        const [items, pose, frames] = await Promise.all([
          requestJson(basePath + "/muscle-profiles") as Promise<MuscleProfile[]>,
          requestJson(basePath + "/pose") as Promise<RigPose>,
          requestJson(basePath + "/muscle-activation-frames?limit=30") as Promise<ActivationFrame[]>,
        ]);
        if (!active) return;
        setProfiles(items);
        setJointNames(pose.rig.hierarchy.map(item => item.name));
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
