# MHR Runtime 专用 HMAC 姿态帧接入阶段 C（第一批）

## 本批已实现

### 1. 独立请求入口

新增：

`POST /api/v1/mhr-runtime/{runtime_id}/frames`

仅这一条精确匹配的 POST 路由在 API Bearer 中间件中使用 Runtime HMAC 验证；其他 `/api/v1/**` 路由仍使用原有 Bearer + 用户会话认证。未知 Runtime 路径、其他 HTTP 方法不会获得中间件豁免。

请求头：
- `X-MHR-Runtime-ID`
- `X-MHR-Key-ID`
- `X-MHR-Timestamp`
- `X-MHR-Nonce`
- `X-MHR-Signature`

签名使用现有 `MDL-MHR-RUNTIME-REQUEST-V1` 规范，绑定 HTTP 方法、无 query 的路径、请求体 SHA-256、时间戳、nonce、Runtime ID 和 Key ID。请求仅接受 JSON，大小限制 320 KiB，时间戳窗口沿用 60 秒。

### 2. 认证与授权

服务端从环境变量 `MHR_RUNTIME_HMAC_KEYRING_JSON` 读取部署密钥，JSON 每项包含 `runtime_id`、`key_id`、`secret_base64`。密钥不通过请求体传输，也不写入数据库。

每次写入都检查：
- HMAC 签名和时间戳；
- 数据库 Runtime 主体 active 状态和有效期；
- 数据库密钥版本 active 状态和有效期；
- 部署密钥 SHA-256 指纹与数据库登记值一致；
- 必须具有 `pose_frame:write` scope；
- Life、Simulation、MHR Rig 绑定仍然存在且一致；
- Simulation 正在运行，且没有 running/paused 服务端动作检查点。

Runtime 主体不是用户、Life 所有者、审核员或管理员，不能调用动作计划执行权限。

### 3. nonce 防重放与事务一致性

- 使用数据库 `(runtime_id, nonce)` 唯一约束。
- nonce 插入通过 savepoint 处理并发唯一性冲突。
- nonce 消费与 MHR 姿态写入位于同一个外层数据库事务。
- 姿态写入失败、revision 冲突或事务回滚时，nonce 消费也回滚。
- nonce 至少保留 600 秒；成功的 Runtime 帧请求会顺带清理最多 100 条已过期 nonce。

### 4. 沙盒边界

成功响应显式返回：
- `runtime_ingestion: true`
- `execution_scope: sandbox_pose_input_only`
- `external_actuators_connected: false`

本入口仅接收和更新已登记 MHR Rig 的沙盒姿态帧，不执行身体动作、不连接外部致动器，也不解除 MHR 动作执行安全门。

## 新增测试

新增 `apps/api/tests/test_mhr_runtime_endpoint.py`：
- 无 Bearer 用户令牌情况下，Runtime HMAC 请求可独立进入专用认证路径；
- 正确签名可以写入姿态帧；
- 重放同一 nonce 返回冲突；
- 非法签名被拒绝，且不会消费 nonce。

扩展 `test_mhr_runtime_principals.py`：
- nonce 唯一性防重放；
- 调用方事务回滚时 nonce 不留存；
- 过期 nonce 清理不删除有效记录。

## 尚未完成 / 不得误报

- 尚未提供 Runtime 主体/密钥的受控管理 API 或部署 CLI；当前需由受控服务端流程登记数据库主体与密钥指纹。
- `MHR_RUNTIME_HMAC_KEYRING_JSON` 是部署环境注入配置，尚未接入专用 Secret Manager、自动轮换编排或密钥分发系统。
- 尚未建立独立 Runtime 生命周期审计事件表；当前撤销时间和原因保存在主体/密钥记录中。
- Runtime 路由尚未通过生产部署环境、多 worker PostgreSQL 并发压测和真实 Runtime 客户端验收。
- 可信 MHR 源模型/参考姿态/Rig/metadata 资产登记与服务端重新计算摘要仍未完成。
- 浏览器本地预览链路仍独立于此服务端 Runtime 入口。
- MHR 服务端动作执行继续 fail closed；本批没有签发动作执行凭证。

## CI 与验收

本记录提交后，以对应最新 PR head 的 GitHub Actions 结果为准。历史 CI 运行被后续提交取消，不代表本批代码通过。Windows 本机测试、真实人体视觉/动作质量验收仍待用户本机环境执行。
