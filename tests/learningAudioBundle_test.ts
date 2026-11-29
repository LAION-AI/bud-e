import { assert, assertEquals, assertRejects } from "$std/assert/mod.ts";
import { handler } from "../routes/learning-audio/[bundle]/[file].ts";
import { isLearningAudioUrl } from "../utils/learningAudio.ts";

Deno.test("bundle URLs require exactly two lowercase hashes; legacy remains valid", () => {
  const a = "bundle-" + "a".repeat(64), b = "audio";
  assert(isLearningAudioUrl(`/learning-audio/${a}/${b}.mp3`, "mp3"));
  assert(isLearningAudioUrl("/learning-audio/old-name.mp3", "mp3"));
  for (const value of [`/learning-audio/${a}/../${b}.mp3`, `/learning-audio/${a}/${b}.mp3?x=1`, `/learning-audio/${a.toUpperCase()}/${b}.mp3`, `/learning-audio/${a}/${b}.txt`]) assert(!isLearningAudioUrl(value, "mp3"));
});

Deno.test("bundle route verifies hash, ranges, HEAD and symlinks", async () => {
  const root = await Deno.makeTempDir(), prior = Deno.env.get("LEARNING_AUDIO_DIR");
  const data = new Uint8Array([0,1,2,3,4]);
  const hash = [...new Uint8Array(await crypto.subtle.digest("SHA-256", data))].map(x => x.toString(16).padStart(2,"0")).join("");
  const transcript = new TextEncoder().encode("Hallo");
  const transcriptHash = [...new Uint8Array(await crypto.subtle.digest("SHA-256", transcript))].map(x => x.toString(16).padStart(2,"0")).join("");
  const manifest = `{"audioSha256":"${hash}","transcriptSha256":"${transcriptHash}"}`;
  const manifestHash = [...new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(manifest)))].map(x => x.toString(16).padStart(2,"0")).join("");
  const bundle = `bundle-${manifestHash}`, file = "audio.mp3";
  await Deno.mkdir(`${root}/${bundle}`); await Deno.writeFile(`${root}/${bundle}/${file}`, data);
  await Deno.writeFile(`${root}/${bundle}/transcript.txt`, transcript);
  await Deno.writeTextFile(`${root}/${bundle}/manifest.json`, manifest);
  Deno.env.set("LEARNING_AUDIO_DIR", root);
  const get = (f = file, init?: RequestInit, b = bundle) => handler.GET!(new Request(`https://example.test/learning-audio/${b}/${f}`, init), { params: { bundle: b, file: f } } as never);
  try {
    const ready = `${root}/${bundle}/ready.json`;
    assertEquals((await get()).status, 404);
    assertEquals((await get(file, { method: "HEAD" })).status, 404);
    await Deno.writeTextFile(ready, '{"manifestSha256":"'); assertEquals((await get()).status, 404);
    await Deno.writeTextFile(ready, `{"manifestSha256":"${"f".repeat(64)}"}`); assertEquals((await get()).status, 404);
    await Deno.writeTextFile(ready, `{"manifestSha256":"${manifestHash}"}\n`); assertEquals((await get()).status, 404);
    await Deno.remove(ready); await Deno.symlink(`${root}/${bundle}/manifest.json`, ready); assertEquals((await get()).status, 404);
    await Deno.remove(ready); await Deno.writeTextFile(ready, `{"manifestSha256":"${manifestHash}"}`);
    const originalRead = Deno.readFile;
    try {
      Deno.readFile = async (path, options) => {
        if (String(path) === ready) { await Deno.remove(ready); await Deno.mkdir(ready); }
        return await originalRead(path, options);
      };
      assertEquals((await get()).status, 404); // lstat saw a file; read sees a directory.
    } finally { Deno.readFile = originalRead; }
    await Deno.remove(ready); await Deno.writeTextFile(ready, `{"manifestSha256":"${manifestHash}"}`);
    try {
      Deno.readFile = () => { throw new TypeError("programming defect"); };
      await assertRejects(async () => await get(), TypeError, "programming defect");
    } finally { Deno.readFile = originalRead; }
    const full = await get(); assertEquals(full.status, 200); assertEquals(full.headers.get("cache-control"), "public, max-age=3600"); assertEquals([...new Uint8Array(await full.arrayBuffer())], [...data]);
    const partial = await get(file, { headers: { Range: "bytes=1-3" } }); assertEquals(partial.status, 206); assertEquals(partial.headers.get("content-range"), "bytes 1-3/5"); assertEquals([...new Uint8Array(await partial.arrayBuffer())], [1,2,3]);
    const head = await get(file, { method: "HEAD" }); assertEquals(head.status, 200); assertEquals(head.headers.get("content-length"), "5"); assertEquals(await head.text(), "");
    const text = await get("transcript.txt"); assertEquals(text.status, 200); assertEquals(text.headers.get("content-type"), "text/plain; charset=utf-8"); assertEquals(await text.text(), "Hallo");
    await Deno.writeTextFile(`${root}/${bundle}/transcript.txt`, "corrupt");
    assertEquals((await get()).status, 404);
    assertEquals((await get(file, { method: "HEAD" })).status, 404);
    assertEquals((await get(file, { headers: { Range: "bytes=1-3" } })).status, 404);
    await Deno.remove(`${root}/${bundle}/transcript.txt`); assertEquals((await get()).status, 404);
    await Deno.writeFile(`${root}/${bundle}/transcript.txt`, transcript);
    assertEquals((await get(file, { headers: { Range: "bytes=9-10" } })).status, 416);
    assertEquals((await get("unknown.mp3")).status, 404);
    await Deno.writeTextFile(`${root}/${bundle}/manifest.json`, manifest + " "); assertEquals((await get()).status, 404);
    await Deno.writeTextFile(`${root}/${bundle}/manifest.json`, manifest);
    await Deno.writeFile(`${root}/${bundle}/${file}`, new Uint8Array([9])); assertEquals((await get()).status, 404); assertEquals((await get("transcript.txt")).status, 404);
    await Deno.remove(`${root}/${bundle}/${file}`); await Deno.symlink(`${root}/outside`, `${root}/${bundle}/${file}`); assertEquals((await get()).status, 404);
    const other = "bundle-" + "b".repeat(64); await Deno.symlink(`${root}/${bundle}`, `${root}/${other}`); assertEquals((await get(file, undefined, other)).status, 404);
  } finally { if (prior === undefined) Deno.env.delete("LEARNING_AUDIO_DIR"); else Deno.env.set("LEARNING_AUDIO_DIR", prior); await Deno.remove(root, { recursive: true }); }
});
