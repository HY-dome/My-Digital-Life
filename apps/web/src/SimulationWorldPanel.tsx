import { useEffect, useState } from "react";

type ApiFetch = (input: RequestInfo | URL, init?: RequestInit) => Promise<Response>;

type SimulationSummary = {
  simulation_id: string;
  scene_name: string;
  status: "running" | "paused" | "completed" | "aborted" | string;
  seed: number;
};

type WorldObject = {
  object_id: string;
  kind: string;
  name: string;
  properties: Record<string, unknown>;
  position: Record<string, number>;
  is_active: boolean;
};

type WorldObservation = {
  observation_id: string;
  observation_type: string;
  subject_object_id?: string | null;
  payload: Record<string, unknown>;
  observed_at: string;
};

type WorldTick = {
  tick_id: string;
  tick_index: number;
  delta_seconds: number;
  object_updates: Array<{ object_id: string; before: Record<string, number>; after: Record<string, number> }>;
  collisions: Array<Record<string, unknown>>;
};

type WorldSnapshot = {
  simulation: SimulationSummary & { world_state: Record<string, unknown> };
  objects: WorldObject[];
  observations: WorldObservation[];
  ticks: WorldTick[];
};

type Props = {
  entityId: string;
  apiFetch: ApiFetch;
};

const statusLabels: Record<string, string> = {
  running: "运行中",
  paused: "已暂停",
  completed: "已结束",
  aborted: "已终止",
};

const kindLabels: Record<string, string> = {
  agent: "数字人",
  prop: "障碍物",
  hazard: "危险源",
  location: "地点",
  resource: "资源",
};

export function worldPositionToPercent(position: Record<string, number>) {
  const x = Number.isFinite(position.x) ? position.x : 0;
  const z = Number.isFinite(position.z) ? position.z : 0;
  return {
    left: 50 + Math.max(-5, Math.min(5, x)) * 8,
    top: 50 - Math.max(-5, Math.min(5, z)) * 8,
  };
}

export default function SimulationWorldPanel({ entityId, apiFetch }: Props) {
  const [simulations, setSimulations] = useState<SimulationSummary[]>([]);
  const [selectedId, setSelectedId] = useState("");
  const [world, setWorld] = useState<WorldSnapshot | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("正在读取沙盒场景…");

  async function requestJson(path: string, init?: RequestInit): Promise<any> {
    const response = await apiFetch(path, init);
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      const detail = data?.detail;
      throw new Error(typeof detail === "string" ? detail : "请求失败（HTTP " + response.status + "）");
    }
    return data;
  }

  async function refreshList(preferredId?: string) {
    const items = await requestJson("/api/v1/life/" + encodeURIComponent(entityId) + "/simulations") as SimulationSummary[];
    setSimulations(items);
    const nextId = preferredId || (items.some(item => item.simulation_id === selectedId) ? selectedId : items[0]?.simulation_id || "");
    setSelectedId(nextId);
    if (nextId) {
      const snapshot = await requestJson(
        "/api/v1/life/" + encodeURIComponent(entityId) + "/simulations/" + encodeURIComponent(nextId) + "/world"
      ) as WorldSnapshot;
      setWorld(snapshot);
    } else {
      setWorld(null);
    }
    return items;
  }

  async function refreshWorld(simulationId = selectedId) {
    if (!simulationId) return;
    const snapshot = await requestJson(
      "/api/v1/life/" + encodeURIComponent(entityId) + "/simulations/" + encodeURIComponent(simulationId) + "/world"
    ) as WorldSnapshot;
    setWorld(snapshot);
  }

  useEffect(() => {
    let active = true;
    void (async () => {
      try {
        const items = await requestJson("/api/v1/life/" + encodeURIComponent(entityId) + "/simulations") as SimulationSummary[];
        if (!active) return;
        setSimulations(items);
        const firstId = items[0]?.simulation_id || "";
        setSelectedId(firstId);
        if (firstId) {
          const snapshot = await requestJson(
            "/api/v1/life/" + encodeURIComponent(entityId) + "/simulations/" + encodeURIComponent(firstId) + "/world"
          ) as WorldSnapshot;
          if (active) setWorld(snapshot);
        } else {
          setMessage("尚无沙盒场景。创建示例场景后即可推进时间步。");
        }
      } catch (error) {
        if (active) setMessage(error instanceof Error ? error.message : "读取沙盒场景失败");
      }
    })();
    return () => { active = false; };
  }, [entityId]);

  async function createExampleScene() {
    if (busy) return;
    setBusy(true);
    setMessage("正在创建场景与示例物体…");
    try {
      const scene = await requestJson("/api/v1/life/" + encodeURIComponent(entityId) + "/simulations", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          scene_name: "浏览器交互沙盒",
          seed: 29,
          world_state: { gravity: 9.81, coordinate_system: "x-z top-down", simulation_kind: "bounded_kinematics" }
        })
      }) as SimulationSummary;
      const base = "/api/v1/life/" + encodeURIComponent(entityId) + "/simulations/" + encodeURIComponent(scene.simulation_id) + "/objects";
      await requestJson(base, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          kind: "agent",
          name: "数字人",
          properties: { velocity: { x: 0.5, y: 0, z: 0 }, collision_radius: 0.35 },
          position: { x: 0, y: 0, z: 0 }
        })
      });
      await requestJson(base, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          kind: "prop",
          name: "测试障碍物",
          properties: { collision_radius: 0.5 },
          position: { x: 2, y: 0, z: 0 }
        })
      });
      await refreshList(scene.simulation_id);
      setMessage("示例场景已创建。每次推进最多 1 秒；本面板只运行基础运动学与碰撞检测。");
    } catch (error) {
      setMessage(error instanceof Error ? "场景创建未完全完成：" + error.message : "场景创建未完全完成");
      try { await refreshList(); } catch { /* 保留原始错误提示 */ }
    } finally {
      setBusy(false);
    }
  }

  async function advance() {
    if (!selectedId || busy || world?.simulation.status !== "running") return;
    setBusy(true);
    try {
      await requestJson(
        "/api/v1/life/" + encodeURIComponent(entityId) + "/simulations/" + encodeURIComponent(selectedId) + "/ticks",
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ delta_seconds: 0.25 })
        }
      );
      await refreshWorld();
      setMessage("已推进 0.25 秒，并保存物体更新、碰撞与观察记录。");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "时间步进失败");
    } finally {
      setBusy(false);
    }
  }

  async function changeStatus(status: "running" | "paused" | "completed" | "aborted") {
    if (!selectedId || busy) return;
    setBusy(true);
    try {
      await requestJson(
        "/api/v1/life/" + encodeURIComponent(entityId) + "/simulations/" + encodeURIComponent(selectedId) + "/status",
        {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ status })
        }
      );
      await refreshList(selectedId);
      setMessage("场景状态已更新：" + (statusLabels[status] || status));
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "场景状态更新失败");
    } finally {
      setBusy(false);
    }
  }

  async function selectScene(nextId: string) {
    setSelectedId(nextId);
    setWorld(null);
    setBusy(true);
    try {
      await refreshWorld(nextId);
      setMessage("已切换场景。");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "读取场景失败");
    } finally {
      setBusy(false);
    }
  }

  const objects = world?.objects.filter(item => item.is_active) ?? [];
  const collisions = world?.ticks[0]?.collisions ?? [];

  return (
    <section className="panel simulation-world-panel">
      <div className="panel-head">
        <span>06 / 环境沙盒</span>
        <span className="simulation-world-tag">基础运动学 · 非完整物理引擎</span>
      </div>
      <p className="simulation-world-note">
        此处为可持久化的俯视运动学实验场：物体按速度推进，并记录几何碰撞。它不是 MHR 三维人体视口，也不代表真实人体动力学或碰撞响应。
      </p>
      <div className="simulation-world-toolbar">
        <label>
          场景
          <select value={selectedId} onChange={event => void selectScene(event.target.value)} disabled={busy || simulations.length === 0}>
            {simulations.map(item => <option key={item.simulation_id} value={item.simulation_id}>{item.scene_name} · {statusLabels[item.status] || item.status}</option>)}
          </select>
        </label>
        <button className="secondary" onClick={() => void createExampleScene()} disabled={busy}>创建示例场景</button>
        <button className="secondary" onClick={() => void refreshList()} disabled={busy}>刷新</button>
      </div>
      {world && (
        <>
          <div className="simulation-world-meta">
            <span>状态：{statusLabels[world.simulation.status] || world.simulation.status}</span>
            <span>物体：{objects.length}</span>
            <span>时间步：{world.ticks[0]?.tick_index ?? 0}</span>
            <span>观察：{world.observations.length}</span>
          </div>
          <div className="simulation-world-stage" role="img" aria-label="俯视运动学沙盒，横轴为 X，纵轴为 Z">
            <div className="simulation-world-axis simulation-world-axis-x">X</div>
            <div className="simulation-world-axis simulation-world-axis-z">Z</div>
            <div className="simulation-world-origin" />
            {objects.map(item => {
              const point = worldPositionToPercent(item.position);
              return (
                <div
                  className={"simulation-world-object " + (item.kind === "agent" ? "is-agent" : "is-prop")}
                  key={item.object_id}
                  style={{ left: point.left + "%", top: point.top + "%" }}
                  title={item.name + " · (" + (item.position.x ?? 0) + ", " + (item.position.z ?? 0) + ")"}
                >
                  <span>{item.kind === "agent" ? "人" : "物"}</span>
                </div>
              );
            })}
          </div>
          <div className="simulation-world-legend">
            <span><i className="simulation-world-dot is-agent" />数字人</span>
            <span><i className="simulation-world-dot is-prop" />场景物体</span>
            <span>坐标范围：X/Z ±5 m</span>
          </div>
          <div className="simulation-world-actions">
            <button className="primary" onClick={() => void advance()} disabled={busy || world.simulation.status !== "running"}>单步推进 0.25 秒</button>
            {world.simulation.status === "running" && <button className="secondary" onClick={() => void changeStatus("paused")} disabled={busy}>暂停场景</button>}
            {world.simulation.status === "paused" && <button className="secondary" onClick={() => void changeStatus("running")} disabled={busy}>恢复场景</button>}
            {["running", "paused"].includes(world.simulation.status) && <button className="secondary" onClick={() => void changeStatus("completed")} disabled={busy}>结束场景</button>}
            {["running", "paused"].includes(world.simulation.status) && <button className="danger" onClick={() => void changeStatus("aborted")} disabled={busy}>终止场景</button>}
          </div>
          <div className="simulation-world-details">
            <div>
              <strong>活动物体</strong>
              {objects.length === 0 ? <small>当前场景没有活动物体。</small> : objects.map(item => (
                <small key={item.object_id}>{kindLabels[item.kind] || item.kind} · {item.name} · X {Number(item.position.x ?? 0).toFixed(2)} / Z {Number(item.position.z ?? 0).toFixed(2)} m</small>
              ))}
            </div>
            <div>
              <strong>最近碰撞记录</strong>
              {collisions.length === 0 ? <small>最近时间步没有碰撞记录。</small> : collisions.map((item, index) => (
                <small key={index}>{String(item.object_a ?? "物体 A")} ↔ {String(item.object_b ?? "物体 B")}</small>
              ))}
            </div>
            <div>
              <strong>环境观察（最近 50 条）</strong>
              {world.observations.length === 0 ? <small>尚无环境观察。</small> : world.observations.slice(0, 5).map(item => (
                <small key={item.observation_id}>{item.observation_type} · {JSON.stringify(item.payload)}</small>
              ))}
            </div>
          </div>
        </>
      )}
      <p className="simulation-world-message" aria-live="polite">{message}</p>
    </section>
  );
}
