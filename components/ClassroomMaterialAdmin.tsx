import { useEffect, useRef, useState } from "preact/hooks";
import {
  checkMaterialResponse,
  type ClassroomMaterial,
  materialKind,
  materialMime,
  materialSize,
  materialUrl,
  MAX_MATERIAL_BYTES,
} from "../utils/classroomMaterials.ts";

export default function ClassroomMaterialAdmin({ slug }: { slug: string }) {
  const [materials, setMaterials] = useState<ClassroomMaterial[]>([]);
  const [busy, setBusy] = useState("Lade Material …");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const input = useRef<HTMLInputElement>(null);
  const controller = useRef<AbortController>();

  async function refresh(signal?: AbortSignal) {
    const response = await fetch(
      materialUrl("materials", slug, { owner: "1" }),
      {
        signal,
        cache: "no-store",
      },
    );
    await checkMaterialResponse(response);
    const result = await response.json() as { materials: ClassroomMaterial[] };
    setMaterials(result.materials);
  }

  useEffect(() => {
    const aborter = new AbortController();
    controller.current = aborter;
    refresh(aborter.signal).catch((reason) => {
      if (!aborter.signal.aborted) setError(String(reason.message ?? reason));
    }).finally(() => {
      if (!aborter.signal.aborted) setBusy("");
    });
    return () => aborter.abort();
  }, [slug]);

  async function upload(files: File[]) {
    if (!files.length || busy) return;
    const signal = controller.current?.signal;
    const issues: string[] = [];
    let uploaded = 0;
    setError("");
    setNotice("");
    for (const file of files) {
      if (signal?.aborted) return;
      const kind = materialKind(file.name);
      if (!kind || file.size > MAX_MATERIAL_BYTES) {
        issues.push(`${file.name}: Bitte .docx oder .pptx bis 20 MB wählen.`);
        continue;
      }
      setBusy(`Lade ${file.name} hoch …`);
      try {
        const response = await fetch(materialUrl("material-upload", slug), {
          method: "POST",
          signal,
          body: file,
          headers: {
            "Content-Type": materialMime[kind],
            "X-Material-Name": encodeURIComponent(file.name),
          },
        });
        await checkMaterialResponse(response);
        const { material } = await response.json() as {
          material: ClassroomMaterial;
        };
        setMaterials((items) => [material, ...items]);
        uploaded++;
      } catch (reason) {
        if (signal?.aborted) return;
        issues.push(
          `${file.name}: ${
            reason instanceof Error ? reason.message : "Upload fehlgeschlagen."
          }`,
        );
      }
    }
    setBusy("");
    setError(issues.join(" "));
    if (uploaded) {
      setNotice(
        uploaded === 1
          ? "Eine Datei bereitgestellt."
          : `${uploaded} Dateien bereitgestellt.`,
      );
    }
  }

  async function remove(material: ClassroomMaterial) {
    if (
      busy ||
      !confirm(
        `„${material.name}“ aus dem Gruppenraum entfernen? Bereits geöffnete Kopien bleiben erhalten.`,
      )
    ) return;
    const signal = controller.current?.signal;
    setError("");
    setNotice("");
    setBusy("Entferne Datei …");
    try {
      const response = await fetch(
        materialUrl("material-delete", slug, { id: material.id }),
        {
          method: "POST",
          signal,
        },
      );
      await checkMaterialResponse(response);
      setMaterials((items) => items.filter((item) => item.id !== material.id));
      setNotice("Datei entfernt.");
    } catch (reason) {
      if (!signal?.aborted) {
        setError(
          reason instanceof Error
            ? reason.message
            : "Entfernen fehlgeschlagen.",
        );
      }
    } finally {
      if (!signal?.aborted) setBusy("");
    }
  }

  return (
    <section
      class="rounded-3xl bg-white/95 p-6 shadow-lg"
      aria-labelledby="room-material-title"
    >
      <div class="flex flex-wrap items-start justify-between gap-4">
        <div class="max-w-2xl">
          <h2 id="room-material-title" class="text-xl font-bold text-slate-900">
            Material für deine Gruppe
          </h2>
          <p class="mt-2 text-sm text-slate-600">
            Teile Word-Dokumente (.docx) und PowerPoint-Präsentationen (.pptx).
            Wenn der Raum geöffnet ist, findet die Gruppe die Dateien unter
            „Material aus dem Gruppenraum“ im passenden Editor.
          </p>
        </div>
        <button
          type="button"
          class="rounded-xl bg-indigo-600 px-4 py-2.5 font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
          disabled={!!busy}
          onClick={() => input.current?.click()}
        >
          Dateien bereitstellen
        </button>
        <input
          ref={input}
          type="file"
          multiple
          accept=".docx,.pptx"
          class="hidden"
          aria-label="Dateien für deine Gruppe wählen"
          onChange={(event) => {
            const files = Array.from(event.currentTarget.files ?? []);
            event.currentTarget.value = "";
            void upload(files);
          }}
        />
      </div>
      <p class="mt-3 text-xs text-slate-500">
        Bis zu 20 MB pro Datei, insgesamt 20 Dateien und 100 MB. Teile keine
        vertraulichen Inhalte: Bei geöffnetem Raum kann jeder mit dem Raumlink
        das Material öffnen. Lernende bearbeiten nur eigene Kopien.
      </p>
      {materials.length
        ? (
          <ul
            class="mt-4 divide-y divide-slate-100"
            aria-label="Bereitgestellte Dateien"
          >
            {materials.map((item) => (
              <li
                key={item.id}
                class="flex items-center justify-between gap-3 py-2.5"
              >
                <div class="min-w-0">
                  <p class="break-words text-sm font-semibold text-slate-800">
                    {item.name}
                  </p>
                  <p class="text-xs text-slate-500">
                    {item.kind === "docx" ? "Word" : "PowerPoint"} ·{" "}
                    {materialSize(item.size)}
                  </p>
                </div>
                <button
                  type="button"
                  class="rounded-lg border border-slate-200 px-3 py-1.5 text-sm font-semibold text-slate-600 hover:bg-red-50 hover:text-red-700 disabled:opacity-50"
                  aria-label={`${item.name} entfernen`}
                  disabled={!!busy}
                  onClick={() => void remove(item)}
                >
                  Entfernen
                </button>
              </li>
            ))}
          </ul>
        )
        : !busy
        ? (
          <p class="mt-4 text-sm text-slate-500">
            Noch kein Material bereitgestellt.
          </p>
        )
        : null}
      {busy || notice
        ? (
          <p role="status" class="mt-3 text-sm text-indigo-800">
            {busy || notice}
          </p>
        )
        : null}
      {error && (
        <p
          role="alert"
          class="mt-3 rounded-lg bg-rose-50 p-3 text-sm text-rose-800"
        >
          {error}
        </p>
      )}
    </section>
  );
}
