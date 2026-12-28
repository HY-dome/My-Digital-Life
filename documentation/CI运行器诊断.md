# CI 运行器诊断记录

## 目的

区分源码测试失败与 GitHub Actions 作业在 Runner 分配前失败。只有作业真正开始执行步骤并产生可读日志，才能判断测试命令是否通过。

## 历史记录：2026-12-26 Runner 启动失败

当时最新相关运行编号为 `51920810314`。五个作业均未获得可用 Runner，`runner_id=0`、Runner 名称为空、`steps=0`，没有执行源码测试、构建或迁移命令。

**结论：测试结果未知。** 不能将这种情况报告为源码测试失败，也不能报告为测试通过。

## 排查步骤

1. 在仓库 GitHub Actions 页面打开对应工作流运行，检查每个作业详情。
2. 检查账户和仓库是否允许使用 GitHub-hosted runners，以及私有仓库 Actions 使用额度和计费资格。
3. 检查 GitHub Actions 服务状态。
4. Runner 恢复后，使用原有工作流配置重新运行，不得删除测试、跳过步骤或关闭检查来规避问题。
5. 保存实际作业步骤、日志、测试摘要和提交 SHA。
6. 只有必要作业执行完成且结果符合要求，才可更新验证状态。

## 记录规则

每次检查至少记录：运行编号、触发事件、提交 SHA、作业名称、作业结论、Runner ID、步骤数量、日志是否可读，以及测试是否实际执行。

若 Runner ID 为 0 且步骤为空，应记录为 Runner/作业启动层面的未验证状态，并继续调查，不得仅凭 GitHub UI 的红色失败标记推断源码错误。

## 身体动作安全校验后续记录

相关提交：

- `ae249550b174f05aff2f1ced363ce81815f5f40d`
- `8d8aec71138163778bf64235e2a1c8ffe81b1775`
- `9e1749d6bff7af69fbef51bfad21479823de82b8`
- `f18ed77a5cdcd28efe56522c250e039fd8be6902`

这些提交强化了身体动作安全门禁的数值、姿态版本和平衡观测校验，并增加回归测试。运行编号 `51920810314` 的五个作业仍在 Runner 分配前失败，回归测试没有执行，结果未知。安全门禁代码已提交，但不能宣称回归测试通过。

## 2026-12-26 后续数值安全回归

新增的身体控制链数值安全提交：

- `31ff9cceaff51d374f87ed0f55257e4319e8f737`
- `07edd6d96928828dd1ad95c92f73a3f225327dd5`
- `489890703b86b1613458d9586a9656313949b916`
- `ebb10ee1379181e338730fe7c723e0ed9faba7c4`
- `756cdc37c8a267b40fd5ec206c2dd3c48b5226bd`
- `16b6811cd035ede4dfc48e609574728094d8727d`
- `95b0d89ec424cb626cc99ca2391d71dd1cfb4b18`
- `27be3d9179adb9d45b3954606fa2c4b0fb0894c8`
- `00385322228e8297f43e3367b3c348382c55eacf`

本轮新增测试覆盖超大整数转换溢出、四元数范数溢出、几何力臂坐标/轴向量范围、布尔关节索引和身体控制/关节动力学时间步长。当前未检索到与最新测试提交关联的 push 工作流运行记录；测试没有执行证据，状态仍为未知。


## 最新 CI 检查（2026-12-26）

身体控制链数值安全提交后，GitHub Actions 新增运行：

- `51923952043`：五个作业均失败，所有作业 `runner_id=0`、Runner 名称为空、`steps=0`。
- `51923966494`：五个作业均失败，所有作业 `runner_id=0`、Runner 名称为空、`steps=0`。
- `51923999343`：五个作业均失败，所有作业 `runner_id=0`、Runner 名称为空、`steps=0`。

这些运行没有执行任何测试步骤，也没有提供可读测试日志。新增数值安全回归用例仍未验证；不能将作业失败归因于源码断言，也不能声称测试通过。


## 中文界面与配置改造后的 CI 结果（2026-12-26）

最新工作流运行编号：`51924537447`。五个作业（`api`、`web`、`containers`、`human-asset-audit`、`mhr-contract`）均以失败结束，但每个作业均显示 `runner_id=0`、Runner 名称为空、`steps=0`。因此本轮前端构建、API 测试、容器构建、人体资产审计和 MHR 契约检查都没有实际执行。界面中文化及最近身体控制链回归测试均未获得 CI 验证结果。


## 最终中文化提交的 CI 检查（2026-12-26）

针对最终检查提交 `f207863d12a0e62ce5936f6ae38bd430233c4a24` 的工作流运行编号为 `51924613126`。五个作业（Web、API、容器、人体资产审计、MHR 契约）均失败，且所有作业均为 `runner_id=0`、Runner 名称为空、`steps=0`。没有任何作业执行构建或测试命令，当前代码和界面改造的自动化验证状态仍未知。


## AI 核心注释中文化后的 CI 检查（2026-12-26）

工作流运行编号：`51925115224`。五个作业均失败，但所有作业的 `runner_id=0`、Runner 名称为空、`steps=0`。此次运行没有执行 API 测试、Web 构建、容器构建、人体资产审计或 MHR 契约检查。源码注释变更及前述身体控制链代码仍没有实际 CI 验证结果。


## 2026-12-26 Runner 恢复后的完整验证记录

此前记录的 Runner 分配前失败属于历史事件。后续完整工作流运行 `51931276443`（Run #1661）已实际分配 Runner 并完成全部六个作业，结论为 `completed / success`：`api`、`web`、`mhr-contract`、`human-asset-audit`、`python-dependency-audit` 和 `containers`。

- 对应提交：`37428cfebc956dc460192d382def939993b95ecf`
- API：340 项测试通过。
- Web：依赖审计、测试及生产构建通过。
- 容器：MHR 独立镜像构建、Compose 配置校验、服务构建启动和 Web/API HTTP smoke test 通过。
- 人体资产审计、MHR 契约和 Python 依赖审计通过；API Pillow 的单条 `CVE-2026-137940` 精确豁免仍需持续跟踪。

后续文档修订提交 `eccb891337d27ebe5a95f36dc1a09111612a515b` 对应运行 `51933195601`（Run #1663），检查时仍在执行中，最终结论待 GitHub Actions 完成后补录。历史失败记录保留用于故障追踪，但不得再将其描述为当前最新验证结果。


## 2026-12-27 最新 CI 运行记录

- 工作流运行：`52067236008`（Run #2064）。
- 对应分支/提交：`develop` / `a625f65c0e29ef5563492c598b1a6e653f95d370`。
- 运行最终状态：`completed / success`。
- 六个作业全部成功：`api`、`web`、`containers`、`human-asset-audit`、`mhr-contract`、`python-dependency-audit`。
- API、Web、容器和专项作业均已实际执行步骤，不属于 Runner ID 为 0 或 steps 为 0 的启动前失败。
- 该运行验证了最新肌肉路径表面审计提交。合成几何测试通过不代表真实人体资产或解剖路径验收。
- 这是截至 2026-12-27 当时的验证状态，已被 2026-12-28 后续 CI 运行取代；此前 Runner 分配失败记录仅作为历史故障保留。


## 2026-12-28 — 当前 Runner、历史失败与 Actions 运行环境更新

最近一次完整成功运行：52247602918，提交 1127a2f252b71d7f713f1e5d5749bdd0838d1f80，八个作业全部成功。实际结果包括 Web 100 个测试文件/540 项通过、API 437 项通过（1 条弃用警告）、人体工具审计 150 项通过、MHR 契约 44 项通过、MuJoCo 两组测试 3 项和 4 项通过，以及容器启动和代理 smoke test 成功。

对近期失败运行的日志复查表明，主要故障并非 Runner 未分配：

- 52247433514：审核面板的 TypeScript 可空值与文档类型收窄问题；后续提交 1127a2f 修复并通过完整 CI。
- 52245079742：审核文档解析器将未知 JSON 字段当作已知数组处理；后续修复后通过。
- 52244965939、52244826617：测试期望的错误消息与父级约束校验实际输出不一致；后续同步断言并通过。
- 52244646339：解析器动态字符串索引类型错误；后续类型修复并通过。
- 52237816556、52237753851、52237695580：审核 bundle 测试夹具未跟随函数签名及真实 127 关节约束更新；后续同步并通过。

容器作业中重复出现的 target web: npm run build 失败是同一 Web TypeScript 构建错误在 Docker 镜像构建阶段再次触发，不是另一个容器网络或 Docker 引擎故障。

为减少旧运行堆积和工具运行时弃用警告，工作流已升级到 actions/checkout@v7、actions/setup-node@v7、actions/setup-python@v7、docker/setup-buildx-action@v4，并将 Node 构建环境更新为 24；新增同一分支只保留最新运行的 concurrency 策略。维护提交 1f6bf10e4f471694d928b0d9a11cc3227c480b13 对应 Run 52248725024 已完成，八个作业全部成功。

当前 main 与 develop 的分叉显示 main 落后 8 个提交，但逐个检查后确认这 8 个提交形成的净文件变更为零：main 的 tree SHA 与共同祖先相同。因此不需要把这组撤回/回滚历史合并进 develop，亦不应为了清理数字而改写历史。

仓库管理遗留：main、develop 均未启用 branch protection，且没有 repository ruleset。读取分支保护端点返回权限拒绝，当前连接无法代替仓库管理员配置保护规则；应由仓库管理员启用 main PR 合并、要求 CI 检查、禁止 force-push/delete。Web 依赖锁文件遗留已解决：apps/web/package-lock.json 已提交，Web CI 改用 npm ci。


## 2026-12-28 — Web 锁文件与 Pillow 依赖安全复核

- Run 52251525516 对应 develop 提交 7b5568b33a54888c5ecc874f15811df80a7de1f3，九个 jobs 全部成功；该运行是锁文件写入作业的临时验证。
- Web 锁文件 commit 2024c52455c4e9b85ed93d051390e588863c6072，lockfileVersion 3。生成后已移除自动写入作业及 contents:write 权限，最终 CI 仅执行 npm ci；100 个测试文件、540 项测试通过，npm audit 未发现漏洞。
- Pillow 13.1.0 虽在上游安全公告中标记为修复版本，但截至 2026-12-28，CI PyPI 索引仅列出至 13.0.0。固定 13.1.0 的试验运行 52250809086 在 API 安装和 pip-audit 阶段失败，原因是包版本尚不可安装；已撤回该不可安装固定。
- 当前保留 Pillow 13.0.0 与单项 CVE-2026-137940 精确例外，新增 AST 静态测试禁止 API 应用调用 PIL.ImageMath。此为临时风险缓解而非补丁，计划 2027-01-15 复查，或在 13.1.0 可安装时立即升级并删除例外。
- 最新 API 测试 438 passed / 1 warning；人体工具 150 项；Web 540 项；MHR 契约 44 项；MuJoCo 两组测试 3 项和 4 项；容器镜像构建、Compose 启动、路由和 Nginx mock 代理均通过。


## 2026-12-28 — 最小权限工作流最终复验

- 已移除临时 web-lockfile 自动写入作业，避免常规 CI 持有仓库写权限；Web 作业只需读取仓库中的 package-lock.json 并运行 npm ci。
- 最终工作流 Run 52252958529 对应 develop 提交 d5b19d080d6221b9f1baf0fe379ab3d9f94cef9e，八个作业全部 success。
- API 438 passed / 1 warning；Web 100 个测试文件、540 项通过，npm audit 0 vulnerabilities；人体工具 150 项；MHR 契约 44 项；MuJoCo 两组测试 3 项和 4 项；Python 依赖审计除 Pillow 单项精确例外外无已知漏洞；容器构建、Compose 启动、Web/API smoke 和 Nginx mock 代理均通过。


## 分支保护管理员操作项

已新增 documentation/GitHub分支保护配置指南.md，按最新 Check Runs 列出 api、web、containers、windows-mhr-setup、mhr-contract、human-asset-audit、python-dependency-audit、mujoco-model-validation。当前连接没有仓库管理权限，无法启用规则；仓库管理员需按指南对 main 和 develop 应用 PR、required checks、禁止 force push/delete 和管理员绕过设置。



## 2026-12-28 — Docker 与 API 鉴权安全复验

- Docker 修复提交 812c7c3ead6f4cd3bc8e8488ba47e72c01451c1f：Web 镜像使用 package-lock.json + npm ci；API 容器使用 UID/GID 10001 非 root 用户。
- API 默认密钥修复提交 43c2070be9f00e700b163c137e6992911463a4b4：拒绝 .env.example 的公开 API_AUTH_TOKEN 占位符；普通 API、注册、登录三个入口均在未配置真实密钥时返回 503。
- 新增回归测试覆盖三个入口，API 439 项测试通过（1 条 Starlette/httpx 弃用警告）。
- CI Run 52255029790：八个作业全部成功。Web 100 个测试文件、540 项通过，npm audit 0 vulnerabilities；人体工具 150 项、MHR 契约 44 项、MuJoCo 模型验证 3+4 项；容器构建、Compose 启动、健康检查和 Nginx MHR mock 代理全部成功。
- Python 依赖审计的 API Pillow CVE-2026-137940 精确例外仍未解决，复查计划 2027-01-15 或修复版本进入可用索引时立即升级。
