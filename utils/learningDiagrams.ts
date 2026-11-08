/** Reviewed, self-contained teaching diagrams, not arbitrary SVG from JSON.
 * Embedded as images: no scripts, remote requests or tracking; printable offline.
 */
export const LEARNING_DIAGRAM_IDS = [
  "atom",
  "circuit",
  "short-circuit",
  "ammeter-voltmeter",
  "series-parallel",
  "two-way-switch",
  "induction",
  "shadow",
  "reflection",
  "refraction",
  "motion-graphs",
  "energy-chain",
  "huygens",
  "light-clock",
] as const;
export type LearningDiagramId = typeof LEARNING_DIAGRAM_IDS[number];
export const isLearningDiagramId = (id: string): id is LearningDiagramId =>
  (LEARNING_DIAGRAM_IDS as readonly string[]).includes(id);
const escape = (s: string) =>
  s.replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll('"', "&quot;");
const text = (
  x: number,
  y: number,
  value: string,
  size = 24,
  color = "#0f172a",
  anchor = "middle",
) =>
  `<text x="${x}" y="${y}" font-size="${size}" fill="${color}" text-anchor="${anchor}">${
    escape(value)
  }</text>`;
const line = (
  x1: number,
  y1: number,
  x2: number,
  y2: number,
  color = "#334155",
  extra = "",
) =>
  `<path d="M${x1} ${y1}L${x2} ${y2}" stroke="${color}" stroke-width="4" fill="none" ${extra}/>`;
const wire = (d: string, color = "#334155") =>
  `<path d="${d}" stroke="${color}" stroke-width="4" stroke-linejoin="round" fill="none"/>`;
const dot = (x: number, y: number) =>
  `<circle cx="${x}" cy="${y}" r="6" fill="#334155"/>`;
const lamp = (x: number, y: number, on = true) =>
  `<circle cx="${x}" cy="${y}" r="28" fill="${
    on ? "#fef08a" : "#f1f5f9"
  }" stroke="#334155" stroke-width="4"/>` +
  line(x - 18, y - 18, x + 18, y + 18) + line(x - 18, y + 18, x + 18, y - 18);
const battery = (x: number, y: number) =>
  line(x - 14, y - 27, x - 14, y + 27) + line(x + 14, y - 15, x + 14, y + 15) +
  text(x - 32, y + 48, "+") + text(x + 32, y + 48, "−");
const meter = (x: number, y: number, name: string) =>
  `<circle cx="${x}" cy="${y}" r="28" fill="#dbeafe" stroke="#1d4ed8" stroke-width="4"/>` +
  text(x, y + 9, name, 26);
const arrow = (
  x1: number,
  y1: number,
  x2: number,
  y2: number,
  color = "#2563eb",
) => line(x1, y1, x2, y2, color, 'marker-end="url(#arrow)"');
const titles: Record<LearningDiagramId, [string, string]> = {
  atom: ["Ein Heliumatom im Modell", "A model of a helium atom"],
  circuit: ["Ein geschlossener Stromkreis", "A complete circuit"],
  "short-circuit": [
    "Kurzschluss: ein Weg an der Lampe vorbei",
    "Short circuit: a path bypassing the lamp",
  ],
  "ammeter-voltmeter": [
    "Stromstärke und Spannung richtig messen",
    "Measuring current and voltage",
  ],
  "series-parallel": [
    "Ein Weg oder mehrere Zweige?",
    "One path or several branches?",
  ],
  "two-way-switch": [
    "Zwei Schalter für eine Lampe",
    "Two switches for one lamp",
  ],
  induction: [
    "Magnet bewegen – Spannung erzeugen",
    "Move a magnet to induce a voltage",
  ],
  shadow: [
    "Zwei Lichtquellen – drei Schattenbereiche",
    "Two light sources – three shadow regions",
  ],
  reflection: [
    "Am Spiegel: beide Winkel zum Lot messen",
    "At a mirror: measure both angles from the normal",
  ],
  refraction: [
    "Von Luft in Wasser: zum Lot hin",
    "From air into water: towards the normal",
  ],
  "motion-graphs": [
    "Ort und Geschwindigkeit im Vergleich",
    "Compare position and velocity graphs",
  ],
  "energy-chain": [
    "Verschiedene Wege zur elektrischen Energie",
    "Different paths to electrical energy",
  ],
  huygens: ["Wie eine Wellenfront weiterläuft", "How a wavefront travels"],
  "light-clock": [
    "Eine Lichtuhr aus zwei Blickwinkeln",
    "A light clock from two viewpoints",
  ],
};
export function learningDiagramTitle(
  id: LearningDiagramId,
  lang: string,
): string {
  return titles[id][lang === "de" ? 0 : 1];
}
export function learningDiagramSvg(
  id: LearningDiagramId,
  lang: string,
): string {
  const de = lang === "de", L = (a: string, b: string) => de ? a : b;
  let body = "", height = 430;
  const heading = text(380, 36, learningDiagramTitle(id, lang), 26);
  if (id === "atom") {
    body =
      `<circle cx="240" cy="210" r="142" fill="#dbeafe"/><circle cx="240" cy="210" r="95" fill="#bfdbfe"/><circle cx="240" cy="210" r="49" fill="#eff6ff"/>`;
    for (
      const [x, y, positive] of [[224, 194, 1], [253, 224, 1], [253, 194, 0], [
        224,
        224,
        0,
      ]]
    ) {
      body +=
        `<circle cx="${x}" cy="${y}" r="17" fill="${
          positive ? "#be123c" : "#475569"
        }"/>` + text(x, y + 7, positive ? "+" : "n", 22, "white");
    }
    for (const [x, y] of [[133, 156], [331, 283]]) {
      body += `<circle cx="${x}" cy="${y}" r="18" fill="#1d4ed8"/>` +
        text(x, y + 8, "−", 26, "white");
    }
    body += text(
      505,
      111,
      L("Kern: vergrößert gezeichnet", "Nucleus: enlarged in this drawing"),
      20,
    ) +
      text(
        515,
        160,
        L("2 Protonen: positiv (+)", "2 protons: positive (+)"),
        22,
      ) +
      text(
        515,
        200,
        L("2 Neutronen: neutral (n)", "2 neutrons: neutral (n)"),
        22,
      ) +
      text(
        515,
        258,
        L("Hülle: 2 Elektronen (−)", "Cloud: 2 electrons (−)"),
        22,
      ) +
      text(
        515,
        297,
        L("Keine festen Kreisbahnen", "No fixed circular orbits"),
        20,
      ) +
      text(
        380,
        391,
        L(
          "Symbole und Aufenthaltsbereich – kein Foto, nicht maßstabsgetreu.",
          "Symbols and a probability region – not a photo or to scale.",
        ),
        20,
      );
  } else if (["circuit", "short-circuit", "ammeter-voltmeter"].includes(id)) {
    const measuring = id === "ammeter-voltmeter",
      short = id === "short-circuit";
    body = wire(`M306 310H110V120H${measuring ? 232 : 220}`) +
      wire(`M${measuring ? 288 : 310} 120H472`) + wire("M528 120H650V310H334") +
      battery(320, 310) + lamp(500, 120, !short);
    body += measuring
      ? meter(260, 120, "A")
      : dot(220, 120) + dot(310, 120) + line(220, 120, 310, 120);
    if (measuring) {
      body += wire("M430 120V225H472") + wire("M528 225H570V120") +
        dot(430, 120) + dot(570, 120) + meter(500, 225, "V") +
        text(230, 195, L("A: im Stromweg", "A: in the current path"), 21) +
        text(500, 274, L("V: am Bauteil", "V: across the component"), 21);
    } else if (short) {
      body += line(110, 232, 650, 232, "#be123c") + dot(110, 232) +
        dot(650, 232) +
        text(
          380,
          215,
          L("Draht umgeht die Lampe", "Wire bypasses the lamp"),
          22,
          "#9f1239",
        );
    } else {body += text(270, 88, L("Schalter zu", "Switch closed"), 21) +
        text(500, 182, L("Lampe", "Lamp"), 22);}
    body += text(
      380,
      407,
      L(
        short
          ? "Nur im Bild untersuchen – niemals absichtlich kurzschließen!"
          : "Nur geeignete Kleinspannung; vor dem Einschalten prüfen lassen.",
        short
          ? "Study the diagram only – never deliberately create a short circuit!"
          : "Suitable low voltage only; have the circuit checked before switching on.",
      ),
      19,
    );
  } else if (id === "series-parallel") {
    height = 520;
    body = text(145, 89, L("Reihe", "Series"), 25) +
      wire("M236 210H90V120H322") + lamp(350, 120) + wire("M378 120H492") +
      lamp(520, 120) + wire("M548 120H660V210H264") + battery(250, 210) +
      text(470, 190, L("Ein gemeinsamer Weg", "One shared path"), 22);
    body += text(145, 310, L("Parallel", "Parallel"), 25) +
      wire("M236 440H90V355H330V325H452") + wire("M330 355V390H452") +
      lamp(480, 325) + lamp(480, 390) + wire("M508 325H620V440H264") +
      wire("M508 390H620") + dot(330, 355) + dot(620, 390) + battery(250, 440) +
      text(
        380,
        507,
        L(
          "Knoten verbinden Zweige; die Kreise mit Kreuz sind Lampen.",
          "Junctions connect branches; crossed circles represent lamps.",
        ),
        19,
      );
  } else if (id === "two-way-switch") {
    height = 620;
    for (const [offset, on] of [[0, 1], [270, 0]]) {
      let panel = text(
        110,
        80,
        L(on ? "Lampe an" : "Lampe aus", on ? "Lamp on" : "Lamp off"),
        23,
      ) + wire("M341 245H60V150H180") + battery(355, 245) +
        wire("M369 245H700V150H678") + lamp(650, 150, !!on) +
        line(622, 150, 560, 150);
      panel += line(270, 110, 470, 110) + line(270, 190, 470, 190) +
        line(180, 150, 270, 110, "#2563eb") +
        line(560, 150, 470, on ? 110 : 190, "#2563eb");
      for (
        const [x, y] of [[180, 150], [270, 110], [270, 190], [470, 110], [
          470,
          190,
        ], [560, 150]]
      ) panel += dot(x, y);
      panel += text(210, 94, "S1", 20) + text(535, 94, "S2", 20) +
        text(
          380,
          83,
          L("Zwei Verbindungsleitungen", "Two connecting wires"),
          18,
        );
      body += `<g transform="translate(0 ${offset})">${panel}</g>`;
    }
    body += text(
      380,
      603,
      L(
        "S2 umlegen unterbricht hier den Weg. Nur Kleinspannungsmodell!",
        "Flipping S2 breaks the path here. Low-voltage model only!",
      ),
      19,
    );
  } else if (id === "induction") {
    height = 510;
    body = text(
      380,
      65,
      L(
        "Die Spule ruht; der Magnet bewegt sich entlang ihrer Achse.",
        "The coil is stationary; the magnet moves along its axis.",
      ),
      18,
    );
    for (const [offset, mode] of [[0, 1], [135, 0], [270, -1]]) {
      const y = 120 + offset;
      body +=
        `<rect x="80" y="${
          y - 25
        }" width="65" height="50" fill="#be123c"/><rect x="145" y="${
          y - 25
        }" width="65" height="50" fill="#1d4ed8"/>` +
        text(112, y + 8, "N", 23, "white") + text(177, y + 8, "S", 23, "white");
      for (let x = 340; x <= 430; x += 18) {
        body +=
          `<ellipse cx="${x}" cy="${y}" rx="12" ry="37" stroke="#b45309" stroke-width="4" fill="none"/>`;
      }
      body += wire(
        `M340 ${y - 37}V${y - 45}H590V${y - 28} M430 ${y + 37}V${y + 45}H590V${
          y + 28
        }`,
      ) + meter(590, y, "V");
      if (mode) {
        body += mode === 1 ? arrow(235, y, 302, y) : arrow(302, y, 235, y);
      }
      body += text(
        120,
        y + 64,
        L(
          mode === 1 ? "hinein" : mode === 0 ? "ruht" : "heraus",
          mode === 1 ? "moving in" : mode === 0 ? "at rest" : "moving out",
        ),
        20,
      ) + text(690, y + 7, mode === 1 ? "+ U" : mode === 0 ? "0" : "− U", 24);
    }
    body += text(
      380,
      491,
      L(
        "Vorzeichen beispielhaft; beim Richtungswechsel kehrt es sich um.",
        "Signs are illustrative; reversing motion reverses the sign.",
      ),
      19,
    );
  } else if (id === "shadow") {
    height = 510;
    // Point sources x100,y220/260, blocker x300,y210..270, screen x650.
    // Scale 550/200 = 2.75: shadow intervals 192.5..357.5 and 122.5..287.5.
    body =
      `<rect x="650" y="65" width="25" height="370" fill="#fef3c7"/><rect x="650" y="122.5" width="25" height="70" fill="#94a3b8"/><rect x="650" y="192.5" width="25" height="95" fill="#334155"/><rect x="650" y="287.5" width="25" height="70" fill="#94a3b8"/>`;
    for (const sy of [220, 260]) {
      body +=
        `<circle cx="100" cy="${sy}" r="12" fill="#eab308" stroke="#854d0e" stroke-width="2"/>`;
      for (const by of [210, 270]) {
        body += line(100, sy, 650, sy + (by - sy) * 2.75, "#ca8a04");
      }
    }
    body += line(300, 210, 300, 270, "#0f172a") + text(100, 185, "L1", 20) +
      text(100, 301, "L2", 20) + text(300, 322, L("Hindernis", "Blocker"), 21);
    body += text(510, 110, L("Halbschatten: nur L1", "Penumbra: only L1"), 20) +
      line(585, 116, 650, 155, "#64748b") +
      text(
        490,
        240,
        L("Kernschatten: keine Quelle", "Umbra: neither source"),
        19,
      ) + text(510, 396, L("Halbschatten: nur L2", "Penumbra: only L2"), 20) +
      line(585, 380, 650, 325, "#64748b") +
      text(
        380,
        477,
        L(
          "Am Schirm; zusätzliches Raumlicht ist hier nicht dargestellt.",
          "At the screen; additional room light is not shown.",
        ),
        20,
      );
  } else if (id === "reflection" || id === "refraction") {
    const refraction = id === "refraction";
    if (refraction) {
      body += `<rect x="70" y="230" width="620" height="150" fill="#dbeafe"/>`;
    }
    body += line(70, 230, 690, 230) +
      line(
        380,
        70,
        380,
        refraction ? 380 : 295,
        "#64748b",
        'stroke-dasharray="8 6"',
      ) +
      text(408, 92, L("Lot", "Normal"), 21, "#475569", "start");
    body += arrow(170, 80, 380, 230, "#b45309");
    if (refraction) {
      body += arrow(380, 230, 484, 365, "#2563eb") +
        text(110, 175, L("Luft", "Air"), 22) +
        text(130, 310, L("Wasser", "Water"), 22) +
        text(570, 338, L("zum Lot", "towards normal"), 21);
    } else {body += arrow(380, 230, 590, 80, "#2563eb") +
        text(180, 280, L("Spiegel", "Mirror"), 22) +
        `<path d="M330 194 A62 62 0 0 1 380 168 A62 62 0 0 1 430 194" fill="none" stroke="#475569" stroke-width="2"/>` +
        text(348, 160, "α", 24) + text(412, 160, "α", 24) +
        text(
          380,
          342,
          L(
            "Einfallswinkel = Reflexionswinkel",
            "Angle of incidence = angle of reflection",
          ),
          23,
        );}
    body += text(
      380,
      412,
      L(
        refraction
          ? "Schräger Einfall; Strahlenrichtung durch Pfeile markiert."
          : "Beide Winkel werden zum Lot gemessen, nicht zur Spiegelfläche.",
        refraction
          ? "Oblique incidence; arrows show the direction of light."
          : "Measure both angles from the normal, not from the mirror surface.",
      ),
      19,
    );
  } else if (id === "motion-graphs") {
    height = 545;
    for (let col = 0; col < 3; col++) {
      const x = 60 + col * 245;
      body += text(
        x + 85,
        85,
        [
          L("Ruhe", "At rest"),
          L("Gleichförmig", "Constant velocity"),
          L("Beschleunigt", "Accelerating"),
        ][col],
        22,
      );
      for (let row = 0; row < 2; row++) {
        const y = 245 + row * 210;
        body += arrow(x, y, x + 165, y, "#64748b") +
          arrow(x, y, x, y - 135, "#64748b") +
          text(x - 15, y - 133, row ? "v" : "s", 21) +
          text(x + 177, y + 6, "t", 21);
        const d = row === 0
          ? [
            `M${x + 6} ${y - 55}H${x + 145}`,
            `M${x + 6} ${y - 8}L${x + 145} ${y - 115}`,
            `M${x + 6} ${y - 8}Q${x + 75.5} ${y - 8} ${x + 145} ${y - 115}`,
          ][col]
          : [
            `M${x + 6} ${y}H${x + 145}`,
            `M${x + 6} ${y - 65}H${x + 145}`,
            `M${x + 6} ${y}L${x + 145} ${y - 115}`,
          ][col];
        body += wire(d, "#2563eb");
      }
    }
    body += text(
      380,
      502,
      L(
        "s: Ort · v: Geschwindigkeit · t: Zeit (qualitativ)",
        "s: position · v: velocity · t: time (qualitative)",
      ),
      21,
    ) +
      text(
        380,
        531,
        L(
          "Rechts: gleichmäßige Beschleunigung aus der Ruhe.",
          "Right: constant acceleration from rest.",
        ),
        20,
      );
  } else if (id === "huygens") {
    height = 570;
    body = text(195, 84, L("Gerade Wellenfront", "Plane wavefront"), 23) +
      text(565, 84, L("Hinter einem engen Spalt", "Beyond a narrow slit"), 23);
    body += line(90, 125, 90, 375, "#2563eb") +
      line(155, 125, 155, 375, "#0f766e");
    for (const y of [190, 250, 310]) {
      body +=
        `<path d="M90 ${y - 65} A65 65 0 0 1 90 ${
          y + 65
        }" stroke="#93c5fd" stroke-width="3" fill="none"/>` +
        `<circle cx="90" cy="${y}" r="5" fill="#2563eb"/>`;
    }
    body += arrow(110, 110, 150, 110) +
      text(70, 405, L("vorher", "before"), 20) +
      text(180, 405, L("nachher", "after"), 20);
    for (const x of [410, 445, 480]) body += line(x, 140, x, 340, "#93c5fd");
    body += line(510, 125, 510, 220, "#334155") +
      line(510, 260, 510, 355, "#334155");
    for (const r of [40, 80, 120]) {
      body += `<path d="M510 ${240 - r} A${r} ${r} 0 0 1 510 ${
        240 + r
      }" stroke="#0f766e" stroke-width="3" fill="none"/>`;
    }
    body += text(
      575,
      430,
      L("Die Welle breitet sich seitlich aus.", "The wave spreads sideways."),
      20,
    ) +
      text(
        195,
        430,
        L("Neue Front: gemeinsame Hülllinie", "New front: common envelope"),
        20,
      ) +
      text(
        380,
        485,
        L(
          "Elementarwellen sind eine Konstruktion des Modells.",
          "Wavelets are a construction used by the model.",
        ),
        21,
      ) +
      text(
        380,
        520,
        L(
          "Spalt in der Größenordnung der Wellenlänge; keine Intensitätskarte.",
          "Slit comparable to the wavelength; not an intensity map.",
        ),
        20,
      );
  } else if (id === "light-clock") {
    height = 520;
    body = text(
      195,
      84,
      L("Im Ruhesystem der Uhr", "In the clock's rest frame"),
      23,
    ) +
      text(
        560,
        84,
        L("Uhr bewegt sich nach rechts", "Clock moving to the right"),
        22,
      );
    body += line(120, 145, 270, 145) + line(120, 345, 270, 345) +
      arrow(185, 328, 185, 160) + arrow(205, 160, 205, 328) +
      text(
        195,
        390,
        L("Licht läuft auf und ab.", "Light travels up and down."),
        21,
      );
    body += line(390, 345, 460, 345) + line(475, 145, 545, 145) +
      line(560, 345, 630, 345) +
      arrow(425, 335, 510, 155) + arrow(515, 155, 595, 335) +
      arrow(640, 345, 695, 345, "#0f766e") +
      text(
        510,
        120,
        L("Spiegel bei der Reflexion", "Mirror at reflection"),
        19,
      ) +
      text(425, 377, "1", 20) + text(510, 188, "2", 20) +
      text(595, 377, "3", 20) +
      text(
        560,
        412,
        L("1 → 2 → 3: längerer Lichtweg", "1 → 2 → 3: longer light path"),
        20,
      ) +
      text(
        380,
        458,
        L(
          "Beide Beschreibungen verwenden dieselbe Lichtgeschwindigkeit c.",
          "Both descriptions use the same speed of light c.",
        ),
        20,
      ) +
      text(
        380,
        492,
        L(
          "Vergleich eines Tickvorgangs; keine zwei verschiedenen Uhrentypen.",
          "One tick, two frames; not two different kinds of clock.",
        ),
        20,
      );
  } else if (id === "energy-chain") {
    height = 535;
    const box = (x: number, y: number, w: number, labels: string[]) =>
      `<rect x="${x}" y="${y}" width="${w}" height="78" rx="12" fill="#e0f2fe" stroke="#0369a1" stroke-width="2"/>` +
      labels.map((s, i) => text(x + w / 2, y + 29 + i * 27, s, 20)).join("");
    body = text(380, 85, L("Wärmekraftwerk", "Thermal power station"), 24) +
      box(35, 108, 170, [
        L("Wärmequelle", "Heat source"),
        L("z. B. Spaltung", "e.g. fission"),
      ]) + arrow(210, 147, 250, 147) +
      box(260, 108, 200, [
        L("Dampf → Turbine", "Steam → turbine"),
        L("Bewegung", "Motion"),
      ]) + arrow(467, 147, 507, 147) +
      box(517, 108, 205, [
        "Generator",
        L("elektrische Energie", "electrical energy"),
      ]);
    body += text(
      380,
      237,
      L(
        "Wind und Wasser treiben Turbinen ohne Dampf an.",
        "Wind and water drive turbines without steam.",
      ),
      22,
    );
    body += text(
      380,
      300,
      L(
        "Photovoltaik: ohne Turbine und Generator",
        "Photovoltaics: no turbine or generator",
      ),
      23,
    ) +
      box(35, 326, 170, [
        L("Sonnenlicht", "Sunlight"),
        L("Strahlung", "Radiation"),
      ]) + arrow(210, 365, 250, 365) +
      box(260, 326, 200, [L("Solarzelle", "Solar cell"), "Photovoltaik / PV"]) +
      arrow(467, 365, 507, 365) +
      box(517, 326, 205, [
        L("elektrische Energie", "electrical energy"),
        L("→ Umrichter → Netz", "→ inverter → grid"),
      ]);
    body += text(
      380,
      465,
      L(
        "Auch beim Kraftwerk: Anpassung ans Netz folgt nach dem Generator.",
        "In power stations too, grid adaptation follows the generator.",
      ),
      19,
    ) +
      text(
        380,
        502,
        L(
          "Vereinfachte Energieketten; Abwärme ist nicht eingezeichnet.",
          "Simplified energy chains; waste heat is not shown.",
        ),
        20,
      );
  }
  return `<svg xmlns="http://www.w3.org/2000/svg" width="760" height="${height}" viewBox="0 0 760 ${height}" role="img"><title>${
    escape(learningDiagramTitle(id, lang))
  }</title><defs><marker id="arrow" markerWidth="9" markerHeight="9" refX="7" refY="3" orient="auto" markerUnits="strokeWidth"><path d="M0 0L7 3L0 6Z" fill="context-stroke"/></marker></defs><rect width="760" height="${height}" rx="16" fill="#ffffff"/><g font-family="Arial, sans-serif">${heading}${body}</g></svg>`;
}
export function learningDiagramUrl(
  id: LearningDiagramId,
  lang: string,
): string {
  return "data:image/svg+xml;charset=utf-8," +
    encodeURIComponent(learningDiagramSvg(id, lang));
}
