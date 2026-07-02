// Single-active-tab election protocol — DOM- and React-free so it can be unit
// tested under Node. useSingleTab wraps this with React state + window wiring.
//
// The app is a background server reached by a bookmarked URL / desktop shortcut,
// so it's easy to end up with several tabs all driving the same engine. Tabs
// elect one "primary" over a BroadcastChannel; extra tabs become "duplicate" and
// the UI shows a take-over screen instead of a second live console.
//
// Heartbeat model (robust to races and crashes, unlike a one-shot handshake):
//   • a new tab pings, then listens for a grace window;
//   • if it hears a primary's heartbeat it stands down as a duplicate;
//   • if it hears nothing it promotes itself and starts a steady heartbeat;
//   • the primary answers pings immediately so newcomers detect it fast;
//   • two primaries (a simultaneous-open race) self-heal — the larger id yields;
//   • a duplicate that stops hearing heartbeats (primary closed/crashed) re-runs
//     the election and promotes itself, so you're never trapped on a dead tab;
//   • "take-over" lets a duplicate explicitly claim the console.

export type TabRole = "pending" | "primary" | "duplicate";

export const CHANNEL_NAME = "irn-dashboard";

type Msg = { t: "ping" | "beat" | "bye" | "take-over"; id: string };

export interface ElectionTimings {
  graceMs?: number; // listen window before claiming when no primary answers
  heartbeatMs?: number; // primary's heartbeat interval
  deadMs?: number; // silence after which a duplicate considers the primary gone
}

// A BroadcastChannel, narrowed to what the election needs — so the protocol can
// run under Node (where BroadcastChannel exists but the DOM lib type doesn't).
export interface ChannelLike {
  postMessage(msg: unknown): void;
  close(): void;
  // `ev` is `any` so a real (DOM) BroadcastChannel — whose handler is typed with
  // MessageEvent — is assignable here without dragging in the DOM lib. We only
  // ever read `ev.data`.
  onmessage: ((ev: any) => void) | null;
}

export interface Election {
  /** Announce a take-over so the current primary steps down, then claim. */
  requestTakeOver(): void;
  /** Send the parting "bye" if we're the primary (call on tab close). */
  sayBye(): void;
  dispose(): void;
}

export function newId(): string {
  const c = globalThis.crypto;
  if (c?.randomUUID) return c.randomUUID();
  return `${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

export function createElection(
  channel: ChannelLike,
  id: string,
  onRole: (role: TabRole) => void,
  timings: ElectionTimings = {},
): Election {
  const graceMs = timings.graceMs ?? 250;
  const heartbeatMs = timings.heartbeatMs ?? 1200;
  const deadMs = timings.deadMs ?? 4000;

  let role: TabRole = "pending";
  let lastBeat = 0; // Date.now() of the most recent peer heartbeat
  let beatTimer: ReturnType<typeof setInterval> | undefined;
  let graceTimer: ReturnType<typeof setTimeout> | undefined;
  let watchTimer: ReturnType<typeof setInterval> | undefined;

  const post = (t: Msg["t"]) => channel.postMessage({ t, id } satisfies Msg);
  const setRole = (r: TabRole) => {
    if (r !== role) {
      role = r;
      onRole(r);
    }
  };
  const stopBeat = () => {
    clearInterval(beatTimer);
    beatTimer = undefined;
  };
  const stopWatch = () => {
    clearInterval(watchTimer);
    watchTimer = undefined;
  };

  const becomePrimary = () => {
    setRole("primary");
    stopWatch();
    post("beat"); // assert presence immediately
    stopBeat();
    beatTimer = setInterval(() => post("beat"), heartbeatMs);
  };

  const becomeDuplicate = () => {
    stopBeat();
    setRole("duplicate");
    lastBeat = Date.now();
    if (!watchTimer) {
      // Promote ourselves if the primary's heartbeat goes silent. Check well
      // inside deadMs so promotion isn't delayed by a full interval.
      watchTimer = setInterval(() => {
        if (Date.now() - lastBeat > deadMs) startElection();
      }, Math.max(100, Math.floor(heartbeatMs / 2)));
    }
  };

  const startElection = () => {
    setRole("pending");
    stopBeat();
    stopWatch();
    lastBeat = 0;
    post("ping");
    clearTimeout(graceTimer);
    graceTimer = setTimeout(() => {
      if (role === "pending") becomePrimary();
    }, graceMs);
  };

  channel.onmessage = (ev) => {
    const m = ev?.data as Msg | null;
    if (!m || m.id === id) return;
    switch (m.t) {
      case "ping": // a newcomer is probing — answer at once if we're live
        if (role === "primary") post("beat");
        break;
      case "beat":
        lastBeat = Date.now();
        if (role === "primary") {
          if (id > m.id) becomeDuplicate(); // split brain: larger id yields
        } else {
          becomeDuplicate();
        }
        break;
      case "bye": // the active tab is leaving — re-elect promptly
        if (role !== "primary") startElection();
        break;
      case "take-over": // a duplicate is claiming the console
        if (role === "primary") becomeDuplicate();
        break;
    }
  };

  startElection();

  return {
    requestTakeOver: () => {
      post("take-over");
      // Don't wait for the watchdog — re-elect ourselves right after the old
      // primary has had a moment to step down.
      clearTimeout(graceTimer);
      graceTimer = setTimeout(startElection, 80);
    },
    sayBye: () => {
      if (role === "primary") post("bye");
    },
    dispose: () => {
      clearTimeout(graceTimer);
      stopBeat();
      stopWatch();
      channel.close();
    },
  };
}
