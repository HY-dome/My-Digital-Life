# MHR Runtime 来源认证与防重放协议设计（ADR，2026-12-30）

## 状态

- 状态：设计基线，尚未实现、尚未部署。
- 对应 PR：[#15](https://github.com/HY-dome/My-Digital-Life/pull/15)，保持 Draft。
- 设计依据提交：`5f73b846a4498999fd7b5cc1347c0b6eef3d39b0`。
- 本文不授予任何 MHR Rig 动作执行权限，也不改变当前姿态帧 API 的认证行为。

## 1. 现有接口边界

目前存在一个已登录生命所有者写入姿态帧的接口：

`POST /api/v1/life/{entity_id}/simulations/{simulation_id}/mhr-rigs/{rig_id}/frames`

它由 API 全局 Bearer 中间件保护，再由生命所有者检查授权。其语义是“所有者提交一个沙盒姿态输入”，不是“可信 MHR Runtime 服务提交推理帧”。

不得直接把现有接口改成只接受 Runtime 凭证，否则会破坏所有者手动姿态输入和现有集成测试。Runtime 服务写入应新增独立路由与服务主体身份，两个入口共享底层姿态校验和 Revision 机制，但来源语义、权限和审计必须分开。

## 2. 目标与非目标

目标：
- 认证 API 请求确实由已登记的 MHR Runtime 服务主体发出。
- 将服务主体权限限制到明确的 Life、simulation、Rig、模型/资产版本和操作范围。
- 对请求正文做端到端完整性验证。
- 防止签名请求被重复提交。
- 具备密钥轮换、撤销、过期和审计能力。
- 失败时拒绝写入，不回退到管理员 Bearer 或匿名来源。

非目标：
- 不把 Runtime 身份等同于生命所有者或人工审核员。
- 不把签名成功等同于人体动作语义正确。
- 不把 Runtime 帧写入等同于动作计划获准执行。
- 不授权外部硬件致动器。
- 不改变浏览器本地预览链路。

## 3. 推荐协议：每个服务主体独立 HMAC-SHA256

### 请求头

专用 Runtime 帧写入路由必须包含：

- `X-MDL-Runtime-Id`：登记的 Runtime 主体 ID。
- `X-MDL-Key-Id`：主体当前或仍在轮换宽限期内的密钥版本 ID。
- `X-MDL-Timestamp`：Unix 秒时间戳，十进制整数。
- `X-MDL-Nonce`：每个请求唯一的随机 nonce，建议至少 128 bit 随机熵，Base64URL 编码。
- `X-MDL-Signature`：HMAC-SHA256 的 Base64URL 编码结果。

禁止在浏览器代码、静态网页包、仓库、日志或 API 响应中暴露共享密钥。

### 规范化签名消息

严格使用 UTF-8，换行符为单个 LF，字段不允许换行。路径必须是服务端路由实际匹配的规范路径，不含 query string；如未来需要 query 参数，必须另行定义规范化规则，不能自行拼接。

```text
MDL-MHR-RUNTIME-REQUEST-V1
{UPPERCASE_METHOD}
{CANONICAL_PATH}
{LOWERCASE_HEX_SHA256_OF_RAW_BODY}
{TIMESTAMP_DECIMAL}
{NONCE}
{RUNTIME_ID}
{KEY_ID}
```

签名：

```text
Base64URL_NoPadding(HMAC-SHA256(secret_key, UTF8(canonical_message)))
```

API 必须对收到的原始 HTTP body 字节计算 SHA-256，不能对 Pydantic 解析后重新序列化的 JSON 签名，以免键顺序、浮点格式或空白规范化产生歧义。验签必须使用常量时间比较。

### 时间与重放窗口

- 默认允许时钟偏差：服务端当前 UTC 时间前后 60 秒。
- 时间戳超窗：拒绝，HTTP 401。
- nonce 长度/字符集不合法：拒绝，HTTP 401。
- 验签成功后，在同一个数据库事务内写入 nonce 消费记录并执行姿态 Revision 更新。
- 对 `(runtime_id, nonce)` 建立数据库唯一约束；并发重复请求由唯一约束兜底，返回 HTTP 409。
- nonce 保留时间至少覆盖允许时间窗口、最大请求处理时间和安全余量；建议保留 10 分钟。清理任务只能删除已超过保留期的记录。
- 不能仅用进程内 Set、Redis 非持久缓存或内存锁防重放，因为多 worker/重启会失效。

## 4. 服务主体与授权范围

新增持久化 Runtime 主体登记，最少包含：

- `runtime_id`、显示名称、启用状态；
- `key_id`、密钥材料的安全引用（不得明文保存到业务表）；
- `not_before`、`expires_at`、撤销时间和轮换状态；
- 允许的 `entity_id`、`simulation_id`、`rig_id` 范围；
- 允许的模型家族、模型版本、资产摘要和 Rig revision；
- 允许的操作范围（初期仅 `pose_frame:write`）；
- 创建者、审批者、原因、审计时间。

运行时主体不得自动继承管理员权限。默认拒绝未登记主体、已禁用主体、过期/撤销密钥、范围不匹配或资产版本不匹配的请求。运行时主体不得注册新的 Rig、决定映射审核、签发审核凭证或调用动作执行接口。

密钥存储优先使用部署环境的 Secret Manager；本地开发可使用不提交的环境变量文件。若环境只支持环境变量，需限制文件权限、容器可见范围、日志输出和备份，并定义轮换步骤。业务数据库仅存密钥版本元数据与安全引用；如必须存加密密钥，必须先有独立主密钥管理方案，不能把解密密钥放在同一数据库。

## 5. API 中间件与路由设计

现有全局 `API_AUTH_TOKEN` Bearer 中间件对所有 `/api/v1/*` 路由执行部署级保护。新增 Runtime 专用路由需要明确选择以下一种策略：

A. 推荐：只对精确匹配的 Runtime 专用路由跳过用户 Bearer 中间件，随后由该路由的 HMAC 主体验证器独立认证。不得用宽泛前缀豁免。验证器必须在解析/使用请求数据前读取受限大小的原始 body、验签、校验主体范围并消费 nonce。

B. 过渡方案：同时要求 API Bearer 与 Runtime HMAC。它保留部署级门槛，但会让 Runtime 持有全局 API token，扩大凭证泄露影响面，不推荐作为长期架构。

无论选择哪种策略，现有用户姿态帧路由继续使用 Bearer + owner 检查；不允许 Runtime HMAC 路由隐式接受用户 token 或管理员 token 作为替代。

## 6. 数据库与事务边界

至少需要两个持久化概念：

1. Runtime 主体/密钥版本/授权范围登记表。
2. Runtime nonce 消费表，唯一键为 `(runtime_id, nonce)`，并有 `expires_at` 索引。

如果运行时主体授权范围允许按 Rig 细分，应将范围保存为规范化关联记录或受严格 schema 校验的不可变 JSON 文档，并对授权变更追加审计事件。

姿态帧写入的一个事务必须按顺序完成：
1. 读取原始请求 body 并验证大小。
2. 读取服务主体与 key_id 状态，校验权限范围。
3. 校验 timestamp 与 HMAC。
4. 锁定 Life、Simulation、Rig 并核对其归属和版本。
5. 插入 nonce 消费记录。
6. 检查无 running/paused 的服务端 BodyActionPlan。
7. 校验 skeleton 与 Rig rest pose/层级约束。
8. 用 expected_revision 写入姿态帧。
9. 写入 Runtime 来源审计事件。
10. 单一事务提交。

任一步失败都回滚 nonce 消费和姿态写入。并发重放由唯一约束拒绝。需要在目标 PostgreSQL 与 SQLite 测试后确认锁语义；不能假设 SQLite 的 `with_for_update` 等同 PostgreSQL 行锁。

## 7. 资产版本绑定

签名消息本身只证明消息来自持有密钥的主体，不能证明该主体使用了正确的模型资产。

服务端在接受 Runtime 帧前还必须读取服务端登记的可信资产记录，并将以下值绑定到主体授权：
- 模型家族与模型版本；
- 源模型字节摘要；
- 源参考姿态摘要；
- MHR Runtime 构建/协议版本；
- 目标 Rig 结构与 rest-pose 摘要；
- 映射审核记录 ID、revision 与审核凭证状态（如果该帧需要使用映射结果）。

客户端自报 SHA-256 只能用于比对，不能成为可信摘要来源。摘要必须由服务端从不可变受控资产对象读回原始字节后计算。

## 8. 审计、轮换与撤销

- 每次成功/拒绝的 Runtime 请求记录 runtime_id、key_id、Life/Simulation/Rig、时间戳、nonce 摘要、body 摘要、结果和拒绝原因代码。
- 不记录签名原文、密钥或完整敏感姿态正文。
- 轮换时允许短暂并行有效的旧/新 key_id；过渡期结束后撤销旧 key。
- 撤销必须在每次请求时在线检查；不能只依赖长效 JWT 中的旧状态。
- Runtime 主体禁用或撤销后立即拒绝新请求。
- 审计事件必须可追溯但不允许普通 Runtime 主体自行修改或删除。

## 9. 必须覆盖的负向测试

- 缺失任一请求头；
- 未知 runtime_id / key_id；
- 未启用、已过期、已撤销主体或密钥；
- 错误签名、签名长度错误、Base64URL 非法；
- 原始 body 任意字节被篡改；
- method/path/runtime_id/key_id 被替换；
- timestamp 过期、超前、格式错误；
- nonce 为空、格式错误、重复；
- 两个并发相同 nonce 请求只能一个成功；
- Runtime 主体跨 Life、Simulation、Rig 越权；
- Rig/模型/资产 revision 与主体授权不一致；
- ownerless Life 未显式绑定 Runtime 主体时拒绝；
- Runtime 主体尝试注册 Rig、审核映射或执行动作计划；
- Runtime 写帧与 running/paused 服务端动作计划并发；
- Revision 冲突；
- 数据库事务失败时 nonce 不得被错误消费，姿态不得部分写入；
- 轮换宽限期内旧/新 key 按策略工作，宽限期结束后旧 key 被拒绝。

## 10. 分阶段实施门槛

阶段 A：只实现协议纯函数、配置解析、签名向量和负向单元测试，不接入任何路由。验证 canonical message 跨 Python/Runtime 客户端一致。

阶段 B：新增数据库模型和迁移、Runtime 主体登记/撤销管理 API、nonce 持久化与事务测试。管理操作需独立管理员身份和审计。

阶段 C：新增精确的 Runtime 专用姿态帧路由与中间件白名单；保留旧用户路由。完成 SQLite/PostgreSQL 并发和失败回滚测试。

阶段 D：Runtime 客户端签名、密钥注入、Docker Compose Secret 配置、轮换和撤销演练。

阶段 E：受控资产登记、服务端摘要重算和审核凭证绑定。

在 A-E 完成并经过部署环境验收前：
- 现有所有者姿态输入只能标记为 owner-submitted sandbox pose。
- 不得标记为 trusted-runtime frame。
- MHR 服务端动作执行继续 fail closed。
- 不得连接真实外部执行器。

## 11. 选型说明

初期选 HMAC-SHA256，是因为 API 与 Runtime 都是受控服务，使用 Python 标准库即可完成，避免在尚未有签名依赖、密钥管理与锁文件流程时先引入额外密码学包。代价是每个验证端都必须持有共享密钥，密钥泄露影响范围需要通过每个 Runtime 独立密钥和严格授权范围控制。

若未来出现第三方 Runtime、多租户签发或需要离线公钥验证，再考虑 Ed25519：签发服务独占私钥，Runtime/API 验证端仅持公钥。无论算法如何变化，密钥轮换、撤销、nonce 持久化、范围绑定和资产可信根都不能省略。

## 12. 当前阻塞与真实状态

- 本 ADR 已完成设计，尚未写入代码。
- 当前没有 Runtime 服务主体表、密钥版本表或 nonce 消费表。
- 当前没有 Runtime 凭证管理 API。
- 当前 MHR Runtime 未持有 API 服务身份凭证。
- 当前 `/api/v1/deform` 本机推理端点没有服务认证；其 loopback 绑定仅限制网络暴露范围。
- 当前用户姿态帧 API 仍是用户 Bearer + owner 校验。
- 未在本机或部署环境进行密钥轮换、重放、并发与故障注入测试。
- 本协议不代表人体动作质量验收或外部执行器授权。
