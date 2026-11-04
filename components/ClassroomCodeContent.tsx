import CodeBlock from "./CodeBlock.tsx";
import MarkdownText from "./MarkdownText.tsx";

export type ContentPart =
  | { kind: "text"; value: string }
  | { kind: "code"; value: string; language: string; incomplete?: boolean };

/** Split fenced Markdown code without interpreting any model output as HTML. */
export function splitClassroomContent(content: string): ContentPart[] {
  const parts: ContentPart[] = [];
  const fence = /^[ \t]{0,3}(`{3,}|~{3,})([^\r\n]*)\r?\n/gm;
  let at = 0;
  while (at < content.length) {
    fence.lastIndex = at;
    const match = fence.exec(content);
    if (!match) break;
    const start = match.index;
    if (start > at) {
      parts.push({ kind: "text", value: content.slice(at, start) });
    }
    const marker = match[1][0];
    const closing = new RegExp(
      `^[ \\t]{0,3}${marker}{${match[1].length},}[ \\t]*(?:\\r?\\n|$)`,
      "gm",
    );
    closing.lastIndex = fence.lastIndex;
    const end = closing.exec(content);
    parts.push({
      kind: "code",
      language: match[2].trim().slice(0, 40) || "Code",
      value: content.slice(fence.lastIndex, end?.index ?? content.length)
        .replace(/\r?\n$/, ""),
      ...(!end ? { incomplete: true } : {}),
    });
    at = end ? closing.lastIndex : content.length;
  }
  if (at < content.length) {
    parts.push({ kind: "text", value: content.slice(at) });
  }
  if (parts.length === 1 && parts[0].kind === "text") {
    const html = /^(?:<!doctype\s+html|<html\b)/im.exec(content);
    if (
      html &&
      (html.index === 0 || /<(?:head|body)\b/i.test(content.slice(html.index)))
    ) {
      const prefix = content.slice(0, html.index);
      const htmlText = content.slice(html.index);
      const close = /<\/html\s*>/i.exec(htmlText);
      const end = close ? close.index + close[0].length : htmlText.length;
      const result: ContentPart[] = [];
      if (prefix) result.push({ kind: "text", value: prefix });
      result.push({
        kind: "code",
        value: htmlText.slice(0, end),
        language: "html",
        ...(!close ? { incomplete: true } : {}),
      });
      if (htmlText.slice(end)) {
        result.push({ kind: "text", value: htmlText.slice(end) });
      }
      return result;
    }
  }
  return parts.length ? parts : [{ kind: "text", value: content }];
}

export default function ClassroomCodeContent({ content }: { content: string }) {
  const parts = splitClassroomContent(content);
  return (
    <div class="space-y-2">
      {parts.map((part, index) =>
        part.kind === "text"
          ? <MarkdownText key={index} text={part.value} />
          : (
            <CodeBlock
              key={index}
              code={part.value}
              language={part.language}
              incomplete={part.incomplete}
              index={index + 1}
            />
          )
      )}
    </div>
  );
}
