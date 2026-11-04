import {
  assertEquals,
  assertStringIncludes,
  assertThrows,
} from "$std/assert/mod.ts";
import { answerGradingClarification } from "../utils/gradingClarification.ts";
import {
  type GradingCheckpoint,
  parseGradingCheckpoint,
  serializeGradingCheckpoint,
} from "../utils/gradingCheckpoint.ts";

function snapshot(): GradingCheckpoint {
  return {
    format: "bude-grading",
    version: 1,
    createdAt: new Date().toISOString(),
    work: { sources: [], pages: [], papers: [] },
    criteria: "Erklärungsaufgaben 2 Punkte.",
    feedback: "",
    automatic: true,
    groups: [],
    status: null,
    steps: [],
    report: "",
    lastAction: "mark",
  };
}
Deno.test("teacher's short answer is bound to the exact question and scoped override", () => {
  const result = answerGradingClarification(
    "Erklärungsaufgaben 2 Punkte.",
    "Aufgabe 2: gedruckt 3 Punkte, Auftrag 2. Was gilt?",
    "  3 Punkte  ",
  );
  assertStringIncludes(result, "Erklärungsaufgaben 2 Punkte.");
  assertStringIncludes(
    result,
    "Aufgabe 2: gedruckt 3 Punkte, Auftrag 2. Was gilt?",
  );
  assertStringIncludes(result, "Antwort der Lehrkraft:\n3 Punkte");
  assertStringIncludes(result, "Alle anderen Kriterien bleiben unverändert");
  assertThrows(() => answerGradingClarification("x", "Frage?", "  "));
  assertThrows(() =>
    answerGradingClarification("x", "Frage?", "a".repeat(4001))
  );
  assertThrows(() =>
    answerGradingClarification("x".repeat(19900), "Frage?", "3 Punkte")
  );
});
Deno.test("checkpoint preserves pending question and unsent answer, strips unknown fields", () => {
  const saved = snapshot();
  saved.clarification = {
    question: "Aufgabe 2 mit 2 oder 3 Punkten?",
    answer: "Bitte 3 Punkte.",
  };
  const restored = parseGradingCheckpoint(serializeGradingCheckpoint(saved));
  assertEquals(restored.clarification, saved.clarification);
  assertEquals(restored.automatic, true);
  const raw = {
    ...saved,
    clarification: { ...saved.clarification, secret: "must-not-export" },
  };
  assertEquals(
    serializeGradingCheckpoint(raw).includes("must-not-export"),
    false,
  );
  assertThrows(() =>
    parseGradingCheckpoint(
      JSON.stringify({
        ...saved,
        clarification: { question: "", answer: "x" },
      }),
    )
  );
  assertThrows(() =>
    parseGradingCheckpoint(
      JSON.stringify({
        ...saved,
        clarification: { question: "q", answer: "x".repeat(4001) },
      }),
    )
  );
});
Deno.test("old checkpoints remain importable without invented questions", () => {
  const old = snapshot();
  assertEquals(
    parseGradingCheckpoint(serializeGradingCheckpoint(old)).clarification,
    undefined,
  );
});
