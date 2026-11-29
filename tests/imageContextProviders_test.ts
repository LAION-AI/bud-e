import { assert, assertEquals } from "$std/assert/mod.ts";
import { personalDefaults } from "../utils/personalClient.ts";
import { personalGenerateImage } from "../utils/personalProviders.ts";

Deno.test("private image requests resolve the story directly at the configured provider before image generation", async () => {
  const old = globalThis.fetch;
  for (const provider of ["openrouter", "google"] as const) {
    const calls: Record<string, unknown>[] = [];
    globalThis.fetch = (input, init) => {
      assert(
        !String(input).includes("bud-e.ai"),
        "private plaintext must not go to Buddy",
      );
      const body = JSON.parse(String(init?.body));
      calls.push(body);
      const image = body.modalities ||
        body.generationConfig?.responseModalities;
      return Promise.resolve(
        provider === "google"
          ? Response.json({
            candidates: [{
              content: {
                parts: image
                  ? [{ inlineData: { mimeType: "image/png", data: "AAAA" } }]
                  : [{ text: "Blauer Roboter mit Schildkröte am Strand." }],
              },
            }],
          })
          : image
          ? Response.json({
            choices: [{
              message: {
                images: [{ image_url: { url: "data:image/png;base64,AAAA" } }],
              },
            }],
          })
          : new Response(
            'data: {"choices":[{"delta":{"content":"Blauer Roboter mit Schildkröte am Strand."}}]}\n\ndata: [DONE]\n\n',
            { headers: { "Content-Type": "text/event-stream" } },
          ),
      );
    };
    try {
      const settings = {
        ...personalDefaults(),
        provider,
        key: "synthetic",
        enabled: { chat: true, image: true, tts: false, asr: false },
        models: { chat: "test-chat", image: "test-image", tts: "", asr: "" },
      };
      await personalGenerateImage(settings, "Ein Bild zu der Geschichte", [], [{
        role: "assistant",
        content: "Ein blauer Roboter rettet eine Schildkröte.",
      }]);
      assertEquals(calls.length, 2);
      assert(JSON.stringify(calls[0]).includes("rettet eine Schildkröte"));
      assert(
        JSON.stringify(calls[1]).includes(
          "Blauer Roboter mit Schildkröte am Strand.",
        ),
      );
      calls.length = 0;
      await personalGenerateImage(settings, "Ein roter Fuchs, Aquarell", []);
      assertEquals(calls.length, 1);
      assert(JSON.stringify(calls[0]).includes("Ein roter Fuchs, Aquarell"));
    } finally {
      globalThis.fetch = old;
    }
  }
});
