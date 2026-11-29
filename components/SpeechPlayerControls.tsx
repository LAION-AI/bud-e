export type PlayState = "" | "loading" | "playing" | "paused" | "done";
export default function SpeechPlayerControls(
  { state, toggle, close }: {
    state: PlayState;
    toggle: () => void;
    close: () => void;
  },
) {
  if (!state) return null;
  return (
    <div
      class="flex flex-wrap items-center gap-2 rounded-xl border border-indigo-100 bg-indigo-50/70 p-3 text-sm text-indigo-950"
      data-speech-playback={state}
    >
      <span role="status">
        {state === "loading"
          ? "Audio wird vorbereitet …"
          : state === "paused"
          ? "Vorlesen pausiert"
          : state === "done"
          ? "Vorlesen beendet"
          : "Wird vorgelesen …"}
      </span>
      {state !== "done" && (
        <button
          type="button"
          class="rounded border border-indigo-200 bg-white px-2 py-1"
          onClick={toggle}
        >
          {state === "paused" ? "Weiter abspielen" : "Pause"}
        </button>
      )}
      <button
        type="button"
        class="rounded border border-indigo-200 bg-white px-2 py-1"
        onClick={close}
      >
        Audio schließen
      </button>
    </div>
  );
}
