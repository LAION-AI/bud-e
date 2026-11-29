import { assert, assertEquals, assertRejects, assertStringIncludes } from "$std/assert/mod.ts";
import { googleResponseError, validateGoogleApiKey } from "../utils/googleAi.ts";
import { personalDefaults } from "../utils/personalClient.ts";
import { personalGenerateImage, personalVoices } from "../utils/personalProviders.ts";

Deno.test("Gemini 3.1 only suggests compatible built-in voices, not account-wide advisor voices", async () => {
  const original = globalThis.fetch;
  try {
    globalThis.fetch = () => { throw new Error("Legacy voices must not use the account catalog"); };
    const settings = personalDefaults();
    settings.provider = "google";
    settings.models.tts = "gemini-3.1-flash-tts-preview";
    const voices = await personalVoices(settings);
    assert(voices.some(({ id }) => id === "Zephyr"));
    assert(voices.some(({ id }) => id === "Kore"));
    assert(voices.every(({ id }) => !id.includes("-advisor-")));
  } finally { globalThis.fetch = original; }
});

Deno.test("Google reports voice mismatch and the project spend cap separately", async () => {
  const voice = await googleResponseError(Response.json({
    error: { message: "No matching speaker voice found for name: de-de-advisor-1 and language:" },
  }, { status: 400 }));
  assertStringIncludes(voice.message, "Stimme ist für das gewählte");
  assertEquals((voice as Error & { code: string }).code, "google_voice");
  const cap = await googleResponseError(Response.json({
    error: { message: "Your project has exceeded its monthly spending cap." },
  }, { status: 429 }));
  assertStringIncludes(cap.message, "monatliche Ausgabenlimit");
  assertEquals((cap as Error & { retryable: boolean }).retryable, false);
});

const invalidKey = () => Response.json({
  error: {
    message: "API key not valid. Please pass a valid API key.",
    details: [{ reason: "API_KEY_INVALID" }],
  },
}, { status: 400 });

Deno.test("an invalid Google key cannot pass preflight and keeps the credential diagnosis on the image route", async () => {
  const original = globalThis.fetch;
  const requests: { url: string; method: string | undefined }[] = [];
  try {
    globalThis.fetch = (input, init) => {
      requests.push({ url: String(input), method: init?.method });
      return Promise.resolve(invalidKey());
    };
    await assertRejects(() => validateGoogleApiKey("bad-key"), Error, "Google akzeptiert diesen API-Key nicht");
    assert(requests[0].url.endsWith("/models?pageSize=1"));
    assertEquals(requests[0].method, "GET");
    const settings = personalDefaults();
    settings.provider = "google";
    settings.key = "bad-key";
    settings.enabled.image = true;
    settings.models.image = "gemini-3.1-flash-lite-image";
    await assertRejects(
      () => personalGenerateImage(settings, "A blue circle.", [], [], undefined, undefined, true),
      Error,
      "Google akzeptiert diesen API-Key nicht",
    );
    assert(requests[1].url.endsWith("/models/gemini-3.1-flash-lite-image:generateContent"));
  } finally { globalThis.fetch = original; }
});
