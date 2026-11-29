export default function SpeechNotesToggle(
  { enabled, onToggle, lang = "de" }: {
    enabled: boolean;
    onToggle: () => void;
    lang?: string;
  },
) {
  return (
    <button
      type="button"
      data-speech-notes
      aria-pressed={enabled}
      onClick={onToggle}
      class={`rounded-xl border px-3 py-1.5 text-sm transition ${
        enabled
          ? "border-indigo-700 bg-indigo-700 text-white"
          : "border-slate-300 bg-white text-slate-700 hover:bg-slate-100"
      }`}
      title={lang === "de"
        ? "Beim Vorlesen auslassen. Hinweise in { … } bleiben im Chat sichtbar."
        : "Skip text in { … } while reading aloud. It stays visible in chat."}
    >
      <span aria-hidden="true">{"{ }"}</span>{" "}
      {lang === "de" ? "Klammertext überspringen" : "Skip text in braces"}
    </button>
  );
}
