// Thin typed wrapper over the FastAPI control surface. Live telemetry arrives
// over the WebSocket (see useEngineStream); these are the request/response calls.

import type { Bootstrap, Facets, LapRecord, SelectorState } from "./types";

async function unwrap<T>(res: Response): Promise<T> {
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = await res.json();
      detail = body.error || body.detail || detail;
    } catch {
      /* non-JSON error body */
    }
    throw new Error(detail);
  }
  return res.json() as Promise<T>;
}

const postJson = (url: string, body: unknown) =>
  fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });

export interface ChannelsUpdate {
  enabled: string[];
  allow: string[];
  deny: string[];
  expand_opponents: boolean;
}

export interface LeaderboardQuery {
  track?: string | null;
  car?: string | null;
  track_config?: string | null;
  best_per_driver?: boolean;
  limit?: number;
}

export const api = {
  bootstrap: () => fetch("/api/bootstrap").then(unwrap<Bootstrap>),

  setChannels: (body: ChannelsUpdate) =>
    postJson("/api/channels", body).then(unwrap<SelectorState>),

  answerDriver: (name: string) =>
    postJson("/api/driver", { name }).then(unwrap<{ ok: boolean }>),

  // Hot-swap the driver on the live run (no-op server-side if no run is active).
  renameDriver: (name: string) =>
    postJson("/api/driver/rename", { name }).then(unwrap<{ ok: boolean; changed: boolean }>),

  // Persist a driver to the roster immediately (no session / valid lap required).
  remember: (name: string) =>
    postJson("/api/driver/remember", { name }).then(unwrap<{ ok: boolean }>),

  // Hot-swap the event/session/outing tags stamped on future lap events. Applies
  // live (next lap) and persists across restarts. Works with or without an active run.
  setEvent: (name: string, session: string, outing: string) =>
    postJson("/api/event", { name, session, outing }).then(
      unwrap<{ ok: boolean; name: string; session: string; outing: string }>
    ),

  launch: (name: string) =>
    postJson("/api/launch", { name }).then(unwrap<{ started: boolean }>),

  cancelLaunch: () =>
    postJson("/api/launch/cancel", {}).then(unwrap<{ ok: boolean }>),

  leaderboard: (q: LeaderboardQuery) => {
    const params = new URLSearchParams();
    if (q.track) params.set("track", q.track);
    if (q.car) params.set("car", q.car);
    if (q.track_config) params.set("track_config", q.track_config);
    params.set("best_per_driver", String(q.best_per_driver ?? true));
    params.set("limit", String(q.limit ?? 100));
    return fetch(`/api/leaderboard?${params}`).then(unwrap<{ records: LapRecord[] }>);
  },

  facets: () => fetch("/api/leaderboard/facets").then(unwrap<Facets>),

  openLap: (record: LapRecord) =>
    postJson("/api/leaderboard/open", record).then(unwrap<{ url: string }>),
};
