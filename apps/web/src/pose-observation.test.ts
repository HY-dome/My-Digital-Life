import {describe,expect,it} from "vitest";
import {createPoseObservationId,createPoseObservationPayload} from "./pose-observation";
import type {PoseLandmark} from "./pose-landmark";
describe("pose observation payload",()=>{
 const landmarks:PoseLandmark[]=Array.from({length:33},()=>({x:0.5,y:0.5,visibility:0.9}));
 const base={sourceId:"browser-camera-01",frameSequence:4,clockSyncId:"sync-123",observedAt:"2026-12-29T10:00:00.000Z",sourceClockObservedAt:"2026-12-29T09:59:59.950Z",timestampBasis:"video_frame_capture_time",imageWidth:1280,imageHeight:720,landmarks};
 it("creates compact 2D non-metric evidence",()=>{const p=createPoseObservationPayload(base);expect(p.schema).toBe("my-digital-life.pose-landmarks-2d.v1");expect(p.landmark_count).toBe(13);expect(p.capture_slot_ms).toBe(Math.floor(Date.parse(base.observedAt)/500)*500);expect(p.depth_semantics).toBe("not_metric_depth");expect(p.frame_timestamp_basis).toBe("video_frame_capture_time");expect(p.source_clock_observed_at).toBe(base.sourceClockObservedAt);expect(p.landmarks[1]).toMatchObject({index:11,key:"left_shoulder",x_px:640,y_px:360});});
 it("rejects unknown frame timestamp sources",()=>{expect(()=>createPoseObservationPayload({...base,timestampBasis:"guessed"})).toThrow("视频帧时间来源");expect(()=>createPoseObservationPayload({...base,sourceClockObservedAt:"not-a-date"})).toThrow("观测时间");});
 it("rejects malformed or out-of-range values",()=>{expect(()=>createPoseObservationPayload({...base,imageWidth:0})).toThrow("图像宽高");const invalid=[...landmarks];invalid[11]={x:5,y:0.5,visibility:0.9};expect(()=>createPoseObservationPayload({...base,landmarks:invalid})).toThrow("归一化坐标边界");});
 it("creates deterministic idempotency keys",()=>{expect(createPoseObservationId(base.sourceId,4)).toBe("browser-camera-01:4");expect(createPoseObservationId(base.sourceId,4)).toBe(createPoseObservationId(base.sourceId,4));expect(()=>createPoseObservationId("",4)).toThrow("标识");});
});
