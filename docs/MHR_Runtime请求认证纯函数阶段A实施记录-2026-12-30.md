# MHR Runtime 请求认证纯函数阶段 A 实施记录（2026-12-30）

## 本次实现

新增：
- `apps/api/app/ai/mhr_runtime_request_auth.py`
- `apps/api/tests/test_mhr_runtime_request_auth.py`

实现范围：
- 规范化 `MDL-MHR-RUNTIME-REQUEST-V1` 签名消息；
- 原始请求正文 SHA-256 摘要字段格式校验；
- HMAC-SHA256 签名生成与常量时间比较验签；
- Base64URL 无填充签名与 nonce 格式校验；
- nonce 解码后至少 16 字节；
- Unix 秒时间戳规范格式与默认 ±60 秒窗口校验；
- Runtime ID / Key ID 字符集校验；
- `MHR_RUNTIME_HMAC_KEYRING_JSON` 对应的 JSON keyring 解析，要求每个密钥至少 32 字节；
- 固定跨实现签名向量及篡改、时间窗、编码、短密钥、重复 keyring 项等负向测试。

## 明确未实现

本阶段仅为无副作用纯函数，不表示 Runtime 来源认证已经接入系统：
- 未修改 FastAPI 中间件或任何 API 路由；
- 未创建 Runtime 主体、密钥版本或 nonce 数据库表；
- 未实现 nonce 持久化、并发防重放和事务回滚；
- 未实现 Runtime 主体范围授权、密钥撤销/轮换管理 API；
- 未实现 Runtime 客户端、Docker Secret 或部署配置；
- 未实现可信资产登记和服务端摘要重算；
- 未改变现有用户 Bearer + owner 姿态输入；
- MHR 服务端动作执行继续 fail closed。

## 配置格式（仅供后续阶段接线）

环境变量名预留为 `MHR_RUNTIME_HMAC_KEYRING_JSON`。值为 JSON 数组，每项严格包含：
`runtime_id`、`key_id`、`secret_base64`。
密钥使用标准 Base64，解码后至少 32 字节。不得将真实密钥提交到仓库、文档、日志或客户端代码。当前纯函数不会自动读取环境变量，也不会自动加载配置。

## 验证状态

- 已编写固定签名向量和负向单元测试。
- 当前 ChatGPT GitHub 文件操作环境不能运行仓库内 pytest；本次未声称本机测试通过。
- 文件提交后需以 PR CI 的 API job 作为自动化执行证据。
- 即使阶段 A CI 通过，也只验证协议纯函数，不代表路由认证、防重放数据库或真实 Runtime 部署验收完成。
