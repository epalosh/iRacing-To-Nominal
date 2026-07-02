// Left command rail: primary navigation. Each tab is a real URL (/dashboard,
// /channels, /leaderboards) so pages are deep-linkable and back/forward works.
import React from "react";
import { IconGauge, IconSliders, IconTrophy } from "./icons";

export type ViewId = "overview" | "channels" | "leaderboards";

const ITEMS: { id: ViewId; label: string; path: string; icon: React.ReactNode }[] = [
  { id: "overview", label: "Dashboard", path: "/dashboard", icon: <IconGauge /> },
  { id: "channels", label: "Channels", path: "/channels", icon: <IconSliders /> },
  { id: "leaderboards", label: "Leaderboards", path: "/leaderboards", icon: <IconTrophy /> },
];

// URL path -> view. Root ("/") and anything unrecognized fall back to the dashboard.
export function pathToView(pathname: string): ViewId {
  const p = pathname.replace(/\/+$/, "") || "/";
  return ITEMS.find((it) => it.path === p)?.id ?? "overview";
}

// View -> canonical URL path.
export function viewToPath(view: ViewId): string {
  return ITEMS.find((it) => it.id === view)?.path ?? "/dashboard";
}

export function NavRail({
  active,
  onSelect,
}: {
  active: ViewId;
  onSelect: (id: ViewId) => void;
}) {
  return (
    <nav className="rail">
      <div className="rail-section">Console</div>
      {ITEMS.map((it) => (
        <a
          key={it.id}
          href={it.path}
          className={"nav-item" + (active === it.id ? " is-active" : "")}
          onClick={(e) => {
            // Let the browser handle modified clicks (new tab, etc.); intercept
            // plain left-clicks for client-side navigation.
            if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
            e.preventDefault();
            onSelect(it.id);
          }}
        >
          {it.icon}
          <span className="nav-text">{it.label}</span>
        </a>
      ))}
    </nav>
  );
}
