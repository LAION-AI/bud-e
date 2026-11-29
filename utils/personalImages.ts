import type { PersonalChat } from "./personalClient.ts";

export const MAX_PERSONAL_IMAGE_REFERENCES = 3;
export type PersonalGalleryImage = {
  id: string;
  name: string;
  kind: "uploaded" | "generated";
};

/** Use the complete conversation, not just the messages visible after compaction. */
export function personalGalleryImages(
  chat?: PersonalChat | null,
): PersonalGalleryImage[] {
  const found = new Map<string, PersonalGalleryImage>();
  for (const message of chat?.messages ?? []) {
    for (const id of message.images) {
      if (!id.startsWith("img:")) continue;
      const noteName = chat?.attachments?.[id]?.name;
      const generated = noteName === "Erzeugtes Bild" ||
        message.role === "assistant";
      if (found.has(id)) continue;
      found.set(id, {
        id,
        name: noteName || (generated ? "Erzeugtes Bild" : "Hochgeladenes Bild"),
        kind: generated ? "generated" : "uploaded",
      });
    }
  }
  return [...found.values()].reverse();
}

export function personalImageDownloadName(id: string, name?: string): string {
  if (
    !name || /^(?:Erzeugtes Bild|Hochgeladenes Bild|Älteres Bild)$/i.test(name)
  ) {
    return `buddy-${id.slice(4)}.jpg`;
  }
  return name.replace(/\.(?:jpe?g|png|webp)$/i, "").slice(0, 100) + ".jpg";
}

export function choosePersonalReference(
  selected: string[],
  id: string,
  on: boolean,
  uploads = 0,
): string[] {
  if (!on) return selected.filter((entry) => entry !== id);
  return selected.includes(id) ||
      selected.length + uploads >= MAX_PERSONAL_IMAGE_REFERENCES
    ? selected
    : [...selected, id];
}
