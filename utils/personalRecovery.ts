import type {
  PersonalChat,
  PersonalIndex,
  PersonalVault,
} from "./personalClient.ts";
import { decryptPersonal, encryptPersonal } from "./personalCrypto.ts";

type Snapshot = {
  index: PersonalIndex;
  chat: PersonalChat;
  indexRevision: number;
  chatRevision: number;
  partial: boolean;
};
type JournalEntry = { token: string; bytes: Uint8Array };
const storeName = "pending";
const localObjectId = "recovery:turn";

async function disk<T>(
  mode: IDBTransactionMode,
  run: (store: IDBObjectStore) => IDBRequest<T>,
) {
  const db = await new Promise<IDBDatabase>((resolve, reject) => {
    const open = indexedDB.open("bud-e-private-recovery", 1);
    open.onupgradeneeded = () => open.result.createObjectStore(storeName);
    open.onsuccess = () => resolve(open.result);
    open.onerror = () => reject(open.error);
  });
  try {
    return await new Promise<T>((resolve, reject) => {
      const tx = db.transaction(storeName, mode);
      const request = run(tx.objectStore(storeName));
      tx.oncomplete = () => resolve(request.result);
      tx.onabort = () => reject(tx.error ?? request.error);
    });
  } finally {
    db.close();
  }
}

async function removeEntry(slug: string, token: string) {
  await disk("readwrite", (store) => {
    const request = store.get(slug);
    request.onsuccess = () => {
      if (request.result?.token === token) store.delete(slug);
    };
    return request;
  }).catch(() => {});
}

/** Replays once, only against the exact revisions the turn was based on. */
export async function recoverPersonalTurn(v: PersonalVault) {
  try {
    const entry: JournalEntry | undefined = await disk(
      "readonly",
      (store) => store.get(v.slug),
    );
    if (!entry) return;
    const snapshot = await decryptPersonal<Snapshot>(
      v.key,
      v.slug,
      localObjectId,
      entry.bytes,
    );
    if (
      !snapshot?.chat?.id || !Array.isArray(snapshot.chat.messages) ||
      snapshot.index?.version !== 1 ||
      snapshot.indexRevision !== v.revision("index") ||
      snapshot.chatRevision !== v.revision(snapshot.chat.id)
    ) return;
    const messages = snapshot.chat.messages.slice();
    const last = messages.at(-1);
    if (snapshot.partial && last?.role === "assistant") {
      messages[messages.length - 1] = {
        ...last,
        text: last.text +
          "\n\n*(Vor dem Schließen gesicherter Zwischenstand.)*",
      };
    }
    await v.save([
      { id: "index", value: snapshot.index },
      { id: snapshot.chat.id, value: { ...snapshot.chat, messages } },
    ]);
    await removeEntry(v.slug, entry.token);
    return snapshot.partial
      ? "Der letzte gesicherte Antwortstand wurde wiederhergestellt."
      : "Die letzte Nachricht wurde wiederhergestellt.";
  } catch {
    // Browser storage is optional. The encrypted server copy remains authoritative.
  }
}

export function personalTurnJournal(v: PersonalVault) {
  const token = crypto.randomUUID();
  let latest: Snapshot | undefined,
    timer: ReturnType<typeof setTimeout> | undefined;
  let pending = Promise.resolve();
  const flush = () => {
    clearTimeout(timer);
    timer = undefined;
    const next = latest;
    latest = undefined;
    if (next) {
      pending = pending.then(async () => {
        const bytes = await encryptPersonal(v.key, v.slug, localObjectId, next);
        await disk("readwrite", (store) => store.put({ token, bytes }, v.slug));
      }).catch(() => {});
    }
    return pending;
  };
  return {
    record(
      index: PersonalIndex,
      chat: PersonalChat,
      partial: boolean,
      immediate = false,
    ) {
      latest = {
        index,
        chat,
        partial,
        indexRevision: v.revision("index"),
        chatRevision: v.revision(chat.id),
      };
      if (immediate) void flush();
      else if (timer === undefined) timer = setTimeout(flush, 350);
    },
    flush,
    async cancel() {
      await flush();
      await removeEntry(v.slug, token);
    },
  };
}
