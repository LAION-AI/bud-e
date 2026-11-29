import { countWords, sentenceEnds } from "./ttsChunks.ts";

export type SpeechSource = Blob | Response;
export type SpeechJob = (
  signal: AbortSignal,
  attempt: number,
  previousError: unknown,
) => Promise<SpeechSource>;
export const SPEECH_PARALLELISM = 3;
const MAX_ATTEMPTS = 3;

/** Keep sentence endings; cap unpunctuated text so a single call can't block the queue. */
export function speechBlocks(
  text: string,
  minimum = 10,
  maximum = 700,
): string[] {
  const t = text.trim();
  if (!t) return [];
  const boundaries = typeof Intl.Segmenter === "function"
    ? Array.from(
      new Intl.Segmenter(undefined, { granularity: "sentence" }).segment(t),
      ({ index, segment }) => index + segment.length,
    )
    : sentenceEnds(t);
  const chunks: string[] = [];
  let start = 0;
  for (const end of [...new Set([...boundaries, t.length])]) {
    while (end - start > maximum) {
      const window = t.slice(start, start + maximum);
      const split = Math.max(window.lastIndexOf(" "), window.lastIndexOf("\n"));
      const limit = split > 0 ? split : maximum;
      const safe = /[\uD800-\uDBFF]/.test(window.charAt(limit - 1))
        ? limit - 1
        : limit;
      chunks.push(t.slice(start, start + safe).trim());
      start += safe;
    }
    if (countWords(t.slice(start, end)) >= minimum) {
      chunks.push(t.slice(start, end).trim());
      start = end;
    }
  }
  const tail = t.slice(start).trim();
  if (tail) {
    const last = chunks.at(-1);
    if (last && last.length + tail.length + 1 <= maximum) {
      chunks[chunks.length - 1] = last + " " + tail;
    } else chunks.push(tail);
  }
  return chunks.filter(Boolean);
}

export class SpeechHttpError extends Error {
  constructor(
    readonly status: number,
    message: string,
    readonly retryAfterMs?: number,
  ) {
    super(message);
  }
}

export function speechRetryAfter(value: string | null): number | undefined {
  if (!value?.trim()) return undefined;
  const ms = /^\d+(?:\.\d+)?$/.test(value.trim())
    ? Number(value) * 1000
    : Date.parse(value) - Date.now();
  return Number.isFinite(ms) ? Math.max(0, ms) : undefined;
}

export function fatalSpeechError(error: unknown) {
  return !!error && typeof error === "object" &&
    (("retryable" in error && error.retryable === false) ||
      ("status" in error &&
        ([401, 402, 403, 404, 409].includes(Number(error.status)) ||
          (Number(error.status) === 429 && "retryAfterMs" in error &&
            Number(error.retryAfterMs) > 65_000))));
}

export function retryableSpeech(error: unknown) {
  if (
    error && typeof error === "object" && "retryable" in error &&
    error.retryable === false
  ) return false;
  const status = error && typeof error === "object" && "status" in error
    ? Number(error.status)
    : 0;
  return !status || status === 408 || status === 429 ||
    (status >= 500 && status !== 501);
}

function delay(ms: number, signal: AbortSignal) {
  signal.throwIfAborted();
  return new Promise<void>((resolve, reject) => {
    const abort = () => {
      clearTimeout(timer);
      reject(signal.reason);
    };
    const timer = setTimeout(() => {
      signal.removeEventListener("abort", abort);
      resolve();
    }, ms);
    signal.addEventListener("abort", abort, { once: true });
  });
}

/** A whole section is committed once, in order, only after its provider closes successfully. */
export async function orderedSpeech<T>(
  jobs: SpeechJob[],
  decode: (
    source: SpeechSource,
    emit: (part: T) => void,
    signal: AbortSignal,
  ) => Promise<void>,
  play: (part: T) => void,
  signal: AbortSignal,
  options: {
    parallel?: number;
    retryDelay?: number;
    onFailure?: (at: number, cause: unknown) => void;
  } = {},
) {
  const slots = jobs.map(() => ({
    result: undefined as { parts: T[] } | { error: unknown } | undefined,
  }));
  let next = 0, frontier = 0, clips = 0, stopAt = jobs.length;
  const active = new Map<number, AbortController>();
  let retryNotBefore = 0;
  function drain() {
    while (!signal.aborted && frontier < slots.length && frontier <= stopAt) {
      const result = slots[frontier].result;
      if (!result) break;
      const index = frontier++;
      slots[index].result = undefined;
      if ("error" in result) options.onFailure?.(index, result.error);
      else {
        for (const part of result.parts) {
          play(part);
          clips++;
        }
      }
    }
  }
  async function worker() {
    while (!signal.aborted && next < jobs.length && next < stopAt) {
      const i = next++;
      const controller = new AbortController();
      active.set(i, controller);
      const section = AbortSignal.any([signal, controller.signal]);
      let priorError: unknown;
      try {
        for (let attempt = 0; attempt < MAX_ATTEMPTS; attempt++) {
          const parts: T[] = [];
          try {
            while (retryNotBefore > Date.now()) {
              await delay(retryNotBefore - Date.now(), section);
            }
            const turn = AbortSignal.any([
              section,
              AbortSignal.timeout(90_000),
            ]);
            const source = await jobs[i](turn, attempt, priorError);
            turn.throwIfAborted();
            await decode(source, (part) => {
              if (!turn.aborted) parts.push(part);
            }, turn);
            turn.throwIfAborted();
            if (!parts.length) {
              throw new Error("Der Anbieter hat kein Audio geliefert.");
            }
            slots[i].result = { parts };
            break;
          } catch (error) {
            if (section.aborted) return;
            priorError = error;
            const fatal = fatalSpeechError(error);
            const status =
              error && typeof error === "object" && "status" in error
                ? Number(error.status)
                : 0;
            const requested =
              error && typeof error === "object" && "retryAfterMs" in error
                ? Number(error.retryAfterMs)
                : NaN;
            const backoff = (options.retryDelay ?? 900) * 2 ** attempt;
            // Give all workers a shared cooldown on provider rate limits. Don't
            // clamp a longer Retry-After down and send again before the limit expires.
            const wait = Number.isFinite(requested)
              ? Math.max(backoff, requested)
              : backoff;
            if (status === 429 && wait <= 65_000) {
              retryNotBefore = Math.max(retryNotBefore, Date.now() + wait);
            }
            if (fatal) {
              stopAt = Math.min(stopAt, i);
              for (const [index, worker] of active) {
                if (index > stopAt) worker.abort();
              }
            }
            if (
              fatal || wait > 65_000 || attempt === MAX_ATTEMPTS - 1 ||
              !retryableSpeech(error)
            ) {
              slots[i].result = { error };
              break;
            }
            try {
              await delay(wait, section);
            } catch (error) {
              if (section.aborted) return;
              throw error;
            }
          }
        }
        drain();
      } finally {
        active.delete(i);
      }
    }
  }
  await Promise.all(
    Array.from({
      length: Math.min(jobs.length, options.parallel ?? SPEECH_PARALLELISM),
    }, worker),
  );
  return clips;
}
