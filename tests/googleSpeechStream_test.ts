import { assert, assertEquals, assertRejects } from "$std/assert/mod.ts";
import {
  googlePcmEvents,
  googleSpeechStream,
} from "../utils/googleSpeechStream.ts";

const pcm = JSON.stringify({
  event_type: "step.delta",
  delta: { type: "audio", data: "AQABAA==", mime_type: "audio/l16" },
});
const end = JSON.stringify({
  event_type: "interaction.completed",
  interaction: { status: "completed" },
});
const bytes = (text: string) => new TextEncoder().encode(text);

Deno.test("native Gemini SSE emits PCM before the interaction ends and handles a split event", async () => {
  let sender: ReadableStreamDefaultController<Uint8Array>;
  const incoming = new ReadableStream<Uint8Array>({
    start(c) {
      sender = c;
    },
  });
  const reader = googlePcmEvents(incoming).getReader();
  const first = reader.read();
  sender!.enqueue(bytes("event: step.delta\r\ndata: " + pcm.slice(0, 20)));
  sender!.enqueue(bytes(pcm.slice(20) + "\r\n\r\n"));
  assertEquals((await first).value, Uint8Array.of(1, 0, 1, 0));
  sender!.enqueue(bytes("data: " + end + "\n\n"));
  sender!.close();
  assert((await reader.read()).done);
});

Deno.test("a broken Gemini audio stream is reported, even after some playable samples", async () => {
  const reader = googlePcmEvents(new Response("data: " + pcm + "\n\n").body!)
    .getReader();
  assertEquals((await reader.read()).value, Uint8Array.of(1, 0, 1, 0));
  await assertRejects(() => reader.read(), Error, "vorzeitig");
});

Deno.test("a Gemini content refusal is not classified as a retryable disconnect", async () => {
  const stream = googlePcmEvents(
    new Response(`data: ${
      JSON.stringify({
        event_type: "error",
        error: { code: "CONTENT_FILTERED" },
      })
    }\n\n`).body!,
  );
  const issue = await assertRejects(
    () => new Response(stream).arrayBuffer(),
    Error,
    "nicht ausgegeben",
  );
  assertEquals((issue as Error & { status: number }).status, 422);
});

Deno.test("supported Gemini voice streams send the exact text and explicitly disable interaction storage", async () => {
  const real = globalThis.fetch;
  let calls = 0;
  try {
    globalThis.fetch = (url, init) => {
      calls++;
      assert(String(url).endsWith("/v1beta/interactions"));
      const body = JSON.parse(String(init?.body));
      assertEquals(body.stream, true);
      assertEquals(body.store, false);
      assertEquals(body.input[0].content[0], {
        type: "text",
        text: "Lies nur diese Wörter.",
        annotations: [{ type: "speech_metadata", style: "ruhig" }],
      });
      assertEquals(body.generation_config.speech_config, [{ voice: "Zephyr" }]);
      assertEquals(
        new Headers(init?.headers).get("accept"),
        "text/event-stream",
      );
      return Promise.resolve(
        new Response("data: " + pcm + "\n\ndata: " + end + "\n\n", {
          headers: { "Content-Type": "text/event-stream" },
        }),
      );
    };
    const streamed = await googleSpeechStream(
      "test",
      "gemini-3.8-flash-lite-tts",
      "Lies nur diese Wörter.",
      "Zephyr",
      "ruhig",
    );
    assertEquals(
      streamed?.headers.get("Content-Type"),
      "audio/pcm;rate=24000;channels=1",
    );
    assertEquals(
      new Uint8Array(await streamed!.arrayBuffer()),
      Uint8Array.of(1, 0, 1, 0),
    );
    assertEquals(
      await googleSpeechStream(
        "test",
        "gemini-3.1-flash-tts-preview",
        "Alt",
        "",
        "",
      ),
      null,
    );
    assertEquals(calls, 1);
    globalThis.fetch = () =>
      Promise.resolve(new Response("{}", { status: 404 }));
    assertEquals(
      await googleSpeechStream("test", "gemini-3.8-flash-tts", "Neu", "", ""),
      null,
    );
  } finally {
    globalThis.fetch = real;
  }
});
