import { useEffect, useRef, useState } from "preact/hooks";
import type { PlayState } from "../components/SpeechPlayerControls.tsx";
import {
  fatalSpeechError,
  SpeechHttpError,
  type SpeechJob,
  speechRetryAfter,
} from "./speechQueue.ts";
import { SpeechPlayer } from "./speechPlayer.ts";

export function classroomSpeechJob(slug: string, text: string): SpeechJob {
  return async (signal) => {
    const response = await fetch("/api/classroom-media", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ slug, kind: "tts", text, progressive: true }),
      signal,
    });
    if (!response.ok) {
      const body = await response.json().catch(() => null);
      throw new SpeechHttpError(
        response.status,
        body?.error || "Sprachausgabe nicht verfügbar.",
        speechRetryAfter(response.headers.get("Retry-After")),
      );
    }
    return response;
  };
}

export function useSpeechPlayback(report: (message: string) => void) {
  const player = useRef<SpeechPlayer | null>(null);
  const [state, setState] = useState<PlayState>("");
  function close() {
    player.current?.close();
    player.current = null;
    setState("");
  }
  function start(jobs: SpeechJob[]) {
    if (!jobs.length) {
      report("In dieser Antwort ist kein Text zum Vorlesen.");
      return;
    }
    close();
    report("");
    try {
      const next = new SpeechPlayer(setState);
      player.current = next;
      const failures: number[] = [];
      let lastError = "";
      let stopped = false;
      void next.run(jobs, {
        onFailure: (index, cause) => {
          failures.push(index + 1);
          lastError = cause instanceof Error ? cause.message : "";
          stopped = fatalSpeechError(cause);
        },
      }).then((count) => {
        if (player.current !== next) return;
        if (!count) {
          close();
          report(lastError || "Es konnte kein Audio erzeugt werden.");
        } else if (stopped) {
          report(
            `Vorlesen ab Abschnitt ${failures.at(-1)} pausiert: ${
              lastError || "Der Anbieter ist im Moment nicht verfügbar."
            }`,
          );
        } else if (failures.length) {
          const missing = failures.slice(0, 5).join(", ") +
            (failures.length > 5 ? ", …" : "");
          report(
            `Vorlesen: ${failures.length} von ${jobs.length} Abschnitten fehlen nach erneuten Versuchen (${missing}). ${lastError} Die Textantwort ist vollständig im Chat.`,
          );
        }
      }).catch((cause) => {
        if (player.current !== next) return;
        close();
        report(
          cause instanceof Error ? cause.message : "Vorlesen fehlgeschlagen.",
        );
      });
    } catch (cause) {
      report(
        cause instanceof Error
          ? cause.message
          : "Vorlesen ist in diesem Browser nicht verfügbar.",
      );
    }
  }
  useEffect(() => () => player.current?.close(), []);
  return { state, start, close, toggle: () => player.current?.toggle() };
}
