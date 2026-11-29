import {
  type LearningPath,
  type Module,
  pick,
  type Subject,
} from "./learningPaths.ts";

export interface LearningSearchHit {
  subject: Subject;
  module: Module;
  path: LearningPath;
  score: number;
  excerpt: string;
}

const STOP = new Set((
  "der die das den dem des ein eine einer eines einem einen und oder aber auch im in am an auf aus bei bis zu zum zur von vom vor mit nach fuer fur ist sind war wie was warum welche welcher welches ich du wir ihr sie es sich man nicht " +
  "the a an and or of on in at to for from with is are was were how what why which i you we they it"
).split(" "));

/** Local German/English keyword search, not a generative or semantic service. */
function normalize(text: string): string {
  return text.toLowerCase().normalize("NFKD").replace(/\p{M}/gu, "")
    .replace(/ß/g, "ss").replace(/ae/g, "a").replace(/oe/g, "o").replace(
      /ue/g,
      "u",
    );
}

function stem(word: string, lang: string): string {
  const suffix = lang === "de"
    ? /(?:ern|em|en|er|es|e|n|s)$/
    : /(?:ing|ed|es|s)$/;
  const base = word.replace(suffix, "");
  return base.length >= 3 ? base : word;
}

function tokens(text: string, lang: string): string[] {
  return (normalize(text).match(/[\p{L}\p{N}]+/gu) ?? [])
    .filter((word) => !STOP.has(word)).map((word) => stem(word, lang));
}

/** Read localized teaching text, not URLs, download names or structural keys. */
function teachingText(value: unknown, lang: string): string {
  if (typeof value === "string") return value;
  if (Array.isArray(value)) {
    return value.map((item) => teachingText(item, lang)).join(" ");
  }
  if (!value || typeof value !== "object") return "";
  const object = value as Record<string, unknown>;
  if (typeof object.de === "string" && typeof object.en === "string") {
    return pick(object as unknown as { de: string; en: string }, lang);
  }
  return Object.entries(object).filter(([key]) =>
    ![
      "key",
      "kind",
      "url",
      "filename",
      "src",
      "icon",
      "id",
      "example",
      "accent",
      "tone",
    ].includes(key)
  ).map(([, item]) => teachingText(item, lang)).join(" ");
}

function frequencies(words: string[]): Map<string, number> {
  const result = new Map<string, number>();
  for (const word of words) result.set(word, (result.get(word) ?? 0) + 1);
  return result;
}

/** BM25 per field: titles > summaries > subject/module > lesson text and tasks. */
export function createLearningSearch(catalogue: Subject[], lang: string) {
  const weights = [6, 3, 1.5, 1];
  const documents = catalogue.flatMap((subject) =>
    subject.modules.flatMap((module) =>
      module.paths.map((path) => {
        const paragraphs = path.screens.flatMap((
          screen,
        ) => [
          pick(screen.title, lang),
          ...screen.blocks.filter((block) => block.kind !== "sources").map((
            block,
          ) => teachingText(block, lang)),
        ])
          .concat((path.exercises ?? []).map((exercise) =>
            teachingText(exercise, lang)
          ));
        const texts = [
          pick(path.title, lang),
          pick(path.summary, lang),
          pick(subject.title, lang) + " " + pick(module.title, lang),
          paragraphs.join(" "),
        ];
        const fields = texts.map((text) => {
          const words = tokens(text, lang);
          return { length: words.length, counts: frequencies(words) };
        });
        return {
          subject,
          module,
          path,
          fields,
          paragraphs,
          title: normalize(texts[0]),
        };
      })
    )
  );
  const averages = weights.map((_, field) =>
    documents.reduce((sum, doc) => sum + doc.fields[field].length, 0) /
      Math.max(1, documents.length) || 1
  );
  const inverted = new Map<string, Set<number>>();
  documents.forEach((doc, index) => {
    for (const field of doc.fields) {
      for (const word of field.counts.keys()) {
        if (!inverted.has(word)) inverted.set(word, new Set());
        inverted.get(word)!.add(index);
      }
    }
  });
  return {
    size: documents.length,
    search(
      query: string,
      options: { level?: string; limit?: number } = {},
    ): LearningSearchHit[] {
      // Bound computation for accidental long pastes without sending any query away.
      const terms = [...new Set(tokens(query.slice(0, 512), lang))].slice(
        0,
        16,
      );
      if (!terms.length) return [];
      const groups = terms.map((term) => {
        const words: string[] = [];
        const found = new Set<number>();
        for (const [word, ids] of inverted) {
          if (word === term || term.length >= 2 && word.startsWith(term)) {
            words.push(word);
            for (const id of ids) found.add(id);
          }
        }
        return {
          words,
          found,
          idf: Math.log(
            1 + (documents.length - found.size + .5) / (found.size + .5),
          ),
        };
      });
      const hits: LearningSearchHit[] = [];
      documents.forEach((doc, id) => {
        if (options.level && (doc.module.level ?? "sek1") !== options.level) {
          return;
        }
        let score = 0, matched = 0;
        for (const group of groups) {
          if (!group.found.has(id)) continue;
          matched++;
          doc.fields.forEach((field, i) => {
            const tf = group.words.reduce(
              (sum, word) => sum + (field.counts.get(word) ?? 0),
              0,
            );
            if (tf) {
              score += weights[i] * group.idf * tf * 2.2 /
                (tf + 1.2 * (.25 + .75 * field.length / averages[i]));
            }
          });
        }
        if (!matched) return;
        score *= .5 + .5 * matched / terms.length;
        if (doc.title.includes(normalize(query.trim()))) score += 3;
        const paragraph = doc.paragraphs.find((text) => {
          const words = tokens(text, lang);
          return terms.some((term) =>
            words.some((word) =>
              word === term || term.length >= 2 && word.startsWith(term)
            )
          );
        }) ?? pick(doc.path.summary, lang);
        const plain = paragraph.replace(/[`*_#]/g, "").replace(/\s+/g, " ")
          .trim();
        const at = terms.map((term) => normalize(plain).indexOf(term)).filter((
          index,
        ) => index >= 0);
        const offset = Math.max(0, (at.length ? Math.min(...at) : 0) - 45);
        const start = offset
          ? Math.max(0, plain.lastIndexOf(" ", offset) + 1)
          : 0;
        const segment = plain.slice(start, start + 160);
        const shortened = plain.length > start + segment.length;
        const end = shortened && segment.lastIndexOf(" ") > 100
          ? segment.slice(0, segment.lastIndexOf(" "))
          : segment;
        const excerpt = (start ? "…" : "") + end + (shortened ? "…" : "");
        hits.push({
          subject: doc.subject,
          module: doc.module,
          path: doc.path,
          score,
          excerpt,
        });
      });
      return hits.sort((a, b) =>
        b.score - a.score ||
        pick(a.path.title, lang).localeCompare(pick(b.path.title, lang))
      )
        .slice(0, options.limit ?? documents.length);
    },
  };
}
