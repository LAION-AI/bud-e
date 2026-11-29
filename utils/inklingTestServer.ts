import {
  createHmac,
  randomBytes,
  scryptSync,
  timingSafeEqual,
} from "node:crypto";
import { Buffer } from "node:buffer";
import { isIP } from "node:net";
import {
  readTestSse,
  TEST_HISTORY_LIMIT,
  TEST_MESSAGE_LIMIT,
  TEST_TURN_LIMIT,
  type TestMessage,
  type TestStreamEvent,
} from "./inklingTestProtocol.ts";

const MODEL = "inkling-2-mini-uncensored";
const COOKIE = "__Host-bude-inkling-test";
const SESSION_SECONDS = 6 * 3600;
const sessionKey = randomBytes(32);
const loginAttempts = new Map<string, number[]>();
const chatCalls = new Map<string, number[]>();
let inFlight = 0;

interface Config {
  baseUrl: string;
  apiKey: string;
  salt: string;
  passwordHash: string;
}
let cached: Config | null | undefined;

/** Deliberately server-only. A missing config leaves this route disabled. */
export async function inklingConfig(): Promise<Config | null> {
  if (cached !== undefined) return cached;
  const path = Deno.env.get("INKLING_TEST_CONFIG") ??
    "/var/lib/bude-inkling-test/config.json";
  try {
    const data = JSON.parse(await Deno.readTextFile(path)) as Config;
    const url = new URL(data.baseUrl);
    if (
      url.protocol !== "https:" || url.port || url.username || url.password ||
      !/^[a-z0-9-]+\.trycloudflare\.com$/.test(url.hostname) ||
      url.pathname !== "/v1" || url.search || url.hash ||
      !/^sk-ink-[a-zA-Z0-9_-]{30,160}$/.test(data.apiKey) ||
      !/^[a-f0-9]{32}$/.test(data.salt) ||
      !/^[a-f0-9]{128}$/.test(data.passwordHash)
    ) {
      return cached = null;
    }
    return cached = data;
  } catch {
    return cached = null;
  }
}

export const testHeaders = {
  "Cache-Control": "private, no-store",
  // Native form submissions need to retain Origin for the CSRF check.
  "Referrer-Policy": "same-origin",
  "X-Robots-Tag": "noindex, noarchive",
  "X-Content-Type-Options": "nosniff",
};

export function testSameOrigin(req: Request): boolean {
  try {
    const origin = new URL(req.headers.get("origin") ?? "");
    return origin.protocol === "https:" &&
      origin.host === new URL(req.url).host;
  } catch {
    return false;
  }
}

function consumeRate(
  buckets: Map<string, number[]>,
  key: string,
  count: number,
  span: number,
) {
  const now = Date.now();
  if (buckets.size >= 512) {
    for (const [entry, times] of buckets) {
      if (times[times.length - 1] <= now - span) buckets.delete(entry);
    }
    if (buckets.size >= 512 && !buckets.has(key)) return false;
  }
  const recent = (buckets.get(key) ?? []).filter((time) => time > now - span);
  if (recent.length >= count) return false;
  buckets.set(key, [...recent, now]);
  return true;
}

function testClient(req: Request, peer?: string): string {
  const proxy = peer === "127.0.0.1" || peer === "::1" ||
    peer === "::ffff:127.0.0.1";
  // Only the local reverse proxy can supply the immediate caller at the end
  // of the forwarding chain. Requests to the worker itself cannot spoof it.
  const forwarded = proxy
    ? req.headers.get("x-forwarded-for")?.split(",").at(-1)?.trim()
    : undefined;
  return forwarded && isIP(forwarded) ? forwarded : peer || "local";
}

export function testLoginAllowed(req: Request, peer?: string): boolean {
  return consumeRate(loginAttempts, testClient(req, peer), 5, 180_000) &&
    consumeRate(loginAttempts, "*", 30, 180_000);
}

const signature = (content: string) =>
  createHmac("sha256", sessionKey).update(content).digest("hex");

export function startTestSession(): string {
  const value = `${Math.floor(Date.now() / 1000) + SESSION_SECONDS}.${
    randomBytes(18).toString("hex")
  }`;
  return `${COOKIE}=${value}.${
    signature(value)
  }; Path=/; HttpOnly; Secure; SameSite=Strict; Max-Age=${SESSION_SECONDS}`;
}

export function endTestSession(): string {
  return `${COOKIE}=; Path=/; HttpOnly; Secure; SameSite=Strict; Max-Age=0`;
}

export function testSession(req: Request): string | null {
  const value = req.headers.get("cookie")?.split(";").map((cookie) =>
    cookie.trim()
  )
    .find((cookie) => cookie.startsWith(`${COOKIE}=`))?.slice(
      COOKIE.length + 1,
    );
  const match = /^(\d{10})\.([a-f0-9]{36})\.([a-f0-9]{64})$/.exec(value ?? "");
  if (!match || Number(match[1]) <= Date.now() / 1000) return null;
  const envelope = `${match[1]}.${match[2]}`;
  return timingSafeEqual(
      Buffer.from(match[3], "hex"),
      Buffer.from(signature(envelope), "hex"),
    )
    ? match[2]
    : null;
}

export function verifyTestPassword(config: Config, password: string): boolean {
  return password.length <= 128 && timingSafeEqual(
    Buffer.from(config.passwordHash, "hex"),
    scryptSync(password, Buffer.from(config.salt, "hex"), 64),
  );
}

export async function readTestBody(
  req: Request,
  limit: number,
): Promise<string> {
  if (Number(req.headers.get("content-length")) > limit) {
    throw new Error("too large");
  }
  const reader = req.body?.getReader();
  if (!reader) throw new Error("missing body");
  const decoder = new TextDecoder("utf-8", { fatal: true });
  let data = "";
  let size = 0;
  try {
    while (true) {
      const chunk = await reader.read();
      if (chunk.done) return data + decoder.decode();
      size += chunk.value.byteLength;
      if (size > limit) throw new Error("too large");
      data += decoder.decode(chunk.value, { stream: true });
    }
  } finally {
    await reader.cancel().catch(() => {});
    reader.releaseLock();
  }
}

export function parseTestMessages(value: unknown): TestMessage[] | null {
  if (
    !Array.isArray(value) || !value.length || value.length > TEST_TURN_LIMIT ||
    value.length % 2 !== 1
  ) return null;
  const messages: TestMessage[] = [];
  let size = 0;
  for (const [i, part] of value.entries()) {
    if (
      !part || typeof part !== "object" ||
      part.role !== (i % 2 === 0 ? "user" : "assistant") ||
      typeof part.content !== "string" || !part.content.trim() ||
      part.content.length > TEST_MESSAGE_LIMIT
    ) return null;
    size += part.content.length;
    if (size > TEST_HISTORY_LIMIT) return null;
    messages.push({ role: part.role, content: part.content });
  }
  return messages;
}

function chatError(error: string, status: number) {
  return Response.json({ error }, { status, headers: testHeaders });
}

export async function inklingTestChat(req: Request): Promise<Response> {
  if (!testSameOrigin(req)) {
    return chatError("Diese Anfrage muss von Buddy kommen.", 403);
  }
  const session = testSession(req);
  if (!session) return chatError("Bitte den Testraum erneut entsperren.", 401);
  const config = await inklingConfig();
  if (!config) {
    return chatError("Der Testraum ist gerade nicht eingerichtet.", 503);
  }
  let messages: TestMessage[] | null;
  try {
    messages = parseTestMessages(
      JSON.parse(await readTestBody(req, 144_000)).messages,
    );
  } catch {
    messages = null;
  }
  if (!messages) {
    return chatError("Die Nachricht ist ungültig oder zu lang.", 400);
  }
  if (
    inFlight >= 4 || !consumeRate(chatCalls, session, 12, 60_000) ||
    !consumeRate(chatCalls, "*", 36, 60_000)
  ) {
    return chatError(
      "Der Testraum ist gerade ausgelastet. Versuche es gleich noch einmal.",
      429,
    );
  }
  inFlight++;
  const upstream = new AbortController();
  const signal = AbortSignal.any([
    req.signal,
    upstream.signal,
    AbortSignal.timeout(180_000),
  ]);
  const encode = new TextEncoder();
  let cancelled = false;
  const stream = new ReadableStream<Uint8Array>({
    start(controller) {
      const send = (event: TestStreamEvent) => {
        if (!cancelled) {
          controller.enqueue(
            encode.encode(`data: ${JSON.stringify(event)}\n\n`),
          );
        }
      };
      const keepalive = setInterval(() => {
        if (!cancelled) controller.enqueue(encode.encode(": waiting\n\n"));
      }, 12_000);
      void (async () => {
        try {
          const response = await fetch(`${config.baseUrl}/chat/completions`, {
            method: "POST",
            signal,
            redirect: "error",
            headers: {
              Authorization: `Bearer ${config.apiKey}`,
              "Content-Type": "application/json",
            },
            body: JSON.stringify({
              model: MODEL,
              messages,
              max_tokens: 1024,
              reasoning_effort: "none",
              stream: true,
            }),
          });
          if (
            !response.ok || !response.body ||
            !response.headers.get("content-type")?.includes("text/event-stream")
          ) {
            await response.body?.cancel().catch(() => {});
            send({
              error: response.status === 400 || response.status === 413
                ? "Das Modell konnte die Nachricht nicht verarbeiten. Versuche einen kürzeren Text."
                : response.status === 429
                ? "Das Modell ist gerade ausgelastet. Versuche es später erneut."
                : "Der Inkling-Endpunkt antwortet gerade nicht. Versuche es später erneut.",
            });
            return;
          }
          let size = 0;
          let complete = false;
          let truncated = false;
          await readTestSse(response.body, (event) => {
            if (event === "[DONE]") {
              complete = true;
              return false;
            }
            const value = JSON.parse(event);
            if (value?.error) throw new Error("Upstream error");
            const choice = value?.choices?.[0];
            const delta = choice?.delta?.content;
            if (typeof delta === "string" && delta) {
              size += delta.length;
              if (size > TEST_MESSAGE_LIMIT) {
                truncated = complete = true;
                return false;
              }
              send({ delta });
            }
            if (choice?.finish_reason) {
              complete = true;
              truncated = choice.finish_reason === "length";
            }
          });
          if (size > 0 && complete) send({ done: true, truncated });
          else {send({
              error: size > 0
                ? "Die Modellantwort wurde unterbrochen."
                : "Das Modell hat keine sichtbare Antwort geliefert.",
            });}
        } catch {
          if (!cancelled) {
            send({
              error: signal.aborted
                ? "Die Anfrage wurde abgebrochen oder hat zu lange gedauert."
                : "Das Modell ist gerade nicht erreichbar.",
            });
          }
        } finally {
          iAmDone();
        }
      })();
      function iAmDone() {
        clearInterval(keepalive);
        inFlight--;
        if (!cancelled) controller.close();
      }
    },
    cancel() {
      cancelled = true;
      upstream.abort();
    },
  });
  return new Response(stream, {
    headers: {
      ...testHeaders,
      "Content-Type": "text/event-stream; charset=utf-8",
      "X-Accel-Buffering": "no",
    },
  });
}
