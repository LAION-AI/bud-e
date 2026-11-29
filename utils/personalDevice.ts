/** Only an opt-in, non-exportable vault key is stored here. The password,
 * login proof and the server session token are never saved by JavaScript. */
type RememberedRoom = { slug: string; key: CryptoKey };
const DB = "bud-e-private-device";
const STORE = "unlock";
const SLOT = "current";
const roomName = /^[a-z][a-z0-9]{2,23}$/;

function openDeviceStore(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open(DB, 1);
    request.onupgradeneeded = () => request.result.createObjectStore(STORE);
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
}

async function access<T>(
  mode: IDBTransactionMode,
  operation: (store: IDBObjectStore) => IDBRequest<T>,
): Promise<T> {
  const db = await openDeviceStore();
  try {
    return await new Promise((resolve, reject) => {
      const tx = db.transaction(STORE, mode);
      const request = operation(tx.objectStore(STORE));
      tx.oncomplete = () => resolve(request.result);
      tx.onabort = () => reject(tx.error ?? request.error);
    });
  } finally {
    db.close();
  }
}

export async function rememberedRoom(): Promise<RememberedRoom | undefined> {
  const entry = await access("readonly", (store) => store.get(SLOT));
  if (entry && roomName.test(entry.slug) && entry.key instanceof CryptoKey &&
    !entry.key.extractable && entry.key.algorithm.name === "AES-GCM") {
    return entry;
  }
}

export async function rememberPersonalDevice(slug: string, key: CryptoKey) {
  if (!roomName.test(slug) || key.extractable || key.algorithm.name !== "AES-GCM") {
    throw new Error("Der Raum kann auf diesem Gerät nicht gespeichert werden.");
  }
  await access("readwrite", (store) => store.put({ slug, key }, SLOT));
}

export async function forgetPersonalDevice() {
  await access("readwrite", (store) => store.delete(SLOT));
}
