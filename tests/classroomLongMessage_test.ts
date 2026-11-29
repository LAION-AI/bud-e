import { assert, assertEquals } from "$std/assert/mod.ts";
import {
  createClassroom,
  defaultConfig,
  updateClassroom,
} from "../utils/classroomStore.ts";
import { handler } from "../routes/api/classroom.ts";

Deno.test("classroom API preserves million-character text and resolves image history with a bounded preparatory output", async () => {
  Deno.env.set(
    "CLASSROOM_DATA_DIR",
    await Deno.makeTempDir({ prefix: "bude-long-message-test-" }),
  );
  await createClassroom(
    "longtest",
    "Synthetic!2026xyz",
    "openrouter",
    "sk-or-v1-synthetic-long-message-key",
  );
  const cfg = defaultConfig();
  cfg.models.chat = "test/free";
  await updateClassroom("longtest", cfg, 5, Date.now() + 3600000, false);
  const previous = globalThis.fetch;
  const requests: Record<string, unknown>[] = [];
  globalThis.fetch = (input, init) => {
    const url = String(input);
    if (url.endsWith("/models")) {
      return Promise.resolve(Response.json({
        data: [{
          id: "test/free",
          name: "Test",
          architecture: {
            input_modalities: ["text"],
            output_modalities: ["text"],
          },
          pricing: { prompt: "0", completion: "0" },
          top_provider: { max_completion_tokens: 64000 },
          context_length: 2000000,
        }],
      }));
    }
    if (url.includes("/models")) {
      return Promise.resolve(Response.json({ data: [] }));
    }
    assert(url.endsWith("/chat/completions"));
    requests.push(JSON.parse(String(init?.body)));
    return Promise.resolve(
      Response.json({
        choices: [{
          message: { content: "Blauer Roboter am Strand." },
          finish_reason: "stop",
        }],
        usage: { cost: 0 },
      }),
    );
  };
  const post = (value: unknown) =>
    handler.POST!(
      new Request("https://school.bud-e.ai/api/classroom", {
        method: "POST",
        headers: {
          origin: "https://school.bud-e.ai",
          "content-type": "application/json",
        },
        body: JSON.stringify({
          action: "chat",
          slug: "longtest",
          ...value as object,
        }),
      }),
      {} as never,
    );
  try {
    const long = "Lange Nachricht. ".repeat(70000);
    const response = await post({
      messages: [{ role: "user", content: long }],
    });
    assertEquals(response.status, 200);
    assertEquals(
      (requests[0].messages as { content: string }[]).at(-1)?.content,
      long,
    );
    const history = Array.from(
      { length: 15 },
      (_, i) => ({
        role: i % 2 ? "assistant" : "user",
        content: i === 0
          ? "Blauer Roboter rettet eine Schildkröte."
          : "Fortsetzung " + i,
      }),
    );
    const result = await post({
      imagePrompt: true,
      messages: [...history, { role: "user", content: "Ein Bild dazu" }],
    });
    assertEquals(result.status, 200);
    const request = requests[1],
      messages = request.messages as { content: string }[];
    assertEquals(requests.length, 2);
    assert(
      messages[0].content.includes(
        "Du bereitest ausschließlich einen Bildauftrag",
      ),
    );
    assert(messages.some((m) => m.content.includes("rettet eine Schildkröte")));
    assertEquals(request.max_completion_tokens, 2048);
  } finally {
    globalThis.fetch = previous;
  }
});
