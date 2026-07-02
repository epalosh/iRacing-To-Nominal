// Presentation helpers (mirrors of util.fmt_laptime and the Qt status labels).

export function fmtLaptime(seconds: number | null | undefined): string {
  if (seconds == null || seconds < 0) return "—";
  const minutes = Math.floor(seconds / 60);
  const secs = seconds - minutes * 60;
  return minutes
    ? `${minutes}:${secs.toFixed(3).padStart(6, "0")}`
    : secs.toFixed(3);
}

export function fmtInt(n: number | null | undefined): string {
  return (n ?? 0).toLocaleString("en-US");
}

export function fmtClock(ts: number): string {
  return new Date(ts * 1000).toLocaleTimeString("en-US", { hour12: false });
}

export const VIDEO_LABELS: Record<string, string> = {
  disabled: "Disabled",
  unavailable: "Unavailable",
  idle: "Idle",
  streaming: "● Streaming",
  error: "Error — see video_worker.log",
};
