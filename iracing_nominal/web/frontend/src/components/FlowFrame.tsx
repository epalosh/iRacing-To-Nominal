// Shared chrome for the pre-console onboarding flow (landing / session / launch).
// A slim brand bar with a three-stage progress indicator and a centered stage —
// same monochrome, dense language as the live console.
import React from "react";
import { BrandMark } from "./StatusBar";

const STAGES = ["Driver", "Session", "Launch"];

export function FlowSteps({ active }: { active: number }) {
  return (
    <ol className="flow-steps">
      {STAGES.map((label, i) => {
        const state = i < active ? "done" : i === active ? "active" : "todo";
        return (
          <li key={label} className={`flow-step is-${state}`}>
            <span className="fs-index">{i < active ? "✓" : i + 1}</span>
            <span className="fs-label">{label}</span>
            {i < STAGES.length - 1 && <span className="fs-sep" />}
          </li>
        );
      })}
    </ol>
  );
}

export function FlowFrame({
  step,
  aside,
  children,
}: {
  step: number;
  aside?: React.ReactNode;
  children: React.ReactNode;
}) {
  return (
    <div className="flow">
      <header className="flow-bar">
        <div className="brand">
          <BrandMark size={20} />
          <div className="brand-text">
            <span className="brand-name">IRACING · NOMINAL</span>
            <span className="brand-sub">Telemetry Control</span>
          </div>
        </div>
        <div className="topbar-spacer" />
        <FlowSteps active={step} />
        {aside && <div className="flow-bar-aside">{aside}</div>}
      </header>
      <main className="flow-main">{children}</main>
    </div>
  );
}
