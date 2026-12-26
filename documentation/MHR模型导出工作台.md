# MHR 模型导出工作台（与应用 API 隔离）

**当前状态：** 已加入可复现导出包装工具，但尚未实际执行 MHR 环境安装和导出。仓库不包含 MHR 模型权重或生成 GLB。

## 为什么独立运行

当前 API 容器使用 Python 3.11。官方 glTF 导出工具需要 PyMomentum；上游建议使用 Pixi，其 PyPI 轮子说明覆盖 Python 3.12 和 3.13。因此 MHR 应放在隔离的 Python 3.12+ 工作台中，不得将 MHR/PyTorch/PyMomentum 依赖加入 `apps/api`。

Linux 环境应避免使用 PyMomentum 0.1.114 或更旧版本；上游记录了崩溃问题，pip extra 需要 `pymomentum-core` 0.1.115 或更高版本。

## 上游与版本固定

- 源码：https://github.com/facebookresearch/MHR
- 评估包版本：`mhr==1.2.2`
- 上游来源提交：`137525d1f27011afe65e475b9b3071518d43f954`
- 导出指南：https://github.com/facebookresearch/MHR/tree/main/tools/mhr_export
- 上游源代码许可证：Apache-2.0。源代码/包许可证不自动批准所有下载模型资产的再分发；必须检查具体资产发行包中的声明和条款。

默认使用上述不可变提交作为已审核源码身份。项目包装工具要求完整 40 位 SHA，并在检出目录 HEAD 不匹配时拒绝导出。若更改上游发行版本，必须重新审查源码、导出器命令行和资产声明，并同步更新版本固定和登记文件。不得使用会移动的 main 分支作为可复现构建身份。

## 准备工作台

在安装 Git 和 Pixi 的机器上：

```bash
git clone https://github.com/facebookresearch/MHR.git third_party/MHR
cd third_party/MHR
git checkout 137525d1f27011afe65e475b9b3071518d43f954
pixi install
mhr-download-assets --release v1.2.2 --dest .
```

上游 Pixi 环境定义 Python 3.12 工具链和 PyMomentum 依赖。显式指定 `--release v1.2.2`，避免默认 latest 别名与已审核源码漂移。旧版归档提供 FBX/导出器资产；独立 PyTorch 运行服务使用转换后的 LOD 包，并通过 `mhr-download-assets --lod 1 --release v1.2.2 --dest runtime-assets/mhr` 准备。使用前必须分别检查两类资产条款并保留发行元数据。

## 导出与来源记录

项目包装工具 `tools/export_mhr_asset.py` 只会从精确固定的上游检出目录运行官方导出器，然后写入 JSON 来源记录，包含源码提交、命令、模式、输出大小、SHA-256 和结构审计结果。它不会把模型复制到 Web 应用，也不会批准再分发。

准备好 MHR 检出目录并下载/审查资产后，从 My-Digital-Life 仓库根目录运行该工具。具体参数以工具当前 `--help` 输出为准，并使用已固定的提交 SHA。导出成功不代表资产许可、浏览器显示或解剖质量验收通过。

## 重要限制

- 不得提交下载的模型权重或未经许可的生成 GLB。
- 上游源代码许可证不自动覆盖独立分发的模型资产。
- 导出工作台尚未在当前项目环境中实际执行；不能宣称导出流程已验证。
- 必须对导出文件进行结构审计、浏览器加载测试和人工视觉检查。