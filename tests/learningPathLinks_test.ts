import {
  learningPathQuery,
  learningPathShareUrl,
  parseLearningPathTarget,
} from "../utils/learningPathLinks.ts";

function assert(condition: unknown, message: string) {
  if (!condition) throw new Error(message);
}

Deno.test("learning path links are readable and round-trip", () => {
  const target = {
    subject: "informatik",
    module: "m2-rechnernetze",
    path: "woher-kommen-webseiten",
  };
  const query = learningPathQuery(target);
  assert(
    query === "?lernpfad=informatik/m2-rechnernetze/woher-kommen-webseiten",
    "unexpected link format",
  );
  assert(
    JSON.stringify(parseLearningPathTarget(query)) === JSON.stringify(target),
    "link did not round-trip",
  );
  assert(
    JSON.stringify(parseLearningPathTarget(`${query}&lang=de`)) ===
      JSON.stringify(target),
    "extra language parameter hid the link",
  );
});

Deno.test("learning path links reject malformed or unsafe keys", () => {
  for (
    const query of [
      "?lernpfad=",
      "?lernpfad=informatik/m2-rechnernetze",
      "?lernpfad=informatik/m2-rechnernetze/path/extra",
      "?lernpfad=../m2-rechnernetze/path",
      "?lernpfad=informatik/m2-rechnernetze/%3Cscript%3E",
      "?lernpfad=informatik/m2-rechnernetze/path&lernpfad=other/more/path",
    ]
  ) {
    assert(parseLearningPathTarget(query) === null, `accepted ${query}`);
  }
});

Deno.test("sharing preserves the public page or current room on either domain", () => {
  const target = {
    subject: "informatik",
    module: "m2-rechnernetze",
    path: "woher-kommen-webseiten",
  };
  const query = learningPathQuery(target);
  for (const origin of ["https://school.bud-e.ai", "https://bud-e.ai"]) {
    for (const path of ["/", "/schuhmann", "/maryasis", "/schuhmann/"]) {
      const link = learningPathShareUrl(
        target,
        `${origin}${path}?token=do-not-share&lang=en&lernpfad=old/old/old#page-4`,
      );
      assert(link === `${origin}${path}${query}`, `lost context: ${link}`);
      assert(!link.includes("do-not-share"), "shared unrelated query data");
      assert(!link.includes("#"), "shared the old hash");
      assert(
        JSON.stringify(parseLearningPathTarget(new URL(link).search)) ===
          JSON.stringify(target),
        "new link does not open the requested path",
      );
    }
  }
});

Deno.test("room share links still validate learning path keys", () => {
  let rejected = false;
  try {
    learningPathShareUrl(
      { subject: "informatik", module: "m2-rechnernetze", path: "../my" },
      "https://school.bud-e.ai/schuhmann",
    );
  } catch {
    rejected = true;
  }
  assert(rejected, "share link accepted an unsafe learning path key");
});
