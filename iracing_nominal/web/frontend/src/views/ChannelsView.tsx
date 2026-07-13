// Channel selection: hand-tune which telemetry categories stream + glob filters,
// then commit. Mirrors POST /api/channels (whole-selector replace).
import { useMemo, useState } from "react";
import { api } from "../api";
import type { Bootstrap, EventMeta, SelectorState } from "../types";
import { CATEGORY_DESC, CATEGORY_GROUPS, CATEGORY_LABELS } from "../catalog";
import { Banner, Panel, Switch } from "../components/primitives";
import { EventMetaFields } from "../components/EventMetaFields";
import { IconCheck, IconRefresh } from "../components/icons";

const parseGlobs = (text: string): string[] =>
  text
    .split(/[\n,]/)
    .map((s) => s.trim())
    .filter(Boolean);

const eqSet = (a: Set<string>, b: Set<string>) =>
  a.size === b.size && [...a].every((x) => b.has(x));
const eqArr = (a: string[], b: string[]) =>
  a.length === b.length && a.every((x, i) => x === b[i]);

export function ChannelsView({
  bootstrap,
  event,
  onChangeEvent,
}: {
  bootstrap: Bootstrap;
  event: EventMeta;
  onChangeEvent: (next: EventMeta) => void;
}) {
  const [applied, setApplied] = useState<SelectorState>(bootstrap.selector);
  const [enabled, setEnabled] = useState<Set<string>>(new Set(bootstrap.selector.enabled));
  const [allow, setAllow] = useState(bootstrap.selector.allow.join("\n"));
  const [deny, setDeny] = useState(bootstrap.selector.deny.join("\n"));
  const [expand, setExpand] = useState(bootstrap.selector.expand_opponents);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const opponentsOn = enabled.has("opponents");

  const dirty = useMemo(() => {
    return (
      !eqSet(enabled, new Set(applied.enabled)) ||
      !eqArr(parseGlobs(allow), applied.allow) ||
      !eqArr(parseGlobs(deny), applied.deny) ||
      expand !== applied.expand_opponents
    );
  }, [enabled, allow, deny, expand, applied]);

  const toggleCat = (cat: string) => {
    setEnabled((prev) => {
      const next = new Set(prev);
      if (next.has(cat)) next.delete(cat);
      else next.add(cat);
      return next;
    });
  };

  const revert = () => {
    setEnabled(new Set(applied.enabled));
    setAllow(applied.allow.join("\n"));
    setDeny(applied.deny.join("\n"));
    setExpand(applied.expand_opponents);
    setErr(null);
  };

  const apply = async () => {
    setBusy(true);
    setErr(null);
    try {
      const next = await api.setChannels({
        enabled: [...enabled],
        allow: parseGlobs(allow),
        deny: parseGlobs(deny),
        expand_opponents: expand && opponentsOn,
      });
      setApplied(next);
      setEnabled(new Set(next.enabled));
      setAllow(next.allow.join("\n"));
      setDeny(next.deny.join("\n"));
      setExpand(next.expand_opponents);
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="view">
      <div className="view-head">
        <div>
          <div className="view-title">Channel Selection</div>
          <div className="view-sub">
            Choose which telemetry categories stream into each Nominal run. Changes apply live to the running engine.
          </div>
        </div>
        <div className="view-head-actions">
          <span className="tag tag--acc">{enabled.size} of {bootstrap.categories.length} channels</span>
        </div>
      </div>

      {err && <div style={{ marginBottom: 16 }}><Banner>{err}</Banner></div>}

      <div className="grid">
        <Panel title="Event Tags">
          <EventMetaFields event={event} onChange={onChangeEvent} />
        </Panel>

        <Panel
          title="Channel Categories"
          flush
          actions={<span className="micro">{enabled.size} / {bootstrap.categories.length} on</span>}
        >
          <div className="chan-list">
            {CATEGORY_GROUPS.map((group) => {
              const cats = group.cats.filter((c) => bootstrap.categories.includes(c));
              if (!cats.length) return null;
              return (
                <div key={group.group}>
                  <div className="chan-group">{group.group}</div>
                  {cats.map((cat) => {
                    const on = enabled.has(cat);
                    return (
                      <div
                        key={cat}
                        className={"chan-row" + (on ? " is-on" : "")}
                        onClick={() => toggleCat(cat)}
                      >
                        <span className="cat-check"><IconCheck /></span>
                        <span className="chan-name">{CATEGORY_LABELS[cat] ?? cat}</span>
                        <span className="chan-desc">{CATEGORY_DESC[cat] ?? ""}</span>
                        <span className="chan-key">{cat}</span>
                      </div>
                    );
                  })}
                </div>
              );
            })}
          </div>
        </Panel>

        <Panel title="Advanced Filters">
          <div
            className="toggle-row"
            onClick={() => opponentsOn && setExpand(!expand)}
            style={!opponentsOn ? { opacity: 0.5, cursor: "not-allowed" } : undefined}
          >
            <Switch on={expand && opponentsOn} onChange={setExpand} disabled={!opponentsOn} />
            <div className="toggle-label">
              <span className="t">Expand per-opponent channels</span>
              <span className="d">
                Raw <code>CarIdx*</code> arrays per driver (off = stable relative gaps).
                {!opponentsOn && " Enable the Opponents category first."}
              </span>
            </div>
          </div>

          <div className="divider" />

          <div className="grid cols-2">
            <div className="field">
              <span className="micro">Allow globs</span>
              <textarea
                className="textarea"
                value={allow}
                onChange={(e) => setAllow(e.target.value)}
                placeholder={"e.g.\nLapDist*\nBrake"}
                spellCheck={false}
              />
            </div>
            <div className="field">
              <span className="micro">Deny globs</span>
              <textarea
                className="textarea"
                value={deny}
                onChange={(e) => setDeny(e.target.value)}
                placeholder={"e.g.\nCarIdx*\n*Raw"}
                spellCheck={false}
              />
            </div>
          </div>
          <div className="micro" style={{ marginTop: 10, color: "var(--t3)", letterSpacing: "0.02em", textTransform: "none", fontWeight: 500 }}>
            Precedence: deny &gt; allow &gt; category. One pattern per line (or comma-separated).
          </div>
        </Panel>
      </div>

      {dirty && (
        <div className="apply-bar">
          <span className="ab-text"><b>Unsaved changes</b> — not yet streaming</span>
          <div className="spacer" />
          <button className="btn btn--ghost" onClick={revert} disabled={busy}>
            <IconRefresh /> Revert
          </button>
          <button className="btn btn--primary" onClick={apply} disabled={busy}>
            {busy ? <span className="spinner" /> : <IconCheck />} Apply Changes
          </button>
        </div>
      )}
    </div>
  );
}
