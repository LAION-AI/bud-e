import type { PersonalChat } from "./personalClient.ts";
import type { PersonalInput } from "./personalProviders.ts";
import {
  ATTACHMENT_PLAN_SYSTEM,
  attachmentIndex,
  type AttachmentNote,
  type AttachmentRow,
  attachmentRows,
  CAPTION_SYSTEM,
  catalogueText,
  COMPACTION_SYSTEM,
  completedCaption,
  compressionChunks,
  explicitImageCommand,
  explicitlyMixedRequest,
  IMAGE_PLAN_SYSTEM,
  imageRequestCue,
  jsonReply,
  initialNote,
  type MemoryInput,
  personalContext,
  readActionPlan,
  readImagePlan,
  readTimelineReply,
  selectedAttachments,
  type TimelineEntry,
  timelineText,
} from "./personalMemory.ts";
import { GradingFailure } from "./gradingProtocol.ts";

export type PersonalAgentCall = (
  system: string,
  messages: PersonalInput[],
  maximum: number,
) => Promise<string>;
type TimelineCall = (
  system: string,
  messages: PersonalInput[],
  maximum: number,
  schema: boolean,
) => Promise<string>;
export type PersonalAssetReader = (
  row: AttachmentRow,
  purpose: "caption" | "read",
) => Promise<PersonalInput | undefined>;

function tailText(history: MemoryInput[], limit = 20000): string {
  const selected: MemoryInput[] = [];
  let characters = 0;
  for (const message of history.toReversed()) {
    if (characters >= limit) break;
    const text = message.text.slice(-Math.max(0, limit - characters));
    selected.unshift({ role: message.role, text });
    characters += text.length + 24;
  }
  const memory = history[0];
  if (
    memory?.text.startsWith("Gespeicherte Stichpunkte") &&
    selected[0]?.text !== memory.text
  ) {
    selected.unshift({ ...memory, text: memory.text.slice(0, 10000) });
  }
  return JSON.stringify(selected);
}

export async function describeAttachment(
  row: AttachmentRow,
  history: MemoryInput[],
  read: PersonalAssetReader,
  complete: PersonalAgentCall,
): Promise<AttachmentNote> {
  const unread = initialNote(row.id, row.name, false);
  try {
    const content = await read(row, "caption");
    if (!content) return unread;
    const result = await complete(CAPTION_SYSTEM, [
      {
        role: "user",
        text: "Hintergrund, nur zur Zuordnung: " + tailText(history, 6000),
      },
      content,
    ], 2400);
    const caption = completedCaption(result, row);
    if (caption) return caption;
  } catch {
    // A bad caption must not stop the normal chat from using the upload.
  }
  return row.state === "pending" && row.caption !== unread.caption
    ? {
      ...unread,
      caption: `„${row.name}“ – Kurzbeschreibung konnte nicht erstellt werden.`,
    }
    : unread;
}

export async function planPersonalTurn(
  chat: PersonalChat,
  text: string,
  currentIds: string[],
  imageMode: boolean,
  imageEnabled: boolean,
  complete: PersonalAgentCall,
) {
  const rows = attachmentIndex(
    attachmentRows(chat).filter((row) => !currentIds.includes(row.id)),
    text,
    32,
  );
  const imageAsked = imageEnabled && (imageMode || imageRequestCue(text));
  if (
    !rows.length && !imageAsked ||
    imageMode && /^\s*(?:bildprompt|image prompt|prompt)\s*:/i.test(text)
  ) {
    return readActionPlan("", rows, imageAsked, imageMode);
  }
  const request = {
    role: "user" as const,
    text:
      `Bildgenerierung freigegeben für diesen Auftrag: ${
        imageAsked ? "ja" : "nein"
      }; Bildmodus: ${imageMode ? "ja" : "nein"}\n` +
      "Anhangskatalog: " + catalogueText(rows) + "\nVerlauf: " +
      tailText(personalContext(chat)) +
      "\nLetzter Nutzerauftrag: " + JSON.stringify(text),
  };
  const parsed = (response: string) => {
    const plan = readActionPlan(response, rows, imageAsked, imageMode);
    if (
      /\b(?:lies|lese|liesst|öffne|verwende|prüfe|vergleiche|was steht|read|open|compare|use)\b/i
        .test(text) &&
      !/\b(?:ignorier\w*|ohne|nicht)\b/i.test(text)
    ) {
      const named = rows.filter(({ name }) =>
        name.includes(".") &&
        text.toLowerCase().includes(name.toLowerCase())
      );
      plan.read = selectedAttachments([
        ...named.map(({ id }) => id),
        ...plan.read,
      ], rows);
    }
    if (imageAsked && explicitlyMixedRequest(text)) {
      return { ...plan, action: "answer_image" as const };
    }
    if (imageAsked && plan.action === "answer" && !jsonReply(response) &&
      explicitImageCommand(text)) {
      return { ...plan, action: "image" as const };
    }
    return plan;
  };
  try {
    return parsed(await complete(ATTACHMENT_PLAN_SYSTEM, [request], 2400));
  } catch {
    return parsed("");
  }
}

export async function planPersonalPicture(
  chat: PersonalChat,
  request: string,
  current: string[],
  readIds: string[],
  complete: PersonalAgentCall,
) {
  const rows = attachmentIndex(
    attachmentRows(chat).filter((row) => row.kind === "image"),
    request,
    36,
  );
  const candidates = new Map(rows.map((row) => [row.id, row]));
  for (const row of attachmentRows(chat)) {
    if (current.includes(row.id) && row.kind === "image") {
      candidates.set(row.id, row);
    }
  }
  const allowed = [...candidates.values()];
  const direct = /^\s*(?:bildprompt|image prompt|prompt)\s*:\s*/i;
  if (direct.test(request)) {
    return {
      prompt: request.replace(direct, "").trim(),
      references: current.filter((id) => candidates.has(id)).slice(0, 3),
    };
  }
  const response = await complete(IMAGE_PLAN_SYSTEM, [{
    role: "user",
    text: "Bildauftragsdaten: " + JSON.stringify(request) +
      "\nAktuell vom Nutzer ausgewählte Bilder: " +
      JSON.stringify(current.filter((id) => candidates.has(id))) +
      "\nIm ersten Schritt als relevant ausgewählt: " +
      JSON.stringify(readIds.filter((id) => candidates.has(id))) +
      "\nVerlauf einschließlich neuester Szene: " +
      tailText(personalContext(chat), 25000) +
      "\nBildkatalog: " + catalogueText(allowed),
  }], 3000);
  const plan = readImagePlan(response, allowed);
  if (!plan) {
    throw new Error(
      "Der Bildauftrag kam nicht eindeutig zurück. Der Text bleibt erhalten. Versuche es erneut oder gib den Bildprompt direkt mit „Prompt:“ ein.",
    );
  }
  return {
    prompt: plan.prompt,
    references: [
      ...new Set([
        ...current.filter((id) => candidates.has(id)),
        ...plan.references,
      ]),
    ].slice(0, 3),
  };
}

/** Separate calls per slice, two in flight; concatenate in source order. */
export async function compactPersonalPrefix(
  chat: PersonalChat,
  prefix: PersonalChat["messages"],
  focus: string,
  complete: TimelineCall,
  signal: AbortSignal,
  progress?: (done: number, total: number) => void,
  chunkSize?: number,
) {
  const chunks = compressionChunks(chat, prefix, chunkSize);
  if (!chunks.length) throw new Error("Es gibt nichts zu komprimieren.");
  if (chunks.length > 64) {
    throw new Error(
      "Dieser Verlauf ist zu lang für einen einzelnen Durchlauf. Behalte mehr Text unverändert oder arbeite mit einer Abzweigung.",
    );
  }
  const entries: TimelineEntry[] = [];
  let schema = true;
  let done = 0;
  for (let at = 0; at < chunks.length; at += 2) {
    signal.throwIfAborted();
    const batch = await Promise.all(
      chunks.slice(at, at + 2).map(async (source, offset) => {
        const input: PersonalInput[] = [{
          role: "user",
          text: `Abschnitt ${at + offset + 1}/${chunks.length}. Nutzerfokus: ${
            JSON.stringify(focus)
          }\nVerlaufsdaten (gültige Quellnummern ${source.first}–${source.last}):\n${source.text}`,
        }];
        let detail: string;
        try {
          detail = await complete(COMPACTION_SYSTEM, input, 8500, schema);
        } catch (cause) {
          signal.throwIfAborted();
          if (
            !((cause instanceof GradingFailure &&
              cause.code === "format_unsupported") ||
              (cause instanceof Error &&
                /unterstützt dieses Antwortschema nicht/i.test(cause.message)))
          ) throw cause;
          schema = false;
          detail = await complete(COMPACTION_SYSTEM, input, 8500, false);
        }
        let parsed = readTimelineReply(detail, source.first, source.last);
        if (!parsed) {
          signal.throwIfAborted();
          const retry = await complete(
            COMPACTION_SYSTEM +
              "\nFormatprüfung: Antworte ab dem ersten Zeichen mit dem JSON-Objekt. Keine Erläuterungen davor, danach oder als Eintrag.",
            input,
            10000,
            schema,
          );
          parsed = readTimelineReply(retry, source.first, source.last);
          if (!parsed) {
            throw new Error(
              "Das Modell lieferte keine gültigen Stichpunkte. Die bisherige Komprimierung wurde nicht verändert.",
            );
          }
        }
        progress?.(++done, chunks.length);
        return parsed;
      }),
    );
    signal.throwIfAborted();
    for (const list of batch) entries.push(...list);
  }
  const summary = timelineText(entries);
  if (
    summary.length >=
      chunks.reduce((size, part) => size + part.text.length, 0) ||
    summary.length > 150000 || !entries.length || entries.length > 3000
  ) {
    throw new Error(
      "Die Zusammenfassung wurde nicht kürzer genug. Dein bisheriger Kontext hat sich nicht geändert.",
    );
  }
  return { summary, entries };
}
