import { assert, assertEquals } from "$std/assert/mod.ts";
import { countWords } from "../utils/ttsChunks.ts";
import {
  orderedSpeech,
  speechBlocks,
  SpeechHttpError,
  type SpeechJob,
} from "../utils/speechQueue.ts";

const wait = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));
Deno.test("speech blocks merge short sentences and retain the ending beyond 1500 characters", () => {
  const text =
    ("Ja. Dieser kurze Satz mit mehreren Wörtern hilft uns heute weiter. " +
      "Wo? Dieser Satz soll erst zusammen mit dem nächsten Stück vorgelesen werden! ")
      .repeat(28).trim() + " Ende.";
  const chunks = speechBlocks(text);
  assert(chunks.length > 20);
  assert(
    chunks.every((chunk) => countWords(chunk) >= 10 && chunk.length <= 700),
  );
  assertEquals(chunks.join(" "), text);
  assertEquals(speechBlocks("Ja."), ["Ja."]);
  assertEquals(
    speechBlocks("Text ".repeat(500) + "Schluss").join(" "),
    "Text ".repeat(500) + "Schluss",
  );
});

Deno.test("speech jobs refill at three and commit complete sections strictly in order", async () => {
  const started: number[] = [], played: string[] = [];
  let active = 0, peak = 0, tries = 0;
  const jobs: SpeechJob[] = Array.from(
    { length: 7 },
    (_, index) => async () => {
      started.push(index);
      peak = Math.max(peak, ++active);
      try {
        if (index === 2 && ++tries === 1) {
          throw new SpeechHttpError(
            429,
            "limit",
          );
        }
        return new Blob([String(index)]);
      } finally {
        active--;
      }
    },
  );
  const running = orderedSpeech<string>(
    jobs,
    async (src, emit) => {
      const id = await src.text();
      if (id === "0") {
        emit("0a");
        await wait(35);
        emit("0b");
      } else {
        await wait(4);
        emit(id);
      }
    },
    (part) => played.push(part),
    new AbortController().signal,
    { retryDelay: 1 },
  );
  await wait(16);
  assertEquals(played, []);
  assert(started.some((it) => it > 2));
  assert(peak <= 3);
  assertEquals(await running, 8);
  assertEquals(tries, 2);
  assertEquals(played, ["0a", "0b", "1", "2", "3", "4", "5", "6"]);
});

Deno.test("interrupted head and future audio are discarded and retried without duplicating a prefix", async () => {
  let requests = 0;
  const played: string[] = [], errors: number[] = [];
  await orderedSpeech<string>(
    [
      async (_, attempt) => new Blob([attempt ? "A" : "stale head"]),
      (_, attempt) => {
        requests++;
        return Promise.resolve(new Blob([attempt ? "B" : "stale future"]));
      },
      async () => new Blob(["C"]),
    ],
    async (src, emit) => {
      const text = await src.text();
      if (text === "stale head") await wait(15);
      emit(text);
      if (text.startsWith("stale")) throw new Error("connection closed");
    },
    (part) => played.push(part),
    new AbortController().signal,
    { retryDelay: 1, onFailure: (index) => errors.push(index) },
  );
  assertEquals(requests, 2);
  assertEquals(played, ["A", "B", "C"]);
  assertEquals(errors, []);
});

Deno.test("after three broken attempts exactly one section is reported and the next plays", async () => {
  const events: string[] = [];
  let tries = 0;
  await orderedSpeech(
    [async () => new Blob(["prefix"]), async () => new Blob(["complete"])],
    async (audio, emit) => {
      const value = await audio.text();
      emit(value);
      if (value === "prefix") {
        tries++;
        throw new Error("broken");
      }
    },
    (part) => events.push(String(part)),
    new AbortController().signal,
    { retryDelay: 1, onFailure: (index) => events.push("failed:" + index) },
  );
  assertEquals(tries, 3);
  assertEquals(events, ["failed:0", "complete"]);
});

Deno.test("permanent limits stop further requests without dropping already prepared earlier speech", async () => {
  const events: string[] = [];
  const started: number[] = [];
  await orderedSpeech(
    Array.from({ length: 6 }, (_, i) => async (signal) => {
      started.push(i);
      if (i === 1) throw new SpeechHttpError(429, "daily limit", 90_000);
      if (i === 2) {
        await wait(4);
        assert(signal.aborted);
      }
      await wait(10);
      return new Blob([String(i)]);
    }),
    async (audio, emit) => emit(await audio.text()),
    (part) => events.push(String(part)),
    new AbortController().signal,
    { retryDelay: 1, onFailure: (index) => events.push("limit:" + index) },
  );
  assertEquals(started, [0, 1, 2]);
  assertEquals(events, ["0", "limit:1"]);
});
