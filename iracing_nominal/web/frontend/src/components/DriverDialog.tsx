// "Who is racing?" modal — fallback shown if the engine asks before a name was
// captured up front. Submitting tags the active Nominal run with the driver.
// Uses the same autocomplete as the landing screen: known drivers filter as you
// type; a novel name must be added via the combobox's "Add new person" row.
import { useEffect, useState } from "react";
import type { DriverRequest } from "../types";
import { DriverCombobox } from "./DriverCombobox";

export function DriverDialog({
  request,
  busy,
  onSubmit,
}: {
  request: DriverRequest;
  busy: boolean;
  onSubmit: (name: string) => void;
}) {
  const [name, setName] = useState(request.default || "");
  const [committed, setCommitted] = useState<string | null>(request.default || null);

  useEffect(() => {
    setName(request.default || "");
    setCommitted(request.default || null);
  }, [request]);

  const people = request.suggestions;
  const trimmed = name.trim();
  const known = people.find((p) => p.toLowerCase() === trimmed.toLowerCase());
  const valid =
    trimmed.length > 0 &&
    (!!known || (committed != null && committed.toLowerCase() === trimmed.toLowerCase()));

  const submit = () => {
    if (!valid) return;
    onSubmit((known || committed || trimmed).trim());
  };

  return (
    <div className="scrim">
      <div className="dialog" role="dialog" aria-modal="true">
        <div className="dialog-head">
          <div className="dialog-eyebrow">
            <span className="micro" style={{ color: "var(--acc)" }}>Driver Identification</span>
          </div>
          <div className="dialog-title">Who is racing?</div>
          <div className="dialog-desc">
            A new session started at <b style={{ color: "var(--t1)" }}>{request.track || "the track"}</b>.
            This name tags the run and every telemetry point.
          </div>
        </div>

        <div className="dialog-body">
          <div className="field">
            <span className="micro">Driver name</span>
            <DriverCombobox
              people={people}
              value={name}
              onChange={(t) => {
                setName(t);
                setCommitted(null);
              }}
              onChoose={(n) => {
                setName(n);
                setCommitted(n);
              }}
              autoFocus
              placeholder={request.default || "Enter driver name"}
            />
          </div>
        </div>

        <div className="dialog-foot">
          <span className="micro" style={{ color: "var(--t3)" }}>
            {valid ? "Confirm to tag the run" : "Choose a driver, or add a new person"}
          </span>
          <div className="spacer" />
          <button className="btn btn--primary" onClick={submit} disabled={busy || !valid}>
            {busy ? <span className="spinner" /> : null}
            Confirm Driver
          </button>
        </div>
      </div>
    </div>
  );
}
