// Shared presentational primitives for the Gotham console.
import React from "react";
import { IconAlert } from "./icons";

type Intent = "ok" | "bad" | "warn" | "idle" | "acc";

/* -- Panel ----------------------------------------------------------------- */
export function Panel({
  title,
  actions,
  flush,
  children,
  style,
}: {
  title?: React.ReactNode;
  actions?: React.ReactNode;
  flush?: boolean;
  children: React.ReactNode;
  style?: React.CSSProperties;
}) {
  return (
    <section className="panel" style={style}>
      {title && (
        <header className="panel-head">
          <span className="micro">{title}</span>
          {actions && <div className="panel-head-actions">{actions}</div>}
        </header>
      )}
      <div className={"panel-body" + (flush ? " panel-body--flush" : "")}>{children}</div>
    </section>
  );
}

/* -- Pill (status) --------------------------------------------------------- */
export function Pill({
  intent = "idle",
  live,
  children,
}: {
  intent?: Intent;
  live?: boolean;
  children: React.ReactNode;
}) {
  return (
    <span className={`pill pill--${intent}`}>
      <span className={"dot" + (live ? " dot--live" : "")} />
      {children}
    </span>
  );
}

/* -- Stat tile ------------------------------------------------------------- */
export function Stat({
  label,
  value,
  unit,
  sub,
  muted,
}: {
  label: string;
  value: React.ReactNode;
  unit?: string;
  sub?: React.ReactNode;
  muted?: boolean;
}) {
  return (
    <div className="stat">
      <div className="stat-label micro">{label}</div>
      <div className={"stat-value" + (muted ? " is-muted" : "")}>
        {value}
        {unit && <span className="unit">{unit}</span>}
      </div>
      {sub != null && <div className="stat-sub">{sub}</div>}
    </div>
  );
}

/* -- Switch ---------------------------------------------------------------- */
export function Switch({
  on,
  onChange,
  disabled,
}: {
  on: boolean;
  onChange: (next: boolean) => void;
  disabled?: boolean;
}) {
  return (
    <span
      role="switch"
      aria-checked={on}
      className={"switch" + (on ? " is-on" : "") + (disabled ? " is-disabled" : "")}
      onClick={(e) => {
        e.stopPropagation();
        if (!disabled) onChange(!on);
      }}
    />
  );
}

/* -- Banner ---------------------------------------------------------------- */
export function Banner({
  intent = "bad",
  children,
}: {
  intent?: "bad" | "info";
  children: React.ReactNode;
}) {
  return (
    <div className={"banner" + (intent === "info" ? " banner--info" : "")}>
      <IconAlert />
      <span>{children}</span>
    </div>
  );
}

/* -- Empty state ----------------------------------------------------------- */
export function Empty({
  icon,
  title,
  sub,
}: {
  icon?: React.ReactNode;
  title: string;
  sub?: string;
}) {
  return (
    <div className="empty">
      {icon}
      <div className="e-title">{title}</div>
      {sub && <div className="e-sub">{sub}</div>}
    </div>
  );
}

/* -- Key/Value row --------------------------------------------------------- */
export function KV({ k, v, muted }: { k: string; v: React.ReactNode; muted?: boolean }) {
  return (
    <div className="kv-row">
      <span className="kv-k">{k}</span>
      <span className={"kv-v" + (muted ? " is-muted" : "")}>{v}</span>
    </div>
  );
}
