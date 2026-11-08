import { assert, assertEquals } from "$std/assert/mod.ts";
import { allSubjects } from "../utils/learningPathsDir.ts";
import { subjects } from "../utils/learningPaths.ts";

function prose(value: unknown): string[] {
  if (Array.isArray(value)) return value.flatMap(prose);
  if (!value || typeof value !== "object") return [];
  const obj = value as Record<string, unknown>;
  if (obj.kind === "sources") return [];
  if (typeof obj.de === "string" && typeof obj.en === "string") {
    return [obj.de, obj.en];
  }
  return Object.values(obj).flatMap(prose);
}

Deno.test("physics offers both stages and five distinct acoustics paths without school-specific preview copy", async () => {
  const report = await allSubjects(subjects, true);
  assertEquals(report.errors, []);
  const physics = report.subjects.find((subject) => subject.key === "physik")!;
  assert(physics);
  assertEquals(
    physics.modules.find((module) => module.key === "akustik")!.paths.length,
    5,
  );
  assert(physics.modules.some((module) => module.level === "sek2"));
  const school =
    /\b(?:STS|NWT|Gymnasium|Stadtteilschule|Gym\d|gA|eA)\b|\bKlasse\s*\d|\bJahrgang(?:sstufe)?\s*\d/i;
  for (const module of physics.modules) {
    assert(!module.badge || !school.test(module.badge), module.key);
    const preview = prose([
      module.title,
      module.description,
      ...module.paths.flatMap((path) => [path.title, path.summary]),
    ]).join(" ");
    assert(!school.test(preview), `${module.key}: school-specific preview`);
    for (const path of module.paths) {
      assert(
        !school.test(prose(path.screens).join(" ")),
        `${path.key}: administrative curriculum text in a learner screen`,
      );
    }
  }
});

Deno.test("new physics paths are bilingual conceptual journeys with all three closing exercises", async () => {
  const report = await allSubjects(subjects, true);
  const physics = report.subjects.find((subject) => subject.key === "physik")!;
  let upper = 0;
  for (const module of physics.modules) {
    for (const path of module.paths) {
      const isUpper = module.level === "sek2";
      if (isUpper) upper++;
      assert(path.screens.length >= 4 && path.screens.length <= 5, path.key);
      assertEquals(path.exercises?.map((e) => e.kind), [
        "cloze",
        "compare",
        "reflect",
      ]);
      assertEquals(
        (path.exercises![0].text.de.match(/___/g) ?? []).length,
        (path.exercises![0].text.en.match(/___/g) ?? []).length,
      );
      for (const screen of path.screens) {
        const texts = prose(screen.blocks);
        for (let lang = 0; lang < 2; lang++) {
          const words = texts.filter((_, index) =>
            index % 2 === lang
          ).join(" ").split(/\s+/).filter(Boolean).length;
          assert(
            isUpper ? words >= 90 && words <= 240 : words >= 50 && words <= 210,
            `${path.key}/${screen.key}: only ${words} words in language ${lang}`,
          );
        }
      }
      const instructions = prose(path.exercises).join(" ");
      assert(!/\bberechne\b|\bcalculate the\b/i.test(instructions), path.key);
      assert(
        path.screens.at(-1)!.blocks.some((block) => block.kind === "sources"),
        path.key,
      );
    }
  }
  assert(upper >= 16, "at least four paths per upper-secondary module");
});

Deno.test("electricity starts with atoms and builds towards circuits, measurement and generators", async () => {
  const report = await allSubjects(subjects, true);
  assertEquals(report.errors, []);
  assertEquals(report.warnings, []);
  const physics = report.subjects.find((subject) => subject.key === "physik")!;
  const electricity = physics.modules.find((module) =>
    module.key === "elektrizitaetslehre"
  )!;
  assertEquals(electricity.paths.map((path) => path.key), [
    "atommodell",
    "elektrostatik-und-ladung",
    "leiter-und-isolatoren",
    "stromkreis",
    "stromstaerke",
    "spannung",
    "strom-und-spannung-messen",
    "reihe-und-parallel",
    "ohmsches-gesetz",
    "energie-und-leistung",
    "sicherheit-und-blitz",
    "magnete-und-motoren",
    "induktion-und-generator",
  ]);
  const lower = physics.modules.filter((module) => module.level !== "sek2");
  assert(lower.reduce((n, module) => n + module.paths.length, 0) >= 50);
  for (
    const key of [
      "sterne-lichtjahre-und-signale",
      "kraftwerke-und-strommix",
      "brechung-und-himmelsbilder",
    ]
  ) {
    assert(
      lower.some((module) => module.paths.some((path) => path.key === key)),
      key,
    );
  }
});

Deno.test("physics topics offer distinct journeys and energy has foundations before applications", async () => {
  const report = await allSubjects(subjects, true);
  assertEquals(report.errors, []);
  assertEquals(report.warnings, []);
  const physics = report.subjects.find((subject) => subject.key === "physik")!;
  const paragraphs = new Map<string, string>();
  for (const module of physics.modules) {
    if (module.key !== "elektrizitaetslehre") {
      assert(module.paths.length >= 3 && module.paths.length <= 8, module.key);
    }
    const keys = module.paths.map((path) => path.key);
    assertEquals(new Set(keys).size, keys.length, module.key);
    for (const path of module.paths) {
      assert(
        (path.exercises![0].text.de.match(/___/g) ?? []).length >= 8,
        path.key,
      );
      for (const screen of path.screens) {
        for (const block of screen.blocks) {
          if (block.kind !== "paragraph" && block.kind !== "lead") continue;
          const value = block.text.de.trim().replace(/\s+/g, " ");
          if (value.length < 200) continue;
          const label = `${module.key}/${path.key}/${screen.key}`;
          assert(
            !paragraphs.has(value),
            `${label} repeats ${paragraphs.get(value)}`,
          );
          paragraphs.set(value, label);
        }
      }
    }
  }
  const energy = physics.modules.find((module) =>
    module.key === "energieversorgung"
  )!;
  assertEquals(energy.paths.slice(0, 2).map((path) => path.key), [
    "energieformen-im-alltag",
    "energie-umwandeln-und-erhalten",
  ]);
  const text = prose(energy.paths.slice(0, 2).flatMap((path) => path.screens))
    .join(" ");
  for (
    const term of [
      "Bewegungsenergie",
      "Spannenergie",
      "Lageenergie",
      "chemisch",
      "Strahlungsenergie",
      "Kernenergie",
      "Energieerhaltung",
    ]
  ) {
    assert(text.includes(term), `energy foundation missing ${term}`);
  }
});

Deno.test("all physics URLs shared before the expansion remain available", async () => {
  const expected: string[] = JSON.parse(
    await Deno.readTextFile(
      new URL("./fixtures/physics-shared-paths-20261108.json", import.meta.url),
    ),
  );
  const report = await allSubjects(subjects, true);
  const available = new Set(
    report.subjects.flatMap((subject) =>
      subject.modules.flatMap((module) =>
        module.paths.map((path) => `${subject.key}/${module.key}/${path.key}`)
      )
    ),
  );
  for (const key of expected) {
    assert(available.has(key), `shared link missing: ${key}`);
  }
});
