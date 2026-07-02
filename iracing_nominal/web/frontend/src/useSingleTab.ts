import { useCallback, useEffect, useRef, useState } from "react";
import { createElection, newId, CHANNEL_NAME, type Election, type TabRole } from "./tabElection";

export type { TabRole };

// React binding around the tab-election protocol (see tabElection.ts): owns the
// BroadcastChannel + window lifecycle and exposes the current role plus a
// take-over action for the duplicate-tab screen.
export function useSingleTab(): { role: TabRole; takeOver: () => void } {
  const [role, setRole] = useState<TabRole>("pending");
  const electionRef = useRef<Election | null>(null);

  useEffect(() => {
    // Degrade gracefully on browsers without BroadcastChannel: just run as the
    // (only) primary rather than locking the user out.
    if (typeof BroadcastChannel === "undefined") {
      setRole("primary");
      return;
    }

    const channel = new BroadcastChannel(CHANNEL_NAME);
    const election = createElection(channel, newId(), (r) => {
      // Surfaced for debugging — `window.__tabRole` and the console line make it
      // easy to confirm which tab is live without instrumentation.
      (window as unknown as { __tabRole?: TabRole }).__tabRole = r;
      // eslint-disable-next-line no-console
      console.info(`[single-tab] ${location.origin} → ${r}`);
      setRole(r);
    });
    electionRef.current = election;

    window.addEventListener("pagehide", election.sayBye);
    return () => {
      election.sayBye();
      window.removeEventListener("pagehide", election.sayBye);
      election.dispose();
      electionRef.current = null;
    };
  }, []);

  // The protocol promotes this tab in place (no reload needed) once the current
  // primary steps down.
  const takeOver = useCallback(() => electionRef.current?.requestTakeOver(), []);

  return { role, takeOver };
}
