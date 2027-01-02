# MHR 推理服务

该隔离服务以 CPU 优先方式，将 Meta 官方 MHR 模型适配为 Web 应用使用的 `/api/v1/deform` 契约。2026-12-27 的 Windows 11 真实资产验收发现，当前固定版本的实际导入路径还需要 `pymomentum-core`；仓库依赖已固定该运行依赖，不能再依据早期上游说明假定所有运行环境均不需要 PyMomentum。

## 唯一运行入口

本目录根部的 `app.py` 是唯一运行实现，Docker 镜像以 `app:app` 启动。此前的 `app/main.py` 和 `app/schemas.py` 副本已移除，因为它们形成了第二条不一致的 API 路径，且镜像和 CI 契约检查并未使用。保留的 `mhr_runtime/skeleton.py` 是单独测试的序列化工具，不是 ASGI 入口。Docker、CI、本地命令和后续服务修改必须统一遵循根目录 `app.py` 与 `schemas.py` 契约。

## 准备模型资产

LOD 1 资产采用转换后的 PyTorch 格式，但不能据此推断本项目运行适配器无需 PyMomentum：2026-12-27 的 Windows 11 实测中，当前固定版本的导入/推理路径需要 `pymomentum-core==0.1.117.post0` 原生组件。因此本项目的本地安装与容器依赖均固定安装 `mhr==1.2.2` 和 `pymomentum-core==0.1.117.post0`，并在启动前验证两者可导入。使用 Python 3.12 环境，将 LOD 1 下载到主机挂载目录：

```bash
python -m venv .venv-mhr
python -m pip install "mhr==1.2.2" "pymomentum-core==0.1.117.post0"
mhr-download-assets --lod 1 --release v1.2.2 --dest runtime-assets/mhr
```

真实模型验收环境为 Python 3.12.10，并实际安装 `pymomentum-core==0.1.117.post0`。PyMomentum 含原生二进制组件；Windows 安全策略可能阻止未签名或不受信任的 DLL。不要把关闭系统安全功能作为通用安装步骤；应先核验包来源、哈希和发布者签名，并遵循设备安全策略。Linux 容器的对应 wheel 与原生库加载仍须由 CI/目标镜像验证。

该命令将资产版本固定为 `v1.2.2`，与 `mhr==1.2.2` Python 包及上游不可变提交 `137525d1f27011afe65e475b9b3071518d43f954` 相匹配。下载器将文件解压到 `runtime-assets/mhr/assets/`，运行服务加载前会强制检查 `rig.npz`、`lod1.npz` 和上游资产包附带的 `LICENSE.txt` 三个文件；缺少任何一个文件都会拒绝启动。保留许可文件仅用于确保来源与条款可审查，不代表系统自动认可其再分发权限。对于转换后的 LOD 资产，上游下载器会在解压前使用该版本清单中的 SHA-256 值校验下载包。

不要省略 `--release v1.2.2`：否则下载器默认使用 `latest`，可能导致较新的资产与固定版本运行包不匹配。

下载完成后，在仓库根目录运行预检：

```bash
python tools/verify_mhr_runtime_assets.py \
  --assets runtime-assets/mhr/assets \
  --json-out runtime-assets/mhr-preflight.json
```

预检会先检查 `rig.npz`、`lod1.npz` 与 `LICENSE.txt` 均存在且非空，再通过相同运行适配器加载固定版本 MHR 包，执行中性姿态推理，检查 127 个关节输出和顶点数量，并记录三个文件的 SHA-256 哈希。它不会下载文件，也不会将模型资产复制进 Git。必须保留并人工审查 `LICENSE.txt` 原文；预检成功仅表示运行时冒烟测试通过，不代表视觉/解剖质量或法律许可审核通过。

不要提交下载的权重。保留发行清单、上游许可原文和资产哈希。许可核验补充：MHR 维护者在上游 Issue #62（https://github.com/facebookresearch/MHR/issues/62）于 2026-06-10 明确回复，模型资产也按 Apache 2.0 发布，并已将 LICENSE 文件加入 assets.zip。当前固定使用 v1.2.2 下载器和对应发行资产；仍须保存实际下载到的 LICENSE.txt，并在任何再分发时附带 Apache-2.0 许可证、保留适用的版权/归属声明，并标明修改过的文件。此上游说明是资产许可依据，不替代对具体下载包、第三方内容及本项目分发方式的逐项审查。

## 固定发行资产与校验值（MHR v1.2.2）

已核对 Meta 官方 GitHub Release API 中的 `v1.2.2` 发行记录。发行标签指向不可变源码提交 `137525d1f27011afe65e475b9b3071518d43f954`，发布时间为 2026-11-26。LOD 1 的转换资产不是单独一个完整 `assets.zip`：固定下载命令会读取 `mhr-assets-v1.json`，再下载公共资产包和 LOD 1 资产包，并按发行清单中的 SHA-256 校验每个 ZIP。

| 官方发行文件 | 大小（字节） | GitHub Release SHA-256 |
|---|---:|---|
| `mhr-assets-v1.json` | 2,943 | `b937a5e5b5b0ba3775fd82b844b06fe317bdd9e8238a29b6cab05bd35cdfa22a` |
| `mhr-assets-v1-common.zip` | 241,332 | `e8fa874ccdaa12a87ee830d5aac84581c68bde6dceb919836d75c39671c05724` |
| `mhr-assets-v1-lod1.zip` | 24,270,756 | `2ce8cb91de90873ec80813a0c587344738496819ba3f09fefbc5393c40dc6e2e` |

官方发行页：[MHR v1.2.2](https://github.com/facebookresearch/MHR/releases/tag/v1.2.2)。上述为上游发行制品的校验值，不是本地已下载文件的校验结果。下载器 `mhr-download-assets --lod 1 --release v1.2.2` 会校验发行清单与两个 ZIP；随后本项目预检会记录解压后的 `rig.npz`、`lod1.npz`、`LICENSE.txt` 文件哈希。

上游维护者在 [Issue #62 的 2026-06-10 回复](https://github.com/facebookresearch/MHR/issues/62#issuecomment-4669907228)明确说明模型资产也按 Apache License 发布，并已将 `LICENSE` 文件加入资产包。v1.2.2 下载器还会检查公共包和 LOD 包内的 `LICENSE.txt` 内容一致。必须保留实际下载的许可文件原文；资产包许可声明与文件存在性仍不能代替项目发布前对适用版权声明、NOTICE、修改说明及分发方式的逐项合规审查。

**当前状态（与本地验收记录对齐）：** 用户于 2026-12-27 提供的 Windows 11 本地验收报告已确认 MHR v1.2.2 LOD 1 资产下载、真实中性姿态推理及 127 关节/18,439 顶点/36,874 三角面输出通过；本地文件大小与 SHA-256 前后缀见下方“2026-12-28 本地真实资产验收状态更正”。完整本地哈希未在本文件中补造。仓库仍不包含模型 ZIP 或解压权重。尚未完成的独立验收包括：Linux Docker 容器加载这套真实权重、浏览器中真实网格/比例/视口和交互截图、关键帧动作播放的视觉验收。不得把上游 Release digest 写成本地文件哈希，也不得把 CI 隔离 mock 视为真实权重推理。


## 启动服务

在仓库根目录运行：

```bash
docker compose --profile mhr up --build mhr-runtime
```

健康检查地址：`http://127.0.0.1:8892/health`。资产加载完成前服务不会就绪。容器以非特权用户运行，并以只读方式挂载模型文件。

Windows 11 / PowerShell 7 推荐直接使用一键启动与验收脚本：

```powershell
pwsh -File .\tools\start_and_verify_mhr_runtime.ps1 `
  -ReadyTimeoutSeconds 300 `
  -ReportPath "$env:TEMP\My-Digital-Life-MHR-http-acceptance.json"
```

该脚本先检查 Docker Engine、Compose 配置和本机真实资产目录 `runtime-assets/mhr/assets` 中非空的 `rig.npz`、`lod1.npz`、`LICENSE.txt`，再构建并启动 MHR Runtime，最后调用下方 HTTP 验收脚本。默认保留 Runtime 运行，方便随后启动 Web 页面进行浏览器检查；添加 `-StopAfter` 可在验收结束后停止本次由脚本启动的 Runtime，不会停止脚本运行前已存在的容器。若缺少真实资产或 Docker 配置，脚本会明确失败，不会下载或生成模拟权重。

也可以在 Runtime 已经启动时单独执行 HTTP 验收：

```powershell
pwsh -File .\tools\verify_mhr_runtime_http.ps1 `
  -BaseUrl http://127.0.0.1:8892 `
  -ReportPath "$env:TEMP\My-Digital-Life-MHR-http-acceptance.json"
```

HTTP 验收脚本会检查资产派生元数据、原生网格拓扑和索引范围，执行一次 45/204/72 全零参数的真实中性姿态推理，并从资产声明的有效范围中选择一个具有关节影响的姿态参数，调用 `/api/v1/pose-sensitivity` 验证该参数确实改变了模型输出的关节变换和网格顶点。成功报告包含拓扑、顶点数据 SHA-256，以及参数扰动和网格位移指标。姿态敏感性结果仅表示模型响应，不代表解剖或生物力学验证；脚本仍不验证浏览器显示、动作语义或生物力学有效性。

健康检查同时提供机器可读的就绪字段：
- 模型加载成功：返回 `status=ready`、`ready=true`，并包含关节、顶点和三角面数量。
- 模型加载失败：返回 `status=unavailable`、`ready=false`，并在 `error.code` / `error.message` 中给出诊断。
- 诊断代码包括 `missing_or_empty_assets`（必需资产缺失或为空）、`missing_runtime_dependency`（运行依赖缺失）、`invalid_model_assets_or_runtime`（模型资产或运行时结构无效）和 `model_load_failed`（其他加载错误）。
- 错误消息中的配置模型目录会替换为 `$MHR_MODEL_DIR`，避免健康检查泄露本机或容器内的资产绝对路径。

健康检查的 `ready=true` 仅代表模型加载与基础结构检查通过，不代表浏览器渲染、动作质量或生物力学验收通过。

## 请求与响应约定

服务接收精确维度的输入：45 个身份系数、204 个姿态参数和 72 个面部表情系数。所有数值必须为有限数；身份系数限制在元数据声明的 [-3, 3]，面部表情系数限制在 [-1, 1]，资产声明 min/max 的姿态参数使用对应区间；未声明边界的参数保持未限定状态，不擅自推断人体活动范围。MHR v1.2.2 的参数限制对象直接暴露 minmax_* 数组，并不提供 has_minmax 标志；服务端直接按索引读取数组，并遵循上游 Viewer 对重复索引的最后一项覆盖语义。未限定参数仍会执行有限数和 float32 可表示性检查，但不被错误标记为有资产边界。无法以有限 float32 表示的姿态值会在推理前拒绝。相同校验同时用于姿态灵敏度实验的基线输入。服务返回 Base64 编码的小端 float32 XYZ 顶点和 127 关节全局骨架。MHR 原生厘米单位的平移和网格顶点会转换为米；四元数顺序为 XYZW，缩放保持乘法语义。姿态参数影响矩阵的七个局部通道按上游 rig 定义为平移 XYZ、欧拉旋转 XYZ、以 2 为底的对数统一缩放 `log2_scale`；这与模型求值后输出的八值全局状态（平移 XYZ、四元数 XYZW、乘法缩放）不是同一布局，不能把第七个参数通道标成四元数 `rotation_w`。

`GET /api/v1/topology` 返回原生 LOD 1 三角形索引，编码为 Base64 小端 uint32，并提供顶点数和三角形数。服务会校验每个面都是三角形、索引为整数且引用现有顶点。拓扑必须与对应 MHR 顶点缓冲区配套，不能用于无关 GLB 网格。MHR 形变顶点已经是模型计算后的几何体，应作为独立网格渲染，不能再通过 GLTF `SkinnedMesh` 重复应用同一姿态。

运行时推理启用姿态修正网络。官方 glTF 导出器不包含完整姿态修正网络，因此运行时形变和静态 GLB 播放不保证具有相同形变精度。

## 当前限制

- 仅 CPU 推理；GPU 部署属于后续优化。
- 当前仅支持 LOD 1。
- 不自动下载资产，不提供自主行为或用户数据持久化，也不绑定公网端口。
- 默认顶点数量上限为 1,000,000。
- 健康检查就绪只证明模型已加载，不代表视觉或解剖质量验收通过；仍需在浏览器中人工检查。

资产准入逻辑集中在 `asset_validation.py`，不依赖 PyTorch 或 MHR 包本身；三个必需文件必须存在且非空，轻量 MHR 契约 CI 会覆盖缺失文件、空许可文件和完整资产包，不会因为缺少大型运行时依赖而跳过。

## Rig 骨架元数据

模型资产加载成功后，`GET /api/v1/metadata` 除姿态参数影响信息外，还会返回 `rig_skeleton_available`、`rig_joint_count` 和 `rig_joints`。每个关节项包括 `index`、`name`、`parent_index`、`parent_name`、`child_indices` 和 `depth`。这些字段直接源自 MHR 资产 rig 的关节名称和父索引；它们是 rig 层级标识，不是医学解剖诊断或人体结构认证。无资产时清单保持不可用/空值，不会用假数据填充。


rig_joints 还包含 child_count（直接子节点数量）、is_leaf（是否末端节点）和 subtree_joint_count（含自身的整棵后代子树节点数）。这些值从资产父索引派生，仅描述 rig 拓扑。

Web 客户端在视口就绪前会独立校验完整 127 关节层级：唯一根、无循环、全节点可达、父子清单一致、深度与子树数量正确。任何字段不一致都会阻止视口就绪；状态叠层显示已校验关节数量。此功能校验模型 rig 数据完整性，不代表医学解剖验证。


## 姿态参数与 rig 关节影响关系

Web 端会对模型资产派生的 204 项姿态参数和其关节变换通道影响进行独立校验，并提供按 rig 关节反向查询参数的索引。影响通道包括平移 XYZ、欧拉旋转 XYZ 和 log2 统一缩放。系数描述上游 MHR parameter transform 的数值关系，不代表肌肉作用、解剖因果或人体生物力学结论。

## 浏览器端关节检查器

前端 `apps/web/src/mhr-joint-inspector.ts` 从已校验的 MHR rig 和姿态参数元数据构建关节结构视图，包含父子、祖先、后代和影响该关节的参数列表。浏览器视口提供只读检查面板，支持选择关节并跳转查看关联参数。该面板不进行解剖命名推断，不直接控制模型动作。

## 解剖术语映射数据治理

Web 端定义了带来源证据的解剖术语映射契约。映射记录需要记录术语体系/版本、来源 URL/标题/许可证、证据定位、映射方法、审核状态、侧别、置信度及审核人。算法候选和已审核映射分开索引，只有已审核记录会进入确认映射索引。当前没有捏造或预填真实解剖映射；示例测试数据不代表真实人体部位对应关系。正式导入任何解剖数据前，必须核验上游来源许可、版本和再分发条件。

## 2026-12-28 本地真实资产验收状态更正

本节用于更正上方较早编写的“当前状态”段落。用户于 2026-12-27 提供的 Windows 11 本地验收报告确认，MHR v1.2.2 LOD 1 已下载并完成真实中性姿态推理：`rig.npz` 与 `lod1.npz` 已在本地，资产许可证为 Apache 2.0；Rig 输出 127 关节，网格 18,439 顶点、36,874 三角面，姿态参数 204 维、表情参数 72 维，姿态与表情均驱动真实几何。报告记录的 `lod1.npz` 大小为 692,136,722 字节，SHA-256 前后缀 `C49CBD7C…BEF4`；`rig.npz` SHA-256 前后缀 `58EDB549…76B7`。本文件不补造未提供的完整本地哈希。

因此，上方“当前状态：尚未在目标环境完成下载、哈希复核、中性姿态推理”属于较早的仓库状态，已被用户提供的本地验收结果取代。该报告确认的是 Windows 本地真实推理，不等于 Linux Docker 容器中的原生 PyMomentum 加载已通过，也不等于浏览器视觉验收已完成。仍需单独验证目标容器平台的依赖/原生库加载，并完成浏览器真实网格、比例、视口交互、动作播放与截图验收。模型权重继续留在 Git 之外。


## 204 维姿态参数敏感性批量实验

Runtime 提供 `POST /api/v1/pose-sensitivity` 单参数有限差分接口。它对同一组身份、姿态和表情基线执行两次真实模型推理，仅改变一个有资产声明边界的姿态参数，并比较 127 关节全局变换及网格顶点位移。

在真实 MHR Runtime 已返回 `/health` 状态 `ready` 后，从仓库根目录执行：

```bash
python tools/export_mhr_pose_sensitivity.py --base-url http://127.0.0.1:8892
```

默认输出到仓库外的 `../My-Digital-Life-本地全面验收交付/MHR姿态参数敏感性/`，生成：
- `MHR姿态参数敏感性报告.json`：完整逐参数响应、受影响关节、顶点位移统计、失败原因和实验边界；
- `MHR姿态参数敏感性汇总.csv`：便于表格筛选的参数级汇总。

工具会读取真实资产的 204 项参数元数据；基线采用身份/表情零值，姿态零值按资产 min/max 裁剪。仅对存在有效资产边界、且仍有足够扰动空间的参数执行实验；未声明边界或区间过窄的参数明确记为 skipped，不猜测活动范围。默认最大绝对扰动为 0.05，可通过 `--max-delta` 调整（必须小于 1）。每个参数只单独扰动一次，结果是有限差分响应而非人体生物力学结论。

运行时真实推理可能较耗时。请保留完整 JSON、CSV、运行环境版本、模型资产哈希和运行日志；不要把合成 CI 测试结果写入真实资产报告。若任一参数失败，工具会继续记录其他参数，并以非零退出码结束。


### CI 回归状态（2026-12-28）

批量敏感性工具提交及 Runtime 路由测试已通过 GitHub Actions Run `52319208177`（9/9 jobs）。Docker 构建内 Runtime app 测试 26 项全部通过，其中包括敏感性接口的成功、无边界拒绝（422）和模型未就绪拒绝（503）场景；工具侧 160 项测试通过。CI 只使用合成模型与隔离代理，真实资产全参数扫描仍需在本机 Runtime ready 后运行。


CSV 汇总同时保留 Runtime 原始的 `affected_joint_metadata` 与实际差分产生的 `joint_deltas`，并计算最大关节平移幅值、最大旋转变化、最大缩放变化及顶点数量。前者是上游线性变换元数据，后者是两次实际模型推理的输出差异，两者必须分开解释。
