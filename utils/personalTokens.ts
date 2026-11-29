import type { PersonalChat } from "./personalClient.ts";
import { personalContext } from "./personalMemory.ts";

export const tokenProfiles = [
  "gpt",
  "gemini",
  "claude",
  "claudeModern",
] as const;
export type TokenProfile = typeof tokenProfiles[number];
type TokenValues = Record<TokenProfile, number>;
export type PersonalTokenEstimate = {
  version: 2;
  full: TokenValues;
  context: TokenValues;
  compact: boolean;
};

/** Profiles are browser heuristics, not product tokenizers or billing estimates. */
export function personalTokenProfile(model: string): TokenProfile {
  const id = model.trim().toLowerCase();
  if (/gemini/.test(id)) return "gemini";
  if (/claude-(?:fable|mythos|opus-4[.-][78])/.test(id)) return "claudeModern";
  if (/anthropic|claude/.test(id)) return "claude";
  return "gpt"; // GPT-5/6 also supply the generic fallback for unknown families.
}

const divisors: TokenValues = {
  gpt: 4,
  gemini: 4,
  claude: 3.85,
  claudeModern: 3.1,
};
const blank = (): TokenValues => ({
  gpt: 0,
  gemini: 0,
  claude: 0,
  claudeModern: 0,
});

function estimateText(text: string, totals: TokenValues) {
  if (!text.trim()) return;
  let latin = 0, other = 0, wide = 0, glyphs = 0, numbers = 0, punctuation = 0;
  let spaces = 0, runs = 0, previous = 0;
  for (const char of text) {
    const cp = char.codePointAt(0)!;
    if (cp <= 32 || cp === 160) {
      spaces++;
      previous = 0;
    } else if (cp >= 48 && cp <= 57) {
      numbers++;
      if (previous !== 2) runs++;
      previous = 2;
    } else if (
      (cp >= 65 && cp <= 90) || (cp >= 97 && cp <= 122) ||
      (cp >= 192 && cp <= 591)
    ) {
      latin += cp > 127 ? 1.22 : 1;
      if (previous !== 1) runs++;
      previous = 1;
    } else if (
      (cp >= 0x2e80 && cp <= 0x9fff) || (cp >= 0xac00 && cp <= 0xd7af) ||
      (cp >= 0x20000 && cp <= 0x323af)
    ) {
      wide++;
      previous = 0;
    } else if (
      (cp >= 0x1f000 && cp <= 0x1faff) || cp === 0x200d || cp === 0xfe0f
    ) {
      glyphs++;
      previous = 0;
    } else if (cp < 128 || (cp >= 0x2000 && cp <= 0x206f)) {
      punctuation++;
      previous = 0;
    } else {
      other++;
      previous = 0;
    }
  }
  for (const profile of tokenProfiles) {
    const prose = Math.max(
      runs * .8,
      (latin + spaces * .65) / divisors[profile],
    );
    totals[profile] += 4 + Math.ceil(
      prose + punctuation * .46 + numbers * (profile === "gemini" ? .7 : .44) +
        wide * (profile === "gemini" ? 1.08 : 1.25) + other * .56 +
        glyphs * 1.65,
    );
  }
}

export function estimatePersonalTokens(
  chat: PersonalChat,
): PersonalTokenEstimate {
  const full = blank();
  for (const { text } of chat.messages) estimateText(text, full);
  if (!chat.compaction) {
    return { version: 2, full, context: full, compact: false };
  }
  const context = blank();
  // Use the same text assembly as inference, with no reads of attachment blobs.
  for (const { text } of personalContext(chat)) estimateText(text, context);
  return { version: 2, full, context, compact: true };
}

export function validPersonalTokenEstimate(
  value: unknown,
): value is PersonalTokenEstimate {
  if (!value || typeof value !== "object") return false;
  const count = value as PersonalTokenEstimate;
  return count.version === 2 && typeof count.compact === "boolean" &&
    [count.full, count.context].every((values) =>
      values &&
      tokenProfiles.every((profile) =>
        Number.isSafeInteger(values[profile]) && values[profile] >= 0
      )
    );
}
