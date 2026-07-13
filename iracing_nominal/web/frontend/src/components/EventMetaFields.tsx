// Event/session tag editor for the dashboard. Two free-text fields stamped onto
// every recorded lap event (see nominal_writer.lap_event). Edits commit on blur or
// Enter and hot-reload the live run — the same commit-on-commit UX as DriverSelect.
import { useEffect, useState } from "react";
import type { EventMeta } from "../types";

export function EventMetaFields({
  event,
  onChange,
}: {
  event: EventMeta;
  onChange: (next: EventMeta) => void;
}) {
  const [name, setName] = useState(event.name);
  const [session, setSession] = useState(event.session);
  const [outing, setOuting] = useState(event.outing);

  // Reflect committed values changing elsewhere (e.g. bootstrap load, another tab).
  useEffect(() => { setName(event.name); }, [event.name]);
  useEffect(() => { setSession(event.session); }, [event.session]);
  useEffect(() => { setOuting(event.outing); }, [event.outing]);

  const commit = () => {
    const next = { name: name.trim(), session: session.trim(), outing: outing.trim() };
    if (
      next.name === event.name &&
      next.session === event.session &&
      next.outing === event.outing
    )
      return;
    onChange(next);
  };

  const onKey = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "Enter") (e.target as HTMLInputElement).blur(); // blur -> commit
  };

  return (
    <div className="event-meta">
      <label className="field">
        <span className="micro">Event Name</span>
        <input
          className="input"
          value={name}
          placeholder="e.g. HW Test Event 1"
          onChange={(e) => setName(e.target.value)}
          onBlur={commit}
          onKeyDown={onKey}
        />
      </label>
      <label className="field">
        <span className="micro">Session</span>
        <input
          className="input"
          value={session}
          placeholder="e.g. Practice 1"
          onChange={(e) => setSession(e.target.value)}
          onBlur={commit}
          onKeyDown={onKey}
        />
      </label>
      <label className="field">
        <span className="micro">Outing</span>
        <input
          className="input"
          value={outing}
          placeholder="e.g. Outing 3"
          onChange={(e) => setOuting(e.target.value)}
          onBlur={commit}
          onKeyDown={onKey}
        />
      </label>
      <p className="event-meta-hint micro">
        Tagged onto every recorded lap. Changes apply to the live run’s next lap.
      </p>
    </div>
  );
}
