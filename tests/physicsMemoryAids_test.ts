import { assert, assertEquals } from "$std/assert/mod.ts";
import { subjects } from "../utils/learningPaths.ts";
import { allSubjects } from "../utils/learningPathsDir.ts";
import { buildWorksheetHtml } from "../utils/worksheet.ts";

Deno.test("energy starts with a complete school overview and prints every form", async () => {
  const report = await allSubjects(subjects, true);
  const physics = report.subjects.find((s) => s.key === "physik")!;
  const path = physics.modules.find((m) => m.key === "energieversorgung")!.paths
    .find((p) => p.key === "energieformen-im-alltag")!;
  const overview = path.screens[0];
  const table = overview.blocks.find((b) => b.kind === "table");
  assert(table?.kind === "table");
  assertEquals(table.rows.length, 11);
  const forms = table.rows.map((r) => r[0].de).join(" ");
  for (
    const term of [
      "Bewegungsenergie",
      "Lageenergie",
      "Spannenergie",
      "Chemische Energie",
      "Thermische Energie",
      "Elektrische Energie",
      "Magnetische Energie",
      "Strahlungsenergie",
      "Kernenergie",
      "Drehenergie",
      "Schallenergie",
    ]
  ) assert(forms.includes(term), term);
  assert(!table.rows.some((r) => r[0].de === "Sonnenenergie"));
  assert(!overview.blocks.some((b) => b.kind === "sources"));
  assert(path.screens.at(-1)!.blocks.some((b) => b.kind === "sources"));
  for (const lang of ["de", "en"] as const) {
    const html = buildWorksheetHtml(path, lang, {
      worksheet: "Worksheet",
      name: "Name",
      date: "Date",
      tasksTitle: "Tasks",
      sourcesTitle: "Sources",
      footer: "Physics",
    }, "Physics");
    for (const row of table.rows) {
      assert(html.includes(row[0][lang]), row[0][lang]);
    }
    assert(html.includes("<table"));
  }
});

Deno.test("comparison tables have examples, consistent cells and both languages", async () => {
  const report = await allSubjects(subjects, true);
  const physics = report.subjects.find((s) => s.key === "physik")!;
  for (
    const key of [
      "energieformen-im-alltag",
      "energie-umwandeln-und-erhalten",
      "spannung",
      "reibung-und-bremsen",
      "verdunsten-und-kuehlen",
    ]
  ) {
    const path = physics.modules.flatMap((m) => m.paths).find((p) =>
      p.key === key
    )!;
    const tables = path.screens.flatMap((s) => s.blocks).filter((b) =>
      b.kind === "table"
    );
    assert(tables.length > 0, key);
    for (const table of tables) {
      assert(table.caption?.de && table.caption.en);
      for (const row of table.rows) {
        assertEquals(row.length, table.head.length);
        for (const cell of row) assert(cell.de.trim() && cell.en.trim());
      }
    }
  }
});
