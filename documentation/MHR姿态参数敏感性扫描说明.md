# MHR 姿态参数敏感性扫描说明

## 用途与边界

`tools/export_mhr_pose_sensitivity.py` 使用已经加载真实 MHR v1.2.2 权重的 Runtime，对 204 个姿态参数逐一执行单变量有限差分实验。每次实验比较同一身份、同一表情和同一基线下的两次真实模型推理，记录参数变化引起的 127 关节变换差异和网格顶点位移。

该工具只证明“模型输出对参数扰动产生了什么数值响应”，不证明参数的解剖语义、肌肉因果、动作含义、平衡、接触、人体生理准确性或现实世界安全性。结果中的 `model_response_only_not_anatomical_validation` 等级不得改写为“动作验证通过”。

## 前置条件

- Windows 11 本地已安装 Docker Desktop，且用户已按上游许可要求自行取得 MHR v1.2.2 LOD 1 资产。
- 模型文件放在仓库根目录 `runtime-assets/mhr/assets`，至少包含 `rig.npz`、`lod1.npz` 和上游 `LICENSE.txt`。
- 已按项目固定依赖构建 MHR Runtime，服务 `127.0.0.1:8892` 的 `/health` 返回 `{"status":"ready"}`。
- 本工具不会下载模型、修改模型资产或把权重写入 Git。

## PowerShell 操作

在仓库根目录执行：

```powershell
docker compose --profile mhr up --build -d mhr-runtime
Invoke-RestMethod http://127.0.0.1:8892/health
```

先用少量参数确认连接与结果契约：

```powershell
python tools/export_mhr_pose_sensitivity.py --parameter-index 0 --parameter-index 1
```

完整扫描：

```powershell
python tools/export_mhr_pose_sensitivity.py
```

也可以用 `--limit 3` 做前 3 项小规模试跑，或用多个 `--parameter-index` 精确选择参数。默认最大扰动幅度为 0.05，可用 `--max-delta` 调整，但必须大于 0 且小于 1。

## 输出

默认输出到仓库同级目录 `My-Digital-Life-本地全面验收交付/MHR姿态参数敏感性`：

- `MHR姿态参数敏感性报告.json`：完整原始响应、参数元数据、关节差异、网格位移、限制说明和汇总。
- `MHR姿态参数敏感性汇总.csv`：可用 Excel 打开的摘要表，含关节索引/名称、平移、旋转、缩放差异和网格位移指标。

报告记录 Runtime 元数据规范化摘要 SHA-256，便于确认不同扫描是否使用同一份参数元数据。参数没有资产声明边界、边界固定或可用扰动不足时会跳过，不会猜测或外推范围。单项请求失败会保留错误继续扫描，最终失败数非零时程序以非零退出码结束，但仍保存已获得的报告。

## 数据复核要求

- 确认 JSON 中 204 项索引连续、名称唯一，扫描成功/跳过/失败数量与 CSV 一致。
- 对照每项参数的资产 min/max、实际 delta、基线值和扰动后值。
- 检查关节索引必须落在 0–126，且每项关节响应的索引和名称不重复。
- 检查 RMS 位移不大于最大位移，单位均为米。
- 将 Runtime 的线性参数影响矩阵与真实模型有限差分结果分开保存；前者是模型参数变换通道元数据，后者是两次模型推理的数值差。
- 不根据关节名称自动生成医学解剖映射。127 关节解剖映射仍需人工审核和独立证据。
- 真实资产扫描必须在用户本地执行；CI FakeMHR 测试只验证代码契约，不能替代真实权重扫描。
