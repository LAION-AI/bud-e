# Eigene Lernpfade schreiben

Ein Lernpfad ist eine Datei. Du legst sie in einen Ordner, lädst die Seite neu,
und sie ist da — ohne dass jemand am Quelltext von Bud-E etwas ändern muss.

Das funktioniert für jedes Fach. Informatik ist nur dasjenige, das mitgeliefert
wird; Physik, Biologie, Geschichte oder Musik entstehen genauso.

---

## Drei Ebenen

Die Inhalte sind dreistufig geordnet, und die Ordner bilden das eins zu eins ab:

```
Fach          Informatik            ein Ordner
  Modul       Rechnernetze          ein Unterordner
    Lernpfad  Wie Daten reisen      eine .json-Datei darin
```

Die mittlere Ebene ist der Grund für diese Struktur: Ein Fach wie Informatik
hat kein loses Bündel von Themen, sondern ein Curriculum. Hamburgs Pflichtfach
besteht aus fünf vorgeschriebenen Modulen — und die alle in eine einzige
Kachelreihe zu kippen, würde genau die Gliederung verstecken, an der eine
Lehrkraft ihren Unterricht plant.

## Der schnellste Weg zum ersten Pfad

```
learning-paths/
  physik/
    _subject.json                 ← beschreibt das Fach (die Kachel)
    elektrizitaetslehre/
      _module.json                ← beschreibt das Modul
      01-stromkreis.json          ← ein Lernpfad
      02-ohmsches-gesetz.json     ← noch einer
    akustik/
      _module.json
      schall.json
```

Ein Ordner ist ein Fach. Ein Unterordner ist ein Modul. Jede `.json`-Datei
darin ist ein Lernpfad. Dateien, deren Name mit `_` beginnt, sind Beschreibungen
und keine Pfade.

Im Repository liegen unter `learning-paths/physik/` vollständige Beispiele
mit mehreren Modulen und unterschiedlichen Themen. Das ist der empfohlene
Anfang: einen passenden Pfad kopieren und umschreiben.

**Reihenfolge:** Innerhalb eines Moduls werden die Dateien alphabetisch
sortiert. Wer eine bestimmte Abfolge will, stellt Zahlen voran — `01-`, `02-`,
wie im Beispiel.

**Pfade ohne Modul:** Liegt eine `.json` direkt im Fach-Ordner, wird sie nicht
verworfen, sondern in ein Modul gesteckt, das wie das Fach heißt. Du bekommst
eine Warnung dazu. Sauberer ist ein Unterordner.

### Wo der Ordner liegt

Neben `main.ts`, im Wurzelverzeichnis der Anwendung. Ein anderer Ort geht über
die Umgebungsvariable `LEARNING_PATHS_DIR`:

```bash
LEARNING_PATHS_DIR=/srv/lernpfade deno task preview
```

### Wann Änderungen sichtbar werden

Der Server sieht höchstens alle 30 Sekunden im Ordner nach. Beim Schreiben
willst du nicht warten — dann hilft:

```
http://localhost:8000/api/learning-paths?reload=1
```

Das liest sofort neu ein und zeigt dir gleichzeitig alle Fehler und Warnungen
als JSON. Danach die Seite neu laden.

### Wenn ein Pfad nicht auftaucht

Er hat die Prüfung nicht bestanden. Wo es klemmt, steht

* in der Antwort von `/api/learning-paths?reload=1`,
* in der Konsole des Browsers (Taste F12), und
* im Log des Servers.

Die Meldungen nennen Datei, Stelle und Grund, zum Beispiel:

```
physik/optik.json - screens[2].blocks[0].rows[1]: the table has 3 headings but this row has 2 cells
```

Ein fehlerhafter Pfad wird übersprungen. Alle anderen laufen weiter — du kannst
also nichts kaputt machen.

---

## Aufbau einer Fach-Datei

`_subject.json` beschreibt die Kachel auf der Startseite. Sie ist optional;
ohne sie heißt das Fach wie der Ordner.

```json
{
  "key": "physik",
  "title": { "de": "Physik", "en": "Physics" },
  "description": {
    "de": "Wie die Welt funktioniert, wenn man genau hinsieht.",
    "en": "How the world works when you look closely."
  },
  "icon": "🔭",
  "accent": "violet"
}
```

| Feld | Pflicht | Bedeutung |
|---|---|---|
| `key` | nein | Kennung. Ohne Angabe der Ordnername. Gleicher `key` wie ein bestehendes Fach → die Module werden dort einsortiert. |
| `title` | **ja** | Name auf der Kachel |
| `description` | nein | Ein bis zwei Sätze unter dem Namen |
| `icon` | nein | Ein Emoji. Vorgabe: 📚 |
| `accent` | nein | Farbe, siehe unten |

---

## Aufbau einer Modul-Datei

`_module.json` beschreibt die Kachel innerhalb eines Fachs. Ebenfalls optional.

```json
{
  "key": "elektrizitaetslehre",
  "title": { "de": "Elektrizitätslehre", "en": "Electricity" },
  "description": {
    "de": "Vom Stromkreis bis zur Stromrechnung.",
    "en": "From the circuit to the electricity bill."
  },
  "icon": "⚡",
  "accent": "amber",
  "badge": "Jg. 8-10"
}
```

| Feld | Pflicht | Bedeutung |
|---|---|---|
| `key` | nein | Kennung. Ohne Angabe der Ordnername. Gleicher `key` wie ein bestehendes Modul → die Pfade werden dort einsortiert. |
| `title` | **ja** | Name auf der Kachel |
| `description` | nein | Ein bis zwei Sätze |
| `icon` | nein | Emoji. Vorgabe: 📗 |
| `accent` | nein | Farbe. Ohne Angabe **erbt das Modul die Farbe des Fachs** |
| `badge` | nein | Kurzes Kennzeichen auf der Kachel: `"M1"`, `"Jg. 8-10"`, `"Grundkurs"`. Höchstens 12 Zeichen |
| `level` | nein | Stufe: `"klasse56"` = Klasse 5–6, `"sek1"` = Sekundarstufe 1, `"sek2"` = Sekundarstufe 2. Ohne Angabe gilt `"sek1"`. Die Fachübersicht filtert über diese Reiter; die Modulansicht bietet zusätzlich die im Fach vorhandenen Stufen an. Geteilte Links öffnen unabhängig vom Filter immer den gewählten Pfad. |

Für Natur und Technik in Klasse 5–6 gelten bewusst kürzere Texte: drei
Leseseiten mit etwa 80–110 Wörtern pro Sprache, anschließend eine Aufgabenseite
mit Lückentext, kurzer Erklärfrage und eigener Alltagsidee. Jede Leseseite
beginnt bei einer vertrauten Situation und endet mit einem klaren Auftrag.
Die längeren Textkonventionen für ältere Klassen sind hier kein Wortminimum.
Curriculumabgleich und Sicherheitsgrenzen: `docs/nwt-5-6-curriculum.json`.

Das `badge` ist der praktischste Teil: Damit sieht man auf der Kachel, welchen
Teil des Lehrplans ein Modul abdeckt, ohne es öffnen zu müssen.

---

## Aufbau einer Lernpfad-Datei

```json
{
  "key": "schall-und-hoeren",
  "title": { "de": "Warum Blitz und Donner nicht zusammen ankommen", "en": "..." },
  "summary": { "de": "Ein Satz, der neugierig macht.", "en": "..." },
  "icon": "⚡",
  "accent": "violet",
  "minutes": 12,
  "screens": [ … ],
  "exercises": [ … ]
}
```

| Feld | Pflicht | Bedeutung |
|---|---|---|
| `key` | **ja** | Kleinbuchstaben, Ziffern, Bindestriche. Gleicher `key` wie ein Pfad im selben Modul → **ersetzt** ihn. So korrigierst du einen vorhandenen Pfad, ohne den Quelltext anzufassen. |
| `title` | **ja** | Überschrift |
| `summary` | **ja** | Ein Satz auf der Übersicht |
| `icon` | nein | Emoji. Vorgabe: 📘 |
| `accent` | nein | Farbe, siehe unten |
| `minutes` | nein | Geschätzte Lesezeit. Vorgabe: 10 |
| `screens` | **ja** | Die Bildschirme, mindestens einer |
| `exercises` | nein | Die drei Abschlussaufgaben |

### Farben

`indigo`, `emerald`, `amber`, `rose`, `sky`, `violet`, `teal`

### Zweisprachigkeit

Jeder Text ist ein Objekt mit `de` und `en`:

```json
"title": { "de": "Schall", "en": "Sound" }
```

Eine einzelne Zeichenkette wird ebenfalls angenommen und für beide Sprachen
verwendet — praktisch beim Schreiben, du bekommst aber eine Warnung, damit es
nicht unbemerkt so bleibt:

```json
"title": "Schall"
```

---

## Links zu Lernpfaden teilen

Das Link-Symbol im Lernpfad kopiert eine Adresse, die den aktuellen Raum
beibehält. Aus `/schuhmann` wird beispielsweise
`/schuhmann?lernpfad=informatik/m2-rechnernetze/woher-kommen-webseiten`;
auf der öffentlichen Startseite beginnt der Link weiterhin mit `/?lernpfad=`.
Er öffnet immer Seite 1 des gerade angezeigten Pfads. Andere URL-Parameter
und Sprungmarken werden nicht mitgeteilt. Auch bei blockierter Zwischenablage
zeigt das Feld zum manuellen Kopieren dieselbe raumbezogene Adresse.
Die Zustimmung zu den Nutzungsbedingungen erhält Raum und Lernpfad;
bestehende Raumfreigaben und Zugriffsbeschränkungen bleiben unverändert.

## Optional: ein Lernpodcast

Der deutsche Ausbau ist in `docs/podcast-rollout-de.json` erfasst. Neue
Aufnahmen verwenden seit 10.11.2026 Best-of-8; die sechs Pfade der
informatischen Grundbildung kommen zuerst. Ein vorgemerkter Pfad ist noch
keine fertige Aufnahme. Die Metadaten werden erst nach gesonderter Prüfung
aktiviert. Der Reader zeigt Audio und Download nur zur passenden Seitensprache.

Ein fertig produzierter Podcast kann als Feld `podcast` am Lernpfad ergänzt
werden. Beispiel und Veröffentlichungsregeln: `docs/learning-podcasts.json`.
Pflichtfelder sind `src` (etwa `/learning-audio/atommodell-de.mp3`), `language`
(`de` oder `en`) und ein sicherer `.mp3`-Dateiname unter `filename`. Optional
sind `transcript` als `/learning-audio/name.txt` und die tatsächlich gemessene
`durationSeconds`. Es werden keine fremden URLs oder Job-Tokens angenommen.

Die Dateien liegen im öffentlichen, getrennten Ordner `LEARNING_AUDIO_DIR`
(Standard `/var/lib/bude-learning-audio`). Erst fertiges Audio prüfen und
bereitstellen, dann Metadaten setzen. Im Reader erscheinen Kopfhörer-Download
und ein Player unter den Seiten. Er bleibt beim Blättern erhalten und stoppt
beim Schließen. Kein Autoplay, kein automatischer KI-Aufruf. Sprachlabel und
Hörskript vermeiden, dass etwa ein deutscher Podcast als englisch erscheint.

## Bildschirme

Ein Bildschirm ist eine Seite, durch die geblättert wird. Vier bis fünf sind
ein guter Umfang.

```json
{
  "key": "die-luecke",
  "title": { "de": "Die Lücke zwischen Sehen und Hören", "en": "…" },
  "blocks": [ … ]
}
```

`key` ist optional (sonst `screen-1`, `screen-2`, …). `title` und mindestens
ein Block sind Pflicht.

---

## Die Bausteine

Jeder Block hat ein `kind`. Das sind alle:

### `lead` — der Einstiegsabsatz

Etwas größer gesetzt. Gehört an den Anfang eines Bildschirms.

```json
{ "kind": "lead", "text": { "de": "…", "en": "…" } }
```

### `paragraph` — normaler Fließtext

```json
{ "kind": "paragraph", "text": { "de": "…", "en": "…" } }
```

Einzelne Befehle und Dateinamen lassen sich in `lead`, `paragraph`,
`steps` und `callout` mit Backticks hervorheben, etwa
`"Gib \`ipconfig\` ein."`. Der Text wird als Code dargestellt und nicht ausgeführt.

### `code` — Befehle und Beispielausgaben

Eine abgesetzte, gut lesbare Codebox. `caption` ist optional; `text`
enthält den Befehl oder die Ausgabe als Text, bei Bedarf mit Zeilenumbrüchen.

```json
{
  "kind": "code",
  "caption": { "de": "Eingabe in CMD", "en": "Enter in Command Prompt" },
  "text": { "de": "ipconfig", "en": "ipconfig" }
}
```

### `diagram` — geprüftes Schaubild

Lokale, zweisprachige SVG-Schaubilder erscheinen direkt im Lernpfad und im
druckbaren Arbeitsblatt. Sie laden keine externen Bilder oder Tracker.
Kein freier HTML-/SVG-Code in der JSON-Datei; nur geprüfte Kennungen aus
`LEARNING_DIAGRAM_IDS` in `utils/learningDiagrams.ts` sind erlaubt.

```json
{
  "kind": "diagram",
  "id": "ammeter-voltmeter",
  "caption": {
    "de": "A liegt im Stromweg, V parallel zur Lampe. Nur ein Kleinspannungsmodell.",
    "en": "A is in the current path, V is across the lamp. A low-voltage model only."
  }
}
```

Kennungen: `atom`, `circuit`, `short-circuit`, `ammeter-voltmeter`,
`series-parallel`, `two-way-switch`, `induction`, `shadow`, `reflection`,
`refraction`, `motion-graphs`, `energy-chain`, `huygens`, `light-clock`. Eine verständliche Bildunterschrift
in beiden Sprachen ist Pflicht. Physik-Sek-I-Pfade verwenden vier bis fünf
kompakte Leseseiten mit Alltagsfrage und Denkauftrag, meist etwa 110–180 Wörter
pro Sprache und Seite. Das historische 200-Wörter-Minimum gilt hier nicht.

Auch Physik-Oberstufenpfade bleiben kompakte Überblickswege: vier bis fünf
Leseseiten mit meist 140–200 Wörtern je Sprache. Fachlich nötige Beziehungen
dürfen vorkommen; Rechenserien gehören in zusätzliche Übungen. Keine Seite
wird für ein Wortminimum aufgefüllt. Neue Fachbegriffe werden beim ersten
Auftauchen am Beispiel erklärt. Themenbereiche bieten möglichst drei bis fünf
inhaltlich unterscheidbare Pfade, statt denselben Text mehrfach zu zeigen.
Breitere Vertiefungsbereiche können mehr Pfade enthalten, insbesondere die
zusätzlichen Themen der Oberstufe zu Raumzeit und Relativität. Auch interessante
Anwendungen bleiben fachlich sauber: bestätigte Messungen, Modelle und bisher
nicht nachgewiesene Möglichkeiten (z. B. Wurmlöcher) werden unterschieden.
Abgleich mit Mittel- und Studienstufenplänen sowie ergänzende Themen:
`docs/physics-expansion-20261108.json`.

### `heading` — Zwischenüberschrift

```json
{ "kind": "heading", "text": { "de": "Und in Wasser?", "en": "And in water?" } }
```

### `list` — Aufzählung

`"ordered": true` macht daraus eine nummerierte Liste.

```json
{
  "kind": "list",
  "items": [
    { "de": "Erster Punkt", "en": "First point" },
    { "de": "Zweiter Punkt", "en": "Second point" }
  ]
}
```

### `steps` — nummerierte Schritte mit Überschrift

Für Abläufe: „erst dies, dann das".

Ein Befehl, ein Beispielergebnis oder ein Link gehört möglichst **in genau
den Schritt**, in dem er gebraucht wird. Dafür können Schritte zusätzlich
`code`, `link` oder `download` enthalten. `code` hat `text` und optional
`caption`, jeweils zweisprachig. `link` enthält ein zweisprachiges `label`
und eine vollständige Webadresse. `download` enthält ein zweisprachiges
`label`, eine interne `/api/`-Adresse und den Dateinamen; der Endpunkt muss
die Datei mit `Content-Disposition: attachment` wirklich herunterladen lassen.

```json
{
  "kind": "steps",
  "items": [
    {
      "title": { "de": "Der Blitz", "en": "The flash" },
      "text": { "de": "Gib diesen Befehl ein.", "en": "Enter this command." },
      "code": {
        "caption": { "de": "Jetzt eingeben", "en": "Enter now" },
        "text": { "de": "ipconfig", "en": "ipconfig" }
      }
    }
  ]
}
```

### `callout` — hervorgehobener Kasten

```json
{
  "kind": "callout",
  "tone": "tip",
  "icon": "🧮",
  "title": { "de": "Die Faustregel", "en": "The rule of thumb" },
  "text": { "de": "Sekunden zählen, durch drei teilen.", "en": "…" }
}
```

`tone` bestimmt die Farbe: `tip`, `note`, `try`, `fact`, `warn`.
`title` und `icon` sind optional.

### `table` — Tabelle

**Jede Zeile muss genau so viele Zellen haben wie es Überschriften gibt.**
Das ist der häufigste Fehler; die Prüfung sagt dir Zeile und Anzahl.
Für Merktabellen eignen sich kurze Erklärungen und ein greifbares Beispiel pro
Zeile. Wenn eine Gesamtübersicht angekündigt wird, müssen alle im Pfad genannten
Formen darin vorkommen. Unterformen kennzeichnen, statt sie als unabhängige
Grundformen zu zählen. Lange Tabellenzellen dürfen auch auf dem Handy umbrechen.

```json
{
  "kind": "table",
  "highlightFirst": true,
  "caption": { "de": "Schall in verschiedenen Stoffen.", "en": "…" },
  "head": [
    { "de": "Stoff", "en": "Material" },
    { "de": "Geschwindigkeit", "en": "Speed" }
  ],
  "rows": [
    [{ "de": "Luft", "en": "air" }, { "de": "343 m/s", "en": "343 m/s" }],
    [{ "de": "Wasser", "en": "water" }, { "de": "1480 m/s", "en": "1480 m/s" }]
  ]
}
```

### `stats` — große Zahlen nebeneinander

```json
{
  "kind": "stats",
  "entries": [
    {
      "value": "343 m/s",
      "label": { "de": "in Luft", "en": "in air" },
      "hint": { "de": "bei 20 °C", "en": "at 20 °C" }
    }
  ]
}
```

### `timeline` — Zeitstrahl

```json
{
  "kind": "timeline",
  "entries": [
    {
      "year": "1687",
      "title": { "de": "Newton rechnet nach", "en": "Newton does the sums" },
      "text": { "de": "…", "en": "…" }
    }
  ]
}
```

### `quote` — Zitat

```json
{
  "kind": "quote",
  "text": { "de": "…", "en": "…" },
  "source": { "de": "Galileo Galilei, 1638", "en": "Galileo Galilei, 1638" }
}
```

### `caption` — kleine Bildunterschrift

```json
{ "kind": "caption", "text": { "de": "Vereinfachte Darstellung.", "en": "…" } }
```

### `notebook` — Sprung ins Programmier-Notizbuch

Ein Knopf, der das mitgelieferte Notizbuch an genau der Stelle öffnet, um die
es im Text gerade geht. Lesen und Tippen sind zwei verschiedene Dinge, und
zwischen beidem geben die meisten Menschen auf — dieser Block schließt die
Lücke.

```json
{
  "kind": "notebook",
  "example": "hello",
  "cell": 2,
  "title": { "de": "Probier den Unterschied selbst", "en": "Try the difference" },
  "text": {
    "de": "Beide Zeilen stehen im Notizbuch untereinander - lass sie laufen.",
    "en": "Both lines sit one below the other in the notebook - run them."
  }
}
```

| Feld | | |
|---|---|---|
| `example` | Pflicht | Schlüssel eines Beispiel-Notizbuchs: `hello`, `chat`, `loops`, `guessing`, `packages`, `adventure`, `bubblesort`, `hangman`, `vibe-lab` |
| `cell` | optional | Zu welcher **Codezelle** gesprungen wird, ab 1 gezählt. Markdown-Zellen zählen nicht mit. |
| `title` | optional | Überschrift des Kastens; ohne sie steht dort „Probier es im Notizbuch“. |
| `text` | Pflicht | Was dort zu tun ist. |

Beim Prüfen wird nachgesehen, ob es das Beispiel gibt — ein Tippfehler im
Schlüssel ist ein Fehler und keine stumme Schaltfläche ins Leere. Die
Zellennummern stehen in `utils/notebookExamples.ts`; wer dort Zellen
einfügt, sollte die Verweise durchsehen.

Die Ergänzungsreihe `informatik/m3-vibe-coding` hat drei Kernpfade zum
Python-Browserspiel, klaren KI-Aufträgen und Codeverständnis. Danach kommen
Jupyter-Notebooks und `.py`/Terminal als zwei Zusatzpfade. Je fünf bis sechs
Inhaltsseiten plus Abschlussaufgaben, ohne künstliches Wortminimum. Kommentare
und neue Begriffe werden am konkreten Beispiel erklärt. Python in HTML braucht
eine zusätzliche Laufzeit; die kommentierte Einzeldatei unter
`/api/download-vibe` verwendet festgelegtes PyScript und braucht Internet zum
Laden. `vibe-lab` ist ein Drei-Codezellen-Experiment ohne zusätzliche Pakete.
Reihenfolge, Lernprodukte, Sicherheitsgrenzen und Quellen stehen in
`docs/vibe-coding-plan-20261109.json`.

Auf dem gedruckten Arbeitsblatt wird daraus ein Hinweis in eckigen Klammern,
denn Papier kann man nicht anklicken.

### `sources` — Quellenangaben

Gehört ans Ende des letzten Bildschirms. Adressen müssen mit `http://` oder
`https://` beginnen.

```json
{
  "kind": "sources",
  "items": [
    {
      "label": { "de": "NIST: Schallgeschwindigkeit", "en": "NIST: speed of sound" },
      "url": "https://www.nist.gov/pml"
    }
  ]
}
```

---

## Die drei Aufgaben

Jeder mitgelieferte Pfad endet mit genau drei Aufgaben in steigender
Schwierigkeit. Halte dich daran — die Reihenfolge ist Absicht.

**Lösungen werden nirgends gespeichert.** Im Pfad nachzuschlagen ist der Sinn
der Sache; ein Lösungsteil lädt nur dazu ein, gleich dorthin zu springen.

### 1. `cloze` — Lückentext

Fasst den ganzen Pfad in acht bis elf Sätzen zusammen. Die Lücken sind
**drei Unterstriche** `___`, und es sind die Substantive, die fehlen.

```json
{
  "kind": "cloze",
  "title": { "de": "1. Lückentext", "en": "1. Fill in the blanks" },
  "intro": { "de": "Setze die fehlenden Wörter ein.", "en": "…" },
  "text": {
    "de": "Schall breitet sich in Luft mit etwa ___ Metern pro Sekunde aus.",
    "en": "Sound travels through air at about ___ metres per second."
  }
}
```

Beide Sprachen sollten gleich viele Lücken haben, sonst unterscheiden sich die
gedruckten Arbeitsblätter. Fang nicht mit einer Lücke an — ohne Kontext davor
lässt sie sich nicht füllen.

### 2. `compare` — vergleichen und begründen

Anforderungsbereich II: zwei Dinge zueinander in Beziehung setzen, was sich
durch bloßes Nachschlagen nicht beantworten lässt. `hint` ist erlaubt — ein
Denkanstoß, nie die Antwort.

```json
{
  "kind": "compare",
  "title": { "de": "2. Vergleiche", "en": "2. Compare" },
  "intro": { "de": "Setze zwei Beobachtungen zueinander in Beziehung.", "en": "…" },
  "text": { "de": "In Stahl ist Schall siebzehnmal schneller als in Luft. Erkläre, …", "en": "…" },
  "hint": { "de": "Denk daran, wie dicht die Teilchen beieinander liegen.", "en": "…" }
}
```

Praktisch: Hier passt auch eine Aufgabe mit einem Handlungsteil — etwa „lege
dir ein Postfach an und beschreibe dann, was dabei passiert ist".

### 3. `reflect` — offene Frage

Keine richtige Antwort. Verbindet das Thema mit der Lebenswelt.

```json
{
  "kind": "reflect",
  "title": { "de": "3. Zum Nachdenken", "en": "3. Something to think about" },
  "intro": { "de": "Auf diese Frage gibt es keine richtige Antwort.", "en": "…" },
  "text": { "de": "Fledermäuse benutzen Schall, um zu sehen. Überlege, …", "en": "…" }
}
```

---

## Was einen guten Pfad ausmacht

Das ist kein Formfehler, wenn du davon abweichst — aber die mitgelieferten
Pfade halten sich daran, und sie lesen sich deshalb wie aus einem Guss.

* **Fang bei etwas an, das die Schülerin kennt.** Nicht „Schall ist eine
  longitudinale Welle", sondern „du zählst nach dem Blitz".
* **Mach Ideen überprüfbar.** Nutze ein anschauliches Modell, eine Beobachtung
  oder einen begründeten Vergleich. Physik-Überblickspfade vermitteln vor allem
  Zusammenhänge: keine Rechenserien oder durchgerechneten Aufgaben; das Üben
  mathematischer Verfahren findet daneben statt.
* **Sag auch, wo die Regel nicht gilt.** Die Faustregel „durch drei" ist gut
  genug — dass sie eine Näherung ist, gehört dazu.
* **Duze und rede direkt.** Die Pfade sind für 12- bis 18-Jährige geschrieben.
* **Belege, was belegbar ist.** Ein `sources`-Block am Ende kostet fünf
  Minuten und macht den Unterschied zwischen Unterricht und Behauptung.
* **Vier bis fünf Bildschirme.** Länger wird selten zu Ende gelesen.

---

## Was automatisch mitkommt

Sobald der Pfad geladen ist, funktioniert alles Weitere ohne dein Zutun:

* die Kachel des Fachs und die Kachel des Moduls,
* das Blättern samt Fortschrittsbalken,
* das Merken der zuletzt gelesenen Seite,
* der Wechsel zwischen Deutsch und Englisch,
* die Aufgaben auf einem eigenen Abschlussbildschirm,
* und das **druckbare Arbeitsblatt** über das PDF-Symbol — mit Linien zum
  Schreiben und Lücken in der richtigen Breite.

---

## Prüfliste vor dem Hochladen

1. Ist die Datei gültiges JSON? (Ein fehlendes Komma ist der häufigste Fehler.
   Jeder Editor zeigt es an.)
2. Hat jede Tabellenzeile so viele Zellen wie die Überschrift?
3. Hat der Lückentext in beiden Sprachen gleich viele `___`?
4. Beginnen alle Quellen-Adressen mit `https://`?
5. Ist `key` klein geschrieben und ohne Leerzeichen?
6. Liegt die Datei in einem **Modul-Unterordner**, nicht direkt im Fach?
7. `/api/learning-paths?reload=1` aufgerufen und die Antwort auf `errors`
   und `warnings` durchgesehen?
