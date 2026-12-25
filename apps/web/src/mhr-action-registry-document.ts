import {
  MHR_CLIP_ACTIONS,
  resolveMhrActionBinding,
  type MhrActionBinding,
  type MhrActionRuntimeMetadata,
  type MhrClipAction
} from "./mhr-action-contract";

export const MHR_ACTION_REGISTRY_FORMAT = "mhr-action-registry" as const;
export const MHR_ACTION_REGISTRY_VERSION = 1 as const;
export const MHR_ACTION_REGISTRY_MAX_BYTES = 8 * 1024 * 1024;

export type MhrActionRegistryDocument = {
  format: typeof MHR_ACTION_REGISTRY_FORMAT;
  version: typeof MHR_ACTION_REGISTRY_VERSION;
  modelFamily: string;
  bindings: Partial<Record<MhrClipAction, MhrActionBinding>>;
};

function validateRegistryBindings(
  bindings: unknown,
  metadata: MhrActionRuntimeMetadata
): asserts bindings is Partial<Record<MhrClipAction, MhrActionBinding>> {
  if (!bindings || typeof bindings !== "object" || Array.isArray(bindings)) {
    throw new Error("MHR action registry bindings must be an object");
  }
  const entries = Object.entries(bindings as Record<string, unknown>);
  if (entries.length === 0) throw new Error("MHR action registry must contain at least one binding");
  for (const [key, value] of entries) {
    if (!MHR_CLIP_ACTIONS.includes(key as MhrClipAction)) {
      throw new Error(`Unsupported MHR action registry key: ${key}`);
    }
    const resolution = resolveMhrActionBinding(key, {
      [key]: value as MhrActionBinding
    }, metadata);
    if (!resolution.available) {
      throw new Error(`Invalid ${key} action binding: ${resolution.detail}`);
    }
  }
}

export function serializeMhrActionRegistry(
  bindings: Partial<Record<MhrClipAction, MhrActionBinding>>,
  metadata: MhrActionRuntimeMetadata
): string {
  validateRegistryBindings(bindings, metadata);
  const document: MhrActionRegistryDocument = {
    format: MHR_ACTION_REGISTRY_FORMAT,
    version: MHR_ACTION_REGISTRY_VERSION,
    modelFamily: metadata.modelFamily,
    bindings
  };
  const source = JSON.stringify(document, null, 2);
  if (new TextEncoder().encode(source).byteLength > MHR_ACTION_REGISTRY_MAX_BYTES) {
    throw new Error("MHR action registry exceeds the 8 MiB export limit");
  }
  return source;
}

export function parseMhrActionRegistry(
  source: string,
  metadata: MhrActionRuntimeMetadata
): Partial<Record<MhrClipAction, MhrActionBinding>> {
  if (typeof source !== "string" ||
      new TextEncoder().encode(source).byteLength > MHR_ACTION_REGISTRY_MAX_BYTES) {
    throw new Error("MHR action registry is invalid or exceeds the 8 MiB import limit");
  }
  let parsed: unknown;
  try {
    parsed = JSON.parse(source);
  } catch {
    throw new Error("MHR action registry is not valid JSON");
  }
  if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
    throw new Error("MHR action registry document must be an object");
  }
  const document = parsed as Record<string, unknown>;
  if (document.format !== MHR_ACTION_REGISTRY_FORMAT || document.version !== MHR_ACTION_REGISTRY_VERSION) {
    throw new Error("Unsupported MHR action registry format or version");
  }
  if (document.modelFamily !== metadata.modelFamily) {
    throw new Error("MHR action registry belongs to a different model family");
  }
  validateRegistryBindings(document.bindings, metadata);
  return document.bindings;
}
