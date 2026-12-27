# MHR 模拟姿态逆解与真实推理闭环

## 目标

将人体动力学模拟得到的姿态，经显式骨骼重定向后，转换为 MHR v1.2.2 的 204 个姿态参数；再调用本机 MHR 推理服务，让原生网格真正形变，并将推理返回的 127 关节骨架与目标姿态进行误差测量。

本模块把原先“模拟轨迹只生成通用 Rig 播放帧”的边界推进到“目标 Rig 姿态 → MHR 参数估计 → MHR deform → 返回骨架测量”的可执行桥接路径。

## 数据路径

1. 人体模拟器生成关节姿态。模拟输出仍带有 `sandbox_estimate` 标记，不作为真实人体运动学验证。
2. 调用方必须通过已有 `buildRetargetPose` 和人工审核的 `RigRetargetConfig`，将模拟骨架映射到 MHR 目标 Rig。不能根据关节序号或近似名称猜测解剖对应。
3. 目标静止姿态与当前姿态都必须是同一顺序、同一层级的 127 关节局部 Rig。
4. `solveMhrPoseParametersFromRigPose` 使用 MHR 元数据中资产导出的 204×127×7 线性变换影响关系，估计有明确上下限的姿态参数。
5. `applyMhrSimulationPoseToSurface` 将 45 个身份系数、204 个姿态参数和 72 个表情系数提交给调用方提供的真实 deform 回调。
6. MHR 返回顶点和全局骨架；桥接器将骨架转换回局部坐标，与目标 Rig 计算位置、旋转和缩放误差。
7. `MhrNativeViewport` 支持通过 `simulationPoseRequest` 接收一次目标姿态请求，并在安全状态允许时执行上述流程，更新原生网格、骨架回调和界面状态。

## 逆解方法与安全边界

MHR 资产元数据为每个姿态参数提供对关节局部七通道的线性系数：

- 平移 X/Y/Z；
- 欧拉旋转 X/Y/Z；
- log₂ 统一缩放。

求解器使用带正则项的有界坐标下降最小二乘，目标是减小目标 Rig 通道与资产线性影响预测之间的残差，并尽量保持参数接近传入基线。

- 仅允许修改元数据明确给出上下限的参数；无范围参数固定在基线值，不参与编辑。
- 参数输出始终受资产声明的上下限约束。
- 目标骨架必须有 127 个关节、唯一根节点、无循环且层级一致。
- 仅支持每个关节的统一缩放；非均匀缩放会被拒绝。
- 不会推断或生成 MHR/GLTF 骨骼映射，也不会把关节索引当作解剖学身份。
- `residual_rms` 是平移（米）、欧拉角（弧度）与 log₂ 缩放通道混合后的线性拟合诊断值，默认各通道等权；它不是单一物理单位，也不是实际网格误差。判断真实回读质量应优先查看分开的米制位置误差和角度误差。
- `roundTrip` 指标来自 MHR deform 返回的真实骨架，测量目标与实际局部关节平移 RMS/最大误差、最大旋转角误差和缩放误差；它仍不代表解剖正确或动作生物力学正确。

## 视口调用接口

`MhrNativeViewport` 增加以下属性：

- `simulationPoseRequest`：包含唯一 `requestId`、`targetRest` 和 `targetCurrent`。每次新姿态必须使用新的请求 ID。
- `onSimulationPoseResult`：接收 `applied` 或 `failed`，成功时包含逆解指标与 MHR 骨架回读指标。

示例（调用方需先从 MHR 中性帧取得 127 关节目标静止姿态，并准备经过审核的映射配置）：

```tsx
const simulationRequest = createMhrSimulationPoseRequest({
  requestId: frameRequestId,
  sourceRest: simulationRestRig,
  sourceCurrent: simulationFrame.skeleton,
  targetRest: mhrRestRig,
  sourceToTargetBasis: reviewedBasisQuaternion,
  mappings: reviewedJointMappings
});

<MhrNativeViewport
  simulationPoseRequest={simulationRequest}
  onSimulationPoseResult={(result) => {
    if (result.status === "applied") {
      console.log(result.solve?.residual_rms, result.roundTrip?.position_rms_m);
    }
  }}
/>
```

`createMhrSimulationPoseRequest` 会调用已有 `buildRetargetPose`，并沿用其一对一映射、父子层级和坐标基校验。调用方不能省略审核过的映射，也不能仅凭关节索引构造映射。

## 当前局限与后续验证

- 尚未将项目中的某套人体模拟骨架与本机 MHR 127 关节资产建立完整、人工审核的映射配置；本模块提供桥接能力，不虚构这份映射。
- 欧拉旋转采用 XYZ 分解约定，仍需使用真实 MHR deform 回读对各类姿态逐项校准；大角度与多轴组合可能出现欧拉表示差异。
- 线性影响矩阵只描述骨架局部变换通道；网格形变、姿态修正和其他模型非线性效果仍由真实 MHR 推理决定。
- 单帧推理闭环已具备自动化单元测试，但尚未在本地真实资产环境执行模拟轨迹到 MHR 的端到端视觉验收。
- 当前没有把模拟器的肌肉纤维、肌腱、接触与冲击状态自动映射为 MHR 姿态参数；这条桥接不等于完整人体生物力学。
- 浏览器按钮、关键帧播放与真实视口截图仍需人工复验。

## 自动化测试

`mhr-pose-inverse-solver.test.ts` 覆盖线性参数估计、无范围参数冻结、参数限幅、骨架拓扑校验、非法影响元数据和 MHR 骨架回读误差。

`mhr-simulation-pose-bridge.test.ts` 覆盖推理回调提交、真实骨架回读测量、表面拒绝请求和预先取消请求。


## 本机 MHR 重定向参考数据导出

仓库提供标准库脚本 `tools/export_mhr_retarget_reference.py`，从正在运行的本机 MHR Runtime 读取真实中性姿态，不需要安装额外 Python 包：

```powershell
python tools/export_mhr_retarget_reference.py --base-url http://127.0.0.1:8892 --output-dir C:\Users\<用户名>\mdl\mdl-accept\mhr-simulation-retarget
```

脚本执行以下操作：

1. 读取 `/api/v1/metadata`。
2. 使用 45 个身份零系数、204 个姿态零系数和 72 个表情零系数调用 `/api/v1/deform`。
3. 校验返回骨架确为 127 个关节，检查唯一根节点、父索引、关节名称、四元数和有限变换。
4. 使用与前端 `mhrGlobalSkeletonToLocal` 相同的父级逆旋转/缩放约定，将全局骨架转换为 MHR 自身坐标基下的局部 `RigSkeleton`。
5. 输出原始 `metadata.json`、原始 `neutral-deform.json`、转换后的 `mhr-rest-rig.json` 和带 SHA-256 的 `export-report.json`。

导出文件只写入用户指定目录，不会进入 Git 索引或上传模型资产。生成的 `mhr-rest-rig.json` 仅是 MHR 自身中性骨架，不包含任何模拟器到 MHR 的解剖映射。候选映射仍须结合实际关节名称、层级、坐标基和人工审查另行建立。

导出脚本还会将 metadata 中的 127 关节层级与 neutral deform 返回的 127 关节逐项交叉核对（索引、名称、父索引），并单独输出 `mhr-joint-hierarchy.json`。任何一处不一致都会终止导出，避免把元数据中的关节顺序与真实推理骨架错配。


## GLB 源骨架静止姿态导出

当前仓库的 `apps/web/public/assets/human/human.glb` 是外部放置路径，仓库不自带未经授权的人体模型。因此在本机确实拥有合法取得、带 skin 的 GLB 时，使用：

```powershell
python tools\export_glb_rig_reference.py --input apps\web\public\assets\human\human.glb --output-dir C:\Users\<用户名>\mdl\mdl-accept\mhr-simulation-retarget\source --units meters --up-axis +Y --forward-axis +Z
```

脚本读取 GLB 2.0 JSON chunk 和指定 skin 的 joint 节点，计算节点世界变换，将非骨骼中间节点折叠到最近的 skin joint 层级，并输出符合现有 `RigSkeleton` 字段结构的 `source-rest-rig.json` 与 `source-rig-report.json`。它拒绝多根、循环、重复父节点、剪切、镜像缩放和不可逆变换，不会以近似 TRS 静默丢失数据。

坐标单位、向上轴和朝向轴是调用者根据模型来源文档提供的声明，不是脚本自动测量值；必须核验资产文档后再使用。该工具只导出 GLB skin 静止姿态，不自动生成 MHR 解剖映射，也不代表医学解剖验证。若本机不存在该 GLB，或项目当前没有真实动力学源骨架，则应如实记录缺失，不得以测试夹具代替真实人体骨架。


## 当前产品接线状态审计（2026-12-27）

对当前主界面调用链复查后，必须区分“桥接模块已实现”和“产品主流程已接通”：

- `App.tsx` 当前挂载的是 `MhrNativeViewport`，并传入动作请求、骨架帧同步等属性。
- `App.tsx` 当前没有传入 `simulationPoseRequest`，也没有调用 `createMhrSimulationPoseRequest` 或 `runRevoluteChainTrajectory`。
- `HumanViewport` 虽然实现了 GLB 加载和骨骼适配，但当前主界面没有挂载它。
- `apps/web/public/assets/human/human.glb` 在仓库中只有放置说明，没有随仓库分发真实 GLB 模型。

因此 MHR 模拟姿态桥接目前属于经过单元测试的可调用能力，不是已经贯通主界面的真实人体动作链。下一步必须先从本机实际 GLB skin 或实际动力学源骨架导出 source rest rig，再完成映射审查、坐标基校准和主界面调用接线。不得用测试夹具、MHR 自身骨架或关节名称猜测来伪造源骨架。


## MHR 原生骨架直连路线（2026-12-27 新增）

豆包本机验收已经证明 MHR 服务可导出真实的 127 关节 neutral rig；而当前仓库没有外部 GLB。为避免把 GLB 变成所有模拟工作的前置条件，新增 `mhr-native-simulation-rig.ts`：

- `createMhrNativeSimulationSkeleton`：把 MHR 自身的 127 关节 local RigSkeleton 转换为现有 `SkeletonJointDefinition[]`，保留名称、父级、米制局部位置和 XYZW 局部四元数。
- `createMhrNativeIdentityMappings`：仅为同一 MHR rig 创建完整 127 项同名一对一映射，禁止从不同骨架猜测对应关系。
- `createMhrNativeSimulationPoseRequest`：以 MHR neutral rig 同时作为 source rest 与 target rest，使用单位坐标基，把已经处于 MHR 局部坐标基的模拟帧转换为现有 viewport 请求。

该路线不需要 GLB，也不声称存在跨模型解剖映射；它只解决“同一个 MHR 骨架上的模拟姿态如何进入 MHR 参数逆解与真实 deform”这一接口问题。

**仍未解决、不得误读为已完成：**
1. MHR rig 的真实局部姿态数据仍需从本机导出物或运行时服务加载；仓库不包含模型权重。
2. 动力学执行器轴、关节限位、人体分段质量、质心、惯性张量、肌肉附着和力臂仍须建立独立且可审计的参数配置。MHR 的 127 个 rig 节点不等于 127 个真实旋转自由度。
3. 当前连续轨迹输入仍要求调用方提供每帧肌肉力矩；本适配器不会凭空生成生理驱动力。
4. 主界面尚未调用该适配器，也没有把连续轨迹控制器接入视口；因此它是新增的可测试桥接基础，不是已完成的产品动作链。

接下来优先使用 MHR 原生 rig 完成模拟骨架适配和单帧 round-trip，不等待外部 GLB；同时并行建立经过来源标注的关节/刚体/肌肉参数配置。若未来需要更换人体模型，再单独走 GLB 源骨架与跨模型映射审核流程。

另外，适配器已补充 `mhrGlobalSkeletonToRigSkeleton` 与 `createMhrNativeSimulationSkeletonFromGlobal`：可直接消费 MHR runtime 的全局骨架响应，调用既有 global→local 变换，再转换成模拟器骨架。这样后续主界面可以从 MHR 视口发布的骨架帧构建同坐标系的本地 rig，不必依赖手工复制本机导出 JSON。该转换仍要求真实 MHR skeleton 满足 127 关节契约，并拒绝动力学骨架当前无法表达的非单位缩放。


## MHR 204 姿态参数的旋转坐标审计（2026-12-27 新增）

MHR runtime 的 `runtime_metadata` 从上游资产 `parameter_transform` 提取 204 个姿态参数对 127×7 局部变换通道的线性影响。七通道顺序是平移 XYZ、Euler 旋转 XYZ、log2 uniform scale。上游代码明确指出这些系数是 transform-channel influences，不是关节角。

新增 `mhr-pose-rotation-coordinate-audit.ts`，对全部 204 个参数进行保守分类：

- 单参数→单关节→单 Euler 旋转通道：列为模型局部坐标候选，并保留通道、轴基向量、变换系数和资产范围。
- 同时影响多个关节：标记为耦合参数。
- 同时影响多个变换通道：标记为混合通道。
- 仅平移/比例：不视为旋转坐标。
- 没有关节影响：单独标记。

**所有结果均固定 `dynamics_actuator_ready=false`。** Euler 通道的局部基向量不是经生物力学验证的解剖转轴；参数单位、Euler 组合顺序、姿态依赖轴方向、关节生理限位和力学自由度仍需额外验证。即使参数单独影响一个 MHR 关节，也不能直接把它投入现有固定世界轴旋转关节动力学。

新增测试覆盖单通道候选、多关节耦合、平移/比例、混合通道、无有限资产范围和非法参数元数据。此审计为后续筛选模型坐标与建立人工审核清单提供数据基础，不宣称已完成真实人体执行器辨识。


MHR 原生视口的姿态参数面板现已显示当前参数的旋转坐标审计分类。用户可以直接看到它属于单关节单 Euler 通道候选、多关节耦合、混合通道、平移/比例或无直接骨架影响；界面明确提示这些模型坐标不可直接作为生物力学执行器。该展示不改变推理参数、不自动创建动力学执行器，也不改变原有姿态控制流程。
