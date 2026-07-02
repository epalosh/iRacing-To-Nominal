// Bottom activity console: collapsible dock present on every view. Streams the
// engine log; collapsed it shows the latest line, expanded a filterable scrollback.
import { useEffect, useMemo, useRef, useState } from "react";
import type { LogLine } from "../types";
import { fmtClock } from "../format";
import { IconActivity, IconChevron, IconTrash } from "./icons";

function lineClass(msg: string): string {
  if (msg.startsWith("FATAL")) return "log-line l-fatal";
  if (msg.startsWith("✓")) return "log-line l-ok";
  if (msg.startsWith("✗")) return "log-line l-bad";
  return "log-line";
}

export function Console({ logs, linked }: { logs: LogLine[]; linked: boolean }) {
  // Collapsed by default — the bar still shows the latest line; click to expand.
  const [open, setOpen] = useState(false);
  const [filter, setFilter] = useState("");
  const [clearedAt, setClearedAt] = useState(0);
  const bodyRef = useRef<HTMLDivElement>(null);

  const visible = useMemo(() => {
    const base = logs.slice(clearedAt);
    if (!filter.trim()) return base;
    const f = filter.toLowerCase();
    return base.filter((l) => l.message.toLowerCase().includes(f));
  }, [logs, clearedAt, filter]);

  // Autoscroll to the newest line when open.
  useEffect(() => {
    if (open && bodyRef.current) bodyRef.current.scrollTop = bodyRef.current.scrollHeight;
  }, [visible.length, open]);

  const latest = logs.length ? logs[logs.length - 1].message : "Awaiting engine activity…";

  return (
    <div className={"console " + (open ? "is-open" : "is-closed")}>
      <div className="console-bar" onClick={() => setOpen((o) => !o)}>
        <span className="c-title">
          <IconActivity style={{ width: 13, height: 13, color: linked ? "var(--ok)" : "var(--bad)" }} />
          Activity
        </span>
        <span className="c-count">{logs.length - clearedAt}</span>
        {!open && <span className="c-latest">{latest}</span>}
        <div className="c-actions" onClick={(e) => e.stopPropagation()}>
          {open && (
            <button
              className="btn btn--sm btn--ghost btn--icon"
              title="Clear view"
              onClick={() => setClearedAt(logs.length)}
            >
              <IconTrash />
            </button>
          )}
          <IconChevron className="console-chevron" style={{ width: 16, height: 16 }} />
        </div>
      </div>

      {open && (
        <>
          <div className="console-tools">
            <input
              className="input"
              placeholder="Filter log…"
              value={filter}
              onChange={(e) => setFilter(e.target.value)}
            />
            <span className="micro" style={{ marginLeft: "auto" }}>
              {visible.length} / {logs.length - clearedAt} lines
            </span>
          </div>
          <div className="console-body" ref={bodyRef}>
            {visible.length === 0 ? (
              <div className="console-empty">
                {filter ? "No lines match the filter." : "No activity yet."}
              </div>
            ) : (
              visible.map((l, i) => (
                <div className={lineClass(l.message)} key={i}>
                  <span className="log-ts">{fmtClock(l.ts)}</span>
                  <span className="log-msg">{l.message}</span>
                </div>
              ))
            )}
          </div>
        </>
      )}
    </div>
  );
}
