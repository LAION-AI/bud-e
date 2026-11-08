import { assert, assertEquals } from "$std/assert/mod.ts";
import { allSubjects } from "../utils/learningPathsDir.ts";
import { subjects } from "../utils/learningPaths.ts";

function german(value: unknown): string {
  if (!value || typeof value !== "object") return "";
  const object = value as Record<string, unknown>;
  if (object.kind === "sources") return "";
  if (typeof object.de === "string") return object.de;
  return Object.values(object).map(german).join(" ");
}

Deno.test("curiosity expansion adds real depth to smaller physics modules", async () => {
  const report = await allSubjects(subjects, true);
  assertEquals(report.errors, []);
  assertEquals(report.warnings, []);
  const physics = report.subjects.find((s) => s.key === "physik")!;
  const minimum: Record<string, number> = {
    energieversorgung: 5,
    "materie-und-druck": 5,
    "physikalisch-arbeiten": 4,
    mechanik: 5,
    "uebergang-zur-oberstufe": 4,
    optik: 5,
    "materie-und-strahlung": 5,
    "kosmos-entdecken": 5,
    "waerme-und-klima": 5,
    "s2-felder": 6,
    "s2-wellen": 6,
    "s2-quanten": 6,
    "s2-kosmos": 5,
    "s2-relativitaet": 6,
  };
  for (const [key, count] of Object.entries(minimum)) {
    const module = physics.modules.find((m) => m.key === key);
    assert(
      module && module.paths.length >= count,
      `${key} needs at least ${count} paths`,
    );
  }
  assert(physics.modules.flatMap((m) => m.paths).length >= 90);
});

Deno.test("relativity and wave models have the requested concepts, diagrams and evidence limits", async () => {
  const report = await allSubjects(subjects, true);
  const physics = report.subjects.find((s) => s.key === "physik")!;
  const relativity = physics.modules.find((m) => m.key === "s2-relativitaet")!;
  assert(relativity);
  assertEquals(relativity.level, "sek2");
  const text = german(relativity.paths);
  for (
    const term of [
      /Zeitdilatation/i,
      /Längenkontraktion/i,
      /Zwilling/i,
      /allgemeine.*Relativität/i,
      /schwarz.*L[oö]ch/i,
      /Wurml[oö]ch/i,
    ]
  ) {
    assert(term.test(text), `missing concept ${term}`);
  }
  const wormhole = relativity.paths.find((p) =>
    /Wurml[oö]ch/i.test(german(p.title))
  );
  assert(wormhole);
  assert(
    /hypothetisch|spekulativ|nicht nachgewiesen|nicht beobachtet|keinen.*Nachweis/i
      .test(german(wormhole.screens)),
  );
  for (
    const [moduleKey, id] of [["s2-relativitaet", "light-clock"], [
      "s2-wellen",
      "huygens",
    ]]
  ) {
    const module = physics.modules.find((m) => m.key === moduleKey)!;
    assert(
      module.paths.some((p) =>
        p.screens.some((s) =>
          s.blocks.some((b) => b.kind === "diagram" && b.id === id)
        )
      ),
      id,
    );
  }
});
