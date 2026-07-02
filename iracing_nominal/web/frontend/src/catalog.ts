// Channel presentation metadata — the labels, descriptions, grouping, and profile
// copy for the Channels panel. The functional data (which categories exist, what
// each profile enables) comes from the API /api/bootstrap; this is view-only text,
// ported from the former Qt main_window.

export const CATEGORY_LABELS: Record<string, string> = {
  timing: "Lap timing",
  inputs: "Driver inputs",
  motion: "Speed & motion",
  position: "GPS position",
  engine_fuel: "Engine & fuel",
  session_state: "Session state",
  tires: "Tires",
  suspension: "Suspension",
  aids: "Driver aids",
  weather: "Weather",
  opponents: "Opponents",
  other: "Other",
};

export const CATEGORY_DESC: Record<string, string> = {
  timing: "Lap number, times, splits, distance",
  inputs: "Throttle, brake, clutch, steering, gear",
  motion: "Speed, RPM, acceleration, yaw / pitch",
  position: "GPS latitude, longitude, altitude",
  engine_fuel: "Fuel, oil, water, voltage, shift",
  session_state: "Flags, pits, on-track, session info",
  tires: "Temps, pressures, wear per corner",
  suspension: "Shock travel & ride height per corner",
  aids: "ABS, traction, brake bias, diff",
  weather: "Wind, track / air temp, humidity, sky",
  opponents: "Gaps & positions of other cars",
  other: "Anything uncategorized",
};

export interface ProfileMeta {
  name: string;
  title: string;
  desc: string;
}

export const PROFILE_META: ProfileMeta[] = [
  { name: "essentials", title: "ESSENTIALS", desc: "Core driving & timing" },
  { name: "race_analysis", title: "RACE ANALYSIS", desc: "Tires, susp, aids, weather" },
  { name: "full", title: "FULL", desc: "Everything + opponents" },
  { name: "custom", title: "CUSTOM", desc: "Manual selection" },
];

export interface CategoryGroup {
  group: string;
  cats: string[];
}

export const CATEGORY_GROUPS: CategoryGroup[] = [
  { group: "CORE", cats: ["timing", "inputs", "motion", "position", "engine_fuel", "session_state"] },
  { group: "ANALYSIS", cats: ["tires", "suspension", "aids", "weather"] },
  { group: "ADVANCED", cats: ["opponents", "other"] },
];
