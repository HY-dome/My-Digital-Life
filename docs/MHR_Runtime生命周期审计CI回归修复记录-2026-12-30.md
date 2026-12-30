# MHR Runtime 生命周期审计 CI 回归修复记录（2026-12-30）

## CI 暴露的问题

CI #3193（head `5f97e577eb97007fa412a7c64b79f6a43de7f383`）的 API 测试为 700 passed、4 failed。

失败归因：
1. Runtime HMAC端点测试fixture调用Runtime主体/密钥登记服务时，未提供新增的审计责任主体参数，导致3项端点测试在准备阶段抛出TypeError。
2. 密钥撤销审计事件断言按时间和action排序后取最后一条，实际取到的是主体登记事件，而非key_revoked事件；服务写入的撤销原因本身有传入审计记录。

## 修复

- Runtime端点测试fixture为主体登记和密钥登记明确提供 `system_provisioner` 类型及测试责任主体ID。
- 撤销原因断言按 `action == key_revoked` 精确选取事件，不依赖同一时间戳下不同事件的排序顺序。
- 未放宽生产服务的责任主体强制要求，也未改动生产撤销原因写入逻辑。

## 验证状态

修复提交已推送PR #15分支。该修复后的最新head需要新的完整GitHub Actions验证；CI #3193仍记录为失败，不得覆盖或改称成功。
Windows本机运行、真实Runtime客户端、生产PostgreSQL多worker验收尚未完成。
