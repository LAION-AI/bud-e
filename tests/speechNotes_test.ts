import { assertEquals, assertStringIncludes } from "$std/assert/mod.ts";
import { createSpeechNotesFilter, speechNotesInstruction, spokenText } from "../utils/speechNotes.ts";

Deno.test("a shared preference removes only optional spoken brace notes", () => {
  const text = "I'm here. {ruhig {Pause} und leise} „Hallo?“ Ende.";
  assertEquals(spokenText(text, false), text);
  assertEquals(spokenText(text, true), "I'm here. „Hallo?“ Ende.");
  assertEquals(spokenText("Hallo{Pause}Welt!", true), "Hallo Welt!");
  assertEquals(spokenText("Hallo. {geheimer unfertiger Hinweis", true), "Hallo.");
  assertEquals(spokenText("Hallo. {ein nicht fertiger Hinweis", false), "Hallo. {ein nicht fertiger Hinweis");
  assertEquals(spokenText("{Hinweis alleine}", true), "");
});

Deno.test("machine objects and provider thought markup stay silent across stream boundaries", () => {
  const text = 'Anfang.<think role="internal">nicht <analysis>lesen</analysis></think>{ "value": "}}", "tool": {"x": 1}}{ruhig} Schluss!';
  for (const enabled of [true, false]) {
    const expected = enabled ? "Anfang. Schluss!" : "Anfang.{ruhig} Schluss!";
    assertEquals(spokenText(text, enabled), expected);
    for (let split = 1; split < text.length; split++) {
      const f = createSpeechNotesFilter(enabled);
      assertEquals(f.consume(text.slice(0, split)) + f.consume(text.slice(split)) + f.finish(), expected);
    }
  }
  assertEquals(spokenText("Antwort < 3. <thinking>nicht vorlesen", false), "Antwort < 3.");
  assertEquals(spokenText("Hier ein Zeichen: <", false), "Hier ein Zeichen: <");
});

Deno.test("prompts distinguish visible asides from private reasoning and preserve voice scenes", () => {
  assertStringIncludes(speechNotesInstruction(), "keine internen Denkprozesse");
  assertStringIncludes(speechNotesInstruction("de", true), "JSON-Struktur");
  assertStringIncludes(speechNotesInstruction("en"), "including narration, action and dialogue");
});
