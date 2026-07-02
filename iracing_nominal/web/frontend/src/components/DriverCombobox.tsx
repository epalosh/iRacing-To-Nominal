// Driver autocomplete. As you type, matching known drivers filter into a dropdown;
// picking one (click / arrow+enter) chooses it. A name that isn't already in the
// list can ONLY be committed via the static "Add new person" row pinned at the
// bottom of the menu — this guards against silently tagging a run with a typo.
import { useEffect, useRef, useState } from "react";
import { IconUser } from "./icons";

export function DriverCombobox({
  people,
  value,
  onChange,
  onChoose,
  placeholder = "Driver name",
  autoFocus = false,
  clearOnFocus = false,
  size = "md",
  className = "",
}: {
  people: string[];
  value: string;
  onChange: (text: string) => void;
  // Fired only on a concrete choice: an existing person, or a new person added
  // via the "Add new person" row. Never fires for free typing.
  onChoose: (name: string) => void;
  placeholder?: string;
  autoFocus?: boolean;
  // Clear the field on focus so the full list (most-recent first) shows, then
  // typing filters from empty. Reverting to the current value is the caller's job.
  clearOnFocus?: boolean;
  size?: "md" | "lg";
  className?: string;
}) {
  const [open, setOpen] = useState(false);
  const [hi, setHi] = useState(-1); // highlighted row index
  const rootRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (autoFocus) {
      inputRef.current?.focus();
      inputRef.current?.select();
    }
  }, [autoFocus]);

  // Close when clicking outside.
  useEffect(() => {
    if (!open) return;
    const onDoc = (e: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", onDoc);
    return () => document.removeEventListener("mousedown", onDoc);
  }, [open]);

  const typed = value.trim();
  const q = typed.toLowerCase();
  const matches = q ? people.filter((p) => p.toLowerCase().includes(q)) : people;
  const exact = people.find((p) => p.toLowerCase() === q);
  const canAdd = typed.length > 0 && !exact; // novel name -> offer add-new
  const addIndex = canAdd ? matches.length : -1;
  const rowCount = matches.length + (canAdd ? 1 : 0);

  const choose = (name: string) => {
    onChange(name);
    onChoose(name);
    setOpen(false);
    setHi(-1);
  };
  const addNew = () => {
    if (typed) choose(typed);
  };

  const onKey = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setOpen(true);
      setHi((h) => Math.min(h + 1, rowCount - 1));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setHi((h) => Math.max(h - 1, 0));
    } else if (e.key === "Enter") {
      e.preventDefault();
      if (hi >= 0 && hi < matches.length) choose(matches[hi]);
      else if (hi === addIndex && canAdd) addNew();
      else if (exact) choose(exact); // typed an existing name exactly -> accept
      else setOpen(true); // novel name: force an explicit "Add new person" click
    } else if (e.key === "Escape") {
      setOpen(false);
    }
  };

  return (
    <div className={"cmb" + (size === "lg" ? " cmb--lg" : "") + (className ? " " + className : "")} ref={rootRef}>
      <input
        ref={inputRef}
        className="input cmb-input"
        value={value}
        onChange={(e) => {
          onChange(e.target.value);
          setOpen(true);
          setHi(-1);
        }}
        onFocus={() => {
          setOpen(true);
          setHi(-1);
          if (clearOnFocus && value) onChange("");
        }}
        onKeyDown={onKey}
        placeholder={placeholder}
        autoComplete="off"
        spellCheck={false}
        role="combobox"
        aria-expanded={open}
      />
      {open && (matches.length > 0 || canAdd) && (
        <div className="cmb-menu" role="listbox">
          <div className="cmb-list">
            {matches.map((p, i) => (
              <button
                key={p}
                type="button"
                className={"cmb-item" + (i === hi ? " is-hi" : "") + (exact === p ? " is-current" : "")}
                onMouseEnter={() => setHi(i)}
                onClick={() => choose(p)}
                role="option"
                aria-selected={i === hi}
              >
                <IconUser />
                <span className="cmb-item-name">{p}</span>
                {exact === p && <span className="cmb-item-tag">current</span>}
              </button>
            ))}
          </div>
          {canAdd && (
            <button
              type="button"
              className={"cmb-add" + (hi === addIndex ? " is-hi" : "")}
              onMouseEnter={() => setHi(addIndex)}
              onClick={addNew}
            >
              <span className="cmb-add-plus">+</span>
              <span className="cmb-add-text">
                Add new person: <b>“{typed}”</b>
              </span>
            </button>
          )}
        </div>
      )}
    </div>
  );
}
