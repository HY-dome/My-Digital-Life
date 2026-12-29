import type { PoseLandmark } from "./pose-landmark";
const OBSERVED_LANDMARKS: Array<[number, string]> = [
  [0,"nose"],[11,"left_shoulder"],[12,"right_shoulder"],[13,"left_elbow"],[14,"right_elbow"],
  [15,"left_wrist"],[16,"right_wrist"],[23,"left_hip"],[24,"right_hip"],[25,"left_knee"],
  [26,"right_knee"],[27,"left_ankle"],[28,"right_ankle"],
];
export type PoseObservationInput={sourceId:string;frameSequence:number;clockSyncId:string;observedAt:string;sourceClockObservedAt:string;timestampBasis:string;imageWidth:number;imageHeight:number;landmarks:PoseLandmark[]};
export function createPoseObservationPayload(input:PoseObservationInput){
  if(!input.sourceId.trim()||input.sourceId.length>128)throw new Error("相机来源标识无效");
  if(!Number.isSafeInteger(input.frameSequence)||input.frameSequence<1)throw new Error("帧序号必须是正安全整数");
  if(!input.clockSyncId.trim()||input.clockSyncId.length>36)throw new Error("相机时钟同步标识无效");
  if(!Number.isFinite(Date.parse(input.observedAt))||!Number.isFinite(Date.parse(input.sourceClockObservedAt)))throw new Error("观测时间无效");
  if(!["video_frame_capture_time","video_frame_presentation_time_estimate","frame_callback_processing_time_estimate"].includes(input.timestampBasis))throw new Error("视频帧时间来源无效");
  if(!Number.isInteger(input.imageWidth)||!Number.isInteger(input.imageHeight)||input.imageWidth<1||input.imageHeight<1||input.imageWidth>16384||input.imageHeight>16384)throw new Error("图像宽高必须是 1 至 16384 的整数");
  if(!Array.isArray(input.landmarks))throw new Error("人体关键点必须是数组");
  const landmarks=OBSERVED_LANDMARKS.flatMap(([index,key])=>{
    const point=input.landmarks[index];if(!point||!Number.isFinite(point.x)||!Number.isFinite(point.y))return [];
    if(Math.abs(point.x)>4||Math.abs(point.y)>4)throw new Error(`关键点 ${key} 超出归一化坐标边界`);
    const visibility=point.visibility,presence=point.presence;
    if(visibility!==undefined&&(!Number.isFinite(visibility)||visibility<0||visibility>1))throw new Error(`关键点 ${key} 的可见度无效`);
    if(presence!==undefined&&(!Number.isFinite(presence)||presence<0||presence>1))throw new Error(`关键点 ${key} 的存在概率无效`);
    return [{index,key,x:point.x,y:point.y,x_px:point.x*input.imageWidth,y_px:point.y*input.imageHeight,visibility:visibility??null,presence:presence??null}];
  });
  if(landmarks.length<4)throw new Error("有效人体关键点不足，至少需要 4 个点");
  return {schema:"my-digital-life.pose-landmarks-2d.v1",source_id:input.sourceId,frame_sequence:input.frameSequence,clock_sync_id:input.clockSyncId,timestamp_basis:"client_frame_timestamp_aligned_with_server_clock",source_clock_observed_at:input.sourceClockObservedAt,frame_timestamp_basis:input.timestampBasis,image_width:input.imageWidth,image_height:input.imageHeight,landmarks,landmark_count:landmarks.length,capture_slot_ms:Math.floor(Date.parse(input.observedAt)/500)*500,coordinate_space:"normalized_image_xy_and_pixels",depth_semantics:"not_metric_depth"};
}
export function createPoseObservationId(sourceId:string,frameSequence:number){
  if(!sourceId.trim()||sourceId.length>100||!Number.isSafeInteger(frameSequence)||frameSequence<1)throw new Error("无法生成稳定的姿态观测标识");
  return `${sourceId}:${frameSequence}`;
}
