import { useState, type ChangeEvent } from "react";
import { FileUp, ScanSearch } from "lucide-react";
import type { MhrGlobalSkeleton } from "./mhr-skeleton-transforms";
import {
  createMhrLandmarkParameterPreview,
  type MhrLandmarkPoseEstimate,
  type MhrLandmarkRetargetProfile,
  type MhrLandmarkRetargetResult
} from "./mhr-landmark-rig-retarget";
import type { PoseSkeletonEstimate } from "./LivePoseCapturePanel";
import type { MhrPoseParameter } from "./mhr-pose-influence";
import type { MhrPoseSolveResult } from "./mhr-pose-inverse-solver";

type Props = {
  estimate: PoseSkeletonEstimate | null;
  neutralMhrSkeleton: MhrGlobalSkeleton | null;
  poseParameters: MhrPoseParameter[];
};

export default function MhrLandmarkRetargetReviewPanel({estimate,neutralMhrSkeleton,poseParameters}:Props){
  const [profileText,setProfileText]=useState("");
  const [fileName,setFileName]=useState("");
  const [result,setResult]=useState<MhrLandmarkRetargetResult|null>(null);
  const [solve,setSolve]=useState<MhrPoseSolveResult|null>(null);
  const [error,setError]=useState("");
  const [status,setStatus]=useState("请导入人工审核的 MHR 关键点映射配置。");

  async function importProfile(event:ChangeEvent<HTMLInputElement>){
    const file=event.target.files?.[0];
    if(!file)return;
    setFileName(file.name);
    try{
      const text=await file.text();
      const parsed=JSON.parse(text);
      if(!parsed||typeof parsed!=="object"||Array.isArray(parsed))throw new Error("映射配置必须是 JSON 对象");
      setProfileText(JSON.stringify(parsed,null,2));
      setResult(null);setSolve(null);setError("");setStatus("映射配置已载入，尚未执行结构与质量检查。");
    }catch(cause){
      setProfileText("");setResult(null);setSolve(null);
      setError(cause instanceof Error?cause.message:"映射配置读取失败");
    }
  }

  function preview(){
    setResult(null);setSolve(null);setError("");
    if(!estimate||estimate.status!=="estimated_unverified"){
      setError("当前没有可用的多摄像头三维姿态估计。");return;
    }
    if(!neutralMhrSkeleton||neutralMhrSkeleton.joint_count!==127){
      setError("尚未取得真实 MHR Runtime 的 127 关节中性骨架。");return;
    }
    try{
      const profile=JSON.parse(profileText) as MhrLandmarkRetargetProfile;
      if(poseParameters.length!==204)throw new Error("尚未从 MHR Runtime 取得完整的 204 项姿态参数元数据。");
      const candidate=createMhrLandmarkParameterPreview({
        requestId:"review-"+crypto.randomUUID(),
        estimate:estimate as MhrLandmarkPoseEstimate,
        neutralMhrSkeleton,
        profile,
        parameters:poseParameters
      });
      setResult(candidate.retarget);
      setSolve(candidate.solve);
      setStatus("候选姿态生成成功；仅预览，不会调用 MHR Runtime 或改变网格。");
    }catch(cause){
      setError(cause instanceof Error?cause.message:"映射审核或姿态预览失败");
    }
  }

  return <section className="panel mhr-landmark-review">
    <div className="panel-head"><span><ScanSearch size={15}/> 多摄像头姿态 → MHR 关节映射审核</span><span className="live-tag">仅预览</span></div>
    <p>导入人工审核的 JSON 映射配置。系统将使用当前真实 MHR 中性骨架和最近一次三维关键点估计，生成候选关节姿态；此面板不会驱动人体网格。</p>
    <label className="secondary wide file-action"><FileUp size={14}/> 导入映射配置 JSON
      <input type="file" accept="application/json,.json" onChange={event=>void importProfile(event)} />
    </label>
    {fileName&&<small>已选择：{fileName}</small>}
    <textarea value={profileText} onChange={event=>{setProfileText(event.target.value);setResult(null);}} rows={7} spellCheck={false} placeholder='{"schema":"my-digital-life.mhr-landmark-retarget-profile.v1",...}' aria-label="MHR 关键点映射配置 JSON" />
    <div className="skeleton-audit-foot">
      <span>三维估计：{estimate?.status==="estimated_unverified"?"已取得（未认证）":"不可用"} · MHR 骨架：{neutralMhrSkeleton?.joint_count??"等待连接"} · 参数：{poseParameters.length}/204</span>
      <button className="secondary" onClick={preview} disabled={!profileText.trim()||!estimate||estimate.status!=="estimated_unverified"||!neutralMhrSkeleton||poseParameters.length!==204}>检查并预览候选姿态</button>
    </div>
    {error&&<p className="sensor-status" role="alert">{error}</p>}
    <p className="sensor-status" role="status">{status}</p>
    {result&&<div className="mhr-landmark-result">
      <div className="metrics">
        <div><small>已映射关节</small><strong>{result.mapped_joint_count}</strong></div>
        <div><small>未映射关节</small><strong>{result.unmapped_joint_count}</strong></div>
        <div><small>姿态参数</small><strong>最小 Swing</strong></div>
      </div>
      <p>映射目标：{result.mapped_joints.join("、")}</p>
      <p>坐标标定：未验证 · 骨轴扭转：未估计 · 网格变形：未执行</p>
      <p>候选关节总数：{result.targetCurrent.joints.length} / 127</p>
      {solve&&<><p>204 参数逆解：{solve.converged?"收敛":"未收敛"} · 迭代 {solve.iterations}</p><p>参数残差 RMS：{solve.residual_rms.toFixed(6)} · 最大残差：{solve.residual_max.toFixed(6)}</p><p>参数变化量 L2：{solve.parameter_delta_l2.toFixed(6)} · 可影响通道：{solve.influenced_channel_count}/{solve.target_channel_count}</p><p>参数来源：Runtime 元数据当前值作为基线 · 结果仅为线性估计，尚未通过真实 MHR 变形回读。</p></>}
    </div>}
  </section>;
}
