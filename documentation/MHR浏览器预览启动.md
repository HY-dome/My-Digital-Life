# MHR 本地浏览器预览启动

## 用途

此入口用于在本机浏览器直接检查真实 MHR LOD 1 人体模型，不需要先登录数字生命账户，也不需要启动主 API、PostgreSQL 或 Docker。

预览内容包括：
- MHR 原生三角网格与实时视角控制；
- 127 关节 rig 层级检查；
- 身份/体型参数与有资产边界的姿态参数；
- 72 项面部表情参数；
- 已采集动作关键帧的编辑与播放工具。

此页面只用于 MHR 模型与参数链路验收，不代表完整人体动作、生物力学、医学解剖或自主行为已通过验收。

## 前置条件

- 已按《MHR资产获取与校验记录》准备好 Python 3.12 虚拟环境和 MHR v1.2.2 LOD 1 资产。
- MHR Runtime 依赖包括 `pymomentum-core==0.1.117.post0`；安装方式以 `services/mhr-runtime/requirements.txt` 为准。
- 已安装 Node.js 20 或更新的兼容版本。2026-12-27 的 Windows 11 实测使用 Node.js 26.15.1 与 npm 11.21.3。
- 模型资产必须位于仓库根目录的 `runtime-assets/mhr/assets`，不要将资产或虚拟环境提交到 Git。

## 开始前：更新项目代码

先把本地仓库更新到已修复服务入口的 `develop` 分支。以下路径按本机报告中的 `$HOME\mdl\My-Digital-Life` 目录编写；如果仓库放在其他位置，请替换为实际目录。

```powershell
Set-Location $HOME\mdl\My-Digital-Life
git status --short
git pull --ff-only origin develop
```

如果 `git status --short` 显示本地改动，先保留并检查这些改动，不要直接覆盖或清理。

## 第一个终端：启动 MHR 推理服务

在 PowerShell 中执行：

```powershell
Set-Location $HOME\mdl\My-Digital-Life
$env:MHR_MODEL_DIR = Join-Path (Get-Location) "runtime-assets\mhr\assets"
$env:MHR_MAX_VERTEX_COUNT = "1000000"
Set-Location .\services\mhr-runtime
..\..\.venv-mhr\Scripts\python.exe -m uvicorn app:app --host 127.0.0.1 --port 8892 --log-level info
```

等待日志出现服务就绪信息。另开浏览器访问 `http://127.0.0.1:8892/health`，应返回 `status=ready`、127 个关节及模型顶点/三角面数量。 浏览器预览页也会在请求拓扑和形变数据前先检查 `/mhr/health`；如果资产缺失或 PyMomentum 等运行依赖不可用，页面会直接显示服务端返回的诊断代码与说明，而不是只显示后续拓扑/推理请求失败。

## 第二个终端：启动 Web 开发服务器

```powershell
Set-Location $HOME\mdl\My-Digital-Life\apps\web
npm install
# 若 npm 11 环境中 esbuild 的平台二进制未安装，执行一次补齐：
node node_modules/esbuild/install.js
npm run dev
```

Vite 默认监听 `127.0.0.1:5173`。以终端实际输出的本地地址为准，在地址后追加：

```text
/mhr-preview.html
```

例如：`http://127.0.0.1:5173/mhr-preview.html`。

Vite 开发代理会把浏览器的 `/mhr/` 请求转发到本机的 `127.0.0.1:8892`。预览入口不需要 API 令牌或数据库。

## 动作关键帧系数轨迹诊断

动作时间线在存在至少两个有效关键帧时，会自动显示系数空间诊断：
- 姿态参数、面部表情的 RMS 变化量；
- 按真实关键帧时间间隔计算的最大绝对变化速度；
- 峰值变化对应的姿态参数索引；
- 身份系数最大变化及实际关键帧采样覆盖时长。

该报告用于发现关键帧间隔不均、系数突变或片段几乎没有变化等问题。它不使用未经标定的统一阈值给动作打分，也不把系数变化直接解释成关节角速度、人体速度或生物力学指标。只有在完成参数到关节/骨骼的标定，并建立动作类别对应的验证数据后，才可以进一步判断动作自然度和安全性。

## Rig 局部变换轨迹估计

当真实 MHR Runtime 提供 204 项姿态参数影响元数据、127 关节 Rig 层级和至少两个动作关键帧时，时间线会额外展示资产线性映射得到的 Rig 局部变换通道估计：
- 平移通道按米计；
- Euler 旋转通道按弧度计；
- 均匀比例通道按 log2 比例计；
- 按关键帧实际时间间隔计算每个关节/通道的变化量与变化速度，并列出变化最大的通道。

此估计直接使用 MHR Runtime 暴露的资产参数影响系数，将姿态参数向量投影到 Rig 局部变换通道。它比只看 204 维系数更接近骨架控制层，但仍不是 MHR 非线性推理返回的实际全局骨架轨迹。它不包含接触、平衡、肌肉、动力学或动作语义验证；状态明确标记为“未经真实 Deform 回读验证”。后续必须用真实推理返回的 127 关节骨架逐帧对照，才能评估投影误差。

## 真实动作关键帧与骨架对照验收

完成浏览器中的动作关键帧采集后，可从 MHR 动作时间线导出 `mhr-motion-clip/v1` JSON 文件。准备真实 MHR v1.2.2 资产并启动 Runtime 后，执行：

```powershell
python tools/verify_mhr_motion_http.py --base-url http://127.0.0.1:8892 --motion-file .\\runtime-assets\\动作片段.json --json-out .\\runtime-assets\\动作骨架对照报告.json
```

误差按米、弧度和 log2 缩放分别统计 RMSE 与最大绝对误差，不会把不同单位合并成一个总分；报告只表示对照计算完成，不设置未经标定的动作自然度通过阈值。\n\n该工具会读取当前 Runtime 的资产参数影响矩阵和 127 关节层级，对每个关键帧分别调用真实 `/api/v1/deform`，把实际返回的全局骨架变换换算为父级局部变换，再与资产线性投影的局部平移、XYZ 欧拉旋转和 log2 缩放变化量逐通道比较，输出 RMSE、最大绝对误差和误差最大的关节通道。同时保留每帧真实全局骨架，按导出的关键帧时间计算每个关节的全局平移速度、加速度、jerk，以及基于四元数最短角距离的角速度、角加速度和角 jerk。

报告的“真实推理对照完成”只代表所有关键帧都经过真实模型推理并完成数据比较；欧拉角表示存在非唯一性，线性矩阵也不包含模型的全部非线性影响。全局轨迹指标只描述稀疏关键帧采样下的运动学连续性，不是连续时间轨迹，也不验证动作语义、平衡、接触、肌肉力量或自然度。四元数角速度使用最短旋转角，避免 Euler 角跨越 ±π 时产生的假跳变。不要用合成测试夹具生成的结果替代真实动作验收。

## 浏览器实时动作运动学诊断

动作注册表中的动作通过浏览器指令执行时，预览页会收集每次成功返回的真实 MHR `/api/v1/deform` 骨架响应。动作完成后，诊断面板会对 127 个关节显示全局平移速度、加速度、jerk，以及四元数最短旋转角计算的角速度、角加速度和角 jerk 峰值。

指标使用播放时间轴上的实际样本时间戳，不把 API 等待时间误当成动作时间。播放控制器可能因推理未完成而丢弃中间帧，这些未执行的帧不会被伪造或插值补齐；长动作超过样本缓存上限时会间隔保留样本，并在报告中标记已降采样。报告只描述已观察到的运动学连续性，不验证动作语义、平衡、足底接触、肌肉力、自然度或安全性。

## 真实 Runtime HTTP 推理验收

准备好 MHR v1.2.2 真实资产后，可单独启动 MHR Runtime。服务通过只读挂载读取主机资产，不会把模型权重写入镜像：

```powershell
Set-Location $HOME\mdl\My-Digital-Life
docker compose --profile mhr up -d --build mhr-runtime
python tools/verify_mhr_runtime_http.py --base-url http://127.0.0.1:8892 --json-out runtime-assets/mhr-http-acceptance.json
```

验收工具仅使用 Python 标准库，依次请求 `/health`、`/api/v1/topology` 和 `/api/v1/deform`，使用中性参数执行一次真实推理，并检查 Runtime 就绪状态、127 关节、顶点/三角索引编码与数量、索引范围、米制坐标、有限顶点值、关节父级层级、归一化四元数和正比例缩放。报告会记录网格与拓扑载荷 SHA-256，便于对应本次输出。失败时返回非零退出码和诊断信息。

如服务未就绪，可检查：`docker compose --profile mhr logs --tail=100 mhr-runtime`。通过验收后，JSON 报告保存在本地忽略目录，不要把模型权重或本机资产报告提交到 Git。

**验收边界：** 该检查证明真实权重经 HTTP 服务完成中性参数推理，且网格/骨架数据符合接口契约；不证明行走、挥手等动作自然度、时间连续性、物理稳定性、医学真实性或自主行为能力。动作质量仍须单独进行关键帧播放和浏览器观察验收。

## 常见问题

- **模型服务连接失败：** 检查第一个终端是否仍在运行，并访问 `http://127.0.0.1:8892/health`。
- **服务提示缺少资产：** 检查 `MHR_MODEL_DIR` 是否指向 `runtime-assets\mhr\assets`，并确认其中有 `rig.npz`、`lod1.npz`、`LICENSE.txt`。
- **页面空白或开发服务器端口变化：** 使用 Vite 终端实际输出的地址；若 5173 已被占用，Vite 可能自动改用下一个端口。
- **Windows 路径错误：** 保持仓库位于较短路径，例如 `$HOME\mdl\My-Digital-Life`，避免重新触发 PyTorch 深层依赖路径限制。
- **PyMomentum 原生库无法加载：** 检查 `pymomentum-core` 是否按服务依赖安装，并查看 Windows 事件日志与安全策略。不要将关闭 Smart App Control 或其他系统防护作为通用修复步骤；只对已核验来源的组件按设备管理策略处理。

## 安全与发布边界

- MHR 服务和 Vite 开发服务器均绑定本机回环地址，不要为了预览而改为监听公网网卡。
- `mhr-preview.html` 是开发预览入口；生产构建明确只打包 `index.html`，不会把该独立预览页面发布到正式站点。
- 模型资产继续留在本地忽略目录。资产许可证仍需单独审核；本地能够运行不等于自动获得再分发批准。
