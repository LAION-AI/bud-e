import { useEffect, useRef, useState } from "preact/hooks";
import ClassroomCodeContent from "../components/ClassroomCodeContent.tsx";
import {
  readTestSse,
  TEST_MESSAGE_LIMIT,
  testHistory,
  type TestMessage,
  type TestStreamEvent,
} from "../utils/inklingTestProtocol.ts";

export default function InklingTestChat() {
  const [messages, setMessages] = useState<TestMessage[]>([]);
  const [draft, setDraft] = useState("");
  const [pending, setPending] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const request = useRef<AbortController | null>(null);
  const bottom = useRef<HTMLDivElement>(null);

  useEffect(() => () => request.current?.abort(), []);

  async function send() {
    const content = draft.trim();
    if (!content || content.length > TEST_MESSAGE_LIMIT || request.current) {
      return;
    }
    const controller = new AbortController();
    request.current = controller;
    setBusy(true);
    setDraft("");
    setError("");
    let reply = "";
    let complete = false;
    let botError = "";
    const next: TestMessage[] = [...messages, { role: "user", content }];
    setMessages(next);
    try {
      const response = await fetch("/api/inkling-test", {
        method: "POST",
        signal: controller.signal,
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ messages: testHistory(next) }),
      });
      if (!response.ok) {
        const result = await response.json().catch(() => ({}));
        throw new Error(result.error || "Der Testraum antwortet gerade nicht.");
      }
      if (!response.body) throw new Error("Der Antwortstrom fehlt.");
      await readTestSse(response.body, (data) => {
        const event = JSON.parse(data) as TestStreamEvent;
        if ("delta" in event) {
          reply += event.delta;
          setPending(reply);
        } else if ("error" in event) {
          botError = event.error;
          return false;
        } else if (event.done) {
          complete = true;
          if (event.truncated) {
            setError("Die Antwort hat ihre maximale Länge erreicht.");
          }
          return false;
        }
      });
      if (botError) throw new Error(botError);
      if (!complete) {
        throw new Error(
          "Die Antwort ist unvollständig. Du kannst es erneut versuchen.",
        );
      }
      setMessages([...next, { role: "assistant", content: reply }]);
    } catch (cause) {
      // A failed request should not become an unpaired turn in the next prompt.
      if (reply) setMessages([...next, { role: "assistant", content: reply }]);
      else {
        setMessages(messages);
        setDraft(content);
      }
      setError(
        controller.signal.aborted
          ? "Antwort gestoppt."
          : cause instanceof Error
          ? cause.message
          : "Die Anfrage ist fehlgeschlagen.",
      );
    } finally {
      request.current = null;
      setBusy(false);
      setPending("");
    }
  }

  useEffect(() => {
    if (messages.length) bottom.current?.scrollIntoView({ block: "nearest" });
  }, [messages.length, busy]);

  return (
    <section
      aria-label="Chat im Testraum"
      class="rounded-3xl bg-white/95 p-4 shadow-lg sm:p-6"
    >
      <div
        class="min-h-[28vh] max-h-[60vh] space-y-4 overflow-y-auto"
        aria-label="Unterhaltung"
      >
        {messages.length === 0 && (
          <p class="py-8 text-center text-slate-500">
            Schreib eine Nachricht, um das Modell auszuprobieren.
          </p>
        )}
        {messages.map((message, i) => (
          <article
            key={i}
            class={`rounded-2xl p-4 ${
              message.role === "user"
                ? "ml-3 bg-indigo-50 sm:ml-10"
                : "mr-3 bg-slate-50 sm:mr-10"
            }`}
          >
            <h2 class="mb-1 text-xs font-bold uppercase tracking-wide text-slate-500">
              {message.role === "user" ? "Du" : "Inkling"}
            </h2>
            {message.role === "user"
              ? <p class="whitespace-pre-wrap break-words">{message.content}</p>
              : <ClassroomCodeContent content={message.content} />}
          </article>
        ))}
        {busy && (
          <article
            aria-label="Inkling antwortet"
            class="mr-3 rounded-2xl bg-slate-50 p-4 sm:mr-10"
          >
            <h2 class="mb-1 text-xs font-bold uppercase tracking-wide text-slate-500">
              Inkling
            </h2>
            {pending
              ? <p class="whitespace-pre-wrap break-words">{pending}</p>
              : (
                <p role="status" class="text-slate-500">
                  Warte auf das Modell …
                </p>
              )}
          </article>
        )}
        <div ref={bottom} />
      </div>
      <form
        class="mt-4 border-t border-slate-200 pt-4"
        onSubmit={(e) => {
          e.preventDefault();
          void send();
        }}
      >
        {error && (
          <p
            role="alert"
            class="mb-3 rounded-lg bg-amber-50 p-3 text-sm text-amber-900"
          >
            {error}
          </p>
        )}
        <label for="inkling-test-draft" class="sr-only">Deine Nachricht</label>
        <textarea
          id="inkling-test-draft"
          rows={3}
          value={draft}
          disabled={busy}
          onInput={(e) => setDraft(e.currentTarget.value)}
          placeholder="Schreib deine Nachricht …"
          class="w-full resize-y rounded-2xl border border-slate-300 px-4 py-3 outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-100 disabled:bg-slate-50"
        />
        <div class="mt-3 flex flex-wrap items-center justify-between gap-2">
          <p class="text-xs text-slate-500">
            Textchat · Der Verlauf wird nicht gespeichert.
          </p>
          {busy
            ? (
              <button
                type="button"
                onClick={() => request.current?.abort()}
                class="rounded-xl border border-indigo-200 px-4 py-2 font-semibold text-indigo-800"
              >
                Stopp
              </button>
            )
            : (
              <button
                type="submit"
                disabled={!draft.trim() || draft.length > TEST_MESSAGE_LIMIT}
                class="rounded-xl bg-indigo-600 px-4 py-2 font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
              >
                Senden
              </button>
            )}
        </div>
        {draft.length > TEST_MESSAGE_LIMIT && (
          <p role="alert" class="mt-2 text-sm text-rose-700">
            Deine Nachricht ist zu lang. Kürze sie auf höchstens 16.000 Zeichen.
          </p>
        )}
      </form>
    </section>
  );
}
