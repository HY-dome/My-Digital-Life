import { useMemo, useState, type ChangeEvent } from "react";
import {
  parseMhrBodyPoseMappingReviewDocumentJson,
  type MhrBodyPoseMappingReviewValidation
} from "./mhr-body-pose-mapping-review-document";
import type { MhrBodyPoseMapping } from "./mhr-body-pose-mapping-audit";

type Props = { disabled?: boolean };
const statusLabel = {
  ready: "结构审核通过（仍需真实验证）",
  incomplete: "审核未完成",
  invalid: "文件无效"
} as const;
const identityQuaternion: [number, number, number, number] = [0, 0, 0, 1];
type EditorState = {
  sourceBodyName: string;
  targetMhrJointName: string;
  sourceParentToTargetParentBasis: string;
  sourceJointToTargetJointBasis: string;
  translationScale: string;
  allowTranslation: boolean;
  reviewer: string;
  method: string;
  sourceLocator: string;
};
const initialEditor: EditorState = {
  sourceBodyName: "",
  targetMhrJointName: "",
  sourceParentToTargetParentBasis: "0, 0, 0, 1",
  sourceJointToTargetJointBasis: "0, 0, 0, 1",
  translationScale: "1",
  allowTranslation: true,
  reviewer: "",
  method: "人工核对源模型解剖语义、层级和局部坐标系",
  sourceLocator: ""
};
function parseQuaternion(value: string): [number, number, number, number] {
  const values = value.split(",").map(item => Number(item.trim()));
  if (values.length !== 4 || values.some(item => !Number.isFinite(item)) ||
      Math.abs(Math.hypot(...values) - 1) > 1e-3) {
    throw new Error("坐标基必须是四个有限数值组成的归一化四元数，例如 0, 0, 0, 1");
  }
  return values as [number, number, number, number];
}

/** Human-authored mapping review UI. No anatomical correspondence is inferred. */
export default function MhrBodyPoseMappingReviewPanel({ disabled = false }: Props) {
  const [jsonText, setJsonText] = useState("");
  const [validation, setValidation] = useState<MhrBodyPoseMappingReviewValidation | null>(null);
  const [error, setError] = useState("");
  const [fileName, setFileName] = useState("");
  const [editor, setEditor] = useState<EditorState>(initialEditor);
  const [unmappedName, setUnmappedName] = useState("");
  const [unmappedReason, setUnmappedReason] = useState("");

  function setDocument(document: MhrBodyPoseMappingReviewValidation["document"]) {
    const next = JSON.stringify(document, null, 2);
    setJsonText(next);
    try {
      setValidation(parseMhrBodyPoseMappingReviewDocumentJson(next));
      setError("");
    } catch (reason) {
      setValidation(null);
      setError(reason instanceof Error ? reason.message : "审核文件解析失败");
    }
  }

  async function importFile(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    if (!file) return;
    setFileName(file.name);
    const text = await file.text();
    setJsonText(text);
    setValidation(null);
    setError("");
    try {
      setValidation(parseMhrBodyPoseMappingReviewDocumentJson(text));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "审核文件解析失败");
    }
  }

  function auditDocument() {
    try {
      const result = parseMhrBodyPoseMappingReviewDocumentJson(jsonText);
      setValidation(result);
      setError("");
    } catch (reason) {
      setValidation(null);
      setError(reason instanceof Error ? reason.message : "审核文件解析失败");
    }
  }

  const document = validation?.document;
  const sourceChoices = useMemo(() => {
    if (!document) return [];
    const used = new Set([
      ...document.mappings.map(item => item.sourceBodyName),
      ...document.explicitly_unmapped_bodies.map(item => item.sourceBodyName)
    ]);
    return document.source_body_inventory.filter(body => body.bodyName !== "world" && !used.has(body.bodyName));
  }, [document]);
  const selectedSource = document?.source_body_inventory.find(body => body.bodyName === editor.sourceBodyName);
  const parentMapping = selectedSource?.parentBodyName && selectedSource.parentBodyName !== "world"
    ? document?.mappings.find(item => item.sourceBodyName === selectedSource.parentBodyName)
    : undefined;
  const rootTarget = document?.target_rig.joints.find(joint => joint.parent_index === -1);
  const requiredTargetParent = selectedSource?.parentBodyName === "world"
    ? rootTarget?.name ?? null
    : parentMapping?.targetMhrJointName ?? null;
  const targetChoices = useMemo(() => {
    if (!document || !requiredTargetParent) return [];
    return document.target_rig.joints.filter(joint => joint.parent_name === requiredTargetParent);
  }, [document, requiredTargetParent]);

  function addMapping() {
    if (!document || !selectedSource || !requiredTargetParent || !editor.reviewer.trim()) {
      setError("请先选择源 body、目标关节并填写审核人；源父级必须已有对应目标父级映射。");
      return;
    }
    try {
      const target = document.target_rig.joints.find(joint => joint.name === editor.targetMhrJointName);
      if (!target || target.parent_name !== requiredTargetParent) {
        throw new Error("所选目标关节不属于要求的目标父级，请重新选择。");
      }
      const scale = Number(editor.translationScale);
      if (!Number.isFinite(scale) || scale < 0) throw new Error("平移比例必须是非负有限数值");
      const mapping: MhrBodyPoseMapping = {
        sourceBodyName: selectedSource.bodyName,
        sourceParentBodyName: selectedSource.parentBodyName ?? "world",
        targetMhrJointName: target.name,
        targetParentMhrJointName: requiredTargetParent,
        sourceParentToTargetParentBasis: parseQuaternion(editor.sourceParentToTargetParentBasis),
        sourceJointToTargetJointBasis: parseQuaternion(editor.sourceJointToTargetJointBasis),
        translationScale: scale,
        allowTranslation: editor.allowTranslation,
        evidence: {
          sourceName: document.source_model.name,
          sourceVersion: document.source_model.version,
          sourceLocator: editor.sourceLocator.trim() || selectedSource.bodyName,
          method: editor.method.trim(),
          reviewedAt: new Date().toISOString(),
          reviewer: editor.reviewer.trim(),
          status: "unverified"
        },
        validationStatus: "pending",
        validationNotes: ["已录入人工候选映射；尚未完成独立数值与解剖验证。"]
      };
      setDocument({ ...document, mappings: [...document.mappings, mapping] });
      setEditor(current => ({ ...current, sourceBodyName: "", targetMhrJointName: "" }));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "无法添加映射");
    }
  }

  function markUnmapped() {
    if (!document || !unmappedName || !unmappedReason.trim()) {
      setError("请选择未映射源 body 并填写明确原因。");
      return;
    }
    setDocument({
      ...document,
      explicitly_unmapped_bodies: [
        ...document.explicitly_unmapped_bodies,
        { sourceBodyName: unmappedName, reason: unmappedReason.trim() }
      ]
    });
    setUnmappedName("");
    setUnmappedReason("");
  }

  function exportDocument() {
    const blob = new Blob([jsonText], { type: "application/json;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const anchor = window.document.createElement("a");
    anchor.href = url;
    anchor.download = fileName ? fileName.replace(/\.json$/i, "") + "-审核版.json" : "MHR-人工映射审核.json";
    anchor.click();
    URL.revokeObjectURL(url);
  }

  const issueSummary = useMemo(() => validation?.audit.issues.slice(0, 20) ?? [], [validation]);
  const availableForDisposition = sourceChoices;
  const updateEditor = <K extends keyof EditorState>(key: K, value: EditorState[K]) =>
    setEditor(current => ({ ...current, [key]: value }));

  return (
    <section className="panel mapping-review-panel">
      <div className="panel-head">
        <span>07 / MHR 人工解剖映射审核</span>
        <span className="live-tag">人工审核 · 不自动猜测</span>
      </div>
      <p>导入审核 JSON 后，可逐项登记源 body 与目标 MHR 关节的父子对应、坐标基、平移策略和证据。新增记录默认未验证，必须经过独立验证才可标记为通过。</p>
      <div className="mapping-review-actions">
        <label className="secondary mapping-file-label">
          导入审核 JSON
          <input type="file" accept=".json,application/json" disabled={disabled} onChange={event => void importFile(event)} />
        </label>
        <button className="secondary" disabled={disabled || !jsonText.trim()} onClick={auditDocument}>审核当前 JSON</button>
        <button className="secondary" disabled={disabled || !jsonText.trim()} onClick={exportDocument}>导出审核文件</button>
      </div>
      {fileName && <small>当前文件：{fileName}</small>}
      {error && <p className="mapping-review-error" role="alert">{error}</p>}
      {validation && document && (
        <>
          <div className="mapping-review-result">
            <strong>{statusLabel[validation.audit.status]}</strong>
            <div className="mapping-review-metrics">
              <span>源 body：{validation.audit.sourceBodyCount}</span>
              <span>目标关节：{validation.audit.targetJointCount}</span>
              <span>映射：{validation.audit.mappingCount}</span>
              <span>已验证映射：{validation.audit.verifiedMappingCount}</span>
              <span>明确未映射：{validation.audit.explicitlyUnmappedBodyCount}</span>
              <span>待处理：{sourceChoices.length}</span>
            </div>
          </div>
          <div className="mapping-review-editor">
            <h3>逐项建立候选映射</h3>
            <p>目标候选仅显示符合源父级映射关系的 MHR 子关节。坐标基初始为单位四元数，必须根据模型坐标系人工核对，不能直接把默认值当成已校准结果。</p>
            <label>源 body
              <select value={editor.sourceBodyName} disabled={disabled} onChange={event => {
                const body = document?.source_body_inventory.find(item => item.bodyName === event.target.value);
                updateEditor("sourceBodyName", event.target.value);
                updateEditor("targetMhrJointName", "");
                updateEditor("sourceLocator", body?.bodyName ?? "");
              }}>
                <option value="">选择待审核源 body</option>
                {sourceChoices.map(body => <option key={body.bodyName} value={body.bodyName}>{body.bodyName} · 父级 {body.parentBodyName ?? "无"}</option>)}
              </select>
            </label>
            <div className="mapping-parent-hint">
              源父级：{selectedSource?.parentBodyName ?? "未选择"} · 要求目标父级：{requiredTargetParent ?? (selectedSource ? "父级映射尚未建立" : "—")}
            </div>
            <label>目标 MHR 关节
              <select value={editor.targetMhrJointName} disabled={disabled || !targetChoices.length} onChange={event => updateEditor("targetMhrJointName", event.target.value)}>
                <option value="">选择符合父级约束的目标关节</option>
                {targetChoices.map(joint => <option key={joint.name} value={joint.name}>{joint.name}</option>)}
              </select>
            </label>
            <div className="mapping-review-grid">
              <label>源父级到目标父级坐标基（四元数 x,y,z,w）
                <input value={editor.sourceParentToTargetParentBasis} disabled={disabled} onChange={event => updateEditor("sourceParentToTargetParentBasis", event.target.value)} />
              </label>
              <label>源关节到目标关节局部坐标基（四元数 x,y,z,w）
                <input value={editor.sourceJointToTargetJointBasis} disabled={disabled} onChange={event => updateEditor("sourceJointToTargetJointBasis", event.target.value)} />
              </label>
              <label>平移比例
                <input type="number" min="0" step="any" value={editor.translationScale} disabled={disabled} onChange={event => updateEditor("translationScale", event.target.value)} />
              </label>
              <label>审核人
                <input value={editor.reviewer} disabled={disabled} onChange={event => updateEditor("reviewer", event.target.value)} placeholder="填写审核人或团队标识" />
              </label>
              <label>审核方法
                <input value={editor.method} disabled={disabled} onChange={event => updateEditor("method", event.target.value)} />
              </label>
              <label>源模型定位信息
                <input value={editor.sourceLocator} disabled={disabled} onChange={event => updateEditor("sourceLocator", event.target.value)} />
              </label>
            </div>
            <label className="mapping-translation-toggle">
              <input type="checkbox" checked={editor.allowTranslation} disabled={disabled} onChange={event => updateEditor("allowTranslation", event.target.checked)} />
              允许平移映射（须根据模型尺度与原点校准）
            </label>
            <button className="secondary" disabled={disabled || !editor.sourceBodyName || !editor.targetMhrJointName || !editor.reviewer.trim()} onClick={addMapping}>添加未验证候选映射</button>
            <div className="mapping-review-existing">
              <h4>已登记映射（{document.mappings.length}）</h4>
              {document.mappings.length === 0 ? <small>尚无映射记录。</small> : document.mappings.map((mapping, index) => (
                <div className="mapping-review-row" key={mapping.sourceBodyName}>
                  <span><b>{mapping.sourceBodyName}</b> → {mapping.targetMhrJointName}</span>
                  <small>父级：{mapping.sourceParentBodyName} → {mapping.targetParentMhrJointName ?? "无"} · 证据：{mapping.evidence.status} · 独立验证：{mapping.validationStatus}</small>
                  <button className="secondary" disabled={disabled} onClick={() => setDocument({
                    ...document,
                    mappings: document.mappings.filter((_, itemIndex) => itemIndex !== index)
                  })}>移除候选映射</button>
                </div>
              ))}
            </div>
            <div className="mapping-review-existing">
              <h4>明确未映射登记（{document.explicitly_unmapped_bodies.length}）</h4>
              <div className="mapping-review-grid">
                <label>源 body
                  <select value={unmappedName} disabled={disabled || !availableForDisposition.length} onChange={event => setUnmappedName(event.target.value)}>
                    <option value="">选择未映射 body</option>
                    {availableForDisposition.map(body => <option key={body.bodyName} value={body.bodyName}>{body.bodyName}</option>)}
                  </select>
                </label>
                <label>未映射原因
                  <input value={unmappedReason} disabled={disabled} onChange={event => setUnmappedReason(event.target.value)} placeholder="例如：无可靠解剖对应或缺少证据" />
                </label>
              </div>
              <button className="secondary" disabled={disabled || !unmappedName || !unmappedReason.trim()} onClick={markUnmapped}>登记为明确未映射</button>
              {document.explicitly_unmapped_bodies.map(item => <div className="mapping-review-row" key={item.sourceBodyName}><b>{item.sourceBodyName}</b><small>{item.reason}</small></div>)}
            </div>
          </div>
          {issueSummary.length > 0 && (
            <div className="mapping-review-result">
              <strong>审核问题（显示前 {issueSummary.length} 项）</strong>
              <ul>{issueSummary.map((issue, index) => <li key={issue.code + index}><b>{issue.code}</b>：{issue.message}</li>)}</ul>
              {validation.audit.issues.length > issueSummary.length && <small>另有 {validation.audit.issues.length - issueSummary.length} 项问题未展开。</small>}
            </div>
          )}
          <small>执行状态：未执行。结构审核通过不等于解剖映射已通过真实人体验证。</small>
        </>
      )}
      {!validation && <textarea className="mapping-json-editor" value={jsonText} disabled={disabled} onChange={event => { setJsonText(event.target.value); setError(""); }} placeholder="请导入审核 JSON，或将完整 JSON 粘贴到此处。" spellCheck={false} aria-label="MHR 人工映射审核 JSON 编辑器" />}
    </section>
  );
}
