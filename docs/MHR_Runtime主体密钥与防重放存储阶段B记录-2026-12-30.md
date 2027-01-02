# MHR Runtime 主体、密钥版本与防重放存储阶段 B（首批）

## 本批实现

新增 Alembic 迁移 `0051_mhr_runtime_credentials`，并在 SQLAlchemy 模型中加入三张表：

1. `mhr_runtime_principals`：Runtime 服务主体，绑定单一 `entity_id + simulation_id + rig_id`，保存明确授权范围、状态、有效期与撤销原因。
2. `mhr_runtime_keys`：Runtime 密钥版本登记，按 `runtime_id + key_id` 唯一；只保存密钥 SHA-256 fingerprint，不保存明文密钥或 Base64 密钥。
3. `mhr_runtime_nonces`：已消费 nonce，数据库唯一约束为 `(runtime_id, nonce)`，另有过期索引与请求摘要，用于跨 worker 并发防重放。

数据库允许同一 Runtime 在轮换窗口内存在多个 key_id；撤销状态分别落在主体和密钥版本记录中。

## 安全边界

- 真实 HMAC 密钥仍须由部署 Secret / 环境密钥环提供；数据库 fingerprint 用于核对密钥版本，不可反推出密钥。
- 这批仅创建存储结构，不提供主体登记/撤销 API，也未接入请求验签器。
- nonce 表的唯一约束已具备，但当前还没有将 nonce 插入与姿态帧写入放入同一业务事务；不得宣称已启用防重放。
- 主体的 Life / Simulation / Rig 关联由外键分别约束；跨表三者一致性仍须在登记/认证服务中显式校验。
- 没有创建Runtime服务token，不绕过用户Bearer中间件，不改变现有姿态帧路由。
- MHR 动作执行继续 fail closed。

## 验证

新增迁移测试覆盖表结构、重复 nonce 拒绝、重复 key_id 拒绝、密钥轮换并存、密钥不以明文落库及状态约束。
当前 GitHub 文件操作环境不能直接运行本地 pytest；须以提交后 CI API Job 结果为准。
