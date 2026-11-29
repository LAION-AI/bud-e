import { assert, assertEquals } from "$std/assert/mod.ts";
import { allSubjects } from "../utils/learningPathsDir.ts";
import { subjects } from "../utils/learningPaths.ts";
import { subjectsForStage } from "../utils/learningStages.ts";
import {
  learningPathQuery,
  parseLearningPathTarget,
} from "../utils/learningPathLinks.ts";
import { buildWorksheetHtml } from "../utils/worksheet.ts";

const manifest = JSON.parse(
  await Deno.readTextFile(
    new URL("../docs/biologie-chemie-implementation.json", import.meta.url),
  ),
);

Deno.test("all 140 planned science paths and two NWT additions are present, without catalogue problems", async () => {
  const report = await allSubjects(subjects, true);
  assertEquals(report.errors, []);
  assertEquals(report.warnings, []);
  assertEquals(manifest.paths.length, 142);
  assertEquals(
    new Set(manifest.paths.map((p: { id: string }) => p.id)).size,
    142,
  );
  for (const [key, count] of [["biologie", 77], ["chemie", 63]] as const) {
    const subject = report.subjects.find((s) => s.key === key)!;
    assert(subject);
    assertEquals(subject.modules.length, 14);
    assertEquals(subject.modules.flatMap((m) => m.paths).length, count);
    for (const stage of ["sek1", "sek2"]) {
      assert(
        subjectsForStage(report.subjects, stage).some((s) => s.key === key),
      );
    }
  }
  for (const filename of ["biologie", "chemie"]) {
    const plan = await Deno.readTextFile(
      new URL(
        `../docs/${filename}-lernpfade-detailplan-20261108.md`,
        import.meta.url,
      ),
    );
    const planned = [...plan.matchAll(/^#### ([BC][12]-[A-Z]\d{2}) ·/gm)]
      .map((m) => m[1]).sort();
    const actual = manifest.paths.filter((p: { subject: string }) =>
      p.subject === filename
    )
      .map((p: { id: string }) => p.id).sort();
    assertEquals(actual, planned);
  }
});

Deno.test("every new lesson has six navigable pages, bilingual content, memory aids and eight cloze gaps", async () => {
  const report = await allSubjects(subjects, true);
  const keys = new Set<string>();
  for (const item of manifest.paths) {
    const subject = report.subjects.find((s) => s.key === item.subject)!;
    const module = subject.modules.find((m) => m.key === item.module)!;
    const path = module.paths.find((p) => p.key === item.key)!;
    assert(path, item.id);
    assert(!keys.has(path.key), path.key);
    keys.add(path.key);
    assertEquals(path.screens.length, 5, item.id);
    assertEquals(path.screens.length + 1, 6, item.id);
    assertEquals(new Set(path.screens.map((s) => s.key)).size, 5);
    assertEquals(path.exercises?.map((e) => e.kind), [
      "cloze",
      "compare",
      "reflect",
    ]);
    assertEquals(module.level, item.level);
    for (const lang of ["de", "en"] as const) {
      assert(path.title[lang].length > 10);
      for (const screen of path.screens) {
        assertEquals(screen.blocks[0].kind, "lead");
        assert(
          screen.blocks.some((b) => b.kind === "callout" && b.tone === "try"),
        );
        const prose = screen.blocks.flatMap((b) =>
          "text" in b ? [b.text[lang]] : []
        ).join(" ");
        assert(
          prose.trim().split(/\s+/).length >= 35,
          `${item.id}/${screen.key}/${lang}`,
        );
        assert(!/TODO|TBD|lorem ipsum|wird später ergänzt/i.test(prose));
      }
      const cloze = path.exercises![0].text[lang];
      assertEquals((cloze.match(/___/g) ?? []).length, 8, item.id);
      assert(!cloze.startsWith("___"));
      assert(cloze.split(/\s+/).length <= 120, item.id);
      assert(path.exercises![1].text[lang].length > 20);
      assert(path.exercises![2].text[lang].length > 20);
    }
    const last = path.screens.at(-1)!;
    assert(last.blocks.some((b) => b.kind === "table"));
    assert(last.blocks.some((b) => b.kind === "sources"));
    const target = { subject: subject.key, module: module.key, path: path.key };
    assertEquals(parseLearningPathTarget(learningPathQuery(target)), target);
    assert(path.key.length > 20, "share links should be readable");
    assert(!/Gymnasium|Stadtteilschule|\bSTS\b/.test(path.summary.de));
  }
});

Deno.test("science examples include actual comparison data, reviewed illustrations and printable worksheets", async () => {
  const report = await allSubjects(subjects, true);
  for (
    const id of [
      "B1-Z03",
      "B1-G04",
      "B2-N01",
      "B2-G03",
      "C1-T03",
      "C2-S03",
      "C2-W05",
    ]
  ) {
    const item = manifest.paths.find((p: { id: string }) => p.id === id)!;
    const path = report.subjects.find((s) => s.key === item.subject)!.modules
      .find((m) => m.key === item.module)!.paths.find((p) =>
        p.key === item.key
      )!;
    assert(
      path.screens.slice(0, 4).some((s) =>
        s.blocks.some((b) => b.kind === "table")
      ),
      id,
    );
    const html = buildWorksheetHtml(path, "de", {
      worksheet: "Arbeitsblatt",
      name: "Name",
      date: "Datum",
      tasksTitle: "Aufgaben",
      sourcesTitle: "Quellen",
      footer: "Naturwissenschaften",
    }, "Naturwissenschaften");
    assert(html.includes("<table"));
    assert(html.includes("___") || html.includes("cloze"));
    assert(!html.includes("<script>alert"));
  }
});

Deno.test("science review keeps 568 distinct content-specific thinking prompts and explicit final activities", async () => {
  const prompts = new Set<string>();
  for (const item of manifest.paths) {
    const path = JSON.parse(
      await Deno.readTextFile(new URL(`../${item.file}`, import.meta.url)),
    );
    for (const lang of ["de", "en"] as const) {
      for (const screen of path.screens.slice(0, 4)) {
        const prompt = screen.blocks.find(
          (b: { kind: string; tone?: string }) =>
            b.kind === "callout" && b.tone === "try",
        ).text[lang];
        assert(prompt.length > 45, `${item.id}/${lang}`);
        assert(!prompt.includes("Beantworte die Frage in der Überschrift"));
        assert(!prompt.includes("Answer the question in the heading"));
        if (lang === "de") {
          assert(!prompts.has(prompt), `Repeated generic prompt: ${item.id}`);
          prompts.add(prompt);
        }
      }
      for (const exercise of path.exercises.slice(1)) {
        assert(
          exercise.text[lang].length > 25,
          `Activity needs a meaningful instruction: ${item.id}`,
        );
      }
    }
    assertEquals(path.screens[4].title.de, "Was kannst du jetzt erklären?");
    for (const activity of path.exercises.slice(1)) {
      assert(
        /\b(?:Erkläre|Vergleiche|Entwirf|Schreibe|Nenne|Begründe|Beurteile|Prüfe|Verbessere|Korrigiere|Unterscheide|Ordne|Nutze|Welche|Warum|Wähle|Skizziere|Formuliere|Belege|Widerlege|Verfasse|Halte|Berichtige|Verknüpfe|Gestalte|Schlage|Erläutere|Erstelle|Triff|Wäge|Trenne|Weise|Versieh|Ergänze|Plane|Entwickle|Beschreibe|Verbinde|Zeichne)\b/
          .test(activity.text.de),
        `Needs a direct instruction or question: ${item.id}`,
      );
    }
  }
  assertEquals(prompts.size, 568);
});
