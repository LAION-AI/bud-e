import { useState } from "preact/hooks";
import { codeFile } from "../utils/codeDownload.ts";

async function copyCode(value: string) {
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(value);
      return;
    }
  } catch { /* Older/restricted browsers can use local selection. */ }
  const previous = document.activeElement;
  const input = document.createElement("textarea");
  input.value = value;
  input.style.position = "fixed";
  input.style.opacity = "0";
  document.body.appendChild(input);
  input.select();
  try {
    if (!document.execCommand("copy")) throw new Error("Clipboard denied");
  } finally {
    input.remove();
    if (previous instanceof HTMLElement) previous.focus();
  }
}

export default function CodeBlock(
  { code, language = "", incomplete = false, index = 1 }: {
    code: string;
    language?: string;
    incomplete?: boolean;
    index?: number;
  },
) {
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState("");
  const file = codeFile(language, code, index);
  return (
    <div class="my-2 overflow-hidden rounded-lg border border-gray-700 bg-gray-900 text-left text-white">
      <div class="flex flex-wrap items-center justify-between gap-2 bg-gray-800 px-3 py-1 text-xs text-gray-200">
        <span class="font-mono">{language || "Code"}</span>
        <div class="flex gap-2">
          <button
            type="button"
            class="rounded border border-gray-600 px-2 py-1 hover:bg-gray-700"
            title="Code in die Zwischenablage kopieren"
            onClick={async () => {
              try {
                await copyCode(code);
                setError("");
                setCopied(true);
                setTimeout(() => setCopied(false), 1600);
              } catch {
                setError(
                  "Kopieren wurde blockiert. Bitte den Code markieren und mit Strg+C kopieren.",
                );
              }
            }}
          >
            {copied ? "Kopiert ✓" : "Kopieren"}
          </button>
          <button
            type="button"
            disabled={incomplete}
            aria-label={`Code als .${file.ext} herunterladen`}
            title={incomplete
              ? "Der Codeblock ist noch nicht abgeschlossen."
              : `${file.filename} herunterladen – wird nicht automatisch ausgeführt`}
            class="inline-flex items-center gap-1 rounded border border-gray-600 px-2 py-1 hover:bg-gray-700 disabled:opacity-40"
            onClick={() => {
              let url = "";
              try {
                url = URL.createObjectURL(
                  new Blob([code], { type: file.mime }),
                );
                const a = document.createElement("a");
                a.href = url;
                a.download = file.filename;
                document.body.appendChild(a);
                a.click();
                a.remove();
                setError("");
              } catch {
                setError(
                  "Download nicht möglich. Du kannst den Code kopieren und in einem Texteditor speichern.",
                );
              } finally {
                if (url) setTimeout(() => URL.revokeObjectURL(url), 60000);
              }
            }}
          >
            <svg
              aria-hidden="true"
              width="16"
              height="16"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              stroke-width="2"
            >
              <path d="M12 3v12m-5-5 5 5 5-5M5 16v5h14v-5" />
            </svg>.{file.ext}
          </button>
        </div>
      </div>
      <pre class="overflow-x-auto p-3 text-sm leading-relaxed"><code>{code}</code></pre>
      {incomplete && (
        <p class="px-3 pb-2 text-xs text-amber-200">
          Der Codeblock hat keinen Abschluss. Die Antwort könnte unvollständig
          sein; der Download ist noch gesperrt.
        </p>
      )}
      {error && (
        <p role="status" class="px-3 pb-2 text-xs text-amber-200">{error}</p>
      )}
    </div>
  );
}
