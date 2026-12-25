# AI model routing foundation

## Current scope

The API package now contains provider-neutral request/response contracts, an explicit task router, a deterministic mock provider, and an OpenAI-compatible HTTP adapter. Multiple named provider instances can be registered and mapped to cognitive tasks.

This is an adapter foundation, not a running multi-agent cognition system. No API endpoint currently exposes model calls, no external model has been configured, and no model credentials are stored in the repository. The router is not yet connected to goal creation, memory retrieval, planning, or body actions.

## Provider configuration

Configuration is read from server environment variables:

- `AI_PROVIDERS_JSON`: provider IDs and non-secret configuration.
- `AI_TASK_ROUTES_JSON`: task-to-provider ID mapping.
- `AI_DEFAULT_PROVIDER`: optional default provider.
- `AI_TIMEOUT_SECONDS`: request timeout, bounded to 120 seconds.
- Each remote provider names an API-key environment variable using `api_key_env`; the secret itself is read from that environment variable.

Example (use a local .env file or secret manager; never commit real keys):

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

Task routing example:

```json
{
  "planning": "reasoning",
  "reflection": "local",
  "memory_summarization": "reasoning"
}
```

The default configuration uses a mock provider and makes no network request. Remote providers require HTTPS. Plain HTTP is accepted only for loopback/local inference servers. Credentials in URLs are rejected. HTTP error bodies and secrets are not copied into raised error messages.

## Stable contracts

- `ChatMessage`: role-constrained message content.
- `ModelRequest`: bounded message count, model identifier, temperature, token limit, and optional request ID.
- `ModelResponse`: provider/model identity, text, finish reason, usage, and request ID.
- `ModelProvider`: async provider protocol.
- `ModelRouter`: explicit task mapping, no hidden provider fallback.
- `MockProvider`: deterministic offline testing.
- `OpenAICompatibleProvider`: chat-completions-compatible transport adapter.

## Cognitive agents

The provider router now supports five internal proposal-only roles: perception, memory, planner, safety, and reflection. Each role receives an explicit objective/context and must return a validated JSON proposal. The coordinator can run a bounded sequence of distinct roles and pass earlier proposals forward. Every proposal requires human review and forbids side effects. See [Cognitive Agents](COGNITIVE_AGENTS.md).

## Safety and integration boundary

The current API has no authentication layer. For that reason, this milestone deliberately does not add a public model-completion endpoint that could expose provider credentials or create uncontrolled usage costs. Model calls remain an internal service capability until authentication, per-entity authorization, request budgets, audit logging, and prompt/data handling policies are implemented.

Provider errors are normalized and do not echo API keys or raw upstream response bodies. No model response is allowed to directly trigger body movement or external side effects. Future agents must return typed proposals that pass deterministic validation and the existing pause/stop safety gate.

## Verification

Unit tests cover mock routing, named providers, missing routes, invalid remote URL/secret configuration, OpenAI-compatible request/response mapping, and safe error handling. These tests are committed but still require a functioning CI runner to execute.
