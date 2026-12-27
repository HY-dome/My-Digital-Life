import { describe, expect, it } from "vitest";
import { resolveMhrApiBase } from "./mhr-api-url";

describe("resolveMhrApiBase", () => {
  it("uses the same-origin reverse proxy by default", () => {
    expect(resolveMhrApiBase()).toBe("/mhr");
    expect(resolveMhrApiBase("  ")).toBe("/mhr");
  });

  it("normalizes same-origin paths without changing their path prefix", () => {
    expect(resolveMhrApiBase("/mhr/")).toBe("/mhr");
    expect(resolveMhrApiBase("/internal/mhr///")).toBe("/internal/mhr");
  });

  it("allows an explicitly configured absolute HTTP endpoint", () => {
    expect(resolveMhrApiBase("https://mhr.example.test:8892/")).toBe("https://mhr.example.test:8892");
  });

  it("rejects protocol-relative, unsupported and credential-bearing URLs", () => {
    expect(() => resolveMhrApiBase("//mhr.example.test")).toThrow(/protocol-relative/);
    expect(() => resolveMhrApiBase("ftp://mhr.example.test")).toThrow(/HTTP\(S\)/);
    expect(() => resolveMhrApiBase("https://user:pass@mhr.example.test")).toThrow(/credentials/);
    expect(() => resolveMhrApiBase("mhr.example.test:8892")).toThrow(/same-origin path/);
  });
});
