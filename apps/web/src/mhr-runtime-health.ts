export type MhrRuntimeHealthPayload = {
  status?: unknown;
  ready?: unknown;
  error?: {
    code?: unknown;
    message?: unknown;
  } | null;
};

export function assertMhrRuntimeReady(value: unknown): asserts value is MhrRuntimeHealthPayload {
  const payload = value && typeof value === "object"
    ? value as MhrRuntimeHealthPayload
    : {};
  if (payload.status === "ready" && payload.ready === true) return;
  const code = typeof payload.error?.code === "string" ? payload.error.code : "not_ready";
  const message = typeof payload.error?.message === "string"
    ? payload.error.message
    : typeof payload.status === "string"
      ? `Runtime status: ${payload.status}`
      : "Runtime readiness response is invalid";
  throw new Error(`MHR Runtime 尚未就绪（${code}）：${message}`);
}
