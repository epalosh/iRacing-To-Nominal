// Application shell. The app opens straight on the live console (dashboard) once
// bootstrap loads. Launching a race from the dashboard shows a full-screen launch
// loader that hands back to the console when the run goes live. The driver is set
// from the dashboard (or the fallback prompt when the engine asks "who is
// racing?"). Bootstrap is fetched once; live state streams over the WebSocket.
import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api } from "./api";
import type { Bootstrap, EventMeta, Preset } from "./types";
import { useEngineStream } from "./useEngineStream";
import { StatusBar, BrandMark } from "./components/StatusBar";
import { NavRail, pathToView, viewToPath, type ViewId } from "./components/NavRail";
import { Console } from "./components/Console";
import { DriverDialog } from "./components/DriverDialog";
import { LaunchScreen } from "./components/LaunchScreen";
import { Banner } from "./components/primitives";
import { OverviewView } from "./views/OverviewView";
import { ChannelsView } from "./views/ChannelsView";
import { LeaderboardsView } from "./views/LeaderboardsView";
import { useSingleTab } from "./useSingleTab";
import { DuplicateTab } from "./components/DuplicateTab";

const DRIVER_KEY = "iracing.driver";

function BootScreen({ children }: { children: React.ReactNode }) {
  return (
    <div
      style={{
        minHeight: "100vh", display: "flex", flexDirection: "column",
        alignItems: "center", justifyContent: "center", gap: 18,
        background: "var(--bg-app)",
      }}
    >
      <BrandMark size={46} />
      {children}
    </div>
  );
}

function presetSpecs(p: Preset | null): { k: string; v: string }[] {
  if (!p) return [];
  const s: { k: string; v: string }[] = [];
  if (p.car) s.push({ k: "Car", v: p.car });
  if (p.track) s.push({ k: "Track", v: p.track });
  if (p.config) s.push({ k: "Layout", v: p.config });
  return s;
}

// The live console: streams engine state over the WebSocket and fetches the
// bootstrap. Only ever mounted in the primary tab (see App), so the engine is
// never driven by two consoles at once.
function Dashboard() {
  const {
    connected, status, logs, driverRequest, launchProgress,
    dismissDriverRequest, clearLaunch,
  } = useEngineStream();
  const [boot, setBoot] = useState<Bootstrap | null>(null);
  const [bootErr, setBootErr] = useState<string | null>(null);

  // Nav is URL-driven: each tab is a real path (see NavRail). Seed from the current
  // URL so deep links land on the right page; keep it in sync with back/forward.
  const [view, setView] = useState<ViewId>(() => pathToView(window.location.pathname));
  const navigate = useCallback((id: ViewId) => {
    if (window.location.pathname !== viewToPath(id)) {
      window.history.pushState(null, "", viewToPath(id));
    }
    setView(id);
  }, []);
  useEffect(() => {
    // Normalize the entry URL to a canonical page path (e.g. "/" -> "/dashboard").
    window.history.replaceState(null, "", viewToPath(pathToView(window.location.pathname)));
    const onPop = () => setView(pathToView(window.location.pathname));
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
  }, []);

  const [driver, setDriver] = useState<string>(() => localStorage.getItem(DRIVER_KEY) || "");
  // Event/session tags stamped on every recorded lap. Seeded from bootstrap (which
  // reflects config.toml / the last saved value); edits hot-reload the live run.
  const [eventMeta, setEventMeta] = useState<EventMeta>({ name: "", session: "", outing: "" });
  // Known drivers for the autocomplete: the roster from the API, with the current
  // driver folded in so it is always selectable even before the first session.
  const people = useMemo(() => {
    const list = boot?.drivers ?? [];
    return driver && !list.some((d) => d.toLowerCase() === driver.toLowerCase())
      ? [driver, ...list]
      : list;
  }, [boot, driver]);
  // The preset currently being launched (non-null => show the launch loader over
  // the dashboard). Null the rest of the time, so the console is what you see.
  const [launching, setLaunching] = useState<Preset | null>(null);
  const [launchNonce, setLaunchNonce] = useState(0); // remounts LaunchScreen per attempt
  const answeredRef = useRef(false); // dedupe the auto driver-answer per request
  // Arms the launching -> console hand-off. "fresh": advance as soon as a run is
  // live. "wait-drop": a run was already live at launch (re-launch), so wait for it
  // to end before arming, otherwise we'd jump on the *previous* session.
  const armRef = useRef<null | "fresh" | "wait-drop">(null);

  const loadBootstrap = () => {
    setBootErr(null);
    api.bootstrap().then((b) => {
      setBoot(b);
      if (b.event) setEventMeta(b.event); // seed the event/session tag fields
    }).catch((e) =>
      setBootErr(e instanceof Error ? e.message : String(e))
    );
  };
  useEffect(loadBootstrap, []);

  // Auto-answer the engine's "who is racing?" prompt with the current driver, so
  // launching is seamless (the engine blocks streaming until it's answered).
  useEffect(() => {
    if (!driverRequest) {
      answeredRef.current = false;
      return;
    }
    if (driver && !answeredRef.current) {
      answeredRef.current = true;
      api.answerDriver(driver)
        .then(dismissDriverRequest)
        .catch(() => { answeredRef.current = false; });
    }
  }, [driverRequest, driver, dismissDriverRequest]);

  // Launch loader -> console hand-off, gated on this attempt's own session going
  // live (see armRef). A short beat lets the "live" state show first.
  useEffect(() => {
    if (!launching) return;
    if (armRef.current === "wait-drop") {
      // A prior run was live; once it ends, arm for the new session.
      if (!status?.run_active) armRef.current = "fresh";
      return;
    }
    if (armRef.current === "fresh" && status?.run_active) {
      const t = window.setTimeout(() => {
        armRef.current = null;
        setLaunching(null);
      }, 900);
      return () => window.clearTimeout(t);
    }
  }, [status?.run_active, launching]);

  // -- handlers --
  const rememberDriver = (name: string) => {
    setDriver(name);
    try { localStorage.setItem(DRIVER_KEY, name); } catch { /* ignore */ }
    // Persist to the server roster too, so a picked/added name is remembered for
    // future sessions even if this one never goes live or sets a valid lap.
    if (name.trim()) api.remember(name.trim()).catch(() => { /* best-effort */ });
  };

  // Driver switched from the live dashboard top bar. Remembers the name for future
  // sessions AND hot-swaps it on the active run so the current session's remaining
  // laps are attributed to the new driver (the backend no-ops if no run is live).
  const onChangeDriver = (name: string) => {
    const n = name.trim();
    if (!n) return;
    rememberDriver(n);
    api.renameDriver(n).catch(() => { /* best-effort; local state already updated */ });
  };

  // Event/session tags edited from the dashboard. Updates local state immediately
  // (so the fields stay responsive) and hot-reloads the backend, which applies the
  // tags to the live run's next lap and persists them for future sessions.
  const onChangeEvent = (next: EventMeta) => {
    setEventMeta(next);
    api.setEvent(next.name, next.session, next.outing).catch(() => { /* best-effort */ });
  };

  const startLaunch = (presetName: string) => {
    const preset = boot?.launch.presets.find((p) => p.name === presetName) || null;
    if (!preset) return;
    setLaunching(preset);
    setLaunchNonce((n) => n + 1);
    clearLaunch();
    // If a run is already live (re-launch), wait for it to end before arming, so we
    // hand off on the *new* session, not the one being torn down.
    armRef.current = status?.run_active ? "wait-drop" : "fresh";
    api.launch(presetName).catch((e) => {
      // Real in-flow failures surface via the launcher's own error events; this
      // catches only the rare immediate reject (launch disabled / unknown preset).
      console.error("launch request failed", e);
    });
  };

  // Abort an in-flight launch: signal the backend to stop driving iRacing, drop
  // the loader, and return to the dashboard.
  const cancelLaunch = () => {
    armRef.current = null;
    api.cancelLaunch().catch((e) => console.error("cancel failed", e));
    clearLaunch();
    setLaunching(null);
  };

  if (bootErr) {
    return (
      <BootScreen>
        <div style={{ maxWidth: 420 }}>
          <Banner>{bootErr}</Banner>
          <button className="btn btn--ghost mt" onClick={loadBootstrap} style={{ marginTop: 14 }}>
            Retry
          </button>
        </div>
      </BootScreen>
    );
  }

  if (!boot) {
    return (
      <BootScreen>
        <span className="spinner" style={{ width: 20, height: 20 }} />
        <div className="micro" style={{ color: "var(--t2)" }}>Connecting to engine…</div>
      </BootScreen>
    );
  }

  // Launching a race shows the full-screen launch loader until the run goes live
  // (or the user cancels), then hands back to the console.
  if (launching) {
    return (
      <LaunchScreen
        key={launchNonce}
        sessionName={launching.name || launchProgress?.preset || "Race session"}
        specs={presetSpecs(launching)}
        driver={driver}
        launch={launchProgress}
        status={status}
        driverRequest={driverRequest}
        onCancel={cancelLaunch}
        onEnterConsole={() => { armRef.current = null; setLaunching(null); }}
        onRetry={() => startLaunch(launching.name)}
      />
    );
  }

  // -- live console (the default surface) --
  return (
    <div className="shell">
      <StatusBar linked={connected} status={status} />
      <div className="body">
        <NavRail active={view} onSelect={navigate} />
        <div className="workspace">
          <main className="main">
            {view === "overview" && (
              <OverviewView
                status={status}
                bootstrap={boot}
                onLaunch={startLaunch}
                driver={driver}
                people={people}
                onChangeDriver={onChangeDriver}
              />
            )}
            {view === "channels" && (
              <ChannelsView
                bootstrap={boot}
                event={eventMeta}
                onChangeEvent={onChangeEvent}
              />
            )}
            {view === "leaderboards" && <LeaderboardsView bootstrap={boot} />}
          </main>
          <Console logs={logs} linked={connected} />
        </div>
      </div>

      {/* Fallback prompt: only if we never captured a name up front. */}
      {driverRequest && !driver && (
        <DriverDialog
          request={driverRequest}
          busy={false}
          onSubmit={(name) => {
            setDriver(name);
            try { localStorage.setItem(DRIVER_KEY, name); } catch { /* ignore */ }
            api.answerDriver(name).then(dismissDriverRequest);
          }}
        />
      )}
    </div>
  );
}

// Top-level shell: elect a single active tab, then mount the live console only
// in that tab. Extra tabs (e.g. a second one opened by the desktop shortcut)
// get a gentle take-over screen instead of a competing console.
export function App() {
  const { role, takeOver } = useSingleTab();

  if (role === "duplicate") {
    return <DuplicateTab onUseThisTab={takeOver} />;
  }
  if (role === "pending") {
    // Brief: just the election grace window. Show the brand so there's no flash
    // before the console's own boot screen takes over.
    return <BootScreen>{null}</BootScreen>;
  }
  return <Dashboard />;
}
