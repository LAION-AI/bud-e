/** Conservative selection; weak answers or bad scans are never proof of irrelevance. */
export const GRADING_SELECTION_INSTRUCTIONS =
  `PRÜFUNG AUF VERSEHENTLICH MITGESCHICKTE SEITEN: Erkenne eindeutig testfremde Unterrichtsblätter, Lesetexte, Werbung oder andere offensichtlich sachfremde Beilagen. Führe sie als eigene Gruppe mit ignored:true und einer konkreten, leicht verständlichen Begründung unter note. Nicht löschen: Jede Original-ID muss weiterhin genau einmal vorkommen. Eine andere Testversion, andere Sprache, ein ungewohnter Aufgabentyp, falsche oder scheinbar sinnlose Schülerantworten, ein fehlender Name oder eine schlecht lesbare/überbelichtete Seite sind ALLEIN KEIN Ausschlussgrund. Eine leere Hauptarbeit mit Name behalten. Bei unklarer Zugehörigkeit behalten und Unsicherheit notieren. Wenn der Lehrkraftauftrag ausdrücklich Arbeitsblätter zur Bewertung einschließt, sind diese keine fremden Beilagen. Nur eindeutige sachfremde Beilagen empfehlen. Die Oberfläche übernimmt diese Empfehlung im Automatikmodus; im manuellen Modus muss die Lehrkraft die Auslassung sichtbar bestätigen oder die Seite wieder aufnehmen. Bereits bestehende Gruppen oder Schüleridentitäten nicht aufgrund einer Beilage erfinden.`;

/** Bind manual approval to the exact proposed exclusions, not just a checkbox. */
export function gradingSelectionSignature(
  groups: Array<{ pages: string; ignored?: boolean; note?: string }>,
) {
  return JSON.stringify(
    groups.filter((g) => g.ignored).map((g) => [g.pages, g.note ?? ""]),
  );
}
