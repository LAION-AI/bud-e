import { assertEquals, assertStringIncludes } from "$std/assert/mod.ts";
import { render } from "https://esm.sh/*preact-render-to-string@6.5.11";
import ClassroomCodeContent, { splitClassroomContent } from "../components/ClassroomCodeContent.tsx";
import { CODE_DOWNLOAD_INSTRUCTIONS, codeFile } from "../utils/codeDownload.ts";
import { GRADING_SELECTION_INSTRUCTIONS, gradingSelectionSignature } from "../utils/gradingSelection.ts";

Deno.test("code downloads use known safe extensions and Java's public class name", () => {
  for (const [lang, ext] of [["html", "html"], ["python", "py"], ["py", "py"], ["java", "java"], ["javascript", "js"], ["c++", "cpp"], ["bash", "sh"]]) {
    assertEquals(codeFile(lang, "example").ext, ext);
  }
  assertEquals(codeFile("python", "<html></html>").ext, "py");
  assertEquals(codeFile("", "<!doctype html><html></html>").ext, "html");
  assertEquals(codeFile("../../payload.exe", "hello").filename, "code-1.txt");
  assertEquals(codeFile("java", "public class Hello { }").filename, "Hello.java");
  assertEquals(codeFile("python filename=evil.exe", "print(2)").filename, "code-1.py");
});
Deno.test("fenced and nested code has downloads, inert HTML, copy and incomplete guard", () => {
  const html = "<!doctype html>\n<script>window.pwned=true</script>\n<p>Grüße 👋</p>";
  const markdown = "```html\n" + html + "\n```\n\n```python\nprint('ä')\n```";
  const parts = splitClassroomContent(markdown);
  assertEquals(parts[0].value, html);
  const out = render(<ClassroomCodeContent content={markdown} />);
  assertStringIncludes(out, "Code als .html herunterladen");
  assertStringIncludes(out, "Code als .py herunterladen");
  assertEquals(out.includes("<script>"), false);
  const partialText = "```html\n<html>";
  const partial = render(<ClassroomCodeContent content={partialText} />);
  assertStringIncludes(partial, "disabled");
  assertStringIncludes(partial, "Download ist noch gesperrt");
  const nestedText = "> ```java\n> public class Hello {}\n> ```";
  const nested = render(<ClassroomCodeContent content={nestedText} />);
  assertStringIncludes(nested, "Code als .java herunterladen");
  assertStringIncludes(CODE_DOWNLOAD_INSTRUCTIONS, "tatsächlichen Sprache");
});
Deno.test("exclusion approval binds to exact pages and conservative policy keeps weak student work", () => {
  const groups = [{pages:"2", ignored:true, note:"Unterrichtsblatt"}, {pages:"1", ignored:false}];
  assertEquals(gradingSelectionSignature(groups), gradingSelectionSignature(structuredClone(groups)));
  assertEquals(gradingSelectionSignature(groups) === gradingSelectionSignature([{...groups[0],pages:"3"}]), false);
  assertStringIncludes(GRADING_SELECTION_INSTRUCTIONS, "scheinbar sinnlose Schülerantworten");
  assertStringIncludes(GRADING_SELECTION_INSTRUCTIONS, "KEIN Ausschlussgrund");
  assertStringIncludes(GRADING_SELECTION_INSTRUCTIONS, "manuellen Modus");
});
