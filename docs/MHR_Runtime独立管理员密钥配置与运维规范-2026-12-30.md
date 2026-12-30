# MHR Runtime 独立管理员密钥配置与运维规范

## 1. 目的与安全边界

MHR Runtime 生命周期管理必须使用独立的管理员 Bearer 令牌，并将令牌映射到稳定的 `operator_id`。该身份用于主体/密钥登记、撤销等操作的审计责任归属。

本配置与以下凭证严格隔离：

- `API_AUTH_TOKEN`：现有 API 管理/部署级共享令牌，不代表可审计的个人操作员身份。
- `MHR_RUNTIME_HMAC_KEYRING_JSON`：Runtime 请求签名密钥，不是管理员登录凭证。
- 用户会话 Bearer：代表 Life 所有者或普通用户，不是 Runtime 管理员身份。

不得将 `API_AUTH_TOKEN` 自动回退为 Runtime 管理员凭证。管理员认证配置缺失或非法时必须 fail closed；管理接口应在配置缺失时返回 503，在令牌缺失、格式错误或不匹配时返回 401。

当前 PR 分支已实现独立管理员密钥指纹解析与身份识别纯函数（`mhr_runtime_admin_auth.py`），并已接入四个 Runtime 生命周期管理路由。PR #15 仍为 Draft，尚未合并；生产环境 Secret Manager 接入尚未完成。

## 2. 配置格式

环境变量名称：

`MHR_RUNTIME_ADMIN_KEYRING_JSON`

值为 JSON 数组，每个条目必须且只能包含：

- `operator_id`：稳定、可审计的操作员标识，1–128字符。
- `token_sha256`：管理员令牌UTF-8字节的 SHA-256 小写十六进制摘要，64字符。

示例结构（摘要仅为占位值，不能直接用于生产）：

```json
[
  {
    "operator_id": "ops-primary",
    "token_sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
  },
  {
    "operator_id": "ops-backup",
    "token_sha256": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
  }
]
```

配置限制：1–32个操作员；操作员ID和令牌摘要均不得重复；未知字段一律拒绝；整个配置不得超过16KiB。令牌明文不得写入仓库、数据库、日志、工单或部署清单。

## 3. 在受控环境生成管理员令牌

在可信运维终端执行以下 Python 代码。令牌只在生成终端显示一次；应通过组织批准的密码管理器/Secret Manager安全交付给对应操作员。服务端环境变量只配置摘要，不配置令牌明文。

```python
import hashlib
import json
import secrets

token = secrets.token_urlsafe(48)
operator_id = "ops-primary"
entry = {
    "operator_id": operator_id,
    "token_sha256": hashlib.sha256(token.encode("utf-8")).hexdigest(),
}
print("请立即安全保存此管理员令牌（仅显示一次）：")
print(token)
print("将以下摘要配置到 API 服务环境变量：")
print(json.dumps([entry], separators=(",", ":")))
```

不要把上述输出粘贴到 GitHub issue、PR评论、聊天记录或代码仓库。不要在生产日志中打印环境变量。

## 4. 注入、启动与失败策略

1. 使用部署平台的 Secret/Environment 管理能力注入 `MHR_RUNTIME_ADMIN_KEYRING_JSON`。
2. 仅向需要执行 Runtime 生命周期管理的 API 实例提供该配置。
3. 重启/滚动更新后，检查服务启动与健康状态；不要通过放宽认证或回退到共享API令牌来绕过配置错误。
4. 缺失、JSON非法、条目字段不符、摘要格式错误或重复身份均应拒绝启用管理功能。
5. 日志只记录认证结果类别和可审计的 `operator_id`；不得记录 Authorization 请求头、令牌或完整 keyring。

管理路由已接入并通过 API CI 回归；生产环境的 Secret Manager 注入、轮换传播和多实例配置一致性仍需部署平台实现。

## 5. 轮换与撤销

推荐采用短暂双令牌并存的轮换流程：

1. 为新操作员令牌生成新的随机令牌和 SHA-256 摘要。
2. 将新摘要加入 Secret Manager 中的 keyring，保留旧摘要。
3. 滚动更新 API 服务，确认新令牌可认证并解析为预期的稳定操作员ID。
4. 将新令牌安全交付给操作员，确认使用新令牌完成受控验证。
5. 从 keyring 删除旧摘要并再次滚动更新。
6. 记录轮换责任人、时间、变更单和回滚结果；不记录令牌明文。

紧急撤销时，先从部署 keyring 移除对应摘要并使所有API实例完成配置刷新，再调查是否需要撤销相关Runtime主体/密钥。不能只修改单个实例而让其他实例继续接受旧令牌。

同一操作员正常轮换令牌时，建议保持 `operator_id` 不变；人员离职或权限转移时应撤销旧操作员身份并分配新的操作员ID，保留审计历史。

## 6. Runtime HMAC 密钥的独立运维

`MHR_RUNTIME_HMAC_KEYRING_JSON` 是另一套密钥体系，服务于 Runtime 对姿态帧请求签名。数据库只保存密钥 SHA-256 指纹，运行时从部署环境读取密钥并与数据库指纹核对。

Runtime HMAC 密钥轮换应使用新的 `key_id`，允许短期新旧版本并存；先安全部署新密钥，再登记数据库指纹，确认新版本工作后撤销旧版本。请求体、管理请求和响应均不得暴露 HMAC secret。

当前尚无 Secret Manager 自动同步、自动轮换或跨实例撤销传播实现，必须由受控部署流程完成并保留审计记录。

## 7. 管理操作必须具备双重授权

独立管理员身份只证明“谁在执行运维操作”，不代表该操作员自动获得任意用户 Life 的数据写入权。

任何为某个 Life 登记 Runtime 主体、密钥或修改其姿态输入授权的管理流程，都必须同时满足：

- 独立管理员令牌认证，服务端解析 `operator_id`，客户端不得提交或覆盖审计actor；
- Life 所有者通过独立用户会话明确授权，服务端从已验证会话解析用户ID，并与 `Life.owner_user_id` 精确匹配；
- Runtime principal绑定的 Life、Simulation、Rig由服务端数据库重新读取并验证关联；
- scopes严格限制为 `pose_frame:write`，不得扩展为动作执行、硬件控制或映射审核权限；
- 管理变更与生命周期审计事件在同一数据库事务内提交或回滚。

不得信任请求体中的 `owner_user_id`、`actor_id`、Life归属声明或客户端自报的审核状态。对 ownerless Life，必须先定义显式迁移/服务主体授权策略，不得将其视为默认允许。

## 8. 已接入的管理接口与双重认证

当前 PR 分支已接入以下管理路由（仍处于 Draft，尚未合并）：

| 方法 | 路由 | 用途 |
|---|---|---|
| POST | `/api/v1/mhr-runtime-admin/lives/{entity_id}/principals` | 登记绑定 Life / Simulation / Rig 的 Runtime 主体 |
| POST | `/api/v1/mhr-runtime-admin/lives/{entity_id}/principals/{runtime_id}/keys` | 从服务端 HMAC keyring 登记密钥指纹 |
| POST | `/api/v1/mhr-runtime-admin/lives/{entity_id}/principals/{runtime_id}/revoke` | 撤销 Runtime 主体 |
| POST | `/api/v1/mhr-runtime-admin/lives/{entity_id}/principals/{runtime_id}/keys/{key_id}/revoke` | 撤销单个密钥版本 |

每个请求必须同时提供两种身份，且均不可由请求体替代：

- `Authorization: Bearer <Life 所有者用户会话>`：由现有用户认证中间件验证，必须是该 Life 的实际所有者。
- `X-MHR-Runtime-Admin-Authorization: Bearer <独立管理员令牌>`：由 `MHR_RUNTIME_ADMIN_KEYRING_JSON` 验证，服务端解析 `operator_id` 作为审计责任人。

管理员认证配置缺失/非法返回 503；管理员令牌缺失/无效返回 401；非所有者或 ownerless Life 返回 403。管理请求体上限 8 KiB。管理接口不接受客户端传入的 `actor_id` 或 `owner_user_id`。

主体登记的 `runtime_id` 由服务端生成，scope仅允许 `pose_frame:write`。密钥登记请求只提交 `key_id`；服务端从 `MHR_RUNTIME_HMAC_KEYRING_JSON` 读取对应密钥，计算并保存指纹，响应不返回 HMAC 明文密钥。主体、密钥变更与审计事件在同一数据库事务中提交。

**调用方必须使用 HTTPS**，并确保反向代理、APM、访问日志和错误追踪不会记录 `X-MHR-Runtime-Admin-Authorization`、`Authorization` 或完整密钥配置。不要将管理员令牌放入 URL、请求体、浏览器持久化存储或前端代码。

## 9. 尚未实现或尚未完成生产验收的事项

- Life 所有者显式 consent grant / 短期授权凭证；当前采用每次管理请求均需所有者 Bearer 会话与独立管理员令牌双重认证。
- ownerless Life 的历史数据迁移与显式服务主体授权策略；当前管理接口一律拒绝 ownerless Life。
- Secret Manager 自动注入、自动轮换、撤销传播、多实例配置一致性和灾难恢复演练；当前从 API 进程环境读取配置。
- Runtime 生命周期审计事件的外部不可变归档与独立防篡改验证；当前数据库服务层只追加，但数据库高权限主体仍可篡改。
- 可信模型/参考姿态/Rig/metadata 资产库、不可变版本引用及服务端摘要重算。
- 映射审核签名凭证、动作需求清单版本绑定与完整撤销检查。
- 生产 PostgreSQL 多 worker 并发、防重放压力测试及真实 Runtime 客户端端到端验收。

在上述事项完成并通过测试前，MHR 动作执行保持 fail closed；当前管理接口只允许登记姿态输入 Runtime 身份，不授予动作执行、硬件控制或生产执行权限。
