// components/LearningModal.tsx
//
// A reader for the learning paths: subject -> path -> screens. Every block is
// rendered by a typed component, so the content file can never inject markup
// into the page. Where the pupil stopped is kept in localStorage, because a
// text worth reading is rarely finished in one sitting.

import type { ComponentChildren } from "preact";
import { useEffect, useMemo, useRef, useState } from "preact/hooks";
import LearningPodcast, { PodcastIcon } from "./LearningPodcast.tsx";
import { podcastForLanguage } from "../utils/learningAudio.ts";
import { learningContent } from "../internalization/learning-content.ts";
import { printWorksheet } from "../utils/worksheet.ts";
import {
  learningDiagramTitle,
  learningDiagramUrl,
} from "../utils/learningDiagrams.ts";
import { learningStages, subjectsForStage } from "../utils/learningStages.ts";
import { createLearningSearch, type LearningSearchHit } from "../utils/learningSearch.ts";
import {
  learningPathShareUrl,
  type LearningPathTarget,
} from "../utils/learningPathLinks.ts";
import {
  type Accent,
  type Block,
  clozeParts,
  type Exercise,
  findPath,
  type LearningPath,
  loadProgress,
  type Localized,
  type Module,
  pathsOf,
  pick,
  type Progress,
  saveProgress,
  type Screen,
  type Subject,
  subjects,
} from "../utils/learningPaths.ts";

/** Written out in full because Tailwind only sees literal class names. */
const ACCENTS: Record<Accent, {
  tile: string;
  chip: string;
  bar: string;
  soft: string;
  text: string;
}> = {
  indigo: {
    tile: "from-indigo-500 to-indigo-700 hover:from-indigo-400",
    chip: "bg-indigo-100 text-indigo-800",
    bar: "bg-indigo-500",
    soft: "bg-indigo-50 border-indigo-200",
    text: "text-indigo-800",
  },
  emerald: {
    tile: "from-emerald-500 to-emerald-700 hover:from-emerald-400",
    chip: "bg-emerald-100 text-emerald-800",
    bar: "bg-emerald-500",
    soft: "bg-emerald-50 border-emerald-200",
    text: "text-emerald-800",
  },
  violet: {
    tile: "from-violet-500 to-violet-700 hover:from-violet-400",
    chip: "bg-violet-100 text-violet-800",
    bar: "bg-violet-500",
    soft: "bg-violet-50 border-violet-200",
    text: "text-violet-800",
  },
  teal: {
    tile: "from-teal-500 to-teal-700 hover:from-teal-400",
    chip: "bg-teal-100 text-teal-800",
    bar: "bg-teal-500",
    soft: "bg-teal-50 border-teal-200",
    text: "text-teal-800",
  },
  amber: {
    tile: "from-amber-500 to-amber-700 hover:from-amber-400",
    chip: "bg-amber-100 text-amber-900",
    bar: "bg-amber-500",
    soft: "bg-amber-50 border-amber-200",
    text: "text-amber-900",
  },
  rose: {
    tile: "from-rose-500 to-rose-700 hover:from-rose-400",
    chip: "bg-rose-100 text-rose-800",
    bar: "bg-rose-500",
    soft: "bg-rose-50 border-rose-200",
    text: "text-rose-800",
  },
  sky: {
    tile: "from-sky-500 to-sky-700 hover:from-sky-400",
    chip: "bg-sky-100 text-sky-800",
    bar: "bg-sky-500",
    soft: "bg-sky-50 border-sky-200",
    text: "text-sky-800",
  },
};

const CALLOUTS = {
  tip: "bg-blue-50 border-blue-200 text-blue-950",
  note: "bg-slate-50 border-slate-200 text-slate-800",
  try: "bg-emerald-50 border-emerald-300 text-emerald-950",
  fact: "bg-violet-50 border-violet-200 text-violet-950",
  warn: "bg-amber-50 border-amber-300 text-amber-950",
};

export default function LearningModal({
  lang = "en",
  onClose,
  onOpenNotebook,
  initialPath,
  initialLinkInvalid = false,
  onInitialPathConsumed,
}: {
  lang?: string;
  onClose: () => void;
  /**
   * Opens an example notebook at the given cell.
   *
   * Supplied by whoever can host the notebook window. Without it the
   * notebook blocks still show their text, only without a button.
   */
  onOpenNotebook?: (example: string, cell?: number) => void;
  initialPath?: LearningPathTarget | null;
  initialLinkInvalid?: boolean;
  onInitialPathConsumed?: () => void;
}) {
  const t = (key: string) =>
    (learningContent[lang]?.[key] ?? learningContent.en[key] ?? key) as string;
  const L = (value: { de: string; en: string }) => pick(value, lang);

  const [progress, setProgress] = useState<Progress>(() => loadProgress());
  const [subjectKey, setSubjectKey] = useState<string | null>(null);
  const [moduleKey, setModuleKey] = useState<string | null>(null);
  const [pathKey, setPathKey] = useState<string | null>(null);
  const [screenIndex, setScreenIndex] = useState(0);
  const [showResume, setShowResume] = useState(false);
  /** Which stage tab the module grid shows ("sek1" unless told otherwise). */
  const [levelKey, setLevelKey] = useState<string>("sek1");
  const [searchQuery, setSearchQuery] = useState("");
  const [searchAllStages, setSearchAllStages] = useState(false);

  const scrollRef = useRef<HTMLElement | null>(null);

  /**
   * The catalogue shown: the built-in paths first, replaced by the merged set
   * once the server has read the learning-paths folder.
   *
   * Deliberately not a loading state. The built-in paths are already here, so
   * showing a spinner for them would be a step backwards; dropped-in files
   * simply appear a moment later.
   */
  const [catalogue, setCatalogue] = useState<Subject[]>(subjects);
  const [catalogueReady, setCatalogueReady] = useState(false);
  const [linkError, setLinkError] = useState(false);
  const [copyStatus, setCopyStatus] = useState<"copied" | "manual" | null>(
    null,
  );
  const [manualUrl, setManualUrl] = useState("");
  const initialHandled = useRef(false);
  const searchIndex = useMemo(() => createLearningSearch(catalogue, lang), [catalogue, lang]);
  const searchHits = useMemo(() => searchIndex.search(searchQuery, {
    level: searchAllStages ? undefined : levelKey,
  }), [searchIndex, searchQuery, searchAllStages, levelKey]);
  const searching = searchQuery.trim().length > 0;
  const chooseLevel = (level: string) => {
    setLevelKey(level);
    setSearchAllStages(false);
  };

  useEffect(() => {
    let alive = true;
    fetch("/api/learning-paths")
      .then((r) => (r.ok ? r.json() : null))
      .then((data) => {
        if (!alive || !data?.subjects?.length) return;
        setCatalogue(data.subjects as Subject[]);
        // Problems with a hand-written file belong where whoever wrote it will
        // look - the browser console is closer than the server log.
        for (const e of data.errors ?? []) {
          console.warn("[Lernpfad]", e);
        }
      })
      .catch((err) => console.warn("[Lernpfad] Ordner nicht lesbar:", err))
      .finally(() => {
        if (alive) setCatalogueReady(true);
      });
    return () => {
      alive = false;
    };
  }, []);

  const subject = catalogue.find((s) => s.key === subjectKey) ?? null;
  const module = subject?.modules.find((m) => m.key === moduleKey) ?? null;
  const path = module?.paths.find((p) => p.key === pathKey) ?? null;
  const podcast = podcastForLanguage(path?.podcast, lang);
  const screen: Screen | null = path?.screens[screenIndex] ?? null;
  /** The exercises live on a screen of their own, right after the content. */
  const hasExercises = (path?.exercises?.length ?? 0) > 0;
  const totalScreens = path ? path.screens.length + (hasExercises ? 1 : 0) : 0;
  const onExerciseScreen = !!path && hasExercises &&
    screenIndex === path.screens.length;

  // The resume banner only makes sense while the pupil is still on an
  // overview - once they are reading, they are already where they left off.
  useEffect(() => {
    const last = progress.lastPath;
    if (!last) return;
    const found = findPath(last);
    if (!found) return;
    const reached = progress.screens[last] ?? 0;
    if (reached > 0) setShowResume(true);
  }, []);

  const remember = (next: Progress) => {
    setProgress(next);
    saveProgress(next);
  };

  const openPath = (
    nextSubject: Subject,
    nextModule: Module,
    nextPath: LearningPath,
    at = 0,
  ) => {
    setLinkError(false);
    setCopyStatus(null);
    setSubjectKey(nextSubject.key);
    setModuleKey(nextModule.key);
    setLevelKey(nextModule.level ?? "sek1");
    setPathKey(nextPath.key);
    setScreenIndex(at);
    scrollRef.current?.scrollTo({ top: 0 });
    setShowResume(false);
    remember({
      ...progress,
      lastSubject: nextSubject.key,
      lastModule: nextModule.key,
      lastPath: nextPath.key,
      screens: { ...progress.screens, [nextPath.key]: at },
    });
  };

  // A shared URL always starts on page one, even when this browser has older
  // reading progress. Wait for the server catalogue: JSON paths are not built in.
  useEffect(() => {
    if (
      !catalogueReady || initialHandled.current ||
      (!initialPath && !initialLinkInvalid)
    ) return;
    initialHandled.current = true;
    const chosenSubject = catalogue.find((s) => s.key === initialPath?.subject);
    const chosenModule = chosenSubject?.modules.find((m) =>
      m.key === initialPath?.module
    );
    const chosenPath = chosenModule?.paths.find((p) =>
      p.key === initialPath?.path
    );
    if (chosenSubject && chosenModule && chosenPath) {
      openPath(chosenSubject, chosenModule, chosenPath, 0);
    } else {
      setLinkError(true);
    }
    onInitialPathConsumed?.();
  }, [catalogueReady, catalogue, initialPath, initialLinkInvalid]);

  const copyShareLink = async () => {
    if (!subject || !module || !path) return;
    const url = learningPathShareUrl(
      {
        subject: subject.key,
        module: module.key,
        path: path.key,
      },
      globalThis.location.href,
    );
    setManualUrl(url);
    try {
      if (!globalThis.navigator.clipboard?.writeText) {
        throw new Error("Clipboard unavailable");
      }
      await globalThis.navigator.clipboard.writeText(url);
      setCopyStatus("copied");
    } catch {
      setCopyStatus("manual");
    }
  };

  /**
   * Opens the worksheet for printing. The browser's own dialog offers
   * "Save as PDF", which is what a teacher actually wants here.
   */
  const printSheet = (target: LearningPath) => {
    const ok = printWorksheet(target, lang, {
      worksheet: t("worksheet"),
      name: t("sheetName"),
      date: t("sheetDate"),
      tasksTitle: t("tasksTitle"),
      sourcesTitle: t("sheetSources"),
      footer: t("sheetFooter"),
    }, subject ? L(subject.title) : "");
    if (!ok) alert(t("popupBlocked"));
  };

  const goToScreen = (index: number) => {
    if (!path) return;
    const clamped = Math.max(0, Math.min(index, totalScreens - 1));
    setScreenIndex(clamped);
    scrollRef.current?.scrollTo({ top: 0 });
    // Only ever move the bookmark forward; re-reading must not lose progress.
    const reached = Math.max(progress.screens[path.key] ?? 0, clamped);
    remember({
      ...progress,
      lastPath: path.key,
      lastSubject: subjectKey ?? progress.lastSubject,
      screens: { ...progress.screens, [path.key]: reached },
    });
  };

  const leaveReader = () => {
    setPathKey(null);
    setScreenIndex(0);
    if (searching) {
      setSubjectKey(null);
      setModuleKey(null);
    }
  };

  // Escape steps back through the levels before it closes the whole modal,
  // which is what a reader expects from a three level menu.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        if (!pathKey && searchQuery) {
          e.preventDefault();
          setSearchQuery("");
          return;
        }
        if (pathKey) leaveReader();
        else if (moduleKey) setModuleKey(null);
        else if (subjectKey) setSubjectKey(null);
        else onClose();
        return;
      }
      if (!pathKey) return;
      const target = e.target as HTMLElement | null;
      if (target && /INPUT|TEXTAREA/.test(target.tagName)) return;
      if (e.key === "ArrowRight") goToScreen(screenIndex + 1);
      if (e.key === "ArrowLeft") goToScreen(screenIndex - 1);
    };
    globalThis.addEventListener("keydown", onKey);
    return () => globalThis.removeEventListener("keydown", onKey);
  }, [onClose, pathKey, moduleKey, subjectKey, screenIndex, progress, searchQuery]);

  // Searched in the catalogue actually shown, so a path from a dropped-in
  // file can be resumed as well as a built-in one.
  const resumeTarget = progress.lastPath
    ? findPath(progress.lastPath, catalogue)
    : null;

  return (
    <div class="fixed inset-0 bg-slate-900/70 backdrop-blur-sm flex items-center justify-center z-50 p-2 md:p-4">
      <div class="bg-white rounded-xl shadow-2xl w-[96vw] h-[93vh] flex flex-col overflow-hidden">
        {/* ---------------------------------------------------- title bar */}
        <header class="flex items-center gap-3 px-4 py-2.5 bg-slate-800 text-white shrink-0">
          {(subjectKey || moduleKey || pathKey) && (
            <button
              type="button"
              onClick={() =>
                pathKey
                  ? leaveReader()
                  : moduleKey
                  ? setModuleKey(null)
                  : setSubjectKey(null)}
              title={pathKey
                ? t("backToPaths")
                : moduleKey
                ? t("backToModules")
                : t("backToSubjects")}
              class="p-1.5 rounded hover:bg-white/15 shrink-0"
            >
              <BackIcon />
            </button>
          )}

          <div class="min-w-0">
            <div class="flex items-baseline gap-2">
              <span class="text-2xl leading-none">🧭</span>
              <h2 class="font-semibold truncate">
                {path ? L(path.title) : t("title")}
              </h2>
            </div>
            <p class="text-xs text-slate-300 hidden md:block truncate">
              {path
                ? L(path.summary)
                : subject
                ? L(subject.title)
                : t("subtitle")}
            </p>
          </div>

          <div class="flex-1" />

          {path && (
            <span class="hidden sm:inline text-xs px-2.5 py-1 rounded-full bg-white/10">
              {t("pageOf")
                .replace("{current}", String(screenIndex + 1))
                .replace("{total}", String(totalScreens))}
            </span>
          )}

          {path && (
            <button
              type="button"
              onClick={() => printSheet(path)}
              title={t("printHint")}
              class="p-1.5 rounded hover:bg-white/15 shrink-0"
            >
              <PrintIcon />
            </button>
          )}

          {podcast && (
            <a href={podcast.src} download={podcast.filename}
              title={lang === "de" ? "Podcast als MP3 herunterladen" : "Download podcast as MP3"}
              aria-label={lang === "de" ? "Podcast als MP3 herunterladen" : "Download podcast as MP3"}
              class="p-1.5 rounded hover:bg-white/15 shrink-0">
              <PodcastIcon />
            </a>
          )}

          {path && (
            <button
              type="button"
              onClick={copyShareLink}
              title={t("copyLink")}
              aria-label={t("copyLink")}
              class="p-1.5 rounded hover:bg-white/15 shrink-0"
            >
              <LinkIcon />
            </button>
          )}

          <button
            type="button"
            onClick={onClose}
            title={t("close")}
            class="p-1.5 rounded hover:bg-white/15 shrink-0"
          >
            <CloseIcon />
          </button>
        </header>

        {copyStatus && (
          <div
            role="status"
            class="bg-sky-50 border-b border-sky-200 px-4 py-2 text-sm text-slate-800 flex items-center gap-3"
          >
            <span>
              {t(copyStatus === "copied" ? "linkCopied" : "copyLinkManually")}
            </span>
            {copyStatus === "manual" && (
              <input
                readOnly
                value={manualUrl}
                onFocus={(event) => event.currentTarget.select()}
                aria-label={t("copyLink")}
                class="min-w-0 flex-1 rounded border border-sky-300 bg-white px-2 py-1"
              />
            )}
            <button
              type="button"
              onClick={() => setCopyStatus(null)}
              aria-label={t("close")}
              class="ml-auto rounded p-1 hover:bg-sky-100"
            >
              <CloseIcon />
            </button>
          </div>
        )}
        {linkError && (
          <div
            role="alert"
            class="bg-amber-50 border-b border-amber-200 px-4 py-2 text-sm text-amber-900"
          >
            {t("linkNotFound")}
          </div>
        )}

        {/* ------------------------------------------------ progress strip */}
        {path && (
          <div class="h-1.5 bg-slate-200 shrink-0">
            <div
              class={`h-full transition-all duration-300 ${
                ACCENTS[path.accent].bar
              }`}
              style={{
                width: `${((screenIndex + 1) / totalScreens) * 100}%`,
              }}
            />
          </div>
        )}

        {/* -------------------------------------------------------- body */}
        <main ref={scrollRef} class="flex-1 overflow-y-auto bg-slate-100">
          {!path && (
            <div class="max-w-5xl mx-auto px-4 pt-6">
              <label for="learning-path-search" class="block text-sm font-semibold text-slate-800">
                {t("searchLabel")}
              </label>
              <div class="mt-2 flex items-center gap-2 rounded-xl border border-slate-300 bg-white px-3 shadow-sm focus-within:ring-2 focus-within:ring-blue-500">
                <span aria-hidden="true">🔎</span>
                <input
                  id="learning-path-search"
                  type="search"
                  autoComplete="off"
                  value={searchQuery}
                  onInput={(event) => {
                    const value = event.currentTarget.value;
                    if (value.trim() && !searching) {
                      setSubjectKey(null);
                      setModuleKey(null);
                    }
                    setSearchQuery(value);
                  }}
                  placeholder={t("searchPlaceholder")}
                  aria-describedby="learning-search-hint"
                  class="w-full min-w-0 bg-transparent py-3 text-base text-slate-900 outline-none [&::-webkit-search-cancel-button]:hidden"
                />
                {searchQuery && (
                  <button type="button" onClick={() => setSearchQuery("")}
                    aria-label={t("searchClear")} title={t("searchClear")}
                    class="shrink-0 rounded p-2 text-slate-500 hover:bg-slate-100">
                    <CloseIcon />
                  </button>
                )}
              </div>
              <div class="mt-2 flex flex-wrap items-center justify-between gap-2 text-xs text-slate-600">
                <p id="learning-search-hint">{t("searchHint")}</p>
                <label class="flex cursor-pointer items-center gap-2 py-1 text-sm">
                  <input type="checkbox" checked={searchAllStages}
                    onChange={(event) => setSearchAllStages(event.currentTarget.checked)}
                    class="h-4 w-4 accent-blue-600" />
                  {t("searchAllStages")}
                </label>
              </div>
              {searching && (
                <section aria-label={t("searchResults")} class="pb-8">
                  <StageTabs levels={learningStages(catalogue)} active={levelKey} onLevel={chooseLevel} t={t} />
                  <p role="status" aria-live="polite" aria-atomic="true" class="mt-4 text-sm text-slate-600">
                    {catalogueReady
                      ? t("searchCount").replace("{count}", String(searchHits.length)) + " · " +
                        (searchAllStages ? t("searchAllStagesShort") : levelLabel(levelKey, t))
                      : t("searchLoading")}
                  </p>
                  {searchHits.length
                    ? <SearchResults hits={searchHits} t={t} L={L} lang={lang}
                      onOpen={(hit) => openPath(hit.subject, hit.module, hit.path)} />
                    : catalogueReady && (
                      <div class="mt-4 rounded-xl border border-slate-200 bg-white p-5 text-slate-700">
                        {t("searchEmpty")}
                      </div>
                    )}
                </section>
              )}
            </div>
          )}
          {!searching && !subject && (
            <SubjectGrid
              t={t}
              L={L}
              catalogue={catalogue}
              levelKey={levelKey}
              onLevel={chooseLevel}
              resume={resumeTarget}
              showResume={showResume}
              resumeScreen={progress.lastPath
                ? progress.screens[progress.lastPath] ?? 0
                : 0}
              onResume={() => {
                if (resumeTarget) {
                  openPath(
                    resumeTarget.subject,
                    resumeTarget.module,
                    resumeTarget.path,
                    progress.screens[resumeTarget.path.key] ?? 0,
                  );
                }
              }}
              onDismissResume={() => setShowResume(false)}
              onOpen={(s) => setSubjectKey(s.key)}
            />
          )}

          {!searching && subject && !module && !path && (
            <ModuleGrid
              t={t}
              L={L}
              subject={subject}
              progress={progress}
              levelKey={levelKey}
              onLevel={chooseLevel}
              onOpen={(m) => {
                setLevelKey(m.level ?? "sek1");
                setModuleKey(m.key);
              }}
            />
          )}

          {!searching && subject && module && !path && (
            <PathGrid
              t={t}
              L={L}
              module={module}
              progress={progress}
              onOpen={(p, at) => openPath(subject, module, p, at)}
            />
          )}

          {path && screen && (
            <ScreenView
              key={screen.key}
              t={t}
              L={L}
              lang={lang}
              screen={screen}
              onOpenNotebook={onOpenNotebook}
            />
          )}

          {onExerciseScreen && (
            <ExerciseView
              t={t}
              L={L}
              lang={lang}
              path={path}
              accent={ACCENTS[path.accent]}
              onPrint={() => printSheet(path)}
            />
          )}
        </main>

        {podcast && <LearningPodcast key={`${subjectKey}/${moduleKey}/${pathKey}/${podcast.src}`} podcast={podcast} lang={lang} />}

        {/* ------------------------------------------------------- footer */}
        {path && (
          <footer class="flex items-center gap-2 px-4 py-2.5 border-t bg-white shrink-0">
            <NavButton
              onClick={() => goToScreen(screenIndex - 1)}
              disabled={screenIndex === 0}
            >
              <BackIcon /> {t("previous")}
            </NavButton>

            <div class="flex-1 flex items-center justify-center gap-1.5">
              {Array.from({ length: totalScreens }, (_, i) => {
                const isTasks = hasExercises && i === path.screens.length;
                const label = isTasks
                  ? t("tasksTitle")
                  : L(path.screens[i].title);
                return (
                  <button
                    type="button"
                    key={isTasks ? "tasks" : path.screens[i].key}
                    onClick={() => goToScreen(i)}
                    title={label}
                    class={`h-2.5 rounded-full transition-all ${
                      i === screenIndex
                        ? `w-7 ${ACCENTS[path.accent].bar}`
                        : "w-2.5 bg-slate-300 hover:bg-slate-400"
                    }`}
                  />
                );
              })}
            </div>

            {screenIndex < totalScreens - 1
              ? (
                <NavButton
                  primary
                  onClick={() => goToScreen(screenIndex + 1)}
                >
                  {t("next")} <ForwardIcon />
                </NavButton>
              )
              : (
                <NavButton primary onClick={leaveReader}>
                  {t("finish")} ✓
                </NavButton>
              )}
          </footer>
        )}
      </div>
    </div>
  );
}

function SearchResults({ hits, t, L, lang, onOpen }: {
  hits: LearningSearchHit[];
  t: (key: string) => string;
  L: (value: { de: string; en: string }) => string;
  lang: string;
  onOpen: (hit: LearningSearchHit) => void;
}) {
  return (
    <ol class="mt-4 grid gap-3" aria-label={t("searchResults")}>
      {hits.map((hit) => (
        <li key={`${hit.subject.key}/${hit.module.key}/${hit.path.key}`}>
          <button type="button" data-learning-search-result={hit.path.key}
            onClick={() => onOpen(hit)}
            class="w-full rounded-xl border border-slate-200 bg-white p-4 text-left shadow-sm transition-colors hover:border-blue-400 hover:bg-blue-50 focus-visible:outline-blue-500">
            <span class="flex items-start gap-3">
              <span class="shrink-0 text-2xl" aria-hidden="true">{hit.path.icon}</span>
              <span class="min-w-0 flex-1">
                <span class="block text-xs text-slate-500">
                  {L(hit.subject.title)} · {L(hit.module.title)} · {levelLabel(hit.module.level ?? "sek1", t)}
                </span>
                <span class="mt-1 block text-lg font-semibold text-slate-900">{L(hit.path.title)}</span>
                <span class="mt-1 block break-words text-sm leading-relaxed text-slate-600">{hit.excerpt}</span>
                <span class="mt-2 block text-xs text-slate-500">
                  {hit.path.minutes} {t("minutes")} · {hit.path.screens.length} {t("screens")}
                  {podcastForLanguage(hit.path.podcast, lang) ? " · 🎧 " + t("searchPodcast") : ""}
                </span>
              </span>
              <span aria-hidden="true" class="shrink-0 text-blue-600">→</span>
            </span>
          </button>
        </li>
      ))}
    </ol>
  );
}

// ----------------------------------------------------------- subject level

function SubjectGrid({
  t,
  L,
  catalogue,
  levelKey,
  onLevel,
  resume,
  showResume,
  resumeScreen,
  onResume,
  onDismissResume,
  onOpen,
}: {
  t: (key: string) => string;
  L: (value: { de: string; en: string }) => string;
  /** Built-in paths plus whatever the server read from the folder. */
  catalogue: Subject[];
  levelKey: string;
  onLevel: (level: string) => void;
  resume: { subject: Subject; path: LearningPath } | null;
  showResume: boolean;
  resumeScreen: number;
  onResume: () => void;
  onDismissResume: () => void;
  onOpen: (subject: Subject) => void;
}) {
  const levels = learningStages(catalogue);
  const active = levels.includes(levelKey) ? levelKey : levels[0] ?? "sek1";
  const visible = subjectsForStage(catalogue, active);
  return (
    <div class="max-w-5xl mx-auto px-4 py-8">
      <h3 class="text-2xl font-bold text-slate-800">{t("chooseSubject")}</h3>
      <p class="text-slate-500 mt-1">{t("chooseSubjectHint")}</p>

      <StageTabs levels={levels} active={active} onLevel={onLevel} t={t} />

      {showResume && resume && (
        <div class="mt-6 flex flex-wrap items-center gap-3 bg-white border border-slate-200 rounded-xl px-4 py-3 shadow-sm">
          <span class="text-2xl leading-none">🔖</span>
          <div class="flex-1 min-w-[12rem]">
            <p class="text-xs uppercase tracking-wide text-slate-400">
              {t("resumeBanner")}
            </p>
            <p class="font-medium text-slate-800">
              {L(resume.path.title)}
              <span class="text-slate-400 font-normal">
                {" - "}
                {t("pageOf")
                  .replace("{current}", String(resumeScreen + 1))
                  .replace("{total}", String(resume.path.screens.length))}
              </span>
            </p>
          </div>
          <button
            type="button"
            onClick={onResume}
            class="px-4 py-2 rounded-lg bg-blue-600 text-white text-sm font-medium hover:bg-blue-700"
          >
            {t("resumeOpen")}
          </button>
          <button
            type="button"
            onClick={onDismissResume}
            class="px-3 py-2 rounded-lg text-slate-500 text-sm hover:bg-slate-100"
          >
            {t("resumeDismiss")}
          </button>
        </div>
      )}

      <div class="mt-8 grid gap-6 sm:grid-cols-2">
        {visible.map((subject) => (
          <button
            type="button"
            key={subject.key}
            onClick={() => onOpen(subject)}
            class={`group text-left rounded-2xl p-6 text-white shadow-lg
                    bg-gradient-to-br transition-all hover:shadow-xl
                    hover:-translate-y-0.5 ${ACCENTS[subject.accent].tile}`}
          >
            <div class="flex items-start gap-4">
              <span class="text-5xl leading-none">{subject.icon}</span>
              <div class="min-w-0">
                <h4 class="text-xl font-bold">{L(subject.title)}</h4>
                <p class="text-white/80 text-sm mt-1 leading-snug">
                  {L(subject.description)}
                </p>
              </div>
            </div>
            <div class="mt-5 flex items-center gap-2 text-sm font-medium text-white/90">
              <span class="px-2.5 py-1 rounded-full bg-white/20">
                {subject.modules.length} {L(
                  subject.modules.length === 1
                    ? { de: "Modul", en: "module" }
                    : { de: "Module", en: "modules" },
                )}
              </span>
              <span class="px-2.5 py-1 rounded-full bg-white/20">
                {pathsOf(subject).length}{" "}
                {L({ de: "Lernpfade", en: "learning paths" })}
              </span>
              <span class="opacity-0 group-hover:opacity-100 transition-opacity">
                →
              </span>
            </div>
          </button>
        ))}
      </div>
    </div>
  );
}

// ------------------------------------------------------------ module level

/** Display name for a stage tab. Unknown stages show their key as is. */
function levelLabel(level: string, t: (key: string) => string): string {
  if (level === "klasse56") return t("levelClass56");
  if (level === "sek1") return t("levelSek1");
  if (level === "sek2") return t("levelSek2");
  return level;
}

function StageTabs({ levels, active, onLevel, t }: {
  levels: string[];
  active: string;
  onLevel: (level: string) => void;
  t: (key: string) => string;
}) {
  if (levels.length < 2) return null;
  return (
    <div
      role="tablist"
      aria-label={t("chooseStage")}
      class="mt-5 inline-flex flex-wrap rounded-xl bg-slate-200 p-1 gap-1"
    >
      {levels.map((level, index) => (
        <button
          type="button"
          role="tab"
          key={level}
          aria-selected={level === active}
          tabIndex={level === active ? 0 : -1}
          onClick={() => onLevel(level)}
          onKeyDown={(event) => {
            let next = index;
            if (event.key === "ArrowRight") next = (index + 1) % levels.length;
            else if (event.key === "ArrowLeft") {
              next = (index + levels.length - 1) %
                levels.length;
            } else if (event.key === "Home") next = 0;
            else if (event.key === "End") next = levels.length - 1;
            else return;
            event.preventDefault();
            onLevel(levels[next]);
            event.currentTarget.parentElement?.querySelectorAll<
              HTMLButtonElement
            >("button")[next]?.focus();
          }}
          class={`px-4 py-1.5 rounded-lg text-sm font-semibold transition-all ${
            level === active
              ? "bg-white shadow text-slate-800"
              : "text-slate-500 hover:text-slate-700"
          }`}
        >
          {levelLabel(level, t)}
        </button>
      ))}
    </div>
  );
}

/**
 * The modules of one subject.
 *
 * Sits between subjects and paths because a subject the size of Informatik is
 * a curriculum, not a pile of topics. The tile carries an optional badge -
 * "M1", "Jg. 8-10" - so a teacher can see at a glance which part of the plan
 * a module covers.
 *
 * When a subject holds modules from more than one stage (the modules carry an
 * optional "level" such as "sek1" or "sek2"), one tab per stage appears above
 * the tiles. A subject with a single stage looks exactly as before.
 */
function ModuleGrid({
  t,
  L,
  subject,
  progress,
  levelKey,
  onLevel,
  onOpen,
}: {
  t: (key: string) => string;
  L: (value: { de: string; en: string }) => string;
  subject: Subject;
  progress: Progress;
  levelKey: string;
  onLevel: (level: string) => void;
  onOpen: (module: Module) => void;
}) {
  const levels = learningStages([subject]);
  const active = levels.includes(levelKey) ? levelKey : levels[0] ?? "sek1";
  const visible = subject.modules.filter((m) => (m.level ?? "sek1") === active);

  return (
    <div class="max-w-5xl mx-auto px-4 py-8">
      <div class="flex items-center gap-3">
        <span class="text-4xl leading-none">{subject.icon}</span>
        <div>
          <h3 class="text-2xl font-bold text-slate-800">{L(subject.title)}</h3>
          <p class="text-slate-500 text-sm">{t("chooseModuleHint")}</p>
        </div>
      </div>

      <StageTabs levels={levels} active={active} onLevel={onLevel} t={t} />

      <div class="mt-6 grid gap-4 sm:grid-cols-2">
        {visible.map((module) => {
          // How far the reader has come across this module's paths.
          const started = module.paths.filter((p) =>
            (progress.screens[p.key] ?? 0) > 0
          ).length;
          const minutes = module.paths.reduce((n, p) => n + p.minutes, 0);
          const accent = ACCENTS[module.accent];

          return (
            <button
              type="button"
              key={module.key}
              onClick={() => onOpen(module)}
              class={`group text-left rounded-xl border-2 bg-white p-5 transition-all
                hover:-translate-y-0.5 hover:shadow-md ${accent.soft}`}
            >
              <div class="flex items-start gap-3">
                <span class="text-3xl leading-none shrink-0">
                  {module.icon}
                </span>
                <div class="min-w-0 flex-1">
                  <div class="flex items-center gap-2 flex-wrap">
                    <h4 class={`text-lg font-bold ${accent.text}`}>
                      {L(module.title)}
                    </h4>
                    {module.badge && (
                      <span
                        class={`text-[11px] font-semibold px-2 py-0.5 rounded-full ${accent.chip}`}
                      >
                        {module.badge}
                      </span>
                    )}
                  </div>
                  <p class="text-slate-600 text-sm mt-1 leading-snug">
                    {L(module.description)}
                  </p>
                </div>
              </div>

              <div class="mt-4 flex items-center gap-2 text-xs text-slate-500 flex-wrap">
                <span class={`px-2 py-0.5 rounded-full ${accent.chip}`}>
                  {module.paths.length} {L(
                    module.paths.length === 1
                      ? { de: "Lernpfad", en: "learning path" }
                      : { de: "Lernpfade", en: "learning paths" },
                  )}
                </span>
                <span class="px-2 py-0.5 rounded-full bg-slate-100">
                  ~{minutes} min
                </span>
                {started > 0 && (
                  <span class="px-2 py-0.5 rounded-full bg-emerald-100 text-emerald-800">
                    {started}/{module.paths.length}{" "}
                    {L({ de: "begonnen", en: "started" })}
                  </span>
                )}
                <span class="ml-auto opacity-0 group-hover:opacity-100 transition-opacity">
                  →
                </span>
              </div>
            </button>
          );
        })}
      </div>
    </div>
  );
}

// -------------------------------------------------------------- path level

function PathGrid({
  t,
  L,
  module,
  progress,
  onOpen,
}: {
  t: (key: string) => string;
  L: (value: { de: string; en: string }) => string;
  module: Module;
  progress: Progress;
  onOpen: (path: LearningPath, at: number) => void;
}) {
  return (
    <div class="max-w-5xl mx-auto px-4 py-8">
      <div class="flex items-center gap-3">
        <span class="text-4xl leading-none">{module.icon}</span>
        <div>
          <h3 class="text-2xl font-bold text-slate-800">{L(module.title)}</h3>
          <p class="text-slate-500 text-sm">{t("choosePathHint")}</p>
        </div>
      </div>

      <div class="mt-7 grid gap-5 md:grid-cols-2">
        {module.paths.map((path) => {
          const reached = progress.screens[path.key];
          const started = reached !== undefined && reached > 0;
          const done = reached !== undefined &&
            reached >= path.screens.length - 1;
          const accent = ACCENTS[path.accent];

          return (
            <div
              key={path.key}
              class="bg-white rounded-2xl border border-slate-200 shadow-sm
                     hover:shadow-md hover:border-slate-300 transition-all
                     flex flex-col overflow-hidden"
            >
              <div class={`h-1.5 ${accent.bar}`} />
              <div class="p-5 flex-1 flex flex-col">
                <div class="flex items-start gap-3">
                  <span class="text-4xl leading-none">{path.icon}</span>
                  <div class="min-w-0 flex-1">
                    <h4 class="font-bold text-slate-800 leading-tight">
                      {L(path.title)}
                    </h4>
                    <div class="flex flex-wrap gap-1.5 mt-1.5">
                      <span
                        class={`text-xs px-2 py-0.5 rounded-full ${accent.chip}`}
                      >
                        {path.screens.length} {t("screens")}
                      </span>
                      <span class="text-xs px-2 py-0.5 rounded-full bg-slate-100 text-slate-600">
                        ~{path.minutes} {t("minutes")}
                      </span>
                      {done && (
                        <span class="text-xs px-2 py-0.5 rounded-full bg-green-100 text-green-800">
                          ✓ {t("doneBadge")}
                        </span>
                      )}
                      {!done && started && (
                        <span class="text-xs px-2 py-0.5 rounded-full bg-blue-100 text-blue-800">
                          {t("inProgressBadge")}
                        </span>
                      )}
                    </div>
                  </div>
                </div>

                <p class="text-sm text-slate-600 leading-relaxed mt-3 flex-1">
                  {L(path.summary)}
                </p>

                <details class="mt-3 group">
                  <summary class="text-xs text-slate-500 cursor-pointer hover:text-slate-700 select-none">
                    {t("overviewTitle")}
                  </summary>
                  <ol class="mt-2 space-y-1 text-xs text-slate-600 list-decimal list-inside">
                    {path.screens.map((s) => <li key={s.key}>{L(s.title)}</li>)}
                  </ol>
                </details>

                <div class="mt-4 flex gap-2">
                  <button
                    type="button"
                    onClick={() => onOpen(path, started ? reached : 0)}
                    class={`flex-1 px-4 py-2 rounded-lg text-white text-sm
                            font-medium bg-gradient-to-br ${accent.tile}`}
                  >
                    {started ? t("continueReading") : t("start")}
                  </button>
                  {started && (
                    <button
                      type="button"
                      onClick={() => onOpen(path, 0)}
                      title={t("startOver")}
                      class="px-3 py-2 rounded-lg border border-slate-300 text-slate-600 text-sm hover:bg-slate-50"
                    >
                      ↺
                    </button>
                  )}
                </div>
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}

// ------------------------------------------------------------ screen level

/**
 * The closing screen: three exercises, in rising difficulty.
 *
 * The gaps are ordinary input fields - what a pupil types is deliberately not
 * saved anywhere. These are for thinking with, not for marking, and a stored
 * half-answer would only invite the next person on a shared school computer to
 * read it.
 */
function ExerciseView({
  t,
  L,
  lang,
  path,
  accent,
  onPrint,
}: {
  t: (key: string) => string;
  L: (value: Localized) => string;
  lang: string;
  path: LearningPath;
  accent: { chip: string; soft: string; text: string; bar: string };
  onPrint: () => void;
}) {
  const exercises = path.exercises ?? [];

  return (
    <div class="max-w-3xl mx-auto px-5 py-6">
      <div class="flex items-start justify-between gap-4 mb-1">
        <h2 class="text-2xl font-bold text-slate-900">{t("tasksTitle")}</h2>
        <button
          type="button"
          onClick={onPrint}
          title={t("printHint")}
          class="shrink-0 inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg
                 border border-slate-300 bg-white text-sm font-medium
                 hover:border-slate-400 shadow-sm"
        >
          <PrintIcon /> {t("printSheet")}
        </button>
      </div>
      <p class="text-slate-600 mb-5">{t("tasksIntro")}</p>

      <div class="space-y-5">
        {exercises.map((exercise, i) => (
          <ExerciseCard
            key={i}
            t={t}
            L={L}
            lang={lang}
            exercise={exercise}
            accent={accent}
          />
        ))}
      </div>

      <p class="text-xs text-slate-500 mt-6">{t("tasksNoAnswers")}</p>
    </div>
  );
}

function ExerciseCard({
  t,
  L,
  lang,
  exercise,
  accent,
}: {
  t: (key: string) => string;
  L: (value: Localized) => string;
  lang: string;
  exercise: Exercise;
  accent: { chip: string; soft: string; text: string };
}) {
  const badge = exercise.kind === "cloze"
    ? t("levelRecall")
    : exercise.kind === "compare"
    ? t("levelCompare")
    : t("levelThink");

  return (
    <section class="rounded-xl border border-slate-200 bg-white shadow-sm overflow-hidden">
      <div class="px-4 py-3 border-b border-slate-100 flex items-start gap-3">
        <div class="flex-1">
          <h3 class="font-semibold text-slate-900">{L(exercise.title)}</h3>
          <p class="text-sm text-slate-500 italic">{L(exercise.intro)}</p>
        </div>
        <span
          class={`shrink-0 text-xs px-2 py-0.5 rounded-full font-medium ${accent.chip}`}
        >
          {badge}
        </span>
      </div>

      <div class="px-4 py-4">
        {exercise.kind === "cloze"
          ? <ClozeText text={pick(exercise.text, lang)} />
          : (
            <>
              <p class="text-slate-800 leading-relaxed">{L(exercise.text)}</p>
              <textarea
                rows={exercise.kind === "reflect" ? 6 : 5}
                placeholder={t("answerHere")}
                class="mt-3 w-full p-3 border border-slate-300 rounded-lg text-sm
                       leading-relaxed resize-y focus:ring-2 focus:ring-blue-400
                       focus:border-blue-400 outline-none"
              />
            </>
          )}

        {exercise.hint && (
          <p class={`mt-3 text-sm rounded-lg border px-3 py-2 ${accent.soft}`}>
            <span class="font-medium">{t("hintLabel")}</span> {L(exercise.hint)}
          </p>
        )}
      </div>
    </section>
  );
}

/** Renders the cloze text with a writable field wherever a gap was marked. */
function ClozeText({ text }: { text: string }) {
  const parts = clozeParts(text);
  return (
    <p class="text-slate-800 leading-loose">
      {parts.map((part, i) => (
        <span key={i}>
          {part}
          {i < parts.length - 1 && (
            <input
              type="text"
              size={12}
              class="mx-1 px-2 py-0.5 border-b-2 border-slate-400 bg-slate-50
                     rounded-t text-slate-900 focus:border-blue-500
                     focus:bg-blue-50 outline-none"
            />
          )}
        </span>
      ))}
    </p>
  );
}

const PrintIcon = () => (
  <svg width="14" height="14" viewBox="0 0 24 24" fill="currentColor">
    <path d="M7 3h10v4H7V3Zm-3 6h16a1 1 0 0 1 1 1v6a1 1 0 0 1-1 1h-2v4H6v-4H4a1 1 0 0 1-1-1v-6a1 1 0 0 1 1-1Zm4 8v3h8v-3H8Zm9-4.5a1 1 0 1 0 0-2 1 1 0 0 0 0 2Z" />
  </svg>
);

const LinkIcon = () => (
  <svg
    width="17"
    height="17"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    stroke-width="2"
    stroke-linecap="round"
    stroke-linejoin="round"
    aria-hidden="true"
  >
    <path d="M10 13a5 5 0 0 0 7.5.5l3-3a5 5 0 0 0-7.1-7.1l-1.7 1.7" />
    <path d="M14 11a5 5 0 0 0-7.5-.5l-3 3a5 5 0 0 0 7.1 7.1l1.7-1.7" />
  </svg>
);

function ScreenView({
  t,
  L,
  lang,
  screen,
  onOpenNotebook,
}: {
  t: (key: string) => string;
  L: (value: { de: string; en: string }) => string;
  lang: string;
  screen: Screen;
  onOpenNotebook?: (example: string, cell?: number) => void;
}) {
  return (
    <article class="max-w-3xl mx-auto px-4 py-8">
      <h3 class="text-2xl md:text-3xl font-bold text-slate-800 mb-6">
        {L(screen.title)}
      </h3>
      <div class="space-y-5">
        {screen.blocks.map((block, i) => (
          <BlockView
            key={i}
            block={block}
            t={t}
            L={L}
            lang={lang}
            onOpenNotebook={onOpenNotebook}
          />
        ))}
      </div>
    </article>
  );
}

/** Backticks in lesson text mark commands and filenames, never raw HTML. */
function inlineCode(text: string): ComponentChildren {
  return text.split(/(`[^`]+`)/g).map((part, i) =>
    part.startsWith("`") && part.endsWith("`")
      ? (
        <code
          key={i}
          class="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[0.9em] text-slate-900 break-all"
        >
          {part.slice(1, -1)}
        </code>
      )
      : part
  );
}

function CodeBox({ text: code, caption, lang }: {
  text: string;
  caption?: string;
  lang: string;
}) {
  const [copyState, setCopyState] = useState<"idle" | "copied" | "failed">(
    "idle",
  );
  const german = lang === "de";

  useEffect(() => setCopyState("idle"), [code]);

  const copyCode = async () => {
    try {
      if (!globalThis.navigator.clipboard?.writeText) {
        throw new Error("Clipboard unavailable");
      }
      await globalThis.navigator.clipboard.writeText(code);
      setCopyState("copied");
    } catch {
      // Some school browsers block the modern Clipboard API. Try the older
      // selection-based copy command before asking pupils to select manually.
      const field = document.createElement("textarea");
      field.value = code;
      field.style.position = "fixed";
      field.style.opacity = "0";
      document.body.appendChild(field);
      field.select();
      let copied = false;
      try {
        copied = document.execCommand("copy");
      } catch {
        copied = false;
      } finally {
        field.remove();
      }
      setCopyState(copied ? "copied" : "failed");
    }
  };

  return (
    <figure class="overflow-hidden rounded-lg border border-slate-700 bg-slate-900 text-slate-50 shadow-sm">
      <figcaption class="flex items-center justify-between gap-2 border-b border-slate-700 px-3 py-1.5 text-xs font-semibold text-slate-200">
        <span>{caption ?? "Code"}</span>
        <button
          type="button"
          onClick={copyCode}
          aria-label={german ? "Code kopieren" : "Copy code"}
          class="shrink-0 rounded-md border border-slate-500 px-2.5 py-1 text-xs font-semibold text-white hover:bg-slate-700 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-white"
        >
          {copyState === "copied"
            ? (german ? "Kopiert ✓" : "Copied ✓")
            : (german ? "Kopieren" : "Copy")}
        </button>
      </figcaption>
      <pre class="overflow-x-auto whitespace-pre-wrap break-words [overflow-wrap:anywhere] px-3 py-2 text-sm leading-relaxed"><code>{code}</code></pre>
      {copyState === "failed" && (
        <p
          role="status"
          class="border-t border-slate-700 px-3 py-2 text-xs text-amber-200"
        >
          {german
            ? "Kopieren wurde blockiert. Markiere den Code und drücke Strg+C."
            : "Copying was blocked. Select the code and press Ctrl+C."}
        </p>
      )}
    </figure>
  );
}

function BlockView({
  block,
  t,
  L,
  lang,
  onOpenNotebook,
}: {
  block: Block;
  t: (key: string) => string;
  L: (value: { de: string; en: string }) => string;
  lang: string;
  /** Opens an example notebook. Absent when nothing can host one. */
  onOpenNotebook?: (example: string, cell?: number) => void;
}) {
  switch (block.kind) {
    case "lead":
      return (
        <p class="text-lg md:text-xl text-slate-700 leading-relaxed font-medium">
          {inlineCode(L(block.text))}
        </p>
      );

    case "heading":
      return (
        <h4 class="text-lg font-bold text-slate-800 pt-3">{L(block.text)}</h4>
      );

    case "paragraph":
      return (
        <p class="text-slate-700 leading-relaxed">
          {inlineCode(L(block.text))}
        </p>
      );

    case "diagram":
      return (
        <figure
          class="rounded-2xl border border-slate-200 bg-white p-3 sm:p-4"
          data-learning-diagram={block.id}
        >
          <img
            src={learningDiagramUrl(block.id, lang)}
            alt={`${learningDiagramTitle(block.id, lang)}. ${L(block.caption)}`}
            width="760"
            class="block h-auto w-full max-w-full"
            loading="lazy"
          />
          <figcaption class="mt-3 text-sm leading-relaxed text-slate-600">
            {L(block.caption)}
          </figcaption>
        </figure>
      );

    case "code":
      return (
        <CodeBox
          text={L(block.text)}
          caption={block.caption ? L(block.caption) : undefined}
          lang={lang}
        />
      );

    case "list":
      return block.ordered
        ? (
          <ol class="list-decimal list-outside pl-6 space-y-1.5 text-slate-700 leading-relaxed marker:text-slate-400 marker:font-semibold">
            {block.items.map((item, i) => <li key={i}>{L(item)}</li>)}
          </ol>
        )
        : (
          <ul class="list-disc list-outside pl-6 space-y-1.5 text-slate-700 leading-relaxed marker:text-slate-400">
            {block.items.map((item, i) => <li key={i}>{L(item)}</li>)}
          </ul>
        );

    case "steps":
      return (
        <ol class="space-y-2.5">
          {block.items.map((step, i) => (
            <li
              key={i}
              class="flex gap-3 bg-white rounded-xl border border-slate-200 px-4 py-3 shadow-sm"
            >
              <span class="w-7 h-7 shrink-0 rounded-full bg-slate-800 text-white text-sm font-bold flex items-center justify-center">
                {i + 1}
              </span>
              <div class="min-w-0 flex-1">
                <p class="font-semibold text-slate-800">{L(step.title)}</p>
                <p class="text-slate-600 text-sm leading-relaxed mt-0.5">
                  {inlineCode(L(step.text))}
                </p>
                {step.code && (
                  <div class="mt-3">
                    <CodeBox
                      text={L(step.code.text)}
                      caption={step.code.caption
                        ? L(step.code.caption)
                        : undefined}
                      lang={lang}
                    />
                  </div>
                )}
                {step.link && (
                  <a
                    href={step.link.url}
                    target="_blank"
                    rel="noopener noreferrer"
                    class="mt-3 inline-flex items-center gap-1 text-sm font-semibold text-blue-700 underline hover:text-blue-900"
                  >
                    {L(step.link.label)} <span aria-hidden="true">↗</span>
                  </a>
                )}
                {step.download && (
                  <a
                    href={step.download.url}
                    download={step.download.filename}
                    class="mt-3 inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-semibold text-white hover:bg-indigo-700 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-indigo-600"
                  >
                    <span aria-hidden="true">⬇</span>
                    {L(step.download.label)}
                  </a>
                )}
              </div>
            </li>
          ))}
        </ol>
      );

    case "callout": {
      const labels: Record<string, string> = {
        tip: t("remember"),
        try: t("tryIt"),
        fact: t("funFact"),
        warn: t("heads"),
        note: t("numbers"),
      };
      return (
        <aside
          class={`flex gap-3 rounded-xl border-2 px-4 py-3 ${
            CALLOUTS[block.tone]
          }`}
        >
          <span class="text-2xl leading-none shrink-0">{block.icon}</span>
          <div class="min-w-0">
            <p class="font-bold text-sm">
              {block.title ? L(block.title) : labels[block.tone]}
            </p>
            <p class="leading-relaxed mt-0.5">{inlineCode(L(block.text))}</p>
          </div>
        </aside>
      );
    }

    case "table":
      return (
        <figure class="bg-white rounded-xl border border-slate-200 shadow-sm overflow-hidden">
          <div class="overflow-x-auto">
            <table
              lang={lang}
              class={`w-full text-sm border-collapse ${
                block.head.length <= 3 ? "table-fixed sm:table-auto" : ""
              }`}
            >
              <thead>
                <tr class="bg-slate-800 text-white text-left">
                  {block.head.map((cell, i) => (
                    <th
                      key={i}
                      class="px-3 py-2 font-semibold break-words hyphens-auto"
                    >
                      {L(cell)}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {block.rows.map((row, r) => (
                  <tr
                    key={r}
                    class={r % 2 ? "bg-slate-50" : "bg-white"}
                  >
                    {row.map((cell, c) => (
                      <td
                        key={c}
                        class={`px-3 py-2 border-t border-slate-100 align-top break-words hyphens-auto ${
                          c === 0 && block.highlightFirst
                            ? "font-semibold text-slate-800"
                            : "text-slate-600"
                        }`}
                      >
                        {L(cell)}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {block.caption && (
            <figcaption class="px-3 py-2 text-xs text-slate-500 border-t bg-slate-50">
              {L(block.caption)}
            </figcaption>
          )}
        </figure>
      );

    case "timeline":
      return (
        <ol class="relative border-l-2 border-slate-300 ml-3 space-y-5">
          {block.entries.map((entry, i) => (
            <li key={i} class="ml-5">
              <span class="absolute -left-[9px] w-4 h-4 rounded-full bg-slate-800 border-2 border-white" />
              <p class="text-xs font-bold uppercase tracking-wide text-slate-400">
                {entry.year}
              </p>
              <p class="font-semibold text-slate-800">{L(entry.title)}</p>
              <p class="text-slate-600 leading-relaxed text-sm mt-0.5">
                {L(entry.text)}
              </p>
            </li>
          ))}
        </ol>
      );

    case "stats":
      return (
        <div class="grid gap-3 sm:grid-cols-3">
          {block.entries.map((entry, i) => (
            <div
              key={i}
              class="bg-white rounded-xl border border-slate-200 shadow-sm px-4 py-3 text-center"
            >
              <p class="text-2xl font-bold text-slate-800">{entry.value}</p>
              <p class="text-sm font-medium text-slate-600 mt-0.5">
                {L(entry.label)}
              </p>
              {entry.hint && (
                <p class="text-xs text-slate-400 mt-1 leading-snug">
                  {L(entry.hint)}
                </p>
              )}
            </div>
          ))}
        </div>
      );

    case "quote":
      return (
        <blockquote class="border-l-4 border-slate-400 pl-4 py-1 italic text-slate-700">
          <p class="leading-relaxed">{L(block.text)}</p>
          {block.source && (
            <footer class="text-sm not-italic text-slate-500 mt-1">
              — {L(block.source)}
            </footer>
          )}
        </blockquote>
      );

    case "caption":
      return (
        <p class="text-xs text-slate-500 leading-relaxed border-l-2 border-slate-200 pl-3">
          {L(block.text)}
        </p>
      );

    case "notebook": {
      // Reading about a loop and writing one are two different things. This
      // is the bridge: one click and the example is open, at the right cell.
      const label = block.title ? L(block.title) : t("openNotebook");
      if (!onOpenNotebook) {
        // No host for the notebook window - show the text, drop the button,
        // so a reader is not offered something that cannot happen.
        return (
          <aside class="flex gap-3 rounded-xl border-2 px-4 py-3 border-slate-300 bg-slate-50 text-slate-700">
            <span class="text-2xl leading-none shrink-0">📓</span>
            <div class="min-w-0">
              <p class="font-bold text-sm">{label}</p>
              <p class="leading-relaxed mt-0.5">{L(block.text)}</p>
            </div>
          </aside>
        );
      }
      return (
        <button
          type="button"
          onClick={() => onOpenNotebook(block.example, block.cell)}
          class="group w-full text-left flex gap-3 rounded-xl border-2 px-4 py-3
                 border-indigo-300 bg-indigo-50 text-indigo-900 transition-all
                 hover:border-indigo-500 hover:bg-indigo-100 hover:shadow-md"
        >
          <span class="text-2xl leading-none shrink-0">📓</span>
          <div class="min-w-0 flex-1">
            <p class="font-bold text-sm">{label}</p>
            <p class="leading-relaxed mt-0.5">{L(block.text)}</p>
            <p class="text-xs font-semibold mt-2 text-indigo-700">
              {t("openNotebookHint")}
              <span class="inline-block ml-1 transition-transform group-hover:translate-x-0.5">
                →
              </span>
            </p>
          </div>
        </button>
      );
    }

    case "sources":
      return (
        <section class="bg-white rounded-xl border border-slate-200 shadow-sm px-4 py-3 mt-8">
          <h5 class="font-semibold text-slate-800 text-sm">
            📚 {t("sourcesTitle")}
          </h5>
          <p class="text-xs text-slate-400 mb-2">{t("sourcesHint")}</p>
          <ul class="space-y-1.5">
            {block.items.map((item, i) => (
              <li key={i} class="text-sm leading-snug">
                <a
                  href={item.url}
                  target="_blank"
                  rel="noopener noreferrer"
                  class="text-blue-700 hover:underline break-words"
                >
                  {L(item.label)}
                </a>
              </li>
            ))}
          </ul>
        </section>
      );
  }
}

// ------------------------------------------------------------------ pieces

function NavButton({
  children,
  onClick,
  disabled,
  primary,
}: {
  children: ComponentChildren;
  onClick: () => void;
  disabled?: boolean;
  primary?: boolean;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      class={`inline-flex items-center gap-1.5 px-4 py-2 rounded-lg text-sm
              font-medium border shadow-sm disabled:opacity-40
              disabled:cursor-not-allowed ${
        primary
          ? "bg-slate-800 border-slate-800 text-white hover:bg-slate-700"
          : "bg-white border-slate-300 text-slate-700 hover:border-slate-400"
      }`}
    >
      {children}
    </button>
  );
}

// ------------------------------------------------------------------- icons

const CloseIcon = () => (
  <svg width="16" height="16" viewBox="0 0 24 24" fill="currentColor">
    <path d="m19 6.4-1.4-1.4-5.6 5.6-5.6-5.6L5 6.4l5.6 5.6L5 17.6 6.4 19l5.6-5.6 5.6 5.6 1.4-1.4-5.6-5.6L19 6.4Z" />
  </svg>
);

const BackIcon = () => (
  <svg width="16" height="16" viewBox="0 0 24 24" fill="currentColor">
    <path d="M15.4 7.4 14 6l-6 6 6 6 1.4-1.4-4.6-4.6 4.6-4.6Z" />
  </svg>
);

const ForwardIcon = () => (
  <svg width="16" height="16" viewBox="0 0 24 24" fill="currentColor">
    <path d="M8.6 7.4 10 6l6 6-6 6-1.4-1.4 4.6-4.6-4.6-4.6Z" />
  </svg>
);
