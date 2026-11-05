import { assertEquals, assertRejects } from "$std/assert/mod.ts";
import type { SourceDoc } from "../utils/grading.ts";
import {
  createGradingFileCache,
  createGradingOriginalCache,
} from "../utils/gradingDownloadCache.ts";

const source = (content: string, index = 1): SourceDoc => ({
  index,
  kind: "image",
  content,
  name: "scan.jpg",
});
const image = (src: string) => ({ src, width: 100, height: 200 });
Deno.test("background, preview and two exports share each original; rotation/re-upload invalidate by content", async () => {
  const calls: string[] = [];
  const cache = createGradingOriginalCache((s) => {
    calls.push(s.content);
    return Promise.resolve(image(s.content));
  });
  const a = source("original-a"), b = source("original-b", 2);
  const warming = cache.warm([a, b]);
  await Promise.all([cache.render(a), cache.render(a), warming]);
  await cache.warm([{ ...a }, { ...b }]); // checkpoint clones
  await cache.render(a);
  await cache.render(b); // PDF
  await cache.render(b);
  await cache.render(a); // Word, new ordering
  assertEquals(calls, ["original-a", "original-b"]);
  assertEquals((await cache.render(source("rotated-a"))).src, "rotated-a");
  assertEquals(calls.length, 3);
  cache.dispose();
  await assertRejects(() => cache.render(a));
});
Deno.test("background render failures do not fail grading and retry on demand", async () => {
  let calls = 0;
  const cache = createGradingOriginalCache(() =>
    ++calls === 1
      ? Promise.reject(new Error("offline"))
      : Promise.resolve(image("ok"))
  );
  await cache.warm([source("a")]);
  await cache.warm([source("a")]);
  assertEquals(calls, 1); // no repeated background retry storm
  assertEquals((await cache.render(source("a"))).src, "ok");
  assertEquals(calls, 2);
  cache.dispose();
});
Deno.test("image cache is memory bounded, disposes warm queue and discards stale sources", async () => {
  let calls = 0;
  const cache = createGradingOriginalCache((s) => {
    calls++;
    return Promise.resolve(image(s.content));
  }, 4);
  await cache.render(source("aa"));
  await cache.render(source("bb"));
  await cache.render(source("aa"));
  assertEquals(calls, 3); // old image evicted
  const pending = cache.warm([source("cc"), source("dd")]);
  cache.dispose();
  await pending;
  assertEquals(calls, 3); // queued pages not rendered after close
});
Deno.test("file warmup and clicks share bytes; failure, mutation and close are safe", async () => {
  const calls: boolean[] = [];
  const cache = createGradingFileCache((pdf) => {
    calls.push(pdf);
    return Promise.resolve(new Uint8Array([pdf ? 1 : 2]));
  });
  const [a, b] = await Promise.all([cache.get(true), cache.get(true)]);
  assertEquals(a === b, true);
  await cache.get(false);
  await cache.get(true);
  await cache.get(false);
  assertEquals(calls, [true, false]);
  cache.dispose();
  await assertRejects(() => cache.get(true));
  let n = 0;
  const retry = createGradingFileCache(() =>
    ++n === 1
      ? Promise.reject(new Error("network"))
      : Promise.resolve(new Uint8Array([3]))
  );
  await assertRejects(() => retry.get(true));
  assertEquals(await retry.get(true), new Uint8Array([3]));
  retry.dispose();
  const stale = createGradingFileCache(() =>
    Promise.resolve(new Uint8Array([4]))
  );
  const result = stale.get(true);
  stale.dispose();
  await assertRejects(() => result);
});
Deno.test("large files can download without retaining unbounded artifacts", async () => {
  let calls = 0;
  const cache = createGradingFileCache(() => {
    calls++;
    return Promise.resolve(new Uint8Array(10));
  }, 1);
  await cache.get(true);
  await cache.get(true);
  assertEquals(calls, 2);
  cache.dispose();
});
