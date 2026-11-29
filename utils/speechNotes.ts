export const SPEECH_NOTES_KEY = "bud-e-speech-skip-braces";

export function speechNotesInstruction(lang = "de", scene = false): string {
  const format = scene
    ? " Im Hörspiel weiterhin Emotionen über das Feld emotion angeben. Falls eine zusätzliche nicht gesprochene Notiz nötig ist, nur innerhalb eines Textfeldes einklammern; JSON-Struktur und Sprecherzuordnung bleiben unverändert."
    : "";
  if (lang === "de") {
    return "Vorleseformat: Alles außerhalb von {…} wird wörtlich vorgelesen. Schreibe dort nur die fertige Antwort; bei Geschichten nur die tatsächliche Handlung, Erzählertext und Figurenrede. Setze jeden optionalen sichtbaren Regiehinweis, jede redaktionelle Nebenbemerkung und jede kurze Meta-Reflexion, die nicht zur gesprochenen Antwort gehört, vollständig in {…}, auch wenn sie einen eigenen Absatz bildet. Leite die Antwort nicht mit einem Kommentar über deine Vorgehensweise ein. Gib keine internen Denkprozesse oder Arbeitsprotokolle aus. Eine ausdrücklich erbetene fachliche Erklärung oder erzählte Gedanken einer Figur sind Teil der Antwort und bleiben außerhalb der Klammern. Code, Tool-Aufrufe und vorgeschriebene Formate nicht ändern." + format;
  }
  return "Read-aloud format: Everything outside {…} is read aloud verbatim. Keep only the answer itself, including narration, action and dialogue in stories, outside curly braces. Enclose each optional visible stage direction, editorial aside, or brief meta-comment that should stay silent entirely in {…}. Do not preface the answer with a comment about your process. Do not output internal reasoning or work logs. Requested explanations and a fictional character's narrated thoughts are part of the answer and stay outside the braces. Do not change code, tool calls or required formats." +
    (scene ? " Use this only inside scene text fields; preserve JSON structure and speaker assignments." : "");
}

const reasoningTag = /^(<\/?)(think|thinking|analysis|reasoning|thoughts)(?:\s[^>]*)?>$/i;
const reasoningNames = ["think", "thinking", "analysis", "reasoning", "thoughts"];
const openingAttributes = /^<\/?(?:think|thinking|analysis|reasoning|thoughts)\s/i;
const machineObject = /^\{\s*"(?:[^"\\]|\\.)*"\s*:/s;
const word = /[\p{L}\p{N}]/u;

/** Incremental: each delta can split inside a brace or model-thought tag. */
export function createSpeechNotesFilter(skipCurlyBraces: boolean) {
  const thoughtTags: string[] = [];
  let candidateTag = "";
  let depth = 0;
  let bufferedBlock = "";
  let objectStart: boolean | undefined;
  let quoted = false;
  let escaped = false;
  let gap = false;
  let previous = "";
  let output = "";

  function emit(text: string) {
    if (!text) return;
    if (gap && word.test(previous) && word.test(text[0])) output += " ";
    output += text;
    previous = Array.from(text).at(-1) ?? previous;
    gap = false;
  }

  function prose(ch: string) {
    if (thoughtTags.length) return;
    if (!depth) {
      if (ch === "{") {
        depth = 1;
        bufferedBlock = skipCurlyBraces ? "" : "{";
        objectStart = undefined;
      } else emit(ch);
      return;
    }
    if (!skipCurlyBraces) bufferedBlock += ch;
    if (objectStart === undefined && !/\s/.test(ch)) objectStart = ch === '"';
    if (quoted) {
      if (escaped) escaped = false;
      else if (ch === "\\") escaped = true;
      else if (ch === '"') quoted = false;
      return;
    }
    if (objectStart && ch === '"') quoted = true;
    if (ch === "{") depth++;
    if (ch === "}" && --depth === 0) {
      if (skipCurlyBraces || machineObject.test(bufferedBlock)) gap = true;
      else emit(bufferedBlock);
      bufferedBlock = "";
    }
  }

  return {
    consume(delta: string): string {
      output = "";
      for (const ch of delta) {
        if (!candidateTag && (ch !== "<" || (depth && objectStart))) {
          prose(ch);
          continue;
        }
        // A new '<' inside a non-tag should still start a fresh candidate.
        if (candidateTag && ch === "<") {
          for (const literal of candidateTag) prose(literal);
          candidateTag = "";
        }
        candidateTag += ch;
        const match = candidateTag.match(reasoningTag);
        if (match) {
          const name = match[2].toLowerCase();
          if (match[1] === "<") thoughtTags.push(name);
          else if (thoughtTags.at(-1) === name) thoughtTags.pop();
          if (!thoughtTags.length) gap = true;
          candidateTag = "";
        } else if (
          !reasoningNames.some((name) =>
            name.startsWith(candidateTag.replace(/^<\/?/, "").toLowerCase())
          ) &&
          !(candidateTag.length < 256 && !candidateTag.includes(">") &&
            openingAttributes.test(candidateTag))
        ) {
          for (const literal of candidateTag) prose(literal);
          candidateTag = "";
        }
      }
      return output;
    },
    finish(): string {
      output = "";
      // Never leak an unfinished thought tag or machine object. An unfinished
      // prose brace remains readable when the user hasn't enabled skipping.
      if (!thoughtTags.length && !skipCurlyBraces && depth &&
        !machineObject.test(bufferedBlock) && !objectStart) emit(bufferedBlock);
      if (!thoughtTags.length && !depth &&
        (candidateTag === "<" || candidateTag === "</")) emit(candidateTag);
      candidateTag = bufferedBlock = "";
      depth = 0;
      return output;
    },
  };
}

export function spokenText(text: string, skipCurlyBraces: boolean): string {
  const filter = createSpeechNotesFilter(skipCurlyBraces);
  return (filter.consume(text) + filter.finish())
    .replace(/[^\S\r\n]{2,}/g, " ").trim();
}
