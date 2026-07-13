// Image-forward, launchable race-session card. Shared by the live dashboard
// (Overview) and the onboarding session picker so both surfaces look identical.
import { useState } from "react";
import type { Session } from "../sessions";
import { IconPlay } from "./icons";

/* car photo / track map with a labeled fallback slot.
   `map` images (track layouts) are letterboxed (contain); photos fill (cover). */
export function AssetImg({ src, label, map }: { src?: string; label: string; map?: boolean }) {
  const [ok, setOk] = useState(true);
  const show = !!src && ok;
  return (
    <div className={"race-img" + (map ? " race-img--map" : "") + (show ? "" : " is-empty")}>
      {show ? (
        <img src={src} alt={label} loading="lazy" onError={() => setOk(false)} />
      ) : (
        <span className="race-img-ph">{label}</span>
      )}
    </div>
  );
}

export function SessionCard({
  s,
  onLaunch,
  ctaLabel = "Race",
  busy = false,
  locked = false,
}: {
  s: Session;
  onLaunch: (preset: string) => void;
  ctaLabel?: string;
  busy?: boolean;
  // A session is already running (iRacing connected) — grey the card out and
  // block launching until it's closed. Default false (e.g. the onboarding picker).
  locked?: boolean;
}) {
  const ready = s.status === "ready";
  const badge = !ready ? (
    <span className="tag">Coming soon</span>
  ) : s.difficulty ? (
    <span className={"tag tag--" + s.difficulty}>{s.difficulty}</span>
  ) : (
    <span className="tag tag--acc">{s.discipline}</span>
  );
  return (
    <div className={"race-card" + (ready ? "" : " is-soon") + (locked ? " is-locked" : "")}>
      <div className="race-field">
        <div className="race-label-row">
          <span className="race-label micro">Car</span>
          {badge}
        </div>
        {s.car && <div className="race-cap">{s.car}</div>}
        <AssetImg src={s.carImg} label={s.car || "Car TBD"} />
      </div>

      <div className="race-field">
        <div className="race-label micro">Track</div>
        {s.track && <div className="race-cap">{s.track}</div>}
        <AssetImg src={s.trackImg} label={s.track || "Track TBD"} map />
        {s.layout && (
          <div className="race-layout">
            <span className="rl-k">Layout</span>
            <span className="rl-v">{s.layout}</span>
          </div>
        )}
      </div>

      <div className="race-foot">
        {ready ? (
          <button
            className="btn btn--primary race-launch"
            disabled={busy || locked}
            onClick={() => s.preset && onLaunch(s.preset)}
          >
            {busy ? <span className="spinner" /> : <IconPlay />} {ctaLabel}
          </button>
        ) : (
          <button className="btn race-launch" disabled>
            Coming soon
          </button>
        )}
      </div>
    </div>
  );
}
