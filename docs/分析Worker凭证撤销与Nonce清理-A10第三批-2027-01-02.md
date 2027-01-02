# 分析 Worker 凭证撤销与 nonce 清理（A10 第三批）

日期：2027-01-02

## 本批变更

- 增加 `revoke_analysis_worker_credential`：按 worker_id/key_id 锁定凭证，写入 revoked 状态和 revoked_at；重复撤销幂等，未知凭证失败关闭。函数不自行提交，调用方负责事务。
- 增加 `purge_expired_analysis_worker_nonces`：只删除 expires_at 严格早于当前 UTC 时间的 nonce；按过期时间与记录 ID 排序，限制单批 1–10000 条；不自行提交。
- 修正原测试名称：原“expiry_and_revocation”用例只覆盖过期，现明确命名为 expiry；新增独立撤销、幂等性、未知凭证和有界清理测试。

## 安全边界

- 这些是服务层原语，不是对外管理 API。尚未提供可信管理员身份认证/授权入口，不能让普通用户或 Worker 自助撤销/登记凭证。
- nonce 清理应由可信维护任务调用，并在同一数据库事务中提交。保留期仍由认证逻辑最少 600 秒约束。
- 不执行自动对象删除；本批只清理 nonce 数据库记录，不涉及产物文件存储。
- 尚未实现 Worker queued 任务领取、租约、心跳和恢复；上传 API 仍要求运行处于 running 状态。

## 验证状态

本批仅增加测试代码与实现，尚未由本地环境执行。必须等待 GitHub Actions API 测试 job 真实完成后再报告通过。
