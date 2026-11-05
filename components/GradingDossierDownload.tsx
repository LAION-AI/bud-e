import { useEffect, useMemo, useRef, useState } from "preact/hooks";
import type { GradingSession } from "../utils/gradingBatch.ts";
import {
  buildGradingDossier,
  gradingDossierWorks,
} from "../utils/gradingDossier.ts";
import { gradingEvidenceWarnings } from "../utils/gradingEvidence.ts";
import type { SourceDoc } from "../utils/grading.ts";
import { gradingOriginalImage } from "../utils/gradingOriginals.ts";
import {
  createGradingFileCache,
  type OriginalRenderer,
} from "../utils/gradingDownloadCache.ts";
import {
  gradingExportBlocks,
  gradingExportSheets,
} from "../utils/gradingExports.ts";
import { GradingInfo } from "./GradingHelp.tsx";

const button =
  "rounded-xl border border-indigo-300 bg-white px-4 py-2 text-sm font-semibold text-indigo-800 disabled:opacity-40";
export default function GradingDossierDownload(
  { session, criteria, renderOriginal = gradingOriginalImage }: {
    session: GradingSession;
    criteria: string;
    renderOriginal?: OriginalRenderer;
  },
) {
  const [working, setWorking] = useState(false),
    [status, setStatus] = useState(""),
    [error, setError] = useState("");
  const [warnings, setWarnings] = useState<string[]>([]);
  const [teacherNotes, setTeacherNotes] = useState<string[]>([]);
  const [preparation, setPreparation] = useState(
    "Downloads werden im Hintergrund vorbereitet …",
  );
  const files = useMemo(
    () =>
      createGradingFileCache((pdf, progress) =>
        buildGradingDossier(session, criteria, pdf, progress, renderOriginal)
      ),
    [session, criteria, renderOriginal],
  );
  const currentFiles = useRef<typeof files | null>(files);
  currentFiles.current = files;
  useEffect(() => {
    let stopped = false;
    setPreparation("PDF und Word werden im Hintergrund vorbereitet …");
    const timer = setTimeout(() => {
      void (async () => {
        for (const pdf of [true, false]) {
          if (stopped) return;
          try {
            await files.get(pdf, (message) => {
              if (!stopped) setPreparation(message);
            });
            if (!stopped) {
              setPreparation(
                pdf
                  ? "PDF bereit · Word wird vorbereitet …"
                  : files.has(true) && files.has(false)
                  ? "PDF und Word sind zum Download vorbereitet."
                  : "Die Seiten sind vorbereitet. Sehr große Dateien werden zum Schutz des Browsers beim Download zusammengestellt.",
              );
            }
          } catch {
            if (!stopped) {
              setPreparation(
                "Die Vorbereitung ist noch nicht vollständig. Beim Klick auf Download wird es erneut versucht; deine Korrektur bleibt erhalten.",
              );
            }
            return;
          }
          await new Promise((resolve) => setTimeout(resolve, 20));
        }
      })();
    }, 100);
    return () => {
      stopped = true;
      clearTimeout(timer);
      files.dispose();
      if (currentFiles.current === files) currentFiles.current = null;
    };
  }, [files]);
  const uncertainGroups = session.papers.filter((paper) =>
    !paper.ignored &&
    /unsicher|unbekannt|unleser|im Zweifel|nicht sicher|möglicherweise|ungeklärt|\[\?/i
      .test(`${paper.student} ${paper.note ?? ""}`)
  );
  useEffect(() => {
    let stopped = false;
    void gradingDossierWorks(session, criteria).then((works) => {
      if (!stopped) {
        setTeacherNotes(
          works.flatMap((work) =>
            work.report
              ? gradingExportSheets(gradingExportBlocks(work.report)).flatMap((
                sheet,
              ) =>
                sheet.teacherNotes.filter((note) =>
                  /^Prüfhinweise? für die Lehrkraft:/i.test(note)
                ).map((note) => `${work.id} · ${work.paper.student}: ${note}`)
              )
              : []
          ),
        );
        setWarnings(
          works.flatMap((work) =>
            work.report
              ? gradingEvidenceWarnings(
                work.pages.map((p) => p.transcript),
                work.report,
              ).map((w) => `${work.id}: ${w}`)
              : []
          ),
        );
      }
    }).catch(() => {}); // A precise mapping error is shown if export is attempted.
    return () => {
      stopped = true;
    };
  }, [session, criteria]);
  async function download(pdf: boolean) {
    setWorking(true);
    setError("");
    setStatus("Seitenzuordnung wird geprüft …");
    try {
      // Validate even a prepared file; never hand out mismatched/stale reports.
      await gradingDossierWorks(session, criteria);
      const bytes = await files.get(pdf, setStatus);
      if (currentFiles.current !== files) return;
      const url = URL.createObjectURL(
        new Blob([bytes], {
          type: pdf
            ? "application/pdf"
            : "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        }),
      );
      const link = document.createElement("a");
      link.href = url;
      link.download = `Korrekturvorschlaege-mit-Originalen.${
        pdf ? "pdf" : "docx"
      }`;
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 60_000);
      setStatus(
        "Feedback mit Originalen heruntergeladen. Die Datei enthält alle Arbeiten – gib jedem Schüler nur seinen eigenen Teil.",
      );
    } catch (cause) {
      if (currentFiles.current !== files) return;
      setError(
        (cause instanceof Error ? cause.message : "Download fehlgeschlagen.") +
          " Deine Ergebnisse bleiben erhalten. Du kannst den Download erneut versuchen oder zuerst den Zwischenstand sichern.",
      );
      setStatus("");
    } finally {
      if (currentFiles.current) setWorking(false);
    }
  }
  return (
    <section
      class="my-4 rounded-xl border border-indigo-200 bg-indigo-50 p-4"
      aria-label="Prüfmappe herunterladen"
    >
      <h4 class="font-semibold text-indigo-950">
        Fertig zum Prüfen: Feedback mit Originalen
        <GradingInfo
          label="Prüfmappe und Schüler-Feedback"
          text="Je Schüler zuerst die gesamte Rückmeldung, danach alle zugehörigen Originalseiten. Die Abschriften sind nicht enthalten. Word (.docx) kannst du bearbeiten, PDF ansehen und drucken. Namen und Original-IDs verbinden Feedback und Scans. Prüfe alles vor der Weitergabe und teile nur den Teil der jeweiligen Person. Downloads sind unverschlüsselt."
        />
      </h4>
      <p class="mt-2 text-sm text-slate-700">
        Je Schüler:{" "}
        <strong>gesamtes Feedback → alle zugehörigen Originalseiten</strong>.
        Auch mehrseitige Arbeiten bleiben zusammen und in der richtigen
        Reihenfolge. Keine Abschriften dazwischen.
      </p>
      <div class="mt-3 flex flex-wrap gap-2">
        <button
          type="button"
          class={button}
          disabled={working}
          onClick={() => void download(true)}
        >
          Feedback mit Originalen als PDF herunterladen
        </button>
        <button
          type="button"
          class={button}
          disabled={working}
          onClick={() => void download(false)}
        >
          Feedback mit Originalen als Word herunterladen
        </button>
      </div>
      <p
        role="status"
        aria-label="Download-Vorbereitung"
        class="mt-2 text-sm text-indigo-800"
      >
        {preparation}
      </p>
      {status && (
        <p role="status" class="mt-2 text-sm text-indigo-800">{status}</p>
      )}
      {error && <p role="alert" class="mt-2 text-sm text-red-800">{error}</p>}
      {teacherNotes.length > 0 && (
        <details
          class="mt-3 rounded-xl border border-amber-300 bg-amber-50 p-3 text-sm"
          aria-label="Bewertungshinweise für die Lehrkraft"
        >
          <summary class="cursor-pointer font-semibold">
            Hinweise zur Punktvergabe · nur für dich als Lehrkraft
          </summary>
          <p class="mt-2">
            Nicht lesbare Teile werden nicht gewertet und verringern die
            erreichbare Punktzahl. Prüfe diese Entscheidungen am Original. Diese
            Hinweise stehen nicht auf dem Schülerblatt.
          </p>
          <ul class="mt-2 list-disc space-y-2 pl-5">
            {teacherNotes.map((note, at) => <li key={at}>{note}</li>)}
          </ul>
        </details>
      )}
      <details
        class="mt-3 rounded-xl border border-slate-200 bg-white p-3 text-sm"
        aria-label="Übersicht der Seitenzuordnung"
      >
        <summary class="cursor-pointer font-semibold">
          Welche Seiten gehören zu wem? ·{" "}
          {session.papers.filter((p) => !p.ignored).length} Arbeitsgruppen
        </summary>
        <p class="mt-2 text-slate-600">
          Das ist eine Zuordnung der KI, keine bestätigte Klassenliste. Prüfe
          besonders Namen, Rückseiten und mögliche doppelte Arbeiten. Die
          Original-ID findest du auch in der Abschrift und Prüfmappe.
        </p>
        <ul class="mt-3 max-h-80 space-y-3 overflow-y-auto">
          {session.papers.map((paper, at) => (
            <li key={at} class="border-t border-slate-100 pt-2">
              <strong>
                Arbeit {String(at + 1).padStart(2, "0")}: {paper.student}
              </strong>
              <p>
                Original-IDs in Lesereihenfolge: {paper.pages.join(", ")}
                {paper.ignored ? " · nicht bewertet" : ""}
              </p>
              {paper.note && (
                <p class="mt-1 text-xs text-slate-600">{paper.note}</p>
              )}
            </li>
          ))}
        </ul>
      </details>
      {uncertainGroups.length > 0 && (
        <p class="mt-2 rounded-xl bg-amber-50 p-3 text-sm text-amber-950">
          Bei {uncertainGroups.length}{" "}
          Arbeitsgruppen sind Name oder Zuordnung als unsicher beschrieben.
          Prüfe die Übersicht und die Originale, bevor du Rückmeldungen
          verteilst.
        </p>
      )}
      {warnings.length > 0 && (
        <div
          class="my-3 rounded-xl border border-amber-400 bg-amber-50 p-3 text-sm text-amber-950"
          aria-label="Widersprüche zwischen Abschrift und Rückmeldung"
        >
          <p class="font-bold">
            Vor der Weitergabe prüfen: {warnings.length}{" "}
            Abweichungen zwischen Abschrift und Rückmeldung.
          </p>
          <p class="mt-1">
            Die KI kann beim Bewerten versehentlich eine erwartete Lösung statt
            des tatsächlichen Schüler-Eintrags übernehmen. Eine zweite
            KI-Prüfung schließt das nicht sicher aus. Vergleiche die markierten
            Stellen am Original. Die Prüfmappe enthält diese Hinweise. Die
            reinen Schüler-Feedbacks enthalten sie nicht – bitte erst nach
            deiner Prüfung verteilen.
          </p>
          <details class="mt-2">
            <summary class="cursor-pointer font-semibold">
              Welche Originalseiten muss ich prüfen?
            </summary>
            <ul class="mt-2 max-h-64 list-disc space-y-2 overflow-y-auto pl-5">
              {warnings.map((w, at) => <li key={at}>{w}</li>)}
            </ul>
          </details>
        </div>
      )}
      <p class="mt-2 text-xs text-slate-600">
        Wird auf deinem Gerät erstellt, ohne neue KI-Anfrage. Enthält die
        Arbeiten aller Schüler; ausgelassene Beilagen bleiben mit Begründung
        enthalten. Vor dem Schließen herunterladen oder den Zwischenstand
        sichern.
      </p>
      <p class="mt-2 text-xs text-slate-600">
        Auch ohne Warnung sind richtige Lesung, Zuordnung und Punktvergabe nicht
        garantiert. Die Prüfung am Original bleibt nötig.
      </p>
    </section>
  );
}

export function GradingOriginalPreview(
  { source, renderOriginal = gradingOriginalImage }: {
    source: SourceDoc;
    renderOriginal?: OriginalRenderer;
  },
) {
  const [open, setOpen] = useState(false),
    [image, setImage] = useState(""),
    [error, setError] = useState(""),
    [loading, setLoading] = useState(false);
  const currentSource = useRef(source.content);
  currentSource.current = source.content;
  useEffect(() => {
    setOpen(false);
    setImage("");
    setError("");
    setLoading(false);
  }, [source.content]);
  async function show() {
    if (open) {
      setOpen(false);
      return;
    }
    setOpen(true);
    if (image || source.kind === "text") return;
    setLoading(true);
    setError("");
    try {
      const rendered = await renderOriginal(source);
      if (currentSource.current === source.content) setImage(rendered.src);
    } catch (cause) {
      setError(
        cause instanceof Error
          ? cause.message
          : "Original konnte nicht geladen werden.",
      );
    } finally {
      setLoading(false);
    }
  }
  return (
    <div class="my-2">
      <button
        type="button"
        class={button}
        disabled={loading}
        aria-expanded={open}
        onClick={() => void show()}
      >
        {open ? "Original ausblenden" : `Originalseite ${source.index} ansehen`}
      </button>
      {open && (
        <div class="mt-2 rounded-lg border border-slate-200 bg-white p-2">
          {loading && (
            <p role="status">Original wird auf deinem Gerät geöffnet …</p>
          )}
          {error && (
            <p role="alert">
              {error}{" "}
              Schließe die Vorschau und öffne sie erneut, um es noch einmal zu
              versuchen.
            </p>
          )}
          {image && (
            <img
              src={image}
              alt={`Originalseite ${source.index} · ${source.name}`}
              class="mx-auto max-h-[42rem] max-w-full object-contain"
            />
          )}
          {source.kind === "text" && (
            <pre class="whitespace-pre-wrap font-sans font-normal">{source.content}</pre>
          )}
        </div>
      )}
    </div>
  );
}
