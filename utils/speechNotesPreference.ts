import { useEffect, useState } from "preact/hooks";
import { SPEECH_NOTES_KEY } from "./speechNotes.ts";

/** Same per-browser setting in the public chat and all rooms on bud-e.ai. */
export function useSpeechNotesPreference(): [boolean, (on: boolean) => void] {
  const [enabled, setEnabled] = useState(false);
  useEffect(() => {
    function sync(event?: StorageEvent) {
      if (event && event.key !== SPEECH_NOTES_KEY && event.key !== null) return;
      try {
        setEnabled(localStorage.getItem(SPEECH_NOTES_KEY) === "true");
      } catch { /* storage can be disabled */ }
    }
    sync();
    window.addEventListener("storage", sync);
    return () => window.removeEventListener("storage", sync);
  }, []);
  return [enabled, (on) => {
    setEnabled(on);
    try {
      localStorage.setItem(SPEECH_NOTES_KEY, String(on));
    } catch { /* the setting still works in this tab */ }
  }];
}
