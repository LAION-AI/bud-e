/** Public lesson recordings only. Never pass generation-job tokens to a reader. */
export interface LearningPodcast {
  src: string;
  language: "de" | "en";
  filename: string;
  transcript?: string;
  durationSeconds?: number;
}

/** Do not present a German-only recording as an English lesson's audio. */
export function podcastForLanguage(
  podcast: LearningPodcast | undefined,
  language: string,
): LearningPodcast | undefined {
  return podcast?.language === language ? podcast : undefined;
}

export function isLearningAudioUrl(
  value: unknown,
  extension: "mp3" | "txt",
): value is string {
  return typeof value === "string" &&
    new RegExp(`^/learning-audio/(?:[a-z0-9][a-z0-9-]{0,99}|bundle-[a-f0-9]{64}/${extension === "mp3" ? "audio" : "transcript"})\\.${extension}$`).test(
      value,
    );
}

export function isLearningAudioFilename(value: unknown): value is string {
  return typeof value === "string" &&
    /^[a-z0-9][a-z0-9-]{0,99}\.mp3$/.test(value);
}
