/** Only known extensions; never trust a model-supplied path or MIME type. */
export function codeFile(language: string, code: string, index = 1) {
  const lang = language.trim().toLowerCase().split(/[\s{]/)[0];
  const types: Record<string, string> = {
    html: "html",
    html5: "html",
    htm: "html",
    python: "py",
    python3: "py",
    py: "py",
    javascript: "js",
    js: "js",
    typescript: "ts",
    ts: "ts",
    jsx: "jsx",
    tsx: "tsx",
    java: "java",
    css: "css",
    json: "json",
    xml: "xml",
    svg: "svg",
    sql: "sql",
    c: "c",
    cpp: "cpp",
    "c++": "cpp",
    csharp: "cs",
    "c#": "cs",
    cs: "cs",
    bash: "sh",
    shell: "sh",
    sh: "sh",
    zsh: "sh",
    powershell: "ps1",
    ps1: "ps1",
    batch: "bat",
    bat: "bat",
    markdown: "md",
    md: "md",
    yaml: "yaml",
    yml: "yaml",
    ruby: "rb",
    rb: "rb",
    rust: "rs",
    rs: "rs",
    go: "go",
    php: "php",
    kotlin: "kt",
    swift: "swift",
    r: "r",
    text: "txt",
    plaintext: "txt",
    txt: "txt",
  };
  // Recover a missing language only for an unmistakable complete HTML document.
  const ext = types[lang] ??
    ((!lang || lang === "code") &&
        /^\s*(?:<!doctype\s+html|<html\b)/i.test(code)
      ? "html"
      : "txt");
  const javaName = ext === "java"
    ? /\bpublic\s+(?:(?:final|abstract)\s+)?(?:class|record|interface|enum)\s+([A-Za-z_$][\w$]{0,79})\b/
      .exec(code)?.[1]
    : undefined;
  const filename = javaName
    ? `${javaName}.java`
    : `code-${Math.max(1, Math.floor(index) || 1)}.${ext}`;
  return {
    ext,
    filename,
    mime:
      (ext === "html"
        ? "text/html"
        : ext === "json"
        ? "application/json"
        : "text/plain") + ";charset=utf-8",
  };
}

export const CODE_DOWNLOAD_INSTRUCTIONS =
  `CODE ZUM HERUNTERLADEN: Wenn du Quellcode für Nutzer ausgibst, verwende vollständige Markdown-Codeblöcke mit der tatsächlichen Sprache direkt nach den drei Backticks, z. B. html, python, java, javascript oder css. Jede vollständige Datei bekommt einen eigenen Block; Erläuterungen stehen außerhalb. Die Oberfläche bietet Kopieren und Download mit passender Dateiendung. Keine Platzhalter oder ausgelassenen Programmteile als fertige Datei darstellen. Wenn eine einzelne HTML-Datei bzw. ein direkt im Browser laufendes Spiel gewünscht ist, liefere ein vollständiges HTML-Dokument mit eingebettetem CSS und JavaScript im html-Block. Python nicht bloß als html beschriften: Falls Python ausdrücklich erforderlich ist, erkläre nötige Laufzeit/Abhängigkeiten oder frage bei widersprüchlichen Anforderungen nach. Erkläre kurz, wie die Datei geöffnet wird; Python/Java benötigen eine passende Laufzeit. Downloads werden nicht automatisch ausgeführt. Vorhandene Tool-Aufrufe, Editoraktionen und verlangte JSON-Ausgabeformate bleiben unverändert; diese Regel gilt für ausgegebenen Quellcode, nicht für Tool-Protokolle.`;
