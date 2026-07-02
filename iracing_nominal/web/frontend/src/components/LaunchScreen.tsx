// Full-screen launch loader. Deliberately minimal: the session being launched,
// the progress steps, and the actions (incl. a real Cancel that aborts the
// backend automation). It never blocks — telemetry keeps flowing underneath.
import type { DriverRequest, LaunchProgress, StatusData } from "../types";
import { FlowFrame } from "./FlowFrame";
import { IconAlert, IconBroadcast, IconCheck } from "./icons";

interface StepDef {
  key: string;
  label: string;
}

const STEPS: StepDef[] = [
  { key: "init", label: "Initialize" },
  { key: "ui", label: "Launch iRacing" },
  { key: "config", label: "Configure session" },
  { key: "track", label: "Load track" },
  { key: "live", label: "Go live" },
];

export function LaunchScreen({
  sessionName,
  specs,
  driver,
  launch,
  status,
  driverRequest,
  onCancel,
  onEnterConsole,
  onRetry,
}: {
  sessionName: string;
  specs: { k: string; v: string }[];
  driver: string;
  launch: LaunchProgress | null;
  status: StatusData | null;
  driverRequest: DriverRequest | null;
  onCancel: () => void;
  onEnterConsole: () => void;
  onRetry: () => void;
}) {
  const phase = launch?.phase;
  const cancelled = phase === "cancelled";
  const errored = !cancelled && (phase === "error" || launch?.ok === false);
  const manual = phase === "manual";
  const live = !!status?.run_active;

  // The car has reached the sim once the engine connects (or asks who's racing).
  // Latch it so the brief "identifying driver" window stays visible.
  const connected = !!status?.connected || live || !!driverRequest;

  // map signals -> the step currently in progress (monotonic-ish; the steps
  // themselves only ever move forward in practice)
  let phaseIndex = 0;
  if (phase === "ui_starting" || phase === "ui_ready") phaseIndex = 1;
  if (phase === "recipe") phaseIndex = 2;
  if (phase === "launched" || manual) phaseIndex = 3;
  if (connected && !live) phaseIndex = 4;
  if (live) phaseIndex = 5;

  // live detail shown only on the active step
  const activeNote = (() => {
    if (live) return "Streaming to Nominal.";
    if (cancelled) return "Launch cancelled.";
    if (errored) return launch?.message || "Launch failed.";
    if (phase === "recipe" && launch?.total) {
      return `Step ${launch.step}/${launch.total} — ${launch.message}`;
    }
    return launch?.message ?? "";
  })();

  const stopped = errored || cancelled;
  const showProceed = !stopped && !live && (manual || phaseIndex >= 3);

  return (
    <FlowFrame step={2}>
      <div className="launch">
        {/* session */}
        <div className="launch-head">
          <h1 className="launch-title">{sessionName}</h1>
          <div className={"launch-state" + (live ? " is-live" : stopped ? " is-bad" : "")}>
            {live ? (
              <><IconBroadcast /> Live</>
            ) : errored ? (
              <><IconAlert /> Failed</>
            ) : cancelled ? (
              "Cancelled"
            ) : (
              <><span className="spinner" /> Working</>
            )}
          </div>
        </div>

        <div className="launch-context">
          <div className="lx-cell">
            <span className="lx-k">Driver</span>
            <span className="lx-v">{driver || "—"}</span>
          </div>
          {specs.map((s) => (
            <div className="lx-cell" key={s.k}>
              <span className="lx-k">{s.k}</span>
              <span className="lx-v">{s.v}</span>
            </div>
          ))}
        </div>

        {/* progress */}
        <ol className="steps">
          {STEPS.map((st, i) => {
            const state = stopped && i === phaseIndex
              ? "error"
              : i < phaseIndex
                ? "done"
                : i === phaseIndex
                  ? "active"
                  : "todo";
            return (
              <li key={st.key} className={`step is-${state}`}>
                <span className="step-mark">
                  {state === "done" ? (
                    <IconCheck />
                  ) : state === "active" ? (
                    <span className="spinner" />
                  ) : state === "error" ? (
                    <IconAlert />
                  ) : (
                    <span className="step-dot" />
                  )}
                </span>
                <span className="step-body">
                  <span className="step-label">{st.label}</span>
                  {(state === "active" || state === "error") && activeNote && (
                    <span className="step-note">{activeNote}</span>
                  )}
                </span>
              </li>
            );
          })}
        </ol>

        {/* actions */}
        {!live && (
          <div className="launch-actions">
            <button className={"btn" + (stopped ? "" : " btn--danger")} onClick={onCancel}>
              {stopped ? "← Back to sessions" : "Cancel"}
            </button>
            <span className="topbar-spacer" />
            {errored && (
              <button className="btn btn--primary" onClick={onRetry}>
                Try again
              </button>
            )}
            {showProceed && (
              <button className="btn" onClick={onEnterConsole}>
                Proceed to dashboard →
              </button>
            )}
          </div>
        )}
      </div>
    </FlowFrame>
  );
}
