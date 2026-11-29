import { assertEquals, assertRejects } from "$std/assert/mod.ts";
import { needsImageContext, prepareImagePrompt } from "../utils/imagePrompt.ts";

Deno.test("standalone and explicitly marked image prompts are preserved without a paid preparatory call", async () => {
  for (
    const input of [
      "Ein roter Fuchs im Schnee, Aquarell",
      "Prompt: A fox reading a story, watercolor",
    ]
  ) {
    const task = await prepareImagePrompt(input, [], () => {
      throw new Error("must not call");
    });
    assertEquals(task.prompt, input.replace(/^Prompt: /, ""));
    assertEquals(task.prepared, false);
  }
});
Deno.test("story references include the full history and produce an independent image instruction", async () => {
  const history = [{
    role: "assistant" as const,
    content: "Lina und ihr blauer Roboter retten eine Schildkröte.\n" +
      "Kontext ".repeat(9000),
  }];
  const task = await prepareImagePrompt(
    "Generiere ein Bild zu der Geschichte",
    history,
    (messages) => {
      assertEquals(messages[0], history[0]);
      assertEquals(messages.at(-1)?.role, "user");
      return Promise.resolve(
        "Lina und ein blauer Roboter retten eine Schildkröte am Strand, freundliche Illustration.",
      );
    },
  );
  assertEquals(task.prepared, true);
  assertEquals(task.prompt.includes("blauer Roboter"), true);
  for (
    const prompt of [
      "ein Bild dazu",
      "Illustriere meine letzte Nachricht",
      "Zeige diese Figur",
      "Illustrate this scene",
    ]
  ) assertEquals(needsImageContext(prompt), true);
});
Deno.test("unresolved context or broken prompt responses stop before image costs are incurred", async () => {
  for (
    const reply of [
      "FEHLENDER_KONTEXT",
      "",
      '```json\n{"prompt":"cat"}\n```',
      "x".repeat(7000),
    ]
  ) {
    await assertRejects(() =>
      prepareImagePrompt("Ein Bild dazu", [], () => Promise.resolve(reply))
    );
  }
});
