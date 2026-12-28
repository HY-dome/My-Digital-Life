# MHR 资产获取与校验记录

## 目标与固定版本

本项目采用 Meta Momentum Human Rig（MHR）作为三维人体视觉模型候选，运行环境固定为：

- 上游仓库：https://github.com/facebookresearch/MHR
- 官方发行标签：`v1.2.2`
- 对应上游提交：`137525d1f27011afe65e475b9b3071518d43f954`
- Python 包：`mhr==1.2.2`
- Python：3.12
- 目标细节等级：LOD 1
- 上游资产许可证：Apache License 2.0；资产包内应保留 `LICENSE.txt` 原文。

MHR v1.2.2 官方发行记录：[GitHub Release](https://github.com/facebookresearch/MHR/releases/tag/v1.2.2)。模型资产许可说明：[上游 Issue #62 回复](https://github.com/facebookresearch/MHR/issues/62#issuecomment-4669907228)。

## LOD 1 官方发行制品

`mhr-download-assets --lod 1 --release v1.2.2` 使用转换资产下载流程：先读取发行清单，再下载公共包与指定 LOD 包，并对 ZIP 执行 SHA-256 校验和 ZIP 完整性检查。

| 文件 | 大小（字节） | SHA-256 |
|---|---:|---|
| `mhr-assets-v1.json` | 2,943 | `b937a5e5b5b0ba3775fd82b844b06fe317bdd9e8238a29b6cab05bd35cdfa22a` |
| `mhr-assets-v1-common.zip` | 241,332 | `e8fa874ccdaa12a87ee830d5aac84581c68bde6dceb919836d75c39671c05724` |
| `mhr-assets-v1-lod1.zip` | 24,270,756 | `2ce8cb91de90873ec80813a0c587344738496819ba3f09fefbc5393c40dc6e2e` |

以上 digest 来自 GitHub 官方 Release API 的制品记录。它们是上游发行文件的校验值，不是本地下载成功证明。不要将完整旧式 `assets.zip` 与转换后的 LOD 1 下载流程混淆。

## 下载步骤

### Windows 11 一键准备

在仓库根目录打开 PowerShell，确保已安装 Python 3.12（推荐同时安装 Python Launcher），执行：

脚本会优先尝试 `py -3.12`；如果 Python Launcher 存在但没有配置 3.12，则继续检查 PATH 中的 `python` 命令。两种方式均不可用或版本不符时，脚本会给出明确错误，不会误用其他 Python 版本。

```powershell
powershell -ExecutionPolicy Bypass -File .\tools\准备MHR人体资产.ps1
```

脚本会创建隔离环境 `.venv-mhr`、安装 `services/mhr-runtime/requirements.txt` 中固定版本的依赖、调用 MHR 官方下载器获取 `v1.2.2` LOD 1 资产，并运行本项目的中性姿态推理和 SHA-256 预检。下载内容保存在 `runtime-assets/mhr/`，预检报告保存在 `runtime-assets/mhr-preflight.json`；这两个路径均被 Git 忽略，不会自动提交模型权重或资产许可文件。首次安装需要下载较大的 PyTorch/MHR 依赖和模型资产，请保持网络连接并预留足够磁盘空间。

如果脚本因执行策略被阻止，可仅对本次 PowerShell 进程使用上述 `-ExecutionPolicy Bypass` 参数；无需修改系统级执行策略。

在仓库根目录的 Python 3.12 环境执行：

```bash
python -m venv .venv-mhr
# Windows PowerShell:
.venv-mhr\Scripts\Activate.ps1
# Linux/macOS:
# source .venv-mhr/bin/activate

python -m pip install --upgrade pip
python -m pip install "mhr==1.2.2"
mhr-download-assets --lod 1 --release v1.2.2 --dest runtime-assets/mhr
```

下载器将校验发行清单列出的 ZIP SHA-256，再解压到：

```text
runtime-assets/mhr/assets/
```

应至少包含：

- `rig.npz`
- `lod1.npz`
- `LICENSE.txt`

公共包与 LOD 包均包含许可文件；上游下载器会检查多个包中的 `LICENSE.txt` 内容一致。不要删掉、改写或仅保留中文翻译。该目录不应提交到 Git。

## 本地预检

下载完成后执行：

```bash
python tools/verify_mhr_runtime_assets.py \
  --assets runtime-assets/mhr/assets \
  --json-out runtime-assets/mhr-preflight.json
```

预检会：

1. 检查三个必需文件存在且非空。
2. 检查安装的 Python 包精确为 `mhr==1.2.2`。
3. 使用项目隔离的 MHR Runtime 加载模型。
4. 执行身份、姿态、表情系数均为零的中性姿态推理。
5. 检查返回的 127 个关节及网格顶点数量。
6. 记录三个解压文件的 SHA-256、文件大小、推理状态和坐标元数据。

成功只证明本地资产能够通过当前运行时的中性推理冒烟测试，不证明人体视觉质量、医学解剖正确性、动作质量或再分发许可已经验收。

## 许可证与署名

MHR 维护者在 2026-06-10 对 Issue #62 的回复明确表示模型资产也按 Apache 许可证发布，并已将 LICENSE 文件加入资产包。v1.2.2 下载器检查公共包和 LOD 包中许可文件的一致性。

执行以下要求：

- 保留下载所得的 `LICENSE.txt` 原文。
- 在项目分发包中按 Apache-2.0 要求提供许可证文本。
- 保留适用的上游版权、专利、商标及 NOTICE 声明。
- 对修改过的文件作出清晰说明。
- 不把上游许可证解释为 MHR 作者为本项目提供了背书。
- 若后续资产包含有独立第三方文件，逐项审查其许可。

本记录不是法律意见，也不代表已经完成商业产品的法律尽职调查。

## 当前验收状态（2026-12-27）

| 验收项 | 状态 |
|---|---|
| 固定 MHR 版本和不可变提交 | 已完成 |
| 官方 LOD 1 发行制品及 digest 记录 | 已完成 |
| 上游模型资产许可澄清 | 已核对 |
| 本地下载与解压 | 未完成 |
| 本地三个资产文件 SHA-256 | 未完成 |
| 中性姿态真实推理 | 未完成 |
| 浏览器真实人体网格显示 | 未完成 |
| 官方 Viewer 对照及人工视觉验收 | 未完成 |
| 解剖学映射验收 | 未完成 |

仓库 CI 的临时 MHR 模拟服务只验证 Nginx 同源代理和 Docker 网络转发，不能替代以上任何真实资产验收。

## 上游鸣谢

感谢 Meta MHR 项目作者、维护者及贡献者提供参数化人体 rig、模型资产、LOD 转换下载工具和运行接口。具体作者、版权声明、许可证和贡献记录以官方仓库及固定发行包原文为准。


## 2026-12-28 本地真实资产验收状态更正

用户于 2026-12-27 提供的《MHR 三维人体本地验收报告》确认：MHR v1.2.2 LOD 1 已下载；`lod1.npz` 为 692,136,722 字节，SHA-256 前后缀 `C49CBD7C…BEF4`；`rig.npz` SHA-256 前后缀 `58EDB549…76B7`；许可证为 Apache 2.0，资产未提交到 Git。真实中性姿态推理通过，返回 127 关节、18,439 顶点、36,874 三角面；204 维姿态参数（161 有界、43 无界）和 72 维表情参数均能驱动真实几何。

因此，本文件上方“本地下载与解压/真实推理未完成”的 2026-12-27 状态表已过期，应以本节及用户提供的本地验收报告为准。仍未完成：浏览器截图与按钮交互验收、关键帧播放、完整类型检查/单测回归、真实解剖映射。资产 SHA-256 在本节仅保留报告提供的前后缀，不补造完整摘要；权重与本地资产不得提交到 Git。报告代码基线 HEAD 为 `3b45644`，当时存在未提交本地改动，需与远端 `develop` 核对。
