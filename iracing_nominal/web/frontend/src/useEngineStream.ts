// Live engine stream over the WebSocket: status snapshots, the activity log, and
// the "who is racing?" prompt. Auto-reconnects, and the server replays a snapshot
// on every (re)connect so a reloaded tab is instantly up to date.

import { useCallback, useEffect, useRef, useState } from "react";
import type { DriverRequest, LaunchProgress, LogLine, ServerMessage, StatusData } from "./types";

const MAX_LOG_LINES = 300;

export interface EngineStream {
  connected: boolean;
  status: StatusData | null;
  logs: LogLine[];
  driverRequest: DriverRequest | null;
  launchProgress: LaunchProgress | null;
  dismissDriverRequest: () => void;
  clearLaunch: () => void;
}

export function useEngineStream(): EngineStream {
  const [connected, setConnected] = useState(false);
  const [status, setStatus] = useState<StatusData | null>(null);
  const [logs, setLogs] = useState<LogLine[]>([]);
  const [driverRequest, setDriverRequest] = useState<DriverRequest | null>(null);
  const [launchProgress, setLaunchProgress] = useState<LaunchProgress | null>(null);
  const socketRef = useRef<WebSocket | null>(null);

  const dismissDriverRequest = useCallback(() => setDriverRequest(null), []);
  const clearLaunch = useCallback(() => setLaunchProgress(null), []);

  useEffect(() => {
    let closed = false;
    let retryTimer: number | undefined;

    const handle = (msg: ServerMessage) => {
      switch (msg.type) {
        case "snapshot":
          if (msg.data.status) setStatus(msg.data.status);
          setLogs(msg.data.logs ?? []);
          setDriverRequest(msg.data.driver_request ?? null);
          setLaunchProgress(msg.data.launch ?? null);
          break;
        case "status":
          setStatus(msg.data);
          if (msg.data.run_active) {
            // Run is live — the launch sequence reached its goal; retire it so the
            // loading view yields to the console.
            setDriverRequest(null);
            setLaunchProgress(null);
          }
          break;
        case "log":
          setLogs((prev) => [...prev, msg.data].slice(-MAX_LOG_LINES));
          break;
        case "driver_request":
          setDriverRequest(msg.data);
          break;
        case "driver_cleared":
          setDriverRequest(null);
          break;
        case "launch":
          setLaunchProgress(msg.data);
          break;
        case "fatal":
          setLogs((prev) =>
            [...prev, { ts: Date.now() / 1000, message: `FATAL: ${msg.data}` }].slice(-MAX_LOG_LINES)
          );
          break;
      }
    };

    const connect = () => {
      const proto = location.protocol === "https:" ? "wss" : "ws";
      const ws = new WebSocket(`${proto}://${location.host}/ws`);
      socketRef.current = ws;
      ws.onopen = () => setConnected(true);
      ws.onmessage = (event) => {
        try {
          handle(JSON.parse(event.data) as ServerMessage);
        } catch {
          /* ignore malformed frame */
        }
      };
      ws.onclose = () => {
        setConnected(false);
        if (!closed) retryTimer = window.setTimeout(connect, 1500);
      };
      ws.onerror = () => ws.close();
    };

    connect();
    return () => {
      closed = true;
      if (retryTimer) window.clearTimeout(retryTimer);
      socketRef.current?.close();
    };
  }, []);

  return {
    connected,
    status,
    logs,
    driverRequest,
    launchProgress,
    dismissDriverRequest,
    clearLaunch,
  };
}
