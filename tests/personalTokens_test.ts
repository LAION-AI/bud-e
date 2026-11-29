/// <reference lib="dom" />
import { assert, assertEquals } from "$std/assert/mod.ts";
import type { PersonalChat, PersonalMessage } from "../utils/personalClient.ts";
import {
  estimatePersonalTokens,
  personalTokenProfile,
  tokenProfiles,
  validPersonalTokenEstimate,
} from "../utils/personalTokens.ts";

const message = (
  id: string,
  text: string,
  images: string[] = [],
): PersonalMessage => ({ id, text, images, role: "user", createdAt: 1 });

Deno.test("token estimates are local, multilingual and selected by chat model", () => {
  assertEquals(personalTokenProfile("openai/gpt-5.6-luna-pro"), "gpt");
  assertEquals(personalTokenProfile("gpt-6-luna"), "gpt");
  assertEquals(
    personalTokenProfile("vertex/gemini-3.8-flash@europe-west1"),
    "gemini",
  );
  assertEquals(personalTokenProfile("anthropic/claude-sonnet-5.5"), "claude");
  assertEquals(
    personalTokenProfile("anthropic/claude-fable-5.1"),
    "claudeModern",
  );
  const empty = estimatePersonalTokens({ id: "chat:empty", messages: [] });
  assert(
    tokenProfiles.every((profile) =>
      empty.full[profile] === 0 && empty.context[profile] === 0
    ),
  );
  const estimate = (text: string) =>
    estimatePersonalTokens({
      id: "chat:sample",
      messages: [message("text", text)],
    });
  const english = estimate("The little assembly ran slowly. ".repeat(100));
  const chinese = estimate("今天天气不错，我们下午一起去图书馆。".repeat(100));
  assert(english.full.gpt > 0 && chinese.full.gpt > english.full.gpt);
  assert(english.full.claudeModern > english.full.claude);
  assert(validPersonalTokenEstimate(english));
  assert(
    !validPersonalTokenEstimate({
      ...english,
      full: { ...english.full, gpt: -1 },
    }),
  );
});

Deno.test("timeline lowers the effective estimate without changing the full history and ignores media bytes", () => {
  const chat: PersonalChat = {
    id: "chat:sample",
    messages: [
      message("start", "Hausregeln."),
      message(
        "middle",
        "Victoria erzählte eine lange Geschichte. ".repeat(300),
        ["img:test"],
      ),
      message("last", "Neue Szene in der Bibliothek."),
    ],
  };
  const compact: PersonalChat = {
    ...chat,
    compaction: {
      from: "middle",
      through: "middle",
      summary: "",
      keep: 1000,
      entries: [{ source: 2, text: "Victoria erzählte von der Bibliothek." }],
    },
  };
  const full = estimatePersonalTokens(chat),
    partial = estimatePersonalTokens(compact);
  assertEquals(partial.full, full.full);
  assert(partial.compact);
  assert(
    tokenProfiles.every((profile) =>
      partial.context[profile] < full.context[profile]
    ),
  );
  const addedAttachments = {
    ...compact,
    messages: compact.messages.map((row) => ({
      ...row,
      files: ["file:long"],
      images: ["img:extra"],
    })),
  };
  assertEquals(estimatePersonalTokens(addedAttachments), partial);
});
