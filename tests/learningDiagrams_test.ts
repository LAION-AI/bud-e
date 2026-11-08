import { assert, assertEquals } from "$std/assert/mod.ts";
import { parseLearningPath } from "../utils/learningPathFile.ts";
import {
  isLearningDiagramId,
  LEARNING_DIAGRAM_IDS,
  learningDiagramSvg,
  learningDiagramTitle,
  learningDiagramUrl,
} from "../utils/learningDiagrams.ts";
import { buildWorksheetHtml } from "../utils/worksheet.ts";

const L = (text: string) => ({ de: text, en: text });
const fixture = (
  id = "atom",
  caption = L("Ein Modell, keine echte Umlaufbahn."),
) => ({
  key: "schaubild-test",
  title: L("Licht und Ladung"),
  summary: L("Schau genau hin."),
  screens: [{
    key: "eins",
    title: L("Ein Schaubild"),
    blocks: [{ kind: "diagram", id, caption }],
  }],
});
Deno.test("reviewed diagrams validate and embed self-contained SVG in both languages", () => {
  for (const id of LEARNING_DIAGRAM_IDS) {
    const result = parseLearningPath(fixture(id), "fixture");
    assertEquals(result.errors, []);
    assert(result.path);
    for (const lang of ["de", "en"]) {
      const svg = learningDiagramSvg(id, lang);
      assert(svg.includes("<title>" + learningDiagramTitle(id, lang)));
      assert(!/<script|foreignObject|<image|onload=|href=/.test(svg));
      assertEquals(
        decodeURIComponent(
          learningDiagramUrl(id, lang).split(",").slice(1).join(","),
        ),
        svg,
      );
      assert(svg.includes('viewBox="0 0 760 '));
    }
  }
});
Deno.test("JSON cannot inject an external image, raw SVG or unreviewed diagram", () => {
  for (
    const id of [
      "https://example.org/track.svg",
      "<svg onload=alert(1)>",
      "../atom",
      "not-reviewed",
    ]
  ) {
    assert(!isLearningDiagramId(id));
    assert(parseLearningPath(fixture(id), "fixture").errors.length > 0);
  }
  const raw = fixture();
  // @ts-expect-error verify a missing required accessibility caption
  delete raw.screens[0].blocks[0].caption;
  assert(parseLearningPath(raw, "fixture").errors.length > 0);
});
Deno.test("printout includes the diagram without remote files and escapes its caption", () => {
  const result = parseLearningPath(
    fixture("atom", L('<script>alert("no")</script>')),
    "fixture",
  );
  assert(result.path);
  const html = buildWorksheetHtml(result.path, "de", {
    worksheet: "Arbeitsblatt",
    name: "Name",
    date: "Datum",
    tasksTitle: "Aufgaben",
    sourcesTitle: "Quellen",
    footer: "Physik",
  }, "Physik");
  assert(html.includes("data:image/svg+xml;charset=utf-8,"));
  assert(html.includes("&lt;script&gt;"));
  assert(!html.includes("<script>alert"));
  assert(!/<img[^>]+src="https?:/.test(html));
});
Deno.test("shadow screen bands agree with boundary ray geometry; electron symbols agree with a neutral helium atom", () => {
  const boundaries = [220, 260].map((sy) =>
    [210, 270].map((by) => sy + (by - sy) * 550 / 200)
  );
  assertEquals(boundaries, [[192.5, 357.5], [122.5, 287.5]]);
  const shadow = learningDiagramSvg("shadow", "de");
  assert(shadow.includes('y="192.5" width="25" height="95"'));
  const atom = learningDiagramSvg("atom", "de");
  assert(atom.includes("2 Protonen"));
  assert(atom.includes("2 Neutronen"));
  assert(atom.includes("2 Elektronen"));
  assert(atom.includes("Keine festen Kreisbahnen"));
});
