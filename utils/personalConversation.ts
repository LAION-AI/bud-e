import type {
  PersonalBranch,
  PersonalChat,
  PersonalChatMeta,
  PersonalIndex,
} from "./personalClient.ts";
import { activeCompaction, messageAttachmentIds } from "./personalMemory.ts";

/** Text-only save: same chat and message IDs, same attachments, no inference or fork. */
export function editPersonalMessage(source: PersonalChat, messageId: string, text: string) {
  const at = source.messages.findIndex((message) => message.id === messageId);
  if (at < 0) throw new Error("Die Nachricht wurde nicht gefunden.");
  const before = source.messages[at];
  if (!text.trim() && !messageAttachmentIds(before).length) {
    throw new Error("Bitte einen Text eingeben.");
  }
  const compact = activeCompaction(source);
  if (text === before.text) return { chat: source, invalidated: false };
  const invalidated = !!compact && at >= compact.start && at <= compact.index;
  const messages = [...source.messages];
  // Structured speech metadata refers to the old text; play the edited text instead.
  messages[at] = { ...before, text, speechScene: undefined };
  return {
    chat: { ...source, messages, ...(invalidated ? { compaction: undefined } : {}) },
    invalidated,
  };
}

/** Fork a prefix, never mutate the original or copy its future messages. */
export function personalBranch(
  source: PersonalChat,
  messageId: string,
  kind: PersonalBranch["kind"],
  text?: string,
): PersonalChat {
  const at = source.messages.findIndex((message) => message.id === messageId);
  if (at < 0) throw new Error("Die Nachricht wurde nicht gefunden.");
  const message = source.messages[at];
  if (kind === "edit" && message.role !== "user") {
    throw new Error("Nur eigene Nachrichten können bearbeitet werden.");
  }
  if (kind === "regenerate" && message.role !== "assistant") {
    throw new Error("Nur Buddy-Antworten können neu generiert werden.");
  }
  const messages = structuredClone(
    source.messages.slice(0, kind === "regenerate" ? at : at + 1),
  );
  if (kind === "edit") {
    if (
      typeof text !== "string" ||
      (!text.trim() && !messageAttachmentIds(message).length)
    ) {
      throw new Error("Bitte eine Nachricht eingeben.");
    }
    messages[messages.length - 1] = {
      ...messages[messages.length - 1],
      text: text.trim(),
      id: crypto.randomUUID(),
      createdAt: Date.now(),
    };
  }
  if (kind !== "branch" && messages.at(-1)?.role !== "user") {
    throw new Error("Zu dieser Antwort fehlt die vorherige eigene Nachricht.");
  }
  const retained = new Set(messages.flatMap(messageAttachmentIds));
  const compaction = activeCompaction(source);
  return {
    id: "chat:" + crypto.randomUUID(),
    messages,
    branch: { chatId: source.id, messageId, kind },
    ...(source.attachments
      ? {
        attachments: Object.fromEntries(
          Object.entries(source.attachments).filter(([id]) => retained.has(id)),
        ),
      }
      : {}),
    ...(compaction && messages.some(({ id }) => id === compaction.through)
      ? { compaction: source.compaction }
      : {}),
  };
}

/** Regeneration uses the original action, not the current composer mode. */
export function personalGeneration(source: PersonalChat, messageId: string) {
  const at = source.messages.findIndex((message) => message.id === messageId);
  if (at < 0) throw new Error("Die Nachricht wurde nicht gefunden.");
  const message = source.messages[at];
  const response = message.role === "assistant"
    ? message
    : source.messages[at + 1]?.role === "assistant"
    ? source.messages[at + 1]
    : undefined;
  return response?.generation ??
    (response?.images.length ? "image" : message.generation ?? "chat");
}

export function personalChatIndex(
  index: PersonalIndex,
  chat: PersonalChat,
): PersonalIndex {
  const previous = index.chats.find((row) => row.id === chat.id);
  const meta: PersonalChatMeta = {
    id: chat.id,
    title: previous?.customTitle
      ? previous.title
      : chat.messages.find((message) => message.role === "user")?.text.slice(
        0,
        55,
      ) || "Anhänge",
    ...(previous?.customTitle ? { customTitle: true } : {}),
    updatedAt: Date.now(),
    ...(chat.branch ? { branch: chat.branch } : {}),
  };
  return {
    ...index,
    active: chat.id,
    chats: [meta, ...index.chats.filter((row) => row.id !== chat.id)],
  };
}

export function renamePersonalChat(
  index: PersonalIndex,
  id: string,
  name: string,
): PersonalIndex {
  const title = name.trim().replace(/\s+/g, " ").slice(0, 120);
  if (!title) {
    throw new Error("Bitte gib der Unterhaltung oder Abzweigung einen Namen.");
  }
  if (!index.chats.some((row) => row.id === id)) {
    throw new Error("Die Unterhaltung wurde nicht gefunden.");
  }
  return {
    ...index,
    chats: index.chats.map((row) =>
      row.id === id ? { ...row, title, customTitle: true } : row
    ),
  };
}

/** Shared attachment objects stay alive while any remaining branch uses them. */
export function personalUnusedImages(
  removed: PersonalChat,
  remaining: PersonalChat[],
): string[] {
  const retained = new Set(
    remaining.flatMap((chat) => chat.messages.flatMap(messageAttachmentIds)),
  );
  return [...new Set(removed.messages.flatMap(messageAttachmentIds))]
    .filter((id) => !retained.has(id));
}

/** Parents before children, with orphan/cycle protection for imported metadata. */
export function personalChatTree(
  chats: PersonalChatMeta[],
): { chat: PersonalChatMeta; depth: number }[] {
  const ids = new Set(chats.map((chat) => chat.id));
  const children = new Map<string, PersonalChatMeta[]>();
  for (const chat of chats) {
    const parent = chat.branch?.chatId;
    if (parent && parent !== chat.id && ids.has(parent)) {
      const list = children.get(parent) ?? [];
      list.push(chat);
      children.set(parent, list);
    }
  }
  const result: { chat: PersonalChatMeta; depth: number }[] = [],
    seen = new Set<string>();
  const visit = (root: PersonalChatMeta) => {
    const stack = [{ chat: root, depth: 0 }];
    while (stack.length) {
      const item = stack.pop()!;
      if (seen.has(item.chat.id)) continue;
      seen.add(item.chat.id);
      result.push(item);
      for (const child of (children.get(item.chat.id) ?? []).toReversed()) {
        stack.push({ chat: child, depth: item.depth + 1 });
      }
    }
  };
  for (const chat of chats) {
    if (
      !chat.branch || !ids.has(chat.branch.chatId) ||
      chat.branch.chatId === chat.id
    ) visit(chat);
  }
  for (const chat of chats) if (!seen.has(chat.id)) visit(chat);
  return result;
}

/** One sidebar entry per root, most recently touched family first. */
export function personalChatGroups(chats: PersonalChatMeta[]) {
  const groups: {
    root: PersonalChatMeta;
    variants: { chat: PersonalChatMeta; depth: number }[];
    updatedAt: number;
  }[] = [];
  for (const row of personalChatTree(chats)) {
    if (row.depth === 0) {
      groups.push({
        root: row.chat,
        variants: [],
        updatedAt: row.chat.updatedAt,
      });
    } else {
      const group = groups.at(-1)!;
      group.variants.push(row);
      group.updatedAt = Math.max(group.updatedAt, row.chat.updatedAt);
    }
  }
  return groups.sort((a, b) => b.updatedAt - a.updatedAt);
}

/** Traverse parents without trusting imported metadata to be an acyclic graph. */
export function personalChatTrail(chats: PersonalChatMeta[], leaf: string): PersonalChatMeta[] {
  const byId = new Map(chats.map((row) => [row.id, row]));
  const seen = new Set<string>();
  const trail: PersonalChatMeta[] = [];
  for (let id: string | undefined = leaf; id && !seen.has(id);) {
    seen.add(id);
    const entry = byId.get(id);
    if (!entry) break;
    trail.unshift(entry);
    id = entry.branch?.chatId;
  }
  return trail;
}

export function personalBranchOutline(rows: { chat: PersonalChatMeta; depth: number }[]) {
  const last = new Map<string, string>();
  const parentKey = ({ chat }: typeof rows[number]) => chat.branch?.chatId ?? "";
  for (const row of rows) last.set(parentKey(row), row.chat.id);
  const rails: boolean[] = [];
  return rows.map((row) => {
    rails.length = Math.max(0, row.depth - 1);
    const continues = last.get(parentKey(row)) !== row.chat.id;
    const upper = rails.slice(-4);
    rails.push(continues);
    return { ...row, upper, continues };
  });
}
