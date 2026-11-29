import { useEffect, useRef, useState } from "preact/hooks";
import {
  MAX_PERSONAL_IMAGE_REFERENCES,
  type PersonalGalleryImage,
  personalImageDownloadName,
} from "../utils/personalImages.ts";

export type PersonalGalleryMode = "browse" | "references";
export type PersonalImagePanel =
  | { kind: "gallery"; mode?: PersonalGalleryMode }
  | {
    kind: "viewer";
    id: string;
    fromGallery?: PersonalGalleryMode;
    full?: boolean;
  };

type Props = {
  panel: PersonalImagePanel | null;
  entries: PersonalGalleryImage[];
  images: Record<string, string>;
  selected: string[];
  uploads: number;
  editable: boolean;
  onPanel: (panel: PersonalImagePanel | null) => void;
  onSelect: (id: string, selected: boolean) => void;
};

const control =
  "rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm font-semibold text-slate-800 hover:bg-indigo-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-600";

export default function PersonalImageDialog(
  { panel, entries, images, selected, uploads, editable, onPanel, onSelect }:
    Props,
) {
  const dialog = useRef<HTMLDialogElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const [filter, setFilter] = useState<"all" | PersonalGalleryImage["kind"]>(
    "all",
  );
  const view = panel?.kind === "viewer" ? panel : undefined;
  const browse = panel?.kind === "gallery" && panel.mode === "browse";
  const full = !!view?.full;
  const item = view && entries.find(({ id }) => id === view.id);
  const src = view && images[view.id];
  const used = selected.length + uploads;
  const filtered = filter === "all"
    ? entries
    : entries.filter(({ kind }) => kind === filter);
  const neighbours = view?.fromGallery === "browse" ? filtered : entries;
  const position = view ? neighbours.findIndex(({ id }) => id === view.id) : -1;
  const isReference = !!view && selected.includes(view.id);
  const openViewer = (id: string, mode: PersonalGalleryMode) =>
    onPanel({ kind: "viewer", id, fromGallery: mode, full: true });
  const step = (direction: -1 | 1) => {
    const candidate = neighbours[position + direction];
    if (view && position !== -1 && candidate) {
      onPanel({ ...view, id: candidate.id });
    }
  };
  useEffect(() => {
    const element = dialog.current;
    if (!element) return;
    if (panel) {
      if (!element.open) element.showModal();
      heading.current?.focus();
    } else if (element.open) {
      element.close();
    }
    if (!panel) setFilter("all");
  }, [panel]);

  return (
    <dialog
      ref={dialog}
      aria-labelledby="personal-image-panel-title"
      data-personal-image-panel={panel?.kind}
      data-personal-fullscreen={full ? "true" : undefined}
      onClose={() => onPanel(null)}
      onClick={(event) => {
        if (event.target === event.currentTarget) onPanel(null);
      }}
      onKeyDown={(event) => {
        if (
          !view || event.altKey || event.ctrlKey || event.metaKey ||
          event.shiftKey
        ) return;
        if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
          event.preventDefault();
          step(event.key === "ArrowLeft" ? -1 : 1);
        }
      }}
      class={`m-auto overflow-hidden border border-slate-200 bg-white p-0 text-slate-900 shadow-2xl backdrop:bg-slate-950/75 ${
        full ? "rounded-none border-0" : "rounded-2xl"
      }`}
      style={view
        ? {
          width: full ? "100vw" : "80vw",
          height: full ? "100dvh" : "80dvh",
          maxWidth: "none",
          maxHeight: "none",
        }
        : { width: "min(860px, 92vw)", maxHeight: "86dvh" }}
    >
      {panel && (
        <div
          class={`flex min-h-0 flex-col ${view ? "h-full" : "max-h-[86dvh]"}`}
        >
          <header class="shrink-0 border-b border-slate-200 px-4 py-3 sm:px-5">
            <div class="flex flex-wrap items-center gap-2">
              <h2
                id="personal-image-panel-title"
                ref={heading}
                tabIndex={-1}
                class="mr-auto min-w-0 break-words text-base font-bold sm:text-lg"
              >
                {view
                  ? item?.name ?? "Bild ansehen"
                  : "Bilder aus dieser Unterhaltung"}
              </h2>
              {view?.fromGallery && (
                <button
                  type="button"
                  class={control}
                  onClick={() =>
                    onPanel({ kind: "gallery", mode: view.fromGallery })}
                >
                  ← Zur Galerie
                </button>
              )}
              {view && (
                <>
                  <button
                    type="button"
                    class={control}
                    disabled={!src || !editable ||
                      (!isReference && used >= MAX_PERSONAL_IMAGE_REFERENCES)}
                    aria-pressed={isReference}
                    data-personal-viewer-reference
                    onClick={() => onSelect(view.id, !isReference)}
                  >
                    {isReference
                      ? "Referenz entfernen"
                      : "Als Bildreferenz verwenden"}
                  </button>
                  {!view.fromGallery && (
                    <button
                      type="button"
                      class={control}
                      aria-pressed={full}
                      onClick={() => onPanel({ ...view, full: !full })}
                    >
                      {full ? "Vollbild verlassen" : "Vollbild"}
                    </button>
                  )}
                </>
              )}
              {src && view && (
                <a
                  class={control}
                  href={src}
                  download={personalImageDownloadName(view.id, item?.name)}
                >
                  ↓ Bild herunterladen
                </a>
              )}
              <button
                type="button"
                class={control}
                aria-label="Bildfenster schließen"
                onClick={() => onPanel(null)}
              >
                ✕
              </button>
            </div>
            {!view && (
              <div class="mt-2 text-sm text-slate-600">
                <p>
                  {browse
                    ? "Öffne ein Vorschaubild im Vollbild. Dort kannst du es herunterladen oder als Referenz verwenden."
                    : "Klicke auf die Vorschaubilder, um sie für die nächste Nachricht auszuwählen."}
                </p>
                <p
                  class="mt-1 font-semibold text-indigo-800"
                  aria-live="polite"
                >
                  {selected.length} aus der Galerie ausgewählt
                  {uploads > 0 ? ` · ${uploads} neu angehängt` : ""}
                  {" · "}
                  {used}/{MAX_PERSONAL_IMAGE_REFERENCES} Bildplätze belegt
                </p>
              </div>
            )}
            {view && position >= 0 && neighbours.length > 1 && (
              <nav
                aria-label="Bilder durchblättern"
                class="mt-2 flex items-center justify-center gap-3 text-xs text-slate-600"
              >
                <button
                  type="button"
                  class={control + " !px-2 !py-1"}
                  disabled={position === 0}
                  aria-label="Vorheriges Bild"
                  onClick={() => step(-1)}
                >
                  ←
                </button>
                <span aria-live="polite">
                  {position + 1} von {neighbours.length}
                </span>
                <button
                  type="button"
                  class={control + " !px-2 !py-1"}
                  disabled={position >= neighbours.length - 1}
                  aria-label="Nächstes Bild"
                  onClick={() => step(1)}
                >
                  →
                </button>
              </nav>
            )}
            {view && !isReference && used >= MAX_PERSONAL_IMAGE_REFERENCES && (
              <p class="mt-2 text-xs text-slate-600">
                Alle drei Bildplätze sind belegt. Entferne eine Referenz, um
                dieses Bild auszuwählen.
              </p>
            )}
            {browse && (
              <div
                class="mt-3 flex flex-wrap gap-2"
                role="group"
                aria-label="Bilder filtern"
              >
                {([["all", "Alle"], ["generated", "Generiert"], [
                  "uploaded",
                  "Hochgeladen",
                ]] as const).map(([id, label]) => (
                  <button
                    type="button"
                    key={id}
                    aria-pressed={filter === id}
                    class={`rounded-full border px-3 py-1 text-xs font-semibold ${
                      filter === id
                        ? "border-indigo-700 bg-indigo-700 text-white"
                        : "border-slate-200 bg-slate-50 text-slate-700 hover:bg-indigo-50"
                    }`}
                    onClick={() => setFilter(id)}
                  >
                    {label}
                  </button>
                ))}
              </div>
            )}
          </header>
          {view
            ? (
              <div class="flex min-h-0 flex-1 items-center justify-center bg-slate-950 p-2 sm:p-4">
                {src
                  ? (
                    <img
                      src={src}
                      alt={item?.name ?? "Bildvorschau"}
                      class="h-full w-full object-contain"
                    />
                  )
                  : (
                    <p class="text-sm text-white">
                      Das Bild ist noch nicht verfügbar.
                    </p>
                  )}
              </div>
            )
            : (
              <>
                <div class="min-h-0 overflow-y-auto p-4 sm:p-5">
                  {!(browse ? filtered : entries).length
                    ? (
                      <p class="rounded-xl bg-slate-50 p-4 text-sm text-slate-600">
                        {!entries.length
                          ? "Hier erscheinen die Bilder, die du in dieser Unterhaltung hochlädst oder erzeugst."
                          : "Keine Bilder mit diesem Filter."}
                      </p>
                    )
                    : (
                      <div class="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4">
                        {(browse ? filtered : entries).map((entry, at) => {
                          const checked = selected.includes(entry.id);
                          const disabled = !editable || !images[entry.id] ||
                            (!checked && used >= MAX_PERSONAL_IMAGE_REFERENCES);
                          if (browse) {
                            return (
                              <button
                                type="button"
                                key={entry.id}
                                data-personal-gallery-item={entry.id}
                                aria-label={`Bild im Vollbild ansehen: ${entry.name}`}
                                disabled={!images[entry.id]}
                                class="group min-w-0 overflow-hidden rounded-xl border border-slate-200 bg-white p-1.5 text-left shadow-sm transition hover:border-indigo-400 hover:bg-indigo-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-600"
                                onClick={() => openViewer(entry.id, "browse")}
                              >
                                <span class="relative block aspect-square overflow-hidden rounded-lg bg-slate-100">
                                  {images[entry.id]
                                    ? (
                                      <img
                                        src={images[entry.id]}
                                        alt=""
                                        loading="lazy"
                                        class="h-full w-full object-cover transition group-hover:scale-105 motion-reduce:transform-none"
                                      />
                                    )
                                    : (
                                      <span class="flex h-full items-center justify-center px-2 text-center text-xs text-slate-600">
                                        Wird entschlüsselt …
                                      </span>
                                    )}
                                  {checked && (
                                    <span class="absolute bottom-1 right-1 rounded-full bg-indigo-800 px-2 py-1 text-[11px] font-semibold text-white">
                                      Referenz
                                    </span>
                                  )}
                                </span>
                                <span
                                  class="mt-1.5 block truncate px-1 text-xs font-semibold"
                                  title={entry.name}
                                >
                                  {entry.name}
                                </span>
                                <span class="block px-1 text-[11px] text-slate-600">
                                  {entry.kind === "generated"
                                    ? "Generiert"
                                    : "Hochgeladen"}
                                </span>
                              </button>
                            );
                          }
                          return (
                            <div
                              key={entry.id}
                              data-personal-gallery-item={entry.id}
                              class="min-w-0"
                            >
                              <label
                                class={`block rounded-xl border p-1 focus-within:ring-2 focus-within:ring-indigo-500 ${
                                  checked
                                    ? "border-indigo-600 bg-indigo-50"
                                    : "border-slate-200"
                                } ${
                                  disabled
                                    ? "cursor-default"
                                    : "cursor-pointer hover:bg-indigo-50"
                                }`}
                              >
                                <span class="relative block aspect-square overflow-hidden rounded-lg bg-slate-100">
                                  {images[entry.id]
                                    ? (
                                      <img
                                        src={images[entry.id]}
                                        alt=""
                                        loading="lazy"
                                        class="h-full w-full object-cover"
                                      />
                                    )
                                    : (
                                      <span class="flex h-full items-center justify-center px-2 text-center text-xs text-slate-600">
                                        Wird entschlüsselt …
                                      </span>
                                    )}
                                  <input
                                    type="checkbox"
                                    checked={checked}
                                    disabled={disabled}
                                    aria-label={`Bild ${
                                      at + 1
                                    } als Referenz: ${entry.name}`}
                                    onChange={(event) =>
                                      onSelect(
                                        entry.id,
                                        event.currentTarget.checked,
                                      )}
                                    class="absolute right-2 top-2 h-5 w-5 accent-indigo-700"
                                  />
                                </span>
                                <span
                                  class="mt-1 block truncate px-1 text-xs font-semibold"
                                  title={entry.name}
                                >
                                  {entry.name}
                                </span>
                                <span class="block px-1 text-[11px] text-slate-600">
                                  {entry.kind === "generated"
                                    ? "Generiert"
                                    : "Hochgeladen"}
                                </span>
                              </label>
                              <button
                                type="button"
                                disabled={!images[entry.id]}
                                class="mt-1 px-1 text-xs font-semibold text-indigo-800 underline disabled:opacity-40"
                                onClick={() =>
                                  openViewer(entry.id, "references")}
                              >
                                Groß ansehen
                              </button>
                            </div>
                          );
                        })}
                      </div>
                    )}
                </div>
                <footer class="flex shrink-0 items-center justify-between gap-3 border-t border-slate-200 px-4 py-3">
                  <p class="text-xs text-slate-600">
                    {browse
                      ? `${entries.length} ${
                        entries.length === 1 ? "Bild" : "Bilder"
                      } in dieser Unterhaltung.`
                      : "Die Auswahl wird erst beim Absenden verwendet."}
                  </p>
                  <button
                    type="button"
                    class={control}
                    onClick={() => onPanel(null)}
                  >
                    Fertig
                  </button>
                </footer>
              </>
            )}
        </div>
      )}
    </dialog>
  );
}
