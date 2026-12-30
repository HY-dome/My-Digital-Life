# MHR Runtime 主体与密钥生命周期服务阶段 B（第二批）

## 本批实现

新增 `apps/api/app/ai/mhr_runtime_principals.py`，提供数据库服务函数：
- 登记 Runtime 主体，并强制绑定同一 Life / Simulation / MHR Rig；
- 当前只允许 `pose_frame:write`，禁止主体获得动作执行权限；
- 登记密钥版本，只存 SHA-256 指纹，不存明文密钥；
- 同一 Runtime 允许多个不同 key_id 并存，以支持轮换；
- 根据主体状态、主体有效期、密钥状态、密钥有效期、scope 和密钥指纹解析有效凭证；
- 独立撤销 Runtime 主体或密钥版本，保留撤销时间/原因。

新增测试覆盖跨 Life/Simulation/Rig 绑定拒绝、scope拒绝、密钥轮换、重复 key_id、指纹不匹配、过期、密钥撤销和主体撤销。

## 明确未接线

- 未新增 FastAPI 管理路由；登记/撤销服务函数目前仅供后续受控管理端点调用。
- 未从环境或 Secret Manager 读取真实密钥；调用方需传入内存中的密钥字节。
- 未实现 HMAC 请求头验签、nonce 原子消费或姿态帧事务集成。
- 未接入 Runtime 中间件豁免；现有用户 Bearer + owner 路由保持不变。
- 不得把当前服务函数称为已启用 Runtime 请求认证。
- MHR 服务端动作执行继续 fail closed。

## 验证状态

测试文件已加入；提交后等待 API pytest 与数据库迁移 CI。当前不能声称用户 Windows 本机验收完成。
