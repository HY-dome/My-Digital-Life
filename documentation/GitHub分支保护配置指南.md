# GitHub 分支保护配置指南

## 当前状态（2026-12-28）

- `main` 与 `develop` 均未启用分支保护。
- 仓库当前没有启用的 repository ruleset。
- 当前 GitHub 连接可以读取仓库和工作流，但没有读取/修改分支保护所需的管理员权限，因此不能代替仓库管理员应用规则。
- `main` 保持稳定发布分支；`develop` 是持续开发分支。不得为了消除历史 ahead/behind 数字而改写提交历史。

## 必须启用的检查项

最新完整 CI 的 GitHub Check Runs 名称如下。配置 required status checks 时应选择这些精确名称，不要选择已移除的临时 `web-lockfile` 作业：

- `api`
- `web`
- `containers`
- `windows-mhr-setup`
- `mhr-contract`
- `human-asset-audit`
- `python-dependency-audit`
- `mujoco-model-validation`

## main 分支建议规则

在仓库 Settings 的 Branches / Rulesets 中为 `main` 创建保护规则：

1. 必须通过 Pull Request 才能合并。
2. 必须要求上述 8 个 CI 检查全部通过。
3. 要求分支在合并前与目标分支保持最新（Require branches to be up to date）。
4. 要求解决所有 PR 对话线程。
5. 启用管理员也必须遵守规则（Do not allow bypassing / enforce administrators）。
6. 禁止 force push 和删除分支。
7. 若只有单一维护者，可将必需审批数设为 0，但仍要求 PR 和全部 CI 检查；若有独立维护者，再设置至少 1 个审批。

## develop 分支建议规则

为 `develop` 设置与 `main` 相同的 8 项必需 CI 检查、分支最新状态、对话解决、管理员强制遵守、禁止 force push 和删除。建议同样要求 PR 合并；启用后，后续开发必须从 `develop` 创建短期功能分支，通过 PR 合并回 `develop`，不能再直接推送 `develop`。这样可避免未通过 CI 的提交进入开发主干。

## 启用后的开发流程

1. 从最新 `develop` 创建功能分支。
2. 在功能分支完成代码和中文文档修改。
3. 推送分支并创建目标为 `develop` 的 PR。
4. 等待 8 项 required checks 全部成功，解决所有审查对话。
5. 合并 PR；只有经过阶段验收的版本才创建目标为 `main` 的发布 PR。
6. 不使用 force push，不删除 `main` 或 `develop`。

## 验证

配置完成后，在 GitHub Settings 检查两条规则均处于 Active 状态；再创建一个测试 PR，确认缺少任一必需检查时无法合并。配置规则不等于代码 CI 成功，必须分别验证。

**注意：** 这份文件是建议配置和操作清单，不代表保护规则已经生效。需要仓库管理员使用有管理权限的 GitHub 账户执行。