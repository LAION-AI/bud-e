/** Output contract used for draft, review and consolidation alike. */
import { gradingJson } from "./gradingRecovery.ts";
export const GRADING_TOTAL_POLICY = `
EINDEUTIGE PUNKTESUMME: Entscheide dich anhand der sichtbaren Antwort und des Maßstabs für EINE begründete Bewertung, nicht für mehrere mögliche Punktstände. Summiere alle vergebenen Teilpunkte und die tatsächlich gewerteten Höchstpunkte exakt. Am Ende steht genau einmal „Insgesamt: x von y Punkten“. Keine Spanne, keine offenen Zusatzpunkte, kein „keine genaue Endsumme möglich“ und keine zweite, widersprechende Maximalpunktzahl.
Wenn eine Antwort trotz erneuter Sichtprüfung wirklich nicht lesbar ist, erfinde weder die Antwort noch Punkte. Nimm ausschließlich diese nicht beurteilbare (Teil-)Aufgabe aus Zähler UND Nenner heraus; alle lesbaren Teile bleiben bewertet. In der betroffenen Tabellenzeile steht „nicht gewertet“ statt „offen“, nicht 0 Punkte. Beispiel: 20 vorgesehene Punkte, zwei unlesbare Lücken mit je 1 Punkt, 12,5 erreichte Punkte in den übrigen Teilen → „Insgesamt: 12,5 von 18 Punkten“. Nicht zusätzlich „20 Punkte erreichbar“ oder „2 Punkte offen“ schreiben. Eine eindeutig leere oder fachlich falsche Antwort ist NICHT unleserlich: gemäß Maßstab bewerten und ihren Höchstwert im Nenner behalten. Keinen Nenner willkürlich wählen. Wenn gar nichts beurteilbar ist, keine Scheinbewertung 0 von 0 ausgeben, sondern einen lesbaren Scan von der Lehrkraft erfragen. Ausdrückliche abweichende Regeln der Lehrkraft haben Vorrang.
Dokumentiere ausgelassene Teilaufgaben, deren Höchstpunkte und den Grund ausschließlich in einem separaten letzten Absatz, der mit „Prüfhinweis für die Lehrkraft:“ beginnt (alle Angaben in DIESEM Absatz, keine Liste/weitere Überschrift). Die Anwendung behält diesen Absatz für die Lehrkraft und lässt ihn im Schüler-PDF/Word weg. Das Schülerblatt nennt die klare Gesamtsumme und gegebenenfalls „nicht gewertet“ an den betreffenden Stellen, keine administrativen Zweifel.
`;
export const STUDENT_FEEDBACK_INSTRUCTIONS = `
ADRESSAT UND AUSGABE: Diese Rückmeldung wird direkt an die Schülerin oder den Schüler ausgegeben, nicht an die Lehrkraft. Schreibe freundlich, klar, knapp und konsequent in der Du-Form. Keine Kommentare wie „nach Lehrkraftvorgabe“, „für die Lehrkraft“, „im Original stehen andere Punkte“, keine Download-/Prüfprotokolle oder Unterschriftsaufforderungen. Keine Pflichtfelder für Unterschriften. Unbelegte Aussagen über Fleiß, Stift oder Ursache schlechter Scans vermeiden.
Beginne mit EINER Metadatenzeile „Name: … · Klasse: … · Testdatum: … · Version: …“, nur soweit aus dem Original belegt. Keine zusätzliche allgemeine Klassenüberschrift oder doppelten Feedbacktitel.
Danach je Aufgabe/Teilaufgabe: kurze Überschrift, erreichte/erreichbare Rohpunkte, freundlich konkret „Das passt“ und „So kannst du es verbessern“, soweit dafür sichtbare Antwortbelege vorliegen. Bei richtigen Antworten reicht ein kurzer positiver Hinweis; keine Fehler erfinden. Bei Fehlern zeige die fachlich richtige Verbesserung. Im Lückentext kompakte Tabelle „Lücke | Dein Eintrag | Rückmeldung | Punkte“, mit 1/1, 0/1 oder „nicht gewertet“ gemäß tatsächlichem Maßstab und der Regel EINDEUTIGE PUNKTESUMME. Andere Aufgaben je nach Inhalt als kurze Absätze oder kompakte Tabelle. Aufgaben nicht vermischen und jede Aufgabe genau einmal behandeln.
Bewerte die tatsächlich gestellte Aufgabe und den Lehrkraftauftrag, nicht zusätzliche Anforderungen aus deiner Musterlösung. Eine Höchstpunktzahl von 3 bedeutet nicht automatisch, dass drei getrennte Fachdetails genannt werden müssen. Eine sinngemäß vollständige Antwort darf nicht nur deshalb Punkte verlieren, weil sie andere Wörter, ein treffendes Beispiel oder eine kürzere Erklärung verwendet. Zusätzliche Vertiefung als Lerntipp anbieten, nicht nachträglich zur Pflicht machen. Ein ausdrücklich strengerer Erwartungshorizont der Lehrkraft bleibt maßgeblich.
Jede bepunktete Aufgabe bekommt eine eindeutig erkennbare Teilpunktzahl. Die Kurzschreibweise x/y in Tabellen bedeutet erreichte/mögliche Punkte. Fehlen Rohpunktregeln, zuerst Rückfrage stellen, niemals neue Punkteverteilungen oder Notenmaßstäbe selbst ausdenken. Bei ausdrücklich gewählter Rückmeldung ohne Punkte nur fachliches Feedback, keine Zahlen erfinden. Keine Note ohne ausdrücklich vorgegebenen Notenschlüssel.
${GRADING_TOTAL_POLICY}
Schließe den Schülerteil mit höchstens zwei konkreten nächsten Lernschritten, direkt an „du“ gerichtet. Ziel ist ein gut lesbares Blatt pro Person, etwa 250–350 Wörter einschließlich Tabellen. Formeln als Unicode/Klartext, keine LaTeX-Befehle. Technische und administrative Hinweise gehören in den separaten Lehrkraftabsatz.
`;

export const GRADING_CLARIFICATION_POLICY = `
BEWERTUNGSMASSSTAB: Eine selbst hergeleitete Musterlösung ist ein fachlicher Vergleich, keine Erlaubnis, die Aufgabe zu verschärfen. Verlange keine nicht gefragten Zusatzdetails oder bestimmten Formulierungen. Eine Höchstpunktzahl allein legt nicht die Zahl notwendiger Fachdetails fest. Sinngemäß richtige Erklärungen und passende Beispiele gemäß Lehrkraftauftrag anerkennen; bloße Vertiefungen nicht als fehlende Pflichtteile behandeln. Ausdrücklich vorgegebene Bewertungskriterien haben Vorrang.
SEITENUMFANG: Eine gedruckte Fußzeile wie „Version A · Seite 1/5“ oder „Version E · Seite 5/5“ kann die Position im Satz verschiedener Testversionen meinen, nicht fünf Seiten pro Schülerarbeit. Allein diese Angabe belegt KEINE fehlenden Seiten. Prüfe die tatsächlich vorliegenden Aufgaben, Fortsetzungshinweise und die Zuordnung. Erstelle Lösungsschlüssel und Rückmeldung für die wirklich vorliegenden Aufgaben der passenden Version; erfinde weder zusätzliche Aufgaben noch fehlende Lücken. Bei einem in sich abgeschlossenen Test keine Nachforderung weiterer Seiten nur wegen der Fußzeile. Wenn dagegen ein Aufgabentext oder eine Antwort sichtbar abbricht oder eine notwendige Fortsetzung konkret fehlt, weiterhin gezielt nachfragen und die fehlende Information benennen.
PUNKTESCHREIBWEISE: Im Bewertungsraster bedeutet „erreichte Punkte / mögliche Punkte“ eine Punktzahl, keinen ausgerechneten Bruch. Wenn die Lehrkraft für eine Aufgabe 2 Höchstpunkte und 1 Teilpunkt festlegt, bedeutet „1/2“ in diesem Raster „1 von 2 Punkten“, NICHT 0,5 Punkte. Entsprechend bedeutet „2/2“ dort 2 von 2 Punkten. Verursache deshalb keine Rückfrage wegen eines nur scheinbaren Widerspruchs. Echte halbe Punkte („0,5 Punkte“, „ein halber Punkt“ oder ausdrücklich als Bruch angegebene Punktwerte) bleiben halbe Punkte. Tatsächlich widersprüchliche Regeln weiterhin gezielt erfragen. Formuliere Punktstände im Feedback möglichst als „1 von 2 Punkten“, damit sie eindeutig sind.
RÜCKFRAGEN: Wenn notwendige Bewertungs-/Teilpunktregeln fehlen oder widersprüchlich sind, NICHT raten und NICHT eine fertige Schülerbewertung vortäuschen. Antworte dann stattdessen ausschließlich mit einem JSON-Objekt {"type":"grading_clarification","questions":["Konkrete kurze Rückfrage an die Lehrkraft?"]}. Höchstens vier Fragen, nur die wirklich fehlenden Angaben. Die Anwendung fragt damit die Lehrkraft und setzt danach fort. Wenn der Maßstab vollständig ist, normal das angeforderte Ausgabeformat verwenden.
`;
export function gradingClarificationQuestions(reply: string): string[] | null {
  const text = reply.trim().replace(/^```(?:json)?\s*/i, "").replace(
    /\s*```$/,
    "",
  );
  if (!/"type"\s*:\s*"grading_clarification"/.test(text)) return null;
  try {
    const value = gradingJson(text);
    if (value?.type !== "grading_clarification") return null;
    if (
      !Array.isArray(value.questions) || value.questions.length < 1 ||
      value.questions.length > 4 || value.questions.some((q: unknown) =>
        typeof q !== "string" || !q.trim() || q.length > 1000
      )
    ) {
      return [
        "Bitte ergänze den Bewertungsmaßstab: Welche Punkte und Teilpunktregeln gelten für die Aufgaben?",
      ];
    }
    return value.questions.map((q: string) =>
      q.trim()
    );
  } catch {
    return null;
  }
}
