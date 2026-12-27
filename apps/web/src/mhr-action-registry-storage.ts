import { MHR_ACTION_REGISTRY_MAX_BYTES } from "./mhr-action-registry-document";

const DATABASE_NAME = "my-digital-life-mhr";
const DATABASE_VERSION = 1;
const STORE_NAME = "action-registries";

type RegistryRecord = {
  id: string;
  namespace: string;
  modelFamily: string;
  document: string;
  updatedAt: string;
};

function requestResult<T>(request: IDBRequest<T>): Promise<T> {
  return new Promise((resolve, reject) => {
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error ?? new Error("IndexedDB request failed"));
  });
}

function openDatabase(factory: IDBFactory): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const request = factory.open(DATABASE_NAME, DATABASE_VERSION);
    request.onupgradeneeded = () => {
      const database = request.result;
      if (!database.objectStoreNames.contains(STORE_NAME)) {
        database.createObjectStore(STORE_NAME, { keyPath: "id" });
      }
    };
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error ?? new Error("Unable to open local action registry database"));
    request.onblocked = () => reject(new Error("Local action registry database upgrade is blocked by another tab"));
  });
}

export function mhrActionRegistryStorageKey(namespace: string, modelFamily: string): string {
  if (typeof namespace !== "string" || !namespace.trim() || namespace.length > 128 ||
      typeof modelFamily !== "string" || !modelFamily.trim() || modelFamily.length > 256) {
    throw new Error("A valid account namespace and MHR model family are required for local registry storage");
  }
  return JSON.stringify([namespace.trim().toLowerCase(), modelFamily.trim()]);
}

/** Stores only the inert, schema-validated JSON registry in this browser's IndexedDB. */
export async function saveMhrActionRegistryLocally(
  namespace: string,
  modelFamily: string,
  document: string,
  factory: IDBFactory | undefined = globalThis.indexedDB
): Promise<void> {
  if (!factory) throw new Error("IndexedDB is unavailable; export the registry JSON to keep a backup");
  if (typeof document !== "string" || !document.trim() ||
      new TextEncoder().encode(document).byteLength > MHR_ACTION_REGISTRY_MAX_BYTES) {
    throw new Error("Action registry document is empty or exceeds the 8 MiB storage limit");
  }
  const id = mhrActionRegistryStorageKey(namespace, modelFamily);
  const database = await openDatabase(factory);
  try {
    const transaction = database.transaction(STORE_NAME, "readwrite");
    transaction.objectStore(STORE_NAME).put({
      id, namespace: namespace.trim(), modelFamily: modelFamily.trim(),
      document, updatedAt: new Date().toISOString()
    } satisfies RegistryRecord);
    await new Promise<void>((resolve, reject) => {
      transaction.oncomplete = () => resolve();
      transaction.onerror = () => reject(transaction.error ?? new Error("Action registry save failed"));
      transaction.onabort = () => reject(transaction.error ?? new Error("Action registry save was aborted"));
    });
  } finally {
    database.close();
  }
}

export async function loadMhrActionRegistryLocally(
  namespace: string,
  modelFamily: string,
  factory: IDBFactory | undefined = globalThis.indexedDB
): Promise<string | null> {
  if (!factory) return null;
  const id = mhrActionRegistryStorageKey(namespace, modelFamily);
  const database = await openDatabase(factory);
  try {
    const transaction = database.transaction(STORE_NAME, "readonly");
    const record = await requestResult(transaction.objectStore(STORE_NAME).get(id)) as RegistryRecord | undefined;
    if (!record || record.id !== id || record.modelFamily !== modelFamily.trim() ||
        typeof record.document !== "string" ||
        new TextEncoder().encode(record.document).byteLength > MHR_ACTION_REGISTRY_MAX_BYTES) return null;
    return record.document;
  } finally {
    database.close();
  }
}
