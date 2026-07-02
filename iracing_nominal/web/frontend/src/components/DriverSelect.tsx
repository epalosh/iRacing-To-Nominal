// Prominent driver indicator + picker for the live dashboard. Shows the active
// driver; clicking opens a popover with the same autocomplete used on the landing
// screen, so the driver can be switched without leaving the console.
//   - "chip": compact labeled chip (top bar / aside) — click opens a popover.
//   - "hero": the combobox rendered inline as a large textbox (dashboard anchor).
import { useEffect, useRef, useState } from "react";
import { DriverCombobox } from "./DriverCombobox";
import { IconChevron, IconHelmet, IconUser } from "./icons";

export function DriverSelect({
  driver,
  people,
  onChange,
  variant = "chip",
}: {
  driver: string;
  people: string[];
  onChange: (name: string) => void;
  variant?: "chip" | "hero";
}) {
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState(driver);
  const ref = useRef<HTMLDivElement>(null);

  // Keep the editable draft in sync when the committed driver changes elsewhere
  // (e.g. a live rename), so the hero textbox always reflects the real driver.
  useEffect(() => { setDraft(driver); }, [driver]);

  // Close on outside click. For the hero textbox there's no popover to close, but
  // we revert any uncommitted typing back to the current driver.
  useEffect(() => {
    if (!open && variant !== "hero") return;
    const onDoc = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) {
        setOpen(false);
        setDraft(driver);
      }
    };
    document.addEventListener("mousedown", onDoc);
    return () => document.removeEventListener("mousedown", onDoc);
  }, [open, variant, driver]);

  const toggle = () => {
    setDraft(driver);
    setOpen((o) => !o);
  };

  const picker = open && (
    <div className="driver-pop">
      <div className="dp-title micro">Change driver</div>
      <DriverCombobox
        people={people}
        value={draft}
        onChange={setDraft}
        onChoose={(name) => {
          onChange(name);
          setOpen(false);
        }}
        autoFocus
        placeholder="Search or add a driver"
      />
    </div>
  );

  if (variant === "hero") {
    return (
      <div className="driver-select driver-select--hero" ref={ref}>
        <span className="dh-cmb-icon"><IconHelmet /></span>
        <DriverCombobox
          people={people}
          value={draft}
          onChange={setDraft}
          onChoose={onChange}
          className="driver-cmb--hero"
          placeholder="Search or add a driver"
          clearOnFocus
        />
      </div>
    );
  }

  return (
    <div className="driver-select" ref={ref}>
      <button className={"driver-chip driver-chip--lg" + (open ? " is-open" : "")} onClick={toggle} title="Change driver">
        <IconUser />
        <span className="dc-label">Driver</span>
        <span className="dc-name">{driver || "—"}</span>
        <IconChevron className="dc-caret" />
      </button>
      {picker}
    </div>
  );
}
