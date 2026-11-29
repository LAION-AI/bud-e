import { useEffect, useRef, useState } from "preact/hooks";
import {
  checkMaterialResponse,
  type ClassroomMaterial,
  type ClassroomMaterialKind,
  materialMime,
  materialSize,
  materialUrl,
} from "../utils/classroomMaterials.ts";

/** Only mounted by an editor in a classroom. Imports create local copies. */
export default function ClassroomMaterialFiles(
  { slug, kind, disabled, onOpen }: {
    slug: string;
    kind: ClassroomMaterialKind;
    disabled?: boolean;
    onOpen: (file: File) => Promise<void>;
  },
) {
  const [items, setItems] = useState<ClassroomMaterial[]>([]);
  const [loading, setLoading] = useState(true);
  const [opening, setOpening] = useState<string | null>(null);
  const [error, setError] = useState("");
  const controller = useRef<AbortController>();

  async function refresh(signal?: AbortSignal) {
    setLoading(true);
    setError("");
    try {
      const response = await fetch(materialUrl("materials", slug, { kind }), {
        cache: "no-store",
        signal,
      });
      await checkMaterialResponse(response);
      const body = await response.json() as { materials: ClassroomMaterial[] };
      if (!signal?.aborted) setItems(body.materials);
    } catch (reason) {
      if (signal?.aborted) return;
      setItems([]);
      setError(
        reason instanceof Error
          ? reason.message
          : "Material konnte nicht geladen werden.",
      );
    } finally {
      if (!signal?.aborted) setLoading(false);
    }
  }

  useEffect(() => {
    const aborter = new AbortController();
    controller.current = aborter;
    void refresh(aborter.signal);
    return () => aborter.abort();
  }, [slug, kind]);

  async function open(item: ClassroomMaterial) {
    if (opening || disabled) return;
    const signal = controller.current?.signal;
    setOpening(item.id);
    setError("");
    try {
      const response = await fetch(
        materialUrl("material", slug, { id: item.id }),
        {
          signal,
          cache: "no-store",
        },
      );
      await checkMaterialResponse(response);
      const file = new File([await response.blob()], item.name, {
        type: materialMime[kind],
      });
      if (!signal?.aborted) await onOpen(file);
    } catch (reason) {
      if (!signal?.aborted) {
        setError(
          reason instanceof Error
            ? reason.message
            : "Datei konnte nicht geöffnet werden.",
        );
      }
    } finally {
      if (!signal?.aborted) setOpening(null);
    }
  }

  return (
    <section
      aria-label="Material aus dem Gruppenraum"
      class="space-y-2 rounded-lg border border-indigo-100 bg-indigo-50/80 p-2.5"
    >
      <div class="flex flex-wrap items-center justify-between gap-1.5">
        <h4 class="text-sm font-semibold text-indigo-950">
          Material aus dem Gruppenraum
        </h4>
        <button
          type="button"
          class="text-xs font-semibold text-indigo-700 underline disabled:opacity-50"
          disabled={loading || !!opening}
          onClick={() => void refresh(controller.current?.signal)}
        >
          Aktualisieren
        </button>
      </div>
      {loading
        ? (
          <p role="status" class="text-xs text-indigo-800">
            Lade Gruppenmaterial …
          </p>
        )
        : !items.length && !error
        ? (
          <p class="text-xs text-slate-600">
            Für diesen Raum sind noch keine Dateien bereitgestellt.
          </p>
        )
        : null}
      {items.length > 0 && (
        <>
          <p class="text-xs text-indigo-900">
            Öffne eine Datei als eigene Kopie.
          </p>
          <ul class="space-y-1">
            {items.map((item) => (
              <li key={item.id}>
                <button
                  type="button"
                  class="w-full rounded-md bg-white px-2 py-1.5 text-left hover:bg-indigo-100 disabled:opacity-50"
                  disabled={disabled || !!opening}
                  onClick={() => void open(item)}
                >
                  <span class="block break-words text-sm font-medium text-slate-800">
                    {item.name}
                  </span>
                  <span class="text-xs text-slate-500">
                    {opening === item.id ? "Öffne …" : materialSize(item.size)}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        </>
      )}
      {error && <p role="alert" class="text-xs text-rose-800">{error}</p>}
    </section>
  );
}
