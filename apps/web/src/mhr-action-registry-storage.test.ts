import { describe, expect, it } from "vitest";
import {
  loadMhrActionRegistryLocally,
  mhrActionRegistryStorageKey,
  saveMhrActionRegistryLocally
} from "./mhr-action-registry-storage";

describe("MHR local action registry storage", () => {
  it("namespaces records by normalized account and exact model family", () => {
    expect(mhrActionRegistryStorageKey(" Alice ", "MHR v1"))
      .toBe(mhrActionRegistryStorageKey("alice", "MHR v1"));
    expect(mhrActionRegistryStorageKey("alice", "MHR v1"))
      .not.toBe(mhrActionRegistryStorageKey("alice", "MHR v2"));
    expect(() => mhrActionRegistryStorageKey("", "MHR v1")).toThrow(/namespace/);
  });

  it("does not claim persistence when IndexedDB is unavailable", async () => {
    await expect(loadMhrActionRegistryLocally("alice", "MHR v1", undefined)).resolves.toBeNull();
    await expect(saveMhrActionRegistryLocally("alice", "MHR v1", "{}", undefined))
      .rejects.toThrow(/IndexedDB is unavailable/);
  });

  it("rejects empty or oversized registry payloads before storage", async () => {
    const unavailable = undefined;
    await expect(saveMhrActionRegistryLocally("alice", "MHR v1", "", unavailable))
      .rejects.toThrow(/IndexedDB is unavailable/);
    expect(() => mhrActionRegistryStorageKey("a".repeat(129), "MHR v1")).toThrow(/namespace/);
  });
});
