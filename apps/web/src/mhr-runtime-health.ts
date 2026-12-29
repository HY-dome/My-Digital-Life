export type MhrRuntimeHealthPayload = {
  status?: unknown;
  ready?: unknown;
  error?: {
    code?: unknown;
    message?: unknown;
  };
};

export function assertMhrRuntimeReady(payload: MhrRuntimeHealthPayload): void {
  if (payload.status === "ready" && payload.ready === true) return;
  const code = typeof payload.error?.code === "string" ? payload.error.code : "not_ready";
  const message = typeof payload.error?.message === "string"
    ? payload.error.message
    : typeof payload.status === "string"
      ? `Runtime status: ${payload.status}`
      : "Runtime readiness response is invalid";
  throw new Error(`MHR Runtime 尚未就绪（${code}）：${message}`);
}
