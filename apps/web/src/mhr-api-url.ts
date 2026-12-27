/**
 * Resolve the browser-visible MHR API base URL.
 *
 * The default is same-origin so remote browsers reach the reverse proxy rather
 * than their own loopback interface. Absolute URLs remain available for
 * explicitly configured standalone deployments.
 */
export function resolveMhrApiBase(configured?: string): string {
  const value = configured?.trim();
  if (!value) return "/mhr";
  if (value.startsWith("//")) {
    throw new Error("MHR API URL must not be protocol-relative");
  }
  if (value.startsWith("/")) {
    return value.replace(/\/+$/, "") || "/";
  }
  let parsed: URL;
  try {
    parsed = new URL(value);
  } catch {
    throw new Error("MHR API URL must be a same-origin path or an absolute HTTP(S) URL");
  }
  if ((parsed.protocol !== "http:" && parsed.protocol !== "https:") ||
      parsed.username || parsed.password) {
    throw new Error("MHR API URL must use HTTP(S) and must not embed credentials");
  }
  return value.replace(/\/+$/, "");
}
