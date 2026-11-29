import { scryptSync } from "node:crypto";
import { Buffer } from "node:buffer";
import { handler as route } from "../routes/test.tsx";
import {
  inklingConfig,
  inklingTestChat,
  parseTestMessages,
  startTestSession,
  testSession,
} from "../utils/inklingTestServer.ts";
import { readTestSse, testHistory } from "../utils/inklingTestProtocol.ts";
import { validSlug } from "../utils/classroomStore.ts";

function assert(value: unknown, reason: string): asserts value {
  if (!value) throw new Error(reason);
}

const ORIGIN = "https://bud-e.ai";

Deno.test("testraum locks out random callers, fixes provider/model and strips upstream metadata", async () => {
  const directory = await Deno.makeTempDir({ prefix: "inkling-test-config-" });
  const salt = "1".repeat(32);
  const key = "sk-ink-" + "mock".repeat(12);
  Deno.env.set("INKLING_TEST_CONFIG", `${directory}/config.json`);
  await Deno.writeTextFile(
    `${directory}/config.json`,
    JSON.stringify({
      baseUrl: "https://inkling-fixture.trycloudflare.com/v1",
      apiKey: key,
      salt,
      passwordHash: scryptSync("fixture-pass", Buffer.from(salt, "hex"), 64)
        .toString("hex"),
    }),
    { mode: 0o600 },
  );
  const realFetch = globalThis.fetch;
  try {
    assert(!validSlug("test"), "another room can take the reserved test name");
    assert(await inklingConfig(), "test config should be accepted");
    const request = (cookie = "", origin = ORIGIN) =>
      new Request(ORIGIN + "/api/inkling-test", {
        method: "POST",
        headers: { origin, cookie, "Content-Type": "application/json" },
        body: JSON.stringify({
          messages: [{ role: "user", content: "Hallo" }],
          model: "untrusted-model",
          baseUrl: "https://untrusted.example/v1",
        }),
      });
    assert(
      (await inklingTestChat(request())).status === 401,
      "anonymous chat allowed",
    );
    assert(
      (await inklingTestChat(request("", "https://outside.example"))).status ===
        403,
      "cross-origin chat allowed",
    );
    const sign = route.POST!;
    const ctx = {
      remoteAddr: { hostname: "127.0.0.1" },
      render: (_data: unknown, options?: ResponseInit) =>
        new Response(null, options),
    } as unknown as Parameters<typeof sign>[1];
    const wrong = await sign(
      new Request(ORIGIN + "/test", {
        method: "POST",
        headers: { origin: ORIGIN },
        body: new URLSearchParams({ password: "incorrect" }),
      }),
      ctx,
    );
    assert(
      wrong.status === 401 && !wrong.headers.has("set-cookie"),
      "wrong password unlocked",
    );
    const okay = await sign(
      new Request(ORIGIN + "/test", {
        method: "POST",
        headers: { origin: ORIGIN },
        body: new URLSearchParams({ password: "fixture-pass" }),
      }),
      ctx,
    );
    const cookie = okay.headers.get("set-cookie")?.split(";")[0];
    assert(okay.status === 303 && cookie, "password did not sign in");
    assert(
      okay.headers.get("set-cookie")?.includes(
        "HttpOnly; Secure; SameSite=Strict",
      ),
      "insecure cookie",
    );
    const wrongCookie = cookie.slice(0, -1) +
      (cookie.endsWith("0") ? "a" : "0");
    assert(!testSession(request(wrongCookie)), "tampered cookie passed");

    let hits = 0;
    globalThis.fetch = (input, init) => {
      hits++;
      assert(
        String(input) ===
          "https://inkling-fixture.trycloudflare.com/v1/chat/completions",
        "browser overrode endpoint",
      );
      assert(
        new Headers(init?.headers).get("authorization") === `Bearer ${key}`,
        "server credential missing",
      );
      assert(init?.redirect === "error", "credential may follow redirect");
      const payload = JSON.parse(String(init?.body));
      assert(
        payload.model === "inkling-2-mini-uncensored" &&
          payload.stream === true && payload.reasoning_effort === "none",
        "not using fixed Inkling model",
      );
      return Promise.resolve(
        new Response(
          'data: {"choices":[{"delta":{"content":"Guten Tag!"},"finish_reason":null}],"metadata":"not-for-clients"}\n\n' +
            'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\n' +
            "data: [DONE]\n\n",
          { headers: { "Content-Type": "text/event-stream" } },
        ),
      );
    };
    const streamed = await inklingTestChat(request(cookie));
    assert(streamed.status === 200 && streamed.body, "chat did not stream");
    const result = await streamed.text();
    assert(
      result.includes('"delta":"Guten Tag!"') && result.includes('"done":true'),
      "normalized text missing",
    );
    assert(
      !result.includes(key) && !result.includes("not-for-clients") &&
        hits === 1,
      "secret or metadata leaked",
    );
    const locked = await sign(
      new Request(ORIGIN + "/test", {
        method: "POST",
        headers: { origin: ORIGIN, cookie },
        body: new URLSearchParams({ action: "lock" }),
      }),
      ctx,
    );
    assert(
      locked.status === 303 &&
        locked.headers.get("set-cookie")?.includes("Max-Age=0"),
      "lock did not clear browser session",
    );
  } finally {
    globalThis.fetch = realFetch;
    Deno.env.delete("INKLING_TEST_CONFIG");
    await Deno.remove(directory, { recursive: true });
  }
});

Deno.test("SSE reader handles fragmented UTF-8 and ignores keepalives", async () => {
  const bytes = new TextEncoder().encode(
    ": waiting\r\n\r\ndata: Grüße\r\n\r\ndata: [DONE]\n\n",
  );
  const s = new ReadableStream<Uint8Array>({
    start(controller) {
      for (const byte of bytes) controller.enqueue(Uint8Array.of(byte));
      controller.close();
    },
  });
  const read: string[] = [];
  await readTestSse(s, (part) => {
    read.push(part);
  });
  assert(JSON.stringify(read) === '["Grüße","[DONE]"]', "broken SSE framing");
});

Deno.test("server rejects system roles and out-of-order messages; history retains full pairs", () => {
  assert(
    !parseTestMessages([{ role: "system", content: "test" }]),
    "accepted system role override",
  );
  assert(
    !parseTestMessages([{ role: "assistant", content: "test" }]),
    "accepted assistant as final role",
  );
  assert(
    !parseTestMessages([{ role: "user", content: "a".repeat(16_001) }]),
    "accepted oversized message",
  );
  const history = testHistory([
    { role: "user", content: "a".repeat(10_000) },
    { role: "assistant", content: "b".repeat(10_000) },
    { role: "user", content: "c".repeat(7_000) },
  ]);
  assert(
    history.length === 1 && history[0].content.length === 7_000,
    "history was partially truncated",
  );
  assert(startTestSession().includes("HttpOnly"), "session visibility changed");
});
