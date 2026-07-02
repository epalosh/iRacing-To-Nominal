// Leaderboards: one static board per quick-setup scenario (the launch presets).
// Each board is the fastest laps for that car + track + config — no query
// selectors, just a single global "best per driver" toggle. Click a lap to open
// it in a Nominal workbook (GET /api/leaderboard, POST .../open).
import { useCallback, useEffect, useMemo, useState } from "react";
import { api } from "../api";
import type { Bootstrap, LapRecord, Preset } from "../types";
import { carImg, orderedPresets, trackImg } from "../sessions";
import { fmtLaptime } from "../format";
import { AssetImg } from "../components/SessionCard";
import { Banner, Empty, Switch } from "../components/primitives";
import { IconExternal, IconRefresh, IconTrophy } from "../components/icons";

interface BoardState {
  // The full, un-collapsed ranked laps for this board (fastest first). The
  // "best per driver" view is derived from these client-side, so toggling it
  // never hits the network.
  records: LapRecord[];
  loading: boolean;
  err: string | null;
}

// Fetched boards survive unmount, so navigating back to Leaderboards paints the
// last-known rows instantly while a fresh fetch runs in the background (SWR).
const boardCache = new Map<string, LapRecord[]>();

// How often to silently re-pull each board so a new fastest lap set on another
// rig shows up without anyone clicking Refresh.
const POLL_MS = 20_000;

// Collapse/limit the raw ranked laps into the displayed rows. Rows arrive
// fastest-first with per-driver PB already flagged by the server, so this is a
// pure client-side transform — the toggle costs nothing.
function deriveRows(raw: LapRecord[], bestPerDriver: boolean, limit = 50): LapRecord[] {
  let rows = raw;
  if (bestPerDriver) {
    const seen = new Set<string>();
    rows = raw.filter((r) => {
      if (seen.has(r.driver)) return false;
      seen.add(r.driver);
      return true;
    });
  }
  return rows.slice(0, limit).map((r, i) => ({ ...r, rank: i + 1 }));
}

function Board({
  preset,
  records,
  loading,
  err,
  opening,
  onOpen,
}: {
  preset: Preset;
  records: LapRecord[];
  loading: boolean;
  err: string | null;
  opening: string | null;
  onOpen: (r: LapRecord, key: string) => void;
}) {
  const sub = [preset.track, preset.config].filter(Boolean).join(" · ");

  return (
    <section className="panel lb-board">
      <header className="lb-head">
        <span className="lb-mark"><IconTrophy /></span>
        <div style={{ minWidth: 0 }}>
          <div className="lb-title">{preset.car || preset.name}</div>
          <div className="lb-sub">{sub || "—"}</div>
        </div>
        {!loading && <span className="lb-count">{records.length}</span>}
      </header>

      {/* Car (left) + track (right), for quick visual identification of the board. */}
      <div className="lb-imgs">
        <AssetImg src={carImg(preset.car)} label={preset.car || "Car"} />
        <AssetImg src={trackImg(preset.track)} label={preset.track || "Track"} map />
      </div>

      {err ? (
        <div style={{ padding: 11 }}><Banner>{err}</Banner></div>
      ) : loading && records.length === 0 ? (
        <div className="lb-empty"><span className="spinner" /></div>
      ) : records.length === 0 ? (
        <Empty
          icon={<IconTrophy />}
          title="No laps yet"
          sub="Set a clean lap in this car and track to put a time on the board."
        />
      ) : (
        <table className="table lb-table">
          <thead>
            <tr>
              <th className="rank">#</th>
              <th>Driver</th>
              <th className="num">Lap Time</th>
              <th className="col-actions"></th>
            </tr>
          </thead>
          <tbody>
            {records.map((r, i) => {
              const key = `${preset.name}:${i}`;
              return (
                <tr key={key} className={r.rank === 1 ? "rank-1" : ""}>
                  <td className="rank">{r.rank || i + 1}</td>
                  <td className="driver" title={r.driver || ""}>{r.driver || "—"}</td>
                  <td className="num laptime">{r.lap_time_str || fmtLaptime(r.lap_time_s)}</td>
                  <td className="col-actions">
                    {r.workbook_url ? (
                      <button
                        className="btn btn--sm btn--ghost lb-wb"
                        title="Open this lap's workbook in Nominal"
                        onClick={() => onOpen(r, key)}
                        disabled={opening !== null}
                      >
                        <IconExternal /> Workbook
                      </button>
                    ) : (
                      <button
                        className="btn btn--sm lb-wb"
                        title="Create a Nominal workbook for this lap"
                        onClick={() => onOpen(r, key)}
                        disabled={opening !== null}
                      >
                        {opening === key ? <span className="spinner" /> : "Create workbook"}
                      </button>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
    </section>
  );
}

export function LeaderboardsView({ bootstrap }: { bootstrap: Bootstrap }) {
  // The boards are the quick-setup scenarios (launch presets) — static, no query UI.
  // Ordered to match the dashboard slate (left-to-right), so boards line up with cards.
  // Memoized so the array reference stays stable (keeps loadAll/polling from resetting).
  const presets = useMemo(
    () => (bootstrap.launch.enabled ? orderedPresets(bootstrap.launch.presets) : []),
    [bootstrap.launch.enabled, bootstrap.launch.presets],
  );
  const [bestPerDriver, setBestPerDriver] = useState(true);
  // Seed from the cache so a return visit paints instantly; only boards with no
  // cached rows start in the loading state.
  const [boards, setBoards] = useState<Record<string, BoardState>>(() => {
    const init: Record<string, BoardState> = {};
    for (const p of presets) {
      const cached = boardCache.get(p.name);
      init[p.name] = { records: cached ?? [], loading: !cached, err: null };
    }
    return init;
  });
  const [opening, setOpening] = useState<string | null>(null);
  const [openErr, setOpenErr] = useState<string | null>(null);

  // Fetch every board's raw ranked laps. `background` refreshes silently (used by
  // polling and the SWR revalidate) — it keeps the current rows and never flips
  // the loading flag, so the spinner and disabled Refresh button don't flicker.
  const loadAll = useCallback(async (background = false) => {
    if (!background) {
      setBoards((prev) => {
        const next: Record<string, BoardState> = {};
        for (const p of presets) {
          const rows = prev[p.name]?.records ?? boardCache.get(p.name) ?? [];
          next[p.name] = { records: rows, loading: rows.length === 0, err: null };
        }
        return next;
      });
    }
    await Promise.all(
      presets.map(async (p) => {
        try {
          const { records } = await api.leaderboard({
            // Match on the in-sim/telemetry track name, which can differ from the
            // launch search term (e.g. searched "Tsukuba Circuit" → recorded
            // "Tsukuba Circuit 2k Full").
            track: p.track_match || p.track || null,
            // Match on the in-sim/telemetry car name, which can differ from the
            // launch search term (e.g. "Global Mazda MX-5 Cup" → "Mazda MX-5 Cup").
            car: p.car_match || p.car || null,
            track_config: p.config || null,
            // Pull the raw laps (not collapsed); the per-driver view is derived
            // client-side, so the toggle never refetches.
            best_per_driver: false,
            limit: 200,
          });
          boardCache.set(p.name, records);
          setBoards((prev) => ({ ...prev, [p.name]: { records, loading: false, err: null } }));
        } catch (e) {
          setBoards((prev) => ({
            ...prev,
            [p.name]: {
              // Keep whatever we were showing; a failed background poll shouldn't blank the board.
              records: prev[p.name]?.records ?? boardCache.get(p.name) ?? [],
              loading: false,
              err: e instanceof Error ? e.message : String(e),
            },
          }));
        }
      })
    );
  }, [presets]);

  // Fetch once on mount (SWR: cached rows already showing), then poll silently so
  // new laps from any rig appear on their own.
  useEffect(() => {
    loadAll(boardCache.size === 0);
    const id = window.setInterval(() => loadAll(true), POLL_MS);
    return () => window.clearInterval(id);
  }, [loadAll]);

  const anyLoading = presets.some((p) => boards[p.name]?.loading);

  // Stamp a workbook URL onto the matching lap (across whichever board holds it)
  // so its button flips from "Create workbook" to "Workbook".
  const rememberWorkbook = useCallback((runRid: string, url: string) => {
    setBoards((prev) => {
      const next: Record<string, BoardState> = { ...prev };
      for (const name of Object.keys(next)) {
        const recs = next[name].records;
        if (recs.some((x) => x.run_rid === runRid && !x.workbook_url)) {
          const updated = recs.map((x) =>
            x.run_rid === runRid ? { ...x, workbook_url: url } : x,
          );
          boardCache.set(name, updated);
          next[name] = { ...next[name], records: updated };
        }
      }
      return next;
    });
  }, []);

  const openLap = async (r: LapRecord, key: string) => {
    // Already has a workbook — just open it (fast; no server round-trip).
    if (r.workbook_url) {
      window.open(r.workbook_url, "_blank", "noopener");
      return;
    }
    // Otherwise create it, then open it and flip the button to "Workbook".
    setOpening(key);
    setOpenErr(null);
    try {
      const { url } = await api.openLap(r);
      window.open(url, "_blank", "noopener");
      rememberWorkbook(r.run_rid, url);
    } catch (e) {
      setOpenErr(e instanceof Error ? e.message : String(e));
    } finally {
      setOpening(null);
    }
  };

  return (
    <div className="view view--lb">
      <div className="view-head">
        <div className="view-title">Leaderboards</div>
        <div className="view-head-actions">
          <div className="toggle-row" onClick={() => setBestPerDriver((v) => !v)}>
            <Switch on={bestPerDriver} onChange={setBestPerDriver} />
            <div className="toggle-label">
              <span className="t">Best per driver</span>
              <span className="d">One row per driver</span>
            </div>
          </div>
          <button className="btn btn--ghost" onClick={() => loadAll(false)} disabled={anyLoading}>
            {anyLoading ? <span className="spinner" /> : <IconRefresh />} Refresh
          </button>
        </div>
      </div>

      {openErr && <div style={{ marginBottom: 14 }}><Banner>{openErr}</Banner></div>}

      {presets.length === 0 ? (
        <Banner intent="info">
          No race scenarios configured. Add <code>[[launch.preset]]</code> entries in <code>config.toml</code>.
        </Banner>
      ) : (
        <div className="grid cols-5 lb-grid">
          {presets.map((p) => {
            const state = boards[p.name];
            return (
              <Board
                key={p.name}
                preset={p}
                records={deriveRows(state?.records ?? [], bestPerDriver)}
                loading={state?.loading ?? true}
                err={state?.err ?? null}
                opening={opening}
                onOpen={openLap}
              />
            );
          })}
        </div>
      )}
    </div>
  );
}
