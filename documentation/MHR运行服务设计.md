# MHR 运行服务设计

**状态：** 已实现隔离服务和接口适配。真实许可模型资产尚未安装，因此真实 MHR 推理和视觉保真度仍未验证。

## 隔离原因

主 API 保持 Python 3.11。MHR Worker 使用 Python 3.12 和固定版本 `mhr==1.2.2`，采用 CPU-only PyTorch。它是可选 Compose 配置组，不改变主 API 依赖或生命控制策略。

上游参考：
- MHR 源码与模型介绍：https://github.com/facebookresearch/MHR
- 固定发行标签 `v1.2.2` 对应不可变提交 `137525d1f27011afe65e475b9b3071518d43f954`。
- MHR Web Viewer API 与坐标处理：https://github.com/facebookresearch/MHR/blob/main/web-viewer/README.md
- 固定包版本：https://pypi.org/project/mhr/1.2.2/

MHR 仓库对代码声明 Apache-2.0，但这不自动授予模型资产再分发权。下载或分享前必须检查具体资产条款。

## 准备模型资产

主机需使用 Python 3.12 或更新版本：

```bash
python -m pip install mhr==1.2.2
mhr-download-assets --lod 1 --release v1.2.2 --dest runtime-assets/mhr
```

PowerShell：

```powershell
$env:MHR_ASSETS_DEST = ".\runtime-assets\mhr"
mhr-download-assets --lod 1 --release v1.2.2 --dest .\runtime-assets\mhr
Remove-Item Env:MHR_ASSETS_DEST
```

预期挂载目录为 `runtime-assets/mhr/assets`。必须显式固定 `--release v1.2.2`，避免下载器默认选择 `latest`，导致资产与 `mhr==1.2.2` 运行包不匹配。该目录已被 Git 忽略，并以只读方式挂载进容器。不要提交模型权重或下载资产。

下载完成后，在仓库根目录执行真实资产预检：

```bash
python tools/verify_mhr_runtime_assets.py \
  --assets runtime-assets/mhr/assets \
  --json-out runtime-assets/mhr-preflight.json
```

预检会固定校验 Python 包版本，要求 `rig.npz`、`lod1.npz` 和上游随资产包提供的 `LICENSE.txt` 同时存在；随后加载模型并执行中性姿态推理，检查 127 关节和顶点数量，并记录三个文件的 SHA-256。下载器本身还会按发行清单校验下载资产包的 SHA-256。请保留 `LICENSE.txt` 原文并逐项审查其中的资产条款。预检报告只证明本机文件身份和推理冒烟测试，不授予模型资产再分发许可，也不替代浏览器视觉与解剖质量验收。

## 构建与启动可选 Worker

```bash
docker compose --profile mhr build mhr-runtime
docker compose --profile mhr up -d mhr-runtime
```

服务只发布到主机回环地址：
- 健康检查：`http://127.0.0.1:8892/health`
- 元数据：`http://127.0.0.1:8892/api/v1/metadata`

只有模型加载成功时健康状态才报告 ready。没有资产时，进程可能启动，但健康检查保持 unhealthy，推理返回 HTTP 503。这是有意设计，防止空服务看起来已经可用。

## 形变请求

`POST /api/v1/deform` 接收三个有限数组：

- `identity_coeffs`：精确 45 个值。
- `model_parameters`：精确 204 个值。
- `face_expr_coeffs`：精确 72 个值。

Worker 在进程内推理锁下每次评估一个角色。顶点缓冲区以 Base64 编码的小端 float32 XYZ 米制数据返回。接口拒绝维度错误和非有限输出。响应还包含 MHR 全局骨架状态：关节名、父索引、米制全局位置、归一化 XYZW 四元数和统一缩放。这是全局骨架状态，不是局部 glTF 骨骼变换；重定向到无关 GLB 骨架仍需要显式静止姿态和坐标系映射。接口不会生成动画片段、流式推送更新、选择 GPU 或调度多个角色。

## 网络与安全边界

- Worker 是可选 Compose 配置组。
- 主机端口绑定到 `127.0.0.1:8892`，不监听所有网卡。
- 模型文件以只读方式挂载。
- 此服务不实现自主动作或现实世界设备控制。
- Worker 只负责几何推理；主模拟 API 仍是生命周期和 PAUSE/STOP 策略的权威。
- 不得公开该端点。远程部署前必须实现认证、API 代理集成、请求限流和浏览器流式通信。

## 仍需验证

1. 在目标机器构建镜像并下载经过审核的资产。
2. 确认 `/health` 返回 ready。
3. 将中性姿态推理与官方 MHR Viewer 比较。
4. 检查顶点数量、有限值、坐标尺度和方向。
5. 改变参数并比较表情/姿态形变。
6. 在用数据驱动浏览器骨架前，核对关节数量、父子层级、四元数方向和缩放。
7. 使用真实资产进行浏览器显示比较，并检查坐标方向和面部/姿态形变。

## 浏览器顶点缓冲区集成

Web 客户端的 `apps/web/src/mhr-vertex-buffer.ts` 可校验并解码运行时的小端 float32 XYZ 载荷，原位更新现有 Three.js 位置属性，并刷新几何边界。辅助函数要求已有位置属性且顶点数精确一致；这只是保护措施，不证明两个网格拓扑或顶点顺序相同。不得仅凭顶点数将 MHR 顶点应用到任意 GLB 网格。必须具备匹配的 MHR 拓扑/索引缓冲区，或经过验证的顶点对应关系。

## 全局到局部骨架变换

Web 客户端还包含 `apps/web/src/mhr-skeleton-transforms.ts`，用于校验 MHR 全局骨架元数据、唯一关节身份、父索引、单根层级、循环、有限位置和四元数。它是经过测试的变换工具，不代表真实资产映射已经完成。

### 关节数组顺序与层级变换验证

MHR 上游固定版本的纯 PyTorch 骨架状态组合规则为：父级平移加上父级旋转后的子级平移乘父级统一缩放；旋转按父级四元数乘子级四元数；统一缩放相乘。Web 转换工具按此规则反解父空间局部变换。关节 `index` 是稳定身份索引，`parent_index` 才表示层级关系；不得假设父关节索引总小于子关节索引，也不得以数组遍历顺序代替层级遍历。

新增的 127 关节测试构造了父索引位于子索引之后的链式层级，并验证位置、旋转和缩放恢复到预设局部变换。该测试验证坐标变换数学和非拓扑数组顺序，不替代真实 MHR 资产加载、官方 Viewer 对照、蒙皮权重验证或解剖质量评估。


### 浏览器端骨架结构审计

Web 端 `auditMhrSkeleton` 在接收 MHR 骨架帧时，先调用全局转局部转换器执行元数据、关节身份、父索引、根节点、循环关系和变换值校验；校验通过后计算根节点名称、关节总数、最大层级深度、叶节点数量、分支关节数量、单关节最大子节点数及深度分布。控制台显示结构摘要；LOD 1 预期关节数为 127，数量不符时只提示待核验，不会擅自重排或推断关节语义。

该审计只检查层级结构与变换数据是否自洽。关节名称不是人体解剖学语义映射，分支/叶节点统计也不能证明网格蒙皮正确。必须在真实、许可的 MHR 资产加载后，进一步与上游 Viewer/rig 数据对照，并验证网格拓扑、蒙皮权重和实际动作效果。


### 三维骨架线框诊断叠加层

视口提供可切换的骨架线框诊断层：黄色点表示 MHR 全局关节位置，青色线段表示 `parent_index` 定义的父子连接。叠加层作为原生人体网格的子对象，继承同一套网格归一化缩放和平移；每次 MHR 变形响应到达时更新点和连线几何。用户可在视口右上角显示/隐藏，不改变模型参数或动作执行状态。

该叠加层的目的在于暴露骨架相对网格的位置、层级连线和随姿态更新的情况。它依赖 MHR 骨架全局位置与网格顶点使用同一模型坐标系；在真实许可资产上完成可视化对照前，不能据此宣称骨骼与皮肤已正确贴合。叠加层不执行蒙皮，也不会驱动网格变形；网格仍由 MHR deform 响应更新。

骨架叠加层为固定拓扑预分配关节点与骨骼线段的 `Float32Array`/`BufferAttribute`，每帧只更新数组内容并标记 `needsUpdate`，不反复替换 GPU 属性缓冲。若后续帧的关节名称/父索引拓扑变化，更新会被拒绝并要求重建叠加层，避免把旧缓冲错误套用到新层级。
