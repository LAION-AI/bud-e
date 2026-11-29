/// <reference lib="dom" />
import {
  assert,
  assertEquals,
  assertRejects,
  assertStringIncludes,
} from "$std/assert/mod.ts";
import type { PersonalChat, PersonalMessage } from "../utils/personalClient.ts";
import {
  compactPersonalPrefix,
  describeAttachment,
  planPersonalPicture,
  planPersonalTurn,
} from "../utils/personalAgent.ts";
import {
  activeCompaction,
  ATTACHMENT_PLAN_SYSTEM,
  attachmentRows,
  CAPTION_SYSTEM,
  compactedAttachments,
  compactMessageText,
  compressionChunks,
  compressionRange,
  compressionRequest,
  explicitImageCommand,
  IMAGE_PLAN_SYSTEM,
  imageRequestCue,
  isImageAnnouncement,
  initialNote,
  legacyTimeline,
  looksLikeImageBrief,
  personalContext,
  readActionPlan,
  readTimelineReply,
} from "../utils/personalMemory.ts";
import { personalAttachmentInput } from "../utils/personalAttachmentInput.ts";
import {
  personalBranch,
  personalUnusedImages,
} from "../utils/personalConversation.ts";
import {
  decryptPersonal,
  encryptPersonal,
  toBase64,
} from "../utils/personalCrypto.ts";

const victoria = "img:victoria";
const alien = "img:alien";
const rules = "file:rules";
const message = (
  id: string,
  role: PersonalMessage["role"],
  text: string,
  images: string[] = [],
  files?: string[],
): PersonalMessage => ({ id, role, text, images, files, createdAt: 1 });
const chat: PersonalChat = {
  id: "chat:test",
  messages: [
    message(
      "one",
      "user",
      "Die Geschichte beginnt in einer Höhle.",
      [victoria],
      [rules],
    ),
    message(
      "two",
      "assistant",
      "Victoria trägt den roten Mantel und verliert in der Höhle einen Schlüssel.",
      [alien],
    ),
    message(
      "three",
      "user",
      "Schreib die Geschichte weiter, dann generier mir dazu ein Bild.",
    ),
  ],
  attachments: {
    [victoria]: {
      name: "Victoria.jpg",
      kind: "image",
      caption: "Victoria am Höhleneingang.",
      people: ["Victoria – rote Jacke, silberner Schlüssel"],
      state: "ready",
    },
    [alien]: {
      name: "Alien.jpg",
      kind: "image",
      caption: "Grüner Alien hinter einem Raumschiff.",
      state: "ready",
    },
    [rules]: {
      name: "Weltregeln.txt",
      kind: "file",
      caption: "Regeln über magische Schlüssel.",
      state: "ready",
    },
  },
};

Deno.test("planner sees captions alone, allows only known attachments and generates the image after the new text", async () => {
  const last = chat.messages.at(-1)!.text;
  const plan = await planPersonalTurn(
    chat,
    last,
    [],
    false,
    true,
    (system, input) => {
      assertEquals(system, ATTACHMENT_PLAN_SYSTEM);
      assert(!input.some((msg) => msg.images?.length || msg.pdf));
      assertStringIncludes(input[0].text, "silberner Schlüssel");
      return Promise.resolve(
        `\`\`\`json\n{"action":"answer_image","read":["${rules}","file:outside","${rules}"]}\n\`\`\``,
      );
    },
  );
  assertEquals(plan, { action: "answer_image", read: [rules] });
  const continued = {
    ...chat,
    messages: [
      ...chat.messages,
      message("four", "assistant", "Am Morgen steht Victoria am Leuchtturm."),
    ],
  };
  const picture = await planPersonalPicture(
    continued,
    last,
    [],
    plan.read,
    (system, input) => {
      assertEquals(system, IMAGE_PLAN_SYSTEM);
      assertStringIncludes(input[0].text, "Victoria am Leuchtturm");
      return Promise.resolve(
        JSON.stringify({
          prompt: "Victoria im roten Mantel am Leuchtturm",
          references: [rules, "img:not-ours", victoria],
        }),
      );
    },
  );
  assertEquals(picture.references, [victoria]);
  assertEquals(
    readActionPlan(
      '{"action":"image","read":[]}',
      attachmentRows(chat),
      false,
      false,
    ).action,
    "answer",
  );
  assert(!imageRequestCue("Schreibe einen Bildprompt für eine Illustration."));
  assert(
    !imageRequestCue("Setze die Geschichte fort und generiere kein Bild."),
  );
});

Deno.test("a raw cinematic caption offers a shortcut without authorizing a paid image call", async () => {
  const caption = "A widescreen 35mm cinematic film still of a paper boat on a wooden desk.";
  assert(looksLikeImageBrief(caption));
  assert(!imageRequestCue(caption));
  assert(!explicitImageCommand(caption));
  assert(isImageAnnouncement("**Dein Bild.**"));
  assert(isImageAnnouncement("Here is your image."));
  assert(!isImageAnnouncement("Dein Bild zeigt einen blauen Kreis."));
  const withoutAttachments: PersonalChat = { id: "chat:test", messages: [] };
  const unavailable = () => Promise.reject(new Error("Planner unavailable"));
  assertEquals((await planPersonalTurn(withoutAttachments, caption, [], false, true, unavailable)).action, "answer");
  assertEquals((await planPersonalTurn(withoutAttachments, "Prompt: " + caption, [], true, true, unavailable)).action, "image");
});

Deno.test("explicit render requests are recognized without treating prompt-writing as rendering", async () => {
  const withoutAttachments: PersonalChat = { id: "chat:test", messages: [] };
  const unavailable = () => Promise.reject(new Error("Planner unavailable"));
  for (const text of ["Rendere die Grafik bitte direkt.", "Nimm den Bildprompt und generiere daraus ein Bild."]) {
    assert(imageRequestCue(text));
    assert(explicitImageCommand(text));
    assertEquals((await planPersonalTurn(withoutAttachments, text, [], false, true, unavailable)).action, "image");
    assertEquals((await planPersonalTurn(withoutAttachments, text, [], false, false, unavailable)).action, "answer");
  }
  for (const text of ["Erstelle einen Bildprompt für eine Grafik.", "Setze die Geschichte fort und rendere kein Bild."]) {
    assert(!imageRequestCue(text));
    assert(!explicitImageCommand(text));
  }
  assert(!explicitImageCommand("Erstelle aus diesem Bild einen Titel."));
});

Deno.test("captions distinguish known names and unreadable files without inventing an analysis", async () => {
  const picture = attachmentRows(chat).find((row) => row.id === victoria)!;
  const caption = await describeAttachment(
    picture,
    personalContext(chat),
    () =>
      Promise.resolve({
        role: "user",
        text: "Bild",
        images: ["data:image/jpeg;base64,AAAA"],
      }),
    (system, input) => {
      assertEquals(system, CAPTION_SYSTEM);
      assertStringIncludes(input[0].text, "Victoria");
      assertEquals(input[1].images?.length, 1);
      return Promise.resolve(
        '{"caption":"Victoria wartet im roten Mantel in einer Höhle.","people":["Victoria – silberner Schlüssel, linke Bildseite"]}',
      );
    },
  );
  assertEquals(caption.state, "ready");
  assertEquals(caption.people?.length, 1);
  const data = toBase64(
    new TextEncoder().encode("Weltregel: Silber reagiert auf Nebel."),
  );
  const document = attachmentRows(chat).find((row) => row.id === rules)!;
  const text = await personalAttachmentInput(
    document,
    () => Promise.resolve({ name: document.name, mime: "text/plain", data }),
    () => Promise.resolve(undefined),
    "read",
    false,
  );
  assertStringIncludes(text?.text ?? "", "Silber reagiert auf Nebel.");
  const noRead = await describeAttachment(
    { id: rules, ...initialNote(rules, "sound.bin") },
    [],
    () => Promise.resolve(undefined),
    () =>
      Promise.reject(
        new Error("unreadable originals must not trigger LLM call"),
      ),
  );
  assertEquals(noRead.state, "metadata");
  assertStringIncludes(noRead.caption, "Inhalt nicht geprüft");
});

Deno.test("compaction keeps the unmodified tail, shares only the prefix in ordered blocks and never rewrites the original", async () => {
  assertEquals(compressionRequest("Komprimiere den Kontext")?.keep, 5000);
  assertEquals(
    compressionRequest(
      "Bitte komprimiere den Verlauf und behalte 2.000 Tokens.",
    )?.keep,
    2000,
  );
  assertEquals(compressionRequest("Fass alles zusammen.")?.keep, 0);
  assertEquals(compressionRequest("Fasse das PDF zusammen."), undefined);
  assertEquals(
    compressionRequest("Fasse nicht den Verlauf zusammen."),
    undefined,
  );
  const original = structuredClone(chat);
  const extended: PersonalChat = {
    ...chat,
    messages: [
      ...chat.messages.slice(0, 2),
      message("recent", "user", "Unveränderte aktuelle Aufgabe. ".repeat(140)),
      message("recent-answer", "assistant", "Unveränderte Antwort."),
    ],
  };
  const section = compressionRange(extended, 1000);
  assertEquals(section.through, "two");
  assertEquals(section.recent, 2);
  const protectedRange = compressionRange(extended, 1000, true);
  assertEquals(protectedRange.prefix.map(({ id }) => id), ["two"]);
  assertEquals(protectedRange.from, "two");
  assertEquals(compressionChunks(extended, protectedRange.prefix)[0].first, 2);
  const protectedChat = {
    ...extended,
    compaction: {
      from: "two",
      through: "two",
      keep: 1000,
      summary: "",
      entries: [{ source: 2, text: "Victoria verlor den Schlüssel." }],
    },
  };
  assertEquals(
    personalContext(protectedChat)[0].text,
    extended.messages[0].text,
  );
  assertEquals(
    personalContext(protectedChat).slice(-2).map(({ text }) => text),
    extended.messages.slice(-2).map(({ text }) => text),
  );
  const summary = await compactPersonalPrefix(
    extended,
    section.prefix,
    "Schlüsselregeln",
    (_, input) => {
      assert(!input[0].text.includes("Unveränderte aktuelle"));
      return Promise.resolve(
        JSON.stringify({
          entries: [{
            source: 2,
            text: "Victoria verlor ihren Schlüssel in der Höhle.",
          }],
        }),
      );
    },
    new AbortController().signal,
  );
  const compact = {
    ...extended,
    compaction: { through: section.through!, ...summary, keep: 1000 },
  };
  assertEquals(
    personalContext(compact).slice(-2).map(({ text }) => text),
    extended.messages.slice(-2).map(({ text }) => text),
  );
  assertEquals(personalContext(compact).length, 3);
  const fork = personalBranch(compact, "one", "branch");
  assert(!fork.compaction);
  assert(Object.hasOwn(fork.attachments!, rules));
  assertEquals(personalUnusedImages(compact, [fork]), [alien]);
  assertEquals(chat, original);
  await assertRejects(() =>
    compactPersonalPrefix(
      chat,
      section.prefix,
      "",
      () => Promise.resolve("x".repeat(19000)),
      new AbortController().signal,
    )
  );
});

Deno.test("timeline accepts only facts, fixes source order, and leaves independent facts separate", () => {
  const response = "<think>Interne Abwägung</think>\n" + JSON.stringify({
    entries: [
      { source: 3, text: "Draußen beginnt es zu regnen." },
      { source: 2, text: "Victoria nimmt den Schlüssel." },
      { source: 2, text: "Die Tür fällt hinter ihr zu." },
      { source: 2, text: "Ich werde nun zusammenfassen." },
    ],
  });
  assertEquals(readTimelineReply(response, 2, 3), [
    { source: 2, text: "Victoria nimmt den Schlüssel." },
    { source: 2, text: "Die Tür fällt hinter ihr zu." },
    { source: 3, text: "Draußen beginnt es zu regnen." },
  ]);
  assertEquals(readTimelineReply("Vorwort\n" + response, 2, 3), undefined);
  assertEquals(readTimelineReply(response, 3, 3), undefined);
  assertEquals(
    legacyTimeline(
      "### Reasoning\n- Gedankentest\n### Chronologie\n- Die Tür fällt zu.\n<think>geheim</think>",
    ).map(({ text }) => text),
    ["Die Tür fällt zu."],
  );
  const chunks = compressionChunks(chat, [
    message("giant", "user", "Die erste Nachricht ist sehr lang. ".repeat(40)),
    message("next", "assistant", "Ein eigenständiger Satz folgt."),
  ], 200);
  assert(chunks.length > 2);
  assert(
    chunks.every((chunk) => chunk.text.startsWith("[#" + chunk.first + "]")),
  );
  assertEquals(chunks.at(-1)?.last, 2);
});

Deno.test("already saved compactions exclude imported thought blocks from bullets and retained model context", () => {
  const thought = "[033] MODEL EXPORTED THOUGHT | 2026-11-22T22:43:02.631Z\n" +
    "Analyzing the Prompt's Core\n\nI am planning.\n- This is not a story fact.\n";
  const answer =
    "[034] MODEL RESPONSE | 2026-11-22T22:44:00.000Z\nVictoria öffnet das Fenster.";
  const start = message(
    "start",
    "user",
    "Schreibe auf Deutsch.\nEin Absatz bleibt unverändert.",
  );
  const source = {
    ...chat,
    messages: [
      start,
      message("archived", "assistant", "Victoria findet einen Schlüssel."),
      message("archive-thought", "assistant", thought),
      message("tail-thought", "assistant", thought),
      message("mixed", "assistant", thought + answer),
    ],
  };
  const compressed = {
    ...source,
    compaction: {
      from: "archived",
      through: "archive-thought",
      keep: 1000,
      summary: "",
      entries: [
        { source: 2, text: "Victoria findet einen Schlüssel." },
        { source: 2, text: thought.trim() },
        {
          source: 3,
          text: "Versehentlich aus dem reinen Gedankenblock übernommen.",
        },
      ],
    },
  };
  assertEquals(activeCompaction(compressed)?.entries, [
    { source: 2, text: "Victoria findet einen Schlüssel." },
  ]);
  const context = personalContext(compressed);
  assertEquals(context.length, 3);
  assertEquals(context[0].text, start.text);
  assertEquals(context[2].text, answer);
  assertEquals(personalContext(source)[2].text, thought);
  assertEquals(
    compactMessageText(
      message("real", "assistant", "Eine reguläre Nachricht über Reasoning."),
    ),
    "Eine reguläre Nachricht über Reasoning.",
  );
  assertEquals(
    legacyTimeline(
      "- Erster Fakt.\n" + thought + "\n### Chronologie\n- Zweiter Fakt.",
    )
      .map(({ text }) => text),
    ["Erster Fakt.", "Zweiter Fakt."],
  );
  const chunks = compressionChunks(source, source.messages.slice(1));
  assert(!chunks.some((chunk) => chunk.text.includes("I am planning")));
  assertStringIncludes(chunks.at(-1)!.text, "[#5] Buddy: " + answer);
});

Deno.test("compacted attachments keep uploaded and generated images without duplicate cards", () => {
  const sample = {
    ...chat,
    messages: [
      message("original", "user", "Upload", [victoria], [rules]),
      message("generated", "assistant", "Bild", [victoria, alien]),
      message("retained", "user", "Zu diesem Bild", [alien]),
    ],
  };
  assertEquals(compactedAttachments(sample, { start: 0, index: 1 }), {
    images: [victoria],
    files: [rules],
  });
  assertEquals(compactedAttachments(sample, { start: 0, index: 2 }), {
    images: [victoria, alien],
    files: [rules],
  });
});

Deno.test("larger file objects stay encrypted, authenticated by ID, and do not loosen chat object limits", async () => {
  const key = await crypto.subtle.generateKey(
    { name: "AES-GCM", length: 256 },
    false,
    ["encrypt", "decrypt"],
  );
  const raw = new Uint8Array(2_300_000);
  for (let i = 0; i < raw.length; i += 65536) {
    crypto.getRandomValues(raw.subarray(i, i + 65536));
  }
  const input = {
    name: "test.pdf",
    mime: "application/pdf",
    data: toBase64(raw),
  };
  const packed = await encryptPersonal(
    key,
    "memorytest",
    "file:example",
    input,
  );
  assert(packed.byteLength > 2_097_152);
  assertEquals(
    (await decryptPersonal<typeof input>(
      key,
      "memorytest",
      "file:example",
      packed,
    )).data,
    input.data,
  );
  await assertRejects(() =>
    decryptPersonal(key, "memorytest", "file:other", packed)
  );
  await assertRejects(() =>
    encryptPersonal(key, "memorytest", "chat:example", input)
  );
});
