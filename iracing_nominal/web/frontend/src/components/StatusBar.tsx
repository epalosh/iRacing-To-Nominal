// Top status bar: brand, three-tier connection state.
import type { StatusData } from "../types";
import { Pill } from "./primitives";

export function BrandMark({ size = 18 }: { size?: number }) {
  return (
    <svg className="brand-mark" width={size} height={size} viewBox="0 0 24 24" fill="currentColor">
      <rect x="0" y="15" width="4" height="8" />
      <rect x="6" y="11" width="4" height="12" />
      <rect x="12" y="6" width="4" height="17" />
      <rect x="18" y="0" width="4" height="23" />
    </svg>
  );
}

export function StatusBar({
  linked,
  status,
}: {
  linked: boolean;
  status: StatusData | null;
}) {
  const sim = !!status?.connected;
  const run = !!status?.run_active;

  return (
    <header className="topbar">
      <div className="brand">
        <BrandMark size={24} />
        <div className="brand-text">
          <span className="brand-name">IRACING · NOMINAL</span>
          <span className="brand-sub">Telemetry Control</span>
        </div>
      </div>

      <div className="topbar-spacer" />

      <div className="topbar-status">
        <Pill intent={linked ? "ok" : "bad"}>{linked ? "Link" : "Offline"}</Pill>
        <Pill intent={sim ? "ok" : "idle"}>{sim ? "Sim" : "No Sim"}</Pill>
        <Pill intent={run ? "ok" : "idle"} live={run}>
          {run ? "Streaming" : "Standby"}
        </Pill>
      </div>
    </header>
  );
}
