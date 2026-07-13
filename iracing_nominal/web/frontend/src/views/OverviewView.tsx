// Dashboard: race-session launch is the primary surface. Operational state and
// data-pipeline health live in a compact status box alongside it.
// Telemetry *analysis* lives in Nominal — this is the control + status surface.
import type { Bootstrap, StatusData } from "../types";
import { fmtInt, fmtLaptime, VIDEO_LABELS } from "../format";
import { buildSessions } from "../sessions";
import { SessionCard } from "../components/SessionCard";
import { DriverSelect } from "../components/DriverSelect";
import { Banner, Panel } from "../components/primitives";

type SrowIntent = "ok" | "warn" | "bad" | "";

function videoIntent(s: string): SrowIntent {
  if (s === "streaming") return "ok";
  if (s === "error") return "bad";
  return "";
}

/* -- compact status-box rows ----------------------------------------------- */
function StatusRow({ name, value, intent }: { name: string; value: string; intent: SrowIntent }) {
  return (
    <div className={"srow" + (intent ? ` is-${intent}` : "")}>
      <span className="srow-dot" />
      <span className="srow-name">{name}</span>
      <span className={"srow-val" + (intent ? "" : " is-muted")}>{value}</span>
    </div>
  );
}

function MetricRow({ name, value, unit, muted }: { name: string; value: string; unit?: string; muted?: boolean }) {
  return (
    <div className="metric">
      <span className="metric-k">{name}</span>
      <span className={"metric-v" + (muted ? " is-muted" : "")}>
        {value}
        {unit && <span className="unit">{unit}</span>}
      </span>
    </div>
  );
}

export function OverviewView({
  status,
  bootstrap,
  onLaunch,
  driver,
  people,
  onChangeDriver,
}: {
  status: StatusData | null;
  bootstrap: Bootstrap;
  onLaunch: (preset: string) => void;
  driver: string;
  people: string[];
  onChangeDriver: (name: string) => void;
}) {
  const sim = !!status?.connected;
  const run = !!status?.run_active;
  // A live iRacing session (sim connected, or a run already streaming) locks the
  // quick-start cards: a new session can't begin until the current one is closed.
  const locked = sim || run;

  // Same five-session slate as the onboarding picker (real presets first, then
  // "coming soon" placeholders). Launching hands off to the full-screen loader.
  const sessions = buildSessions(bootstrap.launch.enabled ? bootstrap.launch.presets : []);

  return (
    <div className="view view--dash">
      {/* -- top band: driver (primary anchor) + live status alongside it -- */}
      <div className="grid cols-hero-aside">
        <Panel title="Driver">
          <DriverSelect driver={driver} people={people} onChange={onChangeDriver} variant="hero" />
        </Panel>

        <Panel title="Live Status">
          <div className="status-2col">
            <div className="status-col">
              <div className="status-sub micro">Connection</div>
              <div className="status-group">
                <StatusRow name="Sim Link" value={sim ? "Connected" : "No sim"} intent={sim ? "ok" : ""} />
                <StatusRow name="Nominal Run" value={run ? "Streaming" : "Standby"} intent={run ? "ok" : ""} />
              </div>

              <div className="status-sub micro">Pipeline</div>
              <div className="status-group">
                <StatusRow name="Telemetry" value={run ? "Streaming ~60 Hz" : sim ? "Armed" : "Idle"} intent={run ? "ok" : ""} />
                <StatusRow
                  name="Live video"
                  value={status?.video_enabled ? VIDEO_LABELS[status.video_status] ?? status.video_status : "Disabled"}
                  intent={status?.video_enabled ? videoIntent(status.video_status) : ""}
                />
              </div>
            </div>

            <div className="status-col">
              <div className="status-sub micro">Throughput</div>
              <div className="status-group">
                <MetricRow name="Rate" value={run ? fmtInt(Math.round(status?.points_per_sec ?? 0)) : "—"} unit={run ? "pts/s" : undefined} muted={!run} />
                <MetricRow name="Points streamed" value={run ? fmtInt(status?.run_points ?? 0) : "—"} muted={!run} />
                <MetricRow name="Last lap" value={fmtLaptime(status?.last_lap_time)} muted={status?.last_lap_time == null} />
              </div>
            </div>
          </div>
        </Panel>
      </div>

      {/* -- below: race sessions, each its own standalone card -- */}
      <div className="race-section">
        {!bootstrap.launch.enabled ? (
          <Banner intent="info">
            Launch is disabled. Set <code>[launch].enabled = true</code> and add presets in <code>config.toml</code>.
          </Banner>
        ) : (
          <>
            {locked && (
              <div style={{ marginBottom: 14 }}>
                <Banner intent="info">
                  An iRacing session is running. Close the current session to start a new one.
                </Banner>
              </div>
            )}
            <div className={"race-grid" + (locked ? " is-locked" : "")}>
              {sessions.map((s) => (
                <SessionCard key={s.id} s={s} onLaunch={onLaunch} locked={locked} />
              ))}
            </div>
          </>
        )}
      </div>
    </div>
  );
}
