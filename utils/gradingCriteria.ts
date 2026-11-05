/** Conservative preflight, not a semantic rubric validator. Never invent points. */
export function gradingCriteriaQuestions(criteria: string): string[] {
  const text = criteria.trim();
  if (!text) {
    return [
      "Welche Lösungen oder fachlichen Kriterien gelten? Füge deinen Erwartungshorizont ein oder erlaube ausdrücklich, die Lösungen aus den Aufgaben abzuleiten.",
      "Wie viele Punkte gibt es je (Teil-)Aufgabe und wofür Teilpunkte? Alternativ: ausdrücklich ohne Punkte bewerten.",
    ];
  }
  const noPoints =
    /(?:ohne|keine|keinerlei)\s+(?:\w+\s+){0,2}(?:punkte|punktvergabe|bepunktung)|(?:no|without)\s+(?:points|scores)/i
      .test(text);
  const numericPoints =
    /\d\s*(?:[.,]\d+\s*)?(?:punkte?|P\.?\b|BE\b|points?\b)|(?:punkte?|bepunktung|points?)\s*(?:je\s+\w+\s*)?[:=]?\s*\d|(?:je|jeweils|pro)\s*\d+[^.\n]{0,40}punkt/i
      .test(text);
  // This only recognizes a reference, not the correctness of its rubric.
  // Teachers commonly say "auf dem Test" or "aufgedruckte Punktzahlen".
  const pointTerm =
    "(?:punkte?(?:zahl(?:en)?|schlüssel)?|höchstpunkte|rohpunkt(?:e|zahl)|bepunktung|bewertungsraster)";
  const sourceTerm =
    "(?:original|aufgabenblatt|arbeitsblatt|aufgabentext|vorlage|erwartungshorizont|rubrik|klassenarbeit|klausur|test|blatt|scan|pdf|aufgedruckt|gedruckt|angegeben|vorgegeben)";
  const referencedPoints = new RegExp(
    `${pointTerm}[^.\\n]{0,120}${sourceTerm}|${sourceTerm}[^.\\n]{0,120}${pointTerm}`,
    "i",
  ).test(text);
  const writtenPoints =
    /(?:ein(?:en)?|zwei|drei|vier|fünf|sechs|sieben|acht|neun|zehn|halb(?:en)?)\s+(?:punkte?|BE\b)|(?:one|two|three|four|five|half)\s+points?/i
      .test(text);
  return noPoints || numericPoints || referencedPoints || writtenPoints ? [] : [
    "Welche Höchstpunkte gelten je (Teil-)Aufgabe, und wann gibt es Teilpunkte? Trage die Punktregeln ein, verweise ausdrücklich auf die Punkte im Original oder wähle eine Rückmeldung ohne Punkte. Einen Notenschlüssel brauchen wir nur, wenn du zusätzlich eine Note möchtest.",
  ];
}

export const DERIVE_SOLUTIONS_POLICY =
  "Die fachlich richtigen Lösungen dürfen aus dem gedruckten Aufgabentext abgeleitet werden. Schülerantworten sind keine Musterlösung. Punkte und Teilpunkte ausschließlich nach meinen ausdrücklichen Vorgaben; fehlende oder widersprüchliche Regeln zuerst gezielt erfragen, nicht selbst festlegen.";

export const PRINTED_POINTS_POLICY =
  "Verwende die aufgedruckten Punkte je (Teil-)Aufgabe im Original. Leite die fachlich richtigen Lösungen aus den Aufgaben ab. Wenn Punkte oder nötige Bewertungsregeln fehlen oder widersprüchlich sind, frage vor der Bewertung nach; nicht selbst erfinden. Ohne Notenschlüssel keine Note.";
