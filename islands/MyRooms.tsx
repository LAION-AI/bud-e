import { useEffect, useRef, useState } from "preact/hooks";
import ClassroomAdmin from "./ClassroomAdmin.tsx";
import PersonalRoom from "./PersonalRoom.tsx";
import { rememberedRoom } from "../utils/personalDevice.ts";

export default function MyRooms() {
  const [kind, setKind] = useState<"classroom" | "personal">("classroom");
  const [opened, setOpened] = useState(false);
  const manuallySelected = useRef(false);
  useEffect(() => {
    let cancelled = false;
    void rememberedRoom().then((entry) => {
      if (entry && !cancelled && !manuallySelected.current) setKind("personal");
    }).catch(() => {});
    return () => { cancelled = true; };
  }, []);
  return (
    <div class="mx-auto w-full max-w-6xl">
      {!opened && (
        <>
          <h1 class="mb-2 text-3xl font-bold text-slate-900">
            Dein Buddy. Dein Raum.
          </h1>
          <p class="mb-6 text-slate-600">
            Teile einen Gruppenraum oder öffne deinen persönlichen,
            verschlüsselten Chat auf all deinen Geräten.
          </p>
          <div
            class="mb-7 grid gap-3 sm:grid-cols-2"
            role="tablist"
            aria-label="Art des Raums"
          >
            <button
              type="button"
              role="tab"
              aria-selected={kind === "classroom"}
              class={`rounded-2xl border p-4 text-left ${
                kind === "classroom"
                  ? "border-indigo-400 bg-indigo-50 ring-2 ring-indigo-100"
                  : "border-slate-200 bg-white"
              }`}
              onClick={() => { manuallySelected.current = true; setKind("classroom"); }}
            >
              <span class="block font-bold text-slate-900">👥 Gruppenraum</span>
              <span class="mt-1 block text-sm text-slate-500">
                Du verwaltest den Key. Deine Gruppe nutzt den gemeinsamen Link.
              </span>
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={kind === "personal"}
              class={`rounded-2xl border p-4 text-left ${
                kind === "personal"
                  ? "border-indigo-400 bg-indigo-50 ring-2 ring-indigo-100"
                  : "border-slate-200 bg-white"
              }`}
              onClick={() => { manuallySelected.current = true; setKind("personal"); }}
            >
              <span class="block font-bold text-slate-900">
                🔒 Persönlicher Raum
              </span>
              <span class="mt-1 block text-sm text-slate-500">
                Nur mit deinem Passwort. Chats und Bilder verschlüsselt
                synchronisieren.
              </span>
            </button>
          </div>
        </>
      )}
      {kind === "classroom"
        ? <ClassroomAdmin brand="Buddy" />
        : <PersonalRoom registration onOpened={() => setOpened(true)} />}
    </div>
  );
}
