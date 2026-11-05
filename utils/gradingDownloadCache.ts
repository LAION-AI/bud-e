/** One overlay's local, bounded cache. Never serialized into a checkpoint.
 * Share in-flight renders between background work, preview, PDF and Word.
 * Content, not page number or filename, is the identity (rotation/re-upload).
 */
import type { SourceDoc } from "./grading.ts";
import {
  gradingOriginalImage,
  type GradingPageImage,
} from "./gradingOriginals.ts";

export type OriginalRenderer = (source: SourceDoc) => Promise<GradingPageImage>;
export function createGradingOriginalCache(
  renderer: OriginalRenderer = gradingOriginalImage,
  maxBytes = 64 * 1024 * 1024,
) {
  type Entry = { promise: Promise<GradingPageImage>; bytes: number };
  const entries = new Map<string, Entry>();
  let bytes = 0, disposed = false;
  let wanted: SourceDoc[] = [], attempted = new Set<string>();
  let warming: Promise<void> | undefined;
  const remove = (key: string) => {
    bytes -= entries.get(key)?.bytes ?? 0;
    entries.delete(key);
  };
  const render: OriginalRenderer = (source) => {
    if (disposed) {
      return Promise.reject(
        new Error("Das Korrekturfenster wurde geschlossen."),
      );
    }
    const key = source.content;
    const cached = entries.get(key);
    if (cached) {
      entries.delete(key);
      entries.set(key, cached); // LRU; pending requests are shared too.
      return cached.promise;
    }
    const entry: Entry = {
      promise: Promise.resolve().then(() => renderer(source)),
      bytes: 0,
    };
    entry.promise = entry.promise.then((image) => {
      if (!disposed && entries.get(key) === entry) {
        entry.bytes = image.src.length * 2; // Conservative UTF-16 bound.
        bytes += entry.bytes;
        for (const [old, value] of entries) {
          if (bytes <= maxBytes) break;
          if (value.bytes) remove(old);
        }
      }
      return image;
    }).catch((error) => {
      if (entries.get(key) === entry) remove(key);
      throw error; // Failures are never cached; a click can retry.
    });
    entries.set(key, entry);
    return entry.promise;
  };
  return {
    render,
    warm(sources: SourceDoc[]): Promise<void> {
      if (disposed) return Promise.resolve();
      wanted = sources.filter((s) => s.kind !== "text");
      const keep = new Set(wanted.map((s) => s.content));
      for (const key of entries.keys()) if (!keep.has(key)) remove(key);
      attempted = new Set([...attempted].filter((key) => keep.has(key)));
      return warming ??= (async () => {
        // One background page at a time. Yield between pages so typing and
        // progress rendering remain responsive. Foreground work needn't wait
        // for the whole queue. A failed warmup must never interrupt grading.
        while (!disposed) {
          const source = wanted.find((s) => !attempted.has(s.content));
          if (!source) break;
          attempted.add(source.content);
          await new Promise((resolve) => setTimeout(resolve, 20));
          if (disposed) break;
          if (!wanted.some((s) => s.content === source.content)) continue;
          try {
            await render(source);
          } catch { /* retry on download */ }
        }
      })().finally(() => {
        warming = undefined;
      });
    },
    dispose() {
      disposed = true;
      entries.clear();
      attempted.clear();
      wanted = [];
      bytes = 0;
    },
  };
}

/** Final files belong to exactly one immutable UI revision. Concurrent clicks
 * reuse preparation; a failed build is retryable. Dispose on any input change.
 */
export function createGradingFileCache(
  build: (
    pdf: boolean,
    progress: (message: string) => void,
  ) => Promise<Uint8Array>,
  maxBytes = 64 * 1024 * 1024,
) {
  const files = new Map<boolean, Promise<Uint8Array>>();
  let disposed = false, bytes = 0;
  return {
    has(pdf: boolean) {
      return files.has(pdf);
    },
    get(
      pdf: boolean,
      progress: (message: string) => void = () => {},
    ): Promise<Uint8Array> {
      if (disposed) {
        return Promise.reject(
          new Error(
            "Die Ergebnisse wurden geändert. Bitte den Download erneut starten.",
          ),
        );
      }
      const cached = files.get(pdf);
      if (cached) return cached;
      const result = Promise.resolve().then(() => build(pdf, progress)).then(
        (data) => {
          if (disposed) {
            throw new Error(
              "Die Ergebnisse wurden geändert. Bitte den Download erneut starten.",
            );
          }
          if (bytes + data.byteLength <= maxBytes) bytes += data.byteLength;
          else files.delete(pdf); // Large sets still download; don't retain them.
          return data;
        },
      ).catch((error) => {
        files.delete(pdf);
        throw error;
      });
      files.set(pdf, result);
      return result;
    },
    dispose() {
      disposed = true;
      files.clear();
      bytes = 0;
    },
  };
}
