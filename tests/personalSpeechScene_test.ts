/// <reference lib="dom" />
import { assert, assertEquals, assertStringIncludes } from "$std/assert/mod.ts";
import { personalDefaults } from "../utils/personalClient.ts";
import { personalSpeech } from "../utils/personalProviders.ts";
import {
  canUseSpeechScenes,
  decodeSpeechReply,
  GEMINI_FLASH_TTS,
  speechCastRoster,
  speechSceneBatches,
  speechScenePrompt,
  withSpeechCasting,
} from "../utils/personalSpeechScene.ts";

const scene = (
  ...lines: {
    speaker: string;
    text: string;
    [field: string]: string | undefined;
  }[]
) =>
  "```buddy-voices\n" + lines.map((line) => JSON.stringify(line)).join("\n") +
  "\n```";
const cast = [
  { speaker: "Erzählerin", text: "Die Tür ging auf." },
  {
    speaker: "Victoria",
    gender: "f",
    age: "jung",
    voice: "Algenib",
    emotion: "erstaunt",
    text: "Hast du das gesehen?",
  },
  {
    speaker: "Mara",
    gender: "f",
    age: "reif",
    voice: "Gacrux",
    text: "Es ist noch früh.",
  },
  {
    speaker: "Boris",
    gender: "m",
    age: "erwachsen",
    voice: "Algenib",
    text: "Das ist klar.",
  },
  { speaker: "Vivian", gender: "f", voice: "Zephyr", text: "Guten Morgen." },
  { speaker: "Jan", gender: "m", voice: "Puck", text: "Hört ihr mich?" },
  { speaker: "Elliot", voice: "Umbriel", text: "Kommt nur herein." },
];

Deno.test("speech casts use the voice catalog, keep identities and accept encrypted manual overrides", () => {
  const result = decodeSpeechReply(scene(...cast), [], "");
  const first = result.speechScene!;
  assertEquals(first.lines.map((line) => line.voice), [
    "Sulafat",
    "Leda",
    "Gacrux",
    "Algenib",
    "Zephyr",
    "Puck",
    "Umbriel",
  ]);
  assert(
    !result.text.includes("buddy-voices") && !result.text.includes("Leda"),
  );
  const history = [result];
  const override = { victoria: "Kore" };
  const continuation = decodeSpeechReply(
    scene({
      speaker: "VICTORIA",
      voice: "Autonoe",
      text: "Ich bin wieder da!",
    }),
    history,
    "Charon",
    override,
  );
  assertEquals(continuation.speechScene?.lines[0].speaker, "Victoria");
  assertEquals(continuation.speechScene?.lines[0].voice, "Leda");
  assertEquals(
    withSpeechCasting(continuation.speechScene, override)?.lines[0].voice,
    "Kore",
  );
  assertEquals(first.lines[1].voice, "Leda");
  assertEquals(speechCastRoster(history, override)[1].voice, "Kore");
  assertStringIncludes(
    speechScenePrompt(history, override),
    '"speaker":"Victoria","voice":"Kore"',
  );
  assertStringIncludes(
    speechScenePrompt([]),
    "Rollenart, gewünschtem Stimmklang und dem in der Geschichte beschriebenen Alter",
  );
  const batches = speechSceneBatches(first, "");
  assertEquals(
    batches.flat().map((line) => line.text),
    cast.map((line) => line.text),
  );
  assert(
    batches.every((batch) =>
      new Set(batch.map((line) => line.voice)).size <= 2
    ),
  );
  assertStringIncludes(batches[0][1].instructions, "genuine surprise");
});

Deno.test("speech streaming hides incomplete structured data and keeps ordinary responses intact", () => {
  assertEquals(
    decodeSpeechReply("**Normale Antwort**", [], "").text,
    "**Normale Antwort**",
  );
  assertEquals(decodeSpeechReply("```buddy-voi", [], "").text, "");
  const partial = scene(cast[0]).slice(0, -3) + '{"speaker":"Victoria"';
  const recovered = decodeSpeechReply(partial, [], "");
  assertEquals(recovered.speechScene?.lines.length, 1);
  assertEquals(recovered.text, "Erzählerin: Die Tür ging auf.");
  assertEquals(
    decodeSpeechReply("Titel\n" + scene(cast[0]) + "\nEnde", [], "").speechScene
      ?.outro,
    "Ende",
  );
});

Deno.test("Gemini speaks only dialogue text, keeps directions separate, and retries a rejected pair as solo turns", async () => {
  const settings = personalDefaults();
  settings.enabled.tts = true;
  settings.models.tts = GEMINI_FLASH_TTS;
  settings.key = "unit-test-placeholder";
  assert(canUseSpeechScenes(settings));
  assert(!canUseSpeechScenes({ ...settings, provider: "google" }));
  const fetch = globalThis.fetch;
  const calls: Record<string, unknown>[] = [];
  let rejectPair = false;
  globalThis.fetch = ((url, options) => {
    assertEquals(url, "https://openrouter.ai/api/v1/audio/speech");
    const call = JSON.parse(String(options?.body));
    calls.push(call);
    if (rejectPair && Array.isArray(call.input)) {
      return Promise.resolve(
        Response.json({ error: { message: "Multi speaker unavailable" } }, {
          status: 400,
        }),
      );
    }
    return Promise.resolve(
      new Response(new Uint8Array([1, 0, 2, 0]), {
        headers: { "content-type": "audio/pcm;rate=24000;channels=1" },
      }),
    );
  }) as typeof globalThis.fetch;
  try {
    const first = decodeSpeechReply(scene(...cast), [], "").speechScene!;
    const blob = await personalSpeech(
      settings,
      "Nicht das Skript vorlesen",
      first,
    );
    assertEquals(blob.type, "audio/wav");
    const bytes = await blob.arrayBuffer();
    assertEquals(new TextDecoder().decode(bytes.slice(0, 4)), "RIFF");
    assertEquals(new DataView(bytes).getUint32(24, true), 24000);
    assertEquals(
      calls.flatMap((call) =>
        Array.isArray(call.input)
          ? call.input.map((turn) => turn.text)
          : [call.input]
      ),
      cast.map((line) => line.text),
    );
    calls.length = 0;
    rejectPair = true;
    await personalSpeech(
      settings,
      "Nicht das Skript vorlesen",
      withSpeechCasting({ lines: first.lines.slice(0, 2) }, {
        victoria: "Kore",
      }),
    );
    assertEquals(calls.map((call) => call.voice), [
      "Sulafat",
      "Sulafat",
      "Kore",
    ]);
    assertEquals(calls.at(-1)?.input, cast[1].text);
    calls.length = 0;
    await personalSpeech(settings, "Ein ganz normaler Satz.");
    assertEquals(calls[0].input, "Ein ganz normaler Satz.");
    assertStringIncludes(String(calls[0].instructions), "calm, authentic");
  } finally {
    globalThis.fetch = fetch;
  }
});
