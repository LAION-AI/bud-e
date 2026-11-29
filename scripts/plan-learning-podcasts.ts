/** Resumable German rollout inventory; never makes a synthesis/model request. */
import { subjects } from "../utils/learningPaths.ts";
import { allSubjects } from "../utils/learningPathsDir.ts";
import { fromFileUrl, join } from "$std/path/mod.ts";

const root = fromFileUrl(new URL("..", import.meta.url));
const destination = join(root, "docs/podcast-rollout-de.json");
const previous = await Deno.readTextFile(destination).then(JSON.parse).catch(
  (error) => {
    if (!(error instanceof Deno.errors.NotFound)) throw error;
    return { paths: [], series: [] };
  },
);
const report = await allSubjects(subjects, true);
if (report.errors.length || report.warnings.length) {
  throw new Error(
    JSON.stringify({ errors: report.errors, warnings: report.warnings }),
  );
}
const priorPaths = new Map(
  previous.paths.map((p: { id: string }) => [p.id, p]),
);
const priority = [
  "informatik",
  "natur-und-technik",
  "physik",
  "biologie",
  "chemie",
];
const rank = (key: string) =>
  priority.includes(key) ? priority.indexOf(key) : priority.length;
const ordered = [...report.subjects].sort((a, b) => rank(a.key) - rank(b.key));
const paths: Array<Record<string, unknown>> = [];
const series: Array<Record<string, unknown>> = [];
// Module keys need not equal folder names (e.g. 01-forschen-und-messen).
const directories = new Map<string, string>();
for await (const subjectDir of Deno.readDir(join(root, "learning-paths"))) {
  if (!subjectDir.isDirectory || subjectDir.name.startsWith(".")) continue;
  const subjectMeta = JSON.parse(
    await Deno.readTextFile(
      join(root, "learning-paths", subjectDir.name, "_subject.json"),
    ),
  );
  for await (
    const moduleDir of Deno.readDir(
      join(root, "learning-paths", subjectDir.name),
    )
  ) {
    if (!moduleDir.isDirectory || moduleDir.name.startsWith(".")) continue;
    const moduleMeta = JSON.parse(
      await Deno.readTextFile(
        join(
          root,
          "learning-paths",
          subjectDir.name,
          moduleDir.name,
          "_module.json",
        ),
      ),
    );
    const id = (subjectMeta.key ?? subjectDir.name) + "/" +
      (moduleMeta.key ?? moduleDir.name);
    if (directories.has(id)) throw new Error("Ambiguous module source: " + id);
    directories.set(id, `learning-paths/${subjectDir.name}/${moduleDir.name}`);
  }
}
for (const subject of ordered) {
  for (const module of subject.modules) {
    const scope = module.key === "grundbildung" && subject.key === "informatik"
      ? "grundbildung"
      : subject.key + "--" + module.key;
    const directory = directories.get(subject.key + "/" + module.key);
    if (!directory) {
      throw new Error(
        "Missing module directory: " + subject.key + "/" + module.key,
      );
    }
    const dir = join(root, directory);
    const sourceFiles = new Map<string, string>();
    for await (const entry of Deno.readDir(dir)) {
      if (
        !entry.isFile || !entry.name.endsWith(".json") ||
        entry.name.startsWith("_")
      ) continue;
      const lesson = JSON.parse(await Deno.readTextFile(join(dir, entry.name)));
      if (sourceFiles.has(lesson.key)) {
        throw new Error("Duplicate lesson source: " + lesson.key);
      }
      sourceFiles.set(lesson.key, entry.name);
    }
    const scripts = scope === "grundbildung"
      ? "grundbildung"
      : subject.key === "physik" && module.key === "energieversorgung"
      ? "energieversorgung"
      : scope;
    const authored = new Map<string, string>();
    try {
      for await (
        const entry of Deno.readDir(join(root, "podcast-scripts", scripts))
      ) {
        if (!entry.isFile || !entry.name.endsWith(".json")) continue;
        const script = JSON.parse(
          await Deno.readTextFile(
            join(root, "podcast-scripts", scripts, entry.name),
          ),
        );
        if (authored.has(script.pathFile)) {
          throw new Error("Duplicate podcast script");
        }
        authored.set(script.pathFile, entry.name);
      }
    } catch (error) {
      if (!(error instanceof Deno.errors.NotFound)) throw error;
    }
    let number = Math.max(
      0,
      ...previous.paths.filter((p: { scope: string }) => p.scope === scope).map(
        (p: { number: number }) => p.number,
      ),
    );
    const missing: number[] = [];
    for (const path of module.paths) {
      const id = subject.key + "/" + module.key + "/" + path.key;
      const old = priorPaths.get(id) as { number: number } | undefined;
      const position = old?.number ?? ++number;
      const file = sourceFiles.get(path.key);
      if (!file) throw new Error("Missing file source: " + id);
      const script = authored.get(file);
      const published = path.podcast?.language === "de";
      if (!published) missing.push(position);
      paths.push({
        id,
        scope,
        number: position,
        title: path.title.de,
        language: "de",
        source: `${directory}/${file}`,
        script: script ? `podcast-scripts/${scripts}/${script}` : null,
        plannedScript: `podcast-scripts/${scripts}/${
          String(position).padStart(2, "0")
        }-${path.key}.json`,
        status: published
          ? "published"
          : script
          ? "script-ready"
          : "needs-script",
        requestedBestOf: published ? null : 8,
      });
    }
    const prior = previous.series.find((s: { scope: string }) =>
      s.scope === scope
    );
    if (!missing.length && !prior) continue;
    // Never shift a receipt's batch numbers when an earlier lesson goes live.
    const batches: number[][] = prior?.batches
      ? structuredClone(prior.batches)
      : [];
    const assigned = new Set(batches.flat());
    const unassigned = missing.filter((n) => !assigned.has(n));
    for (let i = 0; i < unassigned.length; i += 2) {
      batches.push(unassigned.slice(i, i + 2));
    }
    series.push({
      scope,
      subject: subject.key,
      module: module.key,
      title: module.title.de,
      sourceDirectory: directory,
      scripts,
      audioPrefix: prior?.audioPrefix ??
        (scope === "grundbildung"
          ? "grundbildung"
          : `lernweg-${String(series.length + 1).padStart(3, "0")}`),
      batches,
      workDate: prior?.workDate ?? "20261110",
      bestOf: 8,
    });
  }
}
const inventory = {
  version: 1,
  language: "de",
  bestOf: 8,
  order:
    "Informatische Grundbildung zuerst, danach übrige Informatik; Natur und Technik, Physik, Biologie, Chemie. Innerhalb der Module die angezeigte Lernreihenfolge.",
  statusMeaning:
    "needs-script ist nur vorgemerkt, kein GPU-Auftrag. script-ready heißt geschrieben, nicht veröffentlicht. Eine fertige Aufnahme wird erst nach Text-/Audioprüfung freigeschaltet. Alte veröffentlichte Podcasts werden nicht neu produziert.",
  counts: {
    total: paths.length,
    published: paths.filter((p) => p.status === "published").length,
    missing: paths.filter((p) => p.status !== "published").length,
  },
  series,
  paths,
};
if (Deno.args.includes("--write")) {
  await Deno.writeTextFile(
    destination,
    JSON.stringify(inventory, null, 2) + "\n",
  );
}
console.log(
  JSON.stringify({
    ...inventory.counts,
    series: series.length,
    scriptReady: paths.filter((p) => p.status === "script-ready").length,
    wrote: Deno.args.includes("--write"),
  }),
);
