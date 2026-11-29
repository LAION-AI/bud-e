import { assert, assertEquals } from "$std/assert/mod.ts";
import { parseLearningPath } from "../utils/learningPathFile.ts";
import {
  isLearningAudioFilename,
  isLearningAudioUrl,
  podcastForLanguage,
} from "../utils/learningAudio.ts";
import { handler } from "../routes/learning-audio/[file].ts";

const original = JSON.parse(
  await Deno.readTextFile(
    new URL(
      "../learning-paths/physik/elektrizitaetslehre/01-atommodell.json",
      import.meta.url,
    ),
  ),
);
const recording = {
  src: "/learning-audio/atommodell-de.mp3",
  language: "de" as const,
  filename: "was-steckt-in-einem-stueck-holz.mp3",
  transcript: "/learning-audio/atommodell-de.txt",
  durationSeconds: 360,
};

Deno.test("German-only podcasts appear only on the matching German pages", () => {
  assertEquals(podcastForLanguage(recording, "de"), recording);
  assertEquals(podcastForLanguage(recording, "en"), undefined);
  assertEquals(podcastForLanguage(undefined, "de"), undefined);
});

Deno.test("optional podcast metadata survives the learning-path parser without changing lessons or tasks", () => {
  const baseline = structuredClone(original);
  delete baseline.podcast;
  const parsed = parseLearningPath(
    { ...baseline, podcast: recording },
    "atom.json",
  );
  assertEquals(parsed.errors, []);
  assertEquals(parsed.warnings, []);
  assertEquals(parsed.path?.podcast, recording);
  const privateReceipt = parseLearningPath({ ...baseline, podcast: { ...recording, job_token: "must-not-reach-client" } }, "receipt.json");
  assert(!JSON.stringify(privateReceipt.path).includes("must-not-reach-client"));
  assertEquals(
    parsed.path?.screens,
    parseLearningPath(baseline, "atom.json").path?.screens,
  );
  assertEquals(
    parsed.path?.exercises,
    parseLearningPath(baseline, "atom.json").path?.exercises,
  );
  assertEquals(
    parseLearningPath(baseline, "old.json").path?.podcast,
    undefined,
  );
});

Deno.test("podcasts reject remote, token-bearing, traversal and unsafe download paths", () => {
  for (
    const src of [
      "https://example.org/audio.mp3",
      "javascript:alert(1)",
      "data:audio/mp3;base64,AAAA",
      "/learning-audio/../secret.mp3",
      "/learning-audio/%2e%2e.mp3",
      "/learning-audio/atom.mp3?token=secret",
      "/learning-audio/atom.mp3#secret",
    ]
  ) {
    assert(!isLearningAudioUrl(src, "mp3"));
    assert(
      parseLearningPath(
        { ...original, podcast: { ...recording, src } },
        "bad.json",
      ).errors.length > 0,
    );
  }
  for (
    const filename of ["../private.mp3", "audio.html", "file.mp3\r\nX-Test:1"]
  ) {
    assert(!isLearningAudioFilename(filename));
    assert(
      parseLearningPath(
        { ...original, podcast: { ...recording, filename } },
        "bad.json",
      ).errors.length > 0,
    );
  }
  for (
    const extra of [
      { language: "xx" },
      { transcript: "https://example.org/text.txt" },
      { durationSeconds: 0 },
      { durationSeconds: NaN },
      { durationSeconds: 8000 },
    ]
  ) {
    assert(
      parseLearningPath(
        { ...original, podcast: { ...recording, ...extra } },
        "bad.json",
      ).errors.length > 0,
    );
  }
});

Deno.test("public lesson audio supports byte seeking, HEAD, transcript and normal missing-file recovery", async () => {
  const previous = Deno.env.get("LEARNING_AUDIO_DIR");
  const dir = await Deno.makeTempDir({ prefix: "learning-audio-test-" });
  Deno.env.set("LEARNING_AUDIO_DIR", dir);
  await Deno.writeFile(
    dir + "/atommodell-de.mp3",
    new Uint8Array([0, 1, 2, 3, 4, 5, 6, 7, 8, 9]),
  );
  await Deno.writeTextFile(
    dir + "/atommodell-de.txt",
    "Hörskript: Atome und Moleküle.",
  );
  const get = (file: string, init?: RequestInit) =>
    handler.GET!(
      new Request("https://school.bud-e.ai/learning-audio/" + file, init),
      { params: { file } } as never,
    );
  try {
    const full = await get("atommodell-de.mp3");
    assertEquals(full.status, 200);
    assertEquals(full.headers.get("content-type"), "audio/mpeg");
    assertEquals(full.headers.get("accept-ranges"), "bytes");
    assertEquals((await full.arrayBuffer()).byteLength, 10);
    const range = await get("atommodell-de.mp3", {
      headers: { Range: "bytes=2-4" },
    });
    assertEquals(range.status, 206);
    assertEquals(range.headers.get("content-range"), "bytes 2-4/10");
    assertEquals([...new Uint8Array(await range.arrayBuffer())], [2, 3, 4]);
    const head = await get("atommodell-de.mp3", { method: "HEAD" });
    assertEquals(head.status, 200);
    assertEquals(head.headers.get("content-length"), "10");
    assertEquals(await head.text(), "");
    const text = await get("atommodell-de.txt");
    assertEquals(text.headers.get("content-type"), "text/plain; charset=utf-8");
    assert((await text.text()).includes("Moleküle"));
    const missing = await get("missing.mp3");
    assertEquals(missing.status, 404);
    await missing.body?.cancel();
    const unsafe = await get("../secret.mp3");
    assertEquals(unsafe.status, 404);
    await unsafe.body?.cancel();
    const bad = await get("atommodell-de.mp3", {
      headers: { Range: "bytes=100-200" },
    });
    assertEquals(bad.status, 416);
    await bad.body?.cancel();
  } finally {
    if (previous === undefined) Deno.env.delete("LEARNING_AUDIO_DIR");
    else Deno.env.set("LEARNING_AUDIO_DIR", previous);
  }
});
