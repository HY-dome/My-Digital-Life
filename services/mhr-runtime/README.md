# MHR 推理服务

该隔离服务以 CPU 优先方式，将 Meta 官方仅支持 PyTorch 的 MHR API 适配为 Web 应用使用的 `/api/v1/deform` 契约。

## 唯一运行入口

本目录根部的 `app.py` 是唯一运行实现，Docker 镜像以 `app:app` 启动。此前的 `app/main.py` 和 `app/schemas.py` 副本已移除，因为它们形成了第二条不一致的 API 路径，且镜像和 CI 契约检查并未使用。保留的 `app/skeleton.py` 是单独测试的序列化工具，不是 ASGI 入口。Docker、CI、本地命令和后续服务修改必须统一遵循根目录 `app.py` 与 `schemas.py` 契约。

## 准备模型资产

固定的 MHR 版本支持转换后的纯 PyTorch 资产，不需要 PyMomentum。使用 Python 3.12 环境，将 LOD 1 下载到主机挂载目录：

```bash
python -m venv .venv-mhr
python -m pip install "mhr==1.2.2"
mhr-download-assets --lod 1 --release v1.2.2 --dest runtime-assets/mhr
```

该命令将资产版本固定为 `v1.2.2`，与 `mhr==1.2.2` Python 包及上游不可变提交 `137525d1f27011afe65e475b9b3071518d43f954` 相匹配。下载器将文件解压到 `runtime-assets/mhr/assets/`，运行服务加载前会强制检查 `rig.npz`、`lod1.npz` 和上游资产包附带的 `LICENSE.txt` 三个文件；缺少任何一个文件都会拒绝启动。保留许可文件仅用于确保来源与条款可审查，不代表系统自动认可其再分发权限。对于转换后的 LOD 资产，上游下载器会在解压前使用该版本清单中的 SHA-256 值校验下载包。

不要省略 `--release v1.2.2`：否则下载器默认使用 `latest`，可能导致较新的资产与固定版本运行包不匹配。

下载完成后，在仓库根目录运行预检：

```bash
python tools/verify_mhr_runtime_assets.py \
  --assets runtime-assets/mhr/assets \
  --json-out runtime-assets/mhr-preflight.json
```

预检会通过相同运行适配器加载固定版本 MHR 包，执行中性姿态推理，检查 127 个关节输出和顶点数量，并记录 `rig.npz`、`lod1.npz` 与 `LICENSE.txt` 的 SHA-256 哈希。它不会下载文件，也不会将模型资产复制进 Git。必须保留并人工审查 `LICENSE.txt` 原文；预检成功仅表示运行时冒烟测试通过，不代表视觉/解剖质量或法律许可审核通过。

不要提交下载的权重。保留发行清单，并在再分发前核验具体模型资产条款。MHR 仓库对其源代码声明 Apache-2.0；本项目不据此推断所有独立分发的资产都自动获得再分发许可。

## 启动服务

在仓库根目录运行：

```bash
docker compose --profile mhr up --build mhr-runtime
```

健康检查地址：`http://127.0.0.1:8892/health`。资产加载完成前服务不会就绪。容器以非特权用户运行，并以只读方式挂载模型文件。

## 请求与响应约定

服务接收精确维度的输入：45 个身份系数、204 个姿态参数和 72 个面部表情系数。所有数值必须为有限数；身份系数限制在元数据声明的 [-3, 3]，面部表情系数限制在 [-1, 1]，有资产 min/max 声明的姿态参数必须遵守对应区间，无法以有限 float32 表示的姿态值会在推理前拒绝。相同校验同时用于姿态灵敏度实验的基线输入。未在资产中声明 min/max 的姿态参数不擅自推断人体活动范围，仍须在真实资产和动作验收阶段审查。服务返回 Base64 编码的小端 float32 XYZ 顶点和 127 关节全局骨架。MHR 原生厘米单位的平移和网格顶点会转换为米；四元数顺序为 XYZW，缩放保持乘法语义。姿态参数影响矩阵的七个局部通道按上游 rig 定义为平移 XYZ、欧拉旋转 XYZ、以 2 为底的对数统一缩放 `log2_scale`；这与模型求值后输出的八值全局状态（平移 XYZ、四元数 XYZW、乘法缩放）不是同一布局，不能把第七个参数通道标成四元数 `rotation_w`。

`GET /api/v1/topology` 返回原生 LOD 1 三角形索引，编码为 Base64 小端 uint32，并提供顶点数和三角形数。服务会校验每个面都是三角形、索引为整数且引用现有顶点。拓扑必须与对应 MHR 顶点缓冲区配套，不能用于无关 GLB 网格。MHR 形变顶点已经是模型计算后的几何体，应作为独立网格渲染，不能再通过 GLTF `SkinnedMesh` 重复应用同一姿态。

运行时推理启用姿态修正网络。官方 glTF 导出器不包含完整姿态修正网络，因此运行时形变和静态 GLB 播放不保证具有相同形变精度。

## 当前限制

- 仅 CPU 推理；GPU 部署属于后续优化。
- 当前仅支持 LOD 1。
- 不自动下载资产，不提供自主行为或用户数据持久化，也不绑定公网端口。
- 默认顶点数量上限为 1,000,000。
- 健康检查就绪只证明模型已加载，不代表视觉或解剖质量验收通过；仍需在浏览器中人工检查。

资产准入逻辑集中在 `asset_validation.py`，不依赖 PyTorch 或 MHR 包本身；因此轻量 MHR 契约 CI 也会实际执行许可文件存在性测试，而不是因为缺少大型运行时依赖而跳过。

## Rig 骨架元数据

模型资产加载成功后，`GET /api/v1/metadata` 除姿态参数影响信息外，还会返回 `rig_skeleton_available`、`rig_joint_count` 和 `rig_joints`。每个关节项包括 `index`、`name`、`parent_index`、`parent_name`、`child_indices` 和 `depth`。这些字段直接源自 MHR 资产 rig 的关节名称和父索引；它们是 rig 层级标识，不是医学解剖诊断或人体结构认证。无资产时清单保持不可用/空值，不会用假数据填充。


rig_joints 还包含 child_count（直接子节点数量）、is_leaf（是否末端节点）和 subtree_joint_count（含自身的整棵后代子树节点数）。这些值从资产父索引派生，仅描述 rig 拓扑。

Web 客户端在视口就绪前会独立校验完整 127 关节层级：唯一根、无循环、全节点可达、父子清单一致、深度与子树数量正确。任何字段不一致都会阻止视口就绪；状态叠层显示已校验关节数量。此功能校验模型 rig 数据完整性，不代表医学解剖验证。


## 姿态参数与 rig 关节影响关系

Web 端会对模型资产派生的 204 项姿态参数和其关节变换通道影响进行独立校验，并提供按 rig 关节反向查询参数的索引。影响通道包括平移 XYZ、欧拉旋转 XYZ 和 log2 统一缩放。系数描述上游 MHR parameter transform 的数值关系，不代表肌肉作用、解剖因果或人体生物力学结论。

## 浏览器端关节检查器

前端 `apps/web/src/mhr-joint-inspector.ts` 从已校验的 MHR rig 和姿态参数元数据构建关节结构视图，包含父子、祖先、后代和影响该关节的参数列表。浏览器视口提供只读检查面板，支持选择关节并跳转查看关联参数。该面板不进行解剖命名推断，不直接控制模型动作。