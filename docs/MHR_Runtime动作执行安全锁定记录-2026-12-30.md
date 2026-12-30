# MHR Runtime 动作执行 fail-closed 门实施记录

日期：2026-12-30  
PR：#15  
分支：`feat/unified-mhr-retarget-authorization`  
本批代码提交：`888bf369f767636ec6c35a7d196a09ee92d60e96`

## 目标

在服务端签名凭证、可信资产摘要重算和撤销检查尚未完成时，不允许 MHR 转换 Rig 进入身体动作执行、继续或恢复流程；同时不破坏通用非 MHR 沙盒 Rig 的现有测试和演练路径。

## 实现

新增 `apps/api/app/ai/mhr_execution_authorization.py`：
- 根据 entity_id + rig_id 从数据库读取 Rig；
- Rig 不存在时拒绝；
- 对 `mhr_global_converted_v1` 明确 fail closed；
- 对非 MHR 的 `generic_local_v1` 保持原沙盒流程；
- 不把数据库 approved 状态、前端状态或用户提交摘要伪装成签名凭证。

在 `apps/api/app/main.py` 中接入：
- `execute_body_action_plan`
- `continue_body_action_plan`
- `resume_body_action_plan`

三条执行状态入口在改变动作执行状态或推进动作步骤前调用统一授权门。缺少凭证时返回 409，保持待执行/当前检查点，不将计划伪装为已执行。

新增 `apps/api/tests/test_mhr_execution_authorization.py`：
- MHR 转换 Rig 在无服务端签名凭证时拒绝；
- 通用沙盒 Rig 不受 MHR 专属授权门影响；
- 未知 Rig 拒绝。

## 当前边界

- 此处实现的是安全锁定，不是签名凭证系统。
- 所有 MHR 转换 Rig 的动作执行目前都会被拒绝，即使映射审核记录显示 approved。
- 只有完成可信资产登记、服务端签名、验签、公钥管理、凭证到期和撤销检查后，才可替换 fail-closed 占位实现。
- MHR Rig 姿态帧接收和读取仍是数据输入/回放路径，不等于动作执行；本批未将姿态导入误当成驱动器执行。
- 本批没有连接真实硬件，也没有开放外部执行器。

## 验证

- 代码和测试文件已通过 GitHub Contents API 写入；仍需 CI 运行确认。
- 不能仅凭测试文件存在声称测试通过。
- 之前的 PR CI Run #3147 仍在 pending；该 run 绑定的是前一代码提交，不覆盖本批新增代码。
