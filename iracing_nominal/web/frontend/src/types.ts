// Shapes mirrored from the Python API (web/server.py) and engine status dict.

export interface StatusData {
  connected: boolean;
  run_active: boolean;
  driver: string;
  track: string;
  car: string;
  session_type: string;
  run_url: string;
  points_per_sec: number;
  run_points: number;
  last_lap_time: number | null;
  last_lap_num: number;
  video_enabled: boolean;
  video_status: string;
}

export interface LogLine {
  ts: number;
  message: string;
}

export interface DriverRequest {
  track: string;
  suggestions: string[];
  default: string;
}

export interface SelectorState {
  enabled: string[];
  allow: string[];
  deny: string[];
  expand_opponents: boolean;
  profile: string;
}

export interface Preset {
  name: string;
  car?: string;
  track?: string;
  config?: string;
  // Telemetry/in-sim car name for leaderboard matching; falls back to `car`.
  car_match?: string;
  // Telemetry/in-sim track name for leaderboard matching; falls back to `track`.
  // Needed when the in-sim TrackDisplayName differs from the searchable name, e.g.
  // Tsukuba's "2000 Full" layout records as "Tsukuba Circuit 2k Full".
  track_match?: string;
}

// Structured progress from the one-click launcher (web/server.py -> "launch"
// events). Drives the full-screen loading view.
export type LaunchPhase =
  | "requested"
  | "ui_starting"
  | "ui_ready"
  | "recipe"
  | "launched"
  | "manual"
  | "cancelled"
  | "error";

export interface LaunchProgress {
  phase: LaunchPhase;
  message: string;
  preset?: string;
  step?: number;
  total?: number;
  ok?: boolean;
}

// Event/session tags stamped on every recorded lap event (UI-editable, hot-reloaded).
export interface EventMeta {
  name: string;
  session: string;
  outing: string;
}

// A switchable streaming destination (dashboard asset toggle).
export interface Bootstrap {
  app_name: string;
  categories: string[];
  profiles: Record<string, string[]>;
  selector: SelectorState;
  launch: { enabled: boolean; presets: Preset[] };
  workbook_enabled: boolean;
  drivers: string[]; // known driver names (most-recent first)
  event: EventMeta; // current lap-event tags
}

export interface LapRecord {
  rank: number;
  driver: string;
  track: string;
  track_config: string;
  car: string;
  lap_time_s: number;
  lap_time_str: string;
  lap: number;
  run_rid: string;
  run_url: string;
  event_rid: string;
  start_ns: number;
  duration_ns: number;
  is_session_best: boolean;
  is_personal_best: boolean;
  workbook_url: string;
}

export interface Facets {
  tracks: string[];
  cars: string[];
  configs: string[];
}

// WebSocket envelope pushed by the EventBus.
export type ServerMessage =
  | {
      type: "snapshot";
      data: {
        status: StatusData | null;
        logs: LogLine[];
        driver_request: DriverRequest | null;
        launch: LaunchProgress | null;
      };
    }
  | { type: "status"; data: StatusData }
  | { type: "log"; data: LogLine }
  | { type: "driver_request"; data: DriverRequest }
  | { type: "driver_cleared"; data: null }
  | { type: "launch"; data: LaunchProgress }
  | { type: "fatal"; data: string };
