// Shown when the dashboard is already open in another tab. The app drives a
// single background engine, so a second live console is never what you want —
// this screen gently sends you back to the original tab, with an escape hatch
// to claim the console here if that tab is stale.
import { BrandMark } from "./StatusBar";

export function DuplicateTab({ onUseThisTab }: { onUseThisTab: () => void }) {
  return (
    <div
      style={{
        minHeight: "100vh", display: "flex", flexDirection: "column",
        alignItems: "center", justifyContent: "center", gap: 18,
        background: "var(--bg-app)",
      }}
    >
      <BrandMark size={46} />
      <div style={{ maxWidth: 340, textAlign: "center" }}>
        <div style={{ fontSize: 15, fontWeight: 600, color: "var(--t0)", marginBottom: 8 }}>
          Already open in another tab
        </div>
        <p style={{ fontSize: 12.5, color: "var(--t2)", lineHeight: 1.55, margin: 0 }}>
          The control console is running in another tab. To keep a single live
          view of the engine, close this tab and switch back to it.
        </p>
        <button className="btn btn--ghost" onClick={onUseThisTab} style={{ marginTop: 18 }}>
          Use this tab instead
        </button>
        <div style={{ fontSize: 11, color: "var(--t3)", marginTop: 8 }}>
          Takes over the console here — use if the other tab is gone.
        </div>
      </div>
    </div>
  );
}
