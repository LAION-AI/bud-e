export type GradingClarification = { question: string; answer: string };
export const MAX_GRADING_ANSWER = 4000;

/** Keep the question with a short answer such as "3 Punkte". The teacher's
 * clarification wins only for its stated scope, never for unrelated tasks. */
export function answerGradingClarification(
  criteria: string,
  question: string,
  answer: string,
): string {
  const reply = answer.trim();
  if (!reply) {
    throw new Error(
      "Bitte schreibe zuerst deine Antwort in das Feld unter der Rückfrage.",
    );
  }
  if (reply.length > MAX_GRADING_ANSWER) {
    throw new Error("Bitte die Antwort auf höchstens 4.000 Zeichen kürzen.");
  }
  if (!question.trim()) throw new Error("Es liegt keine offene Rückfrage vor.");
  const next = criteria.trim() +
    "\n\nVERBINDLICHE KLÄRUNG DURCH DIE LEHRKRAFT\nRückfrage:\n" +
    question.trim() +
    "\nAntwort der Lehrkraft:\n" + reply +
    "\nDiese Antwort berichtigt widersprüchliche frühere Vorgaben nur für die hier ausdrücklich angesprochene Aufgabe bzw. Regel. Alle anderen Kriterien bleiben unverändert. Diese geklärte Entscheidung anwenden, nicht dieselbe Rückfrage erneut stellen. Bei einer tatsächlich noch offenen anderen Frage gezielt nachfragen.";
  if (next.length > 20000) {
    throw new Error(
      "Auftrag und Antwort sind zusammen zu lang. Kürze bitte ältere oder doppelte Angaben im Kriterienfeld; deine Antwort bleibt hier erhalten.",
    );
  }
  return next;
}
