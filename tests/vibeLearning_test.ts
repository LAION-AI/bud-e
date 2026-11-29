import { assert, assertEquals } from "$std/assert/mod.ts";
import { allSubjects } from "../utils/learningPathsDir.ts";
import { subjects } from "../utils/learningPaths.ts";
import {
  learningPathQuery,
  parseLearningPathTarget,
} from "../utils/learningPathLinks.ts";
import { buildWorksheetHtml } from "../utils/worksheet.ts";
import { EXAMPLES, notebookFromExample } from "../utils/notebookExamples.ts";
import { fromIpynb } from "../utils/notebookImport.ts";
import { toIpynb } from "../utils/notebookStore.ts";
import { handler as download } from "../routes/api/download-vibe.ts";

async function module() {
  const report = await allSubjects(subjects, true);
  assertEquals(report.errors, []);
  assertEquals(report.warnings, []);
  const value = report.subjects.find((s) => s.key === "informatik")?.modules
    .find((m) => m.key === "m3-vibe-coding");
  assert(value, "Vibe coding module missing");
  return value;
}

Deno.test("vibe coding offers three core paths followed by notebooks and Python files in secondary 1", async () => {
  const mod = await module();
  assertEquals(mod.level, "sek1");
  assertEquals(mod.paths.map((p) => p.key), [
    "deine-idee-wird-ein-python-browserspiel",
    "so-versteht-die-ki-deine-spielidee",
    "dein-ki-spiel-verstehen-und-gezielt-aendern",
    "jupyter-dein-python-experimentierheft",
    "python-dateien-und-terminal-als-zusatzweg",
  ]);
  assertEquals(mod.paths.reduce((sum, p) => sum + p.screens.length, 0), 27);
  for (const path of mod.paths) {
    assert(path.screens.length >= 5 && path.screens.length <= 7);
    assertEquals(path.exercises?.map((e) => e.kind), [
      "cloze",
      "compare",
      "reflect",
    ]);
    for (const lang of ["de", "en"] as const) {
      assertEquals(
        (path.exercises![0].text[lang].match(/___/g) ?? []).length,
        8,
      );
      for (const s of path.screens) {
        assertEquals(s.blocks[0].kind, "lead");
        assert(
          s.blocks.some((b) => b.kind === "callout" && b.tone === "try"),
          path.key + "/" + s.key,
        );
        const text = JSON.stringify(
          s.blocks.map((b) => "text" in b ? b.text[lang] : ""),
        );
        assert(!/TODO|TBD|lorem ipsum|wird später ergänzt/i.test(text));
      }
      const printable = buildWorksheetHtml(path, lang, {
        worksheet: "Arbeitsblatt",
        name: "Name",
        date: "Datum",
        sourcesTitle: "Quellen",
        footer: "Lernpfade",
        tasksTitle: "Aufgaben",
      }, "Informatik");
      assert(printable.includes(path.title[lang]));
      assert(
        !printable.includes('<script type="py">'),
        "code must remain escaped/inert in handouts",
      );
    }
    const target = { subject: "informatik", module: mod.key, path: path.key };
    assertEquals(parseLearningPathTarget(learningPathQuery(target)), target);
    assert(path.screens.at(-1)!.blocks.some((b) => b.kind === "sources"));
  }
});

Deno.test("vibe requests, file actions, units and comments are explicit rather than hidden assumptions", async () => {
  const mod = await module();
  const prompt = JSON.stringify(mod.paths[1]);
  for (
    const required of [
      "Zeile für Zeile",
      "Sprachangabe html",
      "keine Passwörter",
      "Steuerung",
      "Stopp · Text einfügen",
    ]
  ) assert(prompt.toLowerCase().includes(required.toLowerCase()), required);
  const reading = JSON.stringify(mod.paths[2]);
  for (
    const required of [
      "Andere App auswählen",
      "CSS-Pixel",
      "PUNKTE_PRO_TREFFER",
      "Vorhersage",
      "Codeausschnitt",
    ]
  ) assert(reading.includes(required), required);
  const downloads = mod.paths.flatMap((p) =>
    p.screens.flatMap((s) =>
      s.blocks.flatMap((b) =>
        b.kind === "steps"
          ? b.items.flatMap((i) => i.download ? [i.download] : [])
          : []
      )
    )
  );
  assertEquals(downloads.length, 2);
  assert(
    downloads.every((d) =>
      d.url === "/api/download-vibe" && d.filename === "sternenfaenger.html"
    ),
  );
});

Deno.test("vibe notebook is a three-cell experiment and round-trips the .ipynb import", () => {
  const spec = EXAMPLES.find((e) => e.key === "vibe-lab");
  assert(spec);
  const nb = notebookFromExample(spec, "de");
  const cells = nb.cells.filter((c) => c.type === "code");
  assertEquals(cells.length, 3);
  assert(cells[0].source.includes("punkte_pro_treffer = 2"));
  assert(cells[1].source.includes("punkte = treffer * punkte_pro_treffer"));
  assert(cells[2].source.includes('"★" * punkte'));
  assertEquals(
    fromIpynb(toIpynb(nb)).notebook.cells.map((c) => c.source),
    nb.cells.map((c) => c.source),
  );
});

Deno.test("teaching game download is an actual attachment containing inline commented Python", async () => {
  const response = await download.GET!(
    new Request("https://school.bud-e.ai/api/download-vibe"),
    {} as never,
  );
  assertEquals(response.status, 200);
  assertEquals(
    response.headers.get("content-disposition"),
    'attachment; filename="sternenfaenger.html"',
  );
  assertEquals(response.headers.get("x-content-type-options"), "nosniff");
  const html = await response.text();
  assert(html.startsWith("<!DOCTYPE html>"));
  assert(html.includes('<script type="py">'));
  assert(html.includes("pyscript.net/releases/2026.1.1/core.js"));
  assert(!/\.py["']|pygame|sk-or-v1-|rqsty-/i.test(html));
  assert(html.includes("PUNKTE_PRO_TREFFER = 1"));
});
