# MHR Runtime 主体与密钥生命周期审计记录（2026-12-30）

## 本批目标

为 Runtime 主体和 HMAC 密钥版本生命周期补上独立审计事件，使登记、密钥轮换登记和撤销动作与业务状态在同一数据库事务内提交或回滚。

## 已实施

### 1. 独立审计表与模型

新增模型 `MhrRuntimeAuditEventRecord`，数据库表：

- `mhr_runtime_audit_events`
- 事件ID、Runtime主体ID、可选key_id
- actor_type、actor_id
- action、reason、details、created_at
- Runtime+时间、责任主体+时间两个索引
- Runtime主体外键采用RESTRICT，防止删除主体时级联抹去其审计历史

允许的责任主体类型：
- `admin_operator`
- `system_provisioner`

允许的事件：
- `principal_registered`
- `principal_revoked`
- `key_registered`
- `key_revoked`

迁移：`0052_mhr_runtime_audit_events`，基于 `0051_mhr_runtime_credentials`。

### 2. 生命周期服务事务化审计

以下变更现在要求调用方显式提供责任主体类型和责任主体ID：
- Runtime主体登记
- Runtime密钥版本登记
- Runtime主体撤销
- Runtime密钥版本撤销

服务在写入主体/密钥状态后追加审计事件，但不自行commit。业务记录与审计事件共用调用方事务：
- 外层commit：两者一起持久化。
- 外层rollback：两者一起回滚。

责任主体参数会在业务记录变更前验证。审计事件不记录HMAC明文密钥，也不记录部署keyring中的secret；密钥登记事件只保留key_id和有效期等非密钥元数据。

### 3. 回归测试

新增/扩展测试覆盖：
- 主体登记、密钥登记、密钥撤销事件及责任主体。
- 主体撤销事件及admin_operator责任主体。
- 审计事件不包含HMAC明文secret。
- 业务状态回滚时审计事件同步回滚。
- 不支持的Runtime服务身份不能冒充admin_operator或system_provisioner。
- 迁移表、索引、责任主体约束与降级路径。

## 明确的安全边界

本批不是完整管理API，也没有把Runtime服务身份提升为管理员、生命所有者或映射审核员。

当前 `system_provisioner` 是受控部署/运维流程的责任主体标记；调用方必须提供可追溯的稳定ID。它不是密码学身份认证。下一阶段如建立管理API，必须把 `admin_operator` 绑定到独立认证的管理员主体，禁止直接信任请求体中的actor字段。

审计事件目前是应用层追加式记录：
- 生命周期服务只新增事件，不提供修改/删除事件的方法。
- 本迁移未建立数据库触发器或WORM存储，因此数据库高权限操作者仍可直接篡改/删除记录。
- 未实现外部不可变审计归档、签名链或独立审计系统。

## 尚未完成

1. 管理API/CLI：管理员认证、责任主体绑定、登记和撤销操作。
2. Secret Manager或等价部署密钥管理：keyring注入、轮换同步、回滚和撤销传播。
3. Runtime独立审计事件的外部归档、防篡改与保留策略。
4. 生产PostgreSQL多worker并发与事务测试；当前自动化测试主要使用SQLite。
5. 可信资产登记、模型/参考姿态/Rig/metadata服务端摘要重算。
6. 签名审核凭证及动作需求清单版本化。
7. MHR动作执行继续fail closed；本批不解锁真实动作执行。

## 验证状态

代码、模型、迁移、测试和本记录已提交PR #15分支。提交后必须等待最新GitHub Actions完整CI结果。尚未取得本机Windows运行或真实Runtime客户端验收证据。
