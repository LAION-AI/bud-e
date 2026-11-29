import { useEffect, useRef, useState } from "preact/hooks";
import type { LearningPodcast as Recording } from "../utils/learningAudio.ts";

/** Kept outside the scrolling/page-keyed content, so turning a page does not interrupt audio. */
export default function LearningPodcast(
  { podcast, lang }: { podcast: Recording; lang: string },
) {
  const audio = useRef<HTMLAudioElement>(null);
  const [failed, setFailed] = useState(false);
  const de = lang === "de";
  useEffect(() => {
    const element = audio.current;
    return () => {
      // Removed audio elements can otherwise keep playing in some browsers.
      element?.pause();
      element?.removeAttribute("src");
      element?.load();
    };
  }, []);
  const language = podcast.language === "de"
    ? (de ? "Deutsch" : "German")
    : (de ? "Englisch" : "English");
  const seconds = Math.round(podcast.durationSeconds ?? 0);
  const duration = seconds
    ? `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`
    : "";
  return (
    <section
      aria-label={de ? "Podcast zum Lernpfad" : "Learning path podcast"}
      class="shrink-0 border-t border-violet-200 bg-violet-50 px-3 py-2 sm:px-4"
    >
      <div class="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-violet-950">
        <span class="font-semibold">
          🎧 {de ? "Lernpodcast" : "Learning podcast"} · {language}
          {duration ? ` · ${duration}` : ""}
        </span>
        <span class="text-violet-700">
          {de ? "KI-generiert" : "AI-generated"}
        </span>
        <a
          class="ml-auto rounded px-1 py-1 font-semibold underline focus-visible:outline"
          href={podcast.src}
          download={podcast.filename}
        >
          {de ? "MP3 herunterladen" : "Download MP3"}
        </a>
        {podcast.transcript && (
          <a
            class="rounded px-1 py-1 underline focus-visible:outline"
            href={podcast.transcript}
            target="_blank"
            rel="noopener noreferrer"
          >
            {de ? "Hörskript" : "Script"}
          </a>
        )}
      </div>
      <audio
        ref={audio}
        src={podcast.src}
        controls
        preload="none"
        aria-label={de ? "Lernpodcast abspielen" : "Play learning podcast"}
        class="mt-1 h-10 w-full"
        onError={() => setFailed(true)}
      >
        {de
          ? "Dein Browser unterstützt den Player nicht. Nutze den MP3-Download."
          : "Your browser cannot use this player. Use the MP3 download."}
      </audio>
      {failed && (
        <div
          role="alert"
          class="mt-1 flex flex-wrap items-center gap-2 text-xs text-red-800"
        >
          <span>
            {de
              ? "Der Podcast konnte nicht geladen werden. Prüfe die Verbindung oder nutze den Download."
              : "The podcast could not be loaded. Check your connection or use the download."}
          </span>
          <button
            type="button"
            class="rounded border border-red-300 bg-white px-2 py-1 font-semibold"
            onClick={() => {
              setFailed(false);
              audio.current?.load();
            }}
          >
            {de ? "Erneut laden" : "Reload audio"}
          </button>
        </div>
      )}
    </section>
  );
}

export function PodcastIcon() {
  return (
    <svg
      width="16"
      height="16"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      stroke-width="2"
      aria-hidden="true"
    >
      <path d="M3 14v-3a9 9 0 0 1 18 0v3" />
      <rect x="2" y="12" width="5" height="9" rx="2" />
      <rect x="17" y="12" width="5" height="9" rx="2" />
    </svg>
  );
}
