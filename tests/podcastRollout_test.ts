import { assert, assertEquals } from "$std/assert/mod.ts";
import { subjects } from "../utils/learningPaths.ts";
import { allSubjects } from "../utils/learningPathsDir.ts";

Deno.test("rollout covers every unique path and starts with all six computing basics", async () => {
  const plan = JSON.parse(
    await Deno.readTextFile("docs/podcast-rollout-de.json"),
  );
  const report = await allSubjects(subjects, true);
  assertEquals(report.errors, []);
  assertEquals(report.warnings, []);
  const expected = report.subjects.flatMap((s) =>
    s.modules.flatMap((m) =>
      m.paths.map((p) => ({
        id: `${s.key}/${m.key}/${p.key}`,
        published: p.podcast?.language === "de",
      }))
    )
  );
  assertEquals(plan.language, "de");
  assertEquals(plan.bestOf, 8);
  assertEquals(plan.paths.length, expected.length);
  assertEquals(
    new Set(plan.paths.map((p: { id: string }) => p.id)).size,
    expected.length,
  );
  assertEquals(
    new Set(plan.paths.map((p: { id: string }) => p.id)),
    new Set(expected.map((p) => p.id)),
  );
  assertEquals(
    plan.counts.published,
    expected.filter((p) => p.published).length,
  );
  assertEquals(
    plan.counts.missing,
    expected.filter((p) => !p.published).length,
  );
  assert(
    plan.paths.slice(0, 6).every((p: { scope: string }) =>
      p.scope === "grundbildung"
    ),
  );
  assertEquals(plan.series[0].batches, [[1, 2], [3, 4], [5, 6]]);
  for (const row of plan.paths) {
    const original = JSON.parse(await Deno.readTextFile(row.source));
    assertEquals(original.key, row.id.split("/")[2]);
    assertEquals(row.language, "de");
    if (row.status !== "published") assertEquals(row.requestedBestOf, 8);
    const series = plan.series.find((s: { scope: string }) =>
      s.scope === row.scope
    );
    if (series && row.status !== "published") {
      const basename = `${series.audioPrefix}-${original.key}-de`;
      assert(
        /^[a-z0-9][a-z0-9-]{0,99}$/.test(basename),
        `unpublishable audio name: ${basename}`,
      );
    }
  }
});

Deno.test("exporting the six built-in sources changes no lesson text or exercise", async () => {
  const module = subjects.find((s) => s.key === "informatik")!.modules.find((
    m,
  ) => m.key === "grundbildung")!;
  const plan = JSON.parse(
    await Deno.readTextFile("docs/podcast-rollout-de.json"),
  );
  for (const original of module.paths) {
    const entry = plan.paths.find((p: { id: string }) =>
      p.id === `informatik/grundbildung/${original.key}`
    );
    const exported = JSON.parse(await Deno.readTextFile(entry.source));
    delete exported.podcast;
    assertEquals(exported, original);
  }
});
