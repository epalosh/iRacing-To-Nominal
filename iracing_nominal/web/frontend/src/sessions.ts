// Race-session presentation model. The functional launch presets come from the
// API (/api/bootstrap -> launch.presets); this layer turns them into rich cards
// and pads the list with "coming soon" placeholders so the flow always presents a
// full slate of five.

import type { Preset } from "./types";

export type Difficulty = "easy" | "medium" | "advanced";

export interface Session {
  id: string;
  status: "ready" | "soon";
  name: string; // headline shown on the card
  discipline: string; // short tag, e.g. "Time Attack"
  difficulty?: Difficulty; // colored badge shown in place of the discipline tag
  order?: number; // left-to-right slot in the slate (lower = earlier)
  blurb: string; // one-line description (onboarding picker only)
  preset?: string; // launch preset name (ready sessions only)
  car?: string; // official car name
  track?: string; // official track name
  layout?: string; // track configuration / layout
  carImg?: string; // official iRacing car image (served from /img/cars)
  trackImg?: string; // official iRacing track image (served from /img/tracks)
  specs: { k: string; v: string }[];
}

// Difficulty grade + left-to-right order, keyed by a track keyword. Drives the
// colored badge and the ordering of the session slate:
//   Miata · Okayama (easy) → Dallara · Charlotte (easy) → Corvette · Tsukuba
//   (medium) → Corvette · VIR (advanced) → Corvette · Qualcomm (advanced)
const GRADES: { track: string; difficulty: Difficulty; order: number }[] = [
  { track: "okayama", difficulty: "easy", order: 0 },
  { track: "charlotte", difficulty: "medium", order: 1 },
  { track: "tsukuba", difficulty: "medium", order: 2 },
  { track: "virginia", difficulty: "advanced", order: 3 },
  { track: "qualcomm", difficulty: "advanced", order: 4 },
];

function gradeFor(track?: string): { difficulty?: Difficulty; order: number } {
  const lc = (track || "").toLowerCase();
  const g = GRADES.find((x) => lc.includes(x.track));
  return g ? { difficulty: g.difficulty, order: g.order } : { order: 90 };
}

// Slugify a car/track name into a stable image filename, so dropping an image at
// the matching path lights the card up automatically. Cars use a .jpg photo;
// tracks use a .png layout map (transparent background).
//   "Global Mazda MX-5 Cup"        -> /img/cars/global-mazda-mx-5-cup.jpg
//   "Okayama International Circuit" -> /img/tracks/okayama-international-circuit.png
function slug(s: string): string {
  return s.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "");
}
export function carImg(car?: string): string | undefined {
  return car ? `/img/cars/${slug(car)}.jpg` : undefined;
}
export function trackImg(track?: string): string | undefined {
  return track ? `/img/tracks/${slug(track)}.png` : undefined;
}

// Light heuristics to give a real preset a discipline + blurb from its car name.
// Purely cosmetic — falls back to a sensible generic.
function presentReal(p: Preset, idx: number): Session {
  const car = p.car || "";
  const lc = car.toLowerCase();
  let discipline = "Test Drive";
  let blurb = "Open practice — get on track and start streaming telemetry.";
  if (lc.includes("mx-5") || lc.includes("miata") || lc.includes("mazda")) {
    discipline = "Spec Time Attack";
    blurb = "Momentum racing in the spec MX-5 — clean laps, no aero, all driver.";
  } else if (lc.includes("gt3") || lc.includes("gt4")) {
    discipline = "GT Sprint";
    blurb = "Downforce-era GT machinery — braking points and tire management.";
  } else if (lc.includes("formula") || lc.includes("dallara") || lc.includes("skip")) {
    discipline = "Open-Wheel";
    blurb = "Open-wheel precision — high commitment, low margin for error.";
  }
  const specs: { k: string; v: string }[] = [];
  if (p.car) specs.push({ k: "Car", v: p.car });
  if (p.track) specs.push({ k: "Track", v: p.track });
  if (p.config) specs.push({ k: "Layout", v: p.config });
  const grade = gradeFor(p.track);
  return {
    id: `real-${idx}`,
    status: "ready",
    name: p.name,
    discipline,
    difficulty: grade.difficulty,
    order: grade.order,
    blurb,
    preset: p.name,
    car: p.car,
    track: p.track,
    layout: p.config,
    carImg: carImg(p.car),
    trackImg: trackImg(p.track),
    specs,
  };
}

// Placeholder sessions — visible but inert until calibrated. Drawn on after the
// real presets to fill the slate to three. Tracks are real free content, so their
// images resolve; the cars are TBD and fall back to a labeled slot.
const PLACEHOLDERS: Session[] = [
  {
    id: "soon-gt3",
    status: "soon",
    name: "GT3 · Spa-Francorchamps",
    discipline: "Endurance",
    blurb: "A GT3 endurance stint around the Ardennes. Calibration in progress.",
    car: "GT3 (TBD)",
    track: "Circuit de Spa-Francorchamps",
    layout: "Grand Prix",
    trackImg: trackImg("Circuit de Spa-Francorchamps"),
    specs: [
      { k: "Car", v: "GT3 (TBD)" },
      { k: "Track", v: "Circuit de Spa-Francorchamps" },
      { k: "Layout", v: "Grand Prix" },
    ],
  },
  {
    id: "soon-formula",
    status: "soon",
    name: "Formula · Monza",
    discipline: "Open-Wheel",
    blurb: "Open-wheel time attack at the Temple of Speed. Calibration in progress.",
    car: "Formula (TBD)",
    track: "Autodromo Nazionale Monza",
    layout: "Grand Prix",
    trackImg: trackImg("Autodromo Nazionale Monza"),
    specs: [
      { k: "Car", v: "Formula (TBD)" },
      { k: "Track", v: "Autodromo Nazionale Monza" },
      { k: "Layout", v: "Grand Prix" },
    ],
  },
];

// Launch presets in the same left-to-right order the dashboard slate uses (by
// difficulty grade; unknown tracks keep their original relative order). Shared so
// the Leaderboards boards line up with the dashboard cards.
export function orderedPresets(presets: Preset[]): Preset[] {
  return [...presets].sort((a, b) => gradeFor(a.track).order - gradeFor(b.track).order);
}

// Always returns exactly five sessions: real presets first, then placeholders.
export function buildSessions(presets: Preset[]): Session[] {
  const real = presets.map(presentReal).sort((a, b) => (a.order ?? 90) - (b.order ?? 90));
  const out = [...real];
  for (const ph of PLACEHOLDERS) {
    if (out.length >= 5) break;
    out.push(ph);
  }
  return out.slice(0, 5);
}
