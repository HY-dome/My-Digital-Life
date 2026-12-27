# AI 模型路由设计

## 当前范围

API 包已包含供应商中立的请求/响应契约、显式任务路由、确定性模拟供应商，以及兼容 OpenAI 接口的 HTTP 适配器。可注册多个命名供应商实例，并将不同认知任务映射到指定供应商。

这只是适配器基础，不是已经运行的多智能体认知系统。目前没有公开 API 端点提供模型调用，没有配置真实外部模型，也没有在仓库中保存模型凭据。路由器尚未连接目标创建、记忆检索、规划或身体动作。

## 供应商配置

配置从服务端环境变量读取：

- `AI_PROVIDERS_JSON`：供应商 ID 和非机密配置。
- `AI_TASK_ROUTES_JSON`：任务到供应商 ID 的映射。
- `AI_DEFAULT_PROVIDER`：可选默认供应商。
- `AI_TIMEOUT_SECONDS`：请求超时，最大限制为 120 秒。
- 远程供应商通过 `api_key_env` 指定密钥环境变量；密钥本身只从该环境变量读取。

示例（使用本地 .env 或密钥管理器，绝不可提交真实密钥）：

```json
{
  "local": { "type": "mock", "response_text": "SIMULATED" },
  "reasoning": {
    "type": "openai_compatible",
    "base_url": "https://api.example.com/v1",
    "api_key_env": "REASONING_API_KEY"
  }
}
```

任务路由示例：

```json
{
  "planning": "reasoning",
  "reflection": "local",
  "memory_summarization": "reasoning"
}
```

默认配置使用模拟供应商，不发起网络请求。远程供应商必须使用 HTTPS；只有回环地址/本地推理服务允许使用普通 HTTP。拒绝在 URL 中嵌入凭据。HTTP 错误响应正文和密钥不会复制到抛出的错误消息中。

## 稳定接口

- `ChatMessage`：角色受限的消息内容。
- `ModelRequest`：限制消息数量、模型标识、温度、Token 上限及可选请求 ID。
- `ModelResponse`：供应商/模型身份、文本、结束原因、用量和请求 ID。
- `ModelProvider`：异步供应商协议。
- `ModelRouter`：显式任务映射，不进行隐藏式供应商回退。
- `MockProvider`：离线确定性测试。
- `OpenAICompatibleProvider`：兼容 Chat Completions 的传输适配器。

## 认知智能体

路由器支持五类内部提案角色：感知、记忆、规划、安全和反思。每个角色接收明确的目标/上下文，并必须返回经过校验的 JSON 提案。协调器可按有界顺序运行不同角色，并将前序提案传给后续角色。所有提案都需要人工审核，且禁止副作用。

## 安全与集成边界

当前 API 尚未建立完整身份认证和用量控制，因此本里程碑不会增加公开模型调用端点，以免泄露供应商凭据或造成不可控费用。身份认证、实体级授权、请求预算、审计日志及提示词/数据处理策略完成前，模型调用仅作为内部服务能力。

供应商错误会被规范化处理，不回显 API 密钥或原始上游响应正文。模型响应不得直接触发身体运动或外部副作用。未来智能体必须返回类型化提案，并经过确定性校验及 PAUSE/STOP 安全门禁。

## 验证状态

单元测试覆盖模拟路由、命名供应商、缺失路由、无效远程 URL/密钥配置、OpenAI 兼容请求/响应映射和安全错误处理。测试代码已提交，但仍需要可用 CI Runner 实际执行。