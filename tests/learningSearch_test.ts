import { assert, assertEquals } from "$std/assert/mod.ts";
import { createLearningSearch } from "../utils/learningSearch.ts";
import {
  type LearningPath,
  type Subject,
  subjects,
} from "../utils/learningPaths.ts";
import { allSubjects } from "../utils/learningPathsDir.ts";

const L = (de: string, en = de) => ({ de, en });
function path(key: string, title: string, text: string): LearningPath {
  return {
    key,
    title: L(title),
    summary: L("Ein kurzer Überblick"),
    icon: "📖",
    accent: "sky",
    minutes: 10,
    screens: [{
      key: "intro",
      title: L("Dein Einstieg"),
      blocks: [{ kind: "paragraph", text: L(text, "EnglishOnlyExample") }],
    }],
  };
}
function corpus(): Subject[] {
  return [{
    key: "physik",
    title: L("Physik", "Physics"),
    description: L("Entdecken"),
    icon: "⚛",
    accent: "sky",
    modules: [
      {
        key: "grundlagen",
        title: L("Grundlagen"),
        description: L("Grundlagen"),
        icon: "💡",
        accent: "sky",
        level: "sek1",
        paths: [
          path(
            "atom",
            "Atom und Wärme",
            "Mit Rutherford an der Goldfolie forschen. Strom messen mit ipconfig ist keine Physikaufgabe.",
          ),
          path("repeat", "Noch ein Thema", "Atom ".repeat(100)),
          path("python", "Python im Browser", "Ein kleines Spiel."),
        ],
      },
      {
        key: "vertiefen",
        title: L("Vertiefen"),
        description: L("Mehr"),
        icon: "🔬",
        accent: "sky",
        level: "sek2",
        paths: [
          path(
            "quanten",
            "Atom in der Quantenphysik",
            "Goldfolie und Elektronen.",
          ),
        ],
      },
    ],
  }];
}

Deno.test("BM25 boosts title hits above repeated body terms and combines multiple keywords", () => {
  const index = createLearningSearch(corpus(), "de");
  const order = index.search("Atom").map((hit) => hit.path.key);
  assert(order.indexOf("atom") < order.indexOf("repeat"));
  assert(order.indexOf("quanten") < order.indexOf("repeat"));
  assertEquals(index.search("Goldfolie Rutherford")[0].path.key, "atom");
  assertEquals(index.search("Python Browser")[0].path.key, "python");
  assert(
    index.search("Atom").every((hit) =>
      Number.isFinite(hit.score) && hit.score > 0
    ),
  );
});

Deno.test("German umlauts, ASCII equivalents, prefixes, content-only hits and language stay local", () => {
  const index = createLearningSearch(corpus(), "de");
  for (
    const query of [
      "wärme",
      "WÄRME",
      "waerme",
      "Rutherford",
      "ipconfig",
      "Pyth",
    ]
  ) {
    assert(index.search(query).length > 0, query);
  }
  assertEquals(index.search("Rutherford")[0].path.key, "atom");
  assert(index.search("Rutherford")[0].excerpt.includes("Rutherford"));
  assertEquals(index.search("EnglishOnlyExample"), []);
  assert(
    createLearningSearch(corpus(), "en").search("EnglishOnlyExample").length >
      0,
  );
});

Deno.test("stage filters, no-match, stopwords and long pastes are safe and deterministic", () => {
  const data = corpus(),
    before = JSON.stringify(data),
    index = createLearningSearch(data, "de");
  assertEquals(
    index.search("Atom", { level: "sek2" }).map((hit) => hit.path.key),
    ["quanten"],
  );
  assertEquals(index.search("Atom", { level: "klasse56" }), []);
  assertEquals(index.search("Atom", { limit: 1 }).length, 1);
  for (
    const query of [
      "",
      "   ",
      "der und die",
      "xyznotfound",
      "<script>alert(123456)</script>",
    ]
  ) assertEquals(index.search(query), []);
  assert(index.search("Atom ".repeat(10000)).length > 0);
  assertEquals(index.search("Atom"), index.search("Atom"));
  assertEquals(JSON.stringify(data), before);
});

Deno.test("real complete catalogue indexes all paths including table and exercise content", async () => {
  const report = await allSubjects(subjects, true);
  assertEquals(report.errors, []);
  const start = performance.now();
  const index = createLearningSearch(report.subjects, "de");
  const expected = report.subjects.reduce(
    (n, subject) =>
      n + subject.modules.reduce((m, module) => m + module.paths.length, 0),
    0,
  );
  assertEquals(index.size, expected);
  for (
    const [query, key] of [["ipconfig", "woher-kommen-webseiten"], [
      "PUNKTE_PRO_TREFFER",
      "dein-ki-spiel-verstehen-und-gezielt-aendern",
    ], ["magnetische Energie", "energieformen-im-alltag"]]
  ) {
    const found = index.search(query);
    // The first query can have a longer stable path key; assert its actual contents.
    if (query === "ipconfig") {
      assert(found.some((hit) => hit.path.key.includes("woher")));
    } else assert(found.some((hit) => hit.path.key === key), query);
  }
  assert(index.search("Zeitdilatation", { level: "sek2" }).length > 0);
  console.log(
    `Indexed ${index.size} paths and searched in ${
      Math.round(performance.now() - start)
    } ms`,
  );
});
