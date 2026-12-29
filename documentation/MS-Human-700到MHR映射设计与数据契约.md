# MS-Human-700 到 MHR 映射设计与数据契约

更新日期：2026-12-28

## 当前状态

本文件定义从 MuJoCo MS-Human-700 肌肉骨骼模型到 MHR 127 关节视觉骨架的映射边界和数据契约。**目前尚未建立任何经过审核的真实映射记录。** 本文件中的结构清单和映射方案不是已经完成的解剖对应表。

固定源模型：
- 上游：https://github.com/LNSGroup/ms-human-700
- 提交：`2d686957aefd5739cf4d2859a6acfd94c8f84400`
- 主文件：`MS-Human-700.xml`
- MuJoCo：`3.16.0`
- 最近 CI 运行： [Run 52154273223](https://github.com/HY-dome/My-Digital-Life/actions/runs/52154273223)，`mujoco-model-validation` 作业通过。

## 已验证的源模型结构

主模型官方运行时编译结果：

| 指标 | 实际值 |
|---|---:|
| 编译 body（含 world） | 81 |
| 物理 body（不含 world） | 80 |
| joint / qpos / dof | 85 / 85 / 85 |
| muscle actuator / activation | 700 / 700 |
| tendon | 700 |
| equality constraint | 42 |
| mesh | 189 |

85 个关节坐标全部是 hinge 或 slide 类型。主模型没有通过一个 freejoint 表示的单一根节点；骨盆通过多个 slide/hinge 坐标组合控制。身体部件层级与关节坐标层级是两种不同概念，不能将 85 个坐标当成 85 根骨骼。

### 85 个关节坐标分组

以下是上游源文件中的原始标识符，保留大小写和拼写，不代表已经对应到 MHR：

| 区域 | 数量 | 源关节标识符 |
|---|---:|---|
| 骨盆 | 6 | `pelvis_tz`, `pelvis_ty`, `pelvis_tx`, `pelvis_tilt`, `pelvis_list`, `pelvis_rotation` |
| 右下肢 | 15 | `hip_flexion_r`, `hip_adduction_r`, `hip_rotation_r`, `knee_angle_r_translation3`, `knee_angle_r_translation2`, `knee_angle_r_translation1`, `knee_angle_r`, `knee_angle_r_rotation2`, `knee_angle_r_rotation3`, `ankle_angle_r`, `subtalar_angle_r`, `mtp_angle_r`, `knee_angle_r_beta_translation2`, `knee_angle_r_beta_translation1`, `knee_angle_r_beta_rotation1` |
| 左下肢 | 15 | `hip_flexion_l`, `hip_adduction_l`, `hip_rotation_l`, `knee_angle_l_translation3`, `knee_angle_l_translation2`, `knee_angle_l_translation1`, `knee_angle_l`, `knee_angle_l_rotation2`, `knee_angle_l_rotation3`, `ankle_angle_l`, `subtalar_angle_l`, `mtp_angle_l`, `knee_angle_l_beta_translation2`, `knee_angle_l_beta_translation1`, `knee_angle_l_beta_rotation1` |
| 躯干与颈部 | 9 | `L5_S1_FE`, `L5_S1_LB`, `L5_S1_AR`, `T12_L1_FE`, `T12_L1_LB`, `T12_L1_AR`, `T1_head_neck_FE`, `T1_head_neck_LB`, `T1_head_neck_AR` |
| 右上肢 | 20 | `sternoclavicular_r2_r`, `sternoclavicular_r3_r`, `unrotscap_r3_r`, `unrotscap_r2_r`, `acromioclavicular_r2_r`, `acromioclavicular_r3_r`, `acromioclavicular_r1_r`, `unrothum_r1_r`, `unrothum_r3_r`, `unrothum_r2_r`, `elv_angle_r`, `shoulder_elv_r`, `shoulder1_r2_r`, `shoulder_rot_r`, `elbow_flexion_r`, `pro_sup_r`, `deviation_r`, `flexion_r`, `wrist_hand_r1_r`, `wrist_hand_r3_r` |
| 左上肢 | 20 | `sternoclavicular_r2_l`, `sternoclavicular_r3_l`, `unrotscap_r3_l`, `unrotscap_r2_l`, `acromioclavicular_r2_l`, `acromioclavicular_r3_l`, `acromioclavicular_r1_l`, `unrothum_r1_l`, `unrothum_r3_l`, `unrothum_r2_l`, `elv_angle_l`, `shoulder_elv_l`, `shoulder1_r2_l`, `shoulder_rot_l`, `elbow_flexion_l`, `pro_sup_l`, `deviation_l`, `flexion_l`, `wrist_hand_r1_l`, `wrist_hand_r3_l` |
| **合计** | **85** | — |

### 多坐标驱动同一 body 的实际例子

- `pelvis` body 关联 6 个坐标（骨盆 3 个平移 + 3 个旋转）。
- `femur_r` body 关联 3 个髋关节坐标。
- `tibia_r` body 关联 6 个膝关节坐标（含平移与旋转分量）。
- `patella_r` body 关联 3 个髌骨相关坐标。

因此，**不能将每个 MuJoCo joint 坐标分别当成一根 MHR 骨骼，也不能把它们按索引一对一映射。** MuJoCo 已经将这些坐标组合成最终刚体姿态；映射到视觉骨架时，优先以 body 层级和 body pose 为基础，再按需要处理特殊关节语义。

## 已实现的源数据导出契约

`tools/export_mujoco_trajectory.py` 当前导出：

### 模型级布局

- `joint_layout`：源关节名称、类型、关联 body、局部轴向、关节锚点、限位、qpos 地址/宽度、dof 地址/宽度。
- `body_layout`：body 名称、父 body 名称/索引，以及关联的 joint 名称和索引。
- `actuator_layout`：700 个肌肉执行器的名称与索引。

### 每个时间帧

- `time_seconds`、`qpos`、`qvel`、`act`、`ctrl`、`qacc`；
- `body_world_poses`：MuJoCo 世界坐标位置与四元数；
- `body_local_poses`：相对父 body 的当前局部位置与四元数；
- `contacts`：接触几何体名称、距离和接触位置。

MuJoCo 四元数使用 `wxyz` 顺序；项目浏览器 Rig 的四元数使用 `xyzw` 顺序。未来转换必须显式重排，不能直接复制数组。MuJoCo 的世界坐标轴和 MHR glTF 的坐标轴也必须通过经过验证的旋转基变换统一，不能假设相同。

`body_local_poses` 是当前模拟状态相对父 body 的局部变换；第 0 帧取自模型第一个 keyframe。它是源模型的参考姿态，不应未经检查就称为人体解剖中立姿态。

CI 当前使用零控制完成 10 步、采样 6 帧。它证明数据采集/序列化链路工作，不证明产生了肌肉驱动步态；本次接触列表为空。

## 建议的 body-pose 映射记录

后续新增独立的 `MhrBodyPoseMapping` 契约，不复用“一条源 revolute 坐标对应一根目标骨骼”的旧假设。每条映射至少包含：

| 字段 | 要求 |
|---|---|
| `sourceBodyName` | 精确的 MuJoCo body 名称 |
| `sourceParentBodyName` | 精确的源父 body 名称 |
| `sourceJointNames` | 该 body 关联的所有源关节坐标 |
| `targetMhrJointName` | 经审核的 MHR 目标关节名称 |
| `targetParentMhrJointName` | 目标骨架父关节名称 |
| `sourceRestLocalPose` | 从指定源 keyframe 提取的源局部参考姿态 |
| `targetRestLocalPose` | 从真实 MHR Rig 提取的目标静息姿态 |
| `sourceToTargetBasis` | 源局部坐标到目标局部坐标的单位四元数 |
| `evidence` | 来源、版本、文件/字段定位、方法、审核人和日期 |
| `mappingStatus` | candidate / pending_review / verified / unmapped |

### 映射校验门槛

1. 源 body 名称、父级及 joint 列表必须与固定版本模型布局一致。
2. 目标名称必须存在于真实 MHR 127 关节 Rig；目标父级必须一致或提供显式重定向规则。
3. 源/目标静息姿态、单位、轴向和四元数顺序必须明确。
4. 坐标基四元数必须有限且归一化；映射结果不得产生非有限姿态。
5. 未映射的源 body 和 MHR 目标关节必须显式记录，不得静默丢弃或自动补猜。
6. 一条 body mapping 必须消费该 body 关联的完整当前刚体姿态；多个 DOF 的合成由 MuJoCo 运行时求解，不应再将每个 DOF 独立重复叠加。
7. 通过合成测试后，仍需使用真实 MHR Rig 做 rest-pose round-trip、静态姿态、单关节扰动和组合动作数值验证。

## 当前明确禁止的做法

- 不按 85 个源关节与 127 个 MHR 关节的数组索引映射。
- 不以名称相似作为解剖等价的充分证据。
- 不将一个 body 上的多个 hinge/slide 坐标分别叠加成多个 MHR 骨骼。
- 不把 700 个肌肉 actuator 直接解释成 700 个骨骼关节。
- 不把零控制轨迹称为自然动作、步态或肌肉控制成功。
- 不在没有真实 MHR 127 关节静息 Rig 的情况下生成 verified 映射。

## 下一步工程任务

1. 从导出轨迹第 0 帧生成 80-body 源骨架参考，并对父子局部变换做往返验证。
2. 从真实 MHR 视口读取 127 关节名称、父索引和静息姿态。
3. 新增 `MhrBodyPoseMapping` 类型、审计器和测试；先生成空白映射模板，不自动猜测。
4. 实现基于 body rest/current pose 的显式 retarget adapter，验证坐标基、父级和误差。
5. 只有逐项映射通过审核后，才将 MuJoCo 时间帧转换成 MHR 原生时间戳轨迹并交给现有单请求回放控制器。

**结论：** 当前已具备固定版本 MS-Human-700 的真实运行时结构、关节/肌肉布局和时间帧数据导出；MHR 端的真实 127 关节数据与经审核的 body-pose 映射仍是下一阶段关键工作。


## 已实现：body-pose 映射审核器

新增 `apps/web/src/mhr-body-pose-mapping-audit.ts` 与对应测试。审核器接收源 body 层级、MHR 127 关节静息 Rig、显式映射记录及明确未映射 body 清单，检查：

- 源 body 名称唯一、父级存在、层级无环；
- 每个源 body 的 joint 名称不重复，允许一个 body 关联多个 DOF；
- 源参考局部姿态与 MHR 目标静息姿态为有限值，四元数归一化；
- 目标 Rig 恰好 127 关节，名称、父索引和层级合法；
- 每条映射的源/目标名称及父级声明与实际层级一致；
- source-to-target basis 四元数归一化，平移比例和开关显式声明；
- 来源、版本、定位、方法、审核人/时间及独立验证状态完整；
- 每个非 world 源 body 必须映射，或在未映射清单中给出明确原因。

审核器只验证清单结构和证据门槛，不执行姿态重定向、不推断解剖对应，也不生成真实映射。测试使用合成骨架，不代表任何 MS-Human-700 与 MHR 关节已被审核通过。


## 新增：MuJoCo 轨迹帧到 RigSkeleton 的格式适配器

新增 `apps/web/src/mujoco-trajectory-rig-adapter.ts` 及测试。该适配器读取 `export_mujoco_trajectory.py` 输出的 `body_local_poses`：

- 保留 body 数组顺序、名称、父索引及父名称；
- 将 MuJoCo 四元数 `wxyz` 明确转换为浏览器 Rig 的 `xyzw`；
- 将局部位置按米保留，scale 设为单位缩放；
- 检查单根、父子引用、层级无环、姿态有限值、四元数归一化；
- 多帧转换时检查 frame_index 和 time_seconds 严格递增，并验证全帧 body 拓扑一致；
- 以轨迹首帧作为 sourceRest，保留每帧时间戳（毫秒）。

**边界：** 这是格式和拓扑适配，不是 MuJoCo → MHR 的解剖重定向。没有做坐标轴基变换、静息姿态校准或真实 MHR 映射。MuJoCo 世界/局部坐标与 MHR glTF 坐标仍需独立验证；首帧也只是源模型 keyframe 参考姿态，不应自动视为人体解剖中立姿态。


## 新增：显式 MuJoCo body-pose → MHR Rig 重定向执行器

新增 `apps/web/src/mujoco-mhr-body-pose-retargeter.ts` 及合成测试。执行器接收源参考 Rig、源当前 Rig、真实目标 MHR 127 关节 Rig 和 body-pose 审核结果。仅当审核状态为 `ready`、每条映射来源已验证且独立验证状态通过、无审核问题时才允许执行。

每条映射独立使用其 `sourceToTargetBasis`：
- 计算源局部姿态相对参考姿态的旋转增量；
- 通过该映射的坐标基四元数共轭转换旋转增量；
- 将增量应用到目标 MHR 静息局部旋转；
- 仅在 `allowTranslation=true` 时转换源局部平移差，并按 `translationScale` 应用；
- 未映射的目标 MHR 关节保持目标静息姿态。

执行器额外检查源参考/当前骨架拓扑一致、目标恰好 127 关节、映射一对一以及映射父子关系闭合。源模型 world body 不必映射成 MHR 骨骼，但源 world 的直接子 body 必须映射到 MHR 根节点的直接子关节；更深层级必须保持已映射父子关系。

**重要限制：** 本次测试使用合成骨架和合成映射，证明算法接口和拒绝条件工作，不证明任何真实 MS-Human-700 body 与 MHR joint 已经解剖对应。每条映射的 basis、平移策略、静息姿态与独立验证记录仍需用真实资产逐项建立。该函数目前未接入主界面或实时 MHR runtime。


## 新增：MuJoCo → MHR 时间戳轨迹桥接

新增 `apps/web/src/mujoco-mhr-trajectory-adapter.ts` 与测试。它将完整 MuJoCo 导出帧序列先转换成源 body Rig，再逐帧调用显式 body-pose 重定向器，输出与 MHR 目标静息 Rig 完全同拓扑的 127 关节 `TimestampedRigFrame[]`。输出时间戳沿用 MuJoCo 秒值并转换为毫秒，可交给既有 MHR 原生轨迹控制器。

转换要求映射审核状态为 `ready`，目标 Rig 为 127 关节，源轨迹帧序号/时间戳严格递增且 body 拓扑一致。源参考姿态取轨迹第一帧；映射审核与独立数值验证必须针对同一个固定模型 keyframe、同一源模型版本和所提供的 MHR 静息 Rig。不能把不同 keyframe 或不同资产版本的映射审核结果混用。

## 坐标基语义细分

映射记录现在区分两个独立的四元数：
- `sourceJointToTargetJointBasis`：源 body 自身局部旋转增量到目标 MHR joint 自身局部旋转增量的坐标基，用于旋转增量的四元数共轭变换。
- `sourceParentToTargetParentBasis`：源 body 父级局部坐标到目标 joint 父级局部坐标的坐标基，用于局部位置差的旋转变换。

这两个坐标基对应不同的坐标系，不能未经证明复用一个四元数。审核器分别检查二者有限且归一化；重定向执行器分别用于旋转与平移。平移仍须显式允许并使用审核过的比例系数。


## 2026-12-28 契约勘误与人工映射模板生成器

### 契约勘误（以当前 TypeScript 类型为准）

前文“建议的 body-pose 映射记录”表格属于早期设计草案，其中的 `sourceJointNames`、`sourceRestLocalPose`、`targetRestLocalPose`、单一 `sourceToTargetBasis` 等字段不是当前 `MhrBodyPoseMapping` 的实际字段。当前实际实现字段为：

- `sourceBodyName` / `sourceParentBodyName`
- `targetMhrJointName` / `targetParentMhrJointName`
- `sourceParentToTargetParentBasis`：源父级局部坐标 → 目标父级局部坐标，用于局部平移差。
- `sourceJointToTargetJointBasis`：源 body 自身局部旋转增量 → 目标 MHR joint 自身局部旋转增量，用于旋转增量。
- `translationScale` / `allowTranslation`
- `evidence` / `validationStatus` / `validationNotes`。

源 body 所关联的关节坐标列表及源参考局部姿态属于源 body 清单数据，不是每条映射重复存储的字段。当前重定向执行器的实际旋转计算以源参考/当前 Rig 的局部四元数差为输入；平移则按单独的父级坐标基处理。未来仍需用真实模型与 MHR 资产验证这些局部坐标系假设。

### 新增人工映射模板生成器

新增：
- `apps/web/src/mhr-body-pose-mapping-template.ts`
- `apps/web/src/mhr-body-pose-mapping-template.test.ts`

`createMhrBodyPoseMappingTemplate(...)` 接收固定版本源模型身份、完整源 body 清单和真实 MHR 127 关节静息 Rig，生成包含：
- 源模型名称、版本、主文件、上游提交及可选 SHA-256；
- 源 body 名称、父级、关联 joint 名称、源参考局部位置/旋转；
- 127 个 MHR 目标关节的名称、索引、父级；
- 空的 `mappings` 列表；
- 每个源 body 的待人工审核状态与未映射原因；
- 禁止自动猜测和审核门槛。

该生成器故意不生成任何 source-body → MHR-joint 对应关系。合成测试只验证模板结构和拒绝条件；实际模板必须使用真实导出的 MS-Human-700 body layout 与本机 MHR runtime 导出的 neutral rig 才能成为可用审核材料。


## 2026-12-28 真实 MuJoCo world 根节点契约修正

检查实际导出器与浏览器适配器时发现，MuJoCo 的 world body 在模型内部 parent id 为 0；早期导出代码把该内部值原样输出，而 RigSkeleton 适配器要求唯一根节点使用 `parent_index=-1`。此前合成夹具使用 `-1`，因此未覆盖真实导出器的根节点序列化语义。

现已修正 `tools/export_mujoco_trajectory.py`：
- body index 0 统一命名为 `world`；
- `body_layout[0].parent_index=-1`，`parent_name=null`；
- 每帧 `body_local_poses[0]` 同样使用 `parent_index=-1`、`parent_name=null`；
- world 局部姿态仍为单位位置和单位四元数；
- 非根 body 保留实际父 body 索引与名称。

浏览器 `MujocoExportedBodyLocalPose.parent_name` 现允许根节点为 null，并严格验证根/非根父级语义。Python 导出测试、TypeScript 格式适配测试及 MuJoCo→MHR 桥接测试均增加根节点契约断言。

此修正消除了一个真实导出/消费契约不匹配，但 CI 尚未完成，且尚未在本机真实 MS-Human-700 导出文件上进行端到端验收。


## 新增：从真实 MuJoCo 导出结果直接生成审核模板

新增 `apps/web/src/mujoco-mhr-mapping-template-adapter.ts`。它接收：
- `export_mujoco_trajectory.py` 输出的模型级 `body_layout`；
- 导出的时间戳轨迹帧（至少一帧）；
- 固定源模型身份（名称、版本、模型文件、上游 commit，可选 SHA-256）；
- 真实 MHR 127 关节静息 Rig。

适配器先用现有 MuJoCo trajectory adapter 验证所有帧时间戳、body 数量、父子层级及拓扑，再逐项核对模型级 `body_layout` 与首帧，提取每个 body 的 joint_names 和首帧局部参考姿态，最后调用人工映射模板生成器。输出仍然是空映射清单，不会创建任何解剖对应。

这使后续可以直接用真实导出文件和本机 MHR neutral rig 生成审核材料，而不需要人工重新抄写 80 个 body 的名称、父级和关节列表。该函数的合成测试通过只验证接口行为；实际模型文件导出和真实 MHR runtime 数据尚未在本轮执行。


## 新增：真实导出物审核工作表生成器（2026-12-28）

新增命令行工具：
- `tools/build_mhr_mapping_review_bundle.py`
- `tools/tests/test_build_mhr_mapping_review_bundle.py`

该工具把两份真实本地导出物合并为一份待人工审核 JSON：
1. MuJoCo `export_mujoco_trajectory.py` 导出的轨迹 JSON；
2. MHR Runtime `export_mhr_retarget_reference.py` 导出的 `mhr-rest-rig.json` 和同次 `export-report.json`。

工具检查 MuJoCo schema、body_layout、首帧 body-local pose、父级索引/名称、四元数顺序和归一化；检查 MHR 127 关节 Rig，并用 export-report 中登记的 SHA-256 校验 MHR Rig 文件未被替换。生成结果保留源模型固定 commit、MuJoCo 版本、初始化 keyframe、首帧时间、MHR 导出时间和两侧输入文件 SHA-256。命令行要求提供原始 MJCF 主文件并计算其 SHA-256；工作表中的源模型身份字段统一使用 `model_file`，与浏览器模板/审核文档的数据契约一致。源四元数从 MuJoCo WXYZ 转为 RigSkeleton XYZW。

**生成结果的 mappings 始终为空。** 工具不会根据名称、顺序或位置自动建立解剖映射。首帧只作为源模型 keyframe/model-default 参考姿态，不能自动称为人体解剖中立姿态。

### Windows 本地执行

在项目根目录、MuJoCo 环境已安装且 MHR Runtime 正在本机运行的前提下：

```powershell
python tools/export_mujoco_trajectory.py "path\to\MS-Human-700.xml" --steps 10 --frame-stride 2 --output "artifacts\ms-human-700-trajectory.json"
python tools/export_mhr_retarget_reference.py --base-url http://127.0.0.1:8892 --output-dir "artifacts\mhr-reference"
python tools/build_mhr_mapping_review_bundle.py --trajectory "artifacts\ms-human-700-trajectory.json" --mhr-rig "artifacts\mhr-reference\mhr-rest-rig.json" --mhr-report "artifacts\mhr-reference\export-report.json" --source-commit 2d686957aefd5739cf4d2859a6acfd94c8f84400 --source-model-file "path\to\MS-Human-700.xml" --output "artifacts\MS-Human-700到MHR人工审核工作表.json"
```

导出步数/帧采样仅用于取得初始结构和姿态参考；零控制轨迹不代表自然动作或步态。若 MHR Runtime 未运行，第二条命令会失败，不能用 CI mock runtime 结果替代本机真实权重导出。

### 验收输出

工作表必须包含实际源 body 数量、127 个目标关节、空映射列表、源模型 commit 与 SHA-256、MHR Rig SHA-256、首帧初始化方式和输入文件哈希。生成后仍须逐项人工审核每个源 body；没有映射审核证据和独立姿态验证前，不能把任何映射标记为 ready。


## 2026-12-28 审核工作表输入契约强化

在首次 CI 运行中补充了此前模板生成工具未覆盖的真实数据边界，当前工具进一步校验：

- MuJoCo `joint_layout` 必须存在；每个 joint 的索引、名称、所属 body index/name 均有效；
- body 的 `joint_indices` 与 joint_layout 反向索引完全一致，`joint_names` 与对应 joint 名称顺序完全一致；
- 不仅首帧，**每一帧**都必须具有完整 body-local pose；frame_index 连续，时间戳有限且严格递增；
- 所有帧中的 body 名称、父索引和父名称必须与模型级 body_layout 一致；
- MHR export-report 必须声明 127 joints，Rig 文件 SHA-256 必须与同次导出报告一致；
- MHR 每个关节的局部 position、quaternion、scale 均须有限，四元数归一化，scale 三轴均大于零；
- 输出目标 Rig 保留 `parentIndex`、`position`、`quaternion` 和 `scale`，避免丢失 RigSkeleton 所需的缩放语义；父级索引允许不按数组拓扑顺序排列，但必须无环。

这次强化修复了两个容易被合成首帧测试遗漏的问题：轨迹后续帧拓扑漂移，以及目标 Rig 缩放数据丢失。新增测试覆盖时间戳不递增、joint/body 反向索引不一致、MHR scale 非法等情况。

CI Run `52240527413` 对应代码提交 `f3d6966ef292e670f41519934c5b3742014bc379`，8/8 作业全部成功；人体工具审计运行 150 项测试。CI 仍使用合成审核工作表夹具验证工具逻辑；尚未代表本机真实 MHR 权重与真实 MS-Human-700 导出文件完成联机生成。


## Windows 一键生成审核工作表

`tools/生成MHR映射审核材料.ps1` 将固定版本源模型获取、MuJoCo 轨迹导出、MHR 真实静息 Rig 导出和审核工作表生成封装为一次本机操作。

前置条件：
- 已安装项目固定版本 MuJoCo Python 依赖；
- 本机 MHR Runtime 已启动，并加载真实 MHR v1.2.2 权重；
- 已安装 Git，且本机可访问 GitHub。

在项目根目录运行即可自动获取固定版本源模型：

```powershell
.\tools\生成MHR映射审核材料.ps1
```

默认会从官方仓库 `https://github.com/LNSGroup/MS-Human-700` 获取固定提交 `2d686957aefd5739cf4d2859a6acfd94c8f84400`，检出到 Git 忽略目录 `runtime-assets\ms-human-700-2d686957aefd`。如果该目录已存在，脚本会先检查工作区；存在未提交或未跟踪文件时停止，不覆盖用户数据。也可以继续使用已有模型文件：

```powershell
.\tools\生成MHR映射审核材料.ps1 -SourceModelFile "D:\模型目录\MS-Human-700.xml"
```

可选参数包括 `-OutputDirectory`、`-MhrBaseUrl`、`-PythonExecutable`、`-Steps`、`-FrameStride`、`-SourceCommit`。默认输出目录位于仓库外的 `../My-Digital-Life-本地全面验收交付/MS-Human-700映射审核`，避免把本地导出物误提交到 Git。若源模型目录包含上游 `LICENSE`，脚本会将原文复制到审核材料目录；不会改写许可文本。

脚本会严格检查 MHR 健康状态、`ready=true`、127 关节及有效网格规模，再依次导出 MuJoCo 轨迹、MHR neutral deform / 127 关节静息 Rig 和人工审核工作表；最后验证映射列表仍为空、目标 Rig 为 127 关节且源 MJCF SHA-256 已登记。

该脚本不会安装依赖、下载 MHR 权重或猜测解剖映射。若 MuJoCo、Git 或真实 MHR Runtime 未准备好，会明确失败并提示原因。PowerShell 语法由 Windows CI 自动检查；真实端到端导出仍必须在拥有本机 MHR 权重的环境执行。



## 2026-12-30 审核材料生成流程自动化

将 `SourceModelFile` 改为可选参数；未提供时自动检出固定上游 commit，降低手动寻找源模型文件的步骤。为保护本机数据，脚本遇到既有克隆目录中的未提交或未跟踪内容会中止，不自动清理或覆盖。默认导出目录移至仓库外，并尽可能保留上游 LICENSE 原文副本。新增可配置 `PythonExecutable`，便于明确指定已安装 MuJoCo 的 Python 环境。

本次自动化只生成空映射审核工作表，不会将 80 个源 body 自动匹配到 MHR 127 个关节。解剖映射仍须逐项依据真实来源、坐标系校准和独立姿态验证建立。


## 2026-12-28 MHR 连续轨迹播放输入校验补强

`MhrNativeSimulationTrajectoryController` 在构造时先完整审计目标静息 Rig 与每一帧：127 关节、唯一名称、父索引范围、唯一根节点、无循环、有限位置、归一化四元数和正缩放；再逐项核对每帧拓扑与目标 Rig 一致。该校验将错误提前到播放会话创建前，避免不完整或非有限姿态进入 MHR viewport 请求队列。

新增单元测试覆盖非法位置、零四元数、非正缩放和错误根层级。此控制器仍只负责时间戳播放与单请求在途调度，不提供动力学积分或生理动作生成。


## 2026-12-28 可编辑人工映射审核文档与父级闭合校验

新增 `apps/web/src/mhr-body-pose-mapping-review-document.ts`，支持从映射模板创建可编辑 JSON 审核文档，并重新解析用户填写的 JSON。文档包括固定源模型身份、源 body 清单、MHR 127 关节完整局部 position/quaternion/scale、映射列表、明确未映射清单和可选 provenance。

审核边界：
- 目标 Rig 的父级名称必须与 parent_index 一致，所有静息位置/旋转/缩放必须有效，缩放必须为正。
- 源 body 层级、名称、参考姿态四元数必须有效。
- 每条映射的旋转基与平移基必须分别是归一化四元数。
- 映射父级必须闭合：源父 body 对应目标父 MHR joint；直接挂在 world 下的源 body 必须对应 MHR 根节点下的目标关节。
- 证据字段完整且标记 verified、独立验证状态 passed 才计入 verifiedMappingCount。
- 不完整文档可导入并返回 incomplete；父级/结构冲突拒绝导入；没有自动生成解剖映射。

本轮修正了模板此前只保存 MHR 关节名称/父级、没有保留局部静息姿态的问题。当前合成测试验证文档结构和校验规则，不证明真实映射通过。


## 2026-12-28 Python 与浏览器审核 JSON 交接契约统一

检查发现 Python 审核工作表生成器与浏览器审核文档解析器存在三处字段不一致：源模型文件字段一端使用 `modelFile`、另一端使用 `model_file`；源参考姿态一端输出对象、另一端要求固定类型标识；Python 输出缺少 `explicitly_unmapped_bodies` 空数组。

现已统一：
- `source_model.model_file`：固定源模型文件字段；
- `source_reference_pose`：固定为 `first_exported_keyframe_requires_review`；
- `source_reference_pose_details`：保留初始化方法、keyframe index、首帧索引和时间戳等详细信息；
- `explicitly_unmapped_bodies`：初始为空数组，供人工逐项登记未映射原因；
- 浏览器审核文档解析器保留可选的 `source_reference_pose_details`。

新增 Python 测试断言，检查生成文件中的上述字段可供浏览器审核文档导入。该修复使真实本地导出物的 JSON 字段契约一致；尚未在本机真实 MHR Runtime 与真实 MS-Human-700 文件上完成端到端导出/导入。
