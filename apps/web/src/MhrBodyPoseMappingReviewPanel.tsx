import { useMemo, useState, type ChangeEvent } from "react";
import {
  parseMhrBodyPoseMappingReviewDocumentJson,
  type MhrBodyPoseMappingReviewValidation
} from "./mhr-body-pose-mapping-review-document";

type Props = {
  disabled?: boolean;
};

const statusLabel = {
  ready: "结构审核通过（仍需真实验证）",
  incomplete: "审核未完成",
  invalid: "文件无效"
} as const;

/**
 * Browser-side import/edit/audit/export surface for a human-authored mapping
 * worksheet. It deliberately does not infer or create anatomical mappings.
 */
export default function MhrBodyPoseMappingReviewPanel({ disabled = false }: Props) {
  const [jsonText, setJsonText] = useState("");
  const [validation, setValidation] = useState<MhrBodyPoseMappingReviewValidation | null>(null);
  const [error, setError] = useState("");
  const [fileName, setFileName] = useState("");

  async function importFile(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    if (!file) return;
    setFileName(file.name);
    const text = await file.text();
    setJsonText(text);
    setValidation(null);
    setError("");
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

  function exportDocument() {
    const blob = new Blob([jsonText], { type: "application/json;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = fileName ? fileName.replace(/\\.json$/i, "") + "-审核版.json" : "MHR-人工映射审核.json";
    anchor.click();
    URL.revokeObjectURL(url);
  }

  const issueSummary = useMemo(() => validation?.audit.issues.slice(0, 12) ?? [], [validation]);

  return (
    <section className="panel mapping-review-panel">
      <div className="panel-head">
        <span>07 / MHR 人工解剖映射审核</span>
        <span className="live-tag">人工审核 · 不自动猜测</span>
      </div>
      <p>导入 Python 工具生成的审核 JSON，在下方编辑完整 JSON 后执行结构与父级闭合审计，再导出审核版本。当前不会自动建立人体解剖对应关系。</p>
      <div className="mapping-review-actions">
        <label className="secondary mapping-file-label">
          导入审核 JSON
          <input type="file" accept=".json,application/json" disabled={disabled} onChange={event => void importFile(event)} />
        </label>
        <button className="secondary" disabled={disabled || !jsonText.trim()} onClick={auditDocument}>审核当前 JSON</button>
        <button className="secondary" disabled={disabled || !jsonText.trim()} onClick={exportDocument}>导出审核文件</button>
      </div>
      {fileName && <small>当前文件：{fileName}</small>}
      <textarea
        className="mapping-json-editor"
        value={jsonText}
        disabled={disabled}
        onChange={event => { setJsonText(event.target.value); setValidation(null); setError(""); }}
        placeholder="请导入审核 JSON，或将完整 JSON 粘贴到此处。"
        spellCheck={false}
        aria-label="MHR 人工映射审核 JSON 编辑器"
      />
      {error && <p className="mapping-review-error" role="alert">{error}</p>}
      {validation && (
        <div className="mapping-review-result">
          <strong>{statusLabel[validation.audit.status]}</strong>
          <div className="mapping-review-metrics">
            <span>源 body：{validation.audit.sourceBodyCount}</span>
            <span>目标关节：{validation.audit.targetJointCount}</span>
            <span>映射：{validation.audit.mappingCount}</span>
            <span>已验证映射：{validation.audit.verifiedMappingCount}</span>
            <span>明确未映射：{validation.audit.explicitlyUnmappedBodyCount}</span>
          </div>
          {issueSummary.length > 0 && (
            <ul>{issueSummary.map((issue, index) => <li key={issue.code + index}><b>{issue.code}</b>：{issue.message}</li>)}</ul>
          )}
          {validation.audit.issues.length > issueSummary.length && <small>另有 {validation.audit.issues.length - issueSummary.length} 项问题未展开。</small>}
          <small>执行状态：未执行。结构审核通过不等于解剖映射已通过真实人体验证。</small>
        </div>
      )}
    </section>
  );
}
